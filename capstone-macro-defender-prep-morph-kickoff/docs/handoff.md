# 모듈 연결 예시

모든 값은 개발용 가상 공고 예시입니다. 아래 예시는 데이터 모양을 맞추기 위한 초안이며, 역할 4가 담당자 의견을 모아 확정합니다. 실행 상태와 필드 뜻은 [공통 규칙](interface_rules.md)을 따릅니다.

| 전달 | 내용 |
| --- | --- |
| 화면 → 백엔드 | 수집할 출처 또는 읽을 원문 버전, 실행 요청 |
| 수집 → 문서 읽기 | 출처 ID, 공고 ID, 문서 버전, 본문과 첨부의 텍스트·위치 |
| 기억 저장소 → AI 추출 | 적용 범위가 맞는 검증된 교정 지침과 버전 |
| AI 추출 → 검증 | 읽어낸 조건, 기준일, 원문 근거, 사용한 지침 |
| 검토 화면 → 검증과 저장 | 잘못된 항목, 올바른 값·근거, 검토 결과 |
| 검증과 기억 → 백엔드 | 검증 상태, 교정 후보, 검증 결과, 저장·재사용 이력 |
| 백엔드 → 화면 | 공고와 조건·근거, 검토 필요 항목, 교정 전후 비교 |

## 실행 요청

```json
{
  "task_id": "notice_reading",
  "notice_version_id": "demo-notice-001-v1"
}
```

## 원문과 정답을 공유하는 예시

```json
{
  "source_id": "demo-board",
  "notice_id": "demo-notice-001",
  "notice_version_id": "demo-notice-001-v1",
  "is_demo": true,
  "documents": [
    {
      "document_id": "body-001",
      "document_type": "html",
      "text": "신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다."
    }
  ]
}
```

## AI가 읽은 결과

```json
{
  "extraction_run_id": "demo-run-001",
  "notice_version_id": "demo-notice-001-v1",
  "conditions": [
    {
      "condition_id": "condition-age-001",
      "type": "age",
      "value": {"min": 19, "max": 34},
      "base_date": "notice_date",
      "evidence": {
        "document_id": "body-001",
        "page": null,
        "quote": "신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다."
      },
      "status": "candidate"
    }
  ],
  "applied_memory_ids": []
}
```

검토 결과 예를 들어 기준일이 빠진 것이 확인되면 `MISSING_BASE_DATE`로 기록합니다. `candidate`는 AI가 제시한 값이며, 검증 과정에서 `verified`, `needs_review`, `rejected`로 판정합니다.

## 마감일·나이·거주지 추출 결과

추출 AI의 `extract()`가 돌려주는 모양입니다. 기존 마감일 칸은 그대로 두고 `age`, `residence`를 더합니다. 실행기가 이 값을 검사해 DB에 저장하고, 공고 찾기(`POST /matches`)가 같은 값을 비교에 씁니다.

```json
{
  "application_deadline": "2027-01-20 18:00",
  "evidence": "2027. 1. 5.(화) 10:00 ~ 2027. 1. 20.(수) 18:00",
  "evidence_in_source": true,
  "format_ok": true,
  "age": {
    "value": {"min": 19, "max": 39},
    "base_date": "notice_date",
    "evidence": "공고일 기준 서울시에 거주하는 만 19세 이상 39세 이하 청년"
  },
  "residence": {
    "value": {"region": "서울특별시", "districts": ["강남구"]},
    "evidence": "강남구에 주민등록을 둔"
  }
}
```

| 경우 | 값 |
| --- | --- |
| 원문에서 못 찾음 | `"value": null`. 추측하지 않음 |
| 원문에 "제한 없음"이라고 적혀 있음 | `"value": {"unrestricted": true}`. 못 찾은 것과 구분 |
| 만 19세 이상 (상한 없음) | `{"min": 19, "max": null}` |
| 구 제한 없음 | `"districts": null` |
| 지역이 여러 시·도이거나 "또는 서울 소재 직장인"처럼 거주지만으로 판단할 수 없음 | `"value": null`, `evidence`에 그 문장. 사람이 확인 |
| 나이 기준일 | 공고일 `notice_date`, 신청일 `apply_date`, 적혀 있지 않으면 `null` |

- `region`은 시·도 이름입니다. `서울`, `서울시`처럼 줄여 써도 비교할 때 같은 곳으로 봅니다.
- `evidence`는 원문 문장을 그대로 복사합니다. 실행기가 원문에 있는지 확인합니다.

## 저장할 교정 기억

```json
{
  "memory_id": "memory-age-base-date-001",
  "version": 1,
  "status": "verified",
  "error_type": "MISSING_BASE_DATE",
  "instruction": "연령 조건을 읽을 때 해당 문장의 기준일 표현을 함께 찾아 근거에 포함한다.",
  "scope": {
    "source_ids": ["demo-board"],
    "document_types": ["html"],
    "condition_types": ["age"],
    "structure_type": "paragraph"
  },
  "evidence_notice_version_ids": ["demo-notice-001-v1"],
  "validation": {
    "checked_case_ids": ["development-case-001"],
    "regression_passed": true
  }
}
```

이 지침은 원문 읽는 방법입니다. 다음 공고의 나이·금액·날짜는 그 공고에서 다시 읽습니다. 기관·문서·오류 유형이 맞는 기억을 먼저 찾고, 사용할 때마다 현재 원문으로 결과를 검증합니다. 이 예시의 검증 사례 1건은 연결 확인용이며, 새로운 공고의 개선 효과는 별도 평가합니다.
