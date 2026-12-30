package com.morph.serviceapi.correction;

import jakarta.validation.Valid;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.net.URI;
import java.util.List;

/**
 * 컨트롤러 = "HTTP 주소와 메서드를 연결하는 곳". 여기서는 요청을 받고 서비스에 넘기기만 한다.
 *
 *   POST /correction-memories                 교정 지침 한 버전 저장 → 201 Created
 *   PATCH /correction-memories/{id}/status    상태 변경 (후보 → 검증됨 / 거절 / 확인 필요)
 *   GET  /correction-memories/{id}            한 건 조회
 *   GET  /correction-memories?memory_key=&status=&error_type=   조건 검색 (모두 선택)
 */
@RestController
@RequestMapping("/correction-memories")
public class CorrectionMemoryController {

    private final CorrectionMemoryService service;
    private final CorrectionMemoryStatusService statusService;

    public CorrectionMemoryController(CorrectionMemoryService service, CorrectionMemoryStatusService statusService) {
        this.service = service;
        this.statusService = statusService;
    }

    // @Valid: DTO의 검사 어노테이션(@NotBlank 등)을 실행한다. 실패하면 400 (GlobalExceptionHandler).
    @PostMapping
    public ResponseEntity<CorrectionMemoryDtos.Response> create(@Valid @RequestBody CorrectionMemoryDtos.CreateRequest request) {
        CorrectionMemoryDtos.Response created = service.create(request);
        return ResponseEntity.created(URI.create("/correction-memories/" + created.id())).body(created);
    }

    @PatchMapping("/{id}/status")
    public CorrectionMemoryDtos.StatusChangeResponse changeStatus(
            @PathVariable Long id, @Valid @RequestBody CorrectionMemoryDtos.StatusChangeRequest request) {
        return statusService.changeStatus(id, request);
    }

    @GetMapping("/{id}")
    public CorrectionMemoryDtos.Response get(@PathVariable Long id) {
        return service.get(id);
    }

    @GetMapping
    public List<CorrectionMemoryDtos.Response> search(
            @RequestParam(name = "memory_key", required = false) String memoryKey,
            @RequestParam(name = "status", required = false) String status,
            @RequestParam(name = "error_type", required = false) String errorType) {
        return service.search(memoryKey, status, errorType);
    }
}
