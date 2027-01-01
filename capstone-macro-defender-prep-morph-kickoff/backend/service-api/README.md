# service-api (서비스 백엔드)

공고 조회, 공고 찾기(조건 비교), 읽기 요청·결과 조회, 조건 검토 저장, 교정 지침 저장·조회를 제공하는 API 서버입니다. Spring Boot 4.2, Java 21, Gradle을 씁니다.

- DB 구조는 이 앱이 만들지 않습니다. Flyway(`backend/db/migration`, V1~V5)가 만들고, 앱은 엔티티와 DB가 맞는지 검사만 합니다(`ddl-auto: validate`).
- 공고 데이터는 수집 프로그램이 DB에 넣습니다. 이 앱은 공고를 **읽기만** 합니다.
- 읽기 결과(조건)는 실행기(`backend/runner`)가 추출 AI를 불러 DB에 넣습니다. 이 앱은 읽기 **요청을 대기열에 넣고**, 결과를 **보여 주기만** 합니다.

## 실행 (로컬)

1. 저장소 최상위에서 DB를 켭니다 (저장소 README의 "로컬 DB 실행" 참고).
2. 개발용 가상 공고가 필요하면 넣습니다.
   ```sh
   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
     < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_notices.sql
   ```
   실행기 없이 읽기 결과 화면을 확인하려면 가상 읽기 결과도 넣습니다 (교정 전·후 실행, 가상 교정 지침 1개).
   ```sh
   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
     < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_runs.sql
   ```
   둘 다 다시 넣어도 데이터가 두 번 생기지 않습니다. `sample_runs.sql`은 `sample_notices.sql` 다음에 넣습니다.
3. 이 폴더에서 실행합니다. `Started ServiceApiApplication`이 나오면 `http://localhost:8080`에서 동작합니다.
   ```sh
   ./gradlew bootRun        # Windows: gradlew.bat bootRun
   ```

## 테스트

```sh
./gradlew test        # Windows: gradlew.bat test
```

- DB가 켜져 있어야 합니다(Flyway V1~V5 적용). 실제 PostgreSQL에 붙어 잠금·JSON·DB 규칙까지 그대로 확인합니다.
- 테스트마다 자기 데이터를 넣고 끝나면 되돌리므로(rollback) 샘플 데이터가 있든 없든 상관없고, DB에 흔적이 남지 않습니다.
- `RunAndReviewApiTests`: 읽기 요청·결과 조회·조건 검토 API의 성공·실패 경우 13개
- `MatchRulesTests`: 공고 찾기 비교 규칙(나이 경계, 지역 이름, 마감 시각). DB를 쓰지 않음
- `MatchApiTests`: 공고 찾기 API가 고르는 실행과 응답 모양

## 실행 환경 정보 (Docker·배포용)

| 항목 | 값 |
| --- | --- |
| Java | 21 |
| 빌드 | `./gradlew bootJar` → `build/libs/service-api-0.0.1-SNAPSHOT.jar` |
| 실행 | `java -jar build/libs/service-api-0.0.1-SNAPSHOT.jar` |
| 포트 | 8080 (`PORT`로 변경) |

| 환경변수 | 기본값 (로컬 Compose DB) |
| --- | --- |
| `DB_URL` | `jdbc:postgresql://localhost:5433/morph` (Compose 안에서는 `jdbc:postgresql://db:5432/morph`) |
| `DB_USER` | `morph` |
| `DB_PASSWORD` | `morph-local-dev` |
| `PORT` | `8080` |
| `CORS_ALLOWED_ORIGIN_PATTERNS` | `http://localhost:*,http://127.0.0.1:*` (화면 주소, 쉼표로 여러 개) |

- 앱은 Flyway가 V1~V5 적용을 끝낸 뒤에 시작해야 합니다 (테이블이 없으면 `validate`에서 시작이 멈춥니다).
- `./gradlew build`는 테스트(`contextLoads`)까지 돌려서 **DB가 켜져 있어야** 성공합니다. 이미지 빌드처럼 DB가 없는 곳에서는 `bootJar`를 씁니다.

## API

JSON 칸 이름은 `snake_case`, 시간은 한국 시간(`+09:00`)입니다.

### 공고

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/notices?limit=50` | 공고 목록. 공고마다 최신 버전 하나, 본문·첨부를 `documents`로 포함. `limit` 1~200 |
| GET | `/notices/{notice_id}` | 공고 하나 (최신 버전) |

응답 예시 (일부):

```json
{
  "source_id": 1, "notice_id": 2, "notice_version_id": 2, "version_no": 2,
  "title": "2026년 청년 월세 한시 특별지원 2차 모집",
  "agency": "서울특별시 (가상)", "board_name": "청년 지원 공고 (가상)",
  "posted_at": "2026-11-10T09:00:00+09:00", "posted_raw": "2026.11.10 09:00",
  "collected_at": "2026-11-13T03:00:00+09:00",
  "url": "https://example.org/demo-board/001",
  "documents": [
    { "document_id": "body-2", "document_type": "html", "label": "본문", "text": "...", "download_status": null },
    { "document_id": "att-2", "document_type": "pdf", "label": "첨부 · 소득기준표.pdf", "text": "...", "download_status": "downloaded" }
  ]
}
```

- `posted_at`: 날짜·시각을 모두 알면 `2026-11-10T09:00:00+09:00`, 날짜만 알면 `2026-11-10`, 모르면 `null`
- `documents[].text`: 첨부에서 글자를 아직 못 뽑았으면 `null`
- 칸 이름은 프론트 화면 초안(`frontend/app.js`)의 예시 데이터에 맞췄습니다.

### 교정 지침 (V5 `correction_memories`)

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| POST | `/correction-memories` | 지침 한 버전을 후보(`candidate`)로 저장 → 201 |
| PATCH | `/correction-memories/{id}/status` | 상태 변경 (검증됨·거절·확인 필요) |
| GET | `/correction-memories/{id}` | 한 건 조회 |
| GET | `/correction-memories?memory_key=&status=&error_type=` | 조건 검색 (모두 선택) |

저장 요청 예시:

```json
{
  "memory_key": "memory-deadline-time-001",
  "version": 1,
  "error_type": "DEADLINE_TIME_MISMATCH",
  "field": "application_deadline",
  "applies_when": "공고의 신청 마감 일시를 추출할 때",
  "instruction": "날짜만 명시되면 임의의 시각을 붙이지 않는다.",
  "scope": { "condition_types": ["period"] }
}
```

- 필수: `memory_key`, `version`(1 이상), `error_type`(대문자·숫자·밑줄), `instruction`
- `status`: 생략하거나 `candidate`만 쓸 수 있습니다. 검증을 건너뛰고 활성화되지 않도록 `verified`는 아래 상태 변경으로만 바꿉니다.
- `scope`: 생략하면 `{}`(범위 제한 없음)
- `source_review_id`, `ai_call_id`: 실제로 있는 번호만 넣을 수 있습니다.

상태 변경 요청 예시:

```json
{
  "status": "verified",
  "validation": { "checked_case_ids": ["C01", "C05"], "regression_passed": true },
  "reason": "마감 시각 오류가 고쳐졌고 새로 틀린 사례 없음"
}
```
응답: `{ "memory": { "id": 4, "version": 2, "status": "verified", "...": "..." }, "retired_memory_id": 3, "change_history_id": 1 }`

- 바꿀 수 있는 지침은 `candidate`, `needs_review`뿐입니다. 그 밖의 상태면 409. 거절·폐기된 지침을 다시 쓰려면 새 버전을 저장합니다.
- `verified`: `validation.regression_passed`가 `true`여야 합니다. 같은 `memory_key`의 기존 `verified` 버전은 같은 트랜잭션에서 `retired`가 됩니다(`retired_memory_id`). 더 새로운 버전이 이미 `verified`면 409.
- `rejected`: 기존 `verified` 버전은 그대로 계속 쓰입니다.
- `verified`·`rejected`는 `change_history`에 이유·검증 결과와 함께 남습니다. 로그인이 없어 주체는 `system`으로 기록합니다. `needs_review`는 판정 전이라 이력을 남기지 않습니다(`change_history_id`는 `null`).

### 읽기 요청·결과 (V4 `extraction_runs`·`extraction_conditions`, V5 `run_applied_memories`)

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| POST | `/runs` | 읽기 요청을 대기열에 넣음 → 201. 같은 공고 버전이 이미 대기·실행 중이면 그 실행을 돌려줌 → 200 |
| GET | `/notices/{notice_id}/runs/latest` | 공고 최신 버전의 교정 전(`before`)·교정 후(`after`) 읽기 결과 |

읽기 요청:

```json
{ "task_id": "notice_reading", "notice_version_id": 2 }
```
응답: `{ "extraction_run_id": 11, "notice_version_id": 2, "status": "queued", "requested_at": "...", "already_requested": false }`

- `POST /runs`는 요청을 **대기열에 넣는 데까지**입니다. 실제로 읽는 건 실행기가 대기 중인 실행을 꺼내 추출 AI를 부를 때입니다. 실행기가 없으면 `queued`로 남습니다.
- `task_id`는 지금 `notice_reading` 하나입니다.
- 실행기가 실행 도중 멈추면 그 실행이 `running`으로 남아 같은 공고 버전의 새 요청이 계속 그 실행을 돌려받습니다. 오래 멈춘 실행을 실패로 정리하는 일은 실행기에서 처리합니다(실행 상태를 바꾸는 주체가 실행기이므로).

읽기 결과 (일부):

```json
{
  "notice_id": 2, "notice_version_id": 2,
  "before": {
    "extraction_run_id": 9, "status": "completed", "summary": "...",
    "error_message": null, "requested_at": "...", "started_at": "...", "finished_at": "...",
    "applied_memory_ids": [],
    "conditions": [
      {
        "condition_id": 27, "type": "period", "label": "신청 기간",
        "value": { "start": "2026-11-17 10:00", "end": "2026-11-28 23:59" },
        "base_date": null,
        "evidence": { "document_id": "body-2", "page": null, "quote": "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00" },
        "status": "candidate", "review_reason": null
      }
    ]
  },
  "after": { "extraction_run_id": 10, "applied_memory_ids": [3], "conditions": [ "..." ] },
  "latest_run": { "extraction_run_id": 10, "status": "completed", "requested_at": "..." }
}
```

- 교정 전·후 구분: `run_applied_memories`에 적용 기록이 **없는** 실행 = `before`, **있는** 실행 = `after`. 적용할 지침은 실행기가 실행을 시작할 때 고르고 기록합니다.
- `before`는 끝난 실행(completed·failed·stopped)을 먼저 보여 줍니다. "다시 읽기"로 새 실행이 대기 중이어도 이전 결과가 사라지지 않고, 새 요청은 `latest_run`에 보입니다.
- 실행이 하나도 없으면 `before`·`after`·`latest_run` 모두 `null`입니다.
- `evidence.document_id`는 `GET /notices`의 `documents[].document_id`와 같은 규칙입니다(첨부 `att-{첨부 id}`, 본문 `body-{버전 id}`).
- `value`는 조건 종류마다 모양이 달라 DB의 JSON을 그대로 내보냅니다.

### 조건 검토 (V4 `condition_reviews`)

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| POST | `/reviews` | 조건 검토 한 건 저장 → 201. 같은 트랜잭션에서 조건의 `status`를 검토 결과로 바꿈 |

```json
{
  "extraction_condition_id": 27,
  "verdict": "wrong",
  "result_status": "rejected",
  "error_type": "DEADLINE_TIME_MISMATCH",
  "correct_value": "2026-11-28 18:00",
  "correct_evidence_attachment_id": null,
  "correct_evidence_page": null,
  "correct_evidence_quote": "2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00",
  "reason": "마감 시각을 23:59로 잘못 읽음"
}
```
응답: `{ "review_id": 1, "extraction_condition_id": 27, "condition_status": "rejected", "reviewed_at": "..." }`

- 맞음: `verdict: "correct"`, `result_status: "verified"`, `error_type`은 비움
- 틀림: `verdict: "wrong"`, `result_status`는 확신하면 `rejected`, 애매하면 `needs_review`. `error_type`·`reason` 필수
- `correct_value`: 문장이든 객체든 JSON 그대로 저장합니다(조건 종류별 값 모양은 합의 전이라 검사하지 않음).
- `correct_evidence_attachment_id`: 비우면 본문이 근거. 넣으면 **같은 공고 버전의 첨부**여야 합니다. 쪽 번호(`correct_evidence_page`)는 첨부가 있을 때만.
- 검토로 바뀌는 건 조건의 `status`뿐입니다. 값·근거·확인 필요 이유(`review_reason`)는 AI 결과라 그대로 둡니다(사람의 이유는 검토 기록의 `reason`에 남음). 단, `needs_review`인데 AI가 남긴 이유가 없으면 검토 이유로 채웁니다(DB 규칙).
- 검토 기록은 지우지 않고 쌓입니다. 같은 조건을 다시 검토하면 새 줄이 생기고, 조건의 `status`는 마지막 검토를 따릅니다.
- 검토한 사람(`reviewer_user_id`)은 로그인이 생기면 서버가 채웁니다. 지금은 비어 있습니다.

### 공고 찾기 (조건 비교)

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| POST | `/matches` | 나이·거주지를 공고마다 저장된 조건과 비교해 일치·불일치·확인 필요와 이유를 돌려줌 |

```json
{ "age": 27, "residence": { "region": "서울특별시", "district": "마포구" } }
```
응답 (일부):
```json
{
  "items": [
    {
      "notice_id": 3, "extraction_run_id": 104, "overall": "needs_check", "deadline": "2027-01-20 18:00",
      "checks": [
        { "condition_type": "age", "extraction_condition_id": 1031, "result": "match", "reason": "공고일 기준 만 19~39세 대상이에요 (입력 만 27세)" },
        { "condition_type": "residence", "extraction_condition_id": null, "result": "needs_check", "reason": "원문에서 거주지 조건을 찾지 못했어요. 제한이 없는지 원문을 확인해 주세요" },
        { "condition_type": "period", "extraction_condition_id": 1033, "result": "match", "reason": "1월 20일 18:00까지 신청할 수 있어요 (D-19)" }
      ]
    }
  ]
}
```

- AI를 부르지 않고 저장된 결과만 비교합니다. 입력한 나이·거주지는 저장하지 않습니다.
- `result`는 `match`·`mismatch`·`needs_check`. 하나라도 불일치면 전체도 불일치, 아니고 하나라도 확인 필요면 확인 필요입니다.
- 공고마다 최신 버전에서 끝난 실행 하나를 씁니다. 교정 후 실행을 먼저, 그다음 최근 실행입니다. 읽은 적 없는 공고도 확인 필요로 나옵니다.
- 마감된 공고는 맨 뒤, 나머지는 일치 → 확인 필요 → 불일치 순이고 같은 판정이면 마감이 가까운 순입니다. 최근 공고 200건까지입니다.
- 나이·거주지를 비워도 되고, 비운 항목은 확인 필요가 됩니다.

판정 규칙 (`MatchRules`)

| 경우 | 판정 |
| --- | --- |
| 원문에서 조건을 못 찾음 (`value`가 없음) | 확인 필요. 제한이 없다고 추측하지 않음 |
| 원문에 "제한 없음"이라고 적힘 (`{"unrestricted": true}`) | 일치 |
| 검토에서 틀림(`rejected`)이거나 확인 필요(`needs_review`)인 값 | 범위 안이든 밖이든 확인 필요 |
| 나이가 경계에 걸림 (공고일에 한 살 어렸을 수 있음, 또는 기준일을 모름) | 확인 필요 |
| `서울`·`서울시`·`서울특별시` 같은 줄임말과 옛 이름 | 같은 지역으로 봄. 모르는 이름이면 확인 필요 |
| 구 제한이 있는데 사용자가 구를 넣지 않음 | 확인 필요 |
| 마감일에 시각이 없음 / `24:00` | 그날 끝까지 / 다음 날 00:00 |
| 같은 종류의 조건이 여러 개이고 판정이 서로 다름 | 확인 필요 |

### 오류 응답 (공통)

```json
{ "code": "CHECK_VIOLATION", "message": "DB 규칙에 맞지 않는 값입니다", "details": ["..."] }
```

| HTTP | code | 경우 |
| --- | --- | --- |
| 400 | `VALIDATION_FAILED` | 필수 칸 누락, 형식 오류 (예: 소문자 오류 유형) |
| 400 | `INVALID_JSON` / `INVALID_PARAMETER` | JSON 문법 오류, 주소 값 타입 오류 |
| 400 | `INVALID_REQUEST` | 칸끼리 맞지 않음 (예: 틀림인데 이유 없음, 다른 공고 버전의 첨부를 근거로 지정), 모르는 시·도 이름 |
| 400 | `CHECK_VIOLATION` / `REFERENCE_NOT_FOUND` / `REQUIRED_VALUE_MISSING` | DB 규칙 위반 (`details`에 제약 이름) |
| 404 | `NOT_FOUND` | 없는 공고·공고 버전·조건·지침 |
| 409 | `CONFLICT` | 지금 상태에서 할 수 없는 변경 (예: 폐기된 지침을 `verified`로) |
| 409 | `DUPLICATE` | 같은 `memory_key` + `version`이 이미 있음 |

## 아직 없는 것

- 실행기(`backend/runner`): 대기 중인 실행을 꺼내 추출 AI를 부르고 결과를 저장하는 프로그램. 별도 PR로 올립니다
- 공고 버전 이력(`/notices/{id}/versions`), 수집 현황(`/sources`, `/crawl-runs`, `/crawl-failures`), 성능 평가(`/evaluations/latest`, 평가 테이블은 V6 필요)
- 사용자 인증·권한: 지금은 로컬 개발용으로 누구나 호출할 수 있습니다
- 의미 검색(임베딩), 저장된 요청 알림
