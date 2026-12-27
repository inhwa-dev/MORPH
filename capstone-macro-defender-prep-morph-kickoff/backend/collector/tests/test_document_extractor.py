from pathlib import Path
from zipfile import ZipFile

import pytest

from morph_collector.document_extractor import DocumentTextExtractionError, extract_document_text


def document_bytes(path: Path, extension: str) -> bytes:
    text = "신청 마감 2026-12-31 18:00"
    with ZipFile(path, "w") as archive:
        if extension == "docx":
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
            )
        else:
            archive.writestr(
                "Contents/section0.xml",
                '<s:sec xmlns:s="http://www.hancom.co.kr/hwpml/2011/section" '
                'xmlns:p="http://www.hancom.co.kr/hwpml/2011/paragraph">'
                f"<p:p><p:run><p:t>{text}</p:t></p:run></p:p></s:sec>",
            )
    return path.read_bytes()


@pytest.mark.parametrize("extension", ["docx", "hwpx"])
def test_reads_korean_deadline_from_document(tmp_path: Path, extension: str) -> None:
    path = tmp_path / f"notice.{extension}"
    document_bytes(path, extension)
    assert extract_document_text(path, extension) == "신청 마감 2026-12-31 18:00"


def test_rejects_document_xml_entities(tmp_path: Path) -> None:
    path = tmp_path / "notice.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY y "text">]><x>&y;</x>')
    with pytest.raises(DocumentTextExtractionError):
        extract_document_text(path, "docx")
