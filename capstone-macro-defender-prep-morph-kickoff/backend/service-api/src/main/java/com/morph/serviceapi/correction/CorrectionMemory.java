package com.morph.serviceapi.correction;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import org.hibernate.annotations.Generated;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.generator.EventType;
import org.hibernate.type.SqlTypes;

import java.time.OffsetDateTime;
import java.util.Map;

/**
 * 교정 지침 한 버전 = correction_memories 테이블 한 줄 (V5).
 *
 * 엔티티 = "DB 테이블 한 줄을 자바 객체 하나로 보는 것".
 * ddl-auto: validate 이므로 이 클래스가 테이블을 만들지 않는다.
 * 앱이 켜질 때 Hibernate가 "칼럼 이름·타입이 실제 테이블과 맞는지"만 검사한다.
 *
 * 매핑 규칙 (V5와 맞추기 위한 것)
 *  - TEXT 칼럼: columnDefinition = "text"
 *    (안 쓰면 Hibernate가 varchar(255)를 기대해서 validate에서 막힐 수 있다)
 *  - JSONB 칼럼: @JdbcTypeCode(SqlTypes.JSON) + Map
 *    (JSON 객체를 자바 Map으로 주고받는다. DB의 CHECK가 "객체인지"를 다시 검사한다)
 *  - TIMESTAMPTZ 칼럼: OffsetDateTime (시간대 정보까지 담는 자바 타입)
 *  - created_at / updated_at: DB가 채운다(기본값·트리거).
 *    @Generated = "저장 후 DB가 만든 값을 다시 읽어 와라"
 */
@Entity
@Table(name = "correction_memories")
public class CorrectionMemory {

    // GENERATED ALWAYS AS IDENTITY: 번호는 DB가 매긴다. 자바는 비워서 보낸다.
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "memory_key", nullable = false, columnDefinition = "text")
    private String memoryKey;

    @Column(name = "version", nullable = false)
    private Integer version;

    // 상태값은 소문자 (candidate / verified / needs_review / rejected / retired) — DB CHECK가 최종 검사
    @Column(name = "status", nullable = false, columnDefinition = "text")
    private String status;

    // 오류 코드는 대문자 (예: DEADLINE_TIME_MISMATCH) — DB CHECK가 최종 검사
    @Column(name = "error_type", nullable = false, columnDefinition = "text")
    private String errorType;

    @Column(name = "field", columnDefinition = "text")
    private String field;

    @Column(name = "applies_when", columnDefinition = "text")
    private String appliesWhen;

    @Column(name = "instruction", nullable = false, columnDefinition = "text")
    private String instruction;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "scope", nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> scope;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "validation", columnDefinition = "jsonb")
    private Map<String, Object> validation;

    // 다른 테이블을 가리키는 번호. 지금은 객체 연결(@ManyToOne) 없이 번호만 다룬다.
    // 없는 번호를 넣으면 DB 외래키가 막는다 → 예외 처리기에서 400으로 바꾼다.
    @Column(name = "source_review_id")
    private Long sourceReviewId;

    @Column(name = "ai_call_id")
    private Long aiCallId;

    @Generated(event = EventType.INSERT)
    @Column(name = "created_at", insertable = false, updatable = false)
    private OffsetDateTime createdAt;

    @Generated(event = {EventType.INSERT, EventType.UPDATE})
    @Column(name = "updated_at", insertable = false, updatable = false)
    private OffsetDateTime updatedAt;

    // JPA가 DB에서 읽어 올 때 쓰는 빈 생성자. 외부에서는 못 쓰게 protected.
    protected CorrectionMemory() {
    }

    public CorrectionMemory(String memoryKey, Integer version, String status, String errorType,
                            String field, String appliesWhen, String instruction,
                            Map<String, Object> scope, Map<String, Object> validation,
                            Long sourceReviewId, Long aiCallId) {
        this.memoryKey = memoryKey;
        this.version = version;
        this.status = status;
        this.errorType = errorType;
        this.field = field;
        this.appliesWhen = appliesWhen;
        this.instruction = instruction;
        this.scope = scope;
        this.validation = validation;
        this.sourceReviewId = sourceReviewId;
        this.aiCallId = aiCallId;
    }

    public Long getId() { return id; }
    public String getMemoryKey() { return memoryKey; }
    public Integer getVersion() { return version; }
    public String getStatus() { return status; }
    public String getErrorType() { return errorType; }
    public String getField() { return field; }
    public String getAppliesWhen() { return appliesWhen; }
    public String getInstruction() { return instruction; }
    public Map<String, Object> getScope() { return scope; }
    public Map<String, Object> getValidation() { return validation; }
    public Long getSourceReviewId() { return sourceReviewId; }
    public Long getAiCallId() { return aiCallId; }
    public OffsetDateTime getCreatedAt() { return createdAt; }
    public OffsetDateTime getUpdatedAt() { return updatedAt; }
}
