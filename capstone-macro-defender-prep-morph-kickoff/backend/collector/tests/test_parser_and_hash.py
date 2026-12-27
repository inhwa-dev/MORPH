from __future__ import annotations

from datetime import date, time
from pathlib import Path

import pytest

from morph_collector.hash_util import (
    compute_content_hash,
    extract_file_ext,
    parse_posted_datetime,
    sha256_bytes,
    sha256_file,
)
from morph_collector.models import AttachmentCandidate
from morph_collector.pdf_extractor import (
    PdfIntegrityError,
    PdfTextExtractionError,
    extract_pdf_text,
    validate_pdf_bytes,
)
from morph_collector.repository import persist_attachment_blob
from morph_collector.sources.base import ListParseError
from morph_collector.sources.seoul_youth import parse_detail_html, parse_list_html

SAMPLE_LIST_HTML = """
<table>
  <tbody>
    <tr>
      <th scope="col">번호</th><th scope="col">제목</th><th scope="col">첨부</th><th scope="col">조회수</th><th scope="col">등록일</th>
    </tr>
    <tr class="top-fix">
      <td data-cell-header="번호">상단고정</td>
      <td data-cell-header="제목">
        <div class="tit">
          <a href="#none" onclick="goView('2612010003')">
            <span class="ti">[모집공고] 2027년 서울영커리언스 인턴십 참여기업 모집 수정 공고</span>
          </a>
        </div>
      </td>
      <td data-cell-header="첨부파일"><span class="ico-file">첨부</span></td>
      <td data-cell-header="조회수">120</td>
      <td data-cell-header="등록일">2026-12-01</td>
    </tr>
  </tbody>
</table>
"""

SAMPLE_EMPTY_LIST_HTML = """
<table>
  <tbody>
    <tr>
      <th scope="col">번호</th><th scope="col">제목</th><th scope="col">등록일</th>
    </tr>
    <tr>
      <td colspan="3">등록된 게시물이 없습니다.</td>
    </tr>
  </tbody>
</table>
"""

SAMPLE_BROKEN_ROWS_HTML = """
<table>
  <tbody>
    <tr>
      <th scope="col">번호</th><th scope="col">제목</th><th scope="col">등록일</th>
    </tr>
    <tr>
      <td>1</td>
      <td><a href="/changed/layout/999">개편된 링크 구조 공고</a></td>
      <td>2026-12-16</td>
    </tr>
  </tbody>
</table>
"""

SAMPLE_DETAIL_HTML_V1 = """
<div class="board-view">
  <div class="view-header">
    <div class="tit"><h4>2026년 서울시 청년 마음건강 지원사업 4차 참여자 모집 공고</h4></div>
    <ul class="info">
      <li><i class="hit">조회수</i>100</li>
      <li><i class="date">등록일</i>2026-08-27</li>
    </ul>
  </div>
  <div class="view-cont">
    <div class="txt">
      <p>서울 거주 만 19세~39세 청년을 대상으로 합니다.</p>
      <p>신청기간: 2026. 8. 28. ~ 2026. 9. 10.</p>
      <img src="/upload/poster01.PNG" alt="사업 포스터" />
    </div>
  </div>
  <div class="view-file">
    <ul>
      <li>
        <a title="다운로드" href="/atch/fileDown.do?cnncSn=2608270014&cnncTy=bbs&ordr=1">공고문.HWPX</a>
        <a title="새창열림" href="javascript:void(0);" onclick="previewAjax()">바로보기</a>
      </li>
      <li>
        <a title="다운로드" href="/atch/fileDown.do?cnncSn=2608270014&cnncTy=bbs&ordr=2">공고문.PDF</a>
      </li>
    </ul>
  </div>
</div>
"""

SAMPLE_DETAIL_HTML_NOISE_ONLY = SAMPLE_DETAIL_HTML_V1.replace(
    "<li><i class=\"hit\">조회수</i>100</li>",
    "<li><i class=\"hit\">조회수</i>999</li>",
).replace(
    "<p>서울 거주 만 19세~39세 청년을 대상으로 합니다.</p>",
    "<div class='wrapper'><span style='color:blue'>서울 거주 만 19세~39세 청년을 대상으로 합니다.</span></div>",
)


def build_minimal_pdf(text: str | None) -> bytes:
    """Generate a valid minimal PDF 1.4 binary in pure Python for compatibility tests."""
    if text is None:
        stream_bytes = b""
    else:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_bytes = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\n"
            b"endobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        ),
    ]

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


def test_parse_posted_datetime_never_fabricates_time() -> None:
    d, t = parse_posted_datetime("2026-12-01")
    assert d == date(2026, 12, 1)
    assert t is None

    d2, t2 = parse_posted_datetime("2026.11.10 09:30")
    assert d2 == date(2026, 11, 10)
    assert t2 == time(9, 30, 0)

    d3, t3 = parse_posted_datetime("날짜미상")
    assert d3 is None
    assert t3 is None


def test_extract_file_ext_is_always_lowercase() -> None:
    assert extract_file_ext("모집공고문.PDF") == "pdf"
    assert extract_file_ext("붙임 1. 서식.HWPX") == "hwpx"
    assert extract_file_ext("https://youth.seoul.go.kr/upload/poster01.PNG?v=1") == "png"
    assert extract_file_ext("no_extension") is None
    assert extract_file_ext("2026.공고") is None


def test_parse_list_html() -> None:
    items = parse_list_html(SAMPLE_LIST_HTML)
    assert len(items) == 1
    assert items[0].original_no == "2612010003"
    assert items[0].posted_raw == "2026-12-01"
    assert items[0].has_attachment_hint is True
    assert items[0].detail_url.endswith("pstSn=2612010003")


def test_parse_list_html_distinguishes_empty_board_from_parse_failure() -> None:
    assert parse_list_html(SAMPLE_EMPTY_LIST_HTML) == []

    with pytest.raises(ListParseError):
        parse_list_html("<html><body><h1>시스템 점검 안내</h1></body></html>")

    with pytest.raises(ListParseError):
        parse_list_html(SAMPLE_BROKEN_ROWS_HTML)


def test_parse_detail_html_and_content_hash_stability() -> None:
    url = "https://youth.seoul.go.kr/bbs/view.do?key=2303300002&pstSn=2608270014"
    c1 = parse_detail_html(SAMPLE_DETAIL_HTML_V1, "2608270014", url)
    c2 = parse_detail_html(SAMPLE_DETAIL_HTML_NOISE_ONLY, "2608270014", url)

    assert c1.original_no == "2608270014"
    assert c1.compare_key == "pstSn=2608270014"
    assert c1.posted_date == date(2026, 8, 27)
    assert c1.posted_time is None
    assert "만 19세~39세" in c1.body_text

    files = [a for a in c1.attachments if a.kind == "file"]
    images = [a for a in c1.attachments if a.kind == "image"]
    assert len(files) == 2
    assert all(f.position is None for f in files)
    assert {f.file_ext for f in files} == {"hwpx", "pdf"}
    assert len(images) == 1
    assert images[0].position == 1
    assert images[0].file_ext == "png"

    assert c1.content_hash == c2.content_hash


def test_content_hash_changes_on_body_or_attachment_change() -> None:
    att1 = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="a.pdf",
            file_ext="pdf",
            source_url="https://example.org/1",
        )
    ]
    att2 = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="a_v2.pdf",
            file_ext="pdf",
            source_url="https://example.org/2",
        )
    ]
    h1 = compute_content_hash("제목", "본문 A", "2026-12-01", att1)
    h2 = compute_content_hash("제목", "본문 B (수정)", "2026-12-01", att1)
    h3 = compute_content_hash("제목", "본문 A", "2026-12-01", att2)
    assert h1 != h2
    assert h1 != h3


def test_pdf_extractor_reads_valid_synthetic_pdf_and_rejects_invalid_or_blank(tmp_path: Path) -> None:
    valid_pdf = tmp_path / "synthetic_valid.pdf"
    valid_pdf.write_bytes(build_minimal_pdf("MORPH Synthetic PDF 2026"))
    extracted = extract_pdf_text(valid_pdf)
    assert "[1쪽]" in extracted
    assert "MORPH Synthetic PDF 2026" in extracted

    blank_pdf = tmp_path / "synthetic_blank.pdf"
    blank_pdf.write_bytes(build_minimal_pdf(None))
    with pytest.raises(PdfTextExtractionError):
        extract_pdf_text(blank_pdf)

    bad_file = tmp_path / "broken.pdf"
    bad_file.write_bytes(b"NOT_A_PDF_CONTENT")
    with pytest.raises(PdfTextExtractionError):
        extract_pdf_text(bad_file)


def test_persist_attachment_blob_atomic_write_and_partial_file_recovery(tmp_path: Path) -> None:
    full_data = build_minimal_pdf("Recovered Complete File 2026")
    expected_hash = sha256_bytes(full_data)

    # Simulate a partially written/corrupted file already sitting at the destination path
    rel_key = f"{expected_hash[:2]}/{expected_hash}.pdf"
    corrupt_target = tmp_path / rel_key
    corrupt_target.parent.mkdir(parents=True, exist_ok=True)
    corrupt_target.write_bytes(full_data[:20])
    assert sha256_file(corrupt_target) != expected_hash

    saved_key, saved_path = persist_attachment_blob(tmp_path, expected_hash, "pdf", full_data)
    assert saved_key == rel_key
    assert saved_path == corrupt_target
    assert saved_path.read_bytes() == full_data
    assert sha256_file(saved_path) == expected_hash
    # No orphan temp files should remain
    assert list(saved_path.parent.glob("*.tmp")) == []

    # Second call with valid file on disk reuses verified file cleanly
    saved_key_2, saved_path_2 = persist_attachment_blob(
        tmp_path, expected_hash, "pdf", full_data, existing_storage_key=saved_key
    )
    assert saved_key_2 == saved_key
    assert sha256_file(saved_path_2) == expected_hash


def test_validate_pdf_bytes_accepts_complete_and_scanned_pdfs_and_rejects_truncated_or_corrupt() -> None:
    valid_pdf = build_minimal_pdf("Complete Notice PDF 2026")
    scanned_pdf = build_minimal_pdf(None)

    validate_pdf_bytes(valid_pdf)
    validate_pdf_bytes(scanned_pdf)

    # Truncated halfway
    with pytest.raises(PdfIntegrityError):
        validate_pdf_bytes(valid_pdf[: len(valid_pdf) // 2])

    # Truncated just before %%EOF
    with pytest.raises(PdfIntegrityError):
        validate_pdf_bytes(valid_pdf[:-8])

    # Fake %%EOF with broken structure
    with pytest.raises(PdfIntegrityError):
        validate_pdf_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n")

    # Corrupted stream object inside PDF
    with pytest.raises(PdfIntegrityError):
        validate_pdf_bytes(valid_pdf.replace(b"endstream", b""))

    # Corrupted startxref offset pointing past EOF
    with pytest.raises(PdfIntegrityError):
        validate_pdf_bytes(valid_pdf.replace(b"startxref\n", b"startxref\n999999\n"))
