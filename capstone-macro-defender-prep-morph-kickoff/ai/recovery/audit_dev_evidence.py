"""저장한 개발용 12건만 오프라인으로 대조한다. 지침 저장·검증 승인·모델 호출 없음."""
import argparse
import json
from pathlib import Path

from deadline_rules import classify_review_error, normalize_deadline, quote_in
from validate_correction import _check_answer


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def audit_dev(backup):
    directory = Path(backup) / "dev"
    answers = read_json(directory / "answers.json")
    if (not isinstance(answers, list) or len(answers) != 12
            or {r["id"] for r in answers} != {f"D{i:02}" for i in range(1, 13)}):
        raise ValueError("개발용 D01~D12 정답표를 확인하세요.")
    result = {"total": len(answers), "date_correct": 0, "fully_correct": 0, "issues": {}}
    for row in answers:
        key = row["id"]
        source = (directory / "cases" / (key + ".txt")).read_text(encoding="utf-8-sig")
        answer = read_json(Path(backup) / "plain" / (key + ".json"))
        expected = normalize_deadline(row["answer_deadline"])
        quote = row["answer_evidence"]
        if not quote_in(source, quote) or (expected is None and row["answer_deadline"] is not None):
            raise ValueError(f"{key}: 정답과 근거를 확인하세요.")
        # 결과 파일이나 날짜 키 누락을 정답 null로 간주하지 않는다.
        actual, date_ok, evidence_ok = _check_answer(answer, source, expected, quote)
        result["date_correct"] += int(date_ok)
        result["fully_correct"] += int(date_ok and evidence_ok)
        if not (date_ok and evidence_ok):
            error = classify_review_error(expected, actual, source=source,
                                          required_quote=quote, evidence=answer.get("evidence"))
            result["issues"][key] = error or "MANUAL_REVIEW"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True, help="dev와 plain이 있는 백업 폴더")
    args = parser.parse_args()
    try:
        result = audit_dev(args.backup)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"마감일 일치: {result['date_correct']}/{result['total']}")
    print(f"마감일+근거 일치: {result['fully_correct']}/{result['total']}")
    for key, error in result["issues"].items():
        print(f"{key}: {error}")
