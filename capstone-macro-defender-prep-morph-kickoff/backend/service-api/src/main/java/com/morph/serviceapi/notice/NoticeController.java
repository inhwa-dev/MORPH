package com.morph.serviceapi.notice;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 *   GET /notices?limit=50     공고 목록 (공고마다 최신 버전, 본문·첨부 포함). limit 1~200, 기본 50
 *   GET /notices/{noticeId}   공고 하나 (최신 버전)
 */
@RestController
@RequestMapping("/notices")
public class NoticeController {

    private static final int MAX_LIMIT = 200;

    private final NoticeService service;

    public NoticeController(NoticeService service) {
        this.service = service;
    }

    @GetMapping
    public List<NoticeDtos.NoticeResponse> list(@RequestParam(name = "limit", defaultValue = "50") int limit) {
        int safeLimit = Math.clamp(limit, 1, MAX_LIMIT);   // 너무 크거나 0 이하인 값은 범위 안으로
        return service.list(safeLimit);
    }

    @GetMapping("/{noticeId}")
    public NoticeDtos.NoticeResponse get(@PathVariable Long noticeId) {
        return service.get(noticeId);
    }
}
