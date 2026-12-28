"""저장한 마감일 추출 결과를 동일한 사례끼리 비교한다. API 호출이나 DB 변경 없음."""
import argparse
import json
from pathlib import Path

from deadline_rules import normalize_deadline, quote_in
from validate_correction import _check_answer


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_result(path, key, corrected):
    record = read_json(path)
    if (not isinstance(record, dict) or record.get("instruction_used") is not corrected
            or record.get("is_simulated") is not False or record.get("method") != "llm"
            or not isinstance(record.get("model"), str) or not record["model"].strip()
            or Path(record.get("sample_file", "")).name != key + ".txt"):
        raise ValueError(f"{path}: 실제 LLM 결과의 사례명·모델·교정 여부를 확인하세요.")
    return record


def compare(backup, run, *, split="dev", ids=None):
    """backup/{dev|holdout,plain}와 run/{cases,after}를 대조한다."""
    backup, run = Path(backup), Path(run)
    directory = backup / split
    rows = read_json(directory / "answers.json")
    prefix = {"dev": "D", "holdout": "H"}[split]
    keys = {f"{prefix}{i:02}" for i in range(1, 13)}
    gold = {row["id"]: row for row in rows}
    if len(rows) != len(keys) or set(gold) != keys:
        raise ValueError("정답표의 ID 또는 건수를 확인하세요.")
    selected = keys if ids is None else set(ids)
    if not selected or not selected <= keys or (ids is not None and len(selected) != len(ids)):
        raise ValueError("중복되거나 알 수 없는 사례 ID입니다.")
    if split == "holdout" and selected != keys:
        raise ValueError("독립 검증은 12건 전체만 비교합니다.")
    if (backup / "plain").resolve() == (run / "after").resolve():
        raise ValueError("교정 전후 결과 폴더가 같습니다.")
    for folder, suffix in ((run / "cases", ".txt"), (run / "after", ".json")):
        found = {item.stem for item in folder.glob("*" + suffix) if item.is_file()}
        if found != selected:
            raise ValueError(f"{folder}: 누락 {sorted(selected-found)}, 추가 {sorted(found-selected)}")

    result = {"split": split, "total": len(selected), "available": len(keys),
              "before": {"deadline": 0, "full": 0}, "after": {"deadline": 0, "full": 0},
              "fixed": [], "preserved": [], "regressions": [], "unresolved": []}
    for key in sorted(selected):
        row = gold[key]
        name = key + ".txt"
        source = (directory / "cases" / name).read_text(encoding="utf-8-sig")
        if source != (run / "cases" / name).read_text(encoding="utf-8-sig"):
            raise ValueError(f"{key}: 교정 전후 공고 원문이 다릅니다.")
        expected, quote = normalize_deadline(row["answer_deadline"]), row["answer_evidence"]
        if not quote_in(source, quote) or (expected is None and row["answer_deadline"] is not None):
            raise ValueError(f"{key}: 정답 또는 근거가 잘못됐습니다.")
        scores = []
        for stage, folder in (("before", backup / "plain"), ("after", run / "after")):
            record = read_result(folder / (key + ".json"), key, stage == "after")
            if result.setdefault("model", record["model"]) != record["model"]:
                raise ValueError(f"{key}: 서로 다른 모델 결과가 섞였습니다.")
            _, date_ok, quote_ok = _check_answer(record, source, expected, quote)
            full = date_ok and quote_ok
            result[stage]["deadline"] += int(date_ok)
            result[stage]["full"] += int(full)
            scores.append((date_ok, full))
        (date_before, full_before), (date_after, full_after) = scores
        if (date_before and not date_after) or (full_before and not full_after):
            group = "regressions"
        elif not full_after:
            group = "unresolved"
        else:
            group = "preserved" if full_before else "fixed"
        result[group].append(key)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True, help="정답과 plain이 있는 백업")
    parser.add_argument("--run", type=Path, required=True, help="cases와 after가 있는 실행 폴더")
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--ids", nargs="+", help="개발용 일부만 재실행했다면 대상 ID를 지정")
    parser.add_argument("--json", action="store_true", help="JSON으로 출력")
    args = parser.parse_args()
    try:
        report = compare(args.backup, args.run, split=args.split, ids=args.ids)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    n = report["total"]
    print(f"{report['split']} | {report['model']} | 비교 {n}건 / 전체 {report['available']}건")
    for field, title in (("deadline", "마감일"), ("full", "마감일+근거")):
        print(f"{title}: {report['before'][field]}/{n} -> {report['after'][field]}/{n}")
    for field, title in (("fixed", "개선"), ("preserved", "정답 유지"),
                         ("regressions", "기존 정답 훼손"), ("unresolved", "미해결")):
        print(f"{title}: {', '.join(report[field]) or '없음'}")


if __name__ == "__main__":
    main()
