-- =====================================================================
-- V2__collection_tables.sql
-- 출처 · 수집 규칙 · 공고 · 공고 버전 · 첨부 · 수집 운영(실행 기록, 실패 기록, 작업 큐)
-- 상태: [제안] 2026-12-01 수집·인프라 백엔드가 정리한 항목 기준, 12-03 수집·인프라 백엔드 피드백 2건 반영
--       (다운로드 실패 시 기존 버전 유지·재시도, 수집 실행의 찾은 공고 수).
--
-- 쓰는 사람과 구조 담당
--   - 데이터를 넣고 고치는 건 수집·인프라 백엔드(크롤러). 단, 첨부의 텍스트 추출 결과는 추출 AI가 채운다.
--   - 테이블 구조 변경은 서비스 백엔드만, 이 폴더의 마이그레이션 파일로만. [확정]
--
-- 테이블 관계 한눈에 (1:N은 왼쪽 1개에 오른쪽 여러 개)
--   sources 1─N collection_rules        출처 하나에 규칙 버전 여러 개
--   sources 1─N notices                 출처(게시판) 하나에 공고 여러 개
--   notices 1─N notice_versions         공고 하나에 버전 여러 개
--   notice_versions 1─N notice_attachments  버전 하나에 첨부·이미지 여러 개
--   sources 1─N crawl_jobs / crawl_runs / crawl_failures
--
-- 삭제 정책
--   - 출처는 지우지 않고 is_active = false로 끈다. 그래서 출처를 가리키는 외래키는 기본값(RESTRICT):
--     공고나 수집 기록이 남아 있는 출처는 실수로 지워지지 않는다.
--   - 공고 → 버전 → 첨부는 한 덩어리라 CASCADE: 잘못 수집한 공고를 지우면 딸린 것도 같이 지워진다.
--     단, 교정 지침의 근거로 쓰인 공고 버전이 있으면 삭제가 막힌다(V5, 근거 보호).
-- =====================================================================


-- =====================================================================
-- 1. sources : 출처 (기관의 게시판 하나 = 한 줄)
-- =====================================================================
CREATE TABLE sources (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = source_id

  organization_name TEXT NOT NULL,
                    -- 기관명. 예: 천안시청
                    -- 기관 테이블을 따로 두지 않았다. 지금 기관의 속성이 이름 하나뿐이라 나눠도 얻는 게 없다.
                    -- 기관 단위 정보(지역, 기관 종류 등)가 생겨서 검색 조건에 쓰게 되면 그때 분리한다.

  board_name        TEXT NOT NULL,     -- 게시판명. 예: 공지사항

  list_url          TEXT NOT NULL UNIQUE,
                    -- 목록 페이지 URL. 같은 게시판을 두 번 등록하지 못하게 중복 불가.

  is_active         BOOLEAN NOT NULL DEFAULT true,
                    -- 수집 대상 여부. 출처를 지우는 대신 끈다(수집 기록·공고를 보존하기 위해).

  robots_checked_at TIMESTAMPTZ,
  robots_allowed    BOOLEAN,
                    -- robots.txt 확인 결과. 확인한 적 없으면 둘 다 비어 있음.
                    -- 수집 허용 여부를 기록해 두면 "이용 조건을 확인하고 수집했다"를 근거로 보여 줄 수 있다.

  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_sources_robots_pair
    CHECK ((robots_checked_at IS NULL) = (robots_allowed IS NULL))
    -- 확인 시각과 결과는 둘 다 있거나 둘 다 없어야 한다.
);

CREATE TRIGGER trg_sources_updated_at
  BEFORE UPDATE ON sources
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 2. collection_rules : 수집 규칙 (출처별로 버전 관리)
-- =====================================================================
-- 목록·상세·본문·첨부를 어떻게 읽는지, 비교 키를 URL의 어느 부분에서 뽑는지를 담는다.
-- 규칙을 고칠 때 기존 줄을 덮어쓰지 않고 새 버전을 한 줄 추가한다.
-- → 수집 실행 기록이 "몇 번 규칙으로 돌았는지"를 가리킬 수 있고, 문제가 생기면 이전 버전으로 되돌릴 수 있다.
-- 누가 왜 바꿨는지는 change_history(V3)에 남긴다. (target_type = 'collection_rule')
CREATE TABLE collection_rules (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  source_id   BIGINT NOT NULL REFERENCES sources(id),

  version     INTEGER NOT NULL CHECK (version >= 1),
              -- 출처 안에서의 규칙 버전 번호. 1, 2, 3…

  rule        JSONB NOT NULL
              CHECK (jsonb_typeof(rule) = 'object'),
              -- 규칙 내용. 예: {"list": {...}, "detail": {...}, "body": {...},
              --               "attachments": {...}, "compare_key": {"from_url_params": ["nttId"]}}
              -- 형식은 수집·인프라 백엔드와 적응·개선 AI가 정한다 [협의 필요]. 사이트마다 필요한 항목이 달라 JSONB로 둔다.

  status      TEXT NOT NULL DEFAULT 'candidate'
              CHECK (status IN ('candidate', 'active', 'rejected', 'retired')),
              -- candidate: 검증 전 후보 / active: 지금 쓰는 규칙 / rejected: 검증 실패 / retired: 예전에 쓰던 규칙

  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  UNIQUE (source_id, version)
  -- 같은 출처에 같은 버전 번호가 두 번 생기지 않게. (source_id 외래키 인덱스 역할도 함)
);

CREATE UNIQUE INDEX uq_collection_rules_one_active
  ON collection_rules (source_id)
  WHERE status = 'active';
  -- 부분 UNIQUE 인덱스: 출처 하나에 active 규칙은 최대 1개.
  -- 새 규칙을 active로 바꾸기 전에 기존 active를 retired로 바꿔야 한다(한 트랜잭션 안에서).

CREATE TRIGGER trg_collection_rules_updated_at
  BEFORE UPDATE ON collection_rules
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 3. notices : 공고 식별 (버전과 상관없이 "같은 공고"를 대표하는 한 줄)
-- =====================================================================
-- 수집·인프라 백엔드의 규칙: 중복 여부는 "소속 게시판 + 원본 게시글 번호", 번호가 없으면 "소속 게시판 + 비교용 URL"로 판단.
-- 처음 보는 공고면 새 줄(새 notice_id), 이미 있는 공고면 기존 줄을 쓴다.
CREATE TABLE notices (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = notice_id

  source_id     BIGINT NOT NULL REFERENCES sources(id),
                -- 소속 게시판.

  original_no   TEXT,
                -- 원본 게시글 번호. 영문이 섞인 경우가 있어 숫자가 아니라 글자 칸.
                -- 예: 천안시청 nttId=B000000517046St8xS6

  compare_key   TEXT,
                -- 비교 키(수집·인프라 백엔드의 "비교용 URL"). 상세 URL에서 게시판마다 달라지지 않는 공통 부분을 빼고
                -- 공고를 구별하는 부분만 남긴 값. 예: nttId=B000000517046St8xS6
                -- 어느 부분을 뽑을지는 수집 규칙의 compare_key 항목에 정의한다.

  detail_url    TEXT NOT NULL,
                -- 사용자에게 보여 줄 상세 URL. 주소창에 안 보이는 세부 주소까지 포함한 전체 주소.

  first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),   -- 처음 수집한 시각
  last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                -- 마지막으로 게시판에서 확인된 시각. 오래 갱신되지 않으면 원문이 삭제됐을 가능성.
                -- (수정이 없어도 확인될 때마다 수집·인프라 백엔드가 갱신)

  CONSTRAINT chk_notices_identity
    CHECK (original_no IS NOT NULL OR compare_key IS NOT NULL),
    -- 판별 기준이 하나도 없는 공고는 저장할 수 없다(중복 판별 불가).

  CONSTRAINT chk_notices_seen_order
    CHECK (last_seen_at >= first_seen_at),

  UNIQUE (source_id, original_no),
  UNIQUE (source_id, compare_key)
  -- 같은 게시판 안에서 같은 번호·같은 비교 키는 같은 공고다 → 두 번 저장되면 DB가 막는다.
  -- 빈칸(NULL)끼리는 같은 값으로 보지 않으므로, 번호가 없는 공고 여러 개는 문제없이 들어간다.
);


-- =====================================================================
-- 4. notice_versions : 공고 버전 (공고 내용이 바뀔 때마다 한 줄)
-- =====================================================================
-- ※ 수집·인프라 백엔드 안에서 바꾼 점: 수집·인프라 백엔드는 "변경 시 버전 ID 유지, 버전 번호만 +1"로 정리했다.
--   그런데 첨부·이미지·공고정리가 버전 ID를 가리키므로, 버전 ID가 같으면 v1과 v2의 첨부를 구분할 수 없다.
--   → 버전마다 새 버전 ID(id)를 주고, (notice_id, version_no)를 중복 불가로 묶는다.
--     공고 ID 유지 + 번호 +1이라는 수집·인프라 백엔드의 의도는 그대로다.
CREATE TABLE notice_versions (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = notice_version_id

  notice_id     BIGINT NOT NULL REFERENCES notices(id) ON DELETE CASCADE,

  version_no    INTEGER NOT NULL CHECK (version_no >= 1),
                -- 공고 안에서의 버전 번호. 첫 수집 = 1, 바뀔 때마다 +1.

  title         TEXT NOT NULL,

  body_html     TEXT NOT NULL,
                -- 본문 원본 HTML. 텍스트 변환이 잘못됐을 때 다시 수집하지 않고 다시 변환할 수 있게 보관.
                -- (원문이 삭제·개편되면 다시 수집할 수 없다)
  body_text     TEXT NOT NULL,
                -- 본문을 원래 문장 그대로 텍스트로 바꾼 것(수집·인프라 백엔드가 변환). 추출 AI와 검색이 이 칸을 쓴다.
                -- 본문 없이 첨부만 있는 공고는 빈 문자열('').

  posted_raw    TEXT,
                -- 게시판에 표시된 게시일 원문 그대로. 예: "2026.11.28", "2026-11-28 14:00"
  posted_date   DATE,
  posted_time   TIME,
                -- posted_raw를 날짜·시각으로 바꾼 값. 정렬·기간 검색은 이 칸으로 한다.
                -- 시각이 표시되지 않은 게시판은 posted_time이 비어 있다 → 없는 시각을 지어내지 않는다.
                -- (팀장 PR의 마감일 문제 "날짜만 있는데 23:59를 붙임"과 같은 종류의 실수 방지)
                -- 국내 공공기관 게시판이라 한국 시간(KST) 기준으로 본다.

  content_hash  TEXT NOT NULL,
                -- 변경 감지용 지문. 제목 + 본문 텍스트 + 게시일 + 첨부·이미지 "목록"(파일명·링크)을 합쳐서 만든 해시.
                -- HTML이 아니라 텍스트 기준인 이유: 조회수·배너처럼 내용과 무관한 HTML 변화로
                -- 새 버전이 생기는 걸 막기 위해. 지문이 직전 버전과 다를 때만 새 버전을 만든다.
                -- ※ 파일 "내용" 해시는 지문에 넣지 않는다(12/03 수집·인프라 백엔드 피드백 반영):
                --   다운로드에 실패하면 해시가 없어서 지문이 달라지고, 나중에 재시도로 해시가 생기면
                --   또 달라져서 가짜 새 버전이 생긴다. 파일 내용 변경은 같은 파일명·링크의 첨부를
                --   양쪽 다 받았을 때만 해시끼리 따로 비교해서 판단한다(수집·인프라 백엔드 구현).
                -- ※ 같은 지문이 다시 나올 수 있으므로(내용을 바꿨다가 되돌린 경우) UNIQUE를 걸지 않는다.

  collected_at  TIMESTAMPTZ NOT NULL DEFAULT now(),   -- 이 버전을 수집한 시각

  crawl_run_id  BIGINT,
                -- 이 버전을 만든 수집 실행. 외래키는 아래 crawl_runs 생성 뒤에 ALTER로 연결한다.

  UNIQUE (notice_id, version_no),
  -- 한 공고에 같은 번호의 버전은 하나. (notice_id 외래키 인덱스 역할,
  --  "최신 버전" 조회도 이 인덱스를 거꾸로 읽어서 빠르게 처리된다)

  CONSTRAINT chk_notice_versions_posted
    CHECK (posted_time IS NULL OR posted_date IS NOT NULL)
    -- 날짜 없이 시각만 있을 수는 없다.
);

CREATE INDEX idx_notice_versions_title_trgm
  ON notice_versions USING gin (title gin_trgm_ops);
CREATE INDEX idx_notice_versions_body_trgm
  ON notice_versions USING gin (body_text gin_trgm_ops);
  -- 키워드 부분 검색용 트라이그램 인덱스. "청년"처럼 단어 일부로 찾아도 빠르게 찾는다.

CREATE INDEX idx_notice_versions_posted
  ON notice_versions (posted_date DESC);
  -- "최근 게시순" 정렬·기간 검색용.


-- =====================================================================
-- 5. notice_attachments : 첨부파일 · 본문 이미지
-- =====================================================================
-- 수집·인프라 백엔드는 파일과 이미지를 따로 정리했지만, 칸이 거의 같아서(원본 위치·저장 위치·해시·크기·다운로드 상태)
-- 한 테이블에 두고 kind로 구분한다. 다운로드·저장·텍스트 추출 코드를 한 벌만 짜면 되고,
-- "이 버전에 딸린 자료 전부"를 한 번에 조회할 수 있다.
-- 같은 파일이 v1과 v2에 모두 붙어 있으면 줄은 버전마다 따로 생기고, 실제 파일은 같은 해시로 한 번만 저장한다.
CREATE TABLE notice_attachments (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  notice_version_id BIGINT NOT NULL REFERENCES notice_versions(id) ON DELETE CASCADE,

  kind              TEXT NOT NULL CHECK (kind IN ('file', 'image')),
                    -- file: 첨부파일 / image: 본문 이미지

  position          INTEGER CHECK (position >= 1),
                    -- 이미지의 본문 내 등장 순서(1부터). 첨부파일은 순서가 의미 없다는 수집·인프라 백엔드 의견에 따라 비워 둔다.

  original_name     TEXT,
                    -- 원본 파일명. 첨부파일은 필수, 이미지는 없을 수 있다.
  file_ext          TEXT CHECK (file_ext = lower(file_ext)),
                    -- 형식(확장자). 파일명에서 뽑는다. 예: hwp, hwpx, pdf, png
                    -- HWP와 PDF는 텍스트 추출 방법이 달라서 형식이 꼭 필요하다. 소문자로 통일.

  source_url        TEXT,
                    -- 원본 다운로드 URL(첨부) 또는 이미지 URL. 확보 가능한 경우만.

  download_status   TEXT NOT NULL DEFAULT 'pending'
                    CHECK (download_status IN ('pending', 'downloaded', 'failed')),
                    -- 다운로드만 실패한 경우(12/03 수집·인프라 백엔드 피드백): 첨부가 삭제·교체됐다고 판단하지 않는다.
                    -- 기존 공고 버전을 그대로 두고, 이 줄을 failed로 표시 + crawl_failures에 기록한 뒤 재시도한다.
  download_attempts INTEGER NOT NULL DEFAULT 0 CHECK (download_attempts >= 0),
                    -- 다운로드 시도 횟수. 재시도할 때마다 +1. 상한(예: 3회)을 넘으면 더 시도하지 않는다
                    -- (무한 재시도 방지, 상한 값은 수집·인프라 백엔드 구현에서 정함).
  storage_key       TEXT,
                    -- 저장 위치(경로 또는 저장소 ID). 실제 저장 방식(볼륨 / MinIO 등)은 수집·인프라 백엔드의 실행 환경에서 정한다.
  file_hash         TEXT,     -- 파일 내용의 해시(SHA-256 등). 중복 저장 방지·변경 감지용.
  size_bytes        BIGINT CHECK (size_bytes >= 0),
                    -- 실제 크기. 수집·인프라 백엔드 의견대로 다운로드 성공·확인 뒤에 기록.
  downloaded_at     TIMESTAMPTZ,

  extracted_text    TEXT,
  text_extracted_at TIMESTAMPTZ,
                    -- 첨부·이미지에서 뽑은 텍스트(추출 AI가 채움). 조건이 첨부에만 있는 공고가 많아 필요하다.
                    -- [추출 AI와 협의 필요] 위치 정보(쪽 번호 등)까지 저장할지는 근거 표시 형식이 정해지면 결정.

  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_attachments_image_position
    CHECK ((kind = 'image') = (position IS NOT NULL)),
    -- 이미지는 순서가 필수, 첨부파일은 순서를 넣지 않는다.

  CONSTRAINT chk_attachments_file_name
    CHECK (kind <> 'file' OR original_name IS NOT NULL),
    -- 첨부파일은 원본 파일명이 반드시 있어야 한다.

  CONSTRAINT chk_attachments_downloaded
    CHECK (download_status <> 'downloaded'
           OR (storage_key IS NOT NULL AND file_hash IS NOT NULL
               AND size_bytes IS NOT NULL AND downloaded_at IS NOT NULL)),
    -- "다운로드 완료"라면 저장 위치·해시·크기·시각이 모두 있어야 한다.

  CONSTRAINT chk_attachments_text_pair
    CHECK ((extracted_text IS NULL) = (text_extracted_at IS NULL)),

  CONSTRAINT chk_attachments_attempted
    CHECK (download_status = 'pending' OR download_attempts >= 1)
    -- 완료·실패라면 최소 한 번은 시도한 것이다.
);

CREATE INDEX idx_notice_attachments_version
  ON notice_attachments (notice_version_id);      -- 외래키 인덱스, "이 버전의 첨부 목록" 조회

CREATE UNIQUE INDEX uq_notice_attachments_image_position
  ON notice_attachments (notice_version_id, position)
  WHERE kind = 'image';
  -- 한 버전 안에서 같은 순서 번호의 이미지는 하나.

CREATE INDEX idx_notice_attachments_hash
  ON notice_attachments (file_hash)
  WHERE file_hash IS NOT NULL;
  -- "이 파일을 이미 저장했나?" 확인용. 같은 해시면 다시 저장하지 않고 기존 storage_key를 쓴다.


-- =====================================================================
-- 6. crawl_jobs : 작업 큐 (테이블을 큐로 사용)
-- =====================================================================
-- 크롤러가 "언제 어느 게시판을 수집할지"를 줄 단위로 꺼내 가는 대기열.
-- 크롤러 여러 개가 같은 작업을 동시에 집지 않도록 아래처럼 꺼낸다(수집·인프라 백엔드 구현 참고):
--   SELECT id FROM crawl_jobs
--    WHERE status IN ('queued', 'retry_wait') AND scheduled_at <= now()
--    ORDER BY scheduled_at
--    FOR UPDATE SKIP LOCKED   -- 다른 크롤러가 잡고 있는 줄은 건너뜀
--    LIMIT 1;
--   → 같은 트랜잭션에서 status = 'running', locked_at = now(), locked_by = '작업자 이름'으로 바꾼다.
CREATE TABLE crawl_jobs (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  source_id     BIGINT NOT NULL REFERENCES sources(id),

  scheduled_at  TIMESTAMPTZ NOT NULL,    -- 실행 예정 시각

  status        TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'completed', 'retry_wait', 'failed')),
                -- 수집·인프라 백엔드 안의 대기 / 실행 중 / 완료 / 재시도 대기 / 실패.
                -- 이름은 팀 문서의 실행 상태(queued, running, completed, failed)와 맞췄다.

  attempts      INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),   -- 재시도 횟수(실행한 횟수)
  max_attempts  INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
                -- 이 횟수를 넘으면 retry_wait가 아니라 failed로 끝낸다(무한 재시도 방지).

  locked_at     TIMESTAMPTZ,
  locked_by     TEXT,
                -- 지금 이 작업을 처리 중인 크롤러와 집은 시각.
                -- 크롤러가 중간에 죽으면 running인 채로 남는다 → locked_at이 너무 오래된 작업은
                -- 다시 retry_wait로 돌리는 정리 규칙이 필요하다(수집·인프라 백엔드 구현).

  last_error    TEXT,                    -- 마지막 실패 이유(자세한 기록은 crawl_failures)
  finished_at   TIMESTAMPTZ,

  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_crawl_jobs_running_lock
    CHECK (status <> 'running' OR (locked_at IS NOT NULL AND locked_by IS NOT NULL)),
    -- 실행 중인 작업은 누가 잡았는지 반드시 남아 있어야 한다.

  CONSTRAINT chk_crawl_jobs_finished
    CHECK ((status IN ('completed', 'failed')) = (finished_at IS NOT NULL)),
    -- 끝난 작업(완료·실패)만 종료 시각이 있다.

  CONSTRAINT chk_crawl_jobs_attempts
    CHECK (attempts <= max_attempts)
);

CREATE INDEX idx_crawl_jobs_pick
  ON crawl_jobs (scheduled_at)
  WHERE status IN ('queued', 'retry_wait');
  -- 꺼낼 작업만 담는 부분 인덱스. 완료된 작업이 쌓여도 꺼내는 속도가 느려지지 않는다.

CREATE INDEX idx_crawl_jobs_source
  ON crawl_jobs (source_id);              -- 외래키 인덱스

CREATE TRIGGER trg_crawl_jobs_updated_at
  BEFORE UPDATE ON crawl_jobs
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 7. crawl_runs : 수집 실행 기록 (게시판 하나를 한 번 수집할 때마다 한 줄)
-- =====================================================================
-- 수집 상태 화면, 깨짐 감지(실패가 갑자기 늘어남), 적응·개선 AI의 입력이 모두 이 기록에서 나온다.
CREATE TABLE crawl_runs (
  id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- 팀 문서의 run_id 중 "수집 실행"

  source_id          BIGINT NOT NULL REFERENCES sources(id),
  collection_rule_id BIGINT REFERENCES collection_rules(id),
                     -- 이번 실행에 쓴 규칙(버전 번호가 아니라 규칙 줄을 직접 가리킨다).
                     -- 규칙이 아직 없는 첫 수집도 있을 수 있어 빈칸 허용.
  crawl_job_id       BIGINT REFERENCES crawl_jobs(id),
                     -- 어떤 작업으로 실행됐는지. 수동 실행이면 빈칸.

  status             TEXT NOT NULL DEFAULT 'running'
                     CHECK (status IN ('running', 'completed', 'failed')),
                     -- 수집·인프라 백엔드 안에는 없었지만 추가: 크롤러가 중간에 죽으면 종료 시각이 비어 있는데,
                     -- "아직 도는 중"과 "죽었음"을 구분하려면 상태가 필요하다.

  started_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at        TIMESTAMPTZ,

  found_count        INTEGER CHECK (found_count >= 0),
                     -- 목록에서 찾은 공고 수(12/03 수집·인프라 백엔드 피드백 반영).
                     -- 목록을 읽었는데 공고가 없으면 0, 목록에 접속하지 못해 셀 수 없으면 NULL.
                     -- 이게 없으면 "정상인데 바뀐 게 없음"과 "목록을 못 읽음"이 둘 다 신규·변경·실패 0으로 보여
                     -- 깨짐 감지가 정상 게시판과 고장 난 게시판을 구분하지 못한다.
  new_count          INTEGER NOT NULL DEFAULT 0 CHECK (new_count >= 0),      -- 새 공고 수
  changed_count      INTEGER NOT NULL DEFAULT 0 CHECK (changed_count >= 0),  -- 새 버전이 생긴 공고 수
  failed_count       INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),   -- 실패 건수

  CONSTRAINT chk_crawl_runs_finished
    CHECK ((status = 'running') = (finished_at IS NULL)),
  CONSTRAINT chk_crawl_runs_time_order
    CHECK (finished_at IS NULL OR finished_at >= started_at),

  CONSTRAINT chk_crawl_runs_found_when_completed
    CHECK (status <> 'completed' OR found_count IS NOT NULL),
    -- 완료된 실행은 목록을 읽었다는 뜻이므로 찾은 공고 수가 반드시 있어야 한다.

  CONSTRAINT chk_crawl_runs_found_covers
    CHECK (found_count IS NULL OR found_count >= new_count + changed_count)
    -- 신규·변경 공고는 모두 목록에서 찾은 공고에 포함된다.
);

CREATE INDEX idx_crawl_runs_source_recent
  ON crawl_runs (source_id, started_at DESC);   -- "이 게시판의 최근 수집 기록" (수집 상태 화면)
CREATE INDEX idx_crawl_runs_rule
  ON crawl_runs (collection_rule_id);          -- 외래키 인덱스, "이 규칙으로 돈 실행들" (규칙 버전별 성공률 비교)
CREATE INDEX idx_crawl_runs_job
  ON crawl_runs (crawl_job_id);                -- 외래키 인덱스

-- notice_versions.crawl_run_id 외래키 연결 (crawl_runs가 이제 생겼으므로)
ALTER TABLE notice_versions
  ADD CONSTRAINT fk_notice_versions_crawl_run
  FOREIGN KEY (crawl_run_id) REFERENCES crawl_runs(id);
CREATE INDEX idx_notice_versions_crawl_run
  ON notice_versions (crawl_run_id);


-- =====================================================================
-- 8. crawl_failures : 수집 실패 기록
-- =====================================================================
-- 실패 단계를 나눠 기록한다. 팀 문서도 "첨부 접근 실패와 텍스트 추출 실패를 다른 단계의 오류로 기록"하도록 함.
-- 기록하는 사람: connect·fetch_body·download_file은 수집·인프라 백엔드, extract_text는 추출 AI.
CREATE TABLE crawl_failures (
  id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  source_id             BIGINT NOT NULL REFERENCES sources(id),
  crawl_run_id          BIGINT REFERENCES crawl_runs(id),
                        -- 어느 실행 중 실패했나. 실행 밖(예: 나중에 따로 돌린 텍스트 추출)이면 빈칸.

  stage                 TEXT NOT NULL
                        CHECK (stage IN ('connect', 'fetch_body', 'download_file', 'extract_text')),
                        -- 수집·인프라 백엔드 안의 접속 / 본문 수집 / 파일 다운로드 / 추출 AI의 문서 텍스트 추출

  notice_id             BIGINT REFERENCES notices(id) ON DELETE SET NULL,
  notice_attachment_id  BIGINT REFERENCES notice_attachments(id) ON DELETE SET NULL,
                        -- 실패한 대상이 이미 저장된 공고·첨부라면 연결. 공고를 지워도 실패 기록은 남긴다.
                        -- (이 테이블은 수정 금지 테이블이 아니라서 SET NULL을 써도 된다)

  target_title          TEXT,
  target_url            TEXT,
                        -- 공고 제목 또는 URL(첨부라면 파일명이나 다운로드 URL).
                        -- 위의 연결 칸과 별개로 항상 직접 적어 둔다 → 연결된 공고가 지워져도 무엇이 실패했는지 남는다.

  reason                TEXT NOT NULL,      -- 실패 사유(에러 메시지 등)
  failed_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_crawl_failures_target
    CHECK (stage = 'connect' OR target_title IS NOT NULL OR target_url IS NOT NULL),
    -- 게시판 접속 실패가 아니라면 무엇이 실패했는지(제목 또는 URL)를 반드시 직접 남긴다.
    -- ⚠ 처음에는 "notice_id 또는 notice_attachment_id 또는 제목·URL 중 하나"로 걸었는데,
    --   공고를 지우면 연결 칸이 SET NULL로 비워지면서 이 규칙에 걸려 공고 삭제 자체가 실패했다.
    --   (테스트로 발견) → 연결 칸은 있으면 좋은 보조 정보로 두고, 판단 기준에서 뺐다.

  CONSTRAINT chk_crawl_failures_attachment_stage
    CHECK (notice_attachment_id IS NULL OR stage IN ('download_file', 'extract_text'))
    -- 첨부와 연결된 실패는 다운로드·텍스트 추출 단계에서만 생긴다.
);

CREATE INDEX idx_crawl_failures_source_recent
  ON crawl_failures (source_id, failed_at DESC);   -- "이 게시판의 최근 실패" (깨짐 감지)
CREATE INDEX idx_crawl_failures_run
  ON crawl_failures (crawl_run_id);
CREATE INDEX idx_crawl_failures_notice
  ON crawl_failures (notice_id);
CREATE INDEX idx_crawl_failures_attachment
  ON crawl_failures (notice_attachment_id);
  -- 외래키 인덱스들. 특히 공고·첨부를 지울 때 SET NULL 할 줄을 빨리 찾기 위해 필요.
