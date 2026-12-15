-- =====================================================================
-- V4__service_tables.sql
-- 읽기 실행 · 추출 조건 · 조건 검토 · 저장된 요청 · 알림
-- 상태: [제안]
--
-- 12/03 변경: 공고정리(notice_summaries) 한 테이블을 "읽기 실행 / 조건 / 검토" 세 테이블로 나눴다.
--   근거 ① 팀 문서 handoff.md와 프론트 화면 초안(feature/frontend-notice-review)이
--          run_id + 조건 목록(condition_id) + 검토(review) 구조를 쓴다.
--        ② 검토 결과 저장 API는 서비스 백엔드 담당(팀 문서 interface_rules.md). 검토가 "어느 조건이 틀렸나"를
--          외래키로 가리키려면 조건이 JSON 배열이 아니라 한 줄씩 있어야 한다.
--        ③ 실행 요청 순간 "대기" 상태의 줄이 먼저 생겨야 한다(화면의 startReading → POST /runs).
--
-- 쓰는 사람: 읽기 실행·조건은 추출 AI, 검토는 서비스 백엔드(검토 저장 API), 실행 요청은 서비스 백엔드(API)
-- =====================================================================


-- =====================================================================
-- 1. extraction_runs : 읽기 실행 (공고 버전 하나를 AI가 한 번 읽을 때마다 한 줄)
-- =====================================================================
-- 같은 버전을 여러 번 읽을 수 있다: 교정 지침 없이 한 번(교정 전), 지침을 넣고 다시(교정 후).
-- 화면의 before / after는 DB에 따로 두지 않고 API가 조립한다:
--   교정 전 = 적용한 지침이 없는 최신 실행 / 교정 후 = 지침을 적용한 최신 실행
--   (DB에 before/after를 박아 두면 비교 방식을 바꿀 때마다 구조를 고쳐야 한다)
CREATE TABLE extraction_runs (
  id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = extraction_run_id

  notice_version_id    BIGINT NOT NULL REFERENCES notice_versions(id) ON DELETE CASCADE,

  status               TEXT NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'running', 'completed', 'failed', 'stopped')),
                       -- 실행이 어디까지 진행됐나만 저장한다(진행 단계).
                       -- ⚠ 팀 문서는 실행 상태에 needs_review도 넣지만 일부러 뺐다:
                       --   needs_review는 "진행 단계"가 아니라 "결과를 사람이 봐야 하나"라서,
                       --   섞으면 사람이 검토를 끝냈을 때 실행 기록을 고쳐야 하는 문제가 생긴다.
                       --   → "확인 필요"는 조건 중 needs_review가 있으면 API가 계산해서 보여 준다.
                       --   (팀 문서 수정 제안에 포함)

  requested_by_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                       -- 화면에서 실행을 요청한 사람. 정해진 일정으로 자동 실행됐으면 빈칸.

  summary              TEXT,                 -- 공고 요약(추출 AI가 채움)
  error_message        TEXT,                 -- 실패 이유

  requested_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at           TIMESTAMPTZ,
  finished_at          TIMESTAMPTZ,

  CONSTRAINT chk_extraction_runs_started
    CHECK (status NOT IN ('running', 'completed', 'failed') OR started_at IS NOT NULL),
    -- 실행 중·완료·실패라면 시작 시각이 있어야 한다. (대기 중에 중단(stopped)되면 시작 시각이 없을 수 있음)

  CONSTRAINT chk_extraction_runs_finished
    CHECK ((status IN ('completed', 'failed', 'stopped')) = (finished_at IS NOT NULL)),
    -- 끝난 실행만 종료 시각이 있다.

  CONSTRAINT chk_extraction_runs_time_order
    CHECK ((started_at IS NULL OR started_at >= requested_at)
       AND (finished_at IS NULL OR finished_at >= requested_at)),

  CONSTRAINT chk_extraction_runs_error
    CHECK (status <> 'failed' OR error_message IS NOT NULL)
    -- 실패하면 이유를 반드시 남긴다.
);
-- 모델·프롬프트 버전·소요 시간(수집·인프라 백엔드 안의 "추론 시간")은 ai_call_logs에서
-- related_type = 'extraction_run', related_id = 이 실행의 id로 찾는다(실행 하나에 AI 호출이 여러 번일 수 있음).

CREATE INDEX idx_extraction_runs_version_recent
  ON extraction_runs (notice_version_id, requested_at DESC);
  -- 외래키 인덱스 + "이 공고 버전의 최신 실행" (화면의 GET .../runs/latest)

CREATE INDEX idx_extraction_runs_queued
  ON extraction_runs (requested_at)
  WHERE status = 'queued';
  -- 추출 AI가 대기 중인 실행을 꺼내 갈 때 쓰는 부분 인덱스(작업 큐와 같은 FOR UPDATE SKIP LOCKED 방식).

CREATE INDEX idx_extraction_runs_requested_by
  ON extraction_runs (requested_by_user_id);   -- 외래키 인덱스


-- =====================================================================
-- 2. extraction_conditions : 추출 조건 (실행 하나에서 읽어낸 조건 하나 = 한 줄)
-- =====================================================================
-- handoff.md "AI가 읽은 결과"의 conditions 항목을 그대로 칸으로 만들었다.
-- 근거(evidence)는 JSON 대신 칸으로 나눴다: 첨부를 외래키로 가리켜 실제로 있는 문서인지 DB가 보장한다.
CREATE TABLE extraction_conditions (
  id                     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = condition_id

  extraction_run_id      BIGINT NOT NULL REFERENCES extraction_runs(id) ON DELETE CASCADE,

  type                   TEXT NOT NULL CHECK (type = lower(type)),
                         -- 조건 종류. 예: age, period, income, benefit, region (화면 초안 기준)
                         -- 종류가 늘어날 것이라 목록 CHECK는 걸지 않고 소문자 형식만 강제한다.
                         -- 저장된 요청(saved_searches.conditions)의 키 이름도 이 값과 맞춘다.

  label                  TEXT,
                         -- 화면 표시 이름. 예: "나이", "적립 (확대형)"
                         -- 종류만으로 만들 수 없는 세부 이름이 있어서(같은 benefit이라도 "적립 (확대형)") 따로 둔다.

  value                  JSONB,
                         -- 읽어낸 값. 예: {"min": 19, "max": 34}
                         -- 판단할 자료가 없으면 NULL(팀 문서: 값은 null, 상태는 needs_review, 사유는 문장).

  base_date              TEXT,
                         -- 기준일 종류. 예: notice_date(공고일 기준), apply_date(신청일 기준). 기준일이 필요 없는 조건은 빈칸.

  evidence_attachment_id BIGINT REFERENCES notice_attachments(id)
                         DEFERRABLE INITIALLY DEFERRED,
                         -- 근거가 있는 첨부. 빈칸이면 본문이 근거. 근거로 쓰인 첨부만 따로 지울 수는 없다.
                         -- ⚠ DEFERRABLE INITIALLY DEFERRED: 외래키 검사를 트랜잭션 끝(COMMIT)으로 미룬다.
                         --   공고를 지우면 "공고→버전→첨부"와 "공고→버전→실행→조건"이 연쇄로 함께 지워지는데,
                         --   즉시 검사하면 PostgreSQL이 조건이 지워지기 전에 첨부 쪽을 먼저 검사해서 공고 삭제가 실패했다(테스트로 발견).
                         --   끝에서 검사하면 조건까지 정리된 뒤라 통과하고, 첨부만 지우면 여전히 막힌다.
                         -- ※ 첨부가 이 실행과 같은 공고 버전의 것인지는 앱에서 확인한다
                         --   (DB로 막으려면 버전 ID를 조건에 중복 저장해야 해서 보류).
  evidence_page          INTEGER CHECK (evidence_page >= 1),     -- 첨부의 쪽 번호. 본문(HTML)은 쪽이 없다.
  evidence_quote         TEXT,                                   -- 원문 인용 문장

  status                 TEXT NOT NULL DEFAULT 'candidate'
                         CHECK (status IN ('candidate', 'verified', 'needs_review', 'rejected')),
                         -- 팀 문서의 조건 상태값 중 조건에 맞는 것만 쓴다(retired는 지침에만 의미가 있음).
                         -- 검토가 저장되면 서비스 백엔드가 검토 결과에 맞춰 이 값을 바꾼다(검토 이력은 condition_reviews).

  review_reason          TEXT,
                         -- 확인이 필요한 이유. 예: "원문에 기준일 표현 없음"

  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_extraction_conditions_page_needs_attachment
    CHECK (evidence_page IS NULL OR evidence_attachment_id IS NOT NULL),
    -- 쪽 번호는 첨부에만 있다.

  CONSTRAINT chk_extraction_conditions_review_reason
    CHECK (status <> 'needs_review' OR review_reason IS NOT NULL)
    -- 확인 필요 상태라면 이유를 문장으로 남긴다(팀 문서 규칙).
);

CREATE INDEX idx_extraction_conditions_run
  ON extraction_conditions (extraction_run_id);        -- 외래키 인덱스, "이 실행의 조건 목록"
CREATE INDEX idx_extraction_conditions_type_status
  ON extraction_conditions (type, status);             -- 조건 필터 검색, "확인 필요한 조건" 찾기
CREATE INDEX idx_extraction_conditions_value
  ON extraction_conditions USING gin (value);          -- 값 포함 검색. 예: value @> '{"region": "서울"}'
CREATE INDEX idx_extraction_conditions_evidence_attachment
  ON extraction_conditions (evidence_attachment_id);   -- 외래키 인덱스

CREATE TRIGGER trg_extraction_conditions_updated_at
  BEFORE UPDATE ON extraction_conditions
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 3. condition_reviews : 조건 검토 (사람이 "맞음 / 틀림"을 판정할 때마다 한 줄)
-- =====================================================================
-- 화면 초안의 submitReview(틀림), quickVerify(맞음) 형식을 기준으로 했다.
-- 같은 조건을 여러 번 검토할 수 있고(판정을 바꾸는 경우), 기록은 모두 남긴다. 최신 줄이 현재 판정.
-- 교정 지침은 이 검토에서 만들어진다(V5의 correction_memories.source_review_id).
CREATE TABLE condition_reviews (
  id                             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- = review_id

  extraction_condition_id        BIGINT NOT NULL REFERENCES extraction_conditions(id) ON DELETE CASCADE,

  reviewer_user_id               BIGINT REFERENCES users(id) ON DELETE SET NULL,
                                 -- 검토한 사람. 로그인 정보에서 서버가 채운다(화면이 보내지 않음).

  verdict                        TEXT NOT NULL CHECK (verdict IN ('correct', 'wrong')),
                                 -- correct: 맞음 / wrong: 틀림

  result_status                  TEXT NOT NULL
                                 CHECK (result_status IN ('verified', 'rejected', 'needs_review')),
                                 -- 이 검토로 조건이 갖게 되는 상태(화면 초안의 status).
                                 -- 맞음 → verified / 틀림(확신) → rejected / 틀림(애매함) → needs_review

  error_type                     TEXT CHECK (error_type = upper(error_type)),
                                 -- 오류 유형. 팀 문서·화면 초안처럼 대문자. 예: MISSING_BASE_DATE
                                 -- 유형이 늘어날 것이라 목록 CHECK는 걸지 않고 대문자 형식만 강제한다.

  correct_value                  JSONB,      -- 올바른 값
  correct_evidence_attachment_id BIGINT REFERENCES notice_attachments(id)
                                 DEFERRABLE INITIALLY DEFERRED,
                                 -- 근거 첨부와 같은 이유로 검사를 트랜잭션 끝으로 미룬다.
                                 -- 올바른 근거가 있는 첨부(빈칸이면 본문). 원래 근거와 다른 문서일 수 있다.
                                 -- ⚠ 화면 초안은 올바른 근거의 문서를 AI가 인용한 문서로 고정하고 있어
                                 --   이 경우를 저장할 수 없다 → 프론트에 수정 제안.
  correct_evidence_page          INTEGER CHECK (correct_evidence_page >= 1),
  correct_evidence_quote         TEXT,

  reason                         TEXT,       -- 판단 이유

  reviewed_at                    TIMESTAMPTZ NOT NULL DEFAULT now(),
                                 -- 서버 시각으로 기록한다(사용자 PC 시계는 믿을 수 없음).
  -- ※ 화면 초안이 보내는 original(원래 값·근거)은 저장하지 않는다.
  --   조건 줄에 이미 있고, 조건의 값·근거는 AI 결과라서 바뀌지 않기 때문(바뀌는 건 status뿐).

  CONSTRAINT chk_condition_reviews_verdict_status
    CHECK ((verdict = 'correct') = (result_status = 'verified')),
    -- 맞음이면 verified, 틀림이면 rejected 또는 needs_review.

  CONSTRAINT chk_condition_reviews_wrong_details
    CHECK (verdict = 'correct'
           OR (error_type IS NOT NULL AND reason IS NOT NULL)),
    -- 틀림이라면 오류 유형과 이유가 반드시 있어야 교정 지침을 만들 수 있다.

  CONSTRAINT chk_condition_reviews_correct_no_error
    CHECK (verdict = 'wrong' OR error_type IS NULL),
    -- 맞음인데 오류 유형이 있을 수는 없다.

  CONSTRAINT chk_condition_reviews_page_needs_attachment
    CHECK (correct_evidence_page IS NULL OR correct_evidence_attachment_id IS NOT NULL)
);

CREATE INDEX idx_condition_reviews_condition_recent
  ON condition_reviews (extraction_condition_id, reviewed_at DESC);   -- 외래키 인덱스 + "이 조건의 최신 판정"
CREATE INDEX idx_condition_reviews_reviewer
  ON condition_reviews (reviewer_user_id);                            -- 외래키 인덱스
CREATE INDEX idx_condition_reviews_error_type
  ON condition_reviews (error_type)
  WHERE verdict = 'wrong';
  -- "이 오류 유형의 검토들" → 교정 지침 후보를 만들 재료 찾기.
CREATE INDEX idx_condition_reviews_correct_attachment
  ON condition_reviews (correct_evidence_attachment_id);              -- 외래키 인덱스


-- =====================================================================
-- 4. saved_searches : 저장된 요청 (사용자 1 : N)
-- =====================================================================
-- 사용자가 "이런 조건의 공고를 찾아 줘"를 저장해 둔 것. 새 공고 알림의 기준이 된다.
CREATE TABLE saved_searches (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                  -- 주인. 탈퇴하면 같이 삭제(주인 없는 요청은 쓸모가 없다).

  name            TEXT NOT NULL,       -- 예: "서울 청년 주거 지원"
  keyword         TEXT,                -- 키워드. 조건만으로 찾는 경우도 있어 빈칸 허용.

  conditions      JSONB NOT NULL DEFAULT '{}'
                  CHECK (jsonb_typeof(conditions) = 'object'),
                  -- 조건 필터. 키는 extraction_conditions.type과 같은 이름을 쓴다.
                  -- 예: {"region": "서울", "age": 25}
                  -- ⚠ JSONB 안은 타입 검사가 안 된다 → 조건 종류가 확정되면 자주 쓰는 것은 컬럼으로 옮긴다.

  notify_enabled  BOOLEAN NOT NULL DEFAULT true,   -- 새 공고 알림을 받을지

  last_checked_at TIMESTAMPTZ,
                  -- 알림 작업이 마지막으로 확인한 시각. 다음에는 이 시각 이후 수집된 공고 버전만 검사.

  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_saved_searches_not_empty
    CHECK (keyword IS NOT NULL OR conditions <> '{}'::jsonb)
    -- 키워드도 조건도 없는 "빈 요청"은 모든 공고에 맞아 알림이 쏟아지므로 저장 불가.
);

CREATE INDEX idx_saved_searches_user
  ON saved_searches (user_id);         -- 외래키 인덱스, "내 저장된 요청 목록"

CREATE INDEX idx_saved_searches_notify
  ON saved_searches (last_checked_at)
  WHERE notify_enabled;
  -- 알림 작업용 부분 인덱스: 알림을 켠 요청만, 오래 확인 안 한 것부터.

CREATE TRIGGER trg_saved_searches_updated_at
  BEFORE UPDATE ON saved_searches
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 5. notifications : 새 공고 알림 (사용자 N : 공고 M 을 잇는 중간 테이블)
-- =====================================================================
-- 전제: 알림은 서비스 화면 안에서만 보여 준다 [미정]. 메일·푸시는 나중에.
CREATE TABLE notifications (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                  -- 받는 사람. ※ saved_search_id로도 주인을 알 수 있어 정규화로 보면 중복이지만,
                  --   요청을 지우면 saved_search_id가 비워지므로 주인을 잃지 않으려고 일부러 둔다.

  saved_search_id BIGINT REFERENCES saved_searches(id) ON DELETE SET NULL,
                  -- 어떤 요청 때문에 온 알림인지. 요청을 지워도 받은 알림은 남기고 이 칸만 비운다.

  notice_id       BIGINT NOT NULL REFERENCES notices(id) ON DELETE CASCADE,
                  -- 알린 공고. 버전이 아니라 공고를 가리키는 이유: 사용자에게는 "이 공고"가 단위다.

  read_at         TIMESTAMPTZ,         -- 읽은 시각. 비어 있으면 안 읽음.

  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  UNIQUE (user_id, notice_id)
  -- 같은 공고를 같은 사람에게 두 번 알리지 않는다(알림 작업이 두 번 돌아도 DB가 막음).
  -- 한계: 이미 알린 공고가 수정돼도(새 버전) 다시 알리지 않는다. "변경 알림"이 필요해지면
  --       알림 종류(new / changed)와 버전 번호를 추가해 UNIQUE를 바꾼다.
);

CREATE INDEX idx_notifications_user_recent
  ON notifications (user_id, created_at DESC);   -- "내 알림 최신순"
CREATE INDEX idx_notifications_saved_search
  ON notifications (saved_search_id);            -- 외래키 인덱스(요청 삭제 시 SET NULL 대상 찾기)
CREATE INDEX idx_notifications_notice
  ON notifications (notice_id);                  -- 외래키 인덱스(공고 삭제 시 CASCADE 대상 찾기)
