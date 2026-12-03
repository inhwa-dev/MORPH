-- =====================================================================
-- V3__log_tables.sql
-- 공통 기록 형식: AI 호출 기록, 반영·되돌림 이력
-- 상태: [제안] AI 담당 2명(추출 / 적응·개선)과 형식 협의 전.
-- 두 테이블 모두 "장부"라서 추가만 가능하다(V1의 forbid_log_modification 트리거).
-- =====================================================================


-- =====================================================================
-- 1. ai_call_logs : AI 호출 기록
-- =====================================================================
-- 모든 모듈이 LLM·임베딩 같은 AI를 부를 때마다 한 줄씩 남긴다.
-- 쓰임: ① 디버깅 ② 비용 계산(토큰 수) ③ 비교 실험(프롬프트 버전별 성공률·속도)
--       ④ 근거 추적(이 결과는 어떤 호출에서 나왔나) ⑤ 공고정리의 추론 시간(latency_ms)
CREATE TABLE ai_call_logs (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  trace_id        UUID NOT NULL DEFAULT gen_random_uuid(),
                  -- 한 작업에 묶인 호출들을 잇는 ID. 글 하나를 추출하며 AI를 3번 불렀다면 3줄이 같은 trace_id.

  module          TEXT NOT NULL
                  CHECK (module IN ('extraction', 'adaptation', 'search', 'evidence', 'theme')),
                  -- 누가 불렀나. extraction: 추출 AI / adaptation: 적응·개선 AI / search: 의미 검색(임베딩)
                  -- evidence: 채택 근거 생성 / theme: 시연 테마 판단
                  -- 모듈은 역할 구조로 정해져 쉽게 늘지 않으므로 CHECK로 묶는다.

  task            TEXT NOT NULL,
                  -- 모듈 안의 세부 작업 이름. 예: 'extract_conditions', 'repair_rule', 'embed_query'
                  -- 각 담당자가 자주 늘릴 것이라 CHECK를 걸지 않는다.

  provider        TEXT NOT NULL,   -- AI 제공자. 예: 'openai', 'anthropic', 'local' (LLM 제공자는 [미정])
  model           TEXT NOT NULL,   -- 모델 이름

  prompt_version  TEXT,
                  -- 프롬프트 버전. 고친 전후 성공률 비교에 꼭 필요. 임베딩처럼 프롬프트가 없으면 비움.

  related_type    TEXT,
  related_id      BIGINT,
                  -- 무엇에 대해 부른 호출인가. 대상 테이블이 여러 개라 외래키 대신 "종류 + 번호"로 가리킨다(다형 참조).
                  -- 값은 테이블 이름의 단수형으로 맞춘다:
                  --   'extraction_run', 'notice_version', 'notice_attachment', 'source', 'collection_rule', 'correction_memory'
                  -- 대가: DB가 그 번호가 실제로 있는지 검사하지 못한다.

  input           JSONB,
  output          JSONB,
                  -- 보낸 내용과 받은 내용. 원문 전체는 넣지 않는다(원문은 notice_versions에 있으니 번호만).
                  -- 개인정보(사용자 이메일 등)는 넣지 않는다.

  status          TEXT NOT NULL
                  CHECK (status IN ('success', 'error', 'timeout')),
  error_message   TEXT,

  input_tokens    INTEGER CHECK (input_tokens  >= 0),
  output_tokens   INTEGER CHECK (output_tokens >= 0),
                  -- 금액이 아니라 토큰 수를 저장. 단가는 바뀌므로 비용은 필요할 때 계산한다.

  latency_ms      INTEGER CHECK (latency_ms >= 0),
                  -- 응답까지 걸린 시간(밀리초). 수집·인프라 백엔드 안의 "공고정리 추론 시간"은 이 값으로 대신한다.

  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_ai_call_logs_related_pair
    CHECK ((related_type IS NULL) = (related_id IS NULL)),
    -- 종류와 번호는 둘 다 있거나 둘 다 없어야 한다.

  CONSTRAINT chk_ai_call_logs_error_message
    CHECK ((status = 'success') = (error_message IS NULL))
    -- 성공이면 에러 메시지가 없고, 실패·타임아웃이면 반드시 이유를 남긴다.
);

CREATE INDEX idx_ai_call_logs_module_recent
  ON ai_call_logs (module, created_at DESC);   -- 모듈별·기간별 조회, 비용·성공률 집계
CREATE INDEX idx_ai_call_logs_related
  ON ai_call_logs (related_type, related_id);  -- "이 공고 버전에 대해 AI를 어떻게 불렀나" (근거 추적)
CREATE INDEX idx_ai_call_logs_trace
  ON ai_call_logs (trace_id);                  -- 한 작업에 묶인 호출 모아 보기

CREATE TRIGGER trg_ai_call_logs_append_only
  BEFORE UPDATE OR DELETE ON ai_call_logs
  FOR EACH ROW EXECUTE FUNCTION forbid_log_modification();


-- =====================================================================
-- 2. change_history : 반영·되돌림 이력
-- =====================================================================
-- 적응·개선 AI(또는 관리자)가 시스템 설정을 바꿀 때마다 한 줄씩 남긴다.
-- 대상 예: 수집 규칙(collection_rules), 교정 지침(correction_memories, V5), 추출 프롬프트, 용어 사전
-- 설계도 v4의 "검증 후 반영", "적용 범위 분류", "되돌림"을 기록하는 장부.
-- ※ collection_rules는 규칙 자체를 버전별로 보관하고, 이 테이블은 "언제·누가·왜 바꿨나"를 남긴다.
CREATE TABLE change_history (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  target_type     TEXT NOT NULL,
  target_id       BIGINT NOT NULL,
                  -- 무엇을 바꿨나. 예: ('collection_rule', 5) = 5번 규칙 줄, ('correction_memory', 3) = 3번 지침 줄.
                  -- 값 목록은 대상이 정해지면서 늘어나므로 지금은 CHECK를 걸지 않는다.

  action          TEXT NOT NULL
                  CHECK (action IN ('applied', 'rejected', 'reverted')),
                  -- applied: 검증 통과해 반영 / rejected: 검증 실패로 반영 안 함(통과율 측정용으로 남김)
                  -- reverted: 이전에 반영한 것을 되돌림

  before_value    JSONB,          -- 바꾸기 전 내용. 되돌릴 때 이 값으로 복구. 새로 만든 대상이면 비움.
  after_value     JSONB,          -- 바꾼 뒤 내용. rejected이면 "반영하려 했던 내용".

  scope           JSONB NOT NULL DEFAULT '{}'
                  CHECK (jsonb_typeof(scope) = 'object'),
                  -- 적용 범위. 예: {"source_ids": [3, 7]} / {"all_sources": true}
                  -- 팀 문서 handoff.md의 교정 기억 scope 형식({"source_ids", "document_types",
                  -- "condition_types", "structure_type"})과 같은 키를 쓰는 걸 제안 [협의 필요].

  reason          TEXT NOT NULL,  -- 왜 바꿨나. 이유 없는 변경은 나중에 아무도 판단할 수 없으므로 필수.

  verification    JSONB,          -- 검증 결과. 예: {"test_pages": 20, "passed": 19}

  actor_type      TEXT NOT NULL
                  CHECK (actor_type IN ('ai', 'user', 'system')),
                  -- ai: 적응·개선 AI / user: 관리자가 직접 / system: 정해진 규칙에 따른 자동 처리
  actor_user_id   BIGINT,
                  -- 사람이 바꿨다면 누구인지(users.id).
                  -- ⚠ 일부러 외래키를 걸지 않았다. ON DELETE SET NULL을 붙이면 사용자 탈퇴 시 DB가
                  --   이 테이블을 "수정"하려다 수정 금지 트리거에 막혀 탈퇴 자체가 실패한다.
                  --   RESTRICT면 이력을 남긴 관리자는 영원히 탈퇴 불가, CASCADE면 장부가 지워진다.
                  --   IDENTITY 번호는 재사용되지 않으므로 번호만 남겨도 다른 사람으로 오인될 일은 없다.

  ai_call_id      BIGINT REFERENCES ai_call_logs(id),
                  -- AI가 만든 변경이면 그 판단을 내린 AI 호출. ai_call_logs도 삭제 금지라 ON DELETE가 필요 없다.

  reverts_id      BIGINT REFERENCES change_history(id) UNIQUE,
                  -- reverted일 때 "몇 번 기록을 되돌렸나". UNIQUE: 같은 반영을 두 번 되돌릴 수 없다.

  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT chk_change_history_revert_target
    CHECK ((action = 'reverted') = (reverts_id IS NOT NULL)),
    -- 되돌림 기록에만 대상이 있다.

  CONSTRAINT chk_change_history_user_actor
    CHECK ((actor_type = 'user') = (actor_user_id IS NOT NULL))
    -- 사람이 바꾼 기록이면 누구인지 반드시 남기고, ai·system 기록에는 넣지 않는다.
);

CREATE INDEX idx_change_history_target
  ON change_history (target_type, target_id, created_at DESC);   -- "5번 규칙이 어떻게 바뀌어 왔나"
CREATE INDEX idx_change_history_ai_call
  ON change_history (ai_call_id);                                -- 외래키 인덱스

CREATE TRIGGER trg_change_history_append_only
  BEFORE UPDATE OR DELETE ON change_history
  FOR EACH ROW EXECUTE FUNCTION forbid_log_modification();
