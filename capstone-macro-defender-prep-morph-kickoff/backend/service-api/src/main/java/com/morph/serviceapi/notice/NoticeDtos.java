package com.morph.serviceapi.notice;

import java.time.OffsetDateTime;
import java.util.List;

/**
 * 공고 조회 응답 모양.
 * 프론트 화면 초안(PR #2, frontend/app.js의 MOCK_NOTICES)과 같은 칸 이름을 쓴다.
 * → 프론트는 API_BASE에 주소만 넣으면 예시 데이터 대신 실제 데이터로 화면이 바뀐다.
 */
public final class NoticeDtos {

    private NoticeDtos() {
    }

    public record NoticeResponse(
            Long sourceId,
            Long noticeId,
            Long noticeVersionId,
            Integer versionNo,
            String title,
            String agency,          // 기관 이름 (sources.organization_name)
            String boardName,
            String postedAt,        // "2026-11-10T09:00:00+09:00", 시각을 모르면 "2026-11-10", 날짜도 모르면 null
            String postedRaw,       // 게시판에 적힌 원래 문자열
            OffsetDateTime collectedAt,
            String url,             // 원문 공고 주소
            List<DocumentResponse> documents
    ) {
    }

    /**
     * 화면의 "문서" 하나 = 본문 또는 첨부 하나.
     * document_id는 "body-{버전 id}" / "att-{첨부 id}" 형식이다.
     * 나중에 조건의 근거(evidence)가 어느 문서에서 나왔는지 이 id로 가리킨다.
     */
    public record DocumentResponse(
            String documentId,
            String documentType,    // "html" / 첨부 확장자("pdf", "hwp" …) / "image"
            String label,           // 화면에 보이는 이름 ("본문", "첨부 · 소득기준표.pdf")
            String text,            // 읽을 수 있는 글자. 첨부에서 아직 못 뽑았으면 null
            String downloadStatus   // 첨부만: pending / downloaded / failed
    ) {
    }
}
