package com.morph.serviceapi.review;

import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

/**
 *   POST /reviews   조건 검토 한 건 저장 → 201 { review_id, extraction_condition_id, condition_status, reviewed_at }
 *
 * 오류
 *   400 VALIDATION_FAILED  칸 하나가 잘못됨 (예: verdict가 correct/wrong이 아님)
 *   400 INVALID_REQUEST    칸끼리 맞지 않음 (예: 틀림인데 이유 없음, 다른 공고 버전의 첨부)
 *   404 NOT_FOUND          없는 조건
 */
@RestController
public class ReviewController {

    private final ReviewService service;

    public ReviewController(ReviewService service) {
        this.service = service;
    }

    @PostMapping("/reviews")
    @ResponseStatus(HttpStatus.CREATED)
    public ReviewDtos.Response create(@Valid @RequestBody ReviewDtos.CreateRequest req) {
        return service.create(req);
    }
}
