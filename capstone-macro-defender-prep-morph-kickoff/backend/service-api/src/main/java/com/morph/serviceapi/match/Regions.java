package com.morph.serviceapi.match;

import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.stream.Stream;

/**
 * 시·도 이름 맞추기. "서울", "서울시", "서울특별시"를 같은 곳으로 본다.
 * 공고마다 쓰는 이름이 달라서, 글자만 비교하면 서울 사람이 "서울" 공고에서 불일치가 된다.
 */
final class Regions {

    private static final Map<String, String> OFFICIAL_BY_NAME = new HashMap<>();

    static {
        add("서울특별시", "서울", "서울시");
        add("부산광역시", "부산", "부산시");
        add("대구광역시", "대구", "대구시");
        add("인천광역시", "인천", "인천시");
        add("광주광역시", "광주");                  // "광주시"는 경기도 광주시일 수 있어 넣지 않는다
        add("대전광역시", "대전", "대전시");
        add("울산광역시", "울산", "울산시");
        add("세종특별자치시", "세종", "세종시");
        add("경기도", "경기");
        add("강원특별자치도", "강원", "강원도");
        add("충청북도", "충북");
        add("충청남도", "충남");
        add("전북특별자치도", "전북", "전라북도");
        add("전라남도", "전남");
        add("경상북도", "경북");
        add("경상남도", "경남");
        add("제주특별자치도", "제주", "제주도");
    }

    private Regions() {
    }

    private static void add(String official, String... aliases) {
        OFFICIAL_BY_NAME.put(official, official);
        Arrays.stream(aliases).forEach(a -> OFFICIAL_BY_NAME.put(a, official));
    }

    /** 정식 이름. 아는 시·도가 아니면 비어 있다 (추측하지 않는다). */
    static Optional<String> official(String name) {
        return name == null ? Optional.empty() : Optional.ofNullable(OFFICIAL_BY_NAME.get(name.strip()));
    }

    /** "강남"과 "강남구", "수원"과 "수원시"를 같은 곳으로 본다. */
    static boolean sameDistrict(String a, String b) {
        String x = a.strip();
        String y = b.strip();
        return x.equals(y) || Stream.of("구", "시", "군").anyMatch(s -> (x + s).equals(y) || x.equals(y + s));
    }
}
