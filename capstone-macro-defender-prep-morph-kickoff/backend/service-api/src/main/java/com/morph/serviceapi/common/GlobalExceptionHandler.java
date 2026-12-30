package com.morph.serviceapi.common;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

import java.sql.SQLException;
import java.util.List;

/**
 * 모든 컨트롤러에서 나는 예외를 한 곳에서 "HTTP 응답"으로 바꾼다.
 * 이게 없으면 DB CHECK 위반 같은 입력 잘못도 500(서버 오류)으로 나가서, 호출한 쪽이 뭘 고칠지 알 수 없다.
 *
 * 응답 모양(모든 오류 공통): {"code": "...", "message": "...", "details": [...]}
 */
@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);

    public record ErrorResponse(String code, String message, List<String> details) {
    }

    // @Valid 검사 실패 (예: error_type 소문자, 필수 칸 누락)
    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<ErrorResponse> handleValidation(MethodArgumentNotValidException e) {
        List<String> details = e.getBindingResult().getFieldErrors().stream()
                .map(err -> toSnakeCase(err.getField()) + ": " + err.getDefaultMessage())
                .toList();
        return ResponseEntity.badRequest().body(new ErrorResponse("VALIDATION_FAILED", "입력값이 올바르지 않습니다", details));
    }

    // 자바 칸 이름(noticeVersionId)을 API 칸 이름(notice_version_id)으로 바꿔 오류에 보여 준다
    private static String toSnakeCase(String field) {
        return field.replaceAll("([a-z0-9])([A-Z])", "$1_$2").toLowerCase();
    }

    // JSON 문법 오류, 타입이 안 맞는 값 (예: version에 글자)
    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<ErrorResponse> handleUnreadable(HttpMessageNotReadableException e) {
        return ResponseEntity.badRequest().body(new ErrorResponse("INVALID_JSON", "요청 본문을 읽을 수 없습니다", List.of()));
    }

    // 주소의 값 타입 오류 (예: /correction-memories/abc)
    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    public ResponseEntity<ErrorResponse> handleTypeMismatch(MethodArgumentTypeMismatchException e) {
        return ResponseEntity.badRequest().body(new ErrorResponse("INVALID_PARAMETER", e.getName() + " 값이 올바르지 않습니다", List.of()));
    }

    // 여러 칸을 함께 봐야 하는 검사 실패 (예: 맞음인데 오류 유형이 있음, 다른 공고의 첨부를 근거로 지정)
    @ExceptionHandler(BadRequestException.class)
    public ResponseEntity<ErrorResponse> handleBadRequest(BadRequestException e) {
        return ResponseEntity.badRequest().body(new ErrorResponse("INVALID_REQUEST", e.getMessage(), e.getDetails()));
    }

    @ExceptionHandler(NotFoundException.class)
    public ResponseEntity<ErrorResponse> handleNotFound(NotFoundException e) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(new ErrorResponse("NOT_FOUND", e.getMessage(), List.of()));
    }

    // 지금 상태에서는 할 수 없는 요청 (예: 폐기된 지침을 다시 검증됨으로)
    @ExceptionHandler(ConflictException.class)
    public ResponseEntity<ErrorResponse> handleConflict(ConflictException e) {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(new ErrorResponse("CONFLICT", e.getMessage(), List.of()));
    }

    /**
     * DB 제약 위반. PostgreSQL 오류 코드(SQLState)로 종류를 나눈다.
     *   23505 중복(UNIQUE)          → 409 Conflict
     *   23514 CHECK 위반            → 400
     *   23503 없는 번호 참조(외래키) → 400
     *   23502 필수 칸 비어 있음      → 400
     * 메시지에는 제약 이름(예: chk_correction_memories_verified_needs_validation)이 들어 있어
     * 무엇을 고쳐야 하는지 알 수 있다. DB가 붙이는 DETAIL(행 전체 값)은 빼고 첫 줄만 보낸다.
     */
    @ExceptionHandler(DataIntegrityViolationException.class)
    public ResponseEntity<ErrorResponse> handleDataIntegrity(DataIntegrityViolationException e) {
        Throwable root = e.getMostSpecificCause();
        String sqlState = (root instanceof SQLException sqlEx) ? sqlEx.getSQLState() : null;
        String firstLine = root.getMessage() == null ? "" : root.getMessage().lines().findFirst().orElse("");

        if ("23505".equals(sqlState)) {
            return ResponseEntity.status(HttpStatus.CONFLICT)
                    .body(new ErrorResponse("DUPLICATE", "이미 있는 데이터입니다", List.of(firstLine)));
        }
        String code = switch (sqlState == null ? "" : sqlState) {
            case "23514" -> "CHECK_VIOLATION";
            case "23503" -> "REFERENCE_NOT_FOUND";
            case "23502" -> "REQUIRED_VALUE_MISSING";
            default -> "DATA_INTEGRITY_VIOLATION";
        };
        log.info("DB 제약 위반 {}: {}", sqlState, firstLine);
        return ResponseEntity.badRequest().body(new ErrorResponse(code, "DB 규칙에 맞지 않는 값입니다", List.of(firstLine)));
    }
}
