from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from morph_collector.config import CollectorConfig
from morph_collector.hash_util import compute_content_hash, parse_posted_datetime
from morph_collector.http_client import (
    HttpFetchError,
    InvalidAttachmentContentError,
    PoliteHttpClient,
    RequestPolicyError,
)
from morph_collector.main import (
    _resolve_notice_ids,
    parse_args,
    run_collection,
    validate_downloaded_attachment,
)
from morph_collector.models import (
    AttachmentCandidate,
    ListItem,
    NoticeCandidate,
    RobotsCheckResult,
    SourceInfo,
)
from morph_collector.sources.registry import DEFAULT_SOURCE, get_adapter, list_sources
from test_parser_and_hash import build_minimal_pdf


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        text: str = "",
        *,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self._content = content if content is not None else text.encode("utf-8")
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    def iter_content(self, chunk_size: int = 65536):
        yield self._content

    def close(self) -> None:
        pass


class _SyntheticAdapter:
    """Minimal synthetic 2nd-site adapter to verify engine extensibility without modifying main.py."""

    def __init__(self, *, terms_status: str = "confirmed") -> None:
        self.source_info = SourceInfo(
            source_key="synthetic_city",
            organization_name="가상광역시청",
            board_name="공고 게시판",
            list_url="https://synthetic.example.invalid/notices/list",
            terms_status=terms_status,
            terms_note="합성 테스트용 출처",
        )

    def build_detail_url(self, notice_id: str) -> str:
        return f"https://synthetic.example.invalid/notices/{notice_id}"

    def parse_list_html(self, html: str) -> list[ListItem]:
        return [
            ListItem(
                original_no="syn-101",
                title="합성 공공기관 공고 1",
                detail_url=self.build_detail_url("syn-101"),
                posted_raw="2026-12-10",
                has_attachment_hint=False,
            )
        ]

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        title = f"합성 공고 {notice_id}"
        body_text = f"{html} 본문 텍스트"
        posted_date, posted_time = parse_posted_datetime("2026-12-10")
        return NoticeCandidate(
            original_no=notice_id,
            compare_key=f"id={notice_id}",
            detail_url=detail_url,
            title=title,
            body_html=f"<p>{body_text}</p>",
            body_text=body_text,
            posted_raw="2026-12-10",
            posted_date=posted_date,
            posted_time=posted_time,
            content_hash=compute_content_hash(title, body_text, "2026-12-10", []),
            attachments=[],
        )


class _SpyHttpClient:
    def __init__(self, robots_result: RobotsCheckResult, pages: dict[str, str] | None = None) -> None:
        self.robots_result = robots_result
        self.pages = pages or {}
        self.robots_calls: list[str] = []
        self.get_calls: list[str] = []

    def check_robots(self, target_url: str) -> RobotsCheckResult:
        self.robots_calls.append(target_url)
        return self.robots_result

    def get_text(self, url: str, *, referer: str | None = None) -> str:
        self.get_calls.append(url)
        return self.pages.get(url, "기본 합성 페이지")

    def close(self) -> None:
        pass


def _make_config(tmp_path: Path) -> CollectorConfig:
    return CollectorConfig(
        db_host="127.0.0.1",
        db_port=5433,
        db_name="morph",
        db_user="morph",
        db_password="morph-local-dev",
        storage_dir=tmp_path,
        user_agent="MORPH-Test/1.0",
        request_delay_sec=0.0,
    )


def test_check_robots_distinguishes_all_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    def _run_with_response(resp_or_exc):
        client = PoliteHttpClient(user_agent="MORPH-Test/1.0", max_retries=1, request_delay_sec=0.0)
        try:
            if isinstance(resp_or_exc, Exception):
                def _raise(*a, **kw):
                    raise resp_or_exc
                monkeypatch.setattr(client, "_raw_get_with_retry", _raise)
            else:
                monkeypatch.setattr(client, "_raw_get_with_retry", lambda *a, **kw: resp_or_exc)
            return client.check_robots("https://example.invalid/board")
        finally:
            client.close()

    res_allow = _run_with_response(_FakeResponse(200, "User-agent: *\nAllow: /\n"))
    assert res_allow.status == "allowed"
    assert res_allow.db_robots_pair[0] is not None
    assert res_allow.db_robots_pair[1] is True

    res_disallow = _run_with_response(_FakeResponse(200, "User-agent: *\nDisallow: /board\n"))
    assert res_disallow.status == "disallowed"
    assert res_disallow.db_robots_pair[1] is False

    res_404 = _run_with_response(_FakeResponse(404, "Not Found"))
    assert res_404.status == "missing_404"
    assert res_404.db_robots_pair == (None, None)

    res_403 = _run_with_response(_FakeResponse(403, "Forbidden"))
    assert res_403.status == "forbidden"
    assert res_403.db_robots_pair[1] is False

    res_err = _run_with_response(HttpFetchError("timeout"))
    assert res_err.status == "error"
    assert res_err.db_robots_pair == (None, None)

    # Even if _raw_get_with_retry returns a 5xx response directly, it must NEVER be treated as allowed
    for status_code in (500, 501, 502, 503, 504, 505, 520):
        res_5xx = _run_with_response(_FakeResponse(status_code, "<html>Server Error</html>"))
        assert res_5xx.status == "error", f"HTTP {status_code} must return error, got {res_5xx.status}"
        assert res_5xx.db_robots_pair == (None, None)


def test_robots_5xx_blocked_end_to_end_through_session_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for status_code in (500, 501, 503, 505, 520):
        requested_urls: list[str] = []

        def _fake_session_get(url: str, **kwargs):
            requested_urls.append(url)
            if url.endswith("/robots.txt"):
                return _FakeResponse(status_code, "<html><body>Service Error</body></html>")
            raise AssertionError(f"Blocked notice request should never be sent on robots {status_code}: {url}")

        client = PoliteHttpClient(
            user_agent="MORPH-Test/1.0",
            max_retries=1,
            request_delay_sec=0.0,
            allowed_origins=("https://flaky.invalid",),
        )
        monkeypatch.setattr(client._session, "get", _fake_session_get)
        try:
            res = client.check_robots("https://flaky.invalid/public/list")
            assert res.status == "error", f"HTTP {status_code} must not be allowed"
            assert res.db_robots_pair == (None, None)
            with pytest.raises(RequestPolicyError):
                client.get_text("https://flaky.invalid/public/list")
            assert requested_urls == ["https://flaky.invalid/robots.txt"]
        finally:
            client.close()


def test_robots_overlapping_allow_and_disallow_rules_follow_longest_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = [
        (
            "allow_root_disallow_private",
            "User-agent: *\nAllow: /\nDisallow: /private/\n",
            [
                ("https://overlap.invalid/public/list", "allowed"),
                ("https://overlap.invalid/private/secret", "disallowed"),
            ],
        ),
        (
            "allow_public_disallow_subpath",
            "User-agent: *\nAllow: /public/\nDisallow: /public/private/\n",
            [
                ("https://overlap.invalid/public/list", "allowed"),
                ("https://overlap.invalid/public/private/doc", "disallowed"),
            ],
        ),
        (
            "disallow_root_allow_public",
            "User-agent: *\nDisallow: /\nAllow: /public/\n",
            [
                ("https://overlap.invalid/other", "disallowed"),
                ("https://overlap.invalid/public/list", "allowed"),
            ],
        ),
        (
            "nested_three_level_forward",
            "User-agent: *\nDisallow: /\nAllow: /public/\nDisallow: /public/secret/\n",
            [
                ("https://overlap.invalid/other", "disallowed"),
                ("https://overlap.invalid/public/list", "allowed"),
                ("https://overlap.invalid/public/secret/1", "disallowed"),
            ],
        ),
        (
            "nested_three_level_reversed",
            "User-agent: *\nDisallow: /public/secret/\nAllow: /public/\nDisallow: /\n",
            [
                ("https://overlap.invalid/other", "disallowed"),
                ("https://overlap.invalid/public/list", "allowed"),
                ("https://overlap.invalid/public/secret/1", "disallowed"),
            ],
        ),
        (
            "equal_length_conflict_fail_closed",
            "User-agent: *\nAllow: /conflict/\nDisallow: /conflict/\n",
            [
                ("https://overlap.invalid/conflict/item", "disallowed"),
            ],
        ),
        (
            "wildcard_pdf_disallow_under_allowed_dir",
            "User-agent: *\nAllow: /files/\nDisallow: /files/*.pdf$\n",
            [
                ("https://overlap.invalid/files/readme.txt", "allowed"),
                ("https://overlap.invalid/files/notice.pdf", "disallowed"),
            ],
        ),
        (
            "specific_user_agent_overrides_wildcard",
            "User-agent: *\nAllow: /\n\nUser-agent: MORPH-Test\nAllow: /public/\nDisallow: /public/admin/\n",
            [
                ("https://overlap.invalid/public/list", "allowed"),
                ("https://overlap.invalid/public/admin/panel", "disallowed"),
            ],
        ),
    ]

    for name, robots_body, assertions in scenarios:
        requested_urls: list[str] = []

        def _fake_get(url: str, **kwargs):
            requested_urls.append(url)
            if url.endswith("/robots.txt"):
                return _FakeResponse(200, robots_body)
            return _FakeResponse(200, "ok")

        client = PoliteHttpClient(
            user_agent="MORPH-Test/1.0",
            max_retries=1,
            request_delay_sec=0.0,
            allowed_origins=("https://overlap.invalid",),
        )
        monkeypatch.setattr(client._session, "get", _fake_get)
        try:
            for target_url, expected_status in assertions:
                res = client.check_robots(target_url)
                assert res.status == expected_status, f"{name}: {target_url} expected {expected_status}, got {res.status}"
                if expected_status == "disallowed":
                    with pytest.raises(RequestPolicyError):
                        client.get_text(target_url)
                    assert target_url not in requested_urls
                else:
                    assert client.get_text(target_url) == "ok"
        finally:
            client.close()


def test_robots_200_html_error_page_is_rejected_not_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: None)

    invalid_200_cases = [
        (
            "html_content_type",
            _FakeResponse(
                200,
                "<!DOCTYPE html><html><body><h1>404 Not Found</h1></body></html>",
                headers={"Content-Type": "text/html; charset=utf-8"},
            ),
        ),
        (
            "html_body_with_text_plain_header",
            _FakeResponse(
                200,
                "<!DOCTYPE html><html><head><title>안내</title></head><body>요청하신 페이지를 찾을 수 없습니다.</body></html>",
                headers={"Content-Type": "text/plain; charset=utf-8"},
            ),
        ),
        (
            "script_redirect_error_page_no_header",
            _FakeResponse(
                200,
                "<script>alert('잘못된 접근입니다.'); location.href='/';</script>",
            ),
        ),
        (
            "xhtml_error_page",
            _FakeResponse(
                200,
                "<?xml version='1.0'?><html><body>Error</body></html>",
                headers={"Content-Type": "application/xhtml+xml"},
            ),
        ),
        (
            "json_error_page",
            _FakeResponse(
                200,
                '{"error": "not found"}',
                headers={"Content-Type": "application/json"},
            ),
        ),
        (
            "problem_json_content_type",
            _FakeResponse(
                200,
                '{"title": "Not Found"}',
                headers={"Content-Type": "application/problem+json; charset=utf-8"},
            ),
        ),
        (
            "json_body_with_text_plain_header",
            _FakeResponse(
                200,
                '{"status": 404, "message": "not found"}',
                headers={"Content-Type": "text/plain"},
            ),
        ),
    ]

    for case_name, fake_resp in invalid_200_cases:
        requested_urls: list[str] = []

        def _fake_get(url: str, **kwargs):
            requested_urls.append(url)
            if url.endswith("/robots.txt"):
                return fake_resp
            raise AssertionError(f"{case_name}: blocked notice request must not be sent: {url}")

        client = PoliteHttpClient(
            user_agent="MORPH-Test/1.0",
            max_retries=1,
            request_delay_sec=0.0,
            allowed_origins=("https://synthetic.example.invalid",),
        )
        monkeypatch.setattr(client._session, "get", _fake_get)
        try:
            res = client.check_robots("https://synthetic.example.invalid/notices/list")
            assert res.status == "error", f"{case_name}: expected error, got {res.status}"
            assert res.http_status == 200
            assert res.db_robots_pair == (None, None)

            with pytest.raises(RequestPolicyError):
                client.get_text("https://synthetic.example.invalid/notices/list")

            adapter = _SyntheticAdapter(terms_status="confirmed")
            rc = run_collection(
                _make_config(tmp_path),
                parse_args(["--limit", "1", "--dry-run"]),
                adapter=adapter,
                client=client,
            )
            assert rc == 2, f"{case_name}: expected exit code 2, got {rc}"
            assert requested_urls == ["https://synthetic.example.invalid/robots.txt"]
        finally:
            client.close()

    # Valid text/plain robots.txt (even with HTML mentioned inside a # comment) remains allowed
    client_ok = PoliteHttpClient(
        user_agent="MORPH-Test/1.0",
        max_retries=1,
        request_delay_sec=0.0,
        allowed_origins=("https://valid-robots.invalid",),
    )
    monkeypatch.setattr(
        client_ok._session,
        "get",
        lambda url, **kw: _FakeResponse(
            200,
            "# allow public <html> pages\nUser-agent: *\nAllow: /public/\nDisallow: /private/\n",
            headers={"Content-Type": "text/plain; charset=utf-8"},
        ),
    )
    try:
        assert client_ok.check_robots("https://valid-robots.invalid/public/list").status == "allowed"
        assert client_ok.check_robots("https://valid-robots.invalid/private/a").status == "disallowed"
    finally:
        client_ok.close()


def test_attachment_validation_and_pdf_html_content_type_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_cand = AttachmentCandidate(
        kind="file",
        position=None,
        original_name="공고문.pdf",
        file_ext="pdf",
        source_url="https://approved.invalid/public/file.pdf",
    )
    hwpx_cand = AttachmentCandidate(
        kind="file",
        position=None,
        original_name="신청서.hwpx",
        file_ext="hwpx",
        source_url="https://approved.invalid/public/form.hwpx",
    )

    valid_pdf = build_minimal_pdf("Valid Complete PDF 2026")
    scanned_pdf = build_minimal_pdf(None)
    validate_downloaded_attachment(pdf_cand, valid_pdf)
    validate_downloaded_attachment(pdf_cand, scanned_pdf)
    validate_downloaded_attachment(hwpx_cand, b"PK\x03\x04 synthetic zip/hwpx")

    # Truncated / incomplete PDFs must be rejected before disk save
    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(pdf_cand, b"%PDF-1.4 valid header only")

    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(pdf_cand, valid_pdf[: len(valid_pdf) // 2])

    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(pdf_cand, valid_pdf[:-8])

    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(
            pdf_cand, "<!DOCTYPE html><html><body>점검 중</body></html>".encode("utf-8")
        )

    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(pdf_cand, b"plain text error page")

    with pytest.raises(InvalidAttachmentContentError):
        validate_downloaded_attachment(hwpx_cand, b"<html><body>Maintenance</body></html>")

    # PoliteHttpClient.download_bytes rejects text/html Content-Type on .pdf URLs and Content-Length truncation
    def _fake_get(url: str, **kwargs):
        if url.endswith("/robots.txt"):
            return _FakeResponse(200, "User-agent: *\nAllow: /\n")
        if url.endswith("/truncated.pdf"):
            return _FakeResponse(
                200,
                content=valid_pdf[:50],
                headers={"Content-Type": "application/pdf", "Content-Length": str(len(valid_pdf))},
            )
        return _FakeResponse(
            200,
            "<html><body>점검 안내</body></html>",
            headers={"Content-Type": "text/html; charset=utf-8"},
        )

    client = PoliteHttpClient(
        user_agent="MORPH-Test/1.0",
        max_retries=1,
        request_delay_sec=0.0,
        allowed_origins=("https://approved.invalid",),
    )
    monkeypatch.setattr(client._session, "get", _fake_get)
    try:
        with pytest.raises(InvalidAttachmentContentError):
            client.download_bytes("https://approved.invalid/public/file.pdf")
        with pytest.raises(InvalidAttachmentContentError):
            client.download_bytes("https://approved.invalid/public/truncated.pdf")
    finally:
        client.close()


def test_parse_args_rejects_retry_extract_with_no_extract_pdf() -> None:
    with pytest.raises(SystemExit):
        parse_args(["--retry-extract", "--no-extract-pdf"])


def test_http_client_enforces_origin_robots_and_redirects_before_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_urls: list[str] = []
    robots_body = (
        "User-agent: *\n"
        "Allow: /public/\n"
        "Disallow: /private/\n"
        "Disallow: /files/blocked.pdf\n"
    )
    responses: dict[str, _FakeResponse] = {
        "https://approved.invalid/robots.txt": _FakeResponse(200, robots_body),
        "https://approved.invalid/public/list": _FakeResponse(200, "ok-list"),
        "https://approved.invalid/public/redirect-same": _FakeResponse(
            302, headers={"Location": "/public/list"}
        ),
        "https://approved.invalid/public/redirect-cross": _FakeResponse(
            302, headers={"Location": "https://other-host.invalid/steal"}
        ),
        "https://approved.invalid/public/redirect-disallowed": _FakeResponse(
            302, headers={"Location": "/private/secret"}
        ),
        "https://approved.invalid/public/file.pdf": _FakeResponse(200, content=b"%PDF-1.4 ok"),
    }

    def _fake_session_get(url: str, **kwargs):
        assert kwargs.get("allow_redirects") is False
        requested_urls.append(url)
        if url not in responses:
            raise AssertionError(f"Unexpected HTTP request sent to blocked URL: {url}")
        return responses[url]

    client = PoliteHttpClient(
        user_agent="MORPH-Test/1.0",
        max_retries=1,
        request_delay_sec=0.0,
        allowed_origins=("https://approved.invalid",),
    )
    monkeypatch.setattr(client._session, "get", _fake_session_get)
    try:
        # Allowed list, attachment, and same-origin allowed redirect succeed
        assert client.get_text("https://approved.invalid/public/list") == "ok-list"
        assert client.get_text("https://approved.invalid/public/redirect-same") == "ok-list"
        assert client.download_bytes("https://approved.invalid/public/file.pdf") == b"%PDF-1.4 ok"

        # Disallowed detail path is blocked BEFORE any HTTP request
        with pytest.raises(RequestPolicyError):
            client.get_text("https://approved.invalid/private/detail")

        # Disallowed attachment path is blocked BEFORE any HTTP request
        with pytest.raises(RequestPolicyError):
            client.download_bytes("https://approved.invalid/files/blocked.pdf")

        # Cross-origin image/attachment is blocked BEFORE any HTTP request
        with pytest.raises(RequestPolicyError):
            client.download_bytes("https://other-host.invalid/img.png")

        # Cross-origin redirect target is blocked BEFORE following redirect
        with pytest.raises(RequestPolicyError):
            client.get_text("https://approved.invalid/public/redirect-cross")

        # Same-origin redirect to a disallowed robots.txt path is blocked BEFORE following
        with pytest.raises(RequestPolicyError):
            client.get_text("https://approved.invalid/public/redirect-disallowed")

        assert "https://approved.invalid/private/detail" not in requested_urls
        assert "https://approved.invalid/files/blocked.pdf" not in requested_urls
        assert "https://other-host.invalid/img.png" not in requested_urls
        assert "https://other-host.invalid/steal" not in requested_urls
        assert "https://approved.invalid/private/secret" not in requested_urls
    finally:
        client.close()


def test_unconfirmed_terms_blocks_before_any_http_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    adapter = _SyntheticAdapter(terms_status="conditional")
    robots = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="allowed",
        http_status=200,
        robots_url="https://synthetic.example.invalid/robots.txt",
    )
    spy_client = _SpyHttpClient(robots)
    args = parse_args(["--limit", "1", "--dry-run"])

    rc = run_collection(_make_config(tmp_path), args, adapter=adapter, client=spy_client)
    assert rc == 3
    assert spy_client.robots_calls == []
    assert spy_client.get_calls == []
    assert "--terms-no-prohibition" in capsys.readouterr().err


@pytest.mark.parametrize("mode", [["--download-only"], ["--retry-extract"], []])
def test_unreviewed_terms_block_all_processing_modes(
    tmp_path: Path, mode: list[str]
) -> None:
    adapter = _SyntheticAdapter(terms_status="conditional")
    robots = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="allowed",
        http_status=200,
        robots_url="https://synthetic.example.invalid/robots.txt",
    )
    client = _SpyHttpClient(robots)
    assert run_collection(_make_config(tmp_path), parse_args(mode), adapter=adapter, client=client) == 3
    assert client.robots_calls == []
    assert client.get_calls == []


@pytest.mark.parametrize("mode", [["--download-only"], ["--retry-extract"], []])
def test_registered_prohibition_cannot_be_overridden(tmp_path: Path, mode: list[str]) -> None:
    adapter = _SyntheticAdapter(terms_status="prohibited")
    args = parse_args(["--terms-no-prohibition", *mode])
    assert run_collection(_make_config(tmp_path), args, adapter=adapter) == 3


@pytest.mark.parametrize("status, flags", [
    ("no_prohibition", []),
    ("unverified", ["--terms-no-prohibition"]),
])
def test_terms_no_prohibition_and_allowed_robots_allow_collection_preview(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
    status: str, flags: list[str],
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: (1, True))
    adapter = _SyntheticAdapter(terms_status=status)
    client = _SpyHttpClient(RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic.example.invalid/robots.txt"
    ))
    args = parse_args(["--limit", "1", "--dry-run", *flags])
    assert run_collection(_make_config(tmp_path), args, adapter=adapter, client=client) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["source"]["terms_status"] == "no_prohibition"
    assert client.robots_calls == [adapter.source_info.list_url]
    assert client.get_calls


def test_missing_robots_404_blocks_by_default_and_never_marks_allowed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: None)
    adapter = _SyntheticAdapter(terms_status="confirmed")
    robots_404 = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="missing_404",
        http_status=404,
        robots_url="https://synthetic.example.invalid/robots.txt",
        reason="404",
    )
    spy_client = _SpyHttpClient(robots_404)

    args_blocked = parse_args(["--limit", "1", "--dry-run"])
    rc1 = run_collection(_make_config(tmp_path), args_blocked, adapter=adapter, client=spy_client)
    assert rc1 == 3
    assert spy_client.get_calls == []
    assert "404" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        parse_args(["--allow-missing-robots"])


def test_robots_error_returns_exit_code_2_without_fetching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: None)
    adapter = _SyntheticAdapter(terms_status="confirmed")
    robots_err = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="error",
        http_status=None,
        robots_url="https://synthetic.example.invalid/robots.txt",
        reason="connection timeout",
    )
    spy_client = _SpyHttpClient(robots_err)
    args = parse_args(["--limit", "1", "--dry-run", "--terms-no-prohibition"])

    rc = run_collection(_make_config(tmp_path), args, adapter=adapter, client=spy_client)
    assert rc == 2
    assert spy_client.get_calls == []


def test_dry_run_blocks_inactive_source_and_fails_closed_on_db_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = _SyntheticAdapter(terms_status="confirmed")
    robots_ok = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="allowed",
        http_status=200,
        robots_url="https://synthetic.example.invalid/robots.txt",
    )
    spy_inactive = _SpyHttpClient(robots_ok)
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: (99, False))
    rc_inactive = run_collection(
        _make_config(tmp_path),
        parse_args(["--limit", "1", "--dry-run"]),
        adapter=adapter,
        client=spy_inactive,
    )
    assert rc_inactive == 4
    assert spy_inactive.robots_calls == []
    assert spy_inactive.get_calls == []

    spy_db_err = _SpyHttpClient(robots_ok)

    def _raise_db_err(*a, **kw):
        raise psycopg.OperationalError("DB unavailable")

    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", _raise_db_err)
    rc_db_err = run_collection(
        _make_config(tmp_path),
        parse_args(["--limit", "1", "--dry-run"]),
        adapter=adapter,
        client=spy_db_err,
    )
    assert rc_db_err == 2
    assert spy_db_err.robots_calls == []
    assert spy_db_err.get_calls == []


def test_registry_cli_options_and_backward_compatible_pst_sn(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("morph_collector.main._lookup_source_active_status", lambda *a, **kw: None)
    assert DEFAULT_SOURCE in list_sources()
    seoul_adapter = get_adapter("seoul_youth")
    assert seoul_adapter.source_info.terms_status == "conditional"

    rc = run_collection(_make_config(tmp_path), parse_args(["--list-sources"]))
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert any(item["source_key"] == "seoul_youth" for item in listed)

    args_new = parse_args(["--source", "seoul_youth", "--notice-id", "1001,1002"])
    assert _resolve_notice_ids(args_new) == ["1001", "1002"]

    args_legacy = parse_args(["--pst-sn", "2612010003,2608270014"])
    assert _resolve_notice_ids(args_legacy) == ["2612010003", "2608270014"]

    args_both = parse_args(["--notice-id", "1001", "--pst-sn", "1001,1002"])
    assert _resolve_notice_ids(args_both) == ["1001", "1002"]

    adapter = _SyntheticAdapter(terms_status="confirmed")
    robots_ok = RobotsCheckResult(
        checked_at=datetime.now(timezone.utc),
        status="allowed",
        http_status=200,
        robots_url="https://synthetic.example.invalid/robots.txt",
    )
    spy_client = _SpyHttpClient(robots_ok)
    rc2 = run_collection(
        _make_config(tmp_path),
        parse_args(["--limit", "2", "--notice-id", "A1,A2", "--dry-run"]),
        adapter=adapter,
        client=spy_client,
    )
    assert rc2 == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["source"]["source_key"] == "synthetic_city"
    assert [n["original_no"] for n in payload["notices"]] == ["A1", "A2"]
