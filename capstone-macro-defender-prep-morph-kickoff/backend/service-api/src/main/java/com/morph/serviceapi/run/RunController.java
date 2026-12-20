package com.morph.serviceapi.run;

import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 *   POST /runs                          읽기 요청 { task_id: "notice_reading", notice_version_id }
 *                                       → 201 새 실행(queued) / 200 이미 대기·실행 중인 실행 (already_requested=true)
 *   GET  /notices/{noticeId}/runs/latest 공고 최신 버전의 교정 전(before)·교정 후(after) 읽기 결과
 *
 * 오류
 *   400 VALIDATION_FAILED  task_id가 notice_reading이 아님, notice_version_id 없음
 *   404 NOT_FOUND          없는 공고 버전 / 없는 공고
 *
 * POST /runs는 요청을 대기열(extraction_runs, status=queued)에 넣는 데까지다.
 * 실제로 읽는 건 실행기(backend/runner)가 대기 줄을 꺼내 추출 AI를 부를 때 일어난다.
 */
@RestController
public class RunController {

    private final RunService service;

    public RunController(RunService service) {
        this.service = service;
    }

    @PostMapping("/runs")
    public ResponseEntity<RunDtos.CreateResponse> create(@Valid @RequestBody RunDtos.CreateRequest req) {
        RunService.CreateResult result = service.create(req);
        return ResponseEntity.status(result.created() ? HttpStatus.CREATED : HttpStatus.OK).body(result.body());
    }

    @GetMapping("/notices/{noticeId}/runs/latest")
    public RunDtos.LatestResponse latest(@PathVariable Long noticeId) {
        return service.latest(noticeId);
    }
}
