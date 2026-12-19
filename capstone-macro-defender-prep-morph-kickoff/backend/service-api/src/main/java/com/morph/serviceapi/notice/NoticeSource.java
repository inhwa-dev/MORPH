package com.morph.serviceapi.notice;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import org.hibernate.annotations.Immutable;

/**
 * 수집 출처(기관 게시판) = sources 테이블 (V2). 화면에 보여 줄 칸만 매핑했다.
 *
 * @Immutable: 이 앱은 읽기만 한다. 공고 데이터는 수집 프로그램(수집·인프라 백엔드)이 DB에 직접 넣으므로,
 * 서비스 API가 실수로 고치지 못하게 막아 둔다.
 */
@Entity
@Immutable
@Table(name = "sources")
public class NoticeSource {

    @Id
    private Long id;

    @Column(name = "organization_name", nullable = false, columnDefinition = "text")
    private String organizationName;

    @Column(name = "board_name", nullable = false, columnDefinition = "text")
    private String boardName;

    protected NoticeSource() {
    }

    public Long getId() { return id; }
    public String getOrganizationName() { return organizationName; }
    public String getBoardName() { return boardName; }
}
