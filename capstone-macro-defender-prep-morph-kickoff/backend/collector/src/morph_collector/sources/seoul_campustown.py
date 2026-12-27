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

SEOUL_CAMPUSTOWN_BASE_URL = "https://campustown.seoul.go.kr"
SEOUL_CAMPUSTOWN_BOARD_ID = "university_news"
SEOUL_CAMPUSTOWN_LIST_URL = (
    f"{SEOUL_CAMPUSTOWN_BASE_URL}/site/main/board/{SEOUL_CAMPUSTOWN_BOARD_ID}/list"
)

SEOUL_CAMPUSTOWN_SOURCE = SourceInfo(
    source_key="seoul_campustown",
    organization_name="서울특별시 캠퍼스타운",
    board_name="캠타프로그램 (대학별 청년 창업·교육 모집)",
    list_url=SEOUL_CAMPUSTOWN_LIST_URL,
    terms_status="site_policy_silent",
    terms_note=(
        "포털에서 명시적인 자동 수집 금지 조항이 확인되지 않아 팀 기준에 따라 "
        "로컬 자동 수집·보관·분석을 진행할 수 있는 출처로 등록. "
        "첨부의 공공누리 미표시와 서울시 정책의 사전 협의 안내는 확인됨. "
        "기관의 이용허락을 받은 상태로 기록하지 않으며, 실행 전 출처 활성화와 robots 검사가 필요."
    ),
    policy_url="https://www.seoul.go.kr/helper/copyright.do",
    allowed_origins=(SEOUL_CAMPUSTOWN_BASE_URL,),
    default_active=False,
)

_DETAIL_HREF_RE = re.compile(r"/site/main/board/university_news/(\d+)(?:[?#]|$)")
_DATE_RE = re.compile(r"\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}")
_TRAILING_SIZE_RE = re.compile(
    r"\s*\(\s*\d[\d,\.]*\s*(?:Byte|Bytes|B|KB|MB|GB)\s*\)\s*$", re.IGNORECASE
)
_EMPTY_BOARD_MARKERS = (
    "등록된 게시물이 없습니다",
    "등록된 게시글이 없습니다",
    "게시글이 없습니다",
    "조회된 데이터가 없습니다",
    "검색결과가 없습니다",
)
_YOUTH_STARTUP_EDU_KEYWORDS = (
    "창업",
    "교육",
    "모집",
    "경진대회",
    "멘토링",
    "컨설팅",
    "입주",
    "특강",
    "아카데미",
    "인턴",
    "캠퍼스타운",
    "청년",
    "대학",
    "해커톤",
    "부트캠프",
    "프로그램",
)


def build_detail_url(ba_id: str) -> str:
    cleaned = ba_id.strip()
    if not cleaned:
        raise ValueError("Seoul Campustown notice ID (ba_id) must not be empty")
    return f"{SEOUL_CAMPUSTOWN_BASE_URL}/site/main/board/{SEOUL_CAMPUSTOWN_BOARD_ID}/{cleaned}"


def _clean_filename(raw_name: str) -> str:
    cleaned = _TRAILING_SIZE_RE.sub("", normalize_text(raw_name)).strip()
    return cleaned


def _priority_rank(title: str, category: str) -> int:
    combined = f"{category} {title}"
    if any(keyword in combined for keyword in _YOUTH_STARTUP_EDU_KEYWORDS):
        return 0
    return 1


def _find_notice_table(soup: BeautifulSoup):
    for table in soup.find_all("table"):
        if table.find("a", href=_DETAIL_HREF_RE):
            return table
        if table.find("td", class_="title") or table.find("td", class_="date"):
            return table
        headers_text = " ".join(normalize_text(th.get_text(" ")) for th in table.find_all("th"))
        if "제목" in headers_text and ("번호" in headers_text or "등록일" in headers_text or "작성일" in headers_text):
            return table
    return None


def parse_list_html(html: str) -> list[ListItem]:
    soup = BeautifulSoup(html, "html.parser")
    table = _find_notice_table(soup)
    if table is None:
        raise ListParseError("Could not find expected Seoul Campustown notice list table structure")

    ranked_items: list[tuple[int, int, ListItem]] = []
    seen: set[str] = set()
    data_rows = [tr for tr in table.find_all("tr") if tr.find("td") is not None]

    for row_idx, tr in enumerate(data_rows):
        link = tr.find("a", href=_DETAIL_HREF_RE)
        if not link:
            continue
        match = _DETAIL_HREF_RE.search(link.get("href", ""))
        if not match:
            continue
        ba_id = match.group(1)
        if ba_id in seen:
            continue
        seen.add(ba_id)

        title = normalize_text(link.get_text(" "))
        cat_td = tr.find("td", class_="category")
        category = normalize_text(cat_td.get_text(" ")) if cat_td else ""

        date_td = tr.find("td", class_="date")
        posted_raw = normalize_text(date_td.get_text(" ")) if date_td else None
        if not posted_raw:
            title_td = link.find_parent("td")
            for td in tr.find_all("td"):
                if td is title_td:
                    continue
                td_text = normalize_text(td.get_text(" "))
                date_match = _DATE_RE.search(td_text)
                if date_match:
                    posted_raw = date_match.group(0)
                    break
        if posted_raw == "":
            posted_raw = None

        has_att = bool(tr.find(class_=re.compile(r"file|attach", re.IGNORECASE)))
        item = ListItem(
            original_no=ba_id,
            title=title,
            detail_url=build_detail_url(ba_id),
            posted_raw=posted_raw,
            has_attachment_hint=has_att,
        )
        ranked_items.append((_priority_rank(title, category), row_idx, item))

    if not ranked_items:
        if not data_rows:
            return []
        table_text = normalize_text(table.get_text(" "))
        if any(marker in table_text for marker in _EMPTY_BOARD_MARKERS):
            return []
        raise ListParseError(
            "Seoul Campustown notice list table has data rows, but no university_news links could be parsed"
        )

    ranked_items.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in ranked_items]


def parse_detail_html(html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
    soup = BeautifulSoup(html, "html.parser")
    board_wrap = soup.find("div", class_="board_detail_wrap")
    if not board_wrap:
        raise ValueError(f"Could not find .board_detail_wrap container for baId={notice_id}")

    title_container = board_wrap.find("div", class_="detail_title")
    title_el = None
    if title_container is not None:
        title_el = title_container.find(["h3", "h4", "h2"]) or title_container
    if title_el is None:
        raise ValueError(f"Could not find notice title (.detail_title) for baId={notice_id}")
    title = normalize_text(title_el.get_text(" "))
    if not title:
        raise ValueError(f"Empty notice title for baId={notice_id}")

    posted_raw: str | None = None
    detail_sub = board_wrap.find("div", class_="detail_sub")
    if detail_sub is not None:
        for li in detail_sub.find_all("li"):
            li_text = normalize_text(li.get_text(" "))
            if "등록일" in li_text or "작성일" in li_text:
                cleaned_date = re.sub(r"^(?:등록일|작성일)\s*[:：]?\s*", "", li_text).strip()
                if cleaned_date:
                    posted_raw = cleaned_date
                break
        if posted_raw is None:
            sub_match = _DATE_RE.search(normalize_text(detail_sub.get_text(" ")))
            if sub_match:
                posted_raw = sub_match.group(0)

    posted_date, posted_time = parse_posted_datetime(posted_raw)

    body_container = board_wrap.find("div", class_="board_detail_cont")
    if body_container is not None:
        body_html = body_container.decode_contents().strip()
        body_text = normalize_text(body_container.get_text("\n"))
    else:
        body_html = ""
        body_text = ""

    attachments: list[AttachmentCandidate] = []
    seen_file_urls: set[str] = set()

    file_box = board_wrap.find("div", class_="board_detail_file")
    if file_box is not None:
        file_links = file_box.select("a.file_download[href]")
        if not file_links:
            file_links = [
                a
                for a in file_box.find_all("a", href=True)
                if "/file/download/" in a.get("href", "")
            ]
        for a in file_links:
            href = a.get("href", "").strip()
            if not href or href.lower().startswith("javascript:"):
                continue
            abs_url = urljoin(SEOUL_CAMPUSTOWN_BASE_URL, href)
            if abs_url in seen_file_urls:
                continue
            seen_file_urls.add(abs_url)

            strong_el = a.find("strong")
            raw_name = strong_el.get_text(" ") if strong_el else a.get_text(" ")
            original_name = _clean_filename(raw_name)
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
            abs_img_url = urljoin(SEOUL_CAMPUSTOWN_BASE_URL, src)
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
        original_no=notice_id,
        compare_key=f"baId={notice_id}",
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


class SeoulCampustownAdapter:
    """Site adapter for Seoul Campustown (서울캠퍼스타운) university startup/education notices."""

    source_info: SourceInfo = SEOUL_CAMPUSTOWN_SOURCE

    def build_detail_url(self, notice_id: str) -> str:
        return build_detail_url(notice_id)

    def parse_list_html(self, html: str) -> list[ListItem]:
        return parse_list_html(html)

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        return parse_detail_html(html, notice_id, detail_url)
