import sys
from datetime import datetime
from check_deadline import check_deadline
import json
from pathlib import Path


def select_instruction(candidate, field, error_type, *, allow_candidate=False):
    allowed = {"verified", "candidate"} if allow_candidate else {"verified"}

    if candidate["status"] not in allowed:
        return None

    if candidate["field"] == field and candidate["error_type"] == error_type:
        return candidate["instruction"]

    return None

def classify_deadline_error(expected, extracted):
    if check_deadline(expected, extracted) != "마감 일시 불일치":
        return None

    expected_date = datetime.strptime(expected, "%Y-%m-%d %H:%M").date()
    extracted_date = datetime.strptime(extracted, "%Y-%m-%d %H:%M").date()

    if expected_date != extracted_date:
        return "DEADLINE_DATE_MISMATCH"
    return "DEADLINE_TIME_MISMATCH"

if __name__ == "__main__":
    folder = Path(__file__).parent
    candidate = json.loads(
        (folder / "deadline_correction_candidate.json").read_text(encoding="utf-8")
    )
    review = json.loads(
        (folder / "deadline_review_sample.json").read_text(encoding="utf-8")
    )

    error_type = classify_deadline_error(
        review["expected_deadline"], review["extracted_deadline"]
    )
    instruction = select_instruction(
        candidate,
        "application_deadline",
        error_type,
        allow_candidate="--test" in sys.argv[1:],
    )

    print(f"판단한 오류 유형: {error_type or '분류된 오류 없음'}")
    print(f"선택한 지침 후보: {instruction or '해당 지침 없음'}")

    if instruction:
        reanalysis_request = {
            "mode": "test",
            "source_url": review["source_url"],
            "source_text": review["evidence"],
            "field": candidate["field"],
            "correction_instruction": instruction,
            "correction_status": candidate["status"],
        }

        output_path = folder / "deadline_reanalysis_sample.json"
        output_path.write_text(
            json.dumps(reanalysis_request, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"재분석 요청 저장: {output_path.name}")