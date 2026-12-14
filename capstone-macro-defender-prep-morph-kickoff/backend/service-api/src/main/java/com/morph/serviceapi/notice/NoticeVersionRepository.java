package com.morph.serviceapi.notice;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.Repository;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

/**
 * 공고 조회 전용 리포지토리.
 * JpaRepository 대신 Repository(빈 껍데기)를 상속했다 → save·delete 같은 쓰기 메서드가 아예 생기지 않는다.
 *
 * "join fetch": 버전 → 공고 → 출처를 쿼리 한 번으로 같이 읽는다.
 * 이게 없으면 공고 50개를 보여 줄 때 출처를 읽으려고 쿼리가 50번 더 나간다 (N+1 문제).
 */
public interface NoticeVersionRepository extends Repository<NoticeVersion, Long> {

    /** 공고마다 가장 최신 버전 하나씩. 처음 수집된 순서의 역순(최신 공고 먼저). */
    @Query("""
            select v from NoticeVersion v
            join fetch v.notice n
            join fetch n.source s
            where v.versionNo = (select max(v2.versionNo) from NoticeVersion v2 where v2.notice = n)
            order by n.firstSeenAt desc, n.id desc
            """)
    List<NoticeVersion> findLatestVersions(Pageable pageable);

    /** 공고 하나의 최신 버전. */
    @Query("""
            select v from NoticeVersion v
            join fetch v.notice n
            join fetch n.source s
            where n.id = :noticeId
              and v.versionNo = (select max(v2.versionNo) from NoticeVersion v2 where v2.notice = n)
            """)
    Optional<NoticeVersion> findLatestVersion(@Param("noticeId") Long noticeId);
}
