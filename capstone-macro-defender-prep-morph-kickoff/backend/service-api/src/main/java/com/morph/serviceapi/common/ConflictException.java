package com.morph.serviceapi.common;

/**
 * 요청 모양은 맞지만 "지금 상태에서는 할 수 없는 일"일 때 던진다 → GlobalExceptionHandler가 409로 바꾼다.
 * 예: 이미 폐기된 교정 지침을 다시 검증됨으로 바꾸려는 요청
 */
public class ConflictException extends RuntimeException {
    public ConflictException(String message) {
        super(message);
    }
}
