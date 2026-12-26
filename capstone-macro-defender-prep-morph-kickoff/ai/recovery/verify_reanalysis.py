import sys
import json
from pathlib import Path

from deadline_rules import classify_deadline_error, normalize_deadline


def verify_deadline(expected, extracted):
    try:
        expected = normalize_deadline(expected)
        extracted = normalize_deadline(extracted)
    except ValueError:
        return "확인 필요: 날짜 또는 시각 형식 오류"
    if expected is None:
        return "확인 필요: 정답 미확정"
    error = classify_deadline_error(expected, extracted)
    if error is None:
        return "마감 날짜 일치 (시각 미명시)" if len(expected) == 10 else "마감 일시 일치"
    return {
        "DEADLINE_MISSING": "확인 필요: 마감 일시 누락",
        "DEADLINE_TIME_MISSING": "확인 필요: 마감 시각 누락",
        "DEADLINE_DATE_MISMATCH": "마감 날짜 불일치",
        "DEADLINE_TIME_MISMATCH": "마감 시각 근거 없음" if len(expected) == 10 else "마감 일시 불일치",
    }[error]


def verify_evidence(source_text, evidence):
    if not isinstance(evidence, str) or not evidence.strip():
        return "확인 필요: 근거 누락"

    source = " ".join(source_text.split())
    quote = " ".join(evidence.split())

    if quote in source:
        return "원문에 근거 문구 있음"
    return "확인 필요: 원문에서 근거 문구를 찾지 못함"

def verify_single_response(source_path, response_path, expected):
    source_text = source_path.read_text(encoding="utf-8-sig")
    response = json.loads(response_path.read_text(encoding="utf-8-sig"))

    if response.get("sample_file") != source_path.name:
        raise SystemExit("원문 파일과 응답 파일이 서로 맞지 않습니다.")

    deadline_result = verify_deadline(expected, response.get("application_deadline"))
    evidence_result = verify_evidence(source_text, response.get("evidence"))

    print("평가 공고:", response.get("notice_title", source_path.name))
    print("마감일 검증:", deadline_result)
    print("근거 검증:", evidence_result)
    deadline_ok = deadline_result in {
        "마감 일시 일치",
        "마감 날짜 일치 (시각 미명시)",
    }
    evidence_found = evidence_result == "원문에 근거 문구 있음"
    return deadline_ok and evidence_found

if __name__ == "__main__":
    if sys.argv[1:2] == ["--single"]:
        if len(sys.argv) != 5:
            raise SystemExit(
                '사용법: verify_reanalysis.py --single 원문.txt 응답.json "기대 마감일"'
            )
        passed = verify_single_response(
            Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
        )
        raise SystemExit(0 if passed else 1)

    sample_name = sys.argv[1] if len(sys.argv) > 1 else "deadline_evaluation_sample.json"
    sample_path = Path(__file__).with_name(sample_name)
    sample = json.loads(sample_path.read_text(encoding="utf-8"))

    print("평가 공고:", sample["notice_title"])
    expected = sample["expected_deadline"]

    mode = "manual_test"

    if len(sys.argv) > 2:
        response_path = sample_path.with_name(sys.argv[2])
        response = json.loads(response_path.read_text(encoding="utf-8"))

        if response["sample_file"] != sample_path.name:
            raise SystemExit("평가 공고와 응답 파일이 서로 맞지 않습니다.")

        before = response["without_instruction"]["application_deadline"]
        after = response["with_instruction"]["application_deadline"]
        mode = "simulated_response" if response["is_simulated"] else "analysis_response"
    else:
        before = input("지침 없이 받은 마감 일시: ").strip()
        after = input("지침을 넣고 받은 마감 일시: ").strip().strip()

    result = {
        "mode": mode,
        "sample_file": sample_path.name,
        "response_file": response_path.name if len(sys.argv) > 2 else None,
        "expected_deadline": expected,
        "before_deadline": before,
        "after_deadline": after,
        "before_result": verify_deadline(expected, before),
        "after_result": verify_deadline(expected, after),
    }
    correct_results = {
        "마감 일시 일치",
        "마감 날짜 일치 (시각 미명시)",
    }
    before_correct = result["before_result"] in correct_results
    after_correct = result["after_result"] in correct_results

    if after_correct and not before_correct:
        result["deadline_change"] = "정답으로 개선"
    elif before_correct and not after_correct:
        result["deadline_change"] = "정답에서 벗어남"
    elif before_correct and after_correct:
        result["deadline_change"] = "정답 유지"
    else:
        result["deadline_change"] = "둘 다 정답 확인 못 함"

    if len(sys.argv) > 2:
        for prefix, key in (
            ("before", "without_instruction"),
            ("after", "with_instruction"),
        ):
            evidence = response[key].get("evidence")
            result[f"{prefix}_evidence_result"] = verify_evidence(
                sample["source_text"], evidence
            )
            deadline_ok = result[f"{prefix}_result"] in correct_results
            evidence_found = (
                result[f"{prefix}_evidence_result"] == "원문에 근거 문구 있음"
            )
            result[f"{prefix}_review_status"] = (
                "기본 검사 통과" if deadline_ok and evidence_found else "확인 필요"
            )

    run_name = response_path.stem if len(sys.argv) > 2 else "manual"
    output_path = sample_path.with_name(
        f"{sample_path.stem}__{run_name}_result.json"
    )
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print("지침 적용 전:", result["before_result"])
    print("지침 적용 후:", result["after_result"])
    print("저장 완료:", output_path.name)
    print("마감일 비교:", result["deadline_change"])

    
        