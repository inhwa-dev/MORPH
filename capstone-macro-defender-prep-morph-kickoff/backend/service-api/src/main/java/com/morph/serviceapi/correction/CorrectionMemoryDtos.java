package com.morph.serviceapi.correction;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

import java.time.OffsetDateTime;
import java.util.Map;

/**
 * DTO = API로 주고받는 데이터 모양.
 * 엔티티를 그대로 내보내지 않고 따로 두는 이유:
 *  - 요청에서 받으면 안 되는 칸(id, created_at)을 막는다
 *  - 테이블 구조가 바뀌어도 API 모양은 유지할 수 있다
 *
 * record = 값만 담는 불변 클래스(Java 16+). 생성자·getter가 자동으로 생긴다.
 * JSON 칸 이름은 snake_case(memory_key)로 자동 변환된다 (application.yaml의 property-naming-strategy).
 */
public final class CorrectionMemoryDtos {

    private CorrectionMemoryDtos() {
    }

    /**
     * 저장 요청. 어노테이션은 "DB까지 가기 전에 1차로 거르는 검사"다.
     * 최종 검사는 DB CHECK·외래키가 한다 (수집 프로그램 등 API를 안 거치는 쪽도 있으므로).
     */
    public record CreateRequest(
            @NotBlank(message = "필수입니다") String memoryKey,
            @NotNull(message = "필수입니다") @Min(value = 1, message = "1 이상이어야 합니다") Integer version,
            // 저장은 후보로만. 처음부터 verified로 넣으면 검증을 건너뛰고 이력도 남지 않는다.
            @Pattern(regexp = "candidate",
                    message = "저장할 때는 candidate만 쓸 수 있습니다 (상태 변경: PATCH /correction-memories/{id}/status)")
            String status,
            @NotBlank(message = "필수입니다")
            @Pattern(regexp = "[A-Z][A-Z0-9_]*", message = "대문자·숫자·밑줄만 쓸 수 있습니다 (예: DEADLINE_TIME_MISMATCH)")
            String errorType,
            String field,
            String appliesWhen,
            @NotBlank(message = "필수입니다") String instruction,
            Map<String, Object> scope,
            Map<String, Object> validation,
            Long sourceReviewId,
            Long aiCallId
    ) {
    }

    /**
     * 상태 변경 요청.
     *  - verified: validation.regression_passed = true 필수
     *  - rejected / needs_review: validation은 있으면 저장
     * 폐기(retired)는 직접 요청하지 않는다. 새 버전이 verified가 될 때 예전 버전이 자동으로 폐기된다.
     */
    public record StatusChangeRequest(
            @NotBlank(message = "필수입니다")
            @Pattern(regexp = "verified|rejected|needs_review", message = "verified, rejected, needs_review 중 하나여야 합니다")
            String status,
            Map<String, Object> validation,
            @NotBlank(message = "필수입니다") String reason
    ) {
    }

    /** 바뀐 지침, 이번에 폐기된 예전 버전(없으면 null), 이력 번호(needs_review면 null) */
    public record StatusChangeResponse(
            Response memory,
            Long retiredMemoryId,
            Long changeHistoryId
    ) {
    }

    public record Response(
            Long id,
            String memoryKey,
            Integer version,
            String status,
            String errorType,
            String field,
            String appliesWhen,
            String instruction,
            Map<String, Object> scope,
            Map<String, Object> validation,
            Long sourceReviewId,
            Long aiCallId,
            OffsetDateTime createdAt,
            OffsetDateTime updatedAt
    ) {
        static Response from(CorrectionMemory m) {
            return new Response(m.getId(), m.getMemoryKey(), m.getVersion(), m.getStatus(), m.getErrorType(),
                    m.getField(), m.getAppliesWhen(), m.getInstruction(), m.getScope(), m.getValidation(),
                    m.getSourceReviewId(), m.getAiCallId(), m.getCreatedAt(), m.getUpdatedAt());
        }
    }
}
