마감일 추출 사례 테스트 묶음

폴더·파일
  cases/            공고 원문 발췌 사례 16건 (C01~C13 공고, T1~T3 직접 만든 가상 문장)
  answers.json      정답표 (마감일과 근거 문장, 마감일이 없으면 null)
  ai_manual/        수동으로 AI(Claude)에 넣어 뽑은 결과 (팀 형식: application_deadline, evidence)
  baseline_regex.py AI 없이 규칙(정규식)만으로 마감일을 뽑는 코드
  baseline_out/     규칙 코드의 결과
  evaluate.py       정답표와 결과를 비교해 맞은 건수를 세는 코드
  eval_*.json       채점 결과
  extract_notice.py AI(LLM)를 API로 자동 호출해서 마감일·근거를 뽑는 코드 (API 키 필요)
  instruction.txt   팀 교정 지침 후보(마감 시각 관련)

실행 (PowerShell, 이 폴더에서)
  python baseline_regex.py cases baseline_out
  python evaluate.py answers.json baseline_out cases
  python evaluate.py answers.json ai_manual cases

팀 모듈이 자동으로 결과를 뽑게 되면, 같은 형식의 결과 폴더를 만들어
  python evaluate.py answers.json 새결과폴더 cases
로 같은 16건을 다시 채점할 수 있다.

주의: 원문은 공고 전체가 아니라 검색 결과의 발췌이고, 정답표는 한 사람이 만든 초안이다.

자동 추출 (실제 LLM 호출) — 맨 위 설명 참고
  pip install anthropic
  $env:ANTHROPIC_API_KEY = "키"
  python extract_notice.py cases llm_plain
  python extract_notice.py cases llm_with --instruction-file instruction.txt
  python evaluate.py answers.json llm_plain cases
  python evaluate.py answers.json llm_with cases
키는 절대 파일이나 GitHub에 쓰지 않는다.


[추가] 마감일 + 나이 + 거주지 추출 (2027-01-02)
  extract_notice.py        마감일·나이·거주지를 근거 문장과 함께 뽑는다. 못 찾으면 추측하지 않고 value=null (+ 사람이 볼 이유 문장).
                           돌려주는 모양은 팀 약속(docs/handoff.md "마감일·나이·거주지 추출 결과", PR #19)을 따른다.
                             age       {"value": {"min","max"} | {"unrestricted": true} | null, "base_date", "evidence"}
                             residence {"value": {"region","districts"} | {"unrestricted": true} | null, "evidence"}
                           기존 키(application_deadline, evidence, evidence_in_source, format_ok)는 그대로.
                           약속대로: 여러 시·도, '직장·생활권' 같은 거주 외 조건이 섞인 경우, 출생연도로만 적힌 나이는 value=null + 근거 문장만 남긴다.
  evaluate_conditions.py   나이·거주지 결과를 answers_conditions.json과 비교 (일치/틀림/놓침/지어냄)
  answers_conditions.json  나이·거주지 정답표 초안 (Claude 작성, 사람이 원문으로 대조해야 함)
  test_extract_offline.py  키 없이 확인 규칙을 시험 (python test_extract_offline.py)
  cases/T4~T10             나이·거주지·자정 표기 시험용 가상 문장 7건

실행 (PowerShell, 이 폴더에서):
  python test_extract_offline.py
  python extract_notice.py cases llm_plain
  python evaluate.py answers.json llm_plain cases
  python evaluate_conditions.py answers_conditions.json llm_plain cases

한계: 진짜 Claude로 나이·거주지를 돌린 결과는 아직 없다. 위 시험은 코드의 확인 규칙을 가짜 답으로 본 것이다.
