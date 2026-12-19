package com.morph.serviceapi.notice;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import org.hibernate.annotations.Immutable;

import java.time.OffsetDateTime;

/**
 * 공고 = notices 테이블 (V2). 같은 공고의 여러 버전을 묶는 "공고 자체".
 * 제목·본문은 버전(NoticeVersion)에 있다. 게시판에서 글이 수정되면 버전이 하나 늘어난다.
 */
@Entity
@Immutable
@Table(name = "notices")
public class Notice {

    @Id
    private Long id;

    // N:1 관계. 공고 여러 개가 출처 하나에 속한다.
    // LAZY = 실제로 필요할 때 읽는다. 목록 조회에서는 join fetch로 한 번에 같이 읽는다(NoticeVersionRepository).
    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "source_id", nullable = false)
    private NoticeSource source;

    @Column(name = "detail_url", nullable = false, columnDefinition = "text")
    private String detailUrl;

    @Column(name = "first_seen_at", nullable = false)
    private OffsetDateTime firstSeenAt;

    @Column(name = "last_seen_at", nullable = false)
    private OffsetDateTime lastSeenAt;

    protected Notice() {
    }

    public Long getId() { return id; }
    public NoticeSource getSource() { return source; }
    public String getDetailUrl() { return detailUrl; }
    public OffsetDateTime getFirstSeenAt() { return firstSeenAt; }
    public OffsetDateTime getLastSeenAt() { return lastSeenAt; }
}
