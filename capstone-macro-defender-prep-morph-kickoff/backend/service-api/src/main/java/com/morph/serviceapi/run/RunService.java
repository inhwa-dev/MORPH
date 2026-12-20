package com.morph.serviceapi.run;

import com.morph.serviceapi.common.NotFoundException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.stream.Stream;

/**
 * 읽기 실행: 요청 받기(POST /runs)와 결과 조회(GET /notices/{id}/runs/latest).
 *
 * 실행의 흐름 (DB를 작업 대기열로 쓴다)
 *   화면 → POST /runs → extraction_runs에 queued 한 줄 (여기까지가 이 API)
 *   → 실행기(backend/runner)가 queued 줄을 꺼내 running → 추출 AI 호출 → 조건 저장 → completed
 *   → 화면이 GET .../runs/latest로 결과를 다시 불러온다
 * API가 AI를 직접 부르지 않는 이유: LLM 호출은 수 초~수십 초가 걸려 그동안 화면이 멈추고,
 * AI 쪽이 꺼져 있어도 요청이 사라지지 않게 DB에 남겨 두기 위해서.
 *
 * 교정 전/후는 DB에 따로 적지 않고 여기서 나눈다 (V4·V5 설계):
 *   run_applied_memories에 기록이 없는 실행 = 교정 전, 있는 실행 = 교정 후.
 *   적용할 지침은 실행기가 실행을 시작할 때 고르고 기록한다.
 *
 * SQL을 직접 쓰는 이유는 ReviewService 주석 참고 (잠금, 여러 테이블을 묶은 조회).
 */
@Service
public class RunService {

    private final JdbcClient jdbc;

    public RunService(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    /** 결과: 새로 만든 실행이면 created=true */
    public record CreateResult(RunDtos.CreateResponse body, boolean created) {
    }

    @Transactional
    public CreateResult create(RunDtos.CreateRequest req) {
        Long versionId = req.noticeVersionId();

        boolean versionExists = jdbc.sql("SELECT EXISTS (SELECT 1 FROM notice_versions WHERE id = :id)")
                .param("id", versionId)
                .query(Boolean.class)
                .single();
        if (!versionExists) {
            throw new NotFoundException("공고 버전을 찾을 수 없습니다: notice_version_id=" + versionId);
        }

        // 같은 공고 버전에 대한 요청을 한 줄로 세운다 (트랜잭션이 끝나면 자동으로 풀림).
        // 이게 없으면 "다시 읽기"를 빠르게 두 번 눌렀을 때 둘 다 "대기 중인 실행 없음"을 보고 두 줄이 생길 수 있다.
        // 잠금 번호는 "extraction_run_request:{버전 id}"라는 이름의 해시라서, 다른 기능이 숫자로 잠가도 겹치지 않는다.
        // (해시가 우연히 겹쳐도 두 요청이 잠깐 순서대로 처리될 뿐 결과는 틀리지 않는다)
        jdbc.sql("SELECT pg_advisory_xact_lock(hashtextextended(:lockName, 0))")
                .param("lockName", "extraction_run_request:" + versionId)
                .query((rs, rowNum) -> 1)
                .single();

        // 이미 대기·실행 중이면 새로 만들지 않고 그 실행을 돌려준다 (중복 요청 방지)
        var existing = jdbc.sql("""
                        SELECT id, status, requested_at
                          FROM extraction_runs
                         WHERE notice_version_id = :versionId
                           AND status IN ('queued', 'running')
                         ORDER BY requested_at DESC, id DESC
                         LIMIT 1
                        """)
                .param("versionId", versionId)
                .query((rs, rowNum) -> new RunDtos.CreateResponse(
                        rs.getLong("id"), versionId, rs.getString("status"),
                        rs.getObject("requested_at", OffsetDateTime.class), true))
                .optional();
        if (existing.isPresent()) {
            return new CreateResult(existing.get(), false);
        }

        // 요청한 사람(requested_by_user_id)은 로그인이 생기면 채운다. 지금은 비워 둔다.
        RunDtos.CreateResponse created = jdbc.sql("""
                        INSERT INTO extraction_runs (notice_version_id)
                        VALUES (:versionId)
                        RETURNING id, status, requested_at
                        """)
                .param("versionId", versionId)
                .query((rs, rowNum) -> new RunDtos.CreateResponse(
                        rs.getLong("id"), versionId, rs.getString("status"),
                        rs.getObject("requested_at", OffsetDateTime.class), false))
                .single();
        return new CreateResult(created, true);
    }

    @Transactional(readOnly = true)
    public RunDtos.LatestResponse latest(Long noticeId) {
        Long versionId = jdbc.sql("""
                        SELECT id FROM notice_versions
                         WHERE notice_id = :noticeId
                         ORDER BY version_no DESC
                         LIMIT 1
                        """)
                .param("noticeId", noticeId)
                .query(Long.class)
                .optional()
                .orElseThrow(() -> new NotFoundException("공고를 찾을 수 없습니다: id=" + noticeId));

        // 교정 전·후·가장 최근 요청의 실행 번호를 한 번에 고른다.
        //  before: 교정 전 실행 중 끝난 것(completed·failed·stopped)을 먼저, 그다음 최근 순
        //          → "다시 읽기"를 눌러 새 실행이 대기 중이어도, 결과가 있는 이전 실행을 계속 보여 준다
        //  after : 교정 후 실행 중 가장 최근 것
        //  latest: 상태와 상관없이 가장 최근 요청
        // (requested_at이 같을 때를 대비해 id로 한 번 더 정렬)
        PickedRuns picked = jdbc.sql("""
                        WITH runs AS (
                          SELECT r.id, r.status, r.requested_at,
                                 EXISTS (SELECT 1 FROM run_applied_memories m WHERE m.extraction_run_id = r.id) AS corrected
                            FROM extraction_runs r
                           WHERE r.notice_version_id = :versionId
                        )
                        SELECT
                          (SELECT id FROM runs WHERE NOT corrected
                            ORDER BY status IN ('queued', 'running'), requested_at DESC, id DESC LIMIT 1) AS before_id,
                          (SELECT id FROM runs WHERE corrected
                            ORDER BY requested_at DESC, id DESC LIMIT 1) AS after_id,
                          (SELECT id FROM runs
                            ORDER BY requested_at DESC, id DESC LIMIT 1) AS latest_id
                        """)
                .param("versionId", versionId)
                .query((rs, rowNum) -> new PickedRuns(
                        rs.getObject("before_id", Long.class),
                        rs.getObject("after_id", Long.class),
                        rs.getObject("latest_id", Long.class)))
                .single();

        if (picked.latestId() == null) {
            return new RunDtos.LatestResponse(noticeId, versionId, null, null, null);   // 아직 읽은 적 없음
        }

        List<Long> ids = Stream.of(picked.beforeId(), picked.afterId(), picked.latestId())
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        Map<Long, RunDtos.Run> runs = loadRuns(ids, versionId);

        RunDtos.Run latest = runs.get(picked.latestId());
        return new RunDtos.LatestResponse(
                noticeId,
                versionId,
                picked.beforeId() == null ? null : runs.get(picked.beforeId()),
                picked.afterId() == null ? null : runs.get(picked.afterId()),
                new RunDtos.RunStatus(latest.extractionRunId(), latest.status(), latest.requestedAt()));
    }

    /** 실행 여러 개를 조건·적용 지침과 함께 불러온다. 쿼리 3번으로 끝낸다 (실행마다 따로 부르지 않음). */
    private Map<Long, RunDtos.Run> loadRuns(List<Long> ids, Long versionId) {
        // 적용한 교정 지침 번호
        Map<Long, List<Long>> appliedByRun = new LinkedHashMap<>();
        jdbc.sql("""
                        SELECT extraction_run_id, correction_memory_id
                          FROM run_applied_memories
                         WHERE extraction_run_id IN (:ids)
                         ORDER BY correction_memory_id
                        """)
                .param("ids", ids)
                .query((rs, rowNum) -> Map.entry(rs.getLong("extraction_run_id"), rs.getLong("correction_memory_id")))
                .list()
                .forEach(e -> appliedByRun.computeIfAbsent(e.getKey(), k -> new ArrayList<>()).add(e.getValue()));

        // 조건 (value는 jsonb를 글자로 꺼낸다)
        Map<Long, List<RunDtos.Condition>> conditionsByRun = new LinkedHashMap<>();
        jdbc.sql("""
                        SELECT id, extraction_run_id, type, label, value::text AS value, base_date,
                               evidence_attachment_id, evidence_page, evidence_quote, status, review_reason
                          FROM extraction_conditions
                         WHERE extraction_run_id IN (:ids)
                         ORDER BY id
                        """)
                .param("ids", ids)
                .query((rs, rowNum) -> {
                    Long attachmentId = rs.getObject("evidence_attachment_id", Long.class);
                    String documentId = attachmentId != null ? "att-" + attachmentId : "body-" + versionId;
                    RunDtos.Condition c = new RunDtos.Condition(
                            rs.getLong("id"),
                            rs.getString("type"),
                            rs.getString("label"),
                            rs.getString("value"),
                            rs.getString("base_date"),
                            new RunDtos.Evidence(documentId, rs.getObject("evidence_page", Integer.class), rs.getString("evidence_quote")),
                            rs.getString("status"),
                            rs.getString("review_reason"));
                    return Map.entry(rs.getLong("extraction_run_id"), c);
                })
                .list()
                .forEach(e -> conditionsByRun.computeIfAbsent(e.getKey(), k -> new ArrayList<>()).add(e.getValue()));

        // 실행
        Map<Long, RunDtos.Run> runs = new LinkedHashMap<>();
        jdbc.sql("""
                        SELECT id, status, summary, error_message, requested_at, started_at, finished_at
                          FROM extraction_runs
                         WHERE id IN (:ids)
                        """)
                .param("ids", ids)
                .query((rs, rowNum) -> {
                    long id = rs.getLong("id");
                    return new RunDtos.Run(
                            id,
                            rs.getString("status"),
                            rs.getString("summary"),
                            rs.getString("error_message"),
                            rs.getObject("requested_at", OffsetDateTime.class),
                            rs.getObject("started_at", OffsetDateTime.class),
                            rs.getObject("finished_at", OffsetDateTime.class),
                            appliedByRun.getOrDefault(id, List.of()),
                            conditionsByRun.getOrDefault(id, List.of()));
                })
                .list()
                .forEach(r -> runs.put(r.extractionRunId(), r));
        return runs;
    }

    private record PickedRuns(Long beforeId, Long afterId, Long latestId) {
    }
}
