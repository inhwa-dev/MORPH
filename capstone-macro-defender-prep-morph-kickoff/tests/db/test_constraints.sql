-- =====================================================================
-- test_constraints.sql — DB 초안(V1~V5) 제약 조건·삭제 동작 검증 (연습용 DB 전용)
-- 빈 DB에 V1~V5를 순서대로 적용한 뒤 실행한다.
--   맥:  docker exec -i capstone-pg psql -U postgres -d capstone < test_constraints.sql
-- 결과는 NOTICE로 PASS / FAIL이 찍힌다. FAIL이 하나도 없어야 한다.
-- ⚠ 기록 테이블은 삭제 금지라 테스트 행이 남는다. 다시 깨끗하게 하려면:
--   TRUNCATE users, sources RESTART IDENTITY CASCADE;  (연결된 테이블까지 전부 비움)
-- =====================================================================
\set ON_ERROR_STOP 1
SET client_min_messages = notice;

-- 에러가 나야 하는 문장을 실행해 보고 PASS/FAIL을 찍는 도우미 (이 세션에서만 존재)
CREATE FUNCTION pg_temp.expect_error(label text, stmt text) RETURNS void AS $$
BEGIN
  SET CONSTRAINTS ALL IMMEDIATE;   -- 끝으로 미룬(DEFERRABLE) 외래키도 이 문장에서 바로 검사하게 함
  EXECUTE stmt;
  RAISE NOTICE 'FAIL  % (에러가 나야 하는데 성공함)', label;
EXCEPTION WHEN OTHERS THEN
  RAISE NOTICE 'PASS  % → %', label, SQLERRM;
END $$ LANGUAGE plpgsql;

-- 조건이 참인지 확인하는 도우미
CREATE FUNCTION pg_temp.check(label text, ok boolean) RETURNS void AS $$
BEGIN
  IF ok THEN RAISE NOTICE 'PASS  %', label;
  ELSE RAISE NOTICE 'FAIL  %', label; END IF;
END $$ LANGUAGE plpgsql;


-- ---------------------------------------------------------------------
-- 0. 정상 데이터 준비
-- ---------------------------------------------------------------------
INSERT INTO users (email, password_hash, name, role) VALUES
  ('admin@test.com', 'x', '관리자', 'admin'),   -- id 1
  ('lee@test.com',   'x', '이영희', 'user');    -- id 2

INSERT INTO sources (organization_name, board_name, list_url, robots_checked_at, robots_allowed) VALUES
  ('천안시청', '공지사항', 'https://www.cheonan.go.kr/prog/bbsArticle/BBSMSTR_000000000450/list.do', now(), true), -- 1
  ('아산시청', '공지사항', 'https://www.asan.go.kr/notice/list', NULL, NULL);                                        -- 2

INSERT INTO collection_rules (source_id, version, rule, status) VALUES
  (1, 1, '{"compare_key": {"from_url_params": ["nttId"]}}', 'active'),     -- 1
  (1, 2, '{"compare_key": {"from_url_params": ["nttId"]}}', 'candidate');  -- 2

INSERT INTO crawl_jobs (source_id, scheduled_at) VALUES (1, now() - interval '1 minute'), (1, now() - interval '30 seconds');
INSERT INTO crawl_runs (source_id, collection_rule_id, crawl_job_id) VALUES (1, 1, 1);    -- 1, running

INSERT INTO notices (source_id, original_no, compare_key, detail_url) VALUES
  (1, 'B000000517046St8xS6', 'nttId=B000000517046St8xS6',
   'https://www.cheonan.go.kr/prog/bbsArticle/BBSMSTR_000000000450/view.do?nttId=B000000517046St8xS6'),  -- 1
  (1, NULL, 'nttId=B000000999999', 'https://www.cheonan.go.kr/.../view.do?nttId=B000000999999');          -- 2 (번호 없음)

INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, posted_raw, posted_date, content_hash, crawl_run_id)
VALUES (1, 1, '2026년 청년 월세 지원 모집', '<p>청년 월세</p>', '청년 월세', '2026.11.28', '2026-11-28', 'h1', 1),  -- 1
       (1, 2, '2026년 청년 월세 지원 모집(수정)', '<p>청년 월세 수정</p>', '청년 월세 수정', '2026.11.28', '2026-11-28', 'h2', 1),  -- 2
       (2, 1, '버스 노선 변경 안내', '<p>노선</p>', '노선', '2026-11-29 14:00', '2026-11-29', 'h3', 1);  -- 3
UPDATE notice_versions SET posted_time = '14:00' WHERE id = 3;

INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext, source_url) VALUES
  (1, 'file', '공고문.hwp', 'hwp', 'https://example/down?id=1');                       -- 1 pending
INSERT INTO notice_attachments (notice_version_id, kind, position, source_url) VALUES
  (1, 'image', 1, 'https://example/img1.png');                                          -- 2
UPDATE notice_attachments
   SET download_status = 'downloaded', download_attempts = 1, storage_key = 'files/ab12', file_hash = 'ab12', size_bytes = 2048, downloaded_at = now()
 WHERE id = 1;

INSERT INTO crawl_failures (source_id, crawl_run_id, stage, notice_id, notice_attachment_id, target_title, reason)
  VALUES (1, 1, 'extract_text', 1, 1, '공고문.hwp', 'HWP 변환 실패');                                -- 1
UPDATE crawl_runs SET status = 'completed', finished_at = now(), found_count = 5, new_count = 2, changed_count = 1, failed_count = 1 WHERE id = 1;

INSERT INTO ai_call_logs (module, task, provider, model, related_type, related_id, status, latency_ms)
  VALUES ('extraction', 'extract_conditions', 'openai', 'm', 'notice_version', 2, 'success', 3100);   -- 1
-- 읽기 실행 1: 1번 공고 버전 1 (첨부를 근거로 쓰는 조건 포함), 실행 2: 2번 공고 버전 3
INSERT INTO extraction_runs (notice_version_id, status, requested_by_user_id, summary, started_at, finished_at)
  VALUES (1, 'completed', 2, '청년 월세 지원', now(), now()),                       -- 1
         (3, 'completed', NULL, '버스 노선 변경', now(), now());                     -- 2
INSERT INTO extraction_conditions (extraction_run_id, type, label, value, base_date, evidence_attachment_id, evidence_page, evidence_quote, status) VALUES
  (1, 'age', '나이', '{"min": 19, "max": 34}', 'notice_date', NULL, NULL, '만 19세 이상 34세 이하', 'candidate'),   -- 1
  (1, 'income', '소득', '{"max_median_ratio": 60}', NULL, 1, 2, '기준 중위소득 60% 이하', 'candidate');             -- 2
INSERT INTO extraction_conditions (extraction_run_id, type, label, value, status, review_reason)
  VALUES (2, 'period', '시행일', NULL, 'needs_review', '원문에 날짜 표현 없음');                                    -- 3
INSERT INTO condition_reviews (extraction_condition_id, reviewer_user_id, verdict, result_status)
  VALUES (1, 2, 'correct', 'verified');                                                                             -- 1
INSERT INTO condition_reviews (extraction_condition_id, reviewer_user_id, verdict, result_status, error_type, correct_value, correct_evidence_quote, reason)
  VALUES (3, 1, 'wrong', 'rejected', 'MISSING_BASE_DATE', '{"start": "2026-12-01"}', '12월 1일부터 시행', '본문 하단에 시행일 있음');  -- 2
INSERT INTO correction_memories (memory_key, version, status, error_type, field, applies_when, instruction, scope, validation, source_review_id)
  VALUES ('memory-deadline-time-001', 1, 'verified', 'MISSING_BASE_DATE', 'application_deadline', '신청 마감 일시를 추출할 때',
          '날짜만 확인되면 YYYY-MM-DD로 반환하고 임의의 시각을 붙이지 않는다.',
          '{"condition_types": ["deadline"], "document_types": ["html"]}', '{"checked_case_ids": ["dev-1"], "regression_passed": true}', 2), -- 1 (2번 검토에서 출발)
         ('memory-deadline-time-001', 2, 'candidate', 'MISSING_BASE_DATE', 'application_deadline', NULL, '개선된 지침', '{}', NULL, 2);    -- 2
INSERT INTO correction_memory_evidence (correction_memory_id, notice_version_id) VALUES (1, 3);   -- 2번 공고의 버전을 근거로
INSERT INTO run_applied_memories (extraction_run_id, correction_memory_id) VALUES (1, 1);
INSERT INTO change_history (target_type, target_id, action, reason, actor_type, actor_user_id)
  VALUES ('collection_rule', 2, 'applied', '목록 구조 변경 대응', 'user', 1);                         -- 1

INSERT INTO saved_searches (user_id, name, keyword) VALUES (2, '청년 월세', '월세');                  -- 1
INSERT INTO notifications (user_id, saved_search_id, notice_id) VALUES (2, 1, 1);

SELECT pg_temp.check('정상 데이터 입력', (SELECT count(*) FROM notice_versions) = 3);


-- ---------------------------------------------------------------------
-- 1. 거부되어야 하는 입력
-- ---------------------------------------------------------------------
-- 출처·규칙
SELECT pg_temp.expect_error('같은 목록 URL 중복 등록',
  $q$INSERT INTO sources (organization_name, board_name, list_url) VALUES ('천안시청','공지','https://www.cheonan.go.kr/prog/bbsArticle/BBSMSTR_000000000450/list.do')$q$);
SELECT pg_temp.expect_error('robots 확인 시각만 있고 결과 없음',
  $q$INSERT INTO sources (organization_name, board_name, list_url, robots_checked_at) VALUES ('a','b','https://x/1', now())$q$);
SELECT pg_temp.expect_error('한 출처에 active 규칙 2개',
  $q$UPDATE collection_rules SET status = 'active' WHERE id = 2$q$);
SELECT pg_temp.expect_error('같은 출처에 같은 규칙 버전',
  $q$INSERT INTO collection_rules (source_id, version, rule) VALUES (1, 1, '{}')$q$);
SELECT pg_temp.expect_error('규칙 내용이 객체가 아님',
  $q$INSERT INTO collection_rules (source_id, version, rule) VALUES (1, 3, '[]')$q$);

-- 공고·버전
SELECT pg_temp.expect_error('판별 기준(번호·비교 키) 없는 공고',
  $q$INSERT INTO notices (source_id, detail_url) VALUES (1, 'https://x')$q$);
SELECT pg_temp.expect_error('같은 게시판에 같은 원본 번호',
  $q$INSERT INTO notices (source_id, original_no, detail_url) VALUES (1, 'B000000517046St8xS6', 'https://x')$q$);
SELECT pg_temp.expect_error('같은 게시판에 같은 비교 키',
  $q$INSERT INTO notices (source_id, compare_key, detail_url) VALUES (1, 'nttId=B000000999999', 'https://x')$q$);
SELECT pg_temp.expect_error('없는 출처를 가리키는 공고',
  $q$INSERT INTO notices (source_id, original_no, detail_url) VALUES (999, 'n1', 'https://x')$q$);
SELECT pg_temp.expect_error('한 공고에 같은 버전 번호',
  $q$INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, content_hash) VALUES (1, 2, 't', '', '', 'h')$q$);
SELECT pg_temp.expect_error('게시 시각만 있고 날짜 없음',
  $q$INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, posted_time, content_hash) VALUES (2, 2, 't', '', '', '10:00', 'h')$q$);

-- 첨부·이미지
SELECT pg_temp.expect_error('순서 없는 이미지',
  $q$INSERT INTO notice_attachments (notice_version_id, kind) VALUES (1, 'image')$q$);
SELECT pg_temp.expect_error('순서가 있는 첨부파일',
  $q$INSERT INTO notice_attachments (notice_version_id, kind, original_name, position) VALUES (1, 'file', 'a.pdf', 1)$q$);
SELECT pg_temp.expect_error('파일명 없는 첨부파일',
  $q$INSERT INTO notice_attachments (notice_version_id, kind) VALUES (1, 'file')$q$);
SELECT pg_temp.expect_error('다운로드 완료인데 해시·크기 없음',
  $q$INSERT INTO notice_attachments (notice_version_id, kind, original_name, download_status) VALUES (1, 'file', 'a.pdf', 'downloaded')$q$);
SELECT pg_temp.expect_error('한 버전에 같은 순서의 이미지',
  $q$INSERT INTO notice_attachments (notice_version_id, kind, position) VALUES (1, 'image', 1)$q$);
SELECT pg_temp.expect_error('확장자 대문자',
  $q$INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext) VALUES (1, 'file', 'A.PDF', 'PDF')$q$);

-- 작업 큐·실행·실패
SELECT pg_temp.expect_error('누가 잡았는지 없는 실행 중 작업',
  $q$UPDATE crawl_jobs SET status = 'running' WHERE id = 2$q$);
SELECT pg_temp.expect_error('종료 시각 없는 완료 작업',
  $q$UPDATE crawl_jobs SET status = 'completed' WHERE id = 2$q$);
SELECT pg_temp.expect_error('최대 횟수를 넘은 재시도',
  $q$UPDATE crawl_jobs SET attempts = 4 WHERE id = 2$q$);
SELECT pg_temp.expect_error('종료 시각 없는 완료 실행',
  $q$INSERT INTO crawl_runs (source_id, status) VALUES (1, 'completed')$q$);
SELECT pg_temp.expect_error('시작보다 이른 종료 시각',
  $q$INSERT INTO crawl_runs (source_id, status, started_at, finished_at) VALUES (1, 'failed', now(), now() - interval '1 hour')$q$);
SELECT pg_temp.expect_error('대상이 없는 본문 수집 실패',
  $q$INSERT INTO crawl_failures (source_id, stage, reason) VALUES (1, 'fetch_body', 'timeout')$q$);
SELECT pg_temp.expect_error('공고 연결만 있고 제목·URL 없는 실패',
  $q$INSERT INTO crawl_failures (source_id, stage, notice_id, reason) VALUES (1, 'fetch_body', 1, 'timeout')$q$);
SELECT pg_temp.expect_error('첨부와 연결된 본문 수집 실패',
  $q$INSERT INTO crawl_failures (source_id, stage, notice_attachment_id, target_title, reason) VALUES (1, 'fetch_body', 1, 'a.hwp', 'x')$q$);

-- 수집·인프라 백엔드 피드백 반영분 (12/03)
SELECT pg_temp.expect_error('완료된 실행인데 찾은 공고 수 없음',
  $q$INSERT INTO crawl_runs (source_id, status, finished_at) VALUES (1, 'completed', now())$q$);
SELECT pg_temp.expect_error('찾은 공고 수가 신규+변경보다 적음',
  $q$INSERT INTO crawl_runs (source_id, status, finished_at, found_count, new_count, changed_count) VALUES (1, 'completed', now(), 1, 2, 1)$q$);
SELECT pg_temp.expect_error('시도 횟수 0인데 다운로드 실패 상태',
  $q$INSERT INTO notice_attachments (notice_version_id, kind, original_name, download_status) VALUES (1, 'file', 'b.pdf', 'failed')$q$);

-- 교정 지침 (V5)
SELECT pg_temp.expect_error('검증 결과 없는 지침 활성화',
  $q$UPDATE correction_memories SET status = 'verified' WHERE id = 2$q$);
SELECT pg_temp.expect_error('같은 지침에 활성 버전 2개',
  $q$UPDATE correction_memories SET status = 'verified', validation = '{"regression_passed": true}' WHERE id = 2$q$);
SELECT pg_temp.expect_error('같은 지침에 같은 버전 번호',
  $q$INSERT INTO correction_memories (memory_key, version, error_type, instruction) VALUES ('memory-deadline-time-001', 1, 'X', 'y')$q$);
SELECT pg_temp.expect_error('없는 공고 버전을 근거로 연결',
  $q$INSERT INTO correction_memory_evidence (correction_memory_id, notice_version_id) VALUES (1, 999)$q$);
SELECT pg_temp.expect_error('같은 근거 중복 연결',
  $q$INSERT INTO correction_memory_evidence (correction_memory_id, notice_version_id) VALUES (1, 3)$q$);
SELECT pg_temp.expect_error('적용된 적 있는 지침 삭제',
  $q$DELETE FROM correction_memories WHERE id = 1$q$);
SELECT pg_temp.expect_error('지침의 근거로 쓰인 공고 삭제',
  $q$DELETE FROM notices WHERE id = 2$q$);
SELECT pg_temp.expect_error('지침 상태값 active (팀 문서 표기 아님)',
  $q$INSERT INTO correction_memories (memory_key, version, status, error_type, instruction) VALUES ('m-x', 1, 'active', 'X', 'y')$q$);

-- 공통 기록·서비스
SELECT pg_temp.expect_error('대문자 상태값 (팀 표기와 다름)',
  $q$INSERT INTO ai_call_logs (module, task, provider, model, status) VALUES ('extraction', 't', 'p', 'm', 'SUCCESS')$q$);
SELECT pg_temp.expect_error('실패인데 에러 메시지 없음',
  $q$INSERT INTO ai_call_logs (module, task, provider, model, status) VALUES ('search', 't', 'p', 'm', 'error')$q$);
SELECT pg_temp.expect_error('AI 호출 기록 수정',
  $q$UPDATE ai_call_logs SET model = 'other' WHERE id = 1$q$);
SELECT pg_temp.expect_error('반영 이력 삭제',
  $q$DELETE FROM change_history WHERE id = 1$q$);
SELECT pg_temp.expect_error('사람 번호 없는 user 이력',
  $q$INSERT INTO change_history (target_type, target_id, action, reason, actor_type) VALUES ('collection_rule', 2, 'applied', 'x', 'user')$q$);
-- 읽기 실행·조건·검토 (V4)
SELECT pg_temp.expect_error('실행 상태에 needs_review (진행 단계만 허용)',
  $q$INSERT INTO extraction_runs (notice_version_id, status) VALUES (1, 'needs_review')$q$);
SELECT pg_temp.expect_error('실패했는데 이유 없음',
  $q$INSERT INTO extraction_runs (notice_version_id, status, started_at, finished_at) VALUES (1, 'failed', now(), now())$q$);
SELECT pg_temp.expect_error('시작 시각 없는 실행 중',
  $q$INSERT INTO extraction_runs (notice_version_id, status) VALUES (1, 'running')$q$);
SELECT pg_temp.expect_error('종료 시각 없는 완료 실행',
  $q$INSERT INTO extraction_runs (notice_version_id, status, started_at) VALUES (1, 'completed', now())$q$);
SELECT pg_temp.expect_error('확인 필요인데 사유 없음',
  $q$INSERT INTO extraction_conditions (extraction_run_id, type, status) VALUES (1, 'age', 'needs_review')$q$);
SELECT pg_temp.expect_error('첨부 없이 쪽 번호만 있는 근거',
  $q$INSERT INTO extraction_conditions (extraction_run_id, type, evidence_page) VALUES (1, 'age', 3)$q$);
SELECT pg_temp.expect_error('조건 종류 대문자',
  $q$INSERT INTO extraction_conditions (extraction_run_id, type) VALUES (1, 'AGE')$q$);
SELECT pg_temp.expect_error('조건 상태값 retired (지침 전용)',
  $q$INSERT INTO extraction_conditions (extraction_run_id, type, status) VALUES (1, 'age', 'retired')$q$);
SELECT pg_temp.expect_error('틀림인데 오류 유형·이유 없음',
  $q$INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status) VALUES (1, 'wrong', 'rejected')$q$);
SELECT pg_temp.expect_error('맞음인데 결과 상태가 rejected',
  $q$INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status) VALUES (1, 'correct', 'rejected')$q$);
SELECT pg_temp.expect_error('맞음인데 오류 유형 있음',
  $q$INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status, error_type) VALUES (1, 'correct', 'verified', 'UNKNOWN')$q$);
SELECT pg_temp.expect_error('검토 오류 유형 소문자',
  $q$INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status, error_type, reason) VALUES (1, 'wrong', 'rejected', 'missing_base_date', 'x')$q$);
SELECT pg_temp.expect_error('지침 오류 유형 소문자 (팀장 PR 표기)',
  $q$INSERT INTO correction_memories (memory_key, version, error_type, instruction) VALUES ('m-y', 1, 'deadline_time_mismatch', 'y')$q$);
SELECT pg_temp.expect_error('지침의 출발점이 된 검토 삭제',
  $q$DELETE FROM condition_reviews WHERE id = 2$q$);
SELECT pg_temp.expect_error('근거로 쓰인 첨부만 따로 삭제',
  $q$DELETE FROM notice_attachments WHERE id = 1$q$);
SELECT pg_temp.expect_error('키워드·조건 없는 빈 요청',
  $q$INSERT INTO saved_searches (user_id, name) VALUES (2, '빈 요청')$q$);
SELECT pg_temp.expect_error('같은 공고를 같은 사람에게 두 번 알림',
  $q$INSERT INTO notifications (user_id, notice_id) VALUES (2, 1)$q$);
SELECT pg_temp.expect_error('공고·규칙이 남아 있는 출처 삭제',
  $q$DELETE FROM sources WHERE id = 1$q$);
SELECT pg_temp.expect_error('대문자 이메일',
  $q$INSERT INTO users (email, password_hash, name) VALUES ('Park@test.com', 'x', '박')$q$);


-- ---------------------------------------------------------------------
-- 2. 허용되어야 하는 입력
-- ---------------------------------------------------------------------
INSERT INTO notices (source_id, original_no, detail_url) VALUES (2, 'B000000517046St8xS6', 'https://asan/...');
SELECT pg_temp.check('다른 게시판이면 같은 원본 번호 허용', (SELECT count(*) FROM notices WHERE original_no = 'B000000517046St8xS6') = 2);

INSERT INTO notices (source_id, compare_key, detail_url) VALUES (1, 'nttId=C1', 'https://x/c1'), (1, 'nttId=C2', 'https://x/c2');
SELECT pg_temp.check('번호 없는 공고 여러 개 허용(NULL끼리는 중복 아님)', (SELECT count(*) FROM notices WHERE source_id = 1 AND original_no IS NULL) = 3);

BEGIN;
  UPDATE collection_rules SET status = 'retired' WHERE id = 1;
  UPDATE collection_rules SET status = 'active'  WHERE id = 2;
COMMIT;
SELECT pg_temp.check('기존 active를 retired로 바꾼 뒤 새 규칙 active 전환', (SELECT status FROM collection_rules WHERE id = 2) = 'active');


INSERT INTO crawl_runs (source_id, status, finished_at) VALUES (1, 'failed', now());
SELECT pg_temp.check('목록 접속 실패한 실행은 찾은 공고 수 NULL 허용', (SELECT found_count IS NULL FROM crawl_runs WHERE status = 'failed' ORDER BY id DESC LIMIT 1));

INSERT INTO notice_attachments (notice_version_id, kind, original_name, download_status, download_attempts) VALUES (3, 'file', 'c.pdf', 'failed', 1);
SELECT pg_temp.check('다운로드 실패해도 기존 버전 유지(버전 수 그대로)', (SELECT count(*) FROM notice_versions WHERE notice_id = 2) = 1);

BEGIN;
  UPDATE correction_memories SET status = 'retired' WHERE id = 1;
  UPDATE correction_memories SET status = 'verified', validation = '{"regression_passed": true}' WHERE id = 2;
COMMIT;
SELECT pg_temp.check('지침 새 버전 활성화(기존 retired 후 전환)', (SELECT status FROM correction_memories WHERE id = 2) = 'verified');
SELECT pg_temp.check('적용 범위로 지침 찾기(JSONB 포함 검색)',
  (SELECT count(*) FROM correction_memories WHERE scope @> '{"condition_types": ["deadline"]}') = 1);
SELECT pg_temp.check('읽기 실행에 적용한 지침 기록',
  (SELECT count(*) FROM run_applied_memories WHERE correction_memory_id = 1) = 1);
INSERT INTO condition_reviews (extraction_condition_id, verdict, result_status, error_type, reason)
  VALUES (1, 'wrong', 'needs_review', 'WRONG_TABLE_VALUE', '다시 보니 애매함');
SELECT pg_temp.check('같은 조건 재검토 허용, 최신 판정 조회',
  (SELECT verdict FROM condition_reviews WHERE extraction_condition_id = 1 ORDER BY reviewed_at DESC, id DESC LIMIT 1) = 'wrong');
SELECT pg_temp.check('교정 전/후 실행 구분(적용 지침 유무)',
  (SELECT count(*) FROM extraction_runs r WHERE NOT EXISTS (SELECT 1 FROM run_applied_memories m WHERE m.extraction_run_id = r.id)) = 1);


-- ---------------------------------------------------------------------
-- 3. 자동 갱신·최신 버전 조회
-- ---------------------------------------------------------------------
UPDATE crawl_jobs SET created_at = now() - interval '1 hour', updated_at = now() - interval '1 hour' WHERE id = 2;
UPDATE crawl_jobs SET attempts = 1 WHERE id = 2;
SELECT pg_temp.check('updated_at 자동 갱신(작업 큐)', (SELECT updated_at > created_at FROM crawl_jobs WHERE id = 2));

SELECT pg_temp.check('공고별 최신 버전 조회',
  (SELECT title FROM notice_versions WHERE notice_id = 1 ORDER BY version_no DESC LIMIT 1) = '2026년 청년 월세 지원 모집(수정)');


-- ---------------------------------------------------------------------
-- 4. 삭제 동작
-- ---------------------------------------------------------------------
-- 공고 삭제 → 버전·첨부·공고정리·알림은 같이 삭제, 실패 기록은 남고 연결만 비워짐
DELETE FROM notices WHERE id = 1;
SELECT pg_temp.check('공고 삭제 → 버전 삭제',        (SELECT count(*) FROM notice_versions WHERE notice_id = 1) = 0);
SELECT pg_temp.check('공고 삭제 → 첨부 삭제',        (SELECT count(*) FROM notice_attachments WHERE notice_version_id IN (1, 2)) = 0);
SELECT pg_temp.check('공고 삭제 → 읽기 실행 삭제',  (SELECT count(*) FROM extraction_runs WHERE notice_version_id IN (1, 2)) = 0);
SELECT pg_temp.check('공고 삭제 → 조건·검토 삭제 (근거 첨부와 같은 삭제 안에서 정리됨)',
  (SELECT count(*) FROM extraction_conditions WHERE extraction_run_id = 1) = 0 AND (SELECT count(*) FROM condition_reviews WHERE extraction_condition_id IN (1, 2)) = 0);
SELECT pg_temp.check('공고 삭제 → 실행의 지침 적용 기록 삭제(지침 자체는 남음)',
  (SELECT count(*) FROM run_applied_memories) = 0 AND (SELECT count(*) FROM correction_memories) = 2);
SELECT pg_temp.check('공고 삭제 → 알림 삭제',        (SELECT count(*) FROM notifications) = 0);
SELECT pg_temp.check('공고 삭제 → 실패 기록은 남고 연결만 비워짐',
  (SELECT notice_id IS NULL AND notice_attachment_id IS NULL FROM crawl_failures WHERE id = 1));

-- 이력을 남긴 관리자 탈퇴 → 성공, 이력 보존
DELETE FROM users WHERE id = 1;
SELECT pg_temp.check('이력 남긴 관리자 탈퇴 성공 + 이력 보존', (SELECT actor_user_id FROM change_history WHERE id = 1) = 1);

-- 일반 사용자 탈퇴 → 저장된 요청 삭제
DELETE FROM users WHERE id = 2;
SELECT pg_temp.check('일반 사용자 탈퇴 → 저장된 요청 삭제', (SELECT count(*) FROM saved_searches) = 0);


-- ---------------------------------------------------------------------
-- 5. 키워드 부분 검색 인덱스 사용 확인
-- ---------------------------------------------------------------------
SET enable_seqscan = off;   -- 데이터가 적으면 인덱스를 안 쓰므로 강제로 끄고 확인
DO $$
DECLARE plan text;
BEGIN
  EXECUTE 'EXPLAIN SELECT id FROM notice_versions WHERE title LIKE ''%노선%''' INTO plan;
  PERFORM pg_temp.check('제목 부분 검색이 트라이그램 인덱스 사용 (' || plan || ')', plan LIKE '%idx_notice_versions_title_trgm%' OR plan LIKE '%Bitmap%');
END $$;
RESET enable_seqscan;
