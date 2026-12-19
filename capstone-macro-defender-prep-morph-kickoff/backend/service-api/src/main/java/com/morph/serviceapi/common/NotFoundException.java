package com.morph.serviceapi.common;

/** 찾는 데이터가 없을 때 던진다 → GlobalExceptionHandler가 404로 바꾼다. */
public class NotFoundException extends RuntimeException {
    public NotFoundException(String message) {
        super(message);
    }
}
