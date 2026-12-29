"""AI 없이 '규칙(정규식)'만으로 마감일을 뽑아 보는 비교용 코드.

사용법:
    python baseline_regex.py cases baseline_out

생각 순서:
  1) '신청기간', '모집기간' 같은 열쇠말이 있는 줄을 찾는다.
  2) 그 줄에서 '~' 뒤쪽(기간의 끝) 글자를 본다.
  3) 거기서 날짜(월·일)와 시각을 찾고, 연도가 없으면 앞쪽 글자에서 가져온다.
이 규칙은 위 사례들을 보고 만든 것이라, 처음 보는 공고에서는 더 많이 틀릴 수 있다.
"""
import json
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

APPLICATION_KEYS = (
    "신청기간", "신청 기간", "접수기간", "접수 기간", "신청접수",
    "접수마감", "접수 마감", "신청마감", "신청 마감",
    "제출 기한", "제출기한",
)
KEYS = (*APPLICATION_KEYS, "모집기간", "모집:")
RANGE = re.compile(r"[~∼～–—]|(?<!\s)(?<!UTC)(?<!GMT)\s+-\s+", re.IGNORECASE)
DATE = re.compile(
    r"(?<!\d)(?:(?P<iso_year>\d{4})-(?P<iso_month>\d{1,2})-(?P<iso_day>\d{1,2})"
    r"|(?:(?P<year>\d{4})\s*[./년]\s*)?(?P<month>\d{1,2})\s*[./월]\s*(?P<day>\d{1,2})\s*[./일]?)(?!\d)"
)
DAY_ONLY = re.compile(r"^\s*(\d{1,2})\s*일")
TIME = re.compile(
    r"^\s*(?:\([월화수목금토일](?:요일)?\)\s*)?"
    r"(?:(?P<midnight>자정)"
    r"(?:\s*(?:\(\s*24(?::00(?!\d)|\s*시(?!\s*\d{1,2}\s*분))\s*\)|24(?::00(?!\d)|\s*시(?!\s*\d{1,2}\s*분)))"
    r"|(?!\s*(?:[\(\[/,]\s*)?(?:오전|오후|AM|PM)?\s*\d{1,2}(?::\d{2}|\s*시)))"
    r"|(?:(?P<prefix>오전|오후|AM|PM)\s*)?"
    r"(?P<hour>\d{1,2})(?::(?P<colon_minutes>\d{2})(?!\d)|\s*시(?:\s*(?P<korean_minutes>\d{1,2})\s*분)?)"
    r"(?:\s*(?P<suffix>AM|PM)\b)?)",
    re.IGNORECASE,
)
EXTENSION = re.compile(r"(?:\(\s*※?\s*|\n\s*※\s*)([^()\n]+?까지)\s*연장(?:\s*\)|\s*$)")
PROSE_DEADLINE = re.compile(
    r"(?<!\d)\d{1,2}\s*월\s*\d{1,2}\s*일?\s*[~∼～–—]\s*\d{1,2}\s*일"
    r"(?:\s*(?:(?:오전|오후)?\s*\d{1,2}(?::\d{2}|\s*시(?:\s*\d{1,2}\s*분)?)"
    r"|자정(?:\s*(?:\(\s*24(?::00(?!\d)|\s*시(?!\s*\d{1,2}\s*분))\s*\)|24(?::00(?!\d)|\s*시(?!\s*\d{1,2}\s*분))))?))?\s*까지"
)
YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
KST = timezone(timedelta(hours=9))
ZONE = re.compile(
    r"중앙유럽(?:표준시|서머타임|하계시간)|한국\s*(?:표준시|시간)|"
    r"\b(?:UTC|GMT)(?:\s*[+-]\s*\d{1,2}(?::\d{2})?(?![\d:])|(?!\s*[+-]))"
    r"|\b(?:KST|CEST|CET)\b",
    re.IGNORECASE,
)
UNKNOWN_ZONE = re.compile(
    r"(?:현지|미국|동부|서부|중부|산악|중국|일본)\s*(?:표준시|시간)"
    r"|\b(?:EST|EDT|PST|PDT|JST|CST|ET|PT|EET|EEST|WET|BST)\b", re.IGNORECASE
)


def iter_key_text(text):
    """마감 후보 줄을 원문 순서로 돌려준다."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for key in KEYS:
            if key in line:
                rest = line[line.index(key) + len(key):]
                end = i + 1
                if not re.search(r"\d", rest) and end < len(lines):
                    line += " " + lines[end]
                    end += 1
                if end < len(lines) and EXTENSION.search("\n" + lines[end]):
                    line += "\n" + lines[end]
                    end += 1
                if end < len(lines) and (
                    ZONE.match(lines[end].lstrip(" (\t")) or UNKNOWN_ZONE.match(lines[end].lstrip(" (\t"))
                ):
                    line += " " + lines[end]
                yield line.strip(), key
                break


def convert_clock(end_date, clock, zone_text):
    if clock.group("midnight"):
        hour, minute = 24, 0
    else:
        prefix = clock.group("prefix")
        hour_text = clock.group("hour")
        colon_minutes = clock.group("colon_minutes")
        korean_minutes = clock.group("korean_minutes")
        suffix = clock.group("suffix")
        hour, minute = int(hour_text), int(colon_minutes or korean_minutes or 0)
        meridiem = (prefix or suffix or "").upper()
        if meridiem:
            if not 1 <= hour <= 12:
                raise ValueError("Invalid 12-hour clock")
            hour = hour % 12 + (12 if meridiem in ("오후", "PM") else 0)
        if hour > 24 or minute > 59 or (hour == 24 and minute):
            raise ValueError("Invalid clock")
    if UNKNOWN_ZONE.search(zone_text):
        raise ValueError("Ambiguous time zone")

    zones = {"".join(match[0].upper().split()) for match in ZONE.finditer(zone_text)}
    if len(zones) > 1 or not zones and re.search(r"\b(?:UTC|GMT)\s*[+-]", zone_text, re.IGNORECASE):
        raise ValueError("Conflicting or invalid time zone")
    zone = next(iter(zones), None)
    hours, minutes = 9, 0
    if zone in ("CET", "중앙유럽표준시"):
        hours = 1
    elif zone in ("CEST", "중앙유럽서머타임", "중앙유럽하계시간"):
        hours = 2
    elif zone in ("UTC", "GMT"):
        hours = 0
    elif zone and (offset := re.fullmatch(r"(?:UTC|GMT)([+-])(\d{1,2})(?::(\d{2}))?", zone)):
        sign = -1 if offset[1] == "-" else 1
        if int(offset[3] or 0) >= 60:
            raise ValueError("Invalid UTC offset")
        hours, minutes = sign * int(offset[2]), sign * int(offset[3] or 0)

    original_clock = datetime.combine(end_date, time(hour % 24, minute))
    if hour == 24:
        original_clock += timedelta(days=1)
    original_clock = original_clock.replace(tzinfo=timezone(timedelta(hours=hours, minutes=minutes)))
    return original_clock.astimezone(KST).replace(tzinfo=None).isoformat(sep=" ", timespec="minutes")


def parse_candidate(candidate, *, fallback_year=None):
    """Return original calendar day and normalized deadline, with any time in KST."""
    years = YEAR.findall(candidate)
    year_hint = years[0] if years else fallback_year
    extension = EXTENSION.search(candidate)
    full_candidate = candidate
    if extension:
        candidate = extension[1]
    parts = RANGE.split(candidate)
    right = parts[-1]
    m = DATE.search(right)
    if m:
        year = m["iso_year"] or m["year"] or year_hint
        month, day = m["iso_month"] or m["month"], m["iso_day"] or m["day"]
    elif len(parts) > 1 and (start := DATE.search(parts[-2])) and (m := DAY_ONLY.match(right)):
        year = start["iso_year"] or start["year"] or year_hint
        month, day = start["iso_month"] or start["month"], m[1]
    else:
        return None, None
    if not year:
        return None, None
    try:
        end_date = date(int(year), int(month), int(day))
        after_date = right[m.end():]
        clock = TIME.match(after_date)
        if not clock:
            return end_date, None
        zone_text = full_candidate if extension else right[:m.start()] + " " + after_date[clock.end():]
        return end_date, convert_clock(end_date, clock, zone_text)
    except (ValueError, OverflowError):
        return None, None


def extract_deadline(text):
    fallback_evidence = ""
    first_date = None
    evidence = ""
    for candidate, key in iter_key_text(text):
        if not fallback_evidence:
            fallback_evidence = candidate
        end_date, timed_deadline = parse_candidate(candidate)
        if end_date is None:
            continue
        if first_date is None:
            if timed_deadline is not None:
                return timed_deadline, candidate
            first_date, evidence = end_date, candidate
        if key in APPLICATION_KEYS and end_date == first_date and timed_deadline is not None:
            return timed_deadline, candidate
    if first_date is not None:
        return first_date.isoformat(), evidence

    for line in text.splitlines():
        if "신청" not in line and "접수" not in line:
            continue
        match = PROSE_DEADLINE.search(line)
        if match is None:
            continue
        years = set(YEAR.findall(line[:match.start()]))
        if len(years) != 1:
            continue
        end_date, timed_deadline = parse_candidate(match[0], fallback_year=years.pop())
        if end_date is not None:
            return timed_deadline or end_date.isoformat(), match[0]
    return None, fallback_evidence


def main():
    cases_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(exist_ok=True)
    for f in sorted(cases_dir.glob("*.txt")):
        deadline, evidence = extract_deadline(f.read_text(encoding="utf-8"))
        out = {"sample_file": f"{cases_dir.name}/{f.name}", "method": "regex",
               "application_deadline": deadline, "evidence": evidence}
        (out_dir / f"{f.stem}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{f.stem}: {deadline}")


if __name__ == "__main__":
    main()
