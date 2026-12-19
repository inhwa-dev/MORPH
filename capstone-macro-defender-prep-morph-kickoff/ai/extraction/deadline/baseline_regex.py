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
from pathlib import Path

KEYS = ["신청기간", "신청 기간", "접수기간", "접수 기간", "모집기간", "신청접수", "모집:"]
RANGE = re.compile(r"[~∼-]")                      # 기간을 나누는 기호
DATE = re.compile(r"(?:(\d{4})\s*[.년]\s*)?(\d{1,2})\s*[.월]\s*(\d{1,2})\s*[.일]?")
TIME_COLON = re.compile(r"(\d{1,2}):(\d{2})")      # 23:59
TIME_SI = re.compile(r"(\d{1,2})\s*시")            # 17시


def find_key_text(text):
    """열쇠말이 있는 줄(날짜가 다음 줄에 있으면 다음 줄까지)을 돌려준다."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for key in KEYS:
            if key in line:
                rest = line[line.index(key) + len(key):]
                if not re.search(r"\d", rest) and i + 1 < len(lines):
                    return line + " " + lines[i + 1]   # 날짜가 다음 줄
                return line
    return None


def extract_deadline(text):
    candidate = find_key_text(text)
    if candidate is None:
        return None, ""                              # 열쇠말이 없으면 못 찾음
    parts = RANGE.split(candidate)
    right = parts[-1] if len(parts) > 1 else candidate   # 기간의 끝 쪽
    m = DATE.search(right)
    if not m:
        return None, candidate.strip()               # 날짜가 없음 (예: 상시 접수)
    year = m.group(1)
    if not year:                                     # 연도가 없으면 앞쪽에서 가져옴
        y = re.search(r"(20\d\d)", candidate)
        year = y.group(1) if y else None
    if not year:
        return None, candidate.strip()
    result = f"{year}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    t = TIME_COLON.search(right)
    if t:
        result += f" {int(t.group(1)):02d}:{t.group(2)}"
    else:
        t = TIME_SI.search(right)
        if t:
            result += f" {int(t.group(1)):02d}:00"
    return result, candidate.strip()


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
