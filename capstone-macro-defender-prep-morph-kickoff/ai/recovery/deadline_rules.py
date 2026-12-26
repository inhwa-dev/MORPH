"""검토 API의 기간 객체와 분석기의 마감일 문자열을 같은 기준으로 비교한다."""
import re
from datetime import datetime


def normalize_deadline(value):
    """명시적 null과 잘못된 형식을 구분한다. start는 마감 판정에 쓰지 않는다."""
    if isinstance(value, dict):
        if "end" not in value:
            raise ValueError("기간 객체에 end가 없습니다.")
        value = value["end"]
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("마감일은 문자열 또는 null이어야 합니다.")
    value = value.strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}( [0-9]{2}:[0-9]{2})?", value):
        raise ValueError("마감일 형식은 YYYY-MM-DD 또는 YYYY-MM-DD HH:MM입니다.")
    datetime.fromisoformat(value)  # 윤년, 존재하지 않는 날짜, 24:00 등도 검사
    return value


def classify_deadline_error(expected, extracted):
    """정답 미확정/분류 불가/일치는 None. 후보 생성 전에는 입력 검사를 별도로 한다."""
    try:
        expected = normalize_deadline(expected)
        extracted = normalize_deadline(extracted)
    except ValueError:
        return None
    if expected is None or expected == extracted:
        return None
    if extracted is None:
        return "DEADLINE_MISSING"
    if expected[:10] != extracted[:10]:
        return "DEADLINE_DATE_MISMATCH"
    if len(extracted) == 10:
        return "DEADLINE_TIME_MISSING"
    return "DEADLINE_TIME_MISMATCH"


def quote_in(text, quote):
    """원문 대조에서는 공백 차이만 허용한다."""
    return (isinstance(text, str) and isinstance(quote, str) and bool(quote.strip())
            and " ".join(quote.split()) in " ".join(text.split()))


def classify_review_error(expected, actual, *, source, required_quote, evidence):
    """검토로 확정된 값만 비교한다. null 자체는 오류도 근거 누락도 아니다."""
    expected = normalize_deadline(expected)
    actual = normalize_deadline(actual)
    if expected != actual:
        return classify_deadline_error(expected, actual)
    missing = evidence is None or (isinstance(evidence, str) and not evidence.strip())
    if missing and quote_in(source, required_quote):
        return "EVIDENCE_MISSING"
    return None
