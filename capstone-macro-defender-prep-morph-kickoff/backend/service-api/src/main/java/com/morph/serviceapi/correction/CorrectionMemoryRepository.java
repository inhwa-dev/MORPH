package com.morph.serviceapi.correction;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;

/**
 * 리포지토리 = "이 테이블에 대한 DB 접근 창구".
 * JpaRepository를 상속하면 save / findById / findAll 같은 기본 기능은 Spring이 자동으로 만들어 준다.
 * 여기에는 기본 기능으로 안 되는 조회만 직접 적는다.
 */
public interface CorrectionMemoryRepository extends JpaRepository<CorrectionMemory, Long> {

    /**
     * 조건 검색. 값이 비어 있는(null) 조건은 건너뛴다.
     * JPQL: SQL과 비슷하지만 테이블 이름 대신 "엔티티 클래스·필드 이름"을 쓴다.
     */
    @Query("""
            select m from CorrectionMemory m
            where (:memoryKey is null or m.memoryKey = :memoryKey)
              and (:status    is null or m.status    = :status)
              and (:errorType is null or m.errorType = :errorType)
            order by m.memoryKey asc, m.version asc
            """)
    List<CorrectionMemory> search(@Param("memoryKey") String memoryKey,
                                  @Param("status") String status,
                                  @Param("errorType") String errorType);
}
