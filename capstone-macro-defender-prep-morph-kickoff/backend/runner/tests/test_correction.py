"""교정 지침 연결(correction.py) 테스트. 실행 방법과 규칙은 test_runner.py와 같다 (실제 PostgreSQL, 끝나면 지움).

AI는 부르지 않는다. 추출기를 가짜로 바꿔 "마감 시각이 없는 공고에 23:59를 붙이는 AI"를 흉내 낸다.
서비스 API도 가짜로 바꾼다(call_api). 실제 API와의 연결은 README의 순서로 확인한다.
"""
import sys
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import correction  # noqa: E402
import runner  # noqa: E402
import test_runner as base  # noqa: E402

DATE_ONLY = "신청 마감: 2026-11-28"


@pytest.fixture
def conn(monkeypatch):
    with psycopg.connect(correction.os.environ.get("RUNNER_DB_URL", runner.DEFAULT_DB_URL),
                         row_factory=base.dict_row, autocommit=True) as c:
        clean(c)
        correction._seen.clear()
        yield c
        clean(c)


def clean(c):
    # 지침이 검토를 가리키므로 지침부터 지운다
    c.execute("""DELETE FROM correction_memories WHERE source_review_id IN (
                   SELECT r.id FROM condition_reviews r
                     JOIN extraction_conditions k ON k.id = r.extraction_condition_id
                     JOIN extraction_runs x ON x.id = k.extraction_run_id
                     JOIN notice_versions v ON v.id = x.notice_version_id
                     JOIN notices n ON n.id = v.notice_id JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s)""", (base.TEST_SOURCE,))
    base.cleanup(c)


def source(c):
    return c.execute("""INSERT INTO sources (organization_name, board_name, list_url)
                        VALUES ('테스트', '테스트', %s) RETURNING id""", (base.TEST_SOURCE,)).fetchone()["id"]


def notice(c, source_id, no, body, notice_id=None, version_no=1):
    if notice_id is None:
        notice_id = c.execute("""INSERT INTO notices (source_id, original_no, detail_url)
                                 VALUES (%s, %s, %s) RETURNING id""",
                              (source_id, f"t-{no}", f"https://test-runner.invalid/{no}")).fetchone()["id"]
    version_id = c.execute("""INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, content_hash)
                              VALUES (%s, %s, '테스트', '<p></p>', %s, %s) RETURNING id""",
                           (notice_id, version_no, body, f"test-runner-{no}-{version_no}")).fetchone()["id"]
    return notice_id, version_id


def condition(c, version_id, end, quote):
    run_id = c.execute("""INSERT INTO extraction_runs (notice_version_id, status, started_at, finished_at)
                          VALUES (%s, 'completed', now(), now()) RETURNING id""", (version_id,)).fetchone()["id"]
    return c.execute("""INSERT INTO extraction_conditions (extraction_run_id, type, label, value, evidence_quote, status)
                        VALUES (%s, 'period', '신청 기간', %s, %s, 'candidate') RETURNING id""",
                     (run_id, runner.Jsonb({"end": end}) if end else None, quote)).fetchone()["id"]


def wrong(c, condition_id, answer, quote, error="DEADLINE_TIME_MISMATCH", status="rejected"):
    return c.execute("""INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status, error_type,
                                                       correct_value, correct_evidence_quote, reason)
                        VALUES (%s, 'wrong', %s, %s, %s, %s, '테스트') RETURNING id""",
                     (condition_id, status, error,
                      runner.Jsonb(answer) if answer is not None else None, quote)).fetchone()["id"]


def correct(c, condition_id):
    return c.execute("""INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status)
                        VALUES (%s, 'correct', 'verified') RETURNING id""", (condition_id,)).fetchone()["id"]


def wrong_notice(c, source_id, no, day):
    """시각이 없는 공고에 AI가 23:59를 붙였고, 사람이 틀림으로 확정한 상황"""
    body = f"신청 마감: 2026-11-{day}"
    notice_id, version_id = notice(c, source_id, no, body)
    cond = condition(c, version_id, f"2026-11-{day} 23:59", body)
    return notice_id, version_id, wrong(c, cond, {"end": f"2026-11-{day}"}, body)


def right_notice(c, source_id, no, day):
    body = f"신청 마감: 2026-12-{day} 18:00"
    _, version_id = notice(c, source_id, no, body)
    correct(c, condition(c, version_id, f"2026-12-{day} 18:00", body))
    return version_id


def ready(c):
    """검증할 수 있는 최소 구성: 원래 오류 1 + 같은 오류 1 + 비교군 1. (source_id, 지침 번호)"""
    source_id = source(c)
    wrong_notice(c, source_id, 1, 28)
    [memory_id] = correction.make_candidates(c)
    wrong_notice(c, source_id, 2, 21)
    right_notice(c, source_id, 3, 18)
    return source_id, memory_id


def fake_ai(monkeypatch, breaks_control=False):
    """지침이 없으면 23:59를 붙이고, 지침이 있으면 고치는 AI. 받은 지침을 기록해 돌려준다."""
    seen = []

    def extract(text, instruction):
        seen.append(instruction)
        end = text.split(": ", 1)[1]
        if len(end) == 10 and not instruction:
            end += " 23:59"
        if breaks_control and instruction:
            end = end[:10]
        return runner.Extracted(end, text, True, True, provider="anthropic", model="fake")
    monkeypatch.setitem(runner.EXTRACTORS, "llm", extract)
    return seen


def fake_api(monkeypatch):
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        return {"memory": {"status": body["status"]}, "retired_memory_id": None}
    monkeypatch.setattr(correction, "call_api", call)
    return calls


# --------------------------------------------------------------------------- 후보 만들기

def test_확정된_틀림_검토로_후보와_근거_공고를_저장한다(conn):
    source_id = source(conn)
    _, version_id, review_id = wrong_notice(conn, source_id, 1, 28)

    [memory_id] = correction.make_candidates(conn)

    m = conn.execute("SELECT * FROM correction_memories WHERE id = %s", (memory_id,)).fetchone()
    assert (m["status"], m["version"], m["error_type"], m["source_review_id"]) == (
        "candidate", 1, "DEADLINE_TIME_MISMATCH", review_id)
    assert m["scope"] == {"source_ids": [source_id], "condition_types": ["period"]}
    assert [r["notice_version_id"] for r in conn.execute(
        "SELECT notice_version_id FROM correction_memory_evidence WHERE correction_memory_id = %s", (memory_id,))] == [version_id]


def test_같은_오류가_또_나와도_같은_지침을_다시_만들지_않는다(conn):
    source_id = source(conn)
    wrong_notice(conn, source_id, 1, 28)
    assert len(correction.make_candidates(conn)) == 1
    wrong_notice(conn, source_id, 2, 21)
    assert correction.make_candidates(conn) == []
    correction._seen.clear()                                   # 실행기를 다시 켜도 마찬가지
    assert correction.make_candidates(conn) == []


def test_거절된_지침은_그_뒤에_새로_검토된_오류가_있을_때만_다시_만든다(conn):
    source_id = source(conn)
    wrong_notice(conn, source_id, 1, 28)
    wrong_notice(conn, source_id, 2, 21)
    [first] = correction.make_candidates(conn)
    conn.execute("UPDATE correction_memories SET status = 'rejected' WHERE id = %s", (first,))
    correction._seen.clear()
    assert correction.make_candidates(conn) == []               # 거절 전에 있던 검토로는 다시 만들지 않는다

    wrong_notice(conn, source_id, 3, 14)
    [second] = correction.make_candidates(conn)
    assert conn.execute("SELECT version, status FROM correction_memories WHERE id = %s",
                        (second,)).fetchone() == {"version": 2, "status": "candidate"}


def test_안_맞는_검토가_섞여도_나머지는_만든다(conn, capsys):
    source_id = source(conn)
    for no, answer, error in ((1, {"end": "2026-11-28"}, "DEADLINE_DATE_MISMATCH"),    # 유형이 안 맞음
                              (2, "3월 13일 16시", "DEADLINE_TIME_MISMATCH"),           # 옛 자유 문장 정답
                              (3, None, "DEADLINE_TIME_MISMATCH")):                    # 정답을 모름
        _, version_id = notice(conn, source_id, no, DATE_ONLY)
        wrong(conn, condition(conn, version_id, "2026-11-28 23:59", DATE_ONLY), answer, DATE_ONLY, error)
    wrong_notice(conn, source_id, 4, 21)

    assert len(correction.make_candidates(conn)) == 1
    assert capsys.readouterr().out.count("건너뜀") == 3
    correction.make_candidates(conn)
    assert "건너뜀" not in capsys.readouterr().out              # 같은 말을 계속 찍지 않는다


def test_확신_없는_검토와_뒤집힌_검토로는_만들지_않는다(conn):
    source_id = source(conn)
    _, v1 = notice(conn, source_id, 1, DATE_ONLY)
    wrong(conn, condition(conn, v1, "2026-11-28 23:59", DATE_ONLY), {"end": "2026-11-28"}, DATE_ONLY, status="needs_review")
    _, v2 = notice(conn, source_id, 2, DATE_ONLY)
    cond = condition(conn, v2, "2026-11-28 23:59", DATE_ONLY)
    wrong(conn, cond, {"end": "2026-11-28"}, DATE_ONLY)
    correct(conn, cond)                                         # 다시 보고 "맞음"으로 고침

    assert correction.make_candidates(conn) == []


def test_근거_누락_검토도_후보가_된다(conn):
    source_id = source(conn)
    _, version_id = notice(conn, source_id, 1, DATE_ONLY)
    wrong(conn, condition(conn, version_id, "2026-11-28", None), {"end": "2026-11-28"}, DATE_ONLY, "EVIDENCE_MISSING")

    [memory_id] = correction.make_candidates(conn)
    assert conn.execute("SELECT error_type FROM correction_memories WHERE id = %s",
                        (memory_id,)).fetchone()["error_type"] == "EVIDENCE_MISSING"


def test_후보_만들기가_실패해도_실행기는_계속_돈다(conn, monkeypatch):
    monkeypatch.setattr(correction, "make_candidates", lambda c: 1 / 0)
    assert correction.make_candidates_safely(conn) == []


# --------------------------------------------------------------------------- 검증할 공고 모으기

def test_공고가_모자라면_AI를_부르지_않고_무엇이_더_필요한지_알린다(conn, monkeypatch, capsys):
    source_id = source(conn)
    wrong_notice(conn, source_id, 1, 28)
    [memory_id] = correction.make_candidates(conn)
    seen = fake_ai(monkeypatch)

    assert correction.main(["validate", str(memory_id), "--run"]) == 1
    out = capsys.readouterr().out
    assert "같은 오류가 난 다른 공고 1건" in out and "맞게 읽은 공고 1건" in out
    assert seen == []


def test_검증_공고는_같은_출처의_확정된_공고만_한_번씩(conn):
    source_id, memory_id = ready(conn)
    # 같은 공고(1번)의 새 버전은 독립된 사례가 아니다
    n1 = conn.execute("SELECT id FROM notices WHERE source_id = %s AND original_no = 't-1'", (source_id,)).fetchone()["id"]
    _, v = notice(conn, source_id, 1, "신청 마감: 2026-11-30", notice_id=n1, version_no=2)
    correct(conn, condition(conn, v, "2026-11-30", "신청 마감: 2026-11-30"))
    # 다른 종류의 오류
    body = "신청 마감: 2026-11-10 / 발표: 2026-11-20"
    _, v = notice(conn, source_id, 5, body)
    wrong(conn, condition(conn, v, "2026-11-20", body), {"end": "2026-11-10"}, body, "DEADLINE_DATE_MISMATCH")
    # 근거가 원문에 없는 정답
    _, v = notice(conn, source_id, 6, "신청 마감: 2026-12-01")
    correct(conn, condition(conn, v, "2026-12-01", "원문에 없는 문장"))

    plan = correction.plan_validation(conn, memory_id)

    assert plan.missing == [] and (plan.same_error, plan.controls) == (1, 1)
    assert len(plan.cases) == 3
    assert plan.left_out == {"다른 종류의 오류": 1, "정답 근거 문장이 원문에 없음": 1}


def test_공고_수_상한을_지켜도_비교군은_남긴다(conn):
    source_id, memory_id = ready(conn)
    for no, day in ((7, 11), (8, 12), (9, 13)):
        wrong_notice(conn, source_id, no, day)
    plan = correction.plan_validation(conn, memory_id, max_cases=3)
    assert len(plan.cases) == 3 and plan.missing == []


def test_run을_붙이지_않으면_계획만_보여_준다(conn, monkeypatch, capsys):
    _, memory_id = ready(conn)
    seen = fake_ai(monkeypatch)
    assert correction.main(["validate", str(memory_id)]) == 0
    assert "최대 6번 호출" in capsys.readouterr().out and seen == []


# --------------------------------------------------------------------------- 검증 실행

def test_통과하면_검증됨을_요청하고_호출을_기록한다(conn, monkeypatch):
    _, memory_id = ready(conn)
    fake_ai(monkeypatch)
    calls = fake_api(monkeypatch)
    plan = correction.plan_validation(conn, memory_id)

    outcome = correction.run_validation(conn, plan, "llm")
    message = correction.save_outcome(plan.memory, outcome)

    [(method, path, body)] = calls
    assert (method, path, body["status"]) == ("PATCH", f"/correction-memories/{memory_id}/status", "verified")
    assert body["validation"]["regression_passed"] is True and body["validation"]["models"] == ["fake"]
    assert "candidate → verified" in message
    logs = conn.execute("""SELECT * FROM ai_call_logs WHERE task = 'validate_correction' AND related_type = 'correction_memory'
                            AND related_id = %s""", (memory_id,)).fetchall()
    assert len(logs) == 6 and {g["status"] for g in logs} == {"success"}


def test_맞던_공고를_망가뜨리면_거절을_요청한다(conn, monkeypatch):
    _, memory_id = ready(conn)
    fake_ai(monkeypatch, breaks_control=True)
    calls = fake_api(monkeypatch)
    plan = correction.plan_validation(conn, memory_id)
    correction.save_outcome(plan.memory, correction.run_validation(conn, plan, "llm"))
    assert calls[0][2]["status"] == "rejected"


def test_마감일은_맞고_근거만_짧아지면_거절이_아니라_확인_필요로_둔다(conn, monkeypatch):
    _, memory_id = ready(conn)

    def extract(text, instruction):
        end = text.split(": ", 1)[1]
        if len(end) == 10 and not instruction:
            end += " 23:59"
        evidence = end if instruction else text          # 지침이 있으면 "신청 마감: "을 빼고 날짜만 인용한다
        return runner.Extracted(end, evidence, True, True, provider="anthropic", model="fake")
    monkeypatch.setitem(runner.EXTRACTORS, "llm", extract)
    calls = fake_api(monkeypatch)
    plan = correction.plan_validation(conn, memory_id)
    message = correction.save_outcome(plan.memory, correction.run_validation(conn, plan, "llm"))
    assert calls[0][2]["status"] == "needs_review"
    assert "candidate → needs_review" in message
    assert correction.plan_validation(conn, memory_id).missing == []     # 거절과 달리 다시 검증할 수 있다


def test_모의_결과와_호출_실패는_상태를_바꾸지_않는다(conn, monkeypatch):
    _, memory_id = ready(conn)
    calls = fake_api(monkeypatch)
    plan = correction.plan_validation(conn, memory_id)

    assert "모의" in correction.save_outcome(plan.memory, correction.run_validation(conn, plan, "regex"))

    def no_credit(text, instruction):
        raise RuntimeError("credit balance is too low")
    monkeypatch.setitem(runner.EXTRACTORS, "llm", no_credit)
    assert "실패" in correction.save_outcome(plan.memory, correction.run_validation(conn, plan, "llm"))
    assert calls == []


def test_이미_쓰는_지침은_전후_양쪽에_넣고_같은_지침의_옛_버전은_교정_후에서_뺀다(conn, monkeypatch):
    source_id, memory_id = ready(conn)
    m = conn.execute("SELECT memory_key FROM correction_memories WHERE id = %s", (memory_id,)).fetchone()
    base.memory(conn, "test-runner-other", f'{{"source_ids": [{source_id}]}}')
    conn.execute("UPDATE correction_memories SET instruction = '[다른 지침]' WHERE memory_key = 'test-runner-other'")
    conn.execute("UPDATE correction_memories SET version = 2 WHERE id = %s", (memory_id,))
    old = base.memory(conn, m["memory_key"], f'{{"source_ids": [{source_id}]}}')
    conn.execute("UPDATE correction_memories SET instruction = '[옛 버전]' WHERE id = %s", (old,))
    seen = fake_ai(monkeypatch)
    try:
        correction.run_validation(conn, correction.plan_validation(conn, memory_id), "llm")
    finally:
        conn.execute("DELETE FROM correction_memories WHERE id = %s", (old,))

    before, after = seen[0], seen[1]
    assert "[다른 지침]" in before and "[옛 버전]" in before
    assert "[다른 지침]" in after and "[옛 버전]" not in after and "추정하지 않는다" in after


def test_판정이_끝났거나_검토가_뒤집힌_지침은_검증하지_않는다(conn):
    _, memory_id = ready(conn)
    cond = conn.execute("""SELECT r.extraction_condition_id AS id FROM correction_memories m
                             JOIN condition_reviews r ON r.id = m.source_review_id WHERE m.id = %s""", (memory_id,)).fetchone()["id"]
    correct(conn, cond)
    with pytest.raises(correction.CannotValidate, match="다시 검토"):
        correction.plan_validation(conn, memory_id)
    conn.execute("UPDATE correction_memories SET status = 'rejected' WHERE id = %s", (memory_id,))
    with pytest.raises(correction.CannotValidate, match="판정이 끝났"):
        correction.plan_validation(conn, memory_id)
