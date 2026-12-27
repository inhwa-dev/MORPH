import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner import extract_with_regex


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
