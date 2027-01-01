package com.morph.serviceapi.match;

import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 *   POST /matches   나이·거주지를 공고 조건과 비교 → 200 { items: [ { notice_id, overall, deadline, checks } ] }
 *
 * 조회인데 POST인 이유: 나이와 사는 곳은 개인정보라 주소(URL)에 넣으면 브라우저 기록과 서버 로그에 남는다.
 *
 * 오류
 *   400 VALIDATION_FAILED  나이가 0~150을 벗어남
 *   400 INVALID_REQUEST    시·도 이름이 아님
 */
@RestController
public class MatchController {

    private final MatchService service;

    public MatchController(MatchService service) {
        this.service = service;
    }

    @PostMapping("/matches")
    public MatchDtos.Response match(@Valid @RequestBody MatchDtos.Request req) {
        return service.match(req);
    }
}
