# frontend (사용자 화면)

공고 원문과 AI가 읽은 조건을 나란히 보고, 조건마다 맞음·틀림을 검토하고, 교정 전후와 교정 지침을 확인하는 화면입니다.
HTML·CSS·JS만 씁니다. 설치·빌드는 없습니다. (`mock-site/`는 수집 테스트용 데모 게시판이라 이 화면과 별개입니다.)

| 파일 | 내용 |
| --- | --- |
| `index.html` | 화면 구조 |
| `style.css` | 디자인 |
| `app.js` | 데이터 불러오기, 화면 그리기, 검토 보내기. 맨 위 `api` 부분만 서버와 통신 |

## 실행

### 예시 데이터로 보기
`index.html`을 브라우저로 열면 됩니다. 서버가 없어도 가상 공고 2건과 예시 읽기 결과로 모든 화면이 동작합니다.

### 서비스 백엔드에 연결해서 보기
1. 서비스 백엔드(`backend/service-api`)를 켭니다. 방법은 그 폴더의 README를 따릅니다. DB에 가상 공고(`dev/sample_notices.sql`)를 넣어 두면 바로 확인할 수 있습니다.
2. 이 폴더에서 화면을 **http://localhost 주소로** 엽니다. 파일을 더블클릭해서 연 화면(`file://`)은 브라우저가 API 호출을 막습니다(CORS).
   ```sh
   python -m http.server 5500      # 또는 VS Code Live Server
   ```
3. 주소 뒤에 API 주소를 붙입니다.
   ```
   http://localhost:5500/index.html?api=http://localhost:8080
   ```
   - 매번 붙이기 싫으면 `app.js` 맨 위 `DEFAULT_API_BASE`에 적습니다.
   - `?api=off`를 붙이면 예시 데이터만 씁니다.
   - 로고 옆에 `API 연결 · localhost:8080`이 보이면 연결된 것입니다. 연결에 실패하면 빨간 안내가 뜨고 예시 데이터로 보여 줍니다.

## 화면

위쪽 메뉴로 네 화면을 오갑니다. 주소(`#/notices`, `#/queue`, `#/eval`, `#/crawl`)로 바로 열 수도 있습니다.

| 화면 | 내용 |
| --- | --- |
| 공고 | 공고 하나의 원문·조건·검토 (아래 탭) |
| 확인 목록 | 모든 공고에서 `needs_review`(확인 필요)와 검토 전 `candidate` 조건을 모아 바로 맞음·틀림 검토. 메뉴의 숫자는 확인 필요 개수 |
| 성능 평가 | 교정 전후 정확도. **교정에 쓴 공고 다시 읽기**와 **처음 보는 공고**를 따로 보여 줍니다(kickoff.md 2주 점검 기준). 조건 종류별·오류 유형별 변화, 교정 후 새로 틀린 조건 |
| 수집 현황 | 출처별 마지막 수집 결과, 최근 수집 실행, 단계별(접속·본문·첨부·글자 추출) 실패 기록 |

공고 화면의 탭:

| 탭 | 내용 |
| --- | --- |
| 원문과 조건 | 본문·첨부 원문과 AI가 읽은 조건. 조건을 누르면 원문의 근거 문장이 강조됩니다. 기준일 누락, 원문에 없는 근거를 표시합니다. 다운로드 전이거나 글자 추출 전인 첨부는 그 상태를 보여 줍니다. |
| 교정 전후 | 적용한 교정 지침과 교정 전후 값 비교 |
| 검토 기록 | 남긴 맞음·틀림 검토와 `POST /reviews`로 보내는 데이터. 서버에 저장 못 한 검토도 브라우저에 보관되어 새로고침해도 남고, JSON·CSV로 내보낼 수 있습니다(역할 5 정답·평가 자료용). API가 생기면 ‘서버로 다시 보내기’ |
| 수정 이력 | 공고 버전이 여럿이면 바로 앞 버전과 본문 비교. 바뀐 줄은 단어 단위로 강조 |
| 교정 기억 | 저장된 교정 지침 목록. 상태(적용 중·후보 등)로 거를 수 있습니다. |

상단 검색은 제목·기관·본문·첨부 글자에서 찾습니다. 공백으로 나눈 단어가 모두 들어 있는 공고만 남습니다.

**공고가 많을 때**: 상단에는 5건(지금 보는 공고 포함)만 보이고, `전체 공고 N건` 버튼으로 목록 창을 열어 검색하거나 상태(확인 필요·읽기 전·읽기 완료)로 거를 수 있습니다. 각 공고의 읽기 결과는 첫 화면을 띄운 뒤 동시에 6건씩 불러옵니다.

**주소**: 보고 있는 공고와 탭이 주소(`#/notices/{notice_id}/{탭}`)에 남아서 새로고침하거나 링크를 보내도 같은 화면이 열립니다.

**사용 안내**: 헤더의 `?` 버튼이나 `?` 키. 처음 온 사람에게는 `처음이세요? 사용 안내` 버튼이 한 번 보입니다.

**원문 드래그로 근거 지정**: 원문에서 문장을 드래그하면 조건을 고르는 작은 메뉴가 뜹니다. 고르면 오류 수정 창이 그 문장(올바른 근거)과 첨부 번호로 채워져 열립니다.

**단축키** (확인 목록): `J`/`K` 이동, `Y` 맞음, `N` 틀림, `O` 원문 보기. 어디서든 `/`는 검색. 자판 위치로 판단해서 한글 입력 상태에서도 동작합니다.

## API 연결 상태

이름 규칙은 `docs/interface_rules.md`와 DB(V4 `extraction_runs`·`extraction_conditions`·`condition_reviews`, V5 `correction_memories`)를 따릅니다.

| API | 서비스 백엔드 | 화면 |
| --- | --- | --- |
| `GET /notices?limit=` | 있음 (PR #6) | 실제 호출 |
| `GET /correction-memories?status=` | 있음 (PR #6) | 실제 호출 (교정 기억 탭) |
| `GET /correction-memories/{id}` | 있음 (PR #6) | 실제 호출 (교정 전후의 적용 지침) |
| `GET /notices/{notice_id}/runs/latest` | **없음** | 404면 예시 읽기 결과를 붙이고 `예시 읽기 결과`로 표시 |
| `POST /runs` | **없음** | 404면 예시 결과를 다시 보여 줌 |
| `POST /reviews` | **없음** | 404면 화면에만 기록하고 `서버 저장 안 됨`으로 표시 |
| `GET /notices/{notice_id}/versions` | **없음** | 예시 이전 버전으로 수정 이력 표시 |
| `GET /evaluations/latest` | **없음** (평가 테이블도 없음) | 예시 수치 + `예시 수치` 표시 |
| `GET /sources`, `GET /crawl-runs`, `GET /crawl-failures` | **없음** | 예시 데이터 + `예시 데이터` 표시 |

없는 API는 서버가 공통 오류 형식(`code`)이 아닌 404를 줄 때만 "아직 없음"으로 봅니다. 그 밖의 오류는 `message (code)`로 알려 줍니다.

### 백엔드에 필요한 API (제안)

**`GET /notices/{notice_id}/runs/latest`** — 그 공고 최신 버전의 읽기 결과. 교정 후 다시 읽은 실행이 있으면 `after`에 넣습니다.
```json
{
  "before": {
    "extraction_run_id": 101,
    "status": "completed",
    "applied_memory_ids": [],
    "conditions": [
      {
        "condition_id": 1001,
        "type": "age",
        "label": "나이",
        "value": { "min": 19, "max": 34 },
        "base_date": null,
        "evidence": { "document_id": "body-2", "page": null, "quote": "만 19세 이상 34세 이하입니다." },
        "status": "candidate",
        "review_reason": null
      }
    ]
  },
  "after": null
}
```
- `condition_id` = `extraction_conditions.id`
- `evidence.document_id`는 `GET /notices`의 문서 id와 같은 규칙입니다. `evidence_attachment_id`가 있으면 `att-{첨부 id}`, 없으면 본문 `body-{버전 id}`.
- `status`는 실행 진행 단계만 씁니다. "확인 필요" 표시는 조건 중 `needs_review`가 있으면 화면이 계산합니다.
- `applied_memory_ids`는 `correction_memories.id`이고, 화면이 `GET /correction-memories/{id}`로 내용을 불러옵니다.

**`POST /runs`** — 읽기 요청
```json
{ "task_id": "notice_reading", "notice_version_id": 2 }
```
응답: `{ "extraction_run_id": 103, "status": "queued" }`

**`POST /reviews`** — 조건 검토 한 건. 칸 이름은 `condition_reviews` 그대로입니다.
```json
{
  "extraction_condition_id": 1013,
  "verdict": "wrong",
  "result_status": "needs_review",
  "error_type": "MISSING_EXCEPTION",
  "correct_value": null,
  "correct_evidence_attachment_id": 2,
  "correct_evidence_page": 2,
  "correct_evidence_quote": "단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다.",
  "reason": "예외 조건 확인 필요"
}
```
- 맞음: `verdict: "correct"`, `result_status: "verified"`, 나머지 `null`
- 틀림: `result_status`는 확신하면 `rejected`, 애매하면 `needs_review`. `error_type`·`reason` 필수
- `correct_value`
  - 신청 기간(`period`): 날짜·시각을 골라서 교정 코드 형식으로 보냅니다. `{"end": "2026-03-13 16:00"}`, 공고에 시각이 없으면 `{"end": "2026-03-13"}`. 날짜를 비우면 `null`
  - 나머지 조건: 사람이 입력한 문장 그대로(JSON 문자열)
- 오류 유형에 마감일 오류 두 개를 추가했습니다(교정 코드 이름 그대로): `DEADLINE_DATE_MISMATCH`(마감 날짜 오류), `DEADLINE_TIME_MISMATCH`(마감 시각 오류). 고른 마감일이 AI 값과 날짜가 다르면 날짜 오류, 시각만 다르면 시각 오류가 미리 선택됩니다.
- 응답: `{ "review_id": 1 }`. 저장 후 서버가 조건의 `status`를 `result_status`로 바꿉니다(V4 주석).

**`GET /notices/{notice_id}/versions`** — 그 공고의 모든 버전(오래된 순). 칸: `notice_version_id`, `version_no`, `title`, `body_text`, `posted_raw`, `collected_at`

**`GET /evaluations/latest`** — 가장 최근 평가. 평가 결과를 담을 테이블이 아직 없어서 모양만 제안합니다.
```json
{
  "evaluation_id": 1,
  "label": "교정 기억 1차 적용 평가",
  "created_at": "2026-12-15T18:00:00+09:00",
  "memory_ids": [1],
  "sets": [
    {
      "set_type": "unseen",
      "notice_count": 20,
      "condition_count": 74,
      "before_correct": 52,
      "after_correct": 60,
      "by_condition_type": [{ "type": "age", "total": 20, "before_correct": 9, "after_correct": 17 }],
      "errors_before": { "MISSING_BASE_DATE": 11, "MISSING_EXCEPTION": 5 },
      "errors_after": { "MISSING_BASE_DATE": 3, "MISSING_EXCEPTION": 5 },
      "regressions": [{ "notice_title": "...", "condition_type": "age", "note": "교정 전 맞았는데 교정 후 틀림" }]
    }
  ]
}
```
- `set_type`: `correction_rerun`(교정에 쓴 공고 재실행) 또는 `unseen`(처음 보는 공고). 둘을 섞지 않습니다.
- 맞은 수 + 오류 유형별 개수의 합 = 조건 수가 되도록 셉니다.

**`GET /sources`** — `sources` 칸 + 마지막 수집 실행(`last_run`, 없으면 `null`)
```json
[{ "source_id": 1, "organization_name": "...", "board_name": "...", "list_url": "...", "is_active": true,
   "robots_checked_at": "...", "robots_allowed": true,
   "last_run": { "crawl_run_id": 5, "status": "completed", "started_at": "...", "finished_at": "...",
                 "found_count": 24, "new_count": 2, "changed_count": 1, "failed_count": 1 } }]
```

**`GET /crawl-runs?limit=`** — `crawl_runs` 최신순. 칸: `crawl_run_id`, `source_id`, `status`, `started_at`, `finished_at`, `found_count`, `new_count`, `changed_count`, `failed_count`

**`GET /crawl-failures?limit=`** — `crawl_failures` 최신순. 칸: `id`, `source_id`, `crawl_run_id`, `stage`, `target_title`, `target_url`, `reason`, `failed_at`

확인 목록은 지금 화면이 공고별 읽기 결과를 모아서 만듭니다. 공고가 많아지면 `GET /conditions?status=needs_review` 같은 API가 있는 편이 낫습니다.

## 확인한 것

- 예시 데이터 모드: 모든 탭, 검색, 맞음·틀림 검토, 다운로드 대기 첨부, 날짜만 있는 게시일
- 실제 DB 연결: V1~V5를 적용한 PostgreSQL에 `sample_notices.sql`과 교정 지침 2건을 넣고, service-api(PR #6)의 `NoticeService`·`CorrectionMemoryService` 응답 규칙을 그대로 옮긴 테스트 서버로 `GET /notices`, `GET /correction-memories`를 불러 화면 확인. DB id가 예시와 달라도 근거 문서와 첨부 번호가 맞게 연결됨. (Spring 앱 자체로는 아직 확인 못 함)
- 서버가 꺼졌을 때: 안내 표시 후 예시 데이터로 전환
- 확인 목록: 맞음·틀림 검토 후 목록과 메뉴 숫자가 바로 줄어듦, ‘원문 보기’로 해당 공고·근거 문장으로 이동
- 성능 평가·수집 현황: API가 없을 때 예시로 표시, 막대에 마우스·키보드 포커스로 정확한 수치 표시
- 검토 보관: 새로고침 후 유지, CSV에 쉼표·따옴표·줄바꿈이 섞여도 엑셀에서 안 깨짐, 기록 지우기는 두 번 눌러야 실행
- 수정 이력: 줄 단위 + 단어 단위 비교, 빈 줄 변화는 개수에서 제외
- 단축키: 이동·검토·원문 이동, 오류 수정 창이 열려 있거나 입력 중일 때는 꺼짐, 한글 입력 상태(IME) 키 이벤트로도 동작
- 원문 드래그: 각주 번호는 빼고 문장만, 첨부에서 고르면 첨부 번호 자동 입력
- 접근성 자동 검사(axe-core, WCAG 2 A·AA + best-practice): 라이트·다크 모드 모든 화면 위반 0건, PC·모바일(390px) 화면 확인
- 신청 기간 검토: 날짜·시각 → `{"end": "YYYY-MM-DD HH:MM"}`, 날짜만 → `{"end": "YYYY-MM-DD"}`, 시각만 넣으면 저장 막힘. 실행기가 저장하는 `{"end": ...}`(시작일 없음) 값도 "11월 28일 18:00까지"로 표시
- 다크 모드: 오른쪽 위 해/달 버튼으로 전환, 고른 값은 다음에 열어도 유지. 고른 적 없으면 기기 설정(라이트/다크)을 따라감. 처음 열 때 흰 화면이 번쩍이지 않음
- 공고 120건 가짜 서버: 첫 공고 즉시 표시, 읽기 결과 동시 요청 최대 8, 목록 창 검색·상태 거르기
- API 연결 실패 시 `다시 시도`로 보던 화면 그대로 다시 불러오기
