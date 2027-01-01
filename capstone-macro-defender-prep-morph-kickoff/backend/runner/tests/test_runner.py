"""실행기 테스트. 실제 PostgreSQL에 붙는다 (Flyway V1~V5 적용된 로컬 DB).

실행: backend/runner 폴더에서  python -m pytest tests
  - 테스트마다 자기 공고(가상 출처 test-runner.invalid)를 만들고, 끝나면 지운다.
  - 실행기는 자기 트랜잭션을 직접 커밋하므로 서비스 API 테스트처럼 되돌릴(rollback) 수 없다.
    그래서 만든 데이터를 끝에 지운다. 단, AI 호출 기록(ai_call_logs)은 DB 규칙상 지울 수 없어 남는다.
  - 다른 데이터의 대기 실행을 건드리지 않도록, 처리할 공고 버전을 지정해서 꺼낸다.
"""
import os
import sys
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runner  # noqa: E402

BODY = "청년 지원 공고 (테스트)\n신청 기간: 2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00"
TEST_SOURCE = "https://test-runner.invalid/board"


@pytest.fixture
def conn():
    with psycopg.connect(os.environ.get("RUNNER_DB_URL", runner.DEFAULT_DB_URL),
                         row_factory=dict_row, autocommit=True) as c:
        cleanup(c)
        yield c
        cleanup(c)


def cleanup(c):
    c.execute("""DELETE FROM extraction_runs WHERE notice_version_id IN (
                   SELECT v.id FROM notice_versions v JOIN notices n ON n.id = v.notice_id
                     JOIN sources s ON s.id = n.source_id WHERE s.list_url = %s)""", (TEST_SOURCE,))
    c.execute("DELETE FROM correction_memories WHERE memory_key LIKE 'test-runner-%%'")
    c.execute("""DELETE FROM notice_versions WHERE notice_id IN (
                   SELECT n.id FROM notices n JOIN sources s ON s.id = n.source_id WHERE s.list_url = %s)""",
              (TEST_SOURCE,))
    c.execute("DELETE FROM notices WHERE source_id IN (SELECT id FROM sources WHERE list_url = %s)", (TEST_SOURCE,))
    c.execute("DELETE FROM sources WHERE list_url = %s", (TEST_SOURCE,))


def make_notice(c, body=BODY, attachment_text=None):
    """공고 하나(버전 1) + 대기 중인 실행 하나를 만들고 (source_id, version_id, run_id)를 돌려준다."""
    source_id = c.execute("""INSERT INTO sources (organization_name, board_name, list_url)
                             VALUES ('테스트', '테스트', %s) RETURNING id""", (TEST_SOURCE,)).fetchone()["id"]
    notice_id = c.execute("""INSERT INTO notices (source_id, original_no, detail_url)
                             VALUES (%s, 't-1', 'https://test-runner.invalid/1') RETURNING id""",
                          (source_id,)).fetchone()["id"]
    version_id = c.execute("""INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, content_hash)
                              VALUES (%s, 1, '테스트', '<p></p>', %s, 'test-runner-hash') RETURNING id""",
                           (notice_id, body)).fetchone()["id"]
    if attachment_text is not None:
        c.execute("""INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext, source_url,
                                                     download_status, download_attempts, storage_key, file_hash,
                                                     size_bytes, downloaded_at, extracted_text, text_extracted_at)
                     VALUES (%s, 'file', '공고문.pdf', 'pdf', 'https://test-runner.invalid/a.pdf', 'downloaded', 1,
                             'test/a.pdf', 'test-runner-file', 100, now(), %s, now())""",
                  (version_id, attachment_text))
    run_id = queue(c, version_id)
    return source_id, version_id, run_id


def queue(c, version_id):
    return c.execute("INSERT INTO extraction_runs (notice_version_id) VALUES (%s) RETURNING id",
                     (version_id,)).fetchone()["id"]


def memory(c, key, scope="{}"):
    return c.execute("""INSERT INTO correction_memories (memory_key, version, status, error_type, field, instruction, scope, validation)
                        VALUES (%s, 1, 'verified', 'DEADLINE_TIME_MISMATCH', 'application_deadline', '시각을 붙이지 않는다.',
                                %s::jsonb, '{"test": true}') RETURNING id""", (key, scope)).fetchone()["id"]


def run_row(c, run_id):
    return c.execute("SELECT * FROM extraction_runs WHERE id = %s", (run_id,)).fetchone()


def conditions(c, run_id):
    return c.execute("SELECT * FROM extraction_conditions WHERE extraction_run_id = %s ORDER BY id", (run_id,)).fetchall()


def applied(c, run_id):
    return [r["correction_memory_id"] for r in
            c.execute("SELECT correction_memory_id FROM run_applied_memories WHERE extraction_run_id = %s", (run_id,))]


# ---------------------------------------------------------------------------

def test_대기_실행을_분석해_조건으로_저장하고_완료한다(conn):
    _, version_id, run_id = make_notice(conn)

    assert runner.process_one(conn, "regex", version_id) == run_id

    run = run_row(conn, run_id)
    assert run["status"] == "completed" and run["started_at"] and run["finished_at"]
    [cond] = conditions(conn, run_id)
    assert (cond["type"], cond["value"], cond["status"]) == ("period", {"end": "2026-11-28 18:00"}, "candidate")
    assert cond["evidence_attachment_id"] is None                      # 근거가 본문에 있음
    log = conn.execute("SELECT * FROM ai_call_logs WHERE related_type = 'extraction_run' AND related_id = %s",
                       (run_id,)).fetchone()
    assert log["status"] == "success" and log["model"] == "baseline_regex"


def test_검증된_지침은_적용_기록을_남기고_범위가_안_맞는_지침은_빼다(conn):
    source_id, version_id, run_id = make_notice(conn)
    fits = memory(conn, "test-runner-fits")
    other = memory(conn, "test-runner-other-source", f'{{"source_ids": [{source_id + 999999}]}}')

    runner.process_one(conn, "regex", version_id)

    # (DB에 원래 있던 다른 verified 지침도 범위가 맞으면 함께 적용될 수 있어 "포함 여부"로 확인)
    assert fits in applied(conn, run_id)            # → 서비스 API에서 이 실행은 교정 후(after)
    assert other not in applied(conn, run_id)


def test_근거가_첨부에만_있으면_그_첨부를_근거_위치로(conn):
    _, version_id, run_id = make_notice(conn, body="세부 일정은 첨부파일을 확인하세요.",
                                        attachment_text="모집기간 : 2026. 5. 27.(수) 10:00 ~ 5. 29.(금) 16:00")
    attachment_id = conn.execute("SELECT id FROM notice_attachments WHERE notice_version_id = %s",
                                 (version_id,)).fetchone()["id"]

    runner.process_one(conn, "regex", version_id)

    [cond] = conditions(conn, run_id)
    assert cond["value"] == {"end": "2026-05-29 16:00"}
    assert cond["evidence_attachment_id"] == attachment_id


def test_마감일을_못_찾으면_확인_필요로_남긴다(conn):
    _, version_id, run_id = make_notice(conn, body="상시 모집합니다.")

    runner.process_one(conn, "regex", version_id)

    assert run_row(conn, run_id)["status"] == "completed"
    [cond] = conditions(conn, run_id)
    assert cond["value"] is None
    assert (cond["status"], cond["review_reason"]) == ("needs_review", "원문에서 신청 마감일을 찾지 못함")


def test_추출이_실패하면_실패와_이유를_남긴다(conn, monkeypatch):
    _, version_id, run_id = make_notice(conn)

    def boom(text, instruction):
        raise RuntimeError("LLM 응답 없음")
    monkeypatch.setitem(runner.EXTRACTORS, "regex", boom)

    runner.process_one(conn, "regex", version_id)

    run = run_row(conn, run_id)
    assert run["status"] == "failed" and "LLM 응답 없음" in run["error_message"]
    assert conditions(conn, run_id) == []


def test_오래_멈춘_실행은_실패로_정리하고_늦게_온_결과는_버린다(conn):
    _, version_id, run_id = make_notice(conn)
    claimed = runner.claim(conn, version_id)
    conn.execute("UPDATE extraction_runs SET requested_at = now() - interval '31 minutes', started_at = now() - interval '30 minutes' WHERE id = %s", (run_id,))

    assert runner.recover_stale(conn, 10) >= 1
    assert run_row(conn, run_id)["status"] == "failed"

    # 멈췄던 실행기가 뒤늦게 결과를 내도 저장하지 않는다
    src = runner.build_source(conn, version_id)
    late = runner.extract_with_regex(src.text, None)
    assert runner.finish(conn, claimed, src, late, 0) is False
    assert conditions(conn, run_id) == []


def test_대기_중인_실행이_없으면_None(conn):
    _, version_id, run_id = make_notice(conn)
    runner.process_one(conn, "regex", version_id)

    assert runner.process_one(conn, "regex", version_id) is None


# ---------------------------------------------------------------------------
# 나이·거주지 (docs/handoff.md "마감일·나이·거주지 추출 결과")
# ---------------------------------------------------------------------------
BODY3 = "공고일 기준 서울시에 거주하는 만 19세 이상 39세 이하 청년\n신청 기간: 2027. 1. 5. 10:00 ~ 2027. 1. 20. 18:00"
AGE = {"value": {"min": 19, "max": 39}, "base_date": "notice_date", "evidence": "만 19세 이상 39세 이하"}
RESIDENCE = {"value": {"region": "서울특별시", "districts": None}, "evidence": "서울시에 거주하는"}


def fake_llm(monkeypatch, **more):
    """추출 AI의 extract()가 나이·거주지까지 돌려준 것처럼 한다."""
    monkeypatch.setattr(runner.extract_notice, "extract", lambda text, instruction=None: {
        "application_deadline": "2027-01-20 18:00", "evidence": "~ 2027. 1. 20. 18:00",
        "evidence_in_source": True, "format_ok": True, **more})


def by_type(c, run_id):
    return {x["type"]: x for x in conditions(c, run_id)}


def test_나이와_거주지를_마감일과_함께_저장한다(conn, monkeypatch):
    fake_llm(monkeypatch, age=AGE, residence=RESIDENCE)
    _, version_id, run_id = make_notice(conn, body=BODY3)

    runner.process_one(conn, "llm", version_id)

    conds = by_type(conn, run_id)
    assert set(conds) == {"period", "age", "residence"}
    age = conds["age"]
    assert (age["label"], age["value"], age["base_date"], age["evidence_quote"], age["status"]) == \
           ("나이", {"min": 19, "max": 39}, "notice_date", "만 19세 이상 39세 이하", "candidate")
    assert conds["residence"]["value"] == {"region": "서울특별시", "districts": None}
    assert conds["residence"]["status"] == "candidate"
    log = conn.execute("""SELECT output FROM ai_call_logs WHERE related_type = 'extraction_run' AND related_id = %s""",
                       (run_id,)).fetchone()
    assert log["output"]["age"]["value"] == {"min": 19, "max": 39}


def test_추출_AI가_마감일만_주면_지금처럼_마감일만_저장한다(conn, monkeypatch):
    fake_llm(monkeypatch)
    _, version_id, run_id = make_notice(conn, body=BODY3)
    runner.process_one(conn, "llm", version_id)
    assert set(by_type(conn, run_id)) == {"period"}


def test_못_찾은_조건과_제한_없음을_구분해_저장한다(conn, monkeypatch):
    fake_llm(monkeypatch, age={"value": None, "evidence": ""},
             residence={"value": {"unrestricted": True}, "evidence": "거주지 제한 없음"})
    _, version_id, run_id = make_notice(conn, body=BODY3 + "\n거주지 제한 없음")
    runner.process_one(conn, "llm", version_id)

    conds = by_type(conn, run_id)
    assert (conds["age"]["value"], conds["age"]["status"], conds["age"]["review_reason"]) == \
           (None, "needs_review", "원문에서 나이 조건을 찾지 못함")
    assert (conds["residence"]["value"], conds["residence"]["status"]) == ({"unrestricted": True}, "candidate")


def test_한_값으로_정할_수_없는_조건은_근거를_남기고_확인_필요로_둔다(conn, monkeypatch):
    text = "서울시에 거주하거나 서울 소재 직장에 다니는 청년"
    fake_llm(monkeypatch, residence={"value": None, "evidence": text})
    _, version_id, run_id = make_notice(conn, body=text)
    runner.process_one(conn, "llm", version_id)
    cond = by_type(conn, run_id)["residence"]
    assert (cond["value"], cond["evidence_quote"], cond["review_reason"]) == (None, text, "거주지 조건을 한 값으로 정하지 못함")


def test_근거가_원문에_없으면_확인_필요로_남긴다(conn, monkeypatch):
    fake_llm(monkeypatch, age={**AGE, "evidence": "만 65세 이상"}, residence={**RESIDENCE, "evidence": ""})
    _, version_id, run_id = make_notice(conn, body=BODY3)
    runner.process_one(conn, "llm", version_id)

    conds = by_type(conn, run_id)
    assert conds["age"]["review_reason"] == "근거 문장이 원문에 없음"
    assert conds["residence"]["review_reason"] == "근거 문장이 없음"


@pytest.mark.parametrize("type_, item", [
    ("age", {"value": {"min": "19세", "max": None}, "evidence": "만 19세"}),
    ("age", {"value": {"min": 39, "max": 19}, "evidence": "만 19세"}),
    ("age", {"value": {"min": None, "max": None}, "evidence": "만 19세"}),
    ("age", {"value": {"min": True}, "evidence": "만 19세"}),
    ("age", {"value": "19~39", "evidence": "만 19세"}),
    ("age", "만 19세"),
    ("residence", {"value": {"region": None}, "evidence": "서울시"}),
    ("residence", {"value": {"region": "서울", "districts": "강남구"}, "evidence": "서울시"}),
    ("residence", {"value": {"region": ["서울", "경기"]}, "evidence": "서울시"}),
])
def test_모양이_어긋난_값은_실행을_실패시키지_않고_확인_필요로_남긴다(conn, monkeypatch, type_, item):
    fake_llm(monkeypatch, **{type_: item})
    _, version_id, run_id = make_notice(conn, body=BODY3)
    runner.process_one(conn, "llm", version_id)

    assert run_row(conn, run_id)["status"] == "completed"
    cond = by_type(conn, run_id)[type_]
    assert cond["status"] == "needs_review" and "모양이 올바르지 않음" in cond["review_reason"]


def test_근거가_첨부에만_있으면_첨부_번호를_남긴다(conn, monkeypatch):
    fake_llm(monkeypatch, age=AGE)
    _, version_id, run_id = make_notice(conn, body="붙임 참고", attachment_text="지원 대상: 만 19세 이상 39세 이하")
    runner.process_one(conn, "llm", version_id)
    attachment_id = conn.execute("SELECT id FROM notice_attachments WHERE notice_version_id = %s", (version_id,)).fetchone()["id"]
    assert by_type(conn, run_id)["age"]["evidence_attachment_id"] == attachment_id
