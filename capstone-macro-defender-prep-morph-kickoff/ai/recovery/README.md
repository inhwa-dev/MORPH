# 읽기 오류 개선과 교정 지침

역할 5는 잘못된 추출 결과, 확인된 정답, 원문 근거를 받아 오류를 분류하고 교정 지침 후보를 만듭니다. 역할 3은 지침을 받아 같은 공고를 다시 분석합니다.

현재 구현은 신청 마감일 추출 오류를 다룹니다. 정답과 추출 결과를 비교해 날짜 또는 시각 오류를 분류하고, 해당 오류의 교정 지침을 포함한 재분석 요청을 만듭니다.

초기 개발은 본문과 첨부의 읽기 오류에 집중합니다. 이후 사이트 수집 오류에도 실패 기록, 진단, 후보 생성, 검증, 적용, 재사용 흐름을 연결할 계획입니다.

## 교정 지침 검증 방법

1. 지침을 만들 때 쓰지 않은 공고를 준비하고, 원문에서 신청 마감일과 근거를 확인합니다.
2. 역할 3의 분석 모듈에 같은 원문을 두 번 넣습니다. 모델과 기본 설정은 같게 두고, 두 번째 요청에만 교정 지침을 추가합니다.
3. 두 응답을 원문과 비교해 기존 오류가 고쳐졌는지, 원래 맞던 값이 틀려지지는 않았는지 확인합니다.
4. 원문에 날짜만 있는 공고에서는 `YYYY-MM-DD`만 반환하는지 확인합니다. 원문에 없는 시각을 덧붙이면 시각 오류로 기록합니다.

`manual_test` 결과와 모의 응답은 재검증 코드의 동작 확인에 사용합니다. 지침은 실제 분석 응답으로 효과와 부작용을 검토하기 전까지 `candidate` 상태로 둡니다.

## 분석 모듈 연동 형식 (초안)

- 같은 공고에 대한 지침 적용 전후 응답을 각각 `without_instruction`과 `with_instruction`에 담습니다.
- 각 응답의 마감일은 `application_deadline`에 담습니다.
  - 날짜와 시각을 확인할 수 있으면 `YYYY-MM-DD HH:MM`
  - 날짜만 확인할 수 있으면 `YYYY-MM-DD`
  - 마감일을 찾지 못하면 `null`
- 각 응답의 `evidence`에는 마감일 판단에 사용한 문구를 원문 그대로 담습니다. 근거를 찾지 못하면 `null`로 둡니다.
- `sample_file`은 평가에 사용하는 공고 JSON의 파일명과 같아야 합니다.
- `is_simulated`는 모의 응답이면 `true`, 실제 분석 모듈의 응답이면 `false`로 둡니다.
- 예시 파일은 `deadline_analysis_response_sample.json`입니다.

검증 코드는 마감일의 정확성과 인용 문구가 원문에 있는지를 각각 기록합니다. 인용 문구가 실제로 마감일을 뒷받침하는지는 원문 맥락을 확인합니다.

## 마감일 검증과 재분석 요청 실행

저장소 루트(`C:\MORPH`)의 PowerShell에서 실행합니다. 아래 명령은 `local-deadline-check`에 준비한 로컬 테스트 파일을 사용합니다.

```powershell
$r = "capstone-macro-defender-prep-morph-kickoff/ai/recovery"

python "$r/verify_reanalysis.py" --single .\local-deadline-check\src.txt .\local-deadline-check\result.json "2026-05-31 23:59"
python "$r/select_correction.py" --test --review .\local-deadline-check\date_only_review.json
```

- `--single`은 응답 한 건의 마감일을 기대값과 비교하고, 인용 문구가 원문에 있는지 확인합니다. 두 검사에 모두 통과하면 종료 코드 `0`, 하나라도 실패하면 `1`을 반환합니다.
- 지침 선택의 기본 실행은 대상 항목과 오류 유형이 일치하는 `verified` 지침만 선택합니다. `--test`를 사용하면 `candidate` 지침도 선택할 수 있습니다.
- `--review`는 사용할 검토 JSON을 지정합니다. 지침이 선택되면 입력 파일 옆에 `<검토파일명>_reanalysis.json`을 저장합니다.
- 검토에 `source_text`가 있으면 해당 본문을 재분석 요청에 담습니다. 본문이 없으면 `evidence`를 사용합니다.

## 새 공고에 검증된 교정 지침 적용

새 공고의 본문(`source_text`), 대상 항목(`field`), 적용 조건(`context`), 지침 목록(`memories`)을 입력 JSON에 담습니다. 저장소 루트(`C:\MORPH`)의 PowerShell에서 실행합니다.

```powershell
$r = "capstone-macro-defender-prep-morph-kickoff/ai/recovery"
python "$r/select_correction.py" --extraction-input .\local-deadline-check\extraction_input.json
```

대상 항목과 적용 범위가 일치하는 `verified` 지침의 키, 버전, 본문을 `correction_memories`에 담아 추출 요청 JSON을 출력합니다. 적용할 지침이 없으면 `correction_memories`는 빈 배열(`[]`)입니다. 이 명령은 로컬에서 추출 요청을 만드는 데 사용합니다.