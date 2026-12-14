-- =====================================================================
-- 개발용 가상 공고 2건 (로컬 DB 전용, 운영 DB에 넣지 않는다)
-- 수집 프로그램이 실제 공고를 넣기 전까지 공고 조회 API와 프론트 화면을 확인하는 용도.
-- 기관·주소·내용은 모두 가상이다 (프론트 화면 초안의 예시 데이터와 같은 내용).
--
-- 넣기 (MORPH 폴더에서):
--   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U morph -d morph \
--     < capstone-macro-defender-prep-morph-kickoff/backend/service-api/dev/sample_notices.sql
-- 다시 넣어도 같은 데이터가 두 번 생기지 않는다 (가상 출처를 먼저 지우고 새로 넣음).
-- =====================================================================
BEGIN;

-- 이전에 넣은 가상 데이터 정리 (공고·버전·첨부는 연쇄 삭제)
DELETE FROM notice_versions WHERE notice_id IN (
  SELECT n.id FROM notices n JOIN sources s ON s.id = n.source_id
  WHERE s.list_url = 'https://example.org/demo-board');
DELETE FROM notices WHERE source_id IN (SELECT id FROM sources WHERE list_url = 'https://example.org/demo-board');
DELETE FROM sources WHERE list_url = 'https://example.org/demo-board';

WITH src AS (
  INSERT INTO sources (organization_name, board_name, list_url)
  VALUES ('서울특별시 (가상)', '청년 지원 공고 (가상)', 'https://example.org/demo-board')
  RETURNING id
),
n1 AS (
  INSERT INTO notices (source_id, original_no, detail_url, first_seen_at, last_seen_at)
  SELECT id, 'demo-001', 'https://example.org/demo-board/001', '2026-11-12 03:00+09', '2026-11-13 03:00+09' FROM src
  RETURNING id
),
n2 AS (
  INSERT INTO notices (source_id, original_no, detail_url, first_seen_at, last_seen_at)
  SELECT id, 'demo-002', 'https://example.org/demo-board/002', '2026-11-04 03:00+09', '2026-11-04 03:00+09' FROM src
  RETURNING id
),
-- 공고 1: 버전 2개 (수정 전 v1, 수정 후 v2) → API는 v2만 보여 줘야 한다
v1 AS (
  INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text,
                               posted_raw, posted_date, posted_time, content_hash, collected_at)
  SELECT id, 1, '2026년 청년 월세 한시 특별지원 2차 모집', '<p>(수정 전)</p>',
         '2026년 청년 월세 한시 특별지원 2차 모집 공고 (수정 전)',
         '2026.11.10', '2026-11-10', '09:00', 'demo-hash-001-v1', '2026-11-12 03:00+09'
  FROM n1 RETURNING id
),
v2 AS (
  INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text,
                               posted_raw, posted_date, posted_time, content_hash, collected_at)
  SELECT id, 2, '2026년 청년 월세 한시 특별지원 2차 모집', '<p>본문</p>',
         E'2026년 청년 월세 한시 특별지원 2차 모집 공고\n\n1. 지원 내용\n월 최대 20만 원, 최장 12개월 지원합니다.\n\n2. 신청 대상\n신청 대상은 공고일 기준 만 19세 이상 34세 이하입니다.\n\n3. 신청 기간\n2026. 11. 17.(월) 10:00 ~ 2026. 11. 28.(금) 18:00\n\n4. 소득 기준\n세부 소득 기준은 첨부파일을 확인하시기 바랍니다.',
         '2026.11.10 09:00', '2026-11-10', '09:00', 'demo-hash-001-v2', '2026-11-13 03:00+09'
  FROM n1 RETURNING id
),
a1 AS (
  INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext, source_url,
                                  download_status, download_attempts, storage_key, file_hash, size_bytes, downloaded_at,
                                  extracted_text, text_extracted_at)
  SELECT id, 'file', '소득기준표.pdf', 'pdf', 'https://example.org/demo-board/001/file1.pdf',
         'downloaded', 1, 'demo/001/file1.pdf', 'demo-file-hash-1', 1024, '2026-11-13 03:01+09',
         E'[2쪽] 소득 기준\n청년가구 소득: 기준 중위소득 60% 이하\n원가구 소득: 기준 중위소득 100% 이하\n단, 국민기초생활보장 주거급여 수급자는 지원 대상에서 제외합니다.',
         '2026-11-13 03:02+09'
  FROM v2 RETURNING id
)
-- 공고 2: 날짜만 있고 시각이 없는 경우, 첨부는 아직 다운로드 전
, v3 AS (
  INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text,
                               posted_raw, posted_date, content_hash, collected_at)
  SELECT id, 1, '2026년 서울 청년 자산형성 지원 신규 참여자 모집', '<p>본문</p>',
         E'서울 거주 만 18세 이상 34세 이하 근로 청년\n신청 기간: 2026. 11. 3. ~ 2026. 11. 21.\n| 유형 | 본인 저축 | 지원 금액 | 기간 |\n| 확대형 | 15만 원 | 15만 원 | 3년 |',
         '2026-11-03', '2026-11-03', 'demo-hash-002-v1', '2026-11-04 03:00+09'
  FROM n2 RETURNING id
)
INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext, source_url, download_status)
SELECT id, 'file', '모집공고문.hwp', 'hwp', 'https://example.org/demo-board/002/file1.hwp', 'pending' FROM v3;

COMMIT;
