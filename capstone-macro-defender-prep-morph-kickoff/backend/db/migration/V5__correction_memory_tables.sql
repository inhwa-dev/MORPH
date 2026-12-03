-- =====================================================================
-- V5__correction_memory_tables.sql
-- 오류 교정 지침(교정 기억) 관리
-- 상태: [제안] AI 담당과 형식 협의 전. (2026-12-03, AI 담당 피드백 "오류 교정 지침 관리도 필요" 반영,
--       검토·읽기 실행 테이블(V4)과 연결)
--
-- 기준으로 삼은 자료
--   - 팀 문서 docs/handoff.md "저장할 교정 기억" 예시
--     (memory_id, version, status, error_type, instruction, scope, evidence_notice_version_ids, validation)
--   - 팀 문서 docs/interface_rules.md "교정 기억 적용 순서", 상태값 목록
--   - 팀장 PR #1 ai/recovery/deadline_correction_candidate.json
--     (status, source_review, field, error_type, applies_when, instruction)
--   - handoff.md "AI가 읽은 결과"의 applied_memory_ids (어떤 지침을 적용해 읽었는지)
--   - 프론트 화면 초안의 검토(submitReview) → 지침의 출발점이 되는 검토(condition_reviews, V4)
--
-- 구조 담당: 서비스 백엔드 (DB 구조는 서비스 백엔드만 바꾼다 [확정]) / 내용을 넣는 사람: 교정 담당 AI
--
-- 테이블 관계
--   correction_memories 1─N correction_memory_evidence N─1 notice_versions
--     : 지침 한 버전이 여러 공고 버전을 근거로 만들어짐 (N:M)
--   extraction_runs 1─N run_applied_memories N─1 correction_memories
--     : 읽기 실행 하나에 여러 지침이 적용될 수 있음 (N:M)
--   condition_reviews 1─N correction_memories
--     : 검토 하나에서 지침(의 여러 버전)이 만들어짐
-- =====================================================================


-- =====================================================================
-- 1. correction_memories : 교정 지침 (지침의 버전마다 한 줄)
-- =====================================================================
-- 수집 규칙(collection_rules)과 같은 방식: 지침을 고칠 때 덮어쓰지 않고 새 버전을 한 줄 추가한다.
-- → 공고정리가 "몇 번 지침의 몇 버전"으로 만들어졌는지 정확히 남고, 교정 전후 비교가 가능하다.
-- 상태 변경(활성화·폐기)의 이유와 주체는 change_history(V3)에 남긴다. (target_type = 'correction_memory')
CREATE TABLE correction_memories (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  memory_key      TEXT NOT NULL,
                  -- 사람이 읽는 지침 이름. handoff.md의 memory_id에 해당. 예: 'memory-age-base-date-001'
                  -- 같은 지침의 여러 버전이 같은 memory_key를 공유한다.

  version         INTEGER NOT NULL CHECK (version >= 1),

  status          TEXT NOT NULL DEFAULT 'candidate'
                  CHECK (status IN ('candidate', 'verified', 'needs_review', 'rejected', 'retired')),
                  -- 팀 문서 interface_rules.md의 교정 기억 상태값을 그대로 쓴다.
                  -- candidate: 새로 만든 후보 / verified: 검증 통과, 지금 적용하는 지침(활성)
                  -- needs_review: 사람 확인 필요 / rejected: 검증 실패 / retired: 예전 버전·폐기
                  -- ⚠ 팀장 PR은 활성 지침을 'active'로 표기했다. 팀 문서 기준 'verified'로 맞추고 PR에서 확인받는다.

  error_type      TEXT NOT NULL CHECK (error_type = upper(error_type)),
                  -- 이 지침이 고치는 오류 유형. 팀 문서의 초기 후보: MISSING_BODY, MISSING_ATTACHMENT,
                  -- WRONG_TABLE_VALUE, MISSING_BASE_DATE, MISSING_EXCEPTION, EVIDENCE_MISMATCH, UNKNOWN
                  -- 유형은 교정을 거치며 늘어나므로 목록 CHECK는 걸지 않고, 대문자 형식만 강제한다.
                  -- 규칙: 상태값은 소문자(candidate), 오류 코드는 대문자(MISSING_BASE_DATE) — 팀 문서·화면 초안 기준.
                  -- ⚠ 팀장 PR의 deadline_time_mismatch(소문자)는 이 규칙에 맞춰 DEADLINE_TIME_MISMATCH 등으로 바꿔야 한다.

  field           TEXT,
                  -- 대상 항목. 예: 'application_deadline', 'age' (팀장 PR의 field)

  applies_when    TEXT,
                  -- 언제 쓰는 지침인지 사람이 읽는 설명. 예: "공고의 신청 마감 일시를 추출할 때" (팀장 PR)

  instruction     TEXT NOT NULL,
                  -- 지침 본문. 추출 AI에 그대로 전달된다.

  scope           JSONB NOT NULL DEFAULT '{}'
                  CHECK (jsonb_typeof(scope) = 'object'),
                  -- 적용 범위. handoff.md 형식:
                  -- {"source_ids": [...], "document_types": ["html", "pdf"],
                  --  "condition_types": ["age"], "structure_type": "paragraph"}
                  -- 지침을 찾을 때(interface_rules.md 적용 순서 1번) 이 범위로 먼저 거른다.
                  -- 빈 객체({})는 "범위 제한 없음".

  validation      JSONB
                  CHECK (validation IS NULL OR jsonb_typeof(validation) = 'object'),
                  -- 검증 결과. handoff.md 형식: {"checked_case_ids": [...], "regression_passed": true}
                  -- 팀장 PR의 교정 전후 비교 결과(개선됨 / 나빠짐 / 유지 건수)도 여기에 담는 걸 제안.

  source_review_id BIGINT REFERENCES condition_reviews(id),
                  -- 이 지침을 만들게 된 검토(팀장 PR의 source_review). 팀 문서: "검토된 오류와 원문 근거로 후보를 만든다".
                  -- ON DELETE 기본값(NO ACTION): 지침의 출발점이 된 검토는 지울 수 없다(근거 보호).
                  -- 사람이 검토 없이 직접 쓴 지침이면 빈칸.

  ai_call_id      BIGINT REFERENCES ai_call_logs(id),
                  -- 이 지침 후보를 만든 AI 호출(propose_correction). 사람이 직접 쓴 지침이면 빈칸.

  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  UNIQUE (memory_key, version),
  -- 같은 지침에 같은 버전 번호는 하나.

  CONSTRAINT chk_correction_memories_verified_needs_validation
    CHECK (status <> 'verified' OR validation IS NOT NULL)
    -- 검증 결과가 없는 지침은 활성화(verified)할 수 없다.
    -- 팀 문서: "검증 결과가 붙은 지침 → 저장", "실패한 후보는 검토 기록으로 남기고 기존 활성 지침을 사용"
);

CREATE UNIQUE INDEX uq_correction_memories_one_verified
  ON correction_memories (memory_key)
  WHERE status = 'verified';
  -- 같은 지침의 활성(verified) 버전은 최대 1개.
  -- 새 버전을 활성화할 때는 기존 verified를 retired로 바꾼 뒤 새 버전을 verified로(한 트랜잭션).

CREATE INDEX idx_correction_memories_lookup
  ON correction_memories (error_type, status);
  -- "이 오류 유형의 활성 지침" 찾기용 (적용 순서 1번).

CREATE INDEX idx_correction_memories_scope
  ON correction_memories USING gin (scope);
  -- 적용 범위로 찾기용. 예: WHERE scope @> '{"condition_types": ["age"]}'

CREATE INDEX idx_correction_memories_ai_call
  ON correction_memories (ai_call_id);       -- 외래키 인덱스

CREATE INDEX idx_correction_memories_source_review
  ON correction_memories (source_review_id); -- 외래키 인덱스, "이 검토에서 나온 지침들"

CREATE TRIGGER trg_correction_memories_updated_at
  BEFORE UPDATE ON correction_memories
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 2. correction_memory_evidence : 지침의 근거가 된 공고 버전 (N:M)
-- =====================================================================
-- handoff.md의 evidence_notice_version_ids를 테이블로 만든 것.
-- JSON 배열로 두지 않은 이유: 배열 안의 번호는 DB가 실제로 있는 공고인지 검사하지 못한다.
-- 테이블로 두면 외래키로 존재를 보장하고, "이 공고가 어떤 지침의 근거였나"도 거꾸로 찾을 수 있다.
CREATE TABLE correction_memory_evidence (
  correction_memory_id BIGINT NOT NULL REFERENCES correction_memories(id) ON DELETE CASCADE,
  notice_version_id    BIGINT NOT NULL REFERENCES notice_versions(id),
                       -- ON DELETE 기본값(RESTRICT): 지침의 근거로 쓰인 공고는 지울 수 없다.
                       -- 근거가 사라지면 그 지침이 왜 만들어졌는지 설명할 수 없기 때문.

  PRIMARY KEY (correction_memory_id, notice_version_id)
  -- 같은 근거를 두 번 연결하지 않는다. (correction_memory_id 쪽 조회 인덱스 역할도 함)
);

CREATE INDEX idx_correction_memory_evidence_version
  ON correction_memory_evidence (notice_version_id);   -- 외래키 인덱스, "이 공고가 근거인 지침들"


-- =====================================================================
-- 3. run_applied_memories : 읽기 실행에 적용한 지침 (N:M)
-- =====================================================================
-- handoff.md "AI가 읽은 결과"의 applied_memory_ids를 테이블로 만든 것.
-- 교정 전후 비교의 기준이 된다: 적용 기록이 없는 실행 = 교정 전, 있는 실행 = 교정 후(화면의 before / after).
-- "잘못 적용한 건수" 같은 측정도 이 기록에서 나온다.
CREATE TABLE run_applied_memories (
  extraction_run_id    BIGINT NOT NULL REFERENCES extraction_runs(id) ON DELETE CASCADE,
                       -- 실행이 지워지면 적용 기록도 같이 지운다.
  correction_memory_id BIGINT NOT NULL REFERENCES correction_memories(id),
                       -- ON DELETE 기본값: 한 번이라도 쓰인 지침은 지우지 않고 retired로 바꾼다.

  PRIMARY KEY (extraction_run_id, correction_memory_id)
);

CREATE INDEX idx_run_applied_memories_memory
  ON run_applied_memories (correction_memory_id);  -- 외래키 인덱스, "이 지침이 적용된 실행들"
