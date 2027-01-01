package com.morph.serviceapi.match;

import com.morph.serviceapi.common.BadRequestException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 공고 찾기: 공고마다 저장된 조건을 사용자 조건과 비교한다. 규칙은 MatchRules에 있다.
 * AI를 부르지 않고 이미 저장된 결과만 쓴다. 그래서 몇 번을 조회해도 비용이 들지 않는다.
 * 사용자가 넣은 나이·거주지는 저장하지 않는다.
 */
@Service
public class MatchService {

    private static final ZoneId KST = ZoneId.of("Asia/Seoul");   // 공고의 날짜·시각은 한국 시간이다
    private static final int MAX_NOTICES = 200;                  // GET /notices의 최대 개수와 같다

    private final JdbcClient jdbc;
    private final JsonMapper json;

    public MatchService(JdbcClient jdbc, JsonMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    private static final class NoticeConditions {
        private final Long runId;
        private final List<MatchRules.Condition> conditions = new ArrayList<>();

        private NoticeConditions(Long runId) {
            this.runId = runId;
        }
    }

    private record Evaluated(Long noticeId, Long runId, MatchRules.Outcome outcome) {
    }

    @Transactional(readOnly = true)
    public MatchDtos.Response match(MatchDtos.Request req) {
        MatchRules.Profile profile = toProfile(req);
        LocalDateTime now = LocalDateTime.now(KST);

        List<Evaluated> evaluated = new ArrayList<>();
        load().forEach((noticeId, n) -> evaluated.add(new Evaluated(noticeId, n.runId,
                n.runId == null ? MatchRules.notReadYet() : MatchRules.evaluate(n.conditions, profile, now))));

        // 마감된 공고는 맨 뒤 → 일치, 확인 필요, 불일치 순 → 마감이 가까운 순 (모르면 뒤)
        evaluated.sort(Comparator
                .comparing((Evaluated e) -> e.outcome().endsAt() != null && e.outcome().endsAt().isBefore(now))
                .thenComparing(e -> e.outcome().overall())
                .thenComparing(e -> e.outcome().endsAt(), Comparator.nullsLast(Comparator.naturalOrder())));

        return new MatchDtos.Response(evaluated.stream()
                .map(e -> new MatchDtos.Item(e.noticeId(), e.runId(), e.outcome().overall(),
                        e.outcome().deadline(), e.outcome().checks()))
                .toList());
    }

    private static MatchRules.Profile toProfile(MatchDtos.Request req) {
        String region = req.residence() == null ? null : blankToNull(req.residence().region());
        String district = req.residence() == null ? null : blankToNull(req.residence().district());
        if (region == null) {
            return new MatchRules.Profile(req.age(), null, null);
        }
        String official = Regions.official(region)
                .orElseThrow(() -> new BadRequestException("residence.region은 시·도 이름이어야 합니다: " + region, List.of()));
        return new MatchRules.Profile(req.age(), official, district);
    }

    private static String blankToNull(String s) {
        return s == null || s.isBlank() ? null : s.strip();
    }

    /**
     * 공고마다 최신 버전의 읽기 결과 하나와 그 조건을 쿼리 한 번으로 읽는다.
     * 결과는 끝난 실행만 쓰고, 화면과 같이 교정 후 실행을 먼저, 그다음 최근 실행을 고른다.
     */
    private Map<Long, NoticeConditions> load() {
        Map<Long, NoticeConditions> byNotice = new LinkedHashMap<>();
        jdbc.sql("""
                        WITH latest AS (
                          SELECT DISTINCT ON (v.notice_id) v.notice_id, v.id AS version_id, n.first_seen_at
                            FROM notice_versions v
                            JOIN notices n ON n.id = v.notice_id
                           ORDER BY v.notice_id, v.version_no DESC
                        ), picked AS (
                          SELECT * FROM latest ORDER BY first_seen_at DESC, notice_id DESC LIMIT :maxNotices
                        ), run AS (
                          SELECT DISTINCT ON (r.notice_version_id) r.notice_version_id, r.id
                            FROM extraction_runs r
                            JOIN picked p ON p.version_id = r.notice_version_id
                           WHERE r.status = 'completed'
                           ORDER BY r.notice_version_id,
                                    EXISTS (SELECT 1 FROM run_applied_memories m WHERE m.extraction_run_id = r.id) DESC,
                                    r.requested_at DESC, r.id DESC
                        )
                        SELECT p.notice_id, run.id AS run_id,
                               c.id AS condition_id, c.type, c.value::text AS value, c.base_date, c.status, c.review_reason,
                               c.evidence_quote IS NOT NULL AS has_evidence
                          FROM picked p
                          LEFT JOIN run ON run.notice_version_id = p.version_id
                          LEFT JOIN extraction_conditions c
                                 ON c.extraction_run_id = run.id AND c.type IN ('age', 'residence', 'period')
                         ORDER BY p.first_seen_at DESC, p.notice_id DESC, c.id
                        """)
                .param("maxNotices", MAX_NOTICES)
                .query(rs -> {
                    Long runId = rs.getObject("run_id", Long.class);
                    NoticeConditions notice = byNotice.computeIfAbsent(rs.getLong("notice_id"), id -> new NoticeConditions(runId));
                    Long conditionId = rs.getObject("condition_id", Long.class);
                    if (conditionId != null) {
                        String value = rs.getString("value");
                        notice.conditions.add(new MatchRules.Condition(conditionId, rs.getString("type"),
                                value == null ? null : json.readTree(value),
                                rs.getString("base_date"), rs.getString("status"), rs.getString("review_reason"),
                                rs.getBoolean("has_evidence")));
                    }
                });
        return byNotice;
    }
}
