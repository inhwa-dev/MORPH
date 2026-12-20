package com.morph.serviceapi.review;

import com.morph.serviceapi.common.BadRequestException;
import com.morph.serviceapi.common.NotFoundException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;

/**
 * 조건 검토 저장.
 *
 * 하는 일 (한 트랜잭션 = 중간에 실패하면 전부 취소)
 *  1. 칸끼리 맞는지 확인 (맞음인데 오류 유형이 있다 등)
 *  2. 검토할 조건을 찾고, 그 줄을 잠근다 (같은 조건을 동시에 두 명이 검토해도 순서대로 처리)
 *  3. 올바른 근거 첨부가 이 공고 버전의 첨부인지 확인 (DB 외래키는 "있는 첨부인지"만 본다)
 *  4. condition_reviews에 한 줄 추가 (검토 기록은 지우지 않고 계속 쌓는다)
 *  5. 조건의 status를 검토 결과로 바꾼다 (V4 주석: "검토가 저장되면 서비스 백엔드가 이 값을 바꾼다").
 *     값·근거·확인 필요 이유(review_reason)는 AI 결과라 바꾸지 않는다 → "AI가 의심한 게 맞았나"를 나중에 셀 수 있다.
 *
 * 왜 JPA 엔티티가 아니라 JdbcClient(SQL 직접 작성)인가:
 *  잠금(FOR UPDATE), 다른 테이블과 묶은 확인, jsonb 변환처럼 SQL로 쓰는 게 더 분명한 작업이라서.
 *  쓴 SQL을 psql에서 그대로 돌려 볼 수 있다는 장점도 있다. 단순 저장·조회는 기존처럼 JPA를 쓴다.
 *
 * 검토한 사람(reviewer_user_id)은 로그인이 생기면 서버가 채운다. 지금은 비워 둔다.
 */
@Service
public class ReviewService {

    private final JdbcClient jdbc;
    private final JsonMapper jsonMapper;

    public ReviewService(JdbcClient jdbc, JsonMapper jsonMapper) {
        this.jdbc = jdbc;
        this.jsonMapper = jsonMapper;
    }

    @Transactional
    public ReviewDtos.Response create(ReviewDtos.CreateRequest req) {
        checkConsistency(req);

        // 2. 조건 찾기 + 잠금. 조건이 속한 공고 버전도 같이 가져온다(3번 확인용).
        Long versionId = jdbc.sql("""
                        SELECT r.notice_version_id
                          FROM extraction_conditions c
                          JOIN extraction_runs r ON r.id = c.extraction_run_id
                         WHERE c.id = :conditionId
                           FOR UPDATE OF c
                        """)
                .param("conditionId", req.extractionConditionId())
                .query(Long.class)
                .optional()
                .orElseThrow(() -> new NotFoundException("추출 조건을 찾을 수 없습니다: id=" + req.extractionConditionId()));

        // 3. 올바른 근거 첨부가 같은 공고 버전의 것인지
        if (req.correctEvidenceAttachmentId() != null) {
            Long attachmentVersionId = jdbc.sql("SELECT notice_version_id FROM notice_attachments WHERE id = :id")
                    .param("id", req.correctEvidenceAttachmentId())
                    .query(Long.class)
                    .optional()
                    .orElse(null);
            if (!versionId.equals(attachmentVersionId)) {
                throw new BadRequestException("올바른 근거 첨부가 이 공고 버전의 첨부가 아닙니다",
                        List.of("correct_evidence_attachment_id: " + req.correctEvidenceAttachmentId()
                                + " (조건의 공고 버전: " + versionId + ")"));
            }
        }

        // 4. 검토 한 줄 추가. correct_value는 JSON 글자로 바꿔 jsonb로 넣는다(null이면 null).
        String correctValueJson = req.correctValue() == null ? null : jsonMapper.writeValueAsString(req.correctValue());
        SavedReview saved = jdbc.sql("""
                        INSERT INTO condition_reviews
                          (extraction_condition_id, verdict, result_status, error_type, correct_value,
                           correct_evidence_attachment_id, correct_evidence_page, correct_evidence_quote, reason)
                        VALUES
                          (:conditionId, :verdict, :resultStatus, :errorType, CAST(:correctValue AS jsonb),
                           :attachmentId, :page, :quote, :reason)
                        RETURNING id, reviewed_at
                        """)
                .param("conditionId", req.extractionConditionId())
                .param("verdict", req.verdict())
                .param("resultStatus", req.resultStatus())
                .param("errorType", req.errorType())
                .param("correctValue", correctValueJson)
                .param("attachmentId", req.correctEvidenceAttachmentId())
                .param("page", req.correctEvidencePage())
                .param("quote", req.correctEvidenceQuote())
                .param("reason", req.reason())
                .query((rs, rowNum) -> new SavedReview(rs.getLong("id"), rs.getObject("reviewed_at", OffsetDateTime.class)))
                .single();

        // 5. 조건 상태만 검토 결과로 바꾼다. 조건의 값·근거·확인 필요 이유는 AI 결과라 그대로 둔다(V4 원칙).
        //    사람의 판단 이유는 condition_reviews.reason에 남아 있다.
        //    예외: needs_review는 이유가 반드시 있어야 하므로(DB CHECK), AI가 남긴 이유가 없을 때만 검토 이유를 채운다.
        jdbc.sql("""
                        UPDATE extraction_conditions
                           SET status = :resultStatus,
                               review_reason = CASE WHEN :resultStatus = 'needs_review'
                                                    THEN COALESCE(review_reason, :reason)
                                                    ELSE review_reason END
                         WHERE id = :conditionId
                        """)
                .param("resultStatus", req.resultStatus())
                .param("reason", req.reason())
                .param("conditionId", req.extractionConditionId())
                .update();

        return new ReviewDtos.Response(saved.id(), req.extractionConditionId(), req.resultStatus(), saved.reviewedAt());
    }

    /** 칸끼리 맞는지. DB CHECK도 같은 규칙을 갖고 있지만, 여기서 먼저 걸러 이유를 알기 쉬운 문장으로 돌려준다. */
    private void checkConsistency(ReviewDtos.CreateRequest req) {
        List<String> problems = new ArrayList<>();
        boolean correct = "correct".equals(req.verdict());

        if (correct != "verified".equals(req.resultStatus())) {
            problems.add("result_status: 맞음(correct)이면 verified, 틀림(wrong)이면 rejected 또는 needs_review여야 합니다");
        }
        if (correct && req.errorType() != null) {
            problems.add("error_type: 맞음(correct)에는 오류 유형을 넣지 않습니다");
        }
        if (!correct && isBlank(req.errorType())) {
            problems.add("error_type: 틀림(wrong)이면 오류 유형이 필요합니다 (교정 지침을 만들 재료)");
        }
        if (!correct && isBlank(req.reason())) {
            problems.add("reason: 틀림(wrong)이면 판단 이유가 필요합니다");
        }
        if (req.correctEvidencePage() != null && req.correctEvidenceAttachmentId() == null) {
            problems.add("correct_evidence_page: 쪽 번호는 첨부에만 있습니다 (correct_evidence_attachment_id 필요)");
        }
        if (!problems.isEmpty()) {
            throw new BadRequestException("입력값이 서로 맞지 않습니다", problems);
        }
    }

    private static boolean isBlank(String s) {
        return s == null || s.isBlank();
    }

    private record SavedReview(long id, OffsetDateTime reviewedAt) {
    }
}
