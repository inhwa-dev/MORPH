import argparse
from datetime import datetime
from verify_reanalysis import verify_deadline
import json
from pathlib import Path


def select_instruction(candidate, field, error_type, *, allow_candidate=False):
    allowed = {"verified", "candidate"} if allow_candidate else {"verified"}

    if candidate["status"] not in allowed:
        return None

    if candidate["field"] == field and candidate["error_type"] == error_type:
        return candidate["instruction"]

    return None

def select_verified_memories(memories, field, context):
    selected = []

    for memory in memories:
        if memory.get("status") != "verified" or memory.get("field") != field:
            continue

        scope = memory.get("scope")
        if not isinstance(scope, dict):
            continue

        matches = True
        for scope_key, context_key in (
            ("source_ids", "source_id"),
            ("document_types", "document_type"),
            ("condition_types", "condition_type"),
        ):
            if scope_key in scope:
                allowed_values = scope[scope_key]
                if (
                    context.get(context_key) is None
                    or not isinstance(allowed_values, list)
                    or context[context_key] not in allowed_values
                ):
                    matches = False
                    break
        if set(scope) - {
            "source_ids", "document_types", "condition_types", "structure_type"
        }:
            continue

        if "structure_type" in scope and (
            context.get("structure_type") is None
            or context["structure_type"] != scope["structure_type"]
        ):
            continue

        if matches:
            selected.append({
                "memory_key": memory["memory_key"],
                "version": memory["version"],
                "instruction": memory["instruction"],
            })

    return selected

def build_extraction_request(source_text, field, context, memories):
    return {
        "source_text": source_text,
        "field": field,
        "correction_memories": select_verified_memories(memories, field, context),
    }

def classify_deadline_error(expected, extracted):
    result = verify_deadline(expected, extracted)

    if result == "마감 시각 근거 없음":
        return "DEADLINE_TIME_MISMATCH"

    if result == "마감 날짜 불일치":
        return "DEADLINE_DATE_MISMATCH"

    if result == "마감 일시 불일치":
        expected_date = datetime.strptime(expected, "%Y-%m-%d %H:%M").date()
        extracted_date = datetime.strptime(extracted, "%Y-%m-%d %H:%M").date()
        if expected_date != extracted_date:
            return "DEADLINE_DATE_MISMATCH"
        return "DEADLINE_TIME_MISMATCH"

    return None

if __name__ == "__main__":
    folder = Path(__file__).parent
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--review", type=Path, help="검토 JSON 파일 경로")
    parser.add_argument(
        "--extraction-input", type=Path, help="새 공고와 교정 지침 목록을 담은 JSON 파일"
    )
    args = parser.parse_args()

    if args.extraction_input:
        data = json.loads(args.extraction_input.read_text(encoding="utf-8-sig"))
        request = build_extraction_request(
            data["source_text"], data["field"], data["context"], data["memories"]
        )
        print(json.dumps(request, ensure_ascii=False, indent=2))
        raise SystemExit(0)
    candidate = json.loads(
        (folder / "deadline_correction_candidate.json").read_text(encoding="utf-8")
    )
    review_path = args.review or folder / "deadline_review_sample.json"
    review = json.loads(review_path.read_text(encoding="utf-8-sig"))
    error_type = classify_deadline_error(
        review["expected_deadline"], review["extracted_deadline"]
    )
    instruction = select_instruction(
        candidate,
        "application_deadline",
        error_type,
        allow_candidate=args.test,
    )

    print(f"판단한 오류 유형: {error_type or '분류된 오류 없음'}")
    print(f"선택한 지침 후보: {instruction or '해당 지침 없음'}")

    if instruction:
        reanalysis_request = {
            "mode": "test",
            "source_url": review["source_url"],
            "source_text": review.get("source_text") or review["evidence"],
            "field": candidate["field"],
            "correction_instruction": instruction,
            "memory_key": candidate["memory_key"],
            "version": candidate["version"],
            "correction_status": candidate["status"],
        }

        if args.review:
            output_path = review_path.with_name(f"{review_path.stem}_reanalysis.json")
        else:
            output_path = folder / "deadline_reanalysis_sample.json"
        output_path.write_text(
            json.dumps(reanalysis_request, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"재분석 요청 저장: {output_path.name}")