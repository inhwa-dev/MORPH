# 공고 수집과 원문 관리 (`backend/collector`)

공공기관 공고의 원문(HTML 본문·첨부파일·출처·게시일·수집 시각·버전)을 수집해 PostgreSQL V2 테이블에 직접 저장하는 공통 공고 수집기입니다.

## 팀원용 빠른 시작

### 1. 모드 고르기

공고가 필요할 때는 **일반 수집**을 사용하세요. 공고와 첨부파일을 받아 저장하고, 지원하는 첨부에서 글자를 뽑아 DB에 넣습니다. 마감일과 시각은 그다음에 분석기가 골라냅니다.

| 원하는 작업 | 모드 | 결과 |
| --- | --- | --- |
| 공고와 첨부를 받고 첨부 글도 저장 | 일반 수집 | 공고 본문과 첨부 정보, 원본 파일, 읽을 수 있는 첨부 텍스트를 저장합니다. |
| 공고와 첨부 원본까지만 저장 | `--download-only` | 첨부 텍스트 추출을 미룹니다. 일반 수집과 같은 약관·robots.txt 검사를 거칩니다. |
| 전에 받은 파일에서 글만 뽑기 | `--retry-extract` | 아직 텍스트가 없는 첨부를 읽어 DB에 저장합니다. 이미 저장된 원본을 사용합니다. |
| 저장 전에 공고가 어떻게 읽히는지 보기 | `--dry-run` | 사이트에서 공고 정보를 읽고 화면에 출력합니다. 이 모드에는 신규 DB 저장과 첨부 다운로드가 없습니다. |
| 등록된 사이트와 검토 상태 보기 | `--list-sources` | 수집기에서 사용할 사이트 이름을 표시합니다. 외부 사이트에 접속하지 않습니다. |
| 첨부 원본이 필요 없는 본문 수집 | `--no-download` | 본문과 첨부의 이름·주소 같은 정보만 저장합니다. |
| 관심 공고를 찾아 분석 요청까지 보내기 | `--keyword` + `--analysis-api` | 목록 제목에서 관심 단어가 모두 포함된 공고를 저장한 뒤 기존 분석 API에 요청을 넣습니다. |

### 2. 내 PC에서 DB와 수집기 준비

Docker Desktop을 실행하고, 터미널에서 `compose.yaml`과 `compose.collector.yaml`이 같이 있는 **MORPH 저장소 루트**를 엽니다. 아래 명령은 Windows PowerShell과 macOS 터미널에서 한 줄씩 실행할 수 있습니다.

```sh
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml up -d db flyway
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml wait flyway
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml build collector
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml run --rm --no-deps collector --list-sources
```

Flyway가 `status code 0`으로 끝나면 DB 준비가 완료된 상태입니다. 이 이름을 계속 사용하면 이전에 받은 파일과 DB를 다시 연결합니다.

### 3. 검토가 끝난 출처에서 한 건 실행

담당자가 기관 약관을 보고 **이번 작업 범위의 자동 수집·보관·텍스트 처리에 금지 조항이 없는지** 확인합니다. 확인한 약관 주소, 날짜, 대상 범위를 팀 기록에 남깁니다. 수집기는 이 검토 결과와 요청 경로의 `robots.txt` 허용 여부를 확인합니다.

- `--terms-no-prohibition`은 **약관을 검토한 사람이 이번 실행의 결과를 직접 지정**하는 옵션입니다. 적용 범위가 불명확하면 팀 기록에 확인이 필요한 항목을 남깁니다.
- 출처가 기본 비활성 상태라면, 검토가 끝난 출처를 담당자가 먼저 로컬 DB의 `sources`에 활성 상태로 등록해야 합니다. `--list-sources`에서 `source_key`, `list_url`, `default_active`를 확인할 수 있습니다.
- 서울캠퍼스타운에는 사이트에서 명시적인 수집 금지 조항을 확인하지 못한 경우 팀 기준에 따라 로컬 수집과 분석을 허용하는 `site_policy_silent` 상태를 기록했습니다. 시작 전 로컬 DB 출처 활성화가 필요합니다. 기관 이용허락과 서버·외부 AI 사용 범위는 별도입니다.
- 아래는 서울캠퍼스타운 공고 번호 `2977`을 한 건 수집하는 예시입니다.

```sh
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml run --rm collector --source seoul_campustown --notice-id 2977 --limit 1
```

명령 끝에 `--dry-run`을 붙이면 미리 보기, `--download-only`를 붙이면 원본만 저장합니다. 이미 받은 파일만 처리하려면 `--notice-id 2977`을 빼고 `--retry-extract`를 붙입니다. 이때 `--limit 1`은 공고 번호가 아닌 **처리할 첨부 수**를 제한합니다. `--retry-extract --dry-run`을 함께 쓰면 처리할 첨부를 먼저 볼 수 있습니다.

<details>
<summary>담당자용 · 검토된 출처를 처음 활성화하기</summary>

아래 명령으로 **로컬 테스트 DB**를 엽니다.

```sh
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml exec db psql -U morph -d morph
```

`morph=#`가 보이면 아래 SQL의 기관명, 게시판 이름과 목록 주소를 실제 값으로 바꿔 실행합니다. 목록 주소는 `--list-sources`의 `list_url` 값과 같아야 합니다. `is_active`가 `t`로 나오면 활성 상태입니다. 끝나면 `\q`로 PowerShell이나 터미널로 돌아갑니다.

```sql
INSERT INTO sources (organization_name, board_name, list_url, is_active)
VALUES ('검토한 기관명', '검토한 게시판 이름', 'https://example.invalid/notice/list', true)
ON CONFLICT (list_url) DO UPDATE SET is_active = true
RETURNING id, is_active;
```

</details>

### 4. 결과 확인과 마감일 분석

- `status: completed`는 수집이 끝났다는 뜻입니다. `new_count`는 새 공고 수, `attachments_downloaded`는 내려받은 첨부 수입니다. `pdf_text_extracted`와 `document_text.extracted`에서 글자를 뽑은 파일 수를 확인합니다. 실패 수가 있으면 함께 확인합니다.
- `[BLOCKED]`가 뜨면 약관 검토 결과나 robots.txt 상태를, `[SKIPPED]`가 뜨면 출처 활성 여부를 확인합니다.
- 마감일을 확인하려면 서비스 API에서 공고의 `notice_version_id`로 분석을 요청하고 분석기를 실행합니다. 로컬 테스트에서는 `python runner.py --once --extractor regex`를 쓰면 외부 AI 호출 없이 결과를 확인할 수 있습니다. [분석 요청과 조회](../service-api/README.md) · [분석기 실행 방법](../runner/README.md)

관심 공고를 골라 분석 요청까지 보내려면 같은 Compose 프로젝트에서 API를 먼저 켠 뒤 아래 명령을 실행합니다. 아래 예시는 제목에 **입주기업**과 **모집**이 모두 들어간 공고를 최대 2건 찾습니다. 특정 번호만 확인하려면 두 `--keyword` 옵션을 `--notice-id 2977`로 바꾸세요.

```sh
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml up -d --build api
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml run --rm collector --source seoul_campustown --keyword 입주기업 --keyword 모집 --limit 2 --analysis-api http://api:8080
```

`analysis_requests`에서 분석 요청 결과를 확인하세요. `requested`는 분석기 대기열에 들어간 공고입니다. 다운로드 또는 텍스트 추출 재시도가 남아 있으면 `waiting_for_attachments`로 기다립니다. 재시도 한도에 도달하고 본문이 있으면 본문과 읽을 수 있는 첨부로 먼저 분석합니다. 이 경우 수집기 출력에 `needs_attachment_review: true`와 미확인 첨부 ID가 나옵니다. 본문이 비어 있으면 첨부를 계속 기다립니다.

사이트가 같은 다운로드 링크를 복구했다면 기존 수집 명령에 `--notice-id 공고번호 --retry-exhausted-downloads`를 사용하세요. 한도에 도달한 실패 파일을 이번 실행에 한 번씩 더 시도합니다. `--analysis-api`를 함께 쓰면 이전에 완료된 분석의 시작 이후 PDF·HWP 등 지원 문서에서 새 텍스트를 얻었을 때 재분석을 요청합니다. ZIP·XLSX 같은 미지원 파일은 복구 후 원본을 저장하고 기존 분석 결과를 유지합니다.

분석이 이미 실행 중이면 그 사이에 복구된 첨부 텍스트가 현재 분석에 반영되지 않을 수 있습니다. 수집기 출력에 `already_in_progress`와 함께 이 안내가 나오면, 분석이 끝난 뒤 같은 `--notice-id`와 `--analysis-api`로 다시 수집하세요. 재분석이 필요하면 `requested`, 새 첨부 텍스트가 없으면 `already_completed`로 표시됩니다. 아직 대기 중인 분석은 실행을 시작할 때 저장된 첨부 텍스트를 읽습니다. 같은 출처의 수집 실행은 겹치지 않도록 구성합니다.

작업이 끝나면 아래 명령으로 컨테이너를 종료합니다. DB와 첨부파일은 그대로 보관됩니다.

```sh
docker compose -p morph-collector-local -f compose.yaml -f compose.collector.yaml down
```

## 구조 개요 (공통 수집 엔진 + 사이트별 어댑터)

- **공통 수집 엔진:** `config.py`, `models.py`, `hash_util.py`, `http_client.py`, `pdf_extractor.py`, `repository.py`, `main.py`
- **사이트별 어댑터 (`sources/`):**
  - `sources/base.py`: 사이트별 구현이 지켜야 할 공통 인터페이스(`NoticeSiteAdapter`, `ListParseError`)
  - `sources/registry.py`: `--source` 옵션과 기본 출처(`DEFAULT_SOURCE`)를 관리하는 등록표
  - `sources/seoul_youth.py`: 1차 등록 사이트 (`seoul_youth` — 서울특별시 청년몽땅정보통 공지사항, `terms_status="conditional"`)
  - `sources/seoul_campustown.py`: 우선 구현 후보 (`seoul_campustown` — 서울특별시 캠퍼스타운 캠타프로그램, 대학별 청년 창업·교육 모집, 기본 설정 비활성 `default_active=false`, `terms_status="conditional"`)
  - `sources/gh_apply.py`: 우선 구현 후보 (`gh_purchase_rent` 매입임대 `sr7155` / `gh_rent_house` 임대주택 `sr7150` — GH 주택청약·임대센터, 청년 주거 관련 공고 우선 정렬, 기본 설정 비활성 `default_active=false`, `terms_status="unverified"`)
- **저장 테이블(V2):** `sources`, `crawl_runs`, `notices`, `notice_versions`, `notice_attachments`, `crawl_failures`

## 출처 · `robots.txt` · 이용 조건 안전장치

기관 약관에서 이번 작업을 금지하는 조항이 없다는 검토 결과가 있고, `robots.txt`가 요청 경로를 허용하는 출처를 수집합니다.

1. **약관 검토 (`terms_status`):**
   - 검토한 URL, 확인 날짜, 수집·보관·텍스트 처리 범위를 작업 기록에 남깁니다. 금지 조항이 없다고 확인한 출처는 `no_prohibition`으로 등록할 수 있습니다. 한 번만 실행할 때는 출처 설정 변경 없이 `--terms-no-prohibition`으로 이번 검토 결과를 지정합니다. 기존 `confirmed` 출처도 실행할 수 있습니다.
   - `site_policy_silent`는 사이트에 명시적인 금지 조항을 찾지 못해 팀 기준으로 좁은 로컬 이용을 진행하는 출처에 사용합니다. `prohibited`는 금지 조항이 있는 출처이며 플래그를 주어도 중단합니다. `conditional` 및 `unverified`는 검토 결과가 기록되기 전까지 중단합니다.
   - `--download-only`에도 같은 검사를 적용합니다. 이 모드는 원본과 파일 위치만 저장합니다. `--retry-extract`는 약관 검토 결과와 활성 출처의 DB에 기록된 `robots.txt` 허용 상태를 확인한 뒤, 이미 저장한 파일을 외부 접속 없이 처리합니다.
   - 서버 운영·공유 및 외부 AI 전송은 이용 범위를 따로 확인합니다. `--analysis-api`는 공고 버전 번호로 분석을 요청하고, 실행 중인 분석기가 마감일을 계산합니다.
2. **비활성 출처 보호 (`sources.is_active = false` 및 `default_active = false`):**
   - DB에 등록된 출처가 비활성 상태이거나, DB에 아직 등록되지 않은 후보 출처의 기본 설정이 비활성(`default_active=false`)이면 일반 실행과 `--dry-run` 모두 외부 요청을 보내지 않고 즉시 중단(종료 코드 4)합니다. 활성 상태 조회 자체가 DB 오류로 실패한 경우에도 외부 요청 없이 중단(종료 코드 2)합니다.
   - `seoul_campustown`, `gh_purchase_rent`, `gh_rent_house`는 팀 채택 및 자료 이용 범위 확인 전까지 기본 설정에서 비활성(`default_active=false`) 상태로 유지됩니다.
3. **요청 전 출처·경로·리다이렉트 검사:**
   - 승인된 사이트에서도 **목록, 상세, 첨부, 이미지 및 HTTP 리다이렉트(3xx) 목적지**마다 허용 출처(`allowed_origins`)와 `robots.txt` 경로 규칙을 요청 전에 검사합니다.
   - `robots.txt` 경로 규칙은 허용(`Allow`)과 차단(`Disallow`)이 겹칠 때 **가장 구체적인(긴) 규칙을 우선** 적용하며, 길이가 같아 충돌하면 안전하게 차단합니다.
   - `robots.txt`가 `200 OK`의 정상 텍스트 규칙이며 허용일 때만 DB에 `(robots_checked_at, true)`를 저장합니다.
   - `200 OK` 차단·`401`·`403`이면 DB에 `(robots_checked_at, false)`를 저장하고 중단(종료 코드 3)합니다.
   - **`404`(없음), `5xx` 서버 오류, 또는 `HTTP 200`으로 HTML/XML/JSON 오류 페이지가 반환된 경우**에는 허용으로 처리하지 않고 차단하며, 기존 DB에 과거 허용(`true`) 기록이 남아 있더라도 `(NULL, NULL)`로 초기화해 현재 허용된 것처럼 보이지 않게 합니다.

## 버전 관리 · 파일 안전 저장 · 오류 구분

- **첨부파일 무결성 검증 및 내용 변경 감지 (V2 규칙):** PDF 주소가 점검 안내 HTML을 반환하거나 중간에서 잘린·손상된 불완전 PDF(`%%EOF`/`startxref` 누락, `Content-Length` 불일치, `pdfplumber` 구조 파싱 실패)를 반환하면 파일 저장·다운로드 완료 기록·버전 확정 전에 걸러내 기존 첨부와 공고 버전을 그대로 유지합니다. 정상 구조의 스캔(이미지 전용) PDF는 다운로드 완료(`downloaded`)로 보존하고 텍스트 추출 단계(`extract_text`)에서만 분리 기록합니다. 파일명과 URL이 같아도 이전에 정상 다운로드한 파일과 새로 정상 다운로드한 정상 파일의 SHA-256 해시가 달라지면, 이전 버전과 기존 파일을 보존한 채 새 `notice_versions` 행을 생성합니다. 다운로드 실패나 실패 후 재시도만으로는 새 버전을 만들지 않습니다.
- **원자적 파일 저장 및 무결성 복구:** 파일을 같은 디렉터리의 임시 파일에 끝까지 쓰고(`fsync`) 최종 경로로 원자적 교체(`os.replace`)합니다. 기존 파일을 재사용하기 전에는 실제 디스크 파일의 SHA-256 해시를 검증하며, 일부만 저장되었거나 손상된 파일은 재실행 시 자동으로 복구합니다.
- **다운로드 vs 텍스트 추출 상태·재시도 분리 및 오류 구분:**
  - 정상 빈 목록(`found_count=0`, `status='completed'`) / 목록 구조 파싱 실패(`ListParseError`, `status='failed'`, `found_count=NULL`) / 상세 요청 전체 실패(`status='failed'`)를 구분합니다.
  - 파일 다운로드(`download_status`, `download_attempts`, 상한 `COLLECTOR_MAX_ATTACHMENT_ATTEMPTS=3`)와 텍스트 추출(`extracted_text` 및 `crawl_failures.stage='extract_text'` 건수 기반 `extract_status`, 상한 `COLLECTOR_MAX_EXTRACT_ATTEMPTS=3`)을 분리 관리합니다.
  - 다운로드가 끝난 지원 문서는 `--retry-extract`로 외부 요청 없이 다시 읽을 수 있습니다. 다운로드 횟수와 공고 버전은 유지됩니다. `--no-extract-pdf`는 이름을 그대로 유지하며 PDF와 지원 문서의 텍스트 추출을 모두 건너뜁니다.
  - 다운로드 성공 후 텍스트 결과를 DB에 기록하다 DB 오류가 발생하면, `download_status='downloaded'`를 유지해 다운로드 실패(`download_file`)와 구분하고 `extract_text` 오류와 함께 해당 `crawl_runs`를 `failed`로 마감(종료 코드 1)합니다.
  - 실행 중 DB 오류나 예기치 못한 예외가 나더라도 복구 연결로 `crawl_runs`를 `failed`로 마감해 `running` 상태에 방치되지 않도록 처리합니다.
- **지원 문서:** 텍스트 PDF, DOC, DOCX, HWPX, 보호되지 않은 HWP 5 본문의 글을 기존 `notice_attachments.extracted_text` 칸에 저장합니다. Word·한글 문서의 처리 건수는 실행 결과의 `document_text`에서 확인할 수 있습니다.
  - 구형 Word DOC는 Docker 이미지에 포함된 `antiword`로 읽습니다. 기존 이미지를 쓰고 있었다면 `docker compose -f compose.yaml -f compose.collector.yaml build collector`를 다시 실행하세요. 읽을 수 없는 문서는 추출 실패로 기록됩니다.
  - OCR은 후속 범위입니다. 문서 속 이미지와 원본 문서의 시각적인 배치는 텍스트에 포함되지 않습니다.
  - 이 기능의 팀 내 최종 저장 담당과 분석기 연동을 확인해야 합니다. 현재 V2 주석에는 추출 AI(3번)가 이 칸을 채우는 것으로 적혀 있습니다.

## 보안 패치 반영 의존성 (`requirements.txt`)

- `requests==2.33.1` (CVE-2024-47081, CVE-2026-25645 수정 반영)
- `pdfplumber==0.11.11` + `pdfminer.six==20260107` (CVE-2025-64512, CVE-2025-70559 수정 반영)

## 격리된 테스트 환경에서 확인하기 (외부 사이트 호출 없이 합성 테스트)

기존 `compose.yaml`을 수정하지 않고 별도 `compose.collector.yaml`을 함께 지정합니다.

> **DB 테스트 실행 전 주의 (새 격리 프로젝트·빈 DB 사용 및 실제 데이터 정리 방식)**
> - DB 통합 테스트(`tests/test_repository_integration.py`)는 **반드시 이전에 사용한 적 없는 새 Compose 프로젝트 이름**으로 **빈 DB 볼륨**을 새로 만들어 실행하세요. 이미 존재하는 프로젝트 이름을 재사용하면 기존 볼륨의 DB 데이터가 그대로 연결됩니다. (실행 전 `docker volume ls`로 같은 이름의 볼륨이 없는지 확인하세요.)
> - **실제 데이터 정리 방식:**
>   - 저장소 단위 테스트(`test_deduplication_versioning_and_failure_separation`, `test_robots_404_keeps_db_robots_columns_null`)는 단일 트랜잭션 안에서 실행 후 `ROLLBACK`으로 정리합니다.
>   - 실행 흐름 통합 테스트(`run_collection` 호출 테스트)는 실제 커밋·오류 복구를 검증하기 위해 합성 출처(`*.invalid`) 행을 DB에 **`COMMIT`한 뒤**, 각 테스트의 `finally` 블록에서 해당 합성 출처의 행(`crawl_failures` → `notices` → `crawl_runs` → `sources`)을 **`DELETE`로 정리**합니다.
>   - 따라서 공유 DB나 기존 작업용 DB에는 `RUN_DB_TESTS=1`을 실행하지 마세요. 테스트가 중간에 강제 종료되면 합성 행이 해당 격리 볼륨에 남을 수 있습니다.

### Windows PowerShell (`MORPH-collector` 루트 폴더)

```powershell
# 1. 기존 볼륨과 겹치지 않는 새 격리 프로젝트 이름과 빈 포트 지정 (예: 실행 시각 포함)
$env:COMPOSE_PROJECT_NAME = "morph-collector-test-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$env:MORPH_DB_PORT = "55444"
$env:MORPH_API_PORT = "18087"

# 2. 새 빈 DB(PostgreSQL 17 + Flyway V1~V5)와 API 기동 및 수집기 이미지 빌드
docker compose -f compose.yaml -f compose.collector.yaml up -d --build
docker compose -f compose.yaml -f compose.collector.yaml wait flyway
docker compose -f compose.yaml -f compose.collector.yaml build collector

# 3. 등록된 사이트 상태 확인 (외부 요청 없음)
docker compose -f compose.yaml -f compose.collector.yaml run --rm --no-deps collector --list-sources

# 4. 단위 테스트 (파싱·합성 PDF·robots 5xx/규칙 중첩/리다이렉트 차단·--dry-run 비활성 차단·원자적 복구, 외부망·DB 불필요)
docker compose -f compose.yaml -f compose.collector.yaml run --rm --no-deps --entrypoint pytest collector -v tests/test_parser_and_hash.py tests/test_policy_and_adapter.py

# 5. DB 통합 테스트 (새 격리 빈 DB 대상: 일부는 ROLLBACK, run_collection 통합 테스트는 COMMIT 후 finally에서 합성 행 DELETE)
docker compose -f compose.yaml -f compose.collector.yaml run --rm -e RUN_DB_TESTS=1 --entrypoint pytest collector -v tests/test_repository_integration.py

# 6. 종료 (컨테이너만 종료, 테스트 볼륨 보존; 테스트 볼륨까지 삭제하려면 down -v 사용)
docker compose -f compose.yaml -f compose.collector.yaml down
Remove-Item Env:COMPOSE_PROJECT_NAME, Env:MORPH_DB_PORT, Env:MORPH_API_PORT
```

### macOS / Linux (`MORPH-collector` 루트 폴더)

```sh
# 1. 기존 볼륨과 겹치지 않는 새 격리 프로젝트 이름과 빈 포트 지정
export COMPOSE_PROJECT_NAME="morph-collector-test-$(date +%Y%m%d-%H%M%S)"
export MORPH_DB_PORT=55444
export MORPH_API_PORT=18087

# 2. 새 빈 DB(PostgreSQL 17 + Flyway V1~V5)와 API 기동 및 수집기 이미지 빌드
docker compose -f compose.yaml -f compose.collector.yaml up -d --build
docker compose -f compose.yaml -f compose.collector.yaml wait flyway
docker compose -f compose.yaml -f compose.collector.yaml build collector

# 3. 등록된 사이트 상태 확인 및 단위·DB 통합 테스트 실행 (DB 통합 테스트는 COMMIT 후 finally에서 합성 행 DELETE 포함)
docker compose -f compose.yaml -f compose.collector.yaml run --rm --no-deps collector --list-sources
docker compose -f compose.yaml -f compose.collector.yaml run --rm -e RUN_DB_TESTS=1 --entrypoint pytest collector -v

# 4. 종료 (컨테이너만 종료, 테스트 볼륨 보존; 테스트 볼륨까지 삭제하려면 down -v 사용)
docker compose -f compose.yaml -f compose.collector.yaml down
unset COMPOSE_PROJECT_NAME MORPH_DB_PORT MORPH_API_PORT
```

## GH 정정 공고 처리 기준 (같은 게시물 수정 vs 별도 정정 게시물)

- GH 청약공고는 게시물 고유 번호 `pbancNo`를 기준으로 `original_no = pbancNo`, `compare_key = "pbancNo=<번호>"`로 식별합니다(`pbancKndCd`는 상세 주소에만 사용).
  - **같은 게시물 수정(`pbancNo` 동일):** 제목이 `[정정공고]`로 바뀌거나 본문·PDF가 교체되면(또는 `pbancKndCd`가 `01 → 02`로 바뀌어도) 같은 `notices` 행 아래 새 버전(`notice_versions.version_no = 2`)으로 누적됩니다.
  - **별도 게시물 정정 공고(새 `pbancNo` 부여):** 기존 공고에 합치지 않고 **별도 `notices` 행(새 `notice_id`, `version_no = 1`)**으로 구분 저장합니다.
- **원본과 별도 정정 게시물의 직접 연결 한계:** 현재 GH 상세 HTML에는 원본 `pbancNo` 참조 필드가 없고, DB V2 `notices` 테이블과 서비스 API(`/notices`)에도 별도 공고 간 연결 컬럼·관계 테이블이 없습니다. 향후 정식 연결이 필요하면 서비스 백엔드와 협의해 DB 스키마 확장을 검토합니다.

## 후속 확장 범위

- 약관 검토와 팀 채택이 끝난 후보의 검토 결과 기록 및 DB 활성화(`sources.is_active = true`)
- `crawl_jobs` 기반 자동 스케줄링 및 작업 큐(`FOR UPDATE SKIP LOCKED`)
- `collection_rules` DB 규칙 버전 연동
