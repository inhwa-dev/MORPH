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

GH_APPLY_BASE_URL = "https://apply.gh.or.kr"
GH_CDN_ORIGIN = "https://apply-cdn.gh.or.kr"

GH_PURCHASE_RENT_BOARD_CODE = "sr7155"
GH_RENT_HOUSE_BOARD_CODE = "sr7150"

GH_PURCHASE_RENT_LIST_URL = (
    f"{GH_APPLY_BASE_URL}/sb/sr/{GH_PURCHASE_RENT_BOARD_CODE}/selectPbancRentHouseList.do"
)
GH_RENT_HOUSE_LIST_URL = (
    f"{GH_APPLY_BASE_URL}/sb/sr/{GH_RENT_HOUSE_BOARD_CODE}/selectPbancRentHouseList.do"
)

_GH_TERMS_NOTE = (
    "robots.txt 200 OK 허용(본문 apply.gh.or.kr, 첨부 apply-cdn.gh.or.kr). "
    "단, 청약센터 페이지 내 저작권정책·이용약관 링크 및 공공누리(KOGL) 미부착"
    "(대표 www.gh.or.kr은 Disallow: /). "
    "팀 채택 및 이용 범위 확인 전 기본 설정 비활성(default_active=false) 유지."
)

GH_PURCHASE_RENT_SOURCE = SourceInfo(
    source_key="gh_purchase_rent",
    organization_name="경기주택도시공사(GH) 주택청약·임대센터",
    board_name="청약공고 · 매입임대 (청년 주거 우선)",
    list_url=GH_PURCHASE_RENT_LIST_URL,
    terms_status="unverified",
    terms_note=_GH_TERMS_NOTE,
    policy_url=f"{GH_APPLY_BASE_URL}/",
    allowed_origins=(GH_APPLY_BASE_URL, GH_CDN_ORIGIN),
    default_active=False,
)

GH_RENT_HOUSE_SOURCE = SourceInfo(
    source_key="gh_rent_house",
    organization_name="경기주택도시공사(GH) 주택청약·임대센터",
    board_name="청약공고 · 임대주택 (청년 주거 우선)",
    list_url=GH_RENT_HOUSE_LIST_URL,
    terms_status="unverified",
    terms_note=_GH_TERMS_NOTE,
    policy_url=f"{GH_APPLY_BASE_URL}/",
    allowed_origins=(GH_APPLY_BASE_URL, GH_CDN_ORIGIN),
    default_active=False,
)

_DATE_RE = re.compile(r"\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}")
_TRAILING_SIZE_RE = re.compile(
    r"\s*\(\s*\d[\d,\.]*\s*(?:Byte|Bytes|B|KB|MB|GB)\s*\)\s*$", re.IGNORECASE
)
_CORRECTION_TITLE_RE = re.compile(r"(\[\s*정정[^\]]*\]|정정\s*공고|\[\s*변경[^\]]*\]|변경\s*공고)")
_EMPTY_BOARD_MARKERS = (
    "조회된 데이터가 없습니다",
    "등록된 공고가 없습니다",
    "등록된 게시물이 없습니다",
    "등록된 게시글이 없습니다",
    "검색결과가 없습니다",
)
_KNOWN_IMAGE_EXTS = frozenset({"png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "tif", "tiff"})
_PRIMARY_YOUTH_HOUSING_KEYWORDS = (
    "청년",
    "대학생",
    "사회초년",
    "행복주택",
    "창업",
    "일자리연계",
    "기숙사",
)
_SECONDARY_YOUTH_HOUSING_KEYWORDS = (
    "매입임대",
    "특화형",
    "신혼",
    "전세임대",
)


def parse_notice_id_parts(notice_id: str) -> tuple[str, str]:
    """Split 'pbancNo[:pbancKndCd]' into (pbanc_no, pbanc_knd_cd).

    original_no and compare_key intentionally use ONLY pbanc_no so that:
    - In-place edits on the same GH post (even if pbancKndCd changes 01 -> 02)
      update the same notices row and increment notice_versions.version_no.
    - Separate correction posts (which receive a new pbancNo) are stored as
      distinct notices rows rather than overwritten onto the original post.
    """
    cleaned = notice_id.strip()
    if not cleaned:
        raise ValueError("GH notice ID (pbancNo) must not be empty")
    if ":" in cleaned:
        pbanc_no, pbanc_knd_cd = cleaned.split(":", 1)
        pbanc_no = pbanc_no.strip()
        pbanc_knd_cd = pbanc_knd_cd.strip() or "01"
    else:
        pbanc_no, pbanc_knd_cd = cleaned, "01"
    if not pbanc_no:
        raise ValueError(f"Invalid GH notice ID: {notice_id}")
    return pbanc_no, pbanc_knd_cd


def is_correction_notice_title(title: str) -> bool:
    """Return True when a GH notice title indicates a correction/amendment notice."""
    return bool(_CORRECTION_TITLE_RE.search(title or ""))


def build_detail_url(board_code: str, notice_id: str) -> str:
    pbanc_no, pbanc_knd_cd = parse_notice_id_parts(notice_id)
    return (
        f"{GH_APPLY_BASE_URL}/sb/sr/{board_code}/selectPbancDetailView.do"
        f"?pbancNo={pbanc_no}&pbancKndCd={pbanc_knd_cd}"
    )


def _clean_filename(raw_name: str) -> str:
    return _TRAILING_SIZE_RE.sub("", normalize_text(raw_name)).strip()


def _youth_housing_priority(title: str, biz_type: str) -> int:
    combined = f"{biz_type} {title}"
    if any(kw in combined for kw in _PRIMARY_YOUTH_HOUSING_KEYWORDS):
        return 0
    if any(kw in combined for kw in _SECONDARY_YOUTH_HOUSING_KEYWORDS):
        return 1
    return 2


def _find_notice_table(soup: BeautifulSoup):
    for table in soup.find_all("table"):
        if table.find("a", attrs={"data-pbancno": True}):
            return table
        headers_text = " ".join(normalize_text(th.get_text(" ")) for th in table.find_all("th"))
        if "공고명" in headers_text and ("유형" in headers_text or "게시일" in headers_text):
            return table
    return None


def parse_list_html(html: str, *, board_code: str) -> list[ListItem]:
    soup = BeautifulSoup(html, "html.parser")
    table = _find_notice_table(soup)
    if table is None:
        raise ListParseError(f"Could not find expected GH ({board_code}) notice list table structure")

    ranked_items: list[tuple[int, int, ListItem]] = []
    seen: set[str] = set()
    data_rows = [tr for tr in table.find_all("tr") if tr.find("td") is not None]

    for row_idx, tr in enumerate(data_rows):
        link = tr.find("a", attrs={"data-pbancno": True})
        if not link:
            continue
        pbanc_no = (link.get("data-pbancno") or "").strip()
        if not pbanc_no or pbanc_no in seen:
            continue
        seen.add(pbanc_no)

        pbanc_knd_cd = (link.get("data-pbanckndcd") or "01").strip() or "01"
        biz_type = normalize_text(link.get("data-biztynm") or "")
        title = normalize_text(link.get_text(" "))

        title_td = link.find_parent("td")
        posted_raw: str | None = None
        for td in tr.find_all("td"):
            if td is title_td:
                continue
            td_text = normalize_text(td.get_text(" "))
            match = _DATE_RE.search(td_text)
            if match:
                posted_raw = match.group(0)
                break

        has_att = any(
            re.search(r"(pdf|hwp)\.png", img.get("src", ""), re.IGNORECASE)
            or "파일" in (img.get("alt") or "")
            for img in tr.find_all("img")
        )

        detail_url = build_detail_url(board_code, f"{pbanc_no}:{pbanc_knd_cd}")
        item = ListItem(
            original_no=pbanc_no,
            title=title,
            detail_url=detail_url,
            posted_raw=posted_raw,
            has_attachment_hint=has_att,
        )
        ranked_items.append((_youth_housing_priority(title, biz_type), row_idx, item))

    if not ranked_items:
        if not data_rows:
            return []
        table_text = normalize_text(table.get_text(" "))
        if any(marker in table_text for marker in _EMPTY_BOARD_MARKERS):
            return []
        raise ListParseError(
            f"GH ({board_code}) notice list table has data rows, but no data-pbancNo links could be parsed"
        )

    ranked_items.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in ranked_items]


def _extract_detail_table_fields(table) -> dict[str, tuple[str, object]]:
    fields: dict[str, tuple[str, object]] = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        idx = 0
        while idx < len(cells):
            cell = cells[idx]
            if cell.name == "th":
                label = normalize_text(cell.get_text(" "))
                if idx + 1 < len(cells) and cells[idx + 1].name == "td":
                    val_td = cells[idx + 1]
                    fields[label] = (normalize_text(val_td.get_text(" ")), val_td)
                    idx += 2
                    continue
            idx += 1
    return fields


def _extract_table_summary_lines(table, *, skip_labels: set[str]) -> list[str]:
    lines: list[str] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        idx = 0
        while idx < len(cells):
            cell = cells[idx]
            if cell.name == "th":
                label = normalize_text(cell.get_text(" "))
                if idx + 1 < len(cells) and cells[idx + 1].name == "td":
                    if label and label not in skip_labels:
                        td_clone = BeautifulSoup(str(cells[idx + 1]), "html.parser")
                        for btn in td_clone.find_all("button"):
                            btn.decompose()
                        val_text = normalize_text(td_clone.get_text(" "))
                        if val_text and val_text != "~":
                            lines.append(f"{label}: {val_text}")
                    idx += 2
                    continue
            idx += 1
    return lines


def parse_detail_html(html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
    pbanc_no, _ = parse_notice_id_parts(notice_id)
    soup = BeautifulSoup(html, "html.parser")

    sub_textbox = soup.find("div", class_="sub_textbox")
    info_table = None
    search_root = sub_textbox if sub_textbox is not None else soup

    for table in search_root.find_all("table"):
        ths = [normalize_text(th.get_text(" ")) for th in table.find_all("th")]
        if "공고명" in ths:
            info_table = table
            break

    if info_table is None:
        raise ValueError(f"Could not find GH detail info table (공고명) for pbancNo={pbanc_no}")

    container = sub_textbox if sub_textbox is not None else info_table.parent
    fields = _extract_detail_table_fields(info_table)

    title = fields.get("공고명", ("", None))[0]
    if not title:
        raise ValueError(f"Empty notice title (공고명) for pbancNo={pbanc_no}")

    posted_raw = fields.get("공고일", ("", None))[0] or None
    posted_date, posted_time = parse_posted_datetime(posted_raw)

    # Assemble clean structured body text without redundant download/preview button noise
    body_sections: list[str] = []
    meta_lines = _extract_table_summary_lines(info_table, skip_labels={"공고명", "공고문"})
    if meta_lines:
        body_sections.append("\n".join(meta_lines))

    for table in container.find_all("table"):
        if table is info_table:
            continue
        caption_el = table.find("caption")
        caption = normalize_text(caption_el.get_text(" ")) if caption_el else ""
        tbl_lines = _extract_table_summary_lines(table, skip_labels=set())
        if tbl_lines:
            if caption:
                body_sections.append(f"[{caption}]\n" + "\n".join(tbl_lines))
            else:
                body_sections.append("\n".join(tbl_lines))

    for bg_box in container.find_all("div", class_="bg_box"):
        box_text = normalize_text(bg_box.get_text("\n"))
        if box_text:
            body_sections.append(box_text)

    body_html = container.decode_contents().strip()
    body_text = normalize_text("\n\n".join(body_sections))

    # Deduplicate GH attachment download links (each file has both filename <a> and icon button <a>)
    file_url_order: list[str] = []
    file_url_names: dict[str, str] = {}
    for a in container.find_all("a", href=True):
        href = a.get("href", "").strip()
        if not href or href.lower().startswith("javascript:"):
            continue
        if "selectfiledown.do" not in href.lower():
            continue
        abs_url = urljoin(GH_APPLY_BASE_URL, href)
        candidate_name = _clean_filename(a.get_text(" "))
        if abs_url not in file_url_names:
            file_url_order.append(abs_url)
            file_url_names[abs_url] = candidate_name
        elif not file_url_names[abs_url] and candidate_name:
            file_url_names[abs_url] = candidate_name

    attachments: list[AttachmentCandidate] = []
    for idx, abs_url in enumerate(file_url_order, start=1):
        original_name = file_url_names[abs_url] or f"attachment-{idx}"
        attachments.append(
            AttachmentCandidate(
                kind="file",
                position=None,
                original_name=original_name,
                file_ext=extract_file_ext(original_name),
                source_url=abs_url,
            )
        )

    # Complex/floorplan images (only inside .ltab_content, excluding UI icons like pdf.png/hwp.png)
    img_pos = 0
    seen_img_urls: set[str] = set()
    for img_box in container.find_all("div", class_="ltab_content"):
        for img in img_box.find_all("img", src=True):
            src = img.get("src", "").strip()
            if not src or src.lower().startswith("data:"):
                continue
            abs_img_url = urljoin(GH_APPLY_BASE_URL, src)
            if abs_img_url in seen_img_urls:
                continue
            seen_img_urls.add(abs_img_url)
            img_pos += 1
            alt_text = normalize_text(img.get("alt", "")) or None
            raw_img_ext = extract_file_ext(abs_img_url)
            img_ext = raw_img_ext if raw_img_ext in _KNOWN_IMAGE_EXTS else None
            attachments.append(
                AttachmentCandidate(
                    kind="image",
                    position=img_pos,
                    original_name=alt_text,
                    file_ext=img_ext,
                    source_url=abs_img_url,
                )
            )

    content_hash = compute_content_hash(title, body_text, posted_raw, attachments)

    return NoticeCandidate(
        original_no=pbanc_no,
        compare_key=f"pbancNo={pbanc_no}",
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


class GhApplyAdapter:
    """Parameterized site adapter for GH Housing Subscription Center (임대주택 / 매입임대)."""

    def __init__(self, *, source_info: SourceInfo, board_code: str) -> None:
        self.source_info = source_info
        self.board_code = board_code

    def build_detail_url(self, notice_id: str) -> str:
        return build_detail_url(self.board_code, notice_id)

    def parse_list_html(self, html: str) -> list[ListItem]:
        return parse_list_html(html, board_code=self.board_code)

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        return parse_detail_html(html, notice_id, detail_url)


class GhPurchaseRentAdapter(GhApplyAdapter):
    """GH 매입임대주택 청약공고 (sr7155, 청년 주거 우선)."""

    def __init__(self) -> None:
        super().__init__(
            source_info=GH_PURCHASE_RENT_SOURCE,
            board_code=GH_PURCHASE_RENT_BOARD_CODE,
        )


class GhRentHouseAdapter(GhApplyAdapter):
    """GH 임대주택 청약공고 (sr7150, 청년 주거 우선)."""

    def __init__(self) -> None:
        super().__init__(
            source_info=GH_RENT_HOUSE_SOURCE,
            board_code=GH_RENT_HOUSE_BOARD_CODE,
        )
