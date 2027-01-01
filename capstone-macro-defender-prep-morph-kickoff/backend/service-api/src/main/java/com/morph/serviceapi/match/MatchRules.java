package com.morph.serviceapi.match;

import com.morph.serviceapi.match.MatchDtos.Check;
import com.morph.serviceapi.match.MatchDtos.Result;
import tools.jackson.databind.JsonNode;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 사용자 조건과 공고 조건을 비교하는 규칙. DB도 AI도 쓰지 않는 순수한 계산이라 같은 입력이면 항상 같은 결과가 나온다.
 *
 * 가장 중요한 원칙: 모르면 추측하지 않고 "확인 필요".
 *  - 원문에서 조건을 못 찾은 것과 "제한 없음"은 다르다. 못 찾은 것을 일치로 내보내면 신청 못 하는 공고를 추천하게 된다.
 *  - 검토에서 틀렸거나 확인 필요로 남은 값으로는 불일치도 내지 않는다. 신청할 수 있는 공고를 숨기게 되기 때문이다.
 */
final class MatchRules {

    static final String AGE = "age";
    static final String RESIDENCE = "residence";
    static final String PERIOD = "period";

    private MatchRules() {
    }

    /** DB에서 읽은 조건 하나 (extraction_conditions). value가 없으면 null. */
    record Condition(long id, String type, JsonNode value, String baseDate, String status, String reviewReason,
                     boolean hasEvidence) {

        boolean rejected() {
            return "rejected".equals(status);
        }

        boolean trusted() {
            return !rejected() && !"needs_review".equals(status);
        }
    }

    /** 확인을 마친 사용자 조건. region은 정식 이름이다. */
    record Profile(Integer age, String region, String district) {
    }

    record Outcome(Result overall, String deadline, LocalDateTime endsAt, List<Check> checks) {
    }

    private record Verdict(Result result, String reason) {
    }

    static Outcome notReadYet() {
        List<Check> checks = List.of(AGE, RESIDENCE, PERIOD).stream()
                .map(type -> new Check(type, null, Result.NEEDS_CHECK, "아직 AI가 이 공고를 읽지 않았어요"))
                .toList();
        return new Outcome(Result.NEEDS_CHECK, null, null, checks);
    }

    static Outcome evaluate(List<Condition> conditions, Profile profile, LocalDateTime now) {
        List<Check> checks = List.of(
                check(AGE, conditions, c -> age(c, profile.age())),
                check(RESIDENCE, conditions, c -> residence(c, profile)),
                check(PERIOD, conditions, c -> period(c, now)));

        // 하나라도 불일치면 불일치, 아니고 하나라도 확인 필요면 확인 필요
        Result overall = worst(checks.stream().map(Check::result).toList());

        // 마감일은 믿을 수 있는 값일 때만 내보낸다 (화면이 이 값으로 "마감됨"을 정하기 때문)
        List<Condition> periods = conditions.stream().filter(c -> c.type().equals(PERIOD) && c.trusted()).toList();
        Optional<Point> end = periods.size() == 1 ? point(text(periods.getFirst().value(), "end")) : Optional.empty();
        return new Outcome(overall, end.map(Point::iso).orElse(null), end.map(Point::endsAt).orElse(null), checks);
    }

    private static Result worst(List<Result> results) {
        if (results.contains(Result.MISMATCH)) {
            return Result.MISMATCH;
        }
        return results.contains(Result.NEEDS_CHECK) ? Result.NEEDS_CHECK : Result.MATCH;
    }

    /**
     * 조건 종류 하나의 판정. 같은 종류가 여러 개 나올 수 있다 (예: 모집 분야마다 나이 제한이 다름).
     * 판정이 모두 같으면 그 판정을, 다르면 어느 쪽이 이 사용자의 것인지 알 수 없으므로 확인 필요로 한다.
     */
    private static Check check(String type, List<Condition> conditions, Function<Condition, Verdict> rule) {
        List<Condition> sameType = conditions.stream().filter(c -> c.type().equals(type)).toList();
        // 틀린 것으로 확정된 값은 다른 값이 있으면 보지 않는다
        List<Condition> alive = sameType.stream().filter(c -> !c.rejected()).toList();
        List<Condition> targets = !alive.isEmpty() ? alive : sameType.stream().limit(1).toList();

        if (targets.isEmpty()) {
            Verdict v = rule.apply(null);
            return new Check(type, null, v.result(), v.reason());
        }
        List<Verdict> verdicts = targets.stream().map(rule).toList();
        Verdict first = verdicts.getFirst();
        if (verdicts.stream().allMatch(v -> v.result() == first.result())) {
            return new Check(type, targets.getFirst().id(), first.result(), first.reason());
        }
        return new Check(type, targets.getFirst().id(), Result.NEEDS_CHECK,
                "조건이 여러 개라 어느 쪽에 해당하는지 원문을 확인해 주세요");
    }

    // ------------------------------------------------------------
    // 나이
    // ------------------------------------------------------------
    private static Verdict age(Condition c, Integer age) {
        if (age == null) {
            return needsCheck("나이를 입력하면 확인할 수 있어요");
        }
        if (c == null || isEmpty(c.value())) {
            return needsCheck(ambiguous(c) ? "나이 조건을 하나로 정하지 못했어요. 원문을 확인해 주세요"
                    : "원문에서 나이 조건을 찾지 못했어요. 원문을 확인해 주세요");
        }
        if (unrestricted(c.value())) {
            return c.trusted() ? match("나이 제한이 없어요") : doubt("나이 제한이 없다고 읽었지만", c);
        }
        Integer min = integer(c.value(), "min");
        Integer max = integer(c.value(), "max");
        if (min == null && max == null || min != null && max != null && min > max) {
            return needsCheck("나이 조건을 숫자로 읽지 못했어요");
        }
        String range = min == null ? "만 %d세 이하".formatted(max)
                : max == null ? "만 %d세 이상".formatted(min)
                : "만 %d~%d세".formatted(min, max);
        if (!c.trusted()) {
            return doubt(range + " 대상이지만", c);
        }

        // 입력한 나이는 "오늘" 나이다. 공고일 기준이면 그날은 한 살 어렸을 수 있다.
        // 그래서 하한과 같거나 상한보다 딱 한 살 많으면, 생일에 따라 결과가 바뀐다.
        boolean baseIsToday = "apply_date".equals(c.baseDate());
        boolean onEdge = min != null && age.equals(min) || max != null && age == max + 1;
        // 기준일을 모르면 신청일 기준일 수도 있어, 곧 상한을 넘길 수 있는 나이도 확인이 필요하다
        boolean onUpperEdge = c.baseDate() == null && max != null && age.equals(max);
        if (!baseIsToday && (onEdge || onUpperEdge)) {
            return needsCheck(c.baseDate() == null
                    ? "%s 대상인데 기준일이 없어 생일에 따라 달라질 수 있어요".formatted(range)
                    : "%s%s 대상이라 생일에 따라 달라질 수 있어요 (입력 만 %d세)".formatted(baseDateLabel(c.baseDate()), range, age));
        }
        if (min != null && age < min || max != null && age > max) {
            return mismatch("%s 대상이에요 (입력 만 %d세)".formatted(range, age));
        }
        return match("%s%s 대상이에요 (입력 만 %d세)".formatted(baseDateLabel(c.baseDate()), range, age));
    }

    private static String baseDateLabel(String baseDate) {
        if (baseDate == null) {
            return "";
        }
        return switch (baseDate) {
            case "notice_date" -> "공고일 기준 ";
            case "apply_date" -> "신청일 기준 ";
            default -> "";
        };
    }

    // ------------------------------------------------------------
    // 거주지
    // ------------------------------------------------------------
    private static Verdict residence(Condition c, Profile p) {
        if (p.region() == null) {
            return needsCheck("사는 곳을 입력하면 확인할 수 있어요");
        }
        if (c == null || isEmpty(c.value())) {
            return needsCheck(ambiguous(c) ? "거주지 조건을 하나로 정하지 못했어요. 원문을 확인해 주세요"
                    : "원문에서 거주지 조건을 찾지 못했어요. 제한이 없는지 원문을 확인해 주세요");
        }
        String rawRegion = text(c.value(), "region");
        if (unrestricted(c.value()) || "전국".equals(rawRegion)) {
            return c.trusted() ? match("거주지 제한이 없어요") : doubt("거주지 제한이 없다고 읽었지만", c);
        }
        Optional<String> region = Regions.official(rawRegion);
        Optional<List<String>> districts = districts(c.value());
        if (region.isEmpty() || districts.isEmpty()) {
            return needsCheck("거주지 조건을 지역으로 읽지 못했어요. 원문을 확인해 주세요");
        }
        String target = region.get()
                + (districts.get().isEmpty() ? "" : " " + String.join("·", districts.get())) + " 거주자";
        if (!c.trusted()) {
            return doubt(target + " 대상이지만", c);
        }
        if (!region.get().equals(p.region())) {
            return mismatch("%s 대상이에요 (입력 %s)".formatted(target, p.region()));
        }
        if (!districts.get().isEmpty()) {
            if (p.district() == null) {
                return needsCheck("%s 대상이에요. 사는 시·군·구가 맞는지 확인해 주세요".formatted(target));
            }
            if (districts.get().stream().noneMatch(d -> Regions.sameDistrict(d, p.district()))) {
                return mismatch("%s 대상이에요 (입력 %s)".formatted(target, p.district()));
            }
        }
        return match(target + " 대상이에요");
    }

    /** 구 목록. 제한이 없으면 빈 목록, 모양이 예상과 다르면 비어 있음. */
    private static Optional<List<String>> districts(JsonNode value) {
        JsonNode node = value.get("districts");
        if (node == null || node.isNull()) {
            return Optional.of(List.of());
        }
        if (!node.isArray()) {
            return Optional.empty();
        }
        List<String> names = new ArrayList<>();
        for (JsonNode d : node) {
            if (!d.isString() || d.stringValue().isBlank()) {
                return Optional.empty();
            }
            names.add(d.stringValue().strip());
        }
        return Optional.of(names);
    }

    // ------------------------------------------------------------
    // 신청 기간
    // ------------------------------------------------------------
    private static Verdict period(Condition c, LocalDateTime now) {
        if (c == null || isEmpty(c.value())) {
            return needsCheck("원문에서 신청 기간을 찾지 못했어요");
        }
        Optional<Point> end = point(text(c.value(), "end"));
        if (end.isEmpty()) {
            return needsCheck("마감일을 날짜로 읽지 못했어요");
        }
        Optional<Point> start = point(text(c.value(), "start"));
        boolean notOpenYet = start.isPresent() && start.get().startsAt().isAfter(now);
        String when = (notOpenYet ? start.get().label(now) + "부터 " : "") + end.get().label(now) + "까지";
        if (!c.trusted()) {
            return doubt(when + " 신청이지만", c);
        }
        if (end.get().endsAt().isBefore(now)) {
            return mismatch(end.get().label(now) + "에 마감됐어요");
        }
        long days = ChronoUnit.DAYS.between(now.toLocalDate(), end.get().endsAt().toLocalDate());
        return match("%s 신청할 수 있어요 (%s)".formatted(when, days == 0 ? "오늘 마감" : "D-" + days));
    }

    // 24:00은 다음 날 00:00으로 본다
    private static final Pattern POINT = Pattern.compile("(\\d{4}-\\d{2}-\\d{2})(?:[ T](\\d{2}):(\\d{2}))?");

    /** 날짜 하나. 시각이 없으면 time이 null. */
    record Point(LocalDate date, LocalTime time) {

        LocalDateTime startsAt() {
            return date.atTime(time == null ? LocalTime.MIN : time);
        }

        /** 공고에 시각이 없으면 그날 끝까지로 본다. */
        LocalDateTime endsAt() {
            return date.atTime(time == null ? LocalTime.of(23, 59, 59) : time);
        }

        String iso() {
            return time == null ? date.toString() : "%s %s".formatted(date, time);
        }

        /** 화면 문장용. 올해가 아니면 연도를 붙인다 (지난해 공고를 올해 것으로 읽지 않게). */
        String label(LocalDateTime now) {
            String day = (date.getYear() == now.getYear() ? "" : date.getYear() + "년 ")
                    + "%d월 %d일".formatted(date.getMonthValue(), date.getDayOfMonth());
            return time == null ? day : day + " " + time;
        }
    }

    static Optional<Point> point(String raw) {
        if (raw == null) {
            return Optional.empty();
        }
        Matcher m = POINT.matcher(raw.strip());
        if (!m.matches()) {
            return Optional.empty();
        }
        try {
            LocalDate date = LocalDate.parse(m.group(1));
            if (m.group(2) == null) {
                return Optional.of(new Point(date, null));
            }
            if (m.group(2).equals("24") && m.group(3).equals("00")) {
                return Optional.of(new Point(date.plusDays(1), LocalTime.MIDNIGHT));
            }
            return Optional.of(new Point(date, LocalTime.of(Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3)))));
        } catch (DateTimeException e) {      // 2월 30일, 25시 같은 값
            return Optional.empty();
        }
    }

    // ------------------------------------------------------------
    // 공통
    // ------------------------------------------------------------
    private static Verdict match(String reason) {
        return new Verdict(Result.MATCH, reason);
    }

    private static Verdict mismatch(String reason) {
        return new Verdict(Result.MISMATCH, reason);
    }

    private static Verdict needsCheck(String reason) {
        return new Verdict(Result.NEEDS_CHECK, reason);
    }

    private static Verdict doubt(String prefix, Condition c) {
        String why = c.rejected() ? "검토에서 틀린 값으로 표시됨"
                : "AI가 읽은 값을 확인하는 중" + (c.reviewReason() == null ? "" : " (" + c.reviewReason() + ")");
        return needsCheck(prefix + " " + why);
    }

    /** 원문에 "제한 없음"이 적혀 있다고 AI가 읽은 경우. 못 찾은 것(값 없음)과 다르다. */
    private static boolean unrestricted(JsonNode value) {
        JsonNode node = value.get("unrestricted");
        return node != null && node.isBoolean() && node.booleanValue();
    }

    /** 근거 문장은 있는데 값이 없는 경우. 찾았지만 한 값으로 정할 수 없던 것이다 (예: 서울 거주 또는 서울 소재 직장인). */
    private static boolean ambiguous(Condition c) {
        return c != null && c.hasEvidence();
    }

    private static boolean isEmpty(JsonNode value) {
        return value == null || value.isNull() || !value.isObject() || value.isEmpty();
    }

    private static Integer integer(JsonNode value, String key) {
        JsonNode node = value.get(key);
        return node != null && node.isInt() ? node.intValue() : null;
    }

    private static String text(JsonNode value, String key) {
        JsonNode node = value == null ? null : value.get(key);
        return node != null && node.isString() ? node.stringValue() : null;
    }
}
