from __future__ import annotations

import hashlib
import json
import re
from datetime import date, time
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from morph_collector.models import AttachmentCandidate

_DATE_TIME_RE = re.compile(
    r"(?P<y>\d{4})\s*[-./]\s*(?P<m>\d{1,2})\s*[-./]\s*(?P<d>\d{1,2})\.?"
    r"(?:\s*(?:\([^)]*\))?\s*(?P<H>\d{1,2})\s*:\s*(?P<M>\d{2})(?:\s*:\s*(?P<S>\d{2}))?)?"
)


def normalize_text(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    collapsed: list[str] = []
    prev_blank = False
    for line in lines:
        if not line:
            if not prev_blank and collapsed:
                collapsed.append("")
            prev_blank = True
        else:
            collapsed.append(line)
            prev_blank = False
    while collapsed and not collapsed[-1]:
        collapsed.pop()
    return "\n".join(collapsed)


def parse_posted_datetime(raw: str | None) -> tuple[date | None, time | None]:
    """Parse raw posted date/time without fabricating a missing time component."""
    if not raw:
        return None, None
    match = _DATE_TIME_RE.search(raw.strip())
    if not match:
        return None, None
    try:
        parsed_date = date(int(match.group("y")), int(match.group("m")), int(match.group("d")))
    except ValueError:
        return None, None

    if match.group("H") is None or match.group("M") is None:
        return parsed_date, None

    try:
        parsed_time = time(
            int(match.group("H")),
            int(match.group("M")),
            int(match.group("S") or 0),
        )
    except ValueError:
        return parsed_date, None
    return parsed_date, parsed_time


def extract_file_ext(filename_or_url: str | None) -> str | None:
    if not filename_or_url:
        return None
    cleaned = filename_or_url.strip()
    if "://" in cleaned or cleaned.startswith("/"):
        cleaned = urlparse(cleaned).path
    suffix = Path(cleaned).suffix.lstrip(".").lower()
    if not suffix or len(suffix) > 10 or not (suffix.isascii() and suffix.isalnum()):
        return None
    return suffix


def compute_content_hash(
    title: str,
    body_text: str,
    posted_raw: str | None,
    attachments: Iterable[AttachmentCandidate],
) -> str:
    """Compute V2 change-detection fingerprint using text and attachment metadata only."""
    att_descriptors = sorted(
        [
            {
                "kind": a.kind,
                "position": a.position,
                "original_name": a.original_name or "",
                "source_url": a.source_url,
            }
            for a in attachments
        ],
        key=lambda item: (item["kind"], item["position"] or 0, item["original_name"], item["source_url"]),
    )
    payload = {
        "title": normalize_text(title),
        "body_text": normalize_text(body_text),
        "posted_raw": (posted_raw or "").strip(),
        "attachments": att_descriptors,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()
