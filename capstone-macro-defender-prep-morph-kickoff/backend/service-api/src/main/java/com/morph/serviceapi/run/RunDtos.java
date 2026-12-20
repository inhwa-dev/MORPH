package com.morph.serviceapi.run;

import com.fasterxml.jackson.annotation.JsonRawValue;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

import java.time.OffsetDateTime;
import java.util.List;

/**
 * 읽기 실행(AI가 공고 버전 하나를 한 번 읽는 것) API의 데이터 모양.
 * 칸 이름은 프론트 화면이 이미 쓰는 이름과 같다 (frontend/README.md "백엔드에 필요한 API").
 */
public final class RunDtos {

    private RunDtos() {
    }

    // ------------------------------------------------------------
    // POST /runs
    // ------------------------------------------------------------

    /** 읽기 요청. task_id는 지금 notice_reading(공고 읽기) 하나뿐이다. */
    public record CreateRequest(
            @NotBlank(message = "필수입니다")
            @Pattern(regexp = "notice_reading", message = "지금은 notice_reading만 지원합니다")
            String taskId,
            @NotNull(message = "필수입니다") Long noticeVersionId
    ) {
    }

    /**
     * 요청 결과.
     * already_requested=true 이면 같은 공고 버전이 이미 대기·실행 중이라 새로 만들지 않고 그 실행을 돌려준 것.
     */
    public record CreateResponse(
            Long extractionRunId,
            Long noticeVersionId,
            String status,
            OffsetDateTime requestedAt,
            boolean alreadyRequested
    ) {
    }

    // ------------------------------------------------------------
    // GET /notices/{noticeId}/runs/latest
    // ------------------------------------------------------------

    /**
     * 공고 최신 버전의 읽기 결과.
     *  before     = 교정 지침 없이 읽은 실행 중 가장 최근 것 (끝난 실행을 우선)
     *  after      = 교정 지침을 적용해 읽은 실행 중 가장 최근 것 (없으면 null)
     *  latest_run = 순서와 상관없이 가장 최근 요청 (대기·실행 중인 "다시 읽기"를 화면에 보여 주는 용도)
     * 실행이 하나도 없으면 셋 다 null.
     */
    public record LatestResponse(
            Long noticeId,
            Long noticeVersionId,
            Run before,
            Run after,
            RunStatus latestRun
    ) {
    }

    public record Run(
            Long extractionRunId,
            String status,               // queued / running / completed / failed / stopped (진행 단계만)
            String summary,
            String errorMessage,
            OffsetDateTime requestedAt,
            OffsetDateTime startedAt,
            OffsetDateTime finishedAt,
            List<Long> appliedMemoryIds,  // 이 실행에 적용한 교정 지침(correction_memories.id). 비어 있으면 교정 전
            List<Condition> conditions
    ) {
    }

    public record RunStatus(
            Long extractionRunId,
            String status,
            OffsetDateTime requestedAt
    ) {
    }

    public record Condition(
            Long conditionId,
            String type,
            String label,
            // DB의 jsonb를 글자로 꺼내 그대로 내보낸다 (값 모양이 조건 종류마다 달라서 자바 타입으로 정하지 않음)
            @JsonRawValue String value,
            String baseDate,
            Evidence evidence,
            String status,
            String reviewReason
    ) {
    }

    /** document_id 규칙은 GET /notices와 같다: 첨부면 att-{첨부 id}, 본문이면 body-{버전 id} */
    public record Evidence(
            String documentId,
            Integer page,
            String quote
    ) {
    }
}
