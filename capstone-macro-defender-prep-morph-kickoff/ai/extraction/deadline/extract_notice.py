"""공고 글에서 마감일·나이·거주지를 근거 문장과 함께 AI(LLM)로 뽑고, 코드로 한 번 더 확인하는 코드.

원칙: AI는 제안하고 규칙(코드)이 결정한다.
  - 원문에 없는 것은 추측하지 않는다. 못 찾으면 값은 null, 상태는 needs_review, 이유를 문장으로 남긴다.
  - 근거 문장이 원문에 실제로 있는지, 읽은 숫자가 근거 문장에 있는지를 코드가 확인한다.

준비 (PowerShell):
    pip install anthropic
    $env:ANTHROPIC_API_KEY = "여기에 키"      # 키는 코드나 GitHub에 절대 올리지 않는다
    (선택) $env:LLM_MODEL = "claude-sonnet-5-5"   # 모델을 바꾸고 싶을 때

사용법:
    1) 사례 폴더 전체를 지침 없이 돌리기
       python extract_notice.py cases llm_plain
    2) 같은 사례를 교정 지침을 넣고 돌리기
       python extract_notice.py cases llm_with --instruction-file instruction.txt
    3) 팀 '재분석 요청' 파일(지침 없이/있을 때 두 번, 마감일만)
       python extract_notice.py --request deadline_evaluation_request_sample.json response.json

채점:
    python evaluate.py answers.json llm_plain cases                    # 마감일
    python evaluate_conditions.py answers_conditions.json llm_plain cases   # 나이·거주지

팀 실행기(runner.py)에서 쓰는 함수:
    extract(source_text, instruction)  -> 기존 키(application_deadline, evidence, ...) + age, residence
                                          (모양은 docs/handoff.md "마감일·나이·거주지 추출 결과"를 따른다)

다른 LLM(예: 팀이 정한 모델)을 쓰려면 call_llm() 함수 하나만 바꾸면 된다.
"""
import argparse
import json
import os
import re
from pathlib import Path

MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-5-5")

# 모델에게 주는 기본 지시문 (교정 지침은 들어 있지 않다)
BASE_PROMPT = """너는 공고 글에서 '신청 마감일', '나이 조건', '거주지 조건'을 찾아 JSON으로만 답한다.
원문에 적힌 것만 쓴다. 추측하거나 계산해서 만들지 않는다. 찾지 못한 항목은 null로 둔다.

[신청 마감일]
- application_deadline: 신청(접수·모집)이 끝나는 날짜와 시각. "YYYY-MM-DD HH:MM" 또는 "YYYY-MM-DD" 형식. 확인할 수 없으면 null.
- 시각이 원문에 없으면 날짜만 쓴다. 23:59 같은 시각을 임의로 붙이지 않는다.
- "자정까지"는 다음 날 00:00으로 쓴다. (예: 12월 31일 자정까지 → 다음 해 1월 1일 00:00)
- evidence: 그 값의 근거가 되는 문장을 공고 원문에서 글자 그대로 복사한다. 요약하거나 고쳐 쓰지 않는다. 근거가 없으면 빈 문자열("").

[나이 조건] age (신청 자격에 나이 제한이 적혀 있을 때만, 아니면 null)
- min, max: 원문에 적힌 숫자 그대로. "만 19세 이상 34세 이하"는 19와 34. "만 65세 이상"은 min 65, max null. 한쪽만 적혀 있으면 다른 쪽은 null.
- 원문에 "연령 제한 없음", "나이 제한 없음"처럼 제한이 없다고 적혀 있으면 unrestricted를 true로 하고 min, max는 null. 제한에 대한 말이 아예 없으면 age 전체가 null이다. (둘은 다르다)
- birth_year_min, birth_year_max: 나이가 아니라 출생연도로만 적혀 있을 때의 연도. 출생연도를 나이로 바꾸거나, 나이를 출생연도로 바꾸지 않는다. 원문에 둘 다 있으면 둘 다 쓴다.
- base_date: 나이를 세는 기준일. "공고일 기준"이면 "notice_date", "신청일 기준"·"신청 시점"이면 "apply_date". 원문에 기준일 표현이 없거나 다른 날짜 기준이면 null.
- evidence: 나이 조건이 적힌 문장을 원문에서 글자 그대로 복사한다.

[거주지 조건] residence (신청 자격으로 지역 제한이 적혀 있을 때만, 아니면 null)
- regions: 원문에 적힌 지역을 정식 행정구역 이름으로 쓴다. 예: "서울" → "서울특별시", 서울특별시 안의 성북구라고 적혀 있으면 "서울특별시 성북구". 여러 곳이면 모두 쓴다.
- 원문에 "거주지 제한 없음", "전국 누구나"처럼 지역 제한이 없다고 분명히 적혀 있으면 unrestricted를 true로 하고 regions는 빈 목록. 지역에 대한 말이 없으면 residence 전체가 null이다.
- 사업 장소, 기관 위치, "서울시가 모집합니다"처럼 자격 조건이 아닌 지역 언급은 쓰지 않는다.
- "서울 거주 또는 서울 소재 직장인"처럼 거주만으로 판단할 수 없으면 regions에 적되 basis_text에 그 표현을 쓴다.
- basis_text: 거주 조건을 말한 원문 표현(예: "거주", "주민등록", "생활권자 포함"). 없으면 null.
- evidence: 거주지 조건이 적힌 문장을 원문에서 글자 그대로 복사한다.

출력은 설명 없이 JSON 한 개만. 형식:
{"application_deadline": "2026-01-31 18:00", "evidence": "원문 문장",
 "age": {"unrestricted": false, "min": 19, "max": 34, "birth_year_min": null, "birth_year_max": null, "base_date": "notice_date", "evidence": "원문 문장"},
 "residence": {"unrestricted": false, "regions": ["서울특별시"], "basis_text": "거주", "evidence": "원문 문장"}}
찾지 못한 항목은 "age": null, "residence": null, "application_deadline": null처럼 쓴다."""

SIDO_SHORT = {
    "서울특별시": ["서울"], "부산광역시": ["부산"], "대구광역시": ["대구"], "인천광역시": ["인천"],
    "광주광역시": ["광주"], "대전광역시": ["대전"], "울산광역시": ["울산"], "세종특별자치시": ["세종"],
    "경기도": ["경기"], "강원특별자치도": ["강원"], "충청북도": ["충북", "충청북"], "충청남도": ["충남", "충청남"],
    "전북특별자치도": ["전북", "전라북"], "전라남도": ["전남", "전라남"], "경상북도": ["경북", "경상북"],
    "경상남도": ["경남", "경상남"], "제주특별자치도": ["제주"],
}
BASE_DATES = ("notice_date", "apply_date")


def call_llm(system, user):
    """LLM을 한 번 호출해서 답변 글자를 돌려준다. (모델을 바꾸려면 이 함수만 고친다)"""
    import anthropic
    client = anthropic.Anthropic()               # ANTHROPIC_API_KEY 환경변수를 읽는다
    message = client.messages.create(
        model=MODEL,
        max_tokens=2000,                         # 생각(thinking) 블록이 앞에 붙어도 답이 잘리지 않게 넉넉히
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    # 답변은 여러 블록으로 올 수 있다 (생각 블록 + 글 블록). 글 블록만 이어 붙인다.
    text = "".join(b.text for b in message.content if getattr(b, "type", None) == "text")
    if not text:
        raise RuntimeError(f"글 답변이 없습니다 (stop_reason={message.stop_reason})")
    return text


def parse_json(text):
    """답변에서 JSON 하나를 꺼낸다 (```json 같은 껍데기가 붙어도 처리)."""
    text = re.sub(r"```(?:json)?", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("JSON을 찾지 못함: " + text[:100])
    return json.loads(text[start:end + 1])


def normalize(text):
    return " ".join(text.split())                # 공백·줄바꿈 차이를 없앤다


# ---------------------------------------------------------------------------
# 코드가 확인하는 부분 (AI의 답을 그대로 믿지 않는다)
# 돌려주는 모양은 팀 약속(docs/handoff.md "마감일·나이·거주지 추출 결과")을 따른다.
#   age       {"value": {"min","max"} | {"unrestricted": true} | null, "base_date", "evidence"}
#   residence {"value": {"region","districts"} | {"unrestricted": true} | null, "evidence"}
# 실행기(runner.py)는 value·base_date·evidence만 읽는다. 아래 status·review_reason은 사람이 보라고 덧붙인 것이다.
# ---------------------------------------------------------------------------
def _evidence_check(evidence, source_text):
    """근거 문장이 원문에 글자 그대로 있는가. 근거가 비었으면 None."""
    evidence = evidence.strip() if isinstance(evidence, str) else ""
    return evidence, (None if evidence == "" else normalize(evidence) in normalize(source_text))


def _cond(value, base_date, evidence, in_source, status, reason):
    return {"value": value, "base_date": base_date, "evidence": evidence,
            "evidence_in_source": in_source, "status": status, "review_reason": reason}


def _missing(label, reason="원문에서 {} 조건을 찾지 못함"):
    return _cond(None, None, "", None, "needs_review", reason.format(label))


def _int_or_none(v, lo, hi):
    """정수이고 범위 안이면 그 값, 비어 있으면 None, 이상하면 ValueError."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or not lo <= int(v) <= hi:
        raise ValueError(f"올바르지 않은 숫자: {v!r}")
    return int(v)


def _finish(value, base_date, evidence, in_source, note_if_ok=None):
    """근거 문장 검사 결과를 상태로 옮긴다. 값은 그대로 두고 근거가 없거나 원문에 없으면 확인 필요로 표시."""
    if in_source is None:
        return _cond(value, base_date, evidence, in_source, "needs_review", "근거 문장이 없음")
    if in_source is False:
        return _cond(value, base_date, evidence, in_source, "needs_review", "근거 문장이 원문에 없음")
    return _cond(value, base_date, evidence, in_source, "candidate", note_if_ok)


def check_age(raw, source_text):
    if not isinstance(raw, dict):
        return _missing("나이")
    evidence, in_source = _evidence_check(raw.get("evidence"), source_text)
    base_date = raw.get("base_date") if raw.get("base_date") in BASE_DATES else None
    if raw.get("unrestricted") is True:                    # 원문에 "제한 없음"이라고 적힌 경우
        return _finish({"unrestricted": True}, None, evidence, in_source)
    try:
        mn, mx = _int_or_none(raw.get("min"), 0, 120), _int_or_none(raw.get("max"), 0, 120)
        by_min, by_max = _int_or_none(raw.get("birth_year_min"), 1900, 2100), _int_or_none(raw.get("birth_year_max"), 1900, 2100)
        if mn is not None and mx is not None and mn > mx:
            raise ValueError(f"최소 나이가 최대 나이보다 큼: {mn} > {mx}")
    except ValueError as e:
        return _cond(None, None, evidence, in_source, "needs_review", f"나이 값 형식이 올바르지 않음 ({e})")
    if mn is None and mx is None:
        if by_min is not None or by_max is not None:       # 출생연도만 있으면 나이로 바꾸지 않는다 (값 null + 근거 남김)
            return _cond(None, None, evidence, in_source, "needs_review", "출생연도로만 적혀 있어 나이로 바꾸지 않음")
        return _missing("나이")
    if any(str(n) not in re.findall(r"\d+", evidence) for n in (mn, mx) if n is not None) and in_source:
        return _cond(None, base_date, evidence, in_source, "needs_review", "읽은 값과 근거 문장이 맞지 않음")
    out = _finish({"min": mn, "max": mx}, base_date, evidence, in_source)
    if out["status"] == "candidate" and base_date is None:
        out["review_reason"] = "원문에 기준일 표현 없음"      # 값은 읽었으나 기준일이 없다는 안내 (상태는 candidate)
    return out


def _region_in_evidence(region, evidence):
    """'서울특별시 성북구' 같은 이름의 각 부분이 근거 문장에 있는지."""
    parts = region.split()
    if not parts or parts[0] not in SIDO_SHORT:
        return False
    if not any(s in evidence for s in SIDO_SHORT[parts[0]]):
        return False
    for p in parts[1:]:
        if p not in evidence and not (len(p) >= 3 and p[:-1] in evidence):
            return False
    return True


def check_residence(raw, source_text):
    if not isinstance(raw, dict):
        return _missing("거주지")
    evidence, in_source = _evidence_check(raw.get("evidence"), source_text)
    if raw.get("unrestricted") is True:
        return _finish({"unrestricted": True}, None, evidence, in_source)
    regions = raw.get("regions")
    if not isinstance(regions, list) or not regions or not all(isinstance(r, str) and r.strip() for r in regions):
        return _missing("거주지")
    regions = [normalize(r) for r in regions]
    unknown = [r for r in regions if r.split()[0] not in SIDO_SHORT]
    if unknown:
        return _cond(None, None, evidence, in_source, "needs_review", "지역 이름을 확인할 수 없음: " + ", ".join(unknown))
    if in_source and not all(_region_in_evidence(r, evidence) for r in regions):
        return _cond(None, None, evidence, in_source, "needs_review", "읽은 지역과 근거 문장이 맞지 않음")
    sidos = list(dict.fromkeys(r.split()[0] for r in regions))
    if len(sidos) > 1:                                    # 약속: 여러 시·도면 값은 null, 근거 문장만 남겨 사람이 확인
        return _cond(None, None, evidence, in_source, "needs_review", "지역이 여러 시·도라 한 값으로 정하지 못함")
    mixed = r"소재|근무|직장|생활권|재학|학교"       # 거주 말고 다른 조건으로도 자격이 되는 표현
    if re.search(mixed, evidence) or (isinstance(raw.get("basis_text"), str) and re.search(mixed, raw["basis_text"])):
        return _cond(None, None, evidence, in_source, "needs_review", "거주 외 조건(소재·근무)이 섞여 있어 한 값으로 정하지 못함")
    districts = [" ".join(r.split()[1:]) for r in regions]
    value = {"region": sidos[0], "districts": None if (not all(districts)) else districts}
    return _finish(value, None, evidence, in_source)


def extract(source_text, instruction=None):
    """공고 글 하나에서 마감일·나이·거주지와 근거를 뽑고, 코드로 한 번 더 확인한다."""
    if source_text.strip() == "":                # 본문이 비었으면 AI를 부르지 않는다
        return {"application_deadline": None, "evidence": "", "evidence_in_source": None, "format_ok": True,
                "age": _missing("나이", "본문이 비어 있음"), "residence": _missing("거주지", "본문이 비어 있음")}
    system = BASE_PROMPT
    if instruction:
        system += "\n\n추가 지침 (해당하는 항목에만 적용):\n" + instruction.strip()
    answer = parse_json(call_llm(system, "아래 공고 글에서 신청 마감일, 나이 조건, 거주지 조건을 뽑아라.\n\n[공고]\n" + source_text))
    deadline = answer.get("application_deadline")
    evidence = answer.get("evidence") or ""
    # 코드가 확인하는 두 가지: 날짜 형식, 그리고 근거 문장이 원문에 실제로 있는가
    format_ok = deadline is None or bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", str(deadline)))
    evidence_in_source = None if evidence == "" else normalize(evidence) in normalize(source_text)
    return {"application_deadline": deadline, "evidence": evidence,
            "evidence_in_source": evidence_in_source, "format_ok": format_ok,
            "age": check_age(answer.get("age"), source_text),
            "residence": check_residence(answer.get("residence") or answer.get("region"), source_text)}


def _flag(r):
    bad = (r["evidence_in_source"] is False or not r["format_ok"]
           or any(r[k]["status"] == "needs_review" and r[k]["evidence"] for k in ("age", "residence")))
    return "  <-- 확인 필요" if bad else ""


def _fmt(c):
    v = c["value"]
    if v is None:
        return "-"
    if v.get("unrestricted"):
        return "제한 없음"
    if "min" in v:
        return f"{v['min']}~{v['max']}"
    return v["region"] + (f" {v['districts']}" if v["districts"] else "")


def _summary(r):
    return f"마감 {r['application_deadline']} | 나이 {_fmt(r['age'])} | 거주지 {_fmt(r['residence'])}"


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
        print(f"{f.stem}: {_summary(r)}{_flag(r)}")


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
