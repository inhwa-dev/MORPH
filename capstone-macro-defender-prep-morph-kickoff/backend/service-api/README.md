# service-api (서비스 백엔드)

공고 조회와 교정 지침 저장·조회를 제공하는 API 서버입니다. Spring Boot 4.2, Java 21, Gradle을 씁니다.

- DB 구조는 이 앱이 만들지 않습니다. Flyway(`backend/db/migration`, V1~V5)가 만들고, 앱은 엔티티와 DB가 맞는지 검사만 합니다(`ddl-auto: validate`).
- 공고 데이터는 수집 프로그램이 DB에 넣습니다. 이 앱은 공고를 **읽기만** 합니다.

## 실행 (로컬)

1. 저장소 최상위에서 DB를 켭니다 (저장소 README의 "로컬 DB 실행" 참고).
2. 개발용 가상 공고가 필요하면 넣습니다.
   ```sh
   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
     < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_notices.sql
   ```
3. 이 폴더에서 실행합니다. `Started ServiceApiApplication`이 나오면 `http://localhost:8080`에서 동작합니다.
   ```sh
   ./gradlew bootRun        # Windows: gradlew.bat bootRun
   ```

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
| POST | `/correction-memories` | 지침 한 버전 저장 → 201 |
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
- `status`: 생략하면 `candidate`. `verified`는 `validation`(검증 결과 JSON 객체)이 있어야 저장됩니다.
- `scope`: 생략하면 `{}`(범위 제한 없음)
- `source_review_id`, `ai_call_id`: 실제로 있는 번호만 넣을 수 있습니다.

### 오류 응답 (공통)

```json
{ "code": "CHECK_VIOLATION", "message": "DB 규칙에 맞지 않는 값입니다", "details": ["..."] }
```

| HTTP | code | 경우 |
| --- | --- | --- |
| 400 | `VALIDATION_FAILED` | 필수 칸 누락, 형식 오류 (예: 소문자 오류 유형) |
| 400 | `INVALID_JSON` / `INVALID_PARAMETER` | JSON 문법 오류, 주소 값 타입 오류 |
| 400 | `CHECK_VIOLATION` / `REFERENCE_NOT_FOUND` / `REQUIRED_VALUE_MISSING` | DB 규칙 위반 (`details`에 제약 이름) |
| 404 | `NOT_FOUND` | 없는 공고·지침 |
| 409 | `DUPLICATE` | 같은 `memory_key` + `version`이 이미 있음 |

## 아직 없는 것

- 읽기 실행·조건 조회(`/notices/{id}/runs/latest`), 읽기 요청(`/runs`), 검토 저장(`/reviews`): 프론트 화면 초안에 있는 나머지 API
- 사용자 인증·권한: 지금은 로컬 개발용으로 누구나 호출할 수 있습니다
- 의미 검색(임베딩), 저장된 요청 알림
