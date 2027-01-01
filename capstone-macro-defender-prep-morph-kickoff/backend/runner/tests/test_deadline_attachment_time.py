import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner import extract_with_regex


def test_submission_deadline_without_clock():
    line = "3) 제출 기한: 2026. 12. 31.(목)"
    result = extract_with_regex(line, None)
    assert result.deadline == "2026-12-31"
    assert result.evidence == line


def test_attachment_time_enriches_matching_deadline():
    more_precise = "신청기간 : 공고일 ~ 2026.2.22.(일) 24시까지"
    text = f"모집기간 : 2026년 1월 30일 ~ 2월 22일\n{more_precise}"
    result = extract_with_regex(text, None)
    assert result.deadline == "2026-02-23 00:00"
    assert result.evidence == more_precise
    assert result.evidence_in_source is True


def test_does_not_add_a_time_when_the_deadline_has_none():
    result = extract_with_regex("신청기간: 2026. 09. 14(월) ~ 09. 23(수)", None)
    assert result.deadline == "2026-09-23"


def test_does_not_use_a_timed_deadline_for_a_different_date():
    text = "모집기간: 2026.2.10. ~ 2026.2.22.\n신청기간: 2026.3.1. ~ 2026.3.3. 18:00"
    assert extract_with_regex(text, None).deadline == "2026-02-22"


def test_does_not_use_a_later_generic_recruitment_time():
    text = "신청기간: 2026.2.10. ~ 2026.2.22.\n후속 행사 모집기간: 2026.2.20. ~ 2026.2.22. 18:00"
    assert extract_with_regex(text, None).deadline == "2026-02-22"


@pytest.mark.parametrize(("text", "expected"), [
    ("신청기간: 2026년 12월 3일 오후 6시까지", "2026-12-03 18:00"),
    ("접수기간: 2026-12-01 ~ 2026-12-03 오전 12시 30분", "2026-12-03 00:30"),
    ("접수기간: 2026. 12. 1. ~ 12. 10. (※ 12. 17.까지 연장)", "2026-12-17"),
    ("2026년 청년 사업은 8월3∼14일 18시까지 온라인 신청을 받습니다.", "2026-08-14 18:00"),
    ("온라인 접수마감:\n2027. 2. 1.(월) 14:00까지\n(중앙유럽표준시 기준)", "2027-02-01 22:00"),
    ("신청마감: 2027-02-01 18:00 (UTC)", "2027-02-02 03:00"),
    ("신청마감: 2027-02-01 18:00 (현지 시간)", None),
    ("접수마감: (CET) 2027-02-01 14:00", "2027-02-01 22:00"),
    ("접수마감: 2027-02-01 14:00 (UTC - 05:00)", "2027-02-02 04:00"),
    ("접수마감: 2027-02-01 14:00 (UTC+05:99)", None),
    ("접수마감: 2027-02-01 14:00 (EET)", None),
    ("접수기간: 2027. 2. 1. ~ 2. 2. (※ 2. 5. 18:00까지 연장) (UTC)", "2027-02-06 03:00"),
    ("- 접수기간: 2024. 6. 17.(월) ~ 2024. 6. 23.(일) 자정까지", "2024-06-24 00:00"),
    ("접수기간: 2024년 6월 23일 자정(24:00)까지", "2024-06-24 00:00"),
    ("신청기간: 2024. 6. 17.(월) ~ 2024. 6. 23.(일) 자정(24시)까지", "2024-06-24 00:00"),
    ("신청기간: 2024. 6. 23.(일) 자정 24:00까지", "2024-06-24 00:00"),
    ("신청기간: 2024. 6. 23.(일) 자정(00:00)까지", "2024-06-23"),
    ("신청기간: 2024. 6. 23.(일) 자정(23:59)까지", "2024-06-23"),
    ("신청기간: 2024. 6. 23.(일) 자정 24시 30분까지", "2024-06-23"),
    ("접수기간: 2024. 6. 23. 자정 (UTC)", "2024-06-24 09:00"),
    ("접수기간: 2024. 6. 23. 자정 (현지 시간)", None),
    ("접수기간: 2024. 6. 1. ~ 6. 10. (※ 6. 23. 자정까지 연장)", "2024-06-24 00:00"),
    ("2024년 추가모집은 6월 17~23일 자정(24:00)까지 신청을 받습니다.", "2024-06-24 00:00"),
    ("2024년 추가모집은 6월 17~23일 자정까지 신청을 받습니다.", "2024-06-24 00:00"),
    ("■ 신청기간:\n2026. 10. 29.(목) ~ 11. 9.(월) 14시까지", "2026-11-09 14:00"),
])
def test_deadline_notation_and_timezone(text, expected):
    result = extract_with_regex(text, None)
    assert result.deadline == expected
    if expected:
        assert result.evidence_in_source is True


def test_attachment_midnight_enriches_matching_deadline():
    more_precise = "신청기간: 2024년 6월 23일 자정(24:00)까지"
    text = f"접수기간: 2024. 6. 17.(월) ~ 6. 23.(일)\n{more_precise}"
    result = extract_with_regex(text, None)
    assert result.deadline == "2024-06-24 00:00"
    assert result.evidence == more_precise
    assert result.evidence_in_source is True
