-- =====================================================================
-- V1__common_functions_and_users.sql
-- 캡스톤 3팀 · 공공 공지 엔진 · DB 초안 [제안] (작성: 김만석, 2026-12-01 / 12-03 갱신)
--
-- 이 폴더(db/migration/)의 파일 구성 — Flyway가 번호 순서대로 실행한다
--   V1  공통 확장·함수, 사용자            (서비스 백엔드)
--   V2  출처·수집 규칙·공고·버전·첨부·수집 운영  (데이터는 수집·인프라 백엔드가 넣고, 구조는 서비스 백엔드)
--   V3  AI 호출 기록, 반영·되돌림 이력     (공통 기록 형식, AI 담당과 협의)
--   V4  읽기 실행, 추출 조건, 조건 검토, 저장된 요청, 알림 (서비스 백엔드, 실행·조건은 추출 AI와 협의)
--   V5  교정 지침, 지침 근거, 적용 기록     (서비스 백엔드, 교정 담당 AI와 협의)
--   ※ 순서는 "참조당하는 테이블이 먼저" 원칙. 예: 알림(V4)이 공고(V2)를 가리키므로 공고가 먼저.
--   ※ 팀과 공유하기 전까지는 파일을 자유롭게 고친다. 공유(첫 merge) 이후에는
--     적용된 파일은 절대 고치지 않고 다음 번호(V6, V7…) 파일을 새로 추가한다.
--
-- 이름 규칙: 팀 저장소 docs/interface_rules.md의 공통 식별자를 따른다.
--   source_id(출처), notice_id(공고), notice_version_id(공고 버전), condition_id(조건), review_id(검토)
--   단, 팀 문서의 run_id는 성격이 다른 두 실행을 나눠 crawl_run_id(수집) / extraction_run_id(읽기)로 쓴다(문서 수정 제안).
--
-- 이 파일 전체의 공통 규칙
--   - 이름: 테이블은 복수형, 컬럼은 소문자_밑줄(snake_case).
--   - 기본키: BIGINT 자동 증가(IDENTITY). DB가 번호를 매기고 사람이 직접 넣을 수 없다.
--   - 문자: VARCHAR(n) 대신 TEXT. PostgreSQL에서는 성능 차이가 없고, 길이 제한이
--           필요하면 CHECK로 건다.
--   - 시각: TIMESTAMPTZ(시간대 포함). 서버·크롤러·사용자의 시간대가 달라도 같은 순간을 같은 값으로.
--   - 정해진 값 목록: ENUM 타입 대신 TEXT + CHECK. 값은 전부 소문자_밑줄로 통일한다.
--           (팀 문서 interface_rules.md의 상태값 표기 queued, running, candidate… 와 맞춤)
--   - 여러 컬럼에 걸친 CHECK에는 chk_테이블_뜻 형식으로 이름을 붙인다.
--           이름이 없으면 xxx_check1 같은 이름이 붙어서 에러가 났을 때 어떤 규칙인지 알 수 없다.
--   - 외래키 컬럼에는 인덱스를 직접 만든다. PostgreSQL은 기본키·UNIQUE에만 인덱스를
--           자동으로 만든다. (복합 UNIQUE의 첫 컬럼이 외래키면 그 인덱스로 대신된다)
--   - 수정 금지(추가만) 테이블을 가리키는 외래키에는 ON DELETE SET NULL을 쓰지 않는다.
--           SET NULL은 "수정"이라 수정 금지 트리거에 막혀 원래 삭제까지 실패한다. (V3 참고)
-- =====================================================================


-- =====================================================================
-- 0. 확장 기능
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- 한국어 부분 검색용. 글자를 3글자씩 잘라 인덱스를 만들어 "LIKE '%청년%'" 같은 검색을 빠르게 한다.
-- (형태소 분석 없이도 한국어 부분 일치가 되는 게 장점)
-- vector(pgvector, 의미 검색)는 임베딩 모델과 벡터 크기가 정해진 뒤 별도 V 파일에서 추가한다.


-- =====================================================================
-- 1. 공통 함수
-- =====================================================================

-- 1-1. updated_at 자동 갱신
-- 행을 수정할 때마다 updated_at을 지금 시각으로 바꾼다.
-- 앱 코드에서 매번 updated_at = now()를 넣는 걸 깜빡해도 DB가 대신 처리한다.
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at := now();   -- NEW = 수정된 뒤의 행
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 1-2. 기록 테이블 수정·삭제 금지
-- AI 호출 기록과 반영·되돌림 이력은 "무슨 일이 있었는지"를 남기는 장부다.
-- 장부는 나중에 고칠 수 있으면 믿을 수 없으므로 추가(INSERT)만 허용한다.
-- 되돌리고 싶으면 기존 기록을 지우지 않고 "되돌림" 기록을 새로 추가한다.
-- (개발 중 전체 초기화가 필요하면 TRUNCATE는 이 트리거에 걸리지 않는다.)
CREATE OR REPLACE FUNCTION forbid_log_modification()
RETURNS TRIGGER AS $$
BEGIN
  RAISE EXCEPTION '% 테이블은 추가만 할 수 있습니다 (수정·삭제 금지)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;


-- =====================================================================
-- 2. users : 사용자
-- =====================================================================
-- 전제: 로그인은 이메일 + 비밀번호로 가정 [미정]. 소셜 로그인으로 바뀌면
--       password_hash 대신 로그인 제공자·제공자 쪽 ID 칸이 필요하다.
CREATE TABLE users (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                -- 의미 없는 자동 번호. 이메일은 바뀔 수 있어서 기본키로 쓰지 않는다.

  email         TEXT NOT NULL UNIQUE
                CHECK (email = lower(email)),
                -- 로그인 ID. 소문자로만 저장하도록 DB가 강제한다(A@x.com과 a@x.com 중복 가입 방지).
                -- 앱은 저장 전에 소문자로 바꿔서 넣어야 하고, 안 바꾸면 에러가 난다.

  password_hash TEXT NOT NULL,
                -- 비밀번호 원문은 절대 저장하지 않는다. bcrypt 같은 단방향 변환 결과만 저장.

  name          TEXT NOT NULL,

  organization  TEXT,
                -- 소속 기관. 서비스 대상이 실무자라 시연 테마에서 쓸 수 있다. 빈칸 허용.

  role          TEXT NOT NULL DEFAULT 'user'
                CHECK (role IN ('user', 'admin')),
                -- user: 일반 사용자 / admin: 수집 상태 화면 같은 관리 기능 사용자.

  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- 탈퇴 = 행 삭제(하드 삭제). 저장된 요청·알림은 같이 삭제된다(V4의 ON DELETE CASCADE).

CREATE TRIGGER trg_users_updated_at
  BEFORE UPDATE ON users
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();
