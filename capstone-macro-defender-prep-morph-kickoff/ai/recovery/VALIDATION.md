# 마감일 교정 후보 검사

`ai/recovery`에서 Python 3.10 이상, 표준 라이브러리만 사용한다.

```powershell
python -B -m unittest -q test_deadline_rules test_generate_correction test_validate_correction
python -B validate_correction.py --demo
```

데모는 개선, 기존 정답 훼손, 비교군 부족을 재현한다. 모두 모의 결과라
`status=needs_review`, `validation.regression_passed=false`다.
실제 지침의 상태나 DB를 바꾸지 않는다. 단위 테스트의 모의 분석기로 실응답 **판정 분기**도 검사하지만,
이는 AI 성능 시험이 아니다.

## 백엔드 연결용 함수

`validate_candidate(candidate, cases, *, extract, simulated=True)`에 후보와 정답이 검토된 공고 목록을 전달한다.
`candidate`는 `generate_correction.build_candidate` 결과 또는 그와 같은 저장본이다.
첫 공고의 `review_id`는 후보의 `source_review_id`와 일치해야 한다. 이후에는 다른 공고를 넣는다.
모든 공고는 같은 출처의 기간 조건이어야 하며 번호와 원문이 중복되면 안 된다. 공고 한 건의 예:

```json
{
  "id": "notice-version-47", "review_id": 1, "source_id": 22, "condition_type": "period",
  "source_text": "신청 기간: 2026. 11. 3. ~ 2026. 11. 21.",
  "answer_deadline": "2026-11-21",
  "answer_evidence": "신청 기간: 2026. 11. 3. ~ 2026. 11. 21."
}
```

- `answer_deadline`은 검토한 정답이다. 명시적인 null은 **마감일이 없음을 확인한 경우**만 사용한다.
  미확정 검토값을 정답으로 대신 쓰지 않는다. `answer_evidence`는 정답을 뒷받침하는 원문 발췌다.
  원문도 비고 정답도 null이면 빈 근거를 허용한다. 본문만 비었을 때는 첨부 텍스트 누락 여부부터 점검한다.
- `extract(text, instruction)`은 팀 추출기의 함수 형식이다. 같은 본문에 지침 없이 한 번, 후보 지침으로 한 번 실행한다.
  `application_deadline`, `evidence`를 반환해야 한다. 나머지 모델 설정은 호출자가 동일하게 유지한다.
  기존 검증 지침이 있다면 양쪽에 같은 기본 지침을 적용하고 새 후보만 비교한다.
- 실제 모델을 연결하면 **공고마다 두 번의 유료 호출**이 발생할 수 있다. 모의 입력에
  `simulated=False`를 주지 않는다. 이 옵션은 실제 모델을 연결한 신뢰된 서버 코드에서만 설정하고 외부 요청에서 받지 않는다.
- 날짜·시각 전체가 정답과 일치하며, 인용문이 원문에 있고 정답 근거 문구를 포함해야 정답이다.
  공백 차이만 허용한다. 의미상 같은 다른 표현은 보수적으로 검토 대상이 된다.
- 실제 검증에서 원래 오류와 같은 유형의 독립 오류가 모두 고쳐지고, 별도의 기존 정답(마감일 있음)을
  하나 이상 유지하며, 나머지도 모두 통과해야 `verified`를 제안한다. 기존 정답이나 그 근거가 깨지면
  `rejected`, 비교 부족·분석 실패·검증 불확실은 `needs_review`다. 이 최소 기준은 팀 합의 전 초안이다.
- 반환값 `{status, validation, reason}`은 상태 변경 API용 제안이다. 함수는 DB나 API에 직접 쓰지 않는다.
  저장 전 같은 후보의 키와 버전인지 대조하고 모의 결과는 저장하지 않는다. 기존 16건 전체 일치만으로는 개선을 입증할 수 없다.
