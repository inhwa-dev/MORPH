from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from morph_collector.hash_util import (
    compute_content_hash,
    extract_file_ext,
    normalize_text,
    parse_posted_datetime,
)
from morph_collector.models import AttachmentCandidate, ListItem, NoticeCandidate, SourceInfo
from morph_collector.sources.base import ListParseError

SEOUL_YOUTH_BASE_URL = "https://youth.seoul.go.kr"
SEOUL_YOUTH_LIST_KEY = "2303300002"
SEOUL_YOUTH_LIST_URL = f"{SEOUL_YOUTH_BASE_URL}/bbs/list.do?key={SEOUL_YOUTH_LIST_KEY}"

SEOUL_YOUTH_SOURCE = SourceInfo(
    source_key="seoul_youth",
    organization_name="서울특별시 청년몽땅정보통",
    board_name="공지사항",
    list_url=SEOUL_YOUTH_LIST_URL,
    terms_status="conditional",
    terms_note=(
        "robots.txt 404 부재, 상세 페이지 공공누리 미부착"
        "(서울시 저작권 정책상 미부착 자료 사전 협의 필요, 영리·제3자 재배포 금지)"
    ),
    policy_url="https://www.seoul.go.kr/helper/copyright.do",
    allowed_origins=(SEOUL_YOUTH_BASE_URL,),
)

_GO_VIEW_RE = re.compile(r"goView\(\s*['\"](\d+)['\"]\s*\)")
_EMPTY_BOARD_MARKERS = (
    "등록된 게시물이 없습니다",
    "등록된 게시글이 없습니다",
    "게시글이 없습니다",
    "조회된 데이터가 없습니다",
    "검색결과가 없습니다",
)


def build_detail_url(pst_sn: str) -> str:
    return f"{SEOUL_YOUTH_BASE_URL}/bbs/view.do?key={SEOUL_YOUTH_LIST_KEY}&pstSn={pst_sn}"


def _find_notice_table(soup: BeautifulSoup):
    for table in soup.find_all("table"):
        headers_text = " ".join(normalize_text(th.get_text(" ")) for th in table.find_all("th"))
        if "제목" in headers_text and ("번호" in headers_text or "등록일" in headers_text):
            return table
        if table.find("a", onclick=_GO_VIEW_RE):
            return table
    return None


def parse_list_html(html: str) -> list[ListItem]:
    soup = BeautifulSoup(html, "html.parser")
    table = _find_notice_table(soup)
    if table is None:
        raise ListParseError("Could not find expected Seoul Youth notice list table structure")

    items: list[ListItem] = []
    seen: set[str] = set()
    data_rows = [tr for tr in table.find_all("tr") if tr.find("td") is not None]

    for tr in data_rows:
        link = tr.find("a", onclick=_GO_VIEW_RE)
        if not link:
            continue
        match = _GO_VIEW_RE.search(link.get("onclick", ""))
        if not match:
            continue
        pst_sn = match.group(1)
        if pst_sn in seen:
            continue
        seen.add(pst_sn)

        title_span = link.find("span", class_="ti")
        title = normalize_text(title_span.get_text(" ") if title_span else link.get_text(" "))

        date_td = tr.find("td", attrs={"data-cell-header": "등록일"})
        posted_raw = normalize_text(date_td.get_text(" ")) if date_td else None
        if posted_raw == "":
            posted_raw = None

        att_td = tr.find("td", attrs={"data-cell-header": "첨부파일"})
        has_att = bool(att_td and (att_td.find("span") or att_td.find("img") or att_td.find("i")))

        items.append(
            ListItem(
                original_no=pst_sn,
                title=title,
                detail_url=build_detail_url(pst_sn),
                posted_raw=posted_raw,
                has_attachment_hint=has_att,
            )
        )

    if not items:
        if not data_rows:
            return []
        table_text = normalize_text(table.get_text(" "))
        if any(marker in table_text for marker in _EMPTY_BOARD_MARKERS):
            return []
        raise ListParseError(
            "Notice list table has data rows, but no goView() notice links could be parsed"
        )

    return items


def parse_detail_html(html: str, pst_sn: str, detail_url: str) -> NoticeCandidate:
    soup = BeautifulSoup(html, "html.parser")
    board_view = soup.find("div", class_="board-view")
    if not board_view:
        raise ValueError(f"Could not find .board-view container for pstSn={pst_sn}")

    header = board_view.find("div", class_="view-header")
    title_el = header.find("h4") if header else None
    if not title_el:
        raise ValueError(f"Could not find notice title (h4) for pstSn={pst_sn}")
    title = normalize_text(title_el.get_text(" "))
    if not title:
        raise ValueError(f"Empty notice title for pstSn={pst_sn}")

    posted_raw: str | None = None
    if header:
        for li in header.select("ul.info li"):
            date_icon = li.find("i", class_="date")
            if date_icon:
                li_copy = BeautifulSoup(str(li), "html.parser")
                for icon in li_copy.find_all("i"):
                    icon.decompose()
                candidate_raw = normalize_text(li_copy.get_text(" "))
                if candidate_raw:
                    posted_raw = candidate_raw
                break

    posted_date, posted_time = parse_posted_datetime(posted_raw)

    view_cont = board_view.find("div", class_="view-cont")
    body_container = view_cont.find("div", class_="txt") if view_cont else None
    if body_container is None:
        body_container = view_cont

    if body_container is not None:
        body_html = body_container.decode_contents().strip()
        body_text = normalize_text(body_container.get_text("\n"))
    else:
        body_html = ""
        body_text = ""

    attachments: list[AttachmentCandidate] = []
    seen_file_urls: set[str] = set()

    view_file = board_view.find("div", class_="view-file")
    if view_file:
        file_links = view_file.select('a[title="다운로드"][href]')
        if not file_links:
            file_links = [
                a for a in view_file.find_all("a", href=True) if "fileDown.do" in a.get("href", "")
            ]
        for a in file_links:
            href = a.get("href", "").strip()
            if not href or href.lower().startswith("javascript:"):
                continue
            abs_url = urljoin(SEOUL_YOUTH_BASE_URL, href)
            if abs_url in seen_file_urls:
                continue
            seen_file_urls.add(abs_url)
            original_name = normalize_text(a.get_text(" "))
            if not original_name:
                original_name = f"attachment-{len(attachments) + 1}"
            attachments.append(
                AttachmentCandidate(
                    kind="file",
                    position=None,
                    original_name=original_name,
                    file_ext=extract_file_ext(original_name),
                    source_url=abs_url,
                )
            )

    if body_container is not None:
        img_pos = 0
        for img in body_container.find_all("img", src=True):
            src = img.get("src", "").strip()
            if not src or src.lower().startswith("data:"):
                continue
            abs_img_url = urljoin(SEOUL_YOUTH_BASE_URL, src)
            img_pos += 1
            alt_text = normalize_text(img.get("alt", "")) or None
            attachments.append(
                AttachmentCandidate(
                    kind="image",
                    position=img_pos,
                    original_name=alt_text,
                    file_ext=extract_file_ext(abs_img_url),
                    source_url=abs_img_url,
                )
            )

    content_hash = compute_content_hash(title, body_text, posted_raw, attachments)

    return NoticeCandidate(
        original_no=pst_sn,
        compare_key=f"pstSn={pst_sn}",
        detail_url=detail_url,
        title=title,
        body_html=body_html,
        body_text=body_text,
        posted_raw=posted_raw,
        posted_date=posted_date,
        posted_time=posted_time,
        content_hash=content_hash,
        attachments=attachments,
    )


class SeoulYouthAdapter:
    """Site adapter for Seoul Youth Portal (청년몽땅정보통) notice board."""

    source_info: SourceInfo = SEOUL_YOUTH_SOURCE

    def build_detail_url(self, notice_id: str) -> str:
        return build_detail_url(notice_id)

    def parse_list_html(self, html: str) -> list[ListItem]:
        return parse_list_html(html)

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        return parse_detail_html(html, notice_id, detail_url)
