package com.morph.serviceapi;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.transaction.annotation.Transactional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 교정 지침 상태 변경(PATCH /correction-memories/{id}/status) 테스트.
 * 실행 방법과 규칙은 RunAndReviewApiTests와 같다(실제 PostgreSQL, 끝나면 rollback).
 */
@SpringBootTest
@AutoConfigureMockMvc
@Transactional
class CorrectionMemoryStatusApiTests {

    private static final String KEY = "test-status-change";
    private static final String PASSED = """
            {"status": "verified", "validation": {"checked_case_ids": ["C01"], "regression_passed": true}, "reason": "검증 통과"}""";

    @Autowired
    MockMvc mvc;

    @Autowired
    JdbcClient jdbc;

    @Test
    @DisplayName("후보를 검증됨으로 바꾸고 이력을 남긴다")
    void activatesCandidate() throws Exception {
        long id = memory(1, "candidate");

        change(id, PASSED)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.memory.status").value("verified"))
                .andExpect(jsonPath("$.memory.validation.regression_passed").value(true))
                .andExpect(jsonPath("$.retired_memory_id").value(nullValue()))
                .andExpect(jsonPath("$.change_history_id").isNumber());

        assertThat(history(id)).isEqualTo("applied/system/검증 통과/candidate>verified");
    }

    @Test
    @DisplayName("새 버전을 검증됨으로 바꾸면 쓰던 버전은 폐기된다")
    void retiresPreviousVersion() throws Exception {
        long v1 = memory(1, "verified");
        long v2 = memory(2, "candidate");

        change(v2, PASSED)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.retired_memory_id").value(v1));

        assertThat(statusOf(v1)).isEqualTo("retired");
        assertThat(statusOf(v2)).isEqualTo("verified");
        // 되돌릴 때 어느 버전을 켜야 하는지 이력에 남는다
        assertThat(jdbc.sql("SELECT (before_value->>'active_memory_id')::bigint FROM change_history WHERE target_type = 'correction_memory' AND target_id = :id")
                .param("id", v2).query(Long.class).single()).isEqualTo(v1);
    }

    @Test
    @DisplayName("옛 버전은 더 새로운 버전을 밀어낼 수 없다 → 409")
    void olderVersionCannotReplaceNewer() throws Exception {
        long v1 = memory(1, "candidate");
        long v2 = memory(2, "verified");

        change(v1, PASSED).andExpect(status().isConflict()).andExpect(jsonPath("$.code").value("CONFLICT"));

        assertThat(statusOf(v1)).isEqualTo("candidate");
        assertThat(statusOf(v2)).isEqualTo("verified");
    }

    @Test
    @DisplayName("거절하면 쓰던 버전은 그대로이고 거절 이력이 남는다")
    void rejectionKeepsActiveVersion() throws Exception {
        long v1 = memory(1, "verified");
        long v2 = memory(2, "candidate");

        change(v2, """
                {"status": "rejected", "validation": {"regression_passed": false}, "reason": "맞던 사례가 틀려짐"}""")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.memory.status").value("rejected"))
                .andExpect(jsonPath("$.retired_memory_id").value(nullValue()));

        assertThat(statusOf(v1)).isEqualTo("verified");
        assertThat(history(v2)).isEqualTo("rejected/system/맞던 사례가 틀려짐/candidate>rejected");
    }

    @Test
    @DisplayName("확인 필요로 바꿨다가 검증됨으로 바꿀 수 있다 (확인 필요는 이력 없음)")
    void needsReviewThenVerified() throws Exception {
        long id = memory(1, "candidate");

        change(id, """
                {"status": "needs_review", "reason": "사람 확인 필요"}""")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.memory.status").value("needs_review"))
                .andExpect(jsonPath("$.change_history_id").value(nullValue()));
        change(id, PASSED).andExpect(status().isOk());

        assertThat(history(id)).isEqualTo("applied/system/검증 통과/needs_review>verified");
    }

    @Test
    @DisplayName("검증 결과가 없거나 통과하지 못했으면 검증됨으로 바꿀 수 없다 → 400, 쓰던 버전도 그대로")
    void requiresPassedValidation() throws Exception {
        long v1 = memory(1, "verified");
        long v2 = memory(2, "candidate");

        for (String body : new String[]{
                "{\"status\": \"verified\", \"reason\": \"x\"}",
                "{\"status\": \"verified\", \"validation\": {}, \"reason\": \"x\"}",
                "{\"status\": \"verified\", \"validation\": {\"regression_passed\": false}, \"reason\": \"x\"}"}) {
            change(v2, body).andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
        }
        assertThat(statusOf(v1)).isEqualTo("verified");
        assertThat(statusOf(v2)).isEqualTo("candidate");
    }

    @Test
    @DisplayName("이미 판정이 끝난 지침은 바꿀 수 없다 → 409")
    void finishedStatusCannotChange() throws Exception {
        int version = 1;
        for (String finished : new String[]{"verified", "rejected", "retired"}) {
            change(memory(version++, finished), PASSED)
                    .andExpect(status().isConflict())
                    .andExpect(jsonPath("$.code").value("CONFLICT"));
        }
    }

    @Test
    @DisplayName("없는 지침 → 404, 이유 없음·직접 폐기 → 400")
    void rejectsBadRequests() throws Exception {
        change(999_999_999L, PASSED).andExpect(status().isNotFound());

        long id = memory(1, "candidate");
        change(id, "{\"status\": \"rejected\"}")
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("VALIDATION_FAILED"));
        change(id, "{\"status\": \"retired\", \"reason\": \"x\"}")
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("VALIDATION_FAILED"));
    }

    @Test
    @DisplayName("저장은 후보로만 된다. 처음부터 검증됨으로 저장 → 400")
    void createOnlyAsCandidate() throws Exception {
        String body = """
                {"memory_key": "test-status-create", "version": 1, "error_type": "DEADLINE_TIME_MISMATCH",
                 "instruction": "x", "validation": {"regression_passed": true}%s}""";

        mvc.perform(post("/correction-memories").contentType(MediaType.APPLICATION_JSON)
                        .content(body.formatted(", \"status\": \"verified\"")))
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("VALIDATION_FAILED"));
        mvc.perform(post("/correction-memories").contentType(MediaType.APPLICATION_JSON).content(body.formatted("")))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.status").value("candidate"));
    }

    // ------------------------------------------------------------
    private ResultActions change(long id, String body) throws Exception {
        return mvc.perform(patch("/correction-memories/{id}/status", id).contentType(MediaType.APPLICATION_JSON).content(body));
    }

    private long memory(int version, String status) {
        return jdbc.sql("""
                        INSERT INTO correction_memories (memory_key, version, status, error_type, instruction, validation)
                        VALUES (:key, :version, :status, 'DEADLINE_TIME_MISMATCH', '시각을 임의로 붙이지 않는다.',
                                CASE WHEN :status = 'verified' THEN '{"regression_passed": true}'::jsonb END)
                        RETURNING id""")
                .param("key", KEY).param("version", version).param("status", status)
                .query(Long.class).single();
    }

    private String statusOf(long id) {
        return jdbc.sql("SELECT status FROM correction_memories WHERE id = :id").param("id", id).query(String.class).single();
    }

    /** 이력 한 줄을 "action/주체/이유/전>후"로. 이력이 정확히 한 줄이 아니면 실패한다. */
    private String history(long id) {
        return jdbc.sql("""
                        SELECT action || '/' || actor_type || '/' || reason || '/'
                               || (before_value->>'status') || '>' || (after_value->>'status')
                          FROM change_history WHERE target_type = 'correction_memory' AND target_id = :id""")
                .param("id", id).query(String.class).single();
    }
}
