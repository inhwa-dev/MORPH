from __future__ import annotations

from typing import Protocol

from morph_collector.models import ListItem, NoticeCandidate, SourceInfo


class ListParseError(ValueError):
    """Raised when notice list HTML structure does not match the expected board layout."""


class NoticeSiteAdapter(Protocol):
    """Minimal site-specific contract so the common collector engine works across sites."""

    source_info: SourceInfo

    def build_detail_url(self, notice_id: str) -> str:
        """Build a canonical detail page URL for a single notice identifier."""
        ...

    def parse_list_html(self, html: str) -> list[ListItem]:
        """Parse notice list HTML into normalized ListItem entries.

        Returns an empty list only when the expected board structure is present and genuinely empty;
        raises ListParseError when the expected board structure is missing or unparseable.
        """
        ...

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        """Parse a notice detail page into a normalized NoticeCandidate."""
        ...
