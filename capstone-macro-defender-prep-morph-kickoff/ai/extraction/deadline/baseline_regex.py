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
from datetime import date, timedelta
from pathlib import Path

APPLICATION_KEYS = ("신청기간", "신청 기간", "접수기간", "접수 기간", "신청접수")
KEYS = (*APPLICATION_KEYS, "모집기간", "모집:")
RANGE = re.compile(r"[~∼-]")                      # 기간을 나누는 기호
DATE = re.compile(r"(?:(\d{4})\s*[.년]\s*)?(\d{1,2})\s*[.월]\s*(\d{1,2})\s*[.일]?")
TIME_COLON = re.compile(r"(\d{1,2}):(\d{2})")      # 23:59
TIME_SI = re.compile(r"(\d{1,2})\s*시")            # 17시


def iter_key_text(text):
    """마감 후보 줄을 원문 순서로 돌려준다."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for key in KEYS:
            if key in line:
                rest = line[line.index(key) + len(key):]
                if not re.search(r"\d", rest) and i + 1 < len(lines):
                    line += " " + lines[i + 1]
                yield line.strip(), key
                break


def parse_candidate(candidate):
    parts = RANGE.split(candidate)
    right = parts[-1] if len(parts) > 1 else candidate   # 기간의 끝 쪽
    m = DATE.search(right)
    if not m:
        return None, None                         # 날짜가 없음 (예: 상시 접수)
    year = m.group(1)
    if not year:                                     # 연도가 없으면 앞쪽에서 가져옴
        y = re.search(r"(20\d\d)", candidate)
        year = y.group(1) if y else None
    if not year:
        return None, None
    try:
        end_date = date(int(year), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None, None

    after_date = right[m.end():]
    colon = TIME_COLON.search(after_date)
    hour_only = TIME_SI.search(after_date)
    if colon:
        hour, minute = int(colon.group(1)), int(colon.group(2))
    elif hour_only:
        hour, minute = int(hour_only.group(1)), 0
    else:
        return end_date, None
    if hour == 24 and minute == 0 and end_date < date.max:
        return end_date, f"{end_date + timedelta(days=1)} 00:00"
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return end_date, f"{end_date} {hour:02d}:{minute:02d}"
    return end_date, None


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
        # 같은 종료일의 신청·접수 원문에 시각이 있을 때만 날짜 전용 결과를 보완한다.
        if key in APPLICATION_KEYS and end_date == first_date and timed_deadline is not None:
            return timed_deadline, candidate
    if first_date is None:
        return None, fallback_evidence
    return first_date.isoformat(), evidence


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
