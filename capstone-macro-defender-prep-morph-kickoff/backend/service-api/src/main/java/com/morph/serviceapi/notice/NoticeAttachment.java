package com.morph.serviceapi.notice;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import org.hibernate.annotations.Immutable;

/**
 * 첨부파일·본문 이미지 = notice_attachments 테이블 (V2).
 * 화면의 "문서" 목록(본문 + 첨부)에 쓰는 칸만 매핑했다.
 */
@Entity
@Immutable
@Table(name = "notice_attachments")
public class NoticeAttachment {

    @Id
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "notice_version_id", nullable = false)
    private NoticeVersion noticeVersion;

    // 'file' 또는 'image'
    @Column(name = "kind", nullable = false, columnDefinition = "text")
    private String kind;

    // 본문 이미지의 순서 (이미지일 때만 값이 있다)
    @Column(name = "position")
    private Integer position;

    @Column(name = "original_name", columnDefinition = "text")
    private String originalName;

    @Column(name = "file_ext", columnDefinition = "text")
    private String fileExt;

    // 'pending' / 'downloaded' / 'failed'
    @Column(name = "download_status", nullable = false, columnDefinition = "text")
    private String downloadStatus;

    // 파일에서 뽑은 글자. 아직 못 뽑았으면 비어 있다.
    @Column(name = "extracted_text", columnDefinition = "text")
    private String extractedText;

    protected NoticeAttachment() {
    }

    public Long getId() { return id; }
    public NoticeVersion getNoticeVersion() { return noticeVersion; }
    public String getKind() { return kind; }
    public Integer getPosition() { return position; }
    public String getOriginalName() { return originalName; }
    public String getFileExt() { return fileExt; }
    public String getDownloadStatus() { return downloadStatus; }
    public String getExtractedText() { return extractedText; }
}
