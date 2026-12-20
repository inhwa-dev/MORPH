-- =====================================================================
-- 개발용 가상 읽기 결과 (로컬 DB 전용, 운영 DB에 넣지 않는다)
-- 실행기(backend/runner)가 아직 없을 때 아래 API와 프론트 화면을 확인하는 용도.
--   GET  /notices/{id}/runs/latest   교정 전·후 읽기 결과
--   POST /reviews                    조건 검토 저장
--
-- 먼저 dev/sample_notices.sql 을 넣은 뒤 실행한다.
-- 넣기 (MORPH 폴더에서):
--   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
--     < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_runs.sql
-- 다시 넣어도 같은 데이터가 두 번 생기지 않는다 (가상 공고의 실행과 가상 지침을 먼저 지우고 새로 넣음).
--
-- 들어가는 것
--   가상 공고 1 (자산형성): 교정 전 실행 1개
--   가상 공고 2 (월세, 최신 버전): 교정 전 실행 1개 + 교정 지침 1개(verified) + 지침을 적용한 교정 후 실행 1개
-- =====================================================================
BEGIN;

DO $$
DECLARE
  v_asset   BIGINT;   -- 가상 공고 1의 최신 버전
  v_rent    BIGINT;   -- 가상 공고 2의 최신 버전
  a_income  BIGINT;   -- 가상 공고 2의 첨부(소득기준표.pdf)
  r_id      BIGINT;
  m_id      BIGINT;
BEGIN
  -- 가상 공고의 최신 버전 찾기 (sample_notices.sql 의 가상 출처 기준)
  SELECT v.id INTO v_asset
    FROM notice_versions v JOIN notices n ON n.id = v.notice_id JOIN sources s ON s.id = n.source_id
   WHERE s.list_url = 'https://example.org/demo-board' AND n.detail_url = 'https://example.org/demo-board/002'
   ORDER BY v.version_no DESC LIMIT 1;
  SELECT v.id INTO v_rent
    FROM notice_versions v JOIN notices n ON n.id = v.notice_id JOIN sources s ON s.id = n.source_id
   WHERE s.list_url = 'https://example.org/demo-board' AND n.detail_url = 'https://example.org/demo-board/001'
   ORDER BY v.version_no DESC LIMIT 1;
  IF v_asset IS NULL OR v_rent IS NULL THEN
    RAISE EXCEPTION '가상 공고가 없습니다. dev/sample_notices.sql 을 먼저 넣으세요';
  END IF;
  SELECT id INTO a_income FROM notice_attachments WHERE notice_version_id = v_rent ORDER BY id LIMIT 1;

  -- 이전에 넣은 가상 실행·지침 정리
  --  (검토에서 만든 지침이 그 검토를 가리키고 있으면 실행을 지울 때 막히므로 연결부터 끊는다)
  UPDATE correction_memories SET source_review_id = NULL
   WHERE source_review_id IN (
     SELECT cr.id FROM condition_reviews cr
       JOIN extraction_conditions c ON c.id = cr.extraction_condition_id
       JOIN extraction_runs r ON r.id = c.extraction_run_id
      WHERE r.notice_version_id IN (v_asset, v_rent));
  DELETE FROM extraction_runs WHERE notice_version_id IN (v_asset, v_rent);   -- 조건·검토·적용 기록은 연쇄 삭제
  DELETE FROM correction_memories WHERE memory_key = 'demo-application-deadline-time';

  -- ---------------------------------------------------------------
  -- 가상 공고 1: 교정 전 실행
  -- ---------------------------------------------------------------
  INSERT INTO extraction_runs (notice_version_id, status, summary, requested_at, started_at, finished_at)
  VALUES (v_asset, 'completed', '서울 거주 근로 청년 자산형성 지원 (가상)',
          now() - interval '2 hours', now() - interval '2 hours', now() - interval '2 hours' + interval '20 seconds')
  RETURNING id INTO r_id;

  INSERT INTO extraction_conditions (extraction_run_id, type, label, value, base_date, evidence_quote, status, review_reason) VALUES
    (r_id, 'age', '나이', '{"min": 18, "max": 34}', NULL,
     '서울 거주 만 18세 이상 34세 이하 근로 청년', 'needs_review', '원문에 기준일 표현 없음'),
    (r_id, 'period', '신청 기간', '{"start": "2026-11-03", "end": "2026-11-21"}', NULL,
     '신청 기간: 2026. 11. 3. ~ 2026. 11. 21.', 'candidate', NULL),
    (r_id, 'benefit', '적립 (확대형)', '{"self": 150000, "city": 150000, "years": 2}', NULL,
     '| 확대형 | 15만 원 | 15만 원 | 3년 |', 'needs_review', '읽은 기간(2년)과 근거 문장(3년)이 다름');

  -- ---------------------------------------------------------------
  -- 가상 공고 2: 교정 전 실행 (마감 시각을 23:59로 잘못 읽음)
  -- ---------------------------------------------------------------
  INSERT INTO extraction_runs (notice_version_id, status, summary, requested_at, started_at, finished_at)
  VALUES (v_rent, 'completed', '청년 월세 한시 특별지원 2차 모집 (가상)',
          now() - interval '1 hour', now() - interval '1 hour', now() - interval '1 hour' + interval '25 seconds')
  RETURNING id INTO r_id;

  INSERT INTO extraction_conditions (extraction_run_id, type, label, value, base_date, evidence_attachment_id, evidence_page, evidence_quote, status, review_reason) VALUES
    (r_id, 'age', '나이', '{"min": 19, "max": 34}', 'notice_date', NULL, NULL,
     '신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다.', 'candidate', NULL),
    (r_id, 'period', '신청 기간', '{"start": "2026-11-17 10:00", "end": "2026-11-28 23:59"}', NULL, NULL, NULL,
     '2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00', 'candidate', NULL),
    (r_id, 'income', '소득', '{"youth_household": "중위 60% 이하", "origin_household": "중위 100% 이하"}', NULL, a_income, 2,
     '청년가구 소득: 기준 중위소득 60% 이하', 'candidate', NULL),
    (r_id, 'benefit', '지원 내용', '{"monthly": 200000, "months": 12}', NULL, NULL, NULL,
     '월 최대 20만 원, 최장 12개월 지원합니다.', 'candidate', NULL);

  -- 교정 지침 (ai/recovery/deadline_correction_candidate.json 과 같은 내용, 가상 검증 기록으로 verified)
  INSERT INTO correction_memories (memory_key, version, status, error_type, field, applies_when, instruction, scope, validation)
  VALUES ('demo-application-deadline-time', 1, 'verified', 'DEADLINE_TIME_MISMATCH', 'application_deadline',
          '공고의 신청 마감 일시를 추출할 때',
          '신청기간의 마지막 날짜를 사용한다. 마감 시각이 명시돼 있으면 날짜와 시각을 함께 반환한다. 날짜만 확인되면 YYYY-MM-DD로 반환하고, 23:59 같은 시각을 임의로 붙이지 않는다. 마감 날짜도 확인할 수 없으면 null을 반환한다.',
          '{}', '{"is_simulated": true, "note": "개발용 가상 검증 기록"}')
  RETURNING id INTO m_id;

  -- ---------------------------------------------------------------
  -- 가상 공고 2: 교정 후 실행 (지침 적용 → 18:00으로 바르게 읽음)
  -- ---------------------------------------------------------------
  INSERT INTO extraction_runs (notice_version_id, status, summary, requested_at, started_at, finished_at)
  VALUES (v_rent, 'completed', '청년 월세 한시 특별지원 2차 모집 (가상)',
          now() - interval '10 minutes', now() - interval '10 minutes', now() - interval '10 minutes' + interval '25 seconds')
  RETURNING id INTO r_id;

  INSERT INTO run_applied_memories (extraction_run_id, correction_memory_id) VALUES (r_id, m_id);

  INSERT INTO extraction_conditions (extraction_run_id, type, label, value, base_date, evidence_attachment_id, evidence_page, evidence_quote, status, review_reason) VALUES
    (r_id, 'age', '나이', '{"min": 19, "max": 34}', 'notice_date', NULL, NULL,
     '신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다.', 'candidate', NULL),
    (r_id, 'period', '신청 기간', '{"start": "2026-11-17 10:00", "end": "2026-11-28 18:00"}', NULL, NULL, NULL,
     '2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00', 'candidate', NULL),
    (r_id, 'income', '소득', '{"youth_household": "중위 60% 이하", "origin_household": "중위 100% 이하"}', NULL, a_income, 2,
     '청년가구 소득: 기준 중위소득 60% 이하', 'candidate', NULL),
    (r_id, 'benefit', '지원 내용', '{"monthly": 200000, "months": 12}', NULL, NULL, NULL,
     '월 최대 20만 원, 최장 12개월 지원합니다.', 'candidate', NULL);
END
$$;

COMMIT;
