"""교정 전후의 마감일과 근거를 비교한다. 후보 저장 및 상태 변경은 호출자가 담당한다."""
import argparse
import json

from deadline_rules import classify_review_error, normalize_deadline, quote_in as _quote_in
from generate_correction import INSTRUCTIONS, build_candidate, demo_input


def _check_answer(value, source, expected, gold_quote):
    if not isinstance(value, dict) or "application_deadline" not in value:
        raise ValueError("응답의 마감일 키 누락")
    deadline = value["application_deadline"]
    if deadline is not None and (not isinstance(deadline, str) or not deadline.strip()):
        raise ValueError("응답은 마감일 문자열 또는 명시적 null이어야 합니다.")
    deadline = normalize_deadline(deadline)
    quote = value.get("evidence")
    if not gold_quote:
        evidence_ok = quote is None or quote == ""
    else:
        evidence_ok = _quote_in(source, quote) and _quote_in(quote, gold_quote)
    return deadline, deadline == expected, evidence_ok


def _prepare(candidate, cases):
    if (candidate.get("status") not in ("candidate", "needs_review")
            or candidate.get("field") != "application_deadline"
            or candidate.get("error_type") not in INSTRUCTIONS
            or not isinstance(candidate.get("instruction"), str)
            or not candidate["instruction"].strip()):
        raise ValueError("검증 가능한 신청 마감일 후보가 아닙니다.")
    scope = candidate["scope"]
    if not isinstance(scope, dict) or set(scope) != {"source_ids", "condition_types"}:
        raise ValueError("출처 및 기간 범위를 확인하세요.")
    sources = scope["source_ids"]
    if (not isinstance(sources, list) or len(sources) != 1 or type(sources[0]) is not int
            or sources[0] <= 0 or scope["condition_types"] != ["period"]):
        raise ValueError("출처 한 곳의 신청 기간만 검증할 수 있습니다.")
    if not isinstance(cases, list) or not cases:
        raise ValueError("검증 공고가 없습니다.")
    if (not isinstance(candidate["memory_key"], str) or not candidate["memory_key"].strip()
            or type(candidate["version"]) is not int or candidate["version"] <= 0
            or type(candidate["source_review_id"]) is not int or candidate["source_review_id"] <= 0):
        raise ValueError("지침 이름·버전·검토 번호를 확인하세요.")
    if (type(cases[0]["review_id"]) is not int
            or cases[0]["review_id"] != candidate["source_review_id"]):
        raise ValueError("첫 번째 공고의 검토 번호가 후보와 다릅니다.")
    ids, texts = set(), set()
    for case in cases:
        key, text = case["id"], case["source_text"]
        if not isinstance(key, str) or not key.strip() or not isinstance(text, str):
            raise ValueError("공고 ID와 원문을 확인하세요.")
        normalized = " ".join(text.split())
        if key.strip() in ids or normalized in texts:
            raise ValueError("공고 ID 또는 원문 중복")
        ids.add(key.strip())
        texts.add(normalized)
        if (type(case["source_id"]) is not int or case["source_id"] not in sources
                or case["condition_type"] != "period"):
            raise ValueError("후보와 공고의 적용 범위가 다릅니다.")
        expected = normalize_deadline(case["answer_deadline"])
        quote = case["answer_evidence"]
        if expected is None and case["answer_deadline"] is not None:
            raise ValueError("마감일 없음은 명시적 null만 허용합니다.")
        if not isinstance(quote, str) or ((expected or normalized or quote) and not _quote_in(text, quote)):
            raise ValueError("정답 근거가 원문에 없습니다.")


def validate_candidate(candidate, cases, *, extract, simulated=True):
    """첫 사례는 원래 오류 공고, 이후는 독립 비교군. extract(text, instruction) 주입.

    기본값은 모의 검사다. 실제 요청을 수행하는 신뢰된 호출자만 simulated=False로 호출한다.
    다음 상태와 검증 기록을 반환할 뿐 저장된 후보는 수정하지 않는다.
    """
    report = {
        "regression_passed": False, "checked_case_ids": [], "is_simulated": simulated is not False,
        "fixed": [], "preserved": [], "regressions": [], "unresolved": [],
    }

    def result(status, reason):
        if report["is_simulated"]:
            status, reason = "needs_review", "모의 검증: " + reason
        report["regression_passed"] = status == "verified"
        return {"status": status, "validation": report, "reason": reason}

    try:
        _prepare(candidate, cases)  # 한 건이라도 잘못된 경우 추출을 시작하지 않는다.
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return result("needs_review", f"검증 입력 확인 필요: {exc}")

    report.update(memory_key=candidate["memory_key"], version=candidate["version"],
                  source_review_id=candidate["source_review_id"])
    shorter_quotes = []
    for case in cases:
        key, text = case["id"], case["source_text"]
        expected = normalize_deadline(case["answer_deadline"])
        gold = case["answer_evidence"]
        try:
            # 지침만 달리하고 원문은 동일하게 사용한다. 정답이나 검토 내용은 전달하지 않는다.
            original = extract(text, None)
            before = _check_answer(original, text, expected, gold)
            corrected = extract(text, candidate["instruction"])
            after = _check_answer(corrected, text, expected, gold)
        except Exception as exc:
            # API 예외 원문에는 민감한 정보가 포함될 수 있다.
            return result("needs_review", f"{key}: 재분석 확인 필요 ({type(exc).__name__})")
        report["checked_case_ids"].append(key)
        _, date_ok, quote_ok = before
        _, new_date_ok, new_quote_ok = after
        error = classify_review_error(expected, before[0], source=text,
                                      required_quote=gold, evidence=original.get("evidence"))
        # 검토한 문장의 일부만 인용한 경우 문맥이 충분한지 사람이 판단한다.
        # 원문에 있다는 이유만으로 다른 일정의 문장까지 통과시키지는 않는다.
        short = corrected.get("evidence")
        if (date_ok and quote_ok and new_date_ok and not new_quote_ok
                and _quote_in(text, short) and _quote_in(gold, short)):
            shorter_quotes.append(key)
            group = "unresolved"
        elif (date_ok and not new_date_ok) or (date_ok and quote_ok and not new_quote_ok):
            group = "regressions"
        elif not (new_date_ok and new_quote_ok):
            group = "unresolved"
        elif date_ok and quote_ok:
            group = "preserved"
        elif error == candidate["error_type"]:
            group = "fixed"
        else:
            group = "unresolved"
        report[group].append(key)

    if report["regressions"]:
        return result("rejected", "기존 정답 또는 근거가 훼손됐습니다.")
    if shorter_quotes:
        return result("needs_review", "짧아진 인용이 마감 조건을 충분히 설명하는지 확인하세요.")
    if cases[0]["id"] not in report["fixed"]:
        return result("needs_review", "원래 오류가 재현되고 개선됐는지 확인하세요.")
    has_control = any(c["id"] in report["preserved"] and c["answer_deadline"] is not None
                      for c in cases)
    if report["unresolved"] or len(report["fixed"]) < 2 or not has_control:
        return result("needs_review", "별도 공고에서 같은 오류의 개선과 기존 정답 유지가 모두 필요합니다.")
    return result("verified", "원래 오류와 별도 사례 개선, 기존 정답 및 원문 근거 유지")


def demo():
    """실제 분석이나 상태 변경 없이 세 가지 상황을 재현한다."""
    candidate = build_candidate(**demo_input())
    cases = []
    for key, deadline in (("original", "2026-11-28"), ("new", "2026-12-04"),
                          ("control", "2026-12-18 18:00")):
        quote = "신청 마감: " + deadline
        cases.append({"id": key, "source_id": 22, "condition_type": "period",
                      "source_text": quote, "answer_deadline": deadline, "answer_evidence": quote})

    cases[0]["review_id"] = candidate["source_review_id"]

    def mock_extract(text, instruction):
        end = text.split(": ", 1)[1]
        if not instruction and len(end) == 10:
            end += " 23:59"
        if instruction and scenario == "regression" and len(end) > 10:
            end = end[:10]
        return {"application_deadline": end, "evidence": text}

    for scenario in ("improvement", "regression", "insufficient"):
        sample = cases[:1] if scenario == "insufficient" else cases
        outcome = validate_candidate(candidate, sample, extract=mock_extract)
        print(scenario, json.dumps(outcome, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True, action="store_true", help="모의 검증만 실행")
    parser.parse_args()
    demo()
