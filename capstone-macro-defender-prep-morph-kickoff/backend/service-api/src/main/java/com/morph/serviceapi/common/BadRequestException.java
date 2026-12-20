package com.morph.serviceapi.common;

import java.util.List;

/**
 * 요청 값끼리 맞지 않을 때 던진다 → GlobalExceptionHandler가 400으로 바꾼다.
 * (칸 하나만 보는 검사는 DTO의 @Pattern 등이 하고, 여러 칸을 함께 봐야 하는 검사는 서비스가 이걸로 알린다)
 */
public class BadRequestException extends RuntimeException {

    private final List<String> details;

    public BadRequestException(String message, List<String> details) {
        super(message);
        this.details = List.copyOf(details);
    }

    public List<String> getDetails() {
        return details;
    }
}
