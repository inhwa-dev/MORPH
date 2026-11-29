import json
from pathlib import Path
from datetime import datetime


def check_deadline(expected_deadline, extracted_deadline):
    expected = datetime.strptime(expected_deadline, "%Y-%m-%d %H:%M")

    if not extracted_deadline:
        return "확인 필요: 마감 일시 누락"

    try:
        extracted = datetime.strptime(extracted_deadline, "%Y-%m-%d %H:%M")
    except ValueError:
        return "확인 필요: 날짜와 시각을 모두 확인해야 함"

    if expected == extracted:
        return "마감 일시 일치"
    return "마감 일시 불일치"

def check_deadline_without_time(expected_date, extracted_deadline):
    try:
        extracted = datetime.fromisoformat(extracted_deadline.strip())
    except ValueError:
        return "확인 필요: 추출값 형식 확인"

    if extracted.date().isoformat() != expected_date:
        return "마감 날짜 불일치"

    if extracted_deadline.strip() != expected_date:
        return "마감 시각 근거 없음"

    return "마감 날짜 일치 (시각 미명시)"

if __name__ == "__main__":
    expected = "2026-03-13 16:00"
    extracted = "2026-03-13 23:59"

    record = {
        "notice_title": "2026년 서울 청년수당 모집",
        "source_url": "https://youth.seoul.go.kr/infoData/sprtInfo/view.do?key=2309130006&sprtInfoId=67991",
        "evidence": "신청기간 2026-03-06 ~ 2026-03-13 16 : 00",
        "expected_deadline": expected,
        "extracted_deadline": extracted,
        "is_simulated": True,
        "result": check_deadline(expected, extracted),
    }

    output_path = Path(__file__).with_name("deadline_review_sample.json")
    output_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"판정: {record['result']}")
    print(f"저장 완료: {output_path.name}")
    print(check_deadline_without_time("2026-06-30", "2026-06-30"))
    print(check_deadline_without_time("2026-06-30", "2026-06-30 23:59"))