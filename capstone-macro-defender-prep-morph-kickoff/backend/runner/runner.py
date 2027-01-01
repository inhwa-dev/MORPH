"""분석 실행기 (runner).

대기 중인 분석(extraction_runs.status = 'queued')을 하나씩 꺼내 추출 AI로 공고를 분석하고,
결과를 조건(extraction_conditions)으로 저장한다.

흐름 (실행 하나)
  1. 꺼내기   [짧은 트랜잭션] queued 하나를 running으로 바꾸고, 적용할 검증된 교정 지침을 골라 기록
  2. 분석     [트랜잭션 밖]   공고 본문 + 첨부 글자로 원문을 만들어 추출 AI(extract)를 부름
  3. 저장     [짧은 트랜잭션] 조건 저장, AI 호출 기록, 실행을 completed로 (실패하면 failed + 이유)

왜 이렇게 나눴나
  - LLM 호출은 수 초~수십 초 걸린다. 그동안 DB 트랜잭션(잠금)을 쥐고 있으면 다른 요청이 막힌다.
  - 꺼낼 때 FOR UPDATE SKIP LOCKED를 써서 실행기를 여러 개 띄워도 같은 분석을 두 번 하지 않는다.
  - 교정 지침은 꺼내는 순간 골라 run_applied_memories에 기록한다.
    서비스 API는 이 기록으로 교정 전(before)·교정 후(after)를 나눈다.

남의 코드는 고치지 않고 그대로 불러 쓴다
  - 추출: ai/extraction/deadline/extract_notice.py 의 extract()   (추출 AI 담당)
  - 규칙 추출(테스트용): ai/extraction/deadline/baseline_regex.py (추출 AI 담당)
  - 지침 고르기: ai/recovery/select_correction.py 의 select_verified_memories() (적응·개선 AI 담당)

교정 지침 후보 만들기·검증은 correction.py에 있다. 후보 만들기는 이 실행기가 돌면서 자동으로 부른다.

사용법은 README.md 참고.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

# ---------------------------------------------------------------------------
# 다른 담당자의 코드 불러오기 (저장소 안의 상대 위치)
# ---------------------------------------------------------------------------
sys.dont_write_bytecode = True   # 남의 폴더(ai/...)에 __pycache__ 가 생겨 git에 잡히지 않게
KICKOFF = Path(__file__).resolve().parents[2]          # capstone-macro-defender-prep-morph-kickoff/
sys.path.insert(0, str(KICKOFF / "ai" / "extraction" / "deadline"))
sys.path.insert(0, str(KICKOFF / "ai" / "recovery"))

import baseline_regex                                    # noqa: E402  (규칙 추출, AI 없음)
import extract_notice                                    # noqa: E402  (LLM 추출)
from select_correction import select_verified_memories   # noqa: E402  (지침 고르기)

FIELD = "application_deadline"   # 신청 마감일. 교정 지침은 지금 이 항목에만 있다
CONDITION_TYPE = "period"        # 프론트 화면이 이미 쓰는 조건 종류(신청 기간)에 맞춘다
CONDITION_LABEL = "신청 기간"

# 마감일 외 조건: 추출 AI 결과의 칸 이름 = DB 조건 종류(type) → 화면 표시 이름
# 추출 AI가 이 칸을 아직 주지 않으면 저장하지 않는다 (마감일만 뽑던 때와 똑같이 동작)
OTHER_CONDITIONS = {"age": "나이", "residence": "거주지"}
BASE_DATES = ("notice_date", "apply_date")       # 공고일 기준, 신청일 기준

DEFAULT_DB_URL = "postgresql://morph:morph-local-dev@localhost:5433/morph"


# ---------------------------------------------------------------------------
# 추출 결과
# ---------------------------------------------------------------------------
@dataclass
class OtherCondition:
    """마감일 외 조건 하나 (나이·거주지)."""
    type: str
    value: dict | None                   # 못 찾았으면 None. "제한 없음"이 원문에 있으면 {"unrestricted": true}
    base_date: str | None
    evidence: str
    evidence_in_source: bool | None      # 근거가 비었으면 None
    value_ok: bool                       # 값 모양이 약속과 맞는가


@dataclass
class Extracted:
    deadline: str | None
    evidence: str
    format_ok: bool
    evidence_in_source: bool | None      # 근거가 비었으면 None
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    others: list[OtherCondition] = field(default_factory=list)


def extract_with_llm(source_text: str, instruction: str | None) -> Extracted:
    """추출 AI의 extract()를 그대로 부른다. ANTHROPIC_API_KEY 환경변수가 필요하다."""
    r = extract_notice.extract(source_text, instruction)
    return Extracted(r["application_deadline"], r["evidence"] or "", r["format_ok"], r["evidence_in_source"],
                     provider="anthropic", model=extract_notice.MODEL,
                     others=read_other_conditions(r, source_text))


def read_other_conditions(result: dict, source_text: str) -> list[OtherCondition]:
    """추출 결과에서 나이·거주지를 꺼낸다. 모양은 docs/handoff.md "나이·거주지·마감일 추출 결과"를 따른다.
    AI 답은 모양이 어긋날 수 있으므로 여기서 한 번 검사하고, 어긋나면 버리지 않고 확인 필요로 남긴다."""
    others = []
    for type_ in OTHER_CONDITIONS:
        if type_ not in result:
            continue
        raw = result[type_]
        item = raw if isinstance(raw, dict) else {}
        value = item.get("value")
        if isinstance(raw, dict) and value is not None:
            value_ok = value_shape_ok(type_, value)
        else:                                    # 값이 null이면 "못 찾음", 객체가 아닌 답(예: 글자)은 모양 오류
            value_ok = raw is None or isinstance(raw, dict)
        evidence = item.get("evidence") if isinstance(item.get("evidence"), str) else ""
        in_source = None if evidence.strip() == "" else \
            extract_notice.normalize(evidence) in extract_notice.normalize(source_text)
        base_date = item.get("base_date") if item.get("base_date") in BASE_DATES else None
        others.append(OtherCondition(type_, value if isinstance(value, dict) else None, base_date,
                                     evidence.strip(), in_source, value_ok))
    return others


def value_shape_ok(type_: str, value) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("unrestricted") is True:
        return True
    if type_ == "age":
        low, high = value.get("min"), value.get("max")
        if not all(v is None or type(v) is int for v in (low, high)):     # type(): True/False는 숫자로 보지 않는다
            return False
        return (low, high) != (None, None) and (low is None or high is None or low <= high)
    region, districts = value.get("region"), value.get("districts")
    return isinstance(region, str) and region.strip() != "" and (
        districts is None or isinstance(districts, list) and all(isinstance(d, str) and d.strip() for d in districts))


def extract_with_regex(source_text: str, instruction: str | None) -> Extracted:
    """AI 없이 규칙(정규식)으로 뽑는다. 키 없이 흐름 전체를 확인하는 테스트용.
    교정 지침은 규칙 추출에 영향을 주지 않는다(받기만 하고 쓰지 않음)."""
    deadline, evidence = baseline_regex.extract_deadline(source_text)
    evidence = evidence or ""
    format_ok = deadline is None or bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", deadline))
    in_source = None if evidence == "" else extract_notice.normalize(evidence) in extract_notice.normalize(source_text)
    return Extracted(deadline, evidence, format_ok, in_source, provider="local", model="baseline_regex")


EXTRACTORS = {"llm": extract_with_llm, "regex": extract_with_regex}


# ---------------------------------------------------------------------------
# 원문 만들기 / 근거 위치 찾기
# ---------------------------------------------------------------------------
@dataclass
class Source:
    text: str                                            # 추출 AI에 넘기는 원문 (본문 + 첨부)
    body: str
    attachments: list[tuple[int, str]] = field(default_factory=list)   # (첨부 id, 뽑힌 글자)


def build_source(conn, version_id: int) -> Source:
    body = conn.execute("SELECT body_text FROM notice_versions WHERE id = %s", (version_id,)).fetchone()["body_text"]
    rows = conn.execute("""
        SELECT id, original_name, extracted_text
          FROM notice_attachments
         WHERE notice_version_id = %s AND extracted_text IS NOT NULL
         ORDER BY id""", (version_id,)).fetchall()
    parts = [body]
    attachments = []
    for a in rows:
        parts.append(f"[첨부: {a['original_name']}]\n{a['extracted_text']}")
        attachments.append((a["id"], a["extracted_text"]))
    return Source("\n\n".join(parts), body, attachments)


def locate_evidence(src: Source, evidence: str) -> int | None:
    """근거 문장이 첨부 글자에만 있으면 그 첨부 id를 돌려준다. 본문에 있거나 못 찾으면 None(=본문)."""
    if not evidence:
        return None
    needle = extract_notice.normalize(evidence)
    if needle in extract_notice.normalize(src.body):
        return None
    for attachment_id, text in src.attachments:
        if needle in extract_notice.normalize(text):
            return attachment_id
    return None


def review_status(x: Extracted) -> tuple[str, str | None]:
    """추출 결과를 코드로 검사한 결과를 조건 상태로 옮긴다.
    AI가 스스로 '자신 없음'을 내놓지 않으므로, 코드가 의심할 수 있는 경우만 needs_review로 남긴다."""
    if x.deadline is None:
        return "needs_review", "원문에서 신청 마감일을 찾지 못함"
    if not x.format_ok:
        return "needs_review", "마감일 형식이 올바르지 않음 (YYYY-MM-DD 또는 YYYY-MM-DD HH:MM)"
    if x.evidence_in_source is None:
        return "needs_review", "근거 문장이 없음"
    if x.evidence_in_source is False:
        return "needs_review", "근거 문장이 원문에 없음"
    return "candidate", None


def other_review_status(c: OtherCondition) -> tuple[str, str | None]:
    """나이·거주지도 마감일과 같은 기준으로 검사한다."""
    label = OTHER_CONDITIONS[c.type]
    if not c.value_ok:
        return "needs_review", f"{label} 값의 모양이 올바르지 않음"
    if c.value is None:
        # 근거는 있는데 값이 없으면, 찾았지만 한 값으로 정할 수 없던 것이다 (예: "서울 거주 또는 서울 소재 직장인")
        return "needs_review", (f"{label} 조건을 한 값으로 정하지 못함" if c.evidence
                                else f"원문에서 {label} 조건을 찾지 못함")
    if c.evidence_in_source is None:
        return "needs_review", "근거 문장이 없음"
    if c.evidence_in_source is False:
        return "needs_review", "근거 문장이 원문에 없음"
    return "candidate", None


# ---------------------------------------------------------------------------
# 실행 하나 처리
# ---------------------------------------------------------------------------
@dataclass
class Claimed:
    run_id: int
    version_id: int
    memory_ids: list[int]
    instruction: str | None


def recover_stale(conn, stale_minutes: int) -> int:
    """오래 running으로 멈춘 실행을 실패로 정리한다 (실행기가 도중에 죽은 경우).
    정리하지 않으면 서비스 API가 '이미 실행 중'으로 보고 같은 공고의 새 분석 요청을 계속 막는다."""
    with conn.transaction():
        cur = conn.execute("""
            UPDATE extraction_runs
               SET status = 'failed', finished_at = now(),
                   error_message = %s
             WHERE status = 'running'
               AND started_at < now() - make_interval(mins => %s)""",
            (f"실행 시간이 {stale_minutes}분을 넘어 중단된 것으로 보고 실패 처리", stale_minutes))
        return cur.rowcount


def applicable_memories(conn, source_id: int, trial_id: int | None = None) -> list[dict]:
    """이 출처의 공고에 적용할 지침을 고른다. 분석과 지침 검증(correction.py)이 같은 규칙을 쓴다.
    trial_id를 주면 "그 후보를 켰을 때"를 가정한다: 같은 지침의 쓰던 버전을 빼고 후보를 넣는다."""
    memories = conn.execute("""
        SELECT id, memory_key, version, field, instruction, scope,
               'verified' AS status
          FROM correction_memories m
         WHERE field = %(field)s
           AND (id = %(trial)s::bigint
                OR (status = 'verified'
                    AND memory_key IS DISTINCT FROM (SELECT memory_key FROM correction_memories WHERE id = %(trial)s::bigint)))
         ORDER BY memory_key""", {"field": FIELD, "trial": trial_id}).fetchall()
    context = {"source_id": source_id, "condition_type": CONDITION_TYPE}
    selected = select_verified_memories([dict(m) for m in memories], FIELD, context)
    by_key = {(m["memory_key"], m["version"]): m for m in memories}
    return [by_key[(s["memory_key"], s["version"])] for s in selected]


def join_instructions(memories: list[dict]) -> str | None:
    return "\n".join(m["instruction"] for m in memories) or None


def claim(conn, version_id: int | None = None) -> Claimed | None:
    """대기 중인 실행 하나를 꺼내 running으로 바꾸고, 적용할 교정 지침을 골라 기록한다.
    version_id를 주면 그 공고 버전의 실행만 꺼낸다 (테스트·수동 확인용)."""
    with conn.transaction():
        row = conn.execute("""
            UPDATE extraction_runs
               SET status = 'running', started_at = now()
             WHERE id = (SELECT id FROM extraction_runs
                          WHERE status = 'queued'
                            AND (%(v)s::bigint IS NULL OR notice_version_id = %(v)s::bigint)
                          ORDER BY requested_at, id
                          FOR UPDATE SKIP LOCKED
                          LIMIT 1)
            RETURNING id, notice_version_id""", {"v": version_id}).fetchone()
        if row is None:
            return None
        run_id, version_id = row["id"], row["notice_version_id"]

        # 지침 고르기: 검증된 마감일 지침을 적응·개선 AI의 규칙(select_verified_memories)으로 거른다
        source_id = conn.execute("""
            SELECT n.source_id FROM notice_versions v JOIN notices n ON n.id = v.notice_id
             WHERE v.id = %s""", (version_id,)).fetchone()["source_id"]
        selected = applicable_memories(conn, source_id)
        memory_ids = [m["id"] for m in selected]
        for memory_id in memory_ids:
            conn.execute("INSERT INTO run_applied_memories (extraction_run_id, correction_memory_id) VALUES (%s, %s)",
                         (run_id, memory_id))
        return Claimed(run_id, version_id, memory_ids, join_instructions(selected))


def finish(conn, c: Claimed, src: Source, x: Extracted, latency_ms: int) -> bool:
    """결과 저장. 그사이 멈춘 실행으로 정리돼 running이 아니면 저장하지 않고 False."""
    status, reason = review_status(x)
    with conn.transaction():
        cur = conn.execute("""
            UPDATE extraction_runs SET status = 'completed', finished_at = now()
             WHERE id = %s AND status = 'running'""", (c.run_id,))
        if cur.rowcount == 0:
            return False
        conn.execute("""
            INSERT INTO extraction_conditions
              (extraction_run_id, type, label, value, evidence_attachment_id, evidence_quote, status, review_reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (c.run_id, CONDITION_TYPE, CONDITION_LABEL,
             Jsonb({"end": x.deadline}) if x.deadline else None,
             locate_evidence(src, x.evidence), x.evidence or None, status, reason))
        for o in x.others:
            status, reason = other_review_status(o)
            conn.execute("""
                INSERT INTO extraction_conditions
                  (extraction_run_id, type, label, value, base_date, evidence_attachment_id, evidence_quote, status, review_reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (c.run_id, o.type, OTHER_CONDITIONS[o.type], Jsonb(o.value) if o.value is not None else None, o.base_date,
                 locate_evidence(src, o.evidence), o.evidence or None, status, reason))
        log_ai_call(conn, c, x.provider, x.model, latency_ms, src,
                    output={"application_deadline": x.deadline, "evidence": x.evidence,
                            "format_ok": x.format_ok, "evidence_in_source": x.evidence_in_source,
                            **{o.type: {"value": o.value, "base_date": o.base_date, "evidence": o.evidence,
                                        "value_ok": o.value_ok, "evidence_in_source": o.evidence_in_source}
                               for o in x.others}},
                    error=None, tokens=(x.input_tokens, x.output_tokens))
    return True


def other_summary(x: Extracted) -> str:
    return "".join(f", {OTHER_CONDITIONS[o.type]} {json.dumps(o.value, ensure_ascii=False) if o.value else '못 찾음'}"
                   for o in x.others)


def fail(conn, c: Claimed, error: str, provider: str, model: str, latency_ms: int, src: Source | None):
    with conn.transaction():
        conn.execute("""
            UPDATE extraction_runs SET status = 'failed', finished_at = now(), error_message = %s
             WHERE id = %s AND status = 'running'""", (error[:2000], c.run_id))
        log_ai_call(conn, c, provider, model, latency_ms, src, output=None, error=error[:2000], tokens=(None, None))


def log_ai_call(conn, c: Claimed, provider, model, latency_ms, src, output, error, tokens):
    """AI 호출 기록 (V3 ai_call_logs). 재현성: 어떤 모델·지침으로 무엇을 넣어 무엇이 나왔나.
    원문 전체는 공고 버전에 이미 있으므로 길이와 버전 번호만 남긴다."""
    conn.execute("""
        INSERT INTO ai_call_logs
          (module, task, provider, model, related_type, related_id, input, output, status, error_message,
           input_tokens, output_tokens, latency_ms)
        VALUES ('extraction', %s, %s, %s, 'extraction_run', %s, %s, %s, %s, %s, %s, %s, %s)""",
        (FIELD, provider, model, c.run_id,
         Jsonb({"notice_version_id": c.version_id, "source_chars": len(src.text) if src else None,
                "applied_memory_ids": c.memory_ids}),
         Jsonb(output) if output is not None else None,
         "success" if error is None else "error", error, tokens[0], tokens[1], latency_ms))


def process_one(conn, extractor_name: str, version_id: int | None = None) -> int | None:
    """대기 중인 실행 하나를 처리하고 그 번호를 돌려준다. 대기 중인 게 없으면 None."""
    c = claim(conn, version_id)
    if c is None:
        return None
    extractor = EXTRACTORS[extractor_name]
    provider, model = ("anthropic", extract_notice.MODEL) if extractor_name == "llm" else ("local", "baseline_regex")
    src = None
    started = time.monotonic()
    try:
        src = build_source(conn, c.version_id)
        x = extractor(src.text, c.instruction)
        latency_ms = int((time.monotonic() - started) * 1000)
        if finish(conn, c, src, x, latency_ms):
            print(f"[runner] 실행 #{c.run_id} 완료: 마감 {x.deadline}{other_summary(x)} (지침 {len(c.memory_ids)}개)")
        else:
            print(f"[runner] 실행 #{c.run_id}: 그사이 실패로 정리돼 결과를 저장하지 않음")
    except Exception as e:   # 한 건이 실패해도 실행기는 계속 돈다
        latency_ms = int((time.monotonic() - started) * 1000)
        error = f"{type(e).__name__}: {e}"
        fail(conn, c, error, provider, model, latency_ms, src)
        print(f"[runner] 실행 #{c.run_id} 실패: {error}")
        traceback.print_exc()
    return c.run_id


def main(argv=None):
    p = argparse.ArgumentParser(description="대기 중인 분석을 꺼내 추출 AI로 처리하는 실행기")
    p.add_argument("--once", action="store_true", help="대기 중인 분석을 모두 처리하고 끝낸다 (없으면 바로 끝)")
    p.add_argument("--extractor", choices=EXTRACTORS, default="llm",
                   help="llm: 추출 AI(LLM, API 키 필요) / regex: 규칙 추출(테스트용, 키 불필요)")
    p.add_argument("--interval", type=float, default=5, help="대기 중인 분석이 없을 때 다시 볼 간격(초)")
    p.add_argument("--stale-minutes", type=int, default=10, help="이 시간 넘게 running이면 실패로 정리")
    a = p.parse_args(argv)

    # 키 없이 LLM 모드로 시작하면 꺼낸 실행이 전부 실패로 끝난다 → 꺼내기 전에 멈춘다
    if a.extractor == "llm" and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("[runner] ANTHROPIC_API_KEY 환경변수가 없습니다. 키 없이 흐름만 확인하려면 --extractor regex 로 실행하세요.")

    import correction   # correction.py가 이 파일을 불러 쓰므로(순환) 여기서 늦게 불러온다

    db_url = os.environ.get("RUNNER_DB_URL", DEFAULT_DB_URL)
    with psycopg.connect(db_url, row_factory=dict_row, autocommit=True) as conn:
        print(f"[runner] 시작: 추출={a.extractor}, 멈춤 정리 기준={a.stale_minutes}분")
        while True:
            recovered = recover_stale(conn, a.stale_minutes)
            if recovered:
                print(f"[runner] 멈춘 실행 {recovered}개를 실패로 정리")
            correction.make_candidates_safely(conn)     # 확정된 "틀림" 검토 → 교정 지침 후보 (AI 호출 없음)
            run_id = process_one(conn, a.extractor)
            if run_id is None:
                if a.once:
                    print("[runner] 대기 중인 분석 없음, 종료")
                    return
                time.sleep(a.interval)


if __name__ == "__main__":
    main()
