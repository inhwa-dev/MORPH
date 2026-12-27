from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from urllib.parse import urlparse


def extract_origin(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported or invalid URL origin: {url}")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


@dataclass(frozen=True)
class SourceInfo:
    organization_name: str
    board_name: str
    list_url: str
    source_key: str = ""
    terms_status: str = "unverified"  # no_prohibition | site_policy_silent | prohibited | unverified | legacy states
    terms_note: str = ""
    policy_url: str = ""
    allowed_origins: tuple[str, ...] = ()
    default_active: bool = True

    def effective_allowed_origins(self) -> tuple[str, ...]:
        if self.allowed_origins:
            return tuple(extract_origin(o) for o in self.allowed_origins)
        return (extract_origin(self.list_url),)


@dataclass(frozen=True)
class RobotsCheckResult:
    checked_at: datetime
    status: str  # 'allowed' | 'disallowed' | 'missing_404' | 'forbidden' | 'error'
    http_status: int | None
    robots_url: str
    reason: str = ""

    @property
    def db_robots_pair(self) -> tuple[datetime | None, bool | None]:
        """Return (robots_checked_at, robots_allowed) matching V2 chk_sources_robots_pair.

        Only explicit robots.txt rules (200 OK) or 401/403 denial produce a boolean.
        A missing robots.txt (404) or fetch error returns (None, None) so 404/error is
        never recorded as robots_allowed=True.
        """
        if self.status == "allowed":
            return self.checked_at, True
        if self.status in ("disallowed", "forbidden"):
            return self.checked_at, False
        return None, None


@dataclass(frozen=True)
class ListItem:
    original_no: str
    title: str
    detail_url: str
    posted_raw: str | None = None
    has_attachment_hint: bool = False


@dataclass(frozen=True)
class AttachmentCandidate:
    kind: str  # 'file' or 'image'
    position: int | None  # None for 'file', >= 1 for 'image'
    original_name: str | None
    file_ext: str | None  # lowercase without leading dot
    source_url: str


@dataclass(frozen=True)
class NoticeCandidate:
    original_no: str | None
    compare_key: str | None
    detail_url: str
    title: str
    body_html: str
    body_text: str
    posted_raw: str | None
    posted_date: date | None
    posted_time: time | None
    content_hash: str
    attachments: list[AttachmentCandidate] = field(default_factory=list)


@dataclass
class RunSummary:
    source_id: int
    crawl_run_id: int
    status: str
    found_count: int | None
    new_count: int = 0
    changed_count: int = 0
    unchanged_count: int = 0
    failed_count: int = 0
    attachments_downloaded: int = 0
    attachments_download_failed: int = 0
    pdf_text_extracted: int = 0
    pdf_text_failed: int = 0
    pdf_text_retried: int = 0
    pdf_text_skipped_max_attempts: int = 0
    document_text: dict[str, int] = field(default_factory=dict)

    def record_extraction(self, extension: str | None, outcome: str) -> None:
        if extension == "pdf":
            metric = f"pdf_text_{outcome}"
            setattr(self, metric, getattr(self, metric) + 1)
        else:
            self.document_text[outcome] = self.document_text.get(outcome, 0) + 1
