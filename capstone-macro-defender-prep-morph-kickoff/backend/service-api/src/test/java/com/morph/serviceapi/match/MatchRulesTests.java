package com.morph.serviceapi.match;

import com.morph.serviceapi.match.MatchDtos.Check;
import com.morph.serviceapi.match.MatchDtos.Result;
import com.morph.serviceapi.match.MatchRules.Condition;
import com.morph.serviceapi.match.MatchRules.Profile;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import tools.jackson.databind.json.JsonMapper;

import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

/** 비교 규칙 테스트. DB 없이 계산만 확인하고, "지금"은 2027-01-05 10:00으로 고정한다. */
class MatchRulesTests {

    private static final LocalDateTime NOW = LocalDateTime.of(2027, 1, 5, 10, 0);
    private static final JsonMapper JSON = new JsonMapper();

    // ---------------- 나이 ----------------

    @ParameterizedTest(name = "만 {0}세, 기준일 {1} → {2}")
    @CsvSource(nullValues = "-", value = {
            // 공고일 기준: 공고일에는 한 살 어렸을 수 있다
            "17, notice_date, mismatch",
            "18, notice_date, mismatch",
            "19, notice_date, needs_check",     // 공고일에 18세였을 수 있음
            "20, notice_date, match",
            "39, notice_date, match",
            "40, notice_date, needs_check",     // 공고일에 39세였을 수 있음
            "41, notice_date, mismatch",
            // 기준일을 모르면 상한도 확인이 필요하다
            "19, -, needs_check",
            "27, -, match",
            "39, -, needs_check",
            "40, -, needs_check",
            "41, -, mismatch",
            // 신청일 기준: 오늘 나이 그대로
            "19, apply_date, match",
            "39, apply_date, match",
            "40, apply_date, mismatch",
    })
    void ageBoundaries(int age, String baseDate, String expected) {
        Check check = only("age", age, null, null, new Condition(1, "age", json("{\"min\":19,\"max\":39}"), baseDate, "candidate", null, true));
        assertThat(check.result().code()).isEqualTo(expected);
    }

    @Test
    @DisplayName("한쪽만 있는 나이 조건: 만 19세 이상 / 만 39세 이하")
    void oneSidedAge() {
        assertThat(age(70, "{\"min\":19,\"max\":null}").result()).isEqualTo(Result.MATCH);
        assertThat(age(70, "{\"min\":19,\"max\":null}").reason()).contains("만 19세 이상");
        assertThat(age(10, "{\"max\":39}").result()).isEqualTo(Result.MATCH);
        assertThat(age(50, "{\"max\":39}").reason()).contains("만 39세 이하");
    }

    @Test
    @DisplayName("못 찾은 것은 확인 필요, 원문에 제한 없음이라고 적힌 것은 일치")
    void missingIsNotUnrestricted() {
        assertThat(only("age", 27, null, null).result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(age(27, "null").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(age(27, "{\"min\":null,\"max\":null}").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(age(27, "{\"unrestricted\":true}").result()).isEqualTo(Result.MATCH);
        assertThat(age(27, "{\"unrestricted\":false}").result()).isEqualTo(Result.NEEDS_CHECK);

        assertThat(only("residence", null, "서울특별시", null).result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(residence("서울특별시", null, "{\"region\":null,\"districts\":null}").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(residence("서울특별시", null, "{\"unrestricted\":true}").result()).isEqualTo(Result.MATCH);
        assertThat(residence("서울특별시", null, "{\"region\":\"전국\"}").result()).isEqualTo(Result.MATCH);
    }

    @Test
    @DisplayName("근거는 있는데 값이 없으면 못 찾은 것과 다르게 알려 준다")
    void ambiguousValue() {
        Check ambiguous = only("residence", null, "서울특별시", null,
                new Condition(1, "residence", null, null, "needs_review", "거주지 조건을 한 값으로 정하지 못함", true));
        Check missing = only("residence", null, "서울특별시", null,
                new Condition(1, "residence", null, null, "needs_review", "원문에서 거주지 조건을 찾지 못함", false));
        assertThat(ambiguous.reason()).contains("하나로 정하지 못했어요");
        assertThat(missing.reason()).contains("찾지 못했어요");
        assertThat(ambiguous.result()).isEqualTo(missing.result()).isEqualTo(Result.NEEDS_CHECK);
    }

    @Test
    @DisplayName("숫자가 아니거나 앞뒤가 바뀐 나이는 확인 필요")
    void brokenAge() {
        assertThat(age(27, "{\"min\":\"19세\"}").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(age(27, "{\"min\":39,\"max\":19}").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(age(27, "\"19~39\"").result()).isEqualTo(Result.NEEDS_CHECK);
    }

    @Test
    @DisplayName("틀림·확인 필요로 남은 값으로는 일치도 불일치도 내지 않는다")
    void untrustedValueNeverDecides() {
        for (int age : new int[]{27, 60}) {       // 범위 안, 범위 밖
            Check rejected = only("age", age, null, null,
                    new Condition(1, "age", json("{\"min\":19,\"max\":39}"), "notice_date", "rejected", null, true));
            assertThat(rejected.result()).isEqualTo(Result.NEEDS_CHECK);
            assertThat(rejected.reason()).contains("검토에서 틀린 값");

            Check unsure = only("age", age, null, null,
                    new Condition(1, "age", json("{\"min\":19,\"max\":39}"), "notice_date", "needs_review", "근거 문장이 원문에 없음", true));
            assertThat(unsure.result()).isEqualTo(Result.NEEDS_CHECK);
            assertThat(unsure.reason()).contains("근거 문장이 원문에 없음");
        }
    }

    @Test
    @DisplayName("같은 조건이 여러 개면 판정이 모두 같을 때만 그 판정을 쓴다")
    void severalConditionsOfSameType() {
        Condition youth = new Condition(1, "age", json("{\"min\":19,\"max\":39}"), "apply_date", "candidate", null, true);
        Condition senior = new Condition(2, "age", json("{\"min\":60}"), "apply_date", "candidate", null, true);
        Condition wrong = new Condition(3, "age", json("{\"min\":60}"), "apply_date", "rejected", null, true);

        assertThat(only("age", 27, null, null, youth, senior).result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(only("age", 50, null, null, youth, senior).result()).isEqualTo(Result.MISMATCH);
        assertThat(only("age", 27, null, null, wrong, youth).result()).isEqualTo(Result.MATCH);      // 틀린 값은 보지 않는다
        assertThat(only("age", 27, null, null, wrong, youth).extractionConditionId()).isEqualTo(1);
    }

    // ---------------- 거주지 ----------------

    @ParameterizedTest(name = "공고 {0} {1} / 사용자 {2} {3} → {4}")
    @CsvSource(nullValues = "-", value = {
            "서울특별시, -, 서울특별시, -, match",
            "서울, -, 서울특별시, 마포구, match",          // 이름을 줄여 써도 같은 곳
            "서울시, -, 서울특별시, -, match",
            "전라북도, -, 전북특별자치도, -, match",
            "경기도, -, 서울특별시, -, mismatch",
            "서울특별시, 강남구, 서울특별시, 강남구, match",
            "서울특별시, 강남, 서울특별시, 강남구, match",
            "서울특별시, 강남구, 서울특별시, 마포구, mismatch",
            "서울특별시, 강남구, 서울특별시, -, needs_check",
            "경기도, 수원시, 서울특별시, -, mismatch",
            "경기도, 수원시, 경기도, -, needs_check",
            "수도권, -, 서울특별시, -, needs_check",       // 모르는 이름은 추측하지 않는다
            "광주시, -, 광주광역시, -, needs_check",       // 경기도 광주시일 수 있다
    })
    void residences(String region, String district, String myRegion, String myDistrict, String expected) {
        String districts = district == null ? "null" : "[\"" + district + "\"]";
        Check check = residence(myRegion, myDistrict, "{\"region\":\"%s\",\"districts\":%s}".formatted(region, districts));
        assertThat(check.result().code()).isEqualTo(expected);
    }

    @Test
    @DisplayName("지역 모양이 예상과 다르면 확인 필요")
    void brokenResidence() {
        assertThat(residence("서울특별시", "강남구", "{\"region\":[\"서울\",\"경기\"]}").result()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(residence("서울특별시", "강남구", "{\"region\":\"서울\",\"districts\":\"강남구\"}").result()).isEqualTo(Result.NEEDS_CHECK);
    }

    // ---------------- 신청 기간 ----------------

    @ParameterizedTest(name = "마감 {0} → {1}, {2}")
    @CsvSource(value = {
            "2027-01-05 10:00, match, 오늘 마감",          // 마감 시각까지는 신청할 수 있다
            "2027-01-05 09:59, mismatch, 마감됐어요",
            "2027-01-05, match, 오늘 마감",                // 시각이 없으면 그날 끝까지
            "2027-01-04, mismatch, 1월 4일에 마감됐어요",
            "2027-01-20 18:00, match, D-15",
            "2024-06-24 00:00, mismatch, 2024년 6월 24일",
            "2027-01-04 24:00, mismatch, 1월 5일 00:00",   // 24:00은 다음 날 00:00
            "2027-02-30, needs_check, 날짜로 읽지 못했어요",
            "1월 20일, needs_check, 날짜로 읽지 못했어요",
    })
    void deadlines(String end, String expected, String reasonPart) {
        Check check = only("period", null, null, null,
                new Condition(1, "period", json("{\"end\":\"%s\"}".formatted(end)), null, "candidate", null, true));
        assertThat(check.result().code()).isEqualTo(expected);
        assertThat(check.reason()).contains(reasonPart);
    }

    @Test
    @DisplayName("아직 시작하지 않은 공고는 시작일도 알려 준다")
    void notOpenYet() {
        Check check = only("period", null, null, null, new Condition(1, "period",
                json("{\"start\":\"2027-01-10 10:00\",\"end\":\"2027-01-20\"}"), null, "candidate", null, true));
        assertThat(check.result()).isEqualTo(Result.MATCH);
        assertThat(check.reason()).contains("1월 10일 10:00부터 1월 20일까지");
    }

    // ---------------- 종합 ----------------

    @Test
    @DisplayName("불일치가 하나라도 있으면 불일치, 아니고 확인 필요가 있으면 확인 필요")
    void overall() {
        Condition age = new Condition(1, "age", json("{\"min\":19,\"max\":39}"), "notice_date", "candidate", null, true);
        Condition seoul = new Condition(2, "residence", json("{\"region\":\"서울특별시\",\"districts\":null}"), null, "candidate", null, true);
        Condition period = new Condition(3, "period", json("{\"end\":\"2027-01-20 18:00\"}"), null, "candidate", null, true);
        Profile me = new Profile(27, "서울특별시", null);

        assertThat(MatchRules.evaluate(List.of(age, seoul, period), me, NOW).overall()).isEqualTo(Result.MATCH);
        assertThat(MatchRules.evaluate(List.of(age, period), me, NOW).overall()).isEqualTo(Result.NEEDS_CHECK);
        assertThat(MatchRules.evaluate(List.of(age, period), new Profile(60, "서울특별시", null), NOW).overall())
                .isEqualTo(Result.MISMATCH);
    }

    @Test
    @DisplayName("믿을 수 없는 마감일은 deadline으로 내보내지 않는다")
    void untrustedDeadlineIsHidden() {
        Condition rejected = new Condition(1, "period", json("{\"end\":\"2026-12-01\"}"), null, "rejected", null, true);
        assertThat(MatchRules.evaluate(List.of(rejected), new Profile(null, null, null), NOW).deadline()).isNull();
    }

    // ---------------- 도우미 ----------------

    private static tools.jackson.databind.JsonNode json(String text) {
        return JSON.readTree(text);
    }

    private static Check age(int age, String value) {
        return only("age", age, null, null, new Condition(1, "age", json(value), "apply_date", "candidate", null, true));
    }

    private static Check residence(String region, String district, String value) {
        return only("residence", null, region, district, new Condition(1, "residence", json(value), null, "candidate", null, true));
    }

    private static Check only(String type, Integer age, String region, String district, Condition... conditions) {
        return MatchRules.evaluate(Arrays.asList(conditions), new Profile(age, region, district), NOW).checks().stream()
                .filter(c -> c.conditionType().equals(type)).findFirst().orElseThrow();
    }
}
