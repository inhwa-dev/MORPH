"""공고 글에서 마감일과 근거 문장을 AI(LLM)로 '자동으로' 뽑는 코드.

준비 (PowerShell):
    pip install anthropic
    $env:ANTHROPIC_API_KEY = "여기에 키"      # 키는 코드나 GitHub에 절대 올리지 않는다
    (선택) $env:LLM_MODEL = "claude-sonnet-5-5"   # 모델을 바꾸고 싶을 때

사용법:
    1) 사례 폴더 전체를 지침 없이 돌리기
       python extract_notice.py cases llm_plain
    2) 같은 사례를 교정 지침을 넣고 돌리기
       python extract_notice.py cases llm_with --instruction-file instruction.txt
    3) 팀 '재분석 요청' 파일(지침 없이/있을 때 두 번)
       python extract_notice.py --request date_only_review_reanalysis.json response.json

결과는 사례마다 C01.json 같은 파일로 저장되고,
    python evaluate.py answers.json llm_plain cases
로 정답표와 비교한다.

다른 LLM(예: 팀이 정한 모델)을 쓰려면 아래 call_llm() 함수 하나만 바꾸면 된다.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-5-5")

# 모델에게 주는 기본 지시문 (교정 지침은 들어 있지 않다)
BASE_PROMPT = """너는 공고 글에서 '신청 마감일'을 찾아 JSON으로만 답한다.
- application_deadline: 신청(접수·모집)이 끝나는 날짜와 시각. "YYYY-MM-DD HH:MM" 또는 "YYYY-MM-DD" 형식. 확인할 수 없으면 null.
- evidence: 그 값의 근거가 되는 문장을 공고 원문에서 글자 그대로 복사한다. 요약하거나 고쳐 쓰지 않는다. 근거가 없으면 빈 문자열("").
- 설명 없이 JSON 한 개만 출력한다. 예: {"application_deadline": "2026-01-31", "evidence": "원문 문장"}"""


def call_llm(system, user):
    """LLM을 한 번 호출해서 답변 글자를 돌려준다. (모델을 바꾸려면 이 함수만 고친다)"""
    import anthropic
    client = anthropic.Anthropic()               # ANTHROPIC_API_KEY 환경변수를 읽는다
    message = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(
        block.text for block in message.content
        if block.type == "text"
    )


def parse_json(text):
    """답변에서 JSON 하나를 꺼낸다 (```json 같은 껍데기가 붙어도 처리)."""
    text = re.sub(r"```(?:json)?", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("JSON을 찾지 못함: " + text[:100])
    return json.loads(text[start:end + 1])


def normalize(text):
    return " ".join(text.split())                # 공백·줄바꿈 차이를 없앤다


def extract(source_text, instruction=None):
    """공고 글 하나에서 마감일과 근거를 뽑고, 코드로 한 번 더 확인한다."""
    if source_text.strip() == "":                # 본문이 비었으면 AI를 부르지 않는다
        return {"application_deadline": None, "evidence": "",
                "evidence_in_source": None, "format_ok": True}
    system = BASE_PROMPT
    if instruction:
        system += "\n\n추가 지침:\n" + instruction.strip()
    answer = parse_json(call_llm(system, "아래 공고 글에서 신청 마감일을 뽑아라.\n\n[공고]\n" + source_text))
    deadline = answer.get("application_deadline")
    evidence = answer.get("evidence") or ""
    # 코드가 확인하는 두 가지: 날짜 형식, 그리고 근거 문장이 원문에 실제로 있는가
    format_ok = deadline is None or bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", str(deadline)))
    evidence_in_source = None if evidence == "" else normalize(evidence) in normalize(source_text)
    return {"application_deadline": deadline, "evidence": evidence,
            "evidence_in_source": evidence_in_source, "format_ok": format_ok}


def run_cases(cases_dir, out_dir, instruction):
    out_dir.mkdir(exist_ok=True)
    for f in sorted(cases_dir.glob("*.txt")):
        try:
            r = extract(f.read_text(encoding="utf-8"), instruction)
        except Exception as e:                   # 한 건이 실패해도 나머지는 계속한다
            print(f"{f.stem}: 실패 - {e}")
            continue
        out = {"sample_file": f"{cases_dir.name}/{f.name}", "is_simulated": False,
               "method": "llm", "model": MODEL, "instruction_used": bool(instruction),
               "note": "자동 호출 결과 (LLM API)", **r}
        (out_dir / f"{f.stem}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        flag = "" if r["evidence_in_source"] in (True, None) and r["format_ok"] else "  <-- 확인 필요"
        print(f"{f.stem}: {r['application_deadline']}{flag}")


def run_request(request_path, response_path):
    req = json.loads(Path(request_path).read_text(encoding="utf-8"))
    result = {"sample_file": Path(request_path).name, "is_simulated": False,
              "method": "llm", "model": MODEL, "note": "자동 호출 결과 (LLM API), 지침 없이/있을 때 각각 새로 호출"}
    # 요청 형식 두 가지를 모두 받는다:
    #  (1) 최상위 correction_instruction  (2) with_instruction.correction_instruction (저장소 샘플 형식)
    with_instr = req.get("correction_instruction")
    if with_instr is None and isinstance(req.get("with_instruction"), dict):
        with_instr = req["with_instruction"].get("correction_instruction")
    result["sample_file"] = req.get("sample_file", result["sample_file"])
    for key, instruction in (("without_instruction", None), ("with_instruction", with_instr)):
        r = extract(req["source_text"], instruction)
        result[key] = {"application_deadline": r["application_deadline"], "evidence": r["evidence"]}
        print(f"{key}: {r['application_deadline']}  (근거가 원문에 있음: {r['evidence_in_source']})")
    Path(response_path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cases_dir", nargs="?")
    p.add_argument("out_dir", nargs="?")
    p.add_argument("--instruction", help="교정 지침 문장")
    p.add_argument("--instruction-file", help="교정 지침이 든 텍스트 파일")
    p.add_argument("--request", nargs=2, metavar=("요청.json", "응답.json"))
    a = p.parse_args()
    if a.request:
        run_request(*a.request)
        return
    if not (a.cases_dir and a.out_dir):
        p.error("cases_dir와 out_dir가 필요합니다")
    instruction = a.instruction
    if a.instruction_file:
        instruction = Path(a.instruction_file).read_text(encoding="utf-8")
    run_cases(Path(a.cases_dir), Path(a.out_dir), instruction)


if __name__ == "__main__":
    main()
