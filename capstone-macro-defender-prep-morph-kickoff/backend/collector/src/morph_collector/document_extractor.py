from __future__ import annotations

import re
import struct
import subprocess
import zlib
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import olefile
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from morph_collector.hash_util import normalize_text


DOCUMENT_EXTENSIONS = ("doc", "docx", "hwpx", "hwp")
EXTRACTABLE_EXTENSIONS = ("pdf", *DOCUMENT_EXTENSIONS)
_MAX_BODY_BYTES = 32 * 1024 * 1024
_WORD_NS = (
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}",
)
_HWPX_NS = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
_INLINE_HWP_CONTROLS = frozenset((*range(1, 10), *range(11, 13), *range(14, 24)))


class DocumentTextExtractionError(ValueError):
    """A stored document could not yield readable text."""


def _xml_paragraphs(root, namespaces):
    paragraph_tags = {ns + "p" for ns in namespaces}
    text_tags = {ns + "t" for ns in namespaces}
    separator_tags = {ns + tag for ns in namespaces for tag in ("tab", "br", "lineBreak")}

    def paragraphs(element):
        if element.tag not in paragraph_tags:
            for child in element:
                yield from paragraphs(child)
            return

        parts = []
        nested = []

        def collect(node):
            for child in node:
                if child.tag in paragraph_tags:
                    nested.append(child)
                elif child.tag in text_tags:
                    parts.append(child.text or "")
                    for item in child:
                        if item.tag in separator_tags:
                            parts.append(" ")
                        parts.append(item.tail or "")
                elif child.tag in separator_tags:
                    parts.append(" ")
                else:
                    collect(child)

        collect(element)
        yield "".join(parts)
        for child in nested:
            yield from paragraphs(child)

    yield from paragraphs(root)


def _extract_zip_document(path: Path, extension: str) -> str:
    with ZipFile(path) as archive:
        if extension == "docx":
            names = ["word/document.xml"]
            namespaces = _WORD_NS
        else:
            sections = [
                (int(match[1]), name)
                for name in archive.namelist()
                if (match := re.fullmatch(r"Contents/section([0-9]+)\.xml", name))
            ]
            names = [name for _, name in sorted(sections)]
            namespaces = (_HWPX_NS,)

        parts = [archive.getinfo(name) for name in names]
        if sum(part.file_size for part in parts) > _MAX_BODY_BYTES:
            raise DocumentTextExtractionError("Document body exceeds the extraction size limit")
        return "\n".join(
            paragraph
            for part in parts
            for paragraph in _xml_paragraphs(ElementTree.fromstring(archive.read(part)), namespaces)
        )


def _hwp_paragraph(data: bytes) -> str:
    if len(data) % 2:
        raise DocumentTextExtractionError("Truncated HWP paragraph")
    out = bytearray()
    offset = 0
    while offset < len(data):
        code = struct.unpack_from("<H", data, offset)[0]
        if code >= 32:
            out.extend(data[offset : offset + 2])
        elif code in (9, 10, 13, 30, 31):
            out.extend(b" \x00")
        elif code == 24:
            out.extend(b"-\x00")
        offset += 16 if code in _INLINE_HWP_CONTROLS else 2
        if offset > len(data):
            raise DocumentTextExtractionError("Truncated HWP paragraph control")
    return out.decode("utf-16-le")


def _hwp_section(data: bytes):
    offset = 0
    while offset < len(data):
        header = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        size = header >> 20
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, offset)[0]
            offset += 4
        end = offset + size
        if end > len(data):
            raise DocumentTextExtractionError("Truncated HWP section record")
        if header & 0x3FF == 67:
            yield _hwp_paragraph(data[offset:end])
        offset = end


def _extract_hwp(path: Path) -> str:
    with olefile.OleFileIO(path) as document:
        with document.openstream("FileHeader") as stream:
            header = stream.read(40)
        if len(header) != 40 or not header.startswith(b"HWP Document File\x00") or header[35] != 5:
            raise DocumentTextExtractionError("Expected an HWP 5 document")
        flags = struct.unpack_from("<I", header, 36)[0]
        if flags & 0x16:
            raise DocumentTextExtractionError("Protected HWP document is unsupported")
        sections = [
            (int(match[1]), item)
            for item in document.listdir()
            if len(item) == 2 and item[0] == "BodyText"
            and (match := re.fullmatch(r"Section([0-9]+)", item[1]))
        ]
        remaining = _MAX_BODY_BYTES
        paragraphs = []
        for _, item in sorted(sections):
            if document.get_size(item) > _MAX_BODY_BYTES:
                raise DocumentTextExtractionError("HWP section exceeds the extraction size limit")
            with document.openstream(item) as stream:
                data = stream.read()
            if flags & 1:
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
                data = decoder.decompress(data, remaining + 1)
                if not decoder.eof:
                    raise DocumentTextExtractionError("Invalid or oversized compressed HWP section")
            remaining -= len(data)
            if remaining < 0:
                raise DocumentTextExtractionError("HWP body exceeds the extraction size limit")
            paragraphs.extend(_hwp_section(data))
    return "\n".join(paragraphs)


def _extract_doc(path: Path) -> str:
    if path.stat().st_size > _MAX_BODY_BYTES:
        raise DocumentTextExtractionError("DOC exceeds the extraction size limit")
    try:
        result = subprocess.run(
            ["antiword", "-m", "UTF-8.txt", "-w", "0", str(path.resolve())],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=20,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise DocumentTextExtractionError("DOC extraction timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise DocumentTextExtractionError("DOC could not be read by antiword") from exc
    return result.stdout.decode("utf-8")


def extract_document_text(path: Path, extension: str) -> str:
    try:
        if extension == "doc":
            raw = _extract_doc(path)
        elif extension == "hwp":
            raw = _extract_hwp(path)
        else:
            raw = _extract_zip_document(path, extension)
    except (
        OSError, KeyError, BadZipFile, ParseError, DefusedXmlException, RuntimeError,
        struct.error, zlib.error, UnicodeError,
    ) as exc:
        raise DocumentTextExtractionError(f"{extension.upper()} text parsing error: {exc}") from exc
    text = normalize_text(raw)
    if not text:
        raise DocumentTextExtractionError(f"{extension.upper()} contains no extractable body text")
    return text
