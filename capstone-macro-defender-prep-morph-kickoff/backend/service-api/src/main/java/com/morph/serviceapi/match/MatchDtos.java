package com.morph.serviceapi.match;

import com.fasterxml.jackson.annotation.JsonValue;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import java.util.List;

/**
 * 공고 찾기 판정 API(POST /matches)의 데이터 모양.
 * 칸 이름은 프론트 화면이 정한 모양과 같다 (frontend/README.md "공고 찾기 판정").
 */
public final class MatchDtos {

    private MatchDtos() {
    }

    /** 사용자가 넣은 조건. 비워 둔 항목은 "확인 필요"로 나간다. */
    public record Request(
            @Min(value = 0, message = "0 이상이어야 합니다")
            @Max(value = 150, message = "150 이하여야 합니다")
            Integer age,                  // 만 나이
            @Valid Residence residence
    ) {
    }

    /** region = 시·도 (예: 서울특별시), district = 구·군·시 (예: 마포구, 없으면 null) */
    public record Residence(String region, String district) {
    }

    public record Response(List<Item> items) {
    }

    public record Item(
            Long noticeId,
            Long extractionRunId,         // 판정에 쓴 읽기 실행. 아직 읽지 않은 공고면 null
            Result overall,
            String deadline,              // "YYYY-MM-DD HH:MM" 또는 "YYYY-MM-DD". 모르거나 믿을 수 없는 값이면 null
            List<Check> checks            // 항상 나이, 거주지, 신청 기간 순서로 3개
    ) {
    }

    public record Check(
            String conditionType,         // age / residence / period
            Long extractionConditionId,   // 판정에 쓴 조건. 원문에서 못 찾았으면 null
            Result result,
            String reason                 // 화면에 그대로 보여 주는 문장
    ) {
    }

    public enum Result {
        MATCH("match"),                   // 일치
        NEEDS_CHECK("needs_check"),       // 확인 필요
        MISMATCH("mismatch");             // 불일치

        private final String code;

        Result(String code) {
            this.code = code;
        }

        @JsonValue
        public String code() {
            return code;
        }
    }
}
