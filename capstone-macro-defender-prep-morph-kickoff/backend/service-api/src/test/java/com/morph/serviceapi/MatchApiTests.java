package com.morph.serviceapi;

import org.junit.jupiter.api.BeforeEach;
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

import java.time.LocalDate;
import java.time.ZoneId;

import static org.hamcrest.Matchers.contains;
import static org.hamcrest.Matchers.hasItem;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 공고 찾기(POST /matches) API 테스트. DB에서 어떤 실행을 고르는지와 응답 모양을 확인한다.
 * 비교 규칙의 자세한 경우는 MatchRulesTests에 있다.
 */
@SpringBootTest
@AutoConfigureMockMvc
@Transactional
class MatchApiTests {

    private static final String DEADLINE = LocalDate.now(ZoneId.of("Asia/Seoul")).plusDays(10) + " 18:00";
    private static final String ME = """
            {"age": 27, "residence": {"region": "서울특별시", "district": "마포구"}}""";

    @Autowired
    MockMvc mvc;

    @Autowired
    JdbcClient jdbc;

    long sourceId;
    long noticeId;
    long oldVersionId;
    long versionId;

    @BeforeEach
    void setUp() {
        sourceId = id("""
                INSERT INTO sources (organization_name, board_name, list_url)
                VALUES ('테스트 기관', '테스트 게시판', 'https://test.invalid/match') RETURNING id""");
        noticeId = notice("match-1");
        oldVersionId = version(noticeId, 1);
        versionId = version(noticeId, 2);
    }

    @Test
    @DisplayName("세 조건이 모두 맞으면 일치, 조건 번호·이유·마감일을 함께 준다")
    void allMatch() throws Exception {
        long runId = run(versionId, "completed", 1);
        long ageId = condition(runId, "age", "{\"min\": 19, \"max\": 39}");
        condition(runId, "residence", "{\"region\": \"서울특별시\", \"districts\": null}");
        condition(runId, "period", "{\"end\": \"%s\"}".formatted(DEADLINE));
        condition(runId, "benefit", "{\"monthly\": 200000}");      // 비교하지 않는 조건은 나오지 않는다

        match(ME)
                .andExpect(status().isOk())
                .andExpect(jsonPath(item("overall")).value("match"))
                .andExpect(jsonPath(item("extraction_run_id")).value((int) runId))
                .andExpect(jsonPath(item("deadline")).value(DEADLINE))
                .andExpect(jsonPath(item("checks[*].condition_type")).value(contains("age", "residence", "period")))
                .andExpect(jsonPath(item("checks[0].extraction_condition_id")).value((int) ageId))
                .andExpect(jsonPath(item("checks[0].reason")).value("만 19~39세 대상이에요 (입력 만 27세)"))
                .andExpect(jsonPath(item("checks[2].reason")).value(hasItem(org.hamcrest.Matchers.containsString("(D-10)"))));
    }

    @Test
    @DisplayName("찾지 못한 조건은 확인 필요로 나오고 조건 번호는 null")
    void missingConditionNeedsCheck() throws Exception {
        long runId = run(versionId, "completed", 1);
        condition(runId, "period", "{\"end\": \"%s\"}".formatted(DEADLINE));

        match(ME)
                .andExpect(jsonPath(item("overall")).value("needs_check"))
                .andExpect(jsonPath(item("checks[*].result")).value(contains("needs_check", "needs_check", "match")))
                .andExpect(jsonPath(item("checks[0].extraction_condition_id")).value(contains((Object) null)));
    }

    @Test
    @DisplayName("교정 후 실행을 먼저 쓰고, 끝나지 않은 실행과 옛 버전의 결과는 쓰지 않는다")
    void picksTheRightRun() throws Exception {
        long oldRun = run(oldVersionId, "completed", 0);
        condition(oldRun, "age", "{\"min\": 60}");
        long corrected = run(versionId, "completed", 3);
        condition(corrected, "age", "{\"min\": 19, \"max\": 39}");
        long memoryId = id("""
                INSERT INTO correction_memories (memory_key, version, status, error_type, instruction, validation)
                VALUES ('test-match', 1, 'verified', 'DEADLINE_TIME_MISMATCH', '테스트', '{"test": true}') RETURNING id""");
        jdbc.sql("INSERT INTO run_applied_memories (extraction_run_id, correction_memory_id) VALUES (:r, :m)")
                .param("r", corrected).param("m", memoryId).update();
        long plain = run(versionId, "completed", 2);
        condition(plain, "age", "{\"min\": 60}");
        id("INSERT INTO extraction_runs (notice_version_id) VALUES (%d) RETURNING id".formatted(versionId));   // 대기 중

        match(ME)
                .andExpect(jsonPath(item("extraction_run_id")).value((int) corrected))
                .andExpect(jsonPath(item("checks[0].result")).value("match"));
    }

    @Test
    @DisplayName("아직 읽지 않은 공고도 빠지지 않고 확인 필요로 나온다")
    void unreadNoticeIsListed() throws Exception {
        match(ME)
                .andExpect(jsonPath(item("overall")).value("needs_check"))
                .andExpect(jsonPath(item("extraction_run_id")).value(contains((Object) null)))
                .andExpect(jsonPath(item("checks[0].reason")).value("아직 AI가 이 공고를 읽지 않았어요"));
    }

    @Test
    @DisplayName("아무것도 넣지 않아도 오류 없이 확인 필요로 답한다 (화면이 빈 칸을 \"\"로 보냄)")
    void emptyProfile() throws Exception {
        long runId = run(versionId, "completed", 1);
        condition(runId, "age", "{\"min\": 19, \"max\": 39}");

        for (String body : new String[]{"{}", "{\"age\": null, \"residence\": {\"region\": \"\", \"district\": null}}"}) {
            match(body)
                    .andExpect(status().isOk())
                    .andExpect(jsonPath(item("checks[0].reason")).value("나이를 입력하면 확인할 수 있어요"));
        }
    }

    @Test
    @DisplayName("범위를 벗어난 나이와 모르는 시·도는 400")
    void invalidInput() throws Exception {
        match("{\"age\": -1}").andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_FAILED"));
        match("{\"age\": \"스물\"}").andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_JSON"));
        match("{\"age\": 27, \"residence\": {\"region\": \"달나라\"}}").andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
    }

    // ---------------- 도우미 ----------------

    private ResultActions match(String body) throws Exception {
        return mvc.perform(post("/matches").contentType(MediaType.APPLICATION_JSON).content(body));
    }

    /** DB에 다른 공고가 있어도 상관없게 이 테스트의 공고만 고른다. */
    private String item(String path) {
        return "$.items[?(@.notice_id == %d)].%s".formatted(noticeId, path);
    }

    private long id(String insertReturningId) {
        return jdbc.sql(insertReturningId).query(Long.class).single();
    }

    private long notice(String no) {
        return id("""
                INSERT INTO notices (source_id, original_no, detail_url)
                VALUES (%d, '%s', 'https://test.invalid/match/%s') RETURNING id""".formatted(sourceId, no, no));
    }

    private long version(long noticeId, int no) {
        return id("""
                INSERT INTO notice_versions (notice_id, version_no, title, body_html, body_text, content_hash)
                VALUES (%d, %d, '테스트 공고', '<p>본문</p>', '본문', 'match-%d-%d') RETURNING id"""
                .formatted(noticeId, no, noticeId, no));
    }

    private long run(long versionId, String status, int hoursAgo) {
        return id("""
                INSERT INTO extraction_runs (notice_version_id, status, requested_at, started_at, finished_at)
                VALUES (%1$d, '%2$s', now() - interval '%3$d hours', now() - interval '%3$d hours', now() - interval '%3$d hours')
                RETURNING id""".formatted(versionId, status, hoursAgo));
    }

    private long condition(long runId, String type, String value) {
        return id("""
                INSERT INTO extraction_conditions (extraction_run_id, type, label, value, evidence_quote, status)
                VALUES (%d, '%s', '%s', '%s', '근거', 'candidate') RETURNING id""".formatted(runId, type, type, value));
    }
}
