"""나이·거주지 추출 결과를 정답표와 비교한다.

사용법:  python evaluate_conditions.py answers_conditions.json llm_plain cases
판정: 일치 / 틀림(값이 다름) / 놓침(정답이 있는데 못 찾음) / 지어냄(정답이 없는데 값을 만듦) / 실패(결과 파일 없음)
추측하지 않는 것이 목표라서 '지어냄'을 따로 센다.
"""
import json
import sys
from pathlib import Path


def judge(expected, got):
    if expected is None and got is None:
        return "일치"
    if expected is None:
        return "지어냄"
    if got is None:
        return "놓침"
    return "일치" if expected == got else "틀림"


def main():
    answers_path, results_dir, cases_dir = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    answers = json.loads(answers_path.read_text(encoding="utf-8"))["cases"]
    rows = []
    for a in answers:
        f = results_dir / f"{a['id']}.json"
        if not f.exists():
            rows.append({"id": a["id"], "synthetic": a["synthetic"], "age": "실패", "residence": "실패", "base_date": None})
            continue
        r = json.loads(f.read_text(encoding="utf-8"))
        exp_age = a["answer_age"] and {k: v for k, v in a["answer_age"].items() if k != "base_date"}
        row = {"id": a["id"], "synthetic": a["synthetic"], "base_date": None,
               "age": judge(exp_age, r["age"]["value"]),
               "residence": "애매(제외)" if a.get("residence_ambiguous") else judge(a["answer_residence"], r["residence"]["value"]),
               "got_age": r["age"]["value"], "got_residence": r["residence"]["value"]}
        if row["age"] == "일치" and a["answer_age"] and "min" in a["answer_age"]:     # 기준일 표현도 맞게 읽었는지
            row["base_date"] = "일치" if a["answer_age"].get("base_date") == r["age"]["base_date"] else "틀림"
        row["evidence_ok"] = all(r[k]["evidence_in_source"] is not False for k in ("age", "residence"))
        rows.append(row)
    for r in rows:
        extra = f"  기준일={r['base_date']}" if r["base_date"] else ""
        print(f"{r['id']:4} 나이={r['age']:6} 거주지={r['residence']:6}{extra}")
    print("-" * 60)
    for key, name in (("age", "나이"), ("residence", "거주지")):
        n_ok = sum(r[key] == "일치" for r in rows)
        total = sum(r[key] != "애매(제외)" for r in rows)
        bad = {k: sum(r[key] == k for r in rows) for k in ("틀림", "놓침", "지어냄", "실패")}
        print(f"{name}: 일치 {n_ok}/{total}  " + "  ".join(f"{k} {v}" for k, v in bad.items() if v))
    base = [r["base_date"] for r in rows if r["base_date"]]
    if base:
        print(f"나이 기준일: 일치 {base.count('일치')}/{len(base)}")
    done = [r for r in rows if r["age"] != "실패"]
    print(f"근거가 원문에 있음: {sum(r['evidence_ok'] for r in done)}/{len(done)}")
    out = Path(f"evalcond_{results_dir.name}.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"자세한 결과를 {out} 에 저장했습니다")


if __name__ == "__main__":
    main()
