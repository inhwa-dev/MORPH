"""교정 지침 연결: 검토 → 지침 후보 → 검증 → 상태 변경.

  1. 후보 만들기 (자동, 무료)  확정된 "틀림" 검토마다 적응·개선 AI의 build_candidate()로 후보를 만들어 저장.
                               실행기(runner.py)가 돌면서 부른다. AI를 호출하지 않는다.
  2. 검증 (명령어, 유료)       검토가 끝난 같은 출처의 공고를 모아 validate_candidate()로 교정 전후를 비교하고,
                               결과를 서비스 API의 상태 변경(PATCH)으로 반영한다.

왜 검증은 자동이 아닌가
  - 공고마다 LLM을 두 번 부른다(교정 전·후). 비교할 공고가 모이기 전에 돌면 돈만 쓰고 "확인 필요"로 끝난다.
  - 그래서 validate는 기본이 "계획만 보기"이고, --run을 붙여야 실제로 호출한다.

왜 저장은 DB에, 상태 변경은 API로 하나
  - 후보 저장: 지침과 근거 공고(correction_memory_evidence)를 한 트랜잭션으로 넣어야 해서 DB에 직접 넣는다.
  - 상태 변경: 쓰던 버전 폐기·이력 기록 규칙이 서비스 API에 있다. 같은 규칙을 두 군데 두지 않으려고 API를 부른다.

사용법은 README.md 참고.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass, field

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import runner   # ai/recovery 폴더를 불러올 수 있게 경로도 잡아 준다
from deadline_rules import normalize_deadline, quote_in           # noqa: E402  (적응·개선 AI)
from generate_correction import build_candidate                   # noqa: E402
from validate_correction import validate_candidate                # noqa: E402

DEFAULT_API_URL = "http://localhost:8080"

# 조건마다 마지막 검토만 유효하다 (검토는 지우지 않고 쌓이므로, 사람이 고쳐 검토하면 마지막 것이 최종 판단)
LATEST_REVIEWS = """
    SELECT DISTINCT ON (r.extraction_condition_id)
           r.id AS review_id, r.extraction_condition_id, r.verdict, r.result_status, r.error_type,
           r.correct_value, r.correct_evidence_quote, r.reviewed_at,
           c.type, c.value, c.evidence_quote,
           v.id AS version_id, v.version_no, v.notice_id, n.source_id
      FROM condition_reviews r
      JOIN extraction_conditions c ON c.id = r.extraction_condition_id
      JOIN extraction_runs x       ON x.id = c.extraction_run_id
      JOIN notice_versions v       ON v.id = x.notice_version_id
      JOIN notices n               ON n.id = v.notice_id
     WHERE c.type = %(type)s
     ORDER BY r.extraction_condition_id, r.id DESC"""


# ---------------------------------------------------------------------------
# 1. 후보 만들기
# ---------------------------------------------------------------------------
_seen: set[int] = set()   # 이 프로세스에서 이미 살펴본 검토. 건너뛴 검토를 5초마다 다시 보고 같은 말을 찍지 않게 한다


def candidate_from(row: dict, source_text: str, version: int) -> dict | None:
    """검토 한 줄을 적응·개선 AI의 입력 모양으로 바꿔 후보를 받는다. 만들 게 없으면 None, 안 맞으면 ValueError."""
    review = {k: row[k] for k in ("extraction_condition_id", "verdict", "result_status", "error_type",
                                  "correct_value", "correct_evidence_quote")}
    condition = {"condition_id": row["extraction_condition_id"], "type": row["type"], "value": row["value"],
                 "evidence": {"quote": row["evidence_quote"]}}
    return build_candidate(review, condition, review_id=row["review_id"], source_id=row["source_id"],
                           version=version, source_text=source_text)


def make_candidates(conn) -> list[int]:
    """아직 지침으로 이어지지 않은 확정 "틀림" 검토로 후보를 만든다. 새로 저장한 지침 번호를 돌려준다."""
    rows = conn.execute(f"""
        SELECT * FROM ({LATEST_REVIEWS}) t
         WHERE verdict = 'wrong' AND result_status = 'rejected'
           AND NOT EXISTS (SELECT 1 FROM correction_memories m WHERE m.source_review_id = t.review_id)
         ORDER BY review_id""", {"type": runner.CONDITION_TYPE}).fetchall()
    made = []
    for row in rows:
        if row["review_id"] in _seen:
            continue
        # 한 건이 안 맞아도(유형 불일치, 옛 자유 문장 정답 등) 나머지는 계속한다
        try:
            memory_id, message = _save_candidate(conn, row)
        except ValueError as e:
            memory_id, message = None, f"건너뜀: {e}"
        _seen.add(row["review_id"])
        print(f"[correction] 검토 #{row['review_id']} {message}")
        if memory_id:
            made.append(memory_id)
    return made


def _save_candidate(conn, row: dict) -> tuple[int | None, str]:
    text = runner.build_source(conn, row["version_id"]).text
    candidate = candidate_from(row, text, version=1)
    if candidate is None:
        return None, "건너뜀: 정답이 비었거나 분류할 수 없는 오류"
    with conn.transaction():
        # 실행기가 여러 개일 때 같은 지침을 동시에 만들지 않도록 지침 이름 단위로 줄을 세운다
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (candidate["memory_key"],))
        versions = conn.execute("SELECT id, version, status, instruction, updated_at FROM correction_memories WHERE memory_key = %s",
                                (candidate["memory_key"],)).fetchall()
        # 지침 문장은 오류 유형마다 정해져 있다. 같은 오류가 또 나와도 같은 문장이면 새 버전을 만들지 않는다.
        # 단, 거절된 뒤에 새로 검토된 오류라면 다시 후보로 만든다. AI 답은 매번 조금씩 달라 한 번의 거절이
        # 최종 결론이 아니고, 막아 두면 이 출처의 이 오류는 영영 교정할 수 없기 때문이다.
        same = next((m for m in versions if m["instruction"] == candidate["instruction"]
                     and (m["status"] in ("candidate", "needs_review", "verified")
                          or (m["status"] == "rejected" and row["reviewed_at"] <= m["updated_at"]))), None)
        if same:
            return None, f"건너뜀: 같은 지침이 이미 있음 (지침 #{same['id']}, {same['status']})"
        candidate["version"] = max((m["version"] for m in versions), default=0) + 1
        memory_id = conn.execute("""
            INSERT INTO correction_memories
              (memory_key, version, status, error_type, field, applies_when, instruction, scope, source_review_id)
            VALUES (%(memory_key)s, %(version)s, %(status)s, %(error_type)s, %(field)s, %(applies_when)s,
                    %(instruction)s, %(scope)s, %(source_review_id)s)
            RETURNING id""", {**candidate, "scope": Jsonb(candidate["scope"])}).fetchone()["id"]
        conn.execute("INSERT INTO correction_memory_evidence (correction_memory_id, notice_version_id) VALUES (%s, %s)",
                     (memory_id, row["version_id"]))
    return memory_id, f"→ 지침 후보 #{memory_id} ({candidate['memory_key']} v{candidate['version']})"


def make_candidates_safely(conn) -> list[int]:
    """실행기용: 후보 만들기에서 문제가 생겨도 분석은 계속 돌게 한다."""
    try:
        return make_candidates(conn)
    except psycopg.OperationalError:   # DB 연결이 끊긴 것은 숨기지 않는다 (실행기도 멈춰야 함)
        raise
    except Exception:
        print("[correction] 지침 후보를 만들다 오류 (분석은 계속합니다)")
        traceback.print_exc()
        return []


# ---------------------------------------------------------------------------
# 2. 검증할 공고 모으기
# ---------------------------------------------------------------------------
class CannotValidate(Exception):
    """검증을 시작할 수 없는 이유. LLM을 부르기 전에만 쓴다."""


@dataclass
class Plan:
    memory: dict
    cases: list[dict]                                     # validate_candidate()에 넘길 공고. 첫 건이 원래 틀린 공고
    same_error: int                                       # 원래 공고를 뺀, 같은 오류가 확인된 공고 수
    controls: int                                         # 마감일을 맞게 읽었던 공고 수
    left_out: dict[str, int] = field(default_factory=dict)   # 넣지 않은 이유별 공고 수

    @property
    def missing(self) -> list[str]:
        """verified가 되려면 더 필요한 것. validate_candidate()의 통과 조건과 같다."""
        need = []
        if self.same_error < 1:
            need.append("같은 기관에서 같은 오류가 난 다른 공고 1건")
        if self.controls < 1:
            need.append("같은 기관에서 마감일을 맞게 읽은 공고 1건")
        return need


def answer_of(row: dict) -> tuple[str | None, str] | None:
    """검토로 확정된 (정답 마감일, 정답 근거). 확정되지 않았거나 형식이 안 맞으면 None."""
    if row["verdict"] == "correct":
        value, quote = row["value"], row["evidence_quote"]
        known = True
    elif row["result_status"] == "rejected":
        value, quote = row["correct_value"], row["correct_evidence_quote"]
        # 정답 칸이 비면 보통 "정답을 모름"이다. 근거 누락 검토만 "마감일 없음이 맞다"는 뜻으로 쓴다
        known = value is not None or row["error_type"] == "EVIDENCE_MISSING"
    else:
        return None
    if not known:
        return None
    try:
        return normalize_deadline(value), quote or ""
    except ValueError:
        return None


def error_of(row: dict, text: str) -> str | None:
    """이 검토에서 확인된 오류 유형. 분류할 수 없으면 None."""
    try:
        candidate = candidate_from(row, text, version=1)
    except ValueError:
        return None
    return candidate and candidate["error_type"]


def plan_validation(conn, memory_id: int, max_cases: int = 20) -> Plan:
    memory = conn.execute("SELECT * FROM correction_memories WHERE id = %s", (memory_id,)).fetchone()
    if memory is None:
        raise CannotValidate(f"지침 #{memory_id}이(가) 없습니다.")
    if memory["status"] not in ("candidate", "needs_review"):
        raise CannotValidate(f"지침 #{memory_id}은(는) 이미 판정이 끝났습니다 ({memory['status']}).")
    if memory["source_review_id"] is None:
        raise CannotValidate("어느 검토에서 나온 지침인지 기록이 없어 검증할 수 없습니다.")

    rows = conn.execute(f"SELECT * FROM ({LATEST_REVIEWS}) t ORDER BY review_id DESC",
                        {"type": runner.CONDITION_TYPE}).fetchall()
    origin = next((r for r in rows if r["review_id"] == memory["source_review_id"]), None)
    if origin is None:
        raise CannotValidate("이 지침이 나온 검토가 뒤에 다시 검토돼 바뀌었습니다. 새 검토로 만든 지침을 쓰세요.")

    def case(row, text, answer):
        return {"id": f"notice-version-{row['version_id']}", "review_id": row["review_id"],
                "source_id": row["source_id"], "condition_type": row["type"], "source_text": text,
                "answer_deadline": answer[0], "answer_evidence": answer[1]}

    origin_text = runner.build_source(conn, origin["version_id"]).text
    origin_answer = answer_of(origin)
    if origin_answer is None or not quote_in(origin_text, origin_answer[1]):
        raise CannotValidate("원래 틀린 공고의 정답이나 올바른 근거 문장이 원문과 맞지 않습니다. 다시 검토해 주세요.")

    # 같은 출처의 다른 공고. 같은 공고의 여러 버전은 독립된 사례가 아니므로 공고마다 최신 버전 하나만 쓴다
    by_notice: dict[int, list[dict]] = {}
    for r in rows:
        if r["source_id"] == origin["source_id"] and r["notice_id"] != origin["notice_id"]:
            by_notice.setdefault(r["notice_id"], []).append(r)
    same, controls, left_out = [], [], {}
    texts = {" ".join(origin_text.split())}

    def leave_out(reason):
        left_out[reason] = left_out.get(reason, 0) + 1

    for reviews in by_notice.values():                    # reviews는 최근 검토부터
        newest = max(r["version_no"] for r in reviews)
        reviews = [r for r in reviews if r["version_no"] == newest]
        text = runner.build_source(conn, reviews[0]["version_id"]).text
        latest = next((r for r in reviews if answer_of(r) is not None), None)
        if latest is None:
            leave_out("정답이 확정되지 않음")
            continue
        answer = answer_of(latest)
        if not quote_in(text, answer[1]):
            leave_out("정답 근거 문장이 원문에 없음")
            continue
        if " ".join(text.split()) in texts:
            leave_out("다른 공고와 원문이 같음")
            continue
        errors = {error_of(r, text) for r in reviews if r["verdict"] == "wrong" and r["result_status"] == "rejected"}
        if memory["error_type"] in errors:
            same.append(case(latest, text, answer))
        elif errors:
            # 다른 종류의 오류는 이 지침으로 고쳐질 수 없어, 넣으면 항상 "확인 필요"가 된다
            leave_out("다른 종류의 오류")
            continue
        else:
            controls.append(case(latest, text, answer))
        texts.add(" ".join(text.split()))

    # 마감일이 있는 정답이 비교군 조건이므로 앞에 둔다
    controls.sort(key=lambda c: c["answer_deadline"] is None)
    room = max_cases - 1
    picked_same = same[:max(room - 1, 0)]
    picked_controls = controls[:room - len(picked_same)]
    dropped = len(same) + len(controls) - len(picked_same) - len(picked_controls)
    if dropped:
        left_out["--max-cases 한도 초과"] = dropped
    return Plan(dict(memory), [case(origin, origin_text, origin_answer), *picked_same, *picked_controls],
                len(picked_same), sum(c["answer_deadline"] is not None for c in picked_controls), left_out)


# ---------------------------------------------------------------------------
# 3. 검증 실행
# ---------------------------------------------------------------------------
def run_validation(conn, plan: Plan, extractor_name: str) -> dict:
    """교정 전후를 비교해 {status, validation, reason}을 받는다. 상태는 아직 바꾸지 않는다."""
    memory = plan.memory
    source_id = plan.cases[0]["source_id"]
    # 교정 전 = 지금 실제로 쓰는 지침, 교정 후 = 이 후보를 켰을 때의 지침. 둘의 차이는 후보뿐이다
    before = runner.applicable_memories(conn, source_id)
    after = runner.applicable_memories(conn, source_id, trial_id=memory["id"])
    if memory["id"] not in [m["id"] for m in after]:
        raise CannotValidate("이 지침의 적용 범위(scope)로는 실제 분석에서 선택되지 않습니다.")
    sets = {None: before, memory["instruction"]: after}
    extractor = runner.EXTRACTORS[extractor_name]
    version_by_text = {c["source_text"]: int(c["id"].rsplit("-", 1)[1]) for c in plan.cases}
    models, failures = set(), []

    def extract(text, instruction):
        used = sets[instruction]
        started = time.monotonic()
        x, error = None, None
        try:
            x = extractor(text, runner.join_instructions(used))
            models.add(x.model)
            return {"application_deadline": x.deadline, "evidence": x.evidence}
        except Exception as e:
            error = f"{type(e).__name__}: {e}"[:2000]
            failures.append(error)
            print(f"[correction] 분석 실패: {error}")
            raise
        finally:
            _log_call(conn, memory["id"], version_by_text[text], used, instruction is not None, x, error,
                      int((time.monotonic() - started) * 1000), extractor_name)

    outcome = validate_candidate(memory, plan.cases, extract=extract, simulated=extractor_name != "llm")
    outcome["validation"].update(models=sorted(models), before_memory_ids=[m["id"] for m in before],
                                 after_memory_ids=[m["id"] for m in after], left_out=plan.left_out,
                                 failed_calls=len(failures))
    return outcome


def _log_call(conn, memory_id, version_id, used, corrected, x, error, latency_ms, extractor_name):
    provider, model = (x.provider, x.model) if x else (
        ("anthropic", runner.extract_notice.MODEL) if extractor_name == "llm" else ("local", "baseline_regex"))
    conn.execute("""
        INSERT INTO ai_call_logs (module, task, provider, model, related_type, related_id, input, output,
                                  status, error_message, input_tokens, output_tokens, latency_ms)
        VALUES ('adaptation', 'validate_correction', %s, %s, 'correction_memory', %s, %s, %s, %s, %s, %s, %s, %s)""",
        (provider, model, memory_id,
         Jsonb({"notice_version_id": version_id, "corrected": corrected, "applied_memory_ids": [m["id"] for m in used]}),
         Jsonb({"application_deadline": x.deadline, "evidence": x.evidence}) if x else None,
         "error" if error else "success", error,
         x.input_tokens if x else None, x.output_tokens if x else None, latency_ms))


# ---------------------------------------------------------------------------
# 서비스 API
# ---------------------------------------------------------------------------
def call_api(method: str, path: str, body: dict | None = None) -> dict:
    url = os.environ.get("RUNNER_API_URL", DEFAULT_API_URL).rstrip("/") + path
    request = urllib.request.Request(url, method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"서비스 API {method} {path} → {e.code}: {e.read().decode(errors='replace')[:500]}") from e
    except OSError as e:
        raise RuntimeError(f"서비스 API에 연결할 수 없습니다 ({url}): {e}") from e


def check_api(memory: dict):
    """돈을 쓰기 전에, 결과를 저장할 수 있는지와 같은 DB를 보고 있는지 확인한다."""
    saved = call_api("GET", f"/correction-memories/{memory['id']}")
    if (saved["memory_key"], saved["version"], saved["status"]) != (memory["memory_key"], memory["version"], memory["status"]):
        raise RuntimeError("서비스 API가 보는 지침이 DB와 다릅니다. RUNNER_DB_URL과 RUNNER_API_URL이 같은 환경인지 확인하세요.")


def save_outcome(memory: dict, outcome: dict) -> str:
    if outcome["validation"]["is_simulated"]:
        return "모의 검증이라 저장하지 않음"
    if outcome["validation"]["failed_calls"]:             # 키·크레딧·네트워크 문제는 지침이 나쁘다는 뜻이 아니다
        return f"분석 호출이 실패해 상태를 바꾸지 않음 ({memory['status']})"
    if outcome["status"] == memory["status"]:             # 확인 필요 → 확인 필요. 바뀐 게 없어 API가 409로 거절한다
        return f"상태 그대로 ({memory['status']})"
    result = call_api("PATCH", f"/correction-memories/{memory['id']}/status", outcome)
    retired = result.get("retired_memory_id")
    return f"{memory['status']} → {result['memory']['status']}" + (f", 쓰던 지침 #{retired} 폐기" if retired else "")


# ---------------------------------------------------------------------------
# 명령어
# ---------------------------------------------------------------------------
def print_plan(plan: Plan):
    m = plan.memory
    print(f"지침 #{m['id']} {m['memory_key']} v{m['version']} ({m['status']})\n  {m['instruction']}")
    print(f"검증 공고 {len(plan.cases)}건 = 원래 틀린 공고 1 + 같은 오류 {plan.same_error}"
          f" + 비교군 {len(plan.cases) - 1 - plan.same_error}")
    for reason, count in plan.left_out.items():
        print(f"  제외 {count}건: {reason}")
    if plan.missing:
        print("아직 검증할 수 없음. 더 필요한 것: " + ", ".join(plan.missing))


def cmd_list(conn):
    rows = conn.execute("""SELECT id FROM correction_memories
                            WHERE status IN ('candidate', 'needs_review') AND field = %s ORDER BY id""",
                        (runner.FIELD,)).fetchall()
    if not rows:
        print("검증을 기다리는 지침이 없습니다.")
    for row in rows:
        try:
            print_plan(plan_validation(conn, row["id"]))
        except CannotValidate as e:
            print(f"지침 #{row['id']}: {e}")
        print()


def cmd_validate(conn, a) -> int:
    plan = plan_validation(conn, a.memory_id, a.max_cases)
    print_plan(plan)
    if plan.missing:
        return 1
    if not a.run:
        print(f"계획만 확인했습니다. 실제로 하려면 --run (추출 AI를 최대 {len(plan.cases) * 2}번 호출)")
        return 0
    if a.extractor == "llm":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise CannotValidate("ANTHROPIC_API_KEY 환경변수가 없습니다. 흐름만 보려면 --extractor regex")
        check_api(plan.memory)
    outcome = run_validation(conn, plan, a.extractor)
    print(json.dumps(outcome, ensure_ascii=False, indent=2))   # 저장에 실패해도 돈 들인 결과가 화면에 남게 먼저 찍는다
    print("결과: " + save_outcome(plan.memory, outcome))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="교정 지침 후보 만들기와 검증")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("make", help="확정된 틀림 검토로 지침 후보 만들기 (실행기가 켜져 있으면 자동)")
    sub.add_parser("list", help="검증을 기다리는 지침과 모인 공고 수 보기")
    v = sub.add_parser("validate", help="지침 하나를 검증. --run이 없으면 계획만 보여 준다")
    v.add_argument("memory_id", type=int, help="지침 번호 (list로 확인)")
    v.add_argument("--run", action="store_true", help="실제로 분석을 돌리고 결과를 저장한다 (llm은 유료)")
    v.add_argument("--extractor", choices=runner.EXTRACTORS, default="llm",
                   help="regex: 키 없이 흐름만 확인. 모의 결과라 저장하지 않는다")
    v.add_argument("--max-cases", type=int, default=20, help="검증에 쓸 공고 수 상한 (공고마다 2번 호출)")
    a = p.parse_args(argv)
    if a.command == "validate" and a.max_cases < 3:
        p.error("--max-cases는 3 이상이어야 합니다 (원래 공고 + 같은 오류 + 비교군)")

    with psycopg.connect(os.environ.get("RUNNER_DB_URL", runner.DEFAULT_DB_URL),
                         row_factory=dict_row, autocommit=True) as conn:
        try:
            if a.command == "make":
                print(f"새 지침 후보 {len(make_candidates(conn))}개")
            elif a.command == "list":
                cmd_list(conn)
            else:
                return cmd_validate(conn, a)
        except (CannotValidate, RuntimeError) as e:
            print(f"[correction] {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
