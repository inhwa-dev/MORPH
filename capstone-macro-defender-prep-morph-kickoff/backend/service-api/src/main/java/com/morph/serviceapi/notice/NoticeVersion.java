package com.morph.serviceapi.notice;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import org.hibernate.annotations.Immutable;

import java.time.LocalDate;
import java.time.LocalTime;
import java.time.OffsetDateTime;

/**
 * 공고 버전 = notice_versions 테이블 (V2). 제목·본문·게시일은 여기에 있다.
 * body_html은 화면에 쓰지 않아 매핑하지 않았다 (매핑 안 한 칸은 validate 검사 대상도 아니다).
 */
@Entity
@Immutable
@Table(name = "notice_versions")
public class NoticeVersion {

    @Id
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "notice_id", nullable = false)
    private Notice notice;

    @Column(name = "version_no", nullable = false)
    private Integer versionNo;

    @Column(name = "title", nullable = false, columnDefinition = "text")
    private String title;

    @Column(name = "body_text", nullable = false, columnDefinition = "text")
    private String bodyText;

    // 게시판에 적힌 원래 문자열 (예: "2026.11.10"). 날짜로 못 읽었을 때도 화면에 보여 줄 수 있게.
    @Column(name = "posted_raw", columnDefinition = "text")
    private String postedRaw;

    @Column(name = "posted_date")
    private LocalDate postedDate;

    @Column(name = "posted_time")
    private LocalTime postedTime;

    @Column(name = "collected_at", nullable = false)
    private OffsetDateTime collectedAt;

    protected NoticeVersion() {
    }

    public Long getId() { return id; }
    public Notice getNotice() { return notice; }
    public Integer getVersionNo() { return versionNo; }
    public String getTitle() { return title; }
    public String getBodyText() { return bodyText; }
    public String getPostedRaw() { return postedRaw; }
    public LocalDate getPostedDate() { return postedDate; }
    public LocalTime getPostedTime() { return postedTime; }
    public OffsetDateTime getCollectedAt() { return collectedAt; }
}
