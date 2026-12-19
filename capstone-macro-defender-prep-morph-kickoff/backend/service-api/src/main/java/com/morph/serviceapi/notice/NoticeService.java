package com.morph.serviceapi.notice;

import com.morph.serviceapi.common.NotFoundException;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

/**
 * 공고 조회 서비스 (읽기 전용).
 * 순서: 최신 버전들 읽기 → 그 버전들의 첨부를 한 번에 읽기 → 화면용 모양으로 조립.
 */
@Service
@Transactional(readOnly = true)
public class NoticeService {

    // 게시판 날짜·시각은 한국 시간으로 적혀 있다고 보고 +09:00을 붙인다.
    private static final ZoneId KST = ZoneId.of("Asia/Seoul");

    private final NoticeVersionRepository versionRepository;
    private final NoticeAttachmentRepository attachmentRepository;

    public NoticeService(NoticeVersionRepository versionRepository,
                         NoticeAttachmentRepository attachmentRepository) {
        this.versionRepository = versionRepository;
        this.attachmentRepository = attachmentRepository;
    }

    public List<NoticeDtos.NoticeResponse> list(int limit) {
        List<NoticeVersion> versions = versionRepository.findLatestVersions(PageRequest.of(0, limit));
        if (versions.isEmpty()) {
            return List.of();
        }
        List<Long> versionIds = versions.stream().map(NoticeVersion::getId).toList();

        // 버전 id → 그 버전의 첨부 목록
        Map<Long, List<NoticeAttachment>> attachmentsByVersion = attachmentRepository.findByVersionIds(versionIds)
                .stream()
                .collect(Collectors.groupingBy(a -> a.getNoticeVersion().getId()));

        return versions.stream()
                .map(v -> toResponse(v, attachmentsByVersion.getOrDefault(v.getId(), List.of())))
                .toList();
    }

    public NoticeDtos.NoticeResponse get(Long noticeId) {
        NoticeVersion version = versionRepository.findLatestVersion(noticeId)
                .orElseThrow(() -> new NotFoundException("공고를 찾을 수 없습니다: notice_id=" + noticeId));
        List<NoticeAttachment> attachments = attachmentRepository.findByVersionIds(List.of(version.getId()));
        return toResponse(version, attachments);
    }

    private NoticeDtos.NoticeResponse toResponse(NoticeVersion v, List<NoticeAttachment> attachments) {
        Notice notice = v.getNotice();
        NoticeSource source = notice.getSource();

        List<NoticeDtos.DocumentResponse> documents = new ArrayList<>();
        // 문서 1번은 항상 본문
        documents.add(new NoticeDtos.DocumentResponse("body-" + v.getId(), "html", "본문", v.getBodyText(), null));
        for (NoticeAttachment a : attachments) {
            documents.add(toDocument(a));
        }

        return new NoticeDtos.NoticeResponse(
                source.getId(),
                notice.getId(),
                v.getId(),
                v.getVersionNo(),
                v.getTitle(),
                source.getOrganizationName(),
                source.getBoardName(),
                formatPostedAt(v),
                v.getPostedRaw(),
                v.getCollectedAt(),
                notice.getDetailUrl(),
                documents
        );
    }

    private NoticeDtos.DocumentResponse toDocument(NoticeAttachment a) {
        boolean isImage = "image".equals(a.getKind());
        String type = isImage ? "image" : (a.getFileExt() == null ? "file" : a.getFileExt());
        String label = isImage
                ? "본문 이미지 " + a.getPosition()
                : "첨부 · " + a.getOriginalName();
        return new NoticeDtos.DocumentResponse("att-" + a.getId(), type, label, a.getExtractedText(), a.getDownloadStatus());
    }

    // 날짜+시각 → "2026-11-10T09:00:00+09:00" / 날짜만 → "2026-11-10" / 없으면 null
    private String formatPostedAt(NoticeVersion v) {
        if (v.getPostedDate() == null) {
            return null;
        }
        if (v.getPostedTime() == null) {
            return v.getPostedDate().toString();
        }
        // toString()은 0초를 생략해서(09:00+09:00) 형식이 들쭉날쭉해진다 → 표준 형식으로 초까지 항상 출력
        return v.getPostedDate().atTime(v.getPostedTime()).atZone(KST).toOffsetDateTime()
                .format(DateTimeFormatter.ISO_OFFSET_DATE_TIME);
    }
}
