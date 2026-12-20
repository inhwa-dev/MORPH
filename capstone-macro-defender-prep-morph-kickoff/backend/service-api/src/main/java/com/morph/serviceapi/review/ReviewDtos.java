package com.morph.serviceapi.review;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

import java.time.OffsetDateTime;

/**
 * POST /reviews 로 주고받는 데이터 모양.
 * 칸 이름은 DB condition_reviews 칸과 같다 (프론트 화면이 이미 이 이름으로 보낸다: frontend/README.md "POST /reviews").
 */
public final class ReviewDtos {

    private ReviewDtos() {
    }

    /**
     * 조건 검토 한 건.
     *  - 맞음: verdict=correct, result_status=verified, 나머지는 비움
     *  - 틀림: verdict=wrong, result_status=rejected(확신) 또는 needs_review(애매함), error_type·reason 필수
     * 칸 하나씩 보는 검사는 여기서, 칸끼리 맞는지 보는 검사는 ReviewService에서 한다. 최종 검사는 DB CHECK.
     */
    public record CreateRequest(
            @NotNull(message = "필수입니다") Long extractionConditionId,
            @NotBlank(message = "필수입니다")
            @Pattern(regexp = "correct|wrong", message = "correct 또는 wrong이어야 합니다")
            String verdict,
            @NotBlank(message = "필수입니다")
            @Pattern(regexp = "verified|rejected|needs_review", message = "verified, rejected, needs_review 중 하나여야 합니다")
            String resultStatus,
            @Pattern(regexp = "[A-Z][A-Z0-9_]*", message = "대문자·숫자·밑줄만 쓸 수 있습니다 (예: MISSING_BASE_DATE)")
            String errorType,
            // 올바른 값. 문장("월 20만 원")이든 객체({"min": 19})든 받아서 JSON 그대로 저장한다.
            // 조건 종류별 값 모양을 강제할지는 아직 합의 전이라 모양을 검사하지 않는다.
            Object correctValue,
            Long correctEvidenceAttachmentId,   // 비우면 본문이 근거
            @Min(value = 1, message = "1 이상이어야 합니다") Integer correctEvidencePage,
            String correctEvidenceQuote,
            String reason
    ) {
    }

    /** 저장 결과. condition_status = 이 검토로 바뀐 조건의 상태 */
    public record Response(
            Long reviewId,
            Long extractionConditionId,
            String conditionStatus,
            OffsetDateTime reviewedAt
    ) {
    }
}
