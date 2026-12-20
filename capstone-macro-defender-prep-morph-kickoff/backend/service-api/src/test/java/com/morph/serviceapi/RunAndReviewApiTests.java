package com.morph.serviceapi;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.annotation.Transactional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 읽기 요청·결과(/runs, /notices/{id}/runs/latest)와 조건 검토(/reviews) API 테스트.
 *
 * 실행 방법: DB를 켜고(Flyway V1~V5 적용) ./gradlew test
 *  - 실제 PostgreSQL에 붙는다. 잠금·jsonb·CHECK처럼 DB에 기대는 동작을 그대로 확인하기 위해서.
 *  - @Transactional: 테스트마다 자기 데이터를 넣고, 끝나면 전부 되돌린다(rollback).
 *    그래서 샘플 데이터가 있든 없든, 몇 번을 돌려도 DB가 그대로다.
 *  - MockMvc: 서버를 실제로 띄우지 않고 HTTP 요청을 흉내 내서 컨트롤러부터 DB까지 한 번에 지나간다.
 *
 * 여기서 확인하지 않는 것: 동시 요청(중복 방지 잠금). 되돌리는 트랜잭션 하나 안에서는 동시성을 만들 수 없어서
 * 손으로 확인했다(같은 공고 버전에 동시 요청 8개 → 대기 줄 1개).
 */
@SpringBootTest
@AutoConfigureMockMvc
@Transactional
class RunAndReviewApiTests {

    @Autowired
    MockMvc mvc;

    @Autowired
    JdbcClient jdbc;

    // 테스트마다 새로 만드는 데이터의 번호
    long noticeId;          // 공고 (버전 2개)
    long oldVersionId;      // 수정 전 버전
    long versionId;         // 최신 버전
    long attachmentId;      // 최신 버전의 첨부
    long otherAttachmentId; // 수정 전 버전의 첨부 (다른 버전 첨부 검사용)
    long emptyNoticeId;     // 읽은 적 없는 공고
    long beforeRunId;
    long afterRunId;
    long memoryId;
    long periodConditionId;      // 교정 전 실행의 기간 조건 (AI가 확인 필요 이유를 남기지 않음)
    long ageConditionId;         // 교정 전 실행의 나이 조건 (AI가 needs_review + 이유를 남김)

    @BeforeEach
    void setUp() {
        long sourceId = id("""
                INSERT INTO sources (organization_name, board_name, list_url)
                VALUES ('테스트 기관', '테스트 게시판', 'https://test.invalid/board') RETURNING id""");
        noticeId = id("""
                INSERT INTO notices (source_id, original_no, detail_url)
                VALUES (%d, 'test-1', 'https://test.invalid/board/1') RETURNING id""".formatted(sourceId));
        oldVersionId = id(version(noticeId, 1));
        versionId = id(version(noticeId, 2));
        otherAttachmentId = id(attachment(oldVersionId));
        attachmentId = id(attachment(versionId));
        emptyNoticeId = id("""
                INSERT INTO notices (source_id, original_no, detail_url)
                VALUES (%d, 'test-2', 'https://test.invalid/board/2') RETURNING id""".formatted(sourceId));
        id(version(emptyNoticeId, 1));

        // 교정 전 실행 (끝남)
        beforeRunId = id("""
                INSERT INTO extraction_runs (notice_version_id, status, requested_at, started_at, finished_at)
                VALUES (%d, 'completed', now() - interval '2 hours', now() - interval '2 hours', now() - interval '2 hours')
                RETURNING id""".formatted(versionId));
        periodConditionId = id("""
                INSERT INTO extraction_conditions (extraction_run_id, type, label, value, evidence_quote, status)
                VALUES (%d, 'period', '신청 기간', '{"end": "2026-11-28 23:59"}', '~ 2026. 11. 28.(금) 18:00', 'candidate')
                RETURNING id""".formatted(beforeRunId));
        ageConditionId = id("""
                INSERT INTO extraction_conditions (extraction_run_id, type, label, value, evidence_attachment_id, evidence_page,
                                                   evidence_quote, status, review_reason)
                VALUES (%d, 'age', '나이', '{"min": 19, "max": 34}', %d, 2, '만 19세 이상 34세 이하',
                        'needs_review', '원문에 기준일 표현 없음')
                RETURNING id""".formatted(beforeRunId, attachmentId));

        // 교정 지침 + 지침을 적용한 교정 후 실행 (끝남)
        memoryId = id("""
                INSERT INTO correction_memories (memory_key, version, status, error_type, instruction, validation)
                VALUES ('test-deadline-time', 1, 'verified', 'DEADLINE_TIME_MISMATCH', '시각을 임의로 붙이지 않는다.', '{"test": true}')
                RETURNING id""");
        afterRunId = id("""
                INSERT INTO extraction_runs (notice_version_id, status, requested_at, started_at, finished_at)
                VALUES (%d, 'completed', now() - interval '1 hour', now() - interval '1 hour', now() - interval '1 hour')
                RETURNING id""".formatted(versionId));
        jdbc.sql("INSERT INTO run_applied_memories (extraction_run_id, correction_memory_id) VALUES (:r, :m)")
                .param("r", afterRunId).param("m", memoryId).update();
        id("""
                INSERT INTO extraction_conditions (extraction_run_id, type, label, value, evidence_quote, status)
                VALUES (%d, 'period', '신청 기간', '{"end": "2026-11-28 18:00"}', '~ 2026. 11. 28.(금) 18:00', 'candidate')
                RETURNING id""".formatted(afterRunId));
    }

    // ------------------------------------------------------------
    @Nested
    @DisplayName("읽기 결과 조회 (GET /notices/{id}/runs/latest)")
    class LatestRuns {

        @Test
        @DisplayName("교정 전·후 실행과 근거 위치를 돌려준다")
        void returnsBeforeAfterAndEvidenceLocation() throws Exception {
            mvc.perform(get("/notices/{id}/runs/latest", noticeId))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.notice_version_id").value(versionId))   // 최신 버전 기준
                    .andExpect(jsonPath("$.before.extraction_run_id").value(beforeRunId))
                    .andExpect(jsonPath("$.before.applied_memory_ids").isEmpty())
                    .andExpect(jsonPath("$.after.extraction_run_id").value(afterRunId))
                    .andExpect(jsonPath("$.after.applied_memory_ids[0]").value(memoryId))
                    .andExpect(jsonPath("$.latest_run.extraction_run_id").value(afterRunId))
                    // value는 DB의 JSON 그대로
                    .andExpect(jsonPath("$.before.conditions[0].value.end").value("2026-11-28 23:59"))
                    .andExpect(jsonPath("$.after.conditions[0].value.end").value("2026-11-28 18:00"))
                    // 근거 위치: 본문이면 body-{버전}, 첨부면 att-{첨부}
                    .andExpect(jsonPath("$.before.conditions[0].evidence.document_id").value("body-" + versionId))
                    .andExpect(jsonPath("$.before.conditions[1].evidence.document_id").value("att-" + attachmentId))
                    .andExpect(jsonPath("$.before.conditions[1].evidence.page").value(2));
        }

        @Test
        @DisplayName("다시 읽기가 대기 중이어도 이전 결과를 유지한다")
        void keepsFinishedBeforeWhileRerunIsQueued() throws Exception {
            long queuedId = id("INSERT INTO extraction_runs (notice_version_id) VALUES (%d) RETURNING id".formatted(versionId));

            mvc.perform(get("/notices/{id}/runs/latest", noticeId))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.before.extraction_run_id").value(beforeRunId))   // 끝난 실행이 우선
                    .andExpect(jsonPath("$.latest_run.extraction_run_id").value(queuedId))
                    .andExpect(jsonPath("$.latest_run.status").value("queued"));
        }

        @Test
        @DisplayName("읽은 적 없는 공고는 before·after·latest_run 모두 null")
        void noRunsGivesNulls() throws Exception {
            mvc.perform(get("/notices/{id}/runs/latest", emptyNoticeId))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.before").value(nullValue()))
                    .andExpect(jsonPath("$.after").value(nullValue()))
                    .andExpect(jsonPath("$.latest_run").value(nullValue()));
        }

        @Test
        @DisplayName("없는 공고는 404")
        void unknownNoticeIs404() throws Exception {
            mvc.perform(get("/notices/{id}/runs/latest", Long.MAX_VALUE))
                    .andExpect(status().isNotFound())
                    .andExpect(jsonPath("$.code").value("NOT_FOUND"));
        }
    }

    // ------------------------------------------------------------
    @Nested
    @DisplayName("읽기 요청 (POST /runs)")
    class CreateRun {

        @Test
        @DisplayName("새 요청은 201, 같은 버전 재요청은 200으로 같은 실행")
        void newRequestIs201AndRepeatReturnsSameRun() throws Exception {
            String body = runRequest(oldVersionId);

            String first = mvc.perform(post("/runs").contentType(MediaType.APPLICATION_JSON).content(body))
                    .andExpect(status().isCreated())
                    .andExpect(jsonPath("$.status").value("queued"))
                    .andExpect(jsonPath("$.already_requested").value(false))
                    .andReturn().getResponse().getContentAsString();
            long runId = Long.parseLong(first.replaceAll(".*\"extraction_run_id\":(\\d+).*", "$1"));

            mvc.perform(post("/runs").contentType(MediaType.APPLICATION_JSON).content(body))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.extraction_run_id").value(runId))
                    .andExpect(jsonPath("$.already_requested").value(true));

            Integer queued = jdbc.sql("SELECT count(*) FROM extraction_runs WHERE notice_version_id = :v AND status = 'queued'")
                    .param("v", oldVersionId).query(Integer.class).single();
            assertThat(queued).isEqualTo(1);
        }

        @Test
        @DisplayName("잘못된 요청은 400, 오류의 칸 이름은 API 이름(snake_case)")
        void invalidRequestIs400WithApiFieldNames() throws Exception {
            mvc.perform(post("/runs").contentType(MediaType.APPLICATION_JSON).content("{\"task_id\": \"other\"}"))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("VALIDATION_FAILED"))
                    .andExpect(jsonPath("$.details", hasItem("notice_version_id: 필수입니다")))
                    .andExpect(jsonPath("$.details", hasItem("task_id: 지금은 notice_reading만 지원합니다")));
        }

        @Test
        @DisplayName("없는 공고 버전은 404")
        void unknownVersionIs404() throws Exception {
            mvc.perform(post("/runs").contentType(MediaType.APPLICATION_JSON).content(runRequest(Long.MAX_VALUE)))
                    .andExpect(status().isNotFound());
        }
    }

    // ------------------------------------------------------------
    @Nested
    @DisplayName("조건 검토 (POST /reviews)")
    class CreateReview {

        @Test
        @DisplayName("틀림을 저장하면 상태만 바뀌고 AI의 값은 그대로")
        void wrongChangesOnlyStatus() throws Exception {
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "wrong", "result_status": "rejected",
                             "error_type": "DEADLINE_TIME_MISMATCH", "correct_value": "2026-11-28 18:00",
                             "reason": "마감 시각을 23:59로 잘못 읽음"}""".formatted(periodConditionId)))
                    .andExpect(status().isCreated())
                    .andExpect(jsonPath("$.review_id").isNumber())
                    .andExpect(jsonPath("$.condition_status").value("rejected"));

            assertThat(conditionColumn(periodConditionId, "status")).isEqualTo("rejected");
            assertThat(conditionColumn(periodConditionId, "value::text")).contains("23:59");     // AI 값은 그대로
            assertThat(conditionColumn(periodConditionId, "review_reason")).isNull();            // AI가 남긴 이유 없음 → 그대로
            String saved = jdbc.sql("SELECT correct_value::text FROM condition_reviews WHERE extraction_condition_id = :c")
                    .param("c", periodConditionId).query(String.class).single();
            assertThat(saved).isEqualTo("\"2026-11-28 18:00\"");                                // 문장도 JSON으로 저장
        }

        @Test
        @DisplayName("맞음을 저장해도 AI의 확인 필요 이유는 보존")
        void correctKeepsAiReviewReason() throws Exception {
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "correct", "result_status": "verified"}"""
                            .formatted(ageConditionId)))
                    .andExpect(status().isCreated())
                    .andExpect(jsonPath("$.condition_status").value("verified"));

            assertThat(conditionColumn(ageConditionId, "status")).isEqualTo("verified");
            assertThat(conditionColumn(ageConditionId, "review_reason")).isEqualTo("원문에 기준일 표현 없음");
        }

        @Test
        @DisplayName("확인 필요인데 AI 이유가 없으면 검토 이유로 채운다")
        void needsReviewFillsReasonWhenAiHasNone() throws Exception {
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "wrong", "result_status": "needs_review",
                             "error_type": "DEADLINE_TIME_MISMATCH", "correct_evidence_attachment_id": %d,
                             "correct_evidence_page": 1, "correct_value": {"end": "2026-11-28 18:00"},
                             "reason": "시각 확인 필요"}""".formatted(periodConditionId, attachmentId)))
                    .andExpect(status().isCreated());

            assertThat(conditionColumn(periodConditionId, "status")).isEqualTo("needs_review");
            assertThat(conditionColumn(periodConditionId, "review_reason")).isEqualTo("시각 확인 필요");
        }

        @Test
        @DisplayName("칸끼리 맞지 않으면 400, 조건은 그대로")
        void inconsistentFieldsAre400() throws Exception {
            // 틀림인데 오류 유형·이유 없음
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "wrong", "result_status": "rejected"}"""
                            .formatted(periodConditionId)))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
            // 맞음인데 오류 유형 있음
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "correct", "result_status": "verified",
                             "error_type": "X"}""".formatted(periodConditionId)))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
            // 첨부 없이 쪽 번호
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "wrong", "result_status": "rejected",
                             "error_type": "X", "reason": "r", "correct_evidence_page": 2}""".formatted(periodConditionId)))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));

            assertThat(conditionColumn(periodConditionId, "status")).isEqualTo("candidate");    // 아무것도 안 바뀜
        }

        @Test
        @DisplayName("다른 공고 버전의 첨부를 근거로 넣으면 400")
        void attachmentOfOtherVersionIs400() throws Exception {
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "wrong", "result_status": "rejected",
                             "error_type": "X", "reason": "r", "correct_evidence_attachment_id": %d}"""
                            .formatted(periodConditionId, otherAttachmentId)))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
        }

        @Test
        @DisplayName("값 형식이 틀리면 400, 없는 조건은 404")
        void invalidValueIs400AndUnknownConditionIs404() throws Exception {
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "right", "result_status": "verified"}"""
                            .formatted(periodConditionId)))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.code").value("VALIDATION_FAILED"));
            mvc.perform(post("/reviews").contentType(MediaType.APPLICATION_JSON).content("""
                            {"extraction_condition_id": %d, "verdict": "correct", "result_status": "verified"}"""
                            .formatted(Long.MAX_VALUE)))
                    .andExpect(status().isNotFound());
        }
    }

    // ------------------------------------------------------------
    // 도우미

    private long id(String insertReturningId) {
        return jdbc.sql(insertReturningId).query(Long.class).single();
    }

    private static String version(long noticeId, int versionNo) {
        return """
                INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, content_hash)
                VALUES (%d, %d, '테스트 공고', '<p>본문</p>', '본문', 'test-hash-%d-%d') RETURNING id"""
                .formatted(noticeId, versionNo, noticeId, versionNo);
    }

    private static String attachment(long versionId) {
        return """
                INSERT INTO notice_attachments (notice_version_id, kind, original_name, file_ext, source_url, download_status)
                VALUES (%d, 'file', '첨부.pdf', 'pdf', 'https://test.invalid/file-%d.pdf', 'pending') RETURNING id"""
                .formatted(versionId, versionId);
    }

    private static String runRequest(long versionId) {
        return "{\"task_id\": \"notice_reading\", \"notice_version_id\": %d}".formatted(versionId);
    }

    private String conditionColumn(long conditionId, String column) {
        return jdbc.sql("SELECT " + column + " FROM extraction_conditions WHERE id = :id")
                .param("id", conditionId).query(String.class).list().getFirst();   // single()은 null 값을 허용하지 않음
    }
}
