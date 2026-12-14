package com.morph.serviceapi.notice;

import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.Repository;
import org.springframework.data.repository.query.Param;

import java.util.Collection;
import java.util.List;

/** 첨부 조회 전용 리포지토리 (읽기만). */
public interface NoticeAttachmentRepository extends Repository<NoticeAttachment, Long> {

    /** 여러 버전의 첨부를 쿼리 한 번으로 읽는다. (버전마다 따로 읽으면 다시 N+1) */
    @Query("""
            select a from NoticeAttachment a
            where a.noticeVersion.id in :versionIds
            order by a.noticeVersion.id asc, a.kind asc, a.position asc, a.id asc
            """)
    List<NoticeAttachment> findByVersionIds(@Param("versionIds") Collection<Long> versionIds);
}
