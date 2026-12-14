package com.morph.serviceapi.correction;

import com.morph.serviceapi.common.NotFoundException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

/**
 * 서비스 = "업무 규칙을 두는 곳". 컨트롤러(HTTP)와 리포지토리(DB) 사이에 있다.
 * @Transactional: 이 메서드 안의 DB 작업을 하나로 묶는다 (중간에 실패하면 전부 취소).
 */
@Service
public class CorrectionMemoryService {

    private final CorrectionMemoryRepository repository;

    // 생성자 주입: Spring이 리포지토리 객체를 만들어 넣어 준다.
    public CorrectionMemoryService(CorrectionMemoryRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public CorrectionMemoryDtos.Response create(CorrectionMemoryDtos.CreateRequest req) {
        CorrectionMemory memory = new CorrectionMemory(
                req.memoryKey(),
                req.version(),
                req.status() == null ? "candidate" : req.status(),   // 상태를 안 보내면 새 후보
                req.errorType(),
                req.field(),
                req.appliesWhen(),
                req.instruction(),
                req.scope() == null ? Map.of() : req.scope(),          // 범위를 안 보내면 {} = 제한 없음
                req.validation(),
                req.sourceReviewId(),
                req.aiCallId()
        );
        // saveAndFlush: 바로 DB에 보낸다. 그래야 CHECK·중복 위반이 여기서 바로 드러나고,
        // DB가 채운 id·created_at도 응답에 담을 수 있다.
        CorrectionMemory saved = repository.saveAndFlush(memory);
        return CorrectionMemoryDtos.Response.from(saved);
    }

    @Transactional(readOnly = true)
    public CorrectionMemoryDtos.Response get(Long id) {
        return repository.findById(id)
                .map(CorrectionMemoryDtos.Response::from)
                .orElseThrow(() -> new NotFoundException("교정 지침을 찾을 수 없습니다: id=" + id));
    }

    @Transactional(readOnly = true)
    public List<CorrectionMemoryDtos.Response> search(String memoryKey, String status, String errorType) {
        return repository.search(memoryKey, status, errorType).stream()
                .map(CorrectionMemoryDtos.Response::from)
                .toList();
    }
}
