"""확정 검토에서 마감일 교정 후보를 만든다. DB 저장/활성화/AI 호출은 하지 않는다."""
import argparse
import json
import sys
from pathlib import Path

from deadline_rules import classify_review_error, normalize_deadline


# 개별 공고의 정답, 검토자가 쓴 자유 문장 등은 다른 공고의 지침으로 복사하지 않는다.
INSTRUCTIONS = {
    "EVIDENCE_MISSING": (
        "마감일이 명시되면 이를 뒷받침하는 신청 마감 문구를 원문 그대로 evidence에 인용한다. "
        "신청 마감이 예산 소진·정원 충원 조건이거나 미정·취소 상태로 새 마감일이 없으면 "
        "application_deadline은 null로 두되, 그 이유가 명시된 문장도 그대로 evidence에 인용한다. "
        "다른 일정의 날짜를 대신 쓰지 않는다. 뒷받침하는 문구가 전혀 없으면 빈 문자열을 반환한다."
    ),
    "DEADLINE_DATE_MISMATCH": (
        "신청·접수 종료일을 공고일, 접수 시작일, 발표일과 구분한다. "
        "변경 공고라면 변경 전이 아닌 변경 후의 신청 마감 날짜를 인용한다."
    ),
    "DEADLINE_TIME_MISMATCH": (
        "신청 마지막 날짜에 명시된 마감 시각만 사용한다. 시작 시각을 가져오거나 "
        "23:59 등으로 추정하지 않는다. 시각이 없으면 YYYY-MM-DD만 반환한다."
    ),
    "DEADLINE_MISSING": (
        "본문과 제공된 첨부 텍스트에서 신청·접수 기간의 끝을 다시 찾는다. "
        "줄바꿈된 표와 변경 문구도 확인하고, 근거가 없으면 null을 반환한다."
    ),
    "DEADLINE_TIME_MISSING": (
        "신청 마감 날짜 뒤의 요일, 공백, 줄바꿈을 지나 명시된 종료 시각을 확인한다. "
        "시각이 명시된 경우에만 HH:MM을 포함하고 해당 원문을 인용한다."
    ),
}


def build_candidate(review, condition, *, review_id, source_id, version, source_text=None):
    """저장된 검토와 검토 당시 조건을 받는다. 반환값은 POST 본문 또는 None."""
    if not isinstance(review, dict) or not isinstance(condition, dict):
        raise ValueError("review와 condition은 객체여야 합니다.")
    if review.get("verdict") != "wrong" or review.get("result_status") != "rejected":
        return None
    if condition.get("type") != "period":
        return None
    if any(type(n) is not int or n < 1 for n in (review_id, source_id, version)):
        raise ValueError("review_id, source_id, version은 양의 정수여야 합니다.")
    if type(condition.get("condition_id")) is not int or condition["condition_id"] < 1:
        raise ValueError("원래 추출 조건의 condition_id가 필요합니다.")
    if condition["condition_id"] != review.get("extraction_condition_id"):
        raise ValueError("검토와 추출 조건의 번호가 다릅니다.")
    if "value" not in condition:
        raise ValueError("추출값 누락과 명시적인 null은 다릅니다.")
    expected = normalize_deadline(review.get("correct_value"))
    actual = normalize_deadline(condition["value"])
    evidence = condition.get("evidence")
    if isinstance(evidence, dict):
        if "quote" not in evidence:
            return None
        evidence = evidence["quote"]
    # 정답을 명시적으로 검토하고, 서버가 준 원문에서 인용을 확인한 경우만 학습한다.
    evidence_review = review.get("error_type") == "EVIDENCE_MISSING"
    if evidence_review:
        if "correct_value" not in review or "evidence" not in condition:
            return None
        if ((expected is None and review["correct_value"] is not None)
                or (actual is None and condition["value"] is not None)):
            return None
    error = classify_review_error(
        expected, actual, source=source_text, evidence=evidence,
        required_quote=review.get("correct_evidence_quote") if evidence_review else None,
    )
    if error is None:
        return None
    if review.get("error_type") != error:
        raise ValueError(f"검토 유형과 계산한 오류 유형({error})이 달라 확인이 필요합니다.")

    return {
        "memory_key": f"source-{source_id}-{error.lower().replace('_', '-')}",
        "version": version,
        "status": "candidate",
        "source_review_id": review_id,
        "field": "application_deadline",
        "error_type": error,
        "applies_when": "같은 출처의 공고에서 신청 기간의 마감일을 읽을 때",
        "scope": {"source_ids": [source_id], "condition_types": ["period"]},
        "instruction": INSTRUCTIONS[error],
    }


def demo_input():
    """화면 입력을 흉내 낸 가상 번호다. 서버에 전송하지 않는다."""
    return {
        "review_id": 1, "source_id": 22, "version": 1,
        "review": {
            "extraction_condition_id": 27, "verdict": "wrong", "result_status": "rejected",
            "correct_value": {"end": "2026-11-28"},
            "error_type": "DEADLINE_TIME_MISMATCH",
            "reason": "마감 시각이 원문에 없음",
        },
        "condition": {"condition_id": 27, "type": "period", "value": {"end": "2026-11-28 23:59"}},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--demo", action="store_true", help="가상 검토로 후보 생성")
    inputs.add_argument("--input", help="검토와 원래 조건을 담은 JSON 파일, - 는 표준 입력")
    args = parser.parse_args()
    try:
        if args.demo:
            data = demo_input()
        else:
            raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
            data = json.loads(raw.decode("utf-8-sig"))
        candidate = build_candidate(**data)
    except (TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(candidate, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
