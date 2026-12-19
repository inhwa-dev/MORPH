"""정답표와 결과를 비교해서 맞은 건수를 세는 코드 (AI 없음).

사용법:
    python evaluate.py answers.json 결과폴더 cases
    예) python evaluate.py answers.json baseline_out cases

결과 폴더 안에는 사례마다 C01.json 같은 파일이 있고,
각 파일에 application_deadline 과 evidence 가 들어 있어야 한다.
"""
import json
import sys
from pathlib import Path


def normalize(text):
    return " ".join(text.split())          # 공백·줄바꿈 차이를 없앤다


def judge(expected, got):
    """한 사례를 '일치 / 날짜만 일치 / 틀림 / 놓침' 중 하나로 판정한다."""
    if expected is None:
        return "일치" if got is None else "틀림(null이어야 함)"
    if got is None:
        return "놓침"
    if got == expected:
        return "일치"
    if got[:10] == expected[:10]:
        return "날짜만 일치(시각 다름)"
    return "틀림"


def main():
    answers = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    results_dir, cases_dir = Path(sys.argv[2]), Path(sys.argv[3])
    rows = []
    for a in answers:
        result_file = results_dir / f"{a['id']}.json"
        if not result_file.exists():           # 호출이 실패해서 결과 파일이 없는 사례
            rows.append({"id": a["id"], "synthetic": a["synthetic"], "tag": a["tag"],
                         "expected": a["answer_deadline"], "got": None,
                         "status": "실패(결과 파일 없음)", "evidence_in_source": None})
            continue
        r = json.loads(result_file.read_text(encoding="utf-8"))
        got = r.get("application_deadline")
        source = (cases_dir / f"{a['id']}.txt").read_text(encoding="utf-8")
        evidence = r.get("evidence") or ""
        # 근거가 원문에 실제로 있는가 (근거가 비어 있으면 검사 대상 아님)
        ev_ok = None if evidence == "" else (normalize(evidence) in normalize(source))
        status = judge(a["answer_deadline"], got)
        if status == "일치" and ev_ok is False:   # 날짜는 맞아도 근거가 원문에 없으면 완전 일치로 세지 않는다
            status = "일치(근거가 원문에 없음)"
        rows.append({
            "id": a["id"], "synthetic": a["synthetic"], "tag": a["tag"],
            "expected": a["answer_deadline"], "got": got,
            "status": status, "evidence_in_source": ev_ok,
        })

    for row in rows:
        print(f"{row['id']:4} {row['status']:22} 정답={row['expected']}  결과={row['got']}"
              f"  근거있음={row['evidence_in_source']}")

    def count(sub, label):
        total = len(sub)
        ok = sum(r["status"] == "일치" for r in sub)
        print(f"{label}: 완전 일치 {ok}/{total}")
    print("-" * 60)
    count(rows, "전체")
    count([r for r in rows if not r["synthetic"]], "실제 공고")
    count([r for r in rows if r["synthetic"]], "가상 문장")
    checked = [r for r in rows if r["evidence_in_source"] is not None]
    print(f"근거가 원문에 있음: {sum(r['evidence_in_source'] for r in checked)}/{len(checked)}")

    out = results_dir.parent / f"eval_{results_dir.name}.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"자세한 결과를 {out} 에 저장했습니다")


if __name__ == "__main__":
    main()
