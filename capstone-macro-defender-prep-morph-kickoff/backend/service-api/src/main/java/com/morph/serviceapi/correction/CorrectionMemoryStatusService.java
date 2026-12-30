package com.morph.serviceapi.correction;

import com.morph.serviceapi.common.BadRequestException;
import com.morph.serviceapi.common.ConflictException;
import com.morph.serviceapi.common.NotFoundException;
import jakarta.persistence.EntityManager;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 교정 지침의 상태 변경 (후보 → 검증됨 / 거절 / 확인 필요).
 *
 * 하는 일 (한 트랜잭션 = 중간에 실패하면 전부 취소)
 *  1. 같은 지침(memory_key)의 모든 버전을 잠근다
 *  2. 지금 상태에서 바꿀 수 있는지, 검증 결과가 있는지 확인
 *  3. 검증됨으로 바꿀 때 이미 쓰는 버전이 있으면 먼저 폐기(retired)
 *  4. 상태(와 검증 결과)를 바꾼다
 *  5. change_history에 이유와 검증 결과를 남긴다
 *
 * 왜 한 트랜잭션인가: 예전 버전만 폐기되고 멈추면 쓸 지침이 하나도 없게 된다.
 * 왜 폐기를 먼저 하나: DB가 지침마다 verified를 하나만 허용한다(uq_correction_memories_one_verified).
 * 왜 모든 버전을 잠그나: 바꿀 줄만 잠그면 v2와 v3을 동시에 검증됨으로 바꾸는 요청이 서로를 못 보고 부딪힌다.
 */
@Service
public class CorrectionMemoryStatusService {

    // 판정이 끝나지 않은 상태. 여기서만 바꿀 수 있다.
    // 거절·폐기된 지침을 되살리려면 새 버전을 만든다 (무엇을 근거로 켰는지가 버전마다 남도록).
    private static final Set<String> CHANGEABLE = Set.of("candidate", "needs_review");

    private final JdbcClient jdbc;
    private final JsonMapper jsonMapper;
    private final CorrectionMemoryRepository repository;
    private final EntityManager entityManager;

    public CorrectionMemoryStatusService(JdbcClient jdbc, JsonMapper jsonMapper,
                                         CorrectionMemoryRepository repository, EntityManager entityManager) {
        this.jdbc = jdbc;
        this.jsonMapper = jsonMapper;
        this.repository = repository;
        this.entityManager = entityManager;
    }

    @Transactional
    public CorrectionMemoryDtos.StatusChangeResponse changeStatus(Long id, CorrectionMemoryDtos.StatusChangeRequest req) {
        String newStatus = req.status();
        boolean activating = "verified".equals(newStatus);

        // 검증을 통과했다는 결과가 있어야 켤 수 있다
        if (activating && (req.validation() == null || !Boolean.TRUE.equals(req.validation().get("regression_passed")))) {
            throw new BadRequestException("검증을 통과한 지침만 verified로 바꿀 수 있습니다",
                    List.of("validation.regression_passed: true여야 합니다"));
        }

        // 1. 같은 지침의 모든 버전을 잠그고 읽는다
        List<VersionRow> versions = jdbc.sql("""
                        SELECT id, version, status
                          FROM correction_memories
                         WHERE memory_key = (SELECT memory_key FROM correction_memories WHERE id = :id)
                         ORDER BY id
                           FOR UPDATE
                        """)
                .param("id", id)
                .query((rs, n) -> new VersionRow(rs.getLong("id"), rs.getInt("version"), rs.getString("status")))
                .list();
        VersionRow target = versions.stream().filter(v -> v.id() == id).findFirst()
                .orElseThrow(() -> new NotFoundException("교정 지침을 찾을 수 없습니다: id=" + id));

        // 2. 지금 상태에서 바꿀 수 있는지
        if (!CHANGEABLE.contains(target.status()) || target.status().equals(newStatus)) {
            throw new ConflictException("%s 상태의 지침은 %s(으)로 바꿀 수 없습니다: id=%d"
                    .formatted(target.status(), newStatus, id));
        }

        // 3. 지금 쓰는 버전이 있으면 먼저 폐기
        VersionRow active = versions.stream().filter(v -> "verified".equals(v.status())).findFirst().orElse(null);
        VersionRow retired = activating ? active : null;
        // 늦게 검증이 끝난 옛 버전이 더 새로운 버전을 밀어내지 않게 한다
        if (retired != null && retired.version() > target.version()) {
            throw new ConflictException("더 새로운 버전(v%d)을 이미 쓰고 있어 v%d을(를) verified로 바꿀 수 없습니다"
                    .formatted(retired.version(), target.version()));
        }
        if (retired != null) {
            jdbc.sql("UPDATE correction_memories SET status = 'retired' WHERE id = :id")
                    .param("id", retired.id())
                    .update();
        }

        // 4. 상태 변경. 검증 결과를 안 보냈으면 기존 값을 그대로 둔다
        String validationJson = req.validation() == null ? null : jsonMapper.writeValueAsString(req.validation());
        jdbc.sql("""
                        UPDATE correction_memories
                           SET status = :status,
                               validation = COALESCE(CAST(:validation AS jsonb), validation)
                         WHERE id = :id
                        """)
                .param("status", newStatus)
                .param("validation", validationJson)
                .param("id", id)
                .update();

        // 5. 이력. change_history는 "반영·거절·되돌림"만 기록하므로 needs_review는 남기지 않는다(아직 판정 전).
        Long historyId = "needs_review".equals(newStatus)
                ? null
                : saveHistory(target, newStatus, retired, validationJson, req.reason());

        // JDBC로 바꿨으므로 JPA가 들고 있을 수 있는 예전 값을 버리고 DB에서 다시 읽는다
        CorrectionMemory changed = repository.findById(id).orElseThrow();
        entityManager.refresh(changed);
        return new CorrectionMemoryDtos.StatusChangeResponse(
                CorrectionMemoryDtos.Response.from(changed), retired == null ? null : retired.id(), historyId);
    }

    /** 바꾸기 전·후를 남긴다. 로그인이 없어 누가 했는지 알 수 없으므로 actor_type은 system(자동 처리)이다. */
    private Long saveHistory(VersionRow target, String newStatus, VersionRow retired, String validationJson, String reason) {
        Map<String, Object> before = new LinkedHashMap<>();
        before.put("status", target.status());
        if (retired != null) {                               // 되돌릴 때 어느 버전을 다시 켜야 하는지
            before.put("active_memory_id", retired.id());
            before.put("active_version", retired.version());
        }
        return jdbc.sql("""
                        INSERT INTO change_history
                          (target_type, target_id, action, before_value, after_value, scope, reason, verification,
                           actor_type, ai_call_id)
                        SELECT 'correction_memory', m.id, :action, CAST(:before AS jsonb), CAST(:after AS jsonb),
                               m.scope, :reason, CAST(:verification AS jsonb), 'system', m.ai_call_id
                          FROM correction_memories m
                         WHERE m.id = :id
                        RETURNING id
                        """)
                .param("action", "verified".equals(newStatus) ? "applied" : "rejected")
                .param("before", jsonMapper.writeValueAsString(before))
                .param("after", jsonMapper.writeValueAsString(Map.of("status", newStatus)))
                .param("reason", reason)
                .param("verification", validationJson)
                .param("id", target.id())
                .query(Long.class)
                .single();
    }

    private record VersionRow(long id, int version, String status) {
    }
}
