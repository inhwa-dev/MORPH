from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg
import pytest

from morph_collector.config import CollectorConfig
from morph_collector.hash_util import compute_content_hash, parse_posted_datetime, sha256_bytes, sha256_file
from morph_collector.http_client import HttpFetchError, PoliteHttpClient
from morph_collector.main import parse_args, run_collection
from morph_collector.models import (
    AttachmentCandidate,
    ListItem,
    NoticeCandidate,
    RobotsCheckResult,
    SourceInfo,
)
from morph_collector.pdf_extractor import PdfTextExtractionError, extract_pdf_text
from morph_collector.repository import (
    create_crawl_run,
    finish_crawl_run,
    mark_attachment_downloaded,
    mark_attachment_failed,
    persist_attachment_blob,
    record_failure,
    save_attachment_extracted_text,
    save_notice_with_version,
    upsert_source,
)
from morph_collector.sources.base import ListParseError
from test_document_extractor import document_bytes
from test_parser_and_hash import build_minimal_pdf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1",
    reason="Set RUN_DB_TESTS=1 with an isolated PostgreSQL V1~V5 DB to run DB integration tests",
)


def _cleanup_synthetic_source(dsn: str, list_url: str) -> None:
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM sources WHERE list_url = %s", (list_url,))
            row = cur.fetchone()
            if row is None:
                return
            source_id = int(row[0])
            cur.execute("DELETE FROM crawl_failures WHERE source_id = %s", (source_id,))
            cur.execute("DELETE FROM notices WHERE source_id = %s", (source_id,))
            cur.execute("DELETE FROM crawl_runs WHERE source_id = %s", (source_id,))
            cur.execute("DELETE FROM sources WHERE id = %s", (source_id,))
        conn.commit()


def _make_config(tmp_path: Path) -> CollectorConfig:
    base = CollectorConfig.from_env()
    return CollectorConfig(
        db_host=base.db_host,
        db_port=base.db_port,
        db_name=base.db_name,
        db_user=base.db_user,
        db_password=base.db_password,
        storage_dir=tmp_path,
        user_agent="MORPH-DB-Test/1.0",
        request_delay_sec=0.0,
    )


def _make_candidate(body_text: str, body_html: str | None = None) -> NoticeCandidate:
    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="테스트공고문.pdf",
            file_ext="pdf",
            source_url="https://example.invalid/download/1",
        ),
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="테스트서식.hwpx",
            file_ext="hwpx",
            source_url="https://example.invalid/download/2",
        ),
    ]
    return NoticeCandidate(
        original_no="test-pst-001",
        compare_key="pstSn=test-pst-001",
        detail_url="https://example.invalid/bbs/view.do?pstSn=test-pst-001",
        title="2026년 서울 청년 테스트 공고",
        body_html=body_html or f"<p>{body_text}</p>",
        body_text=body_text,
        posted_raw="2026-12-01",
        posted_date=date(2026, 12, 1),
        posted_time=None,
        content_hash=compute_content_hash("2026년 서울 청년 테스트 공고", body_text, "2026-12-01", attachments),
        attachments=attachments,
    )


def test_deduplication_versioning_and_failure_separation(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    source = SourceInfo(
        source_key="synthetic_repo_test",
        organization_name="서울특별시 (통합테스트)",
        board_name="테스트 게시판",
        list_url="https://example.invalid/test-board-b003",
    )

    with psycopg.connect(cfg.dsn(), autocommit=False) as conn:
        try:
            now = datetime.now(timezone.utc)
            source_id = upsert_source(conn, source, now, True)
            run1_id = create_crawl_run(conn, source_id)

            cand_v1 = _make_candidate("최초 본문 내용입니다.")
            res1 = save_notice_with_version(
                conn, source_id=source_id, crawl_run_id=run1_id, candidate=cand_v1
            )
            assert res1.outcome == "new"
            assert res1.version_no == 1
            assert len(res1.attachments) == 2

            cand_v1_noise = _make_candidate(
                "최초 본문 내용입니다.", body_html="<div class='changed'>최초 본문 내용입니다.</div>"
            )
            res2 = save_notice_with_version(
                conn, source_id=source_id, crawl_run_id=run1_id, candidate=cand_v1_noise
            )
            assert res2.outcome == "unchanged"
            assert res2.notice_id == res1.notice_id
            assert res2.notice_version_id == res1.notice_version_id
            assert res2.version_no == 1

            hwpx_task = [t for t in res1.attachments if t.candidate.file_ext == "hwpx"][0]
            mark_attachment_failed(conn, attachment_id=hwpx_task.attachment_id)
            fail_dl_id = record_failure(
                conn,
                source_id=source_id,
                crawl_run_id=run1_id,
                stage="download_file",
                notice_id=res1.notice_id,
                notice_attachment_id=hwpx_task.attachment_id,
                target_title=hwpx_task.candidate.original_name,
                target_url=hwpx_task.candidate.source_url,
                reason="Simulated HTTP 503 download error",
            )
            assert fail_dl_id > 0

            pdf_task = [t for t in res1.attachments if t.candidate.file_ext == "pdf"][0]
            fake_blob = b"%PDF-1.6 fake scanned content"
            blob_hash = sha256_bytes(fake_blob)
            storage_key, _ = persist_attachment_blob(tmp_path, blob_hash, "pdf", fake_blob)
            mark_attachment_downloaded(
                conn,
                attachment_id=pdf_task.attachment_id,
                storage_key=storage_key,
                file_hash=blob_hash,
                size_bytes=len(fake_blob),
                downloaded_at=now,
            )
            fail_ext_id = record_failure(
                conn,
                source_id=source_id,
                crawl_run_id=run1_id,
                stage="extract_text",
                notice_id=res1.notice_id,
                notice_attachment_id=pdf_task.attachment_id,
                target_title=pdf_task.candidate.original_name,
                target_url=pdf_task.candidate.source_url,
                reason="PDF contains no extractable text",
            )
            assert fail_ext_id > 0

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT download_status, extracted_text FROM notice_attachments WHERE id = %s",
                    (pdf_task.attachment_id,),
                )
                dl_status, ext_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert ext_text is None

                cur.execute(
                    "SELECT stage FROM crawl_failures WHERE crawl_run_id = %s ORDER BY id",
                    (run1_id,),
                )
                stages = [r[0] for r in cur.fetchall()]
                assert stages == ["download_file", "extract_text"]

            cand_v2 = _make_candidate("수정된 본문 내용입니다. 마감일이 연장되었습니다.")
            res3 = save_notice_with_version(
                conn, source_id=source_id, crawl_run_id=run1_id, candidate=cand_v2
            )
            assert res3.outcome == "changed"
            assert res3.notice_id == res1.notice_id
            assert res3.version_no == 2
            assert res3.notice_version_id != res1.notice_version_id

            pdf_v2 = [t for t in res3.attachments if t.candidate.file_ext == "pdf"][0]
            mark_attachment_downloaded(
                conn,
                attachment_id=pdf_v2.attachment_id,
                storage_key=storage_key,
                file_hash=blob_hash,
                size_bytes=len(fake_blob),
                downloaded_at=now,
            )
            save_attachment_extracted_text(
                conn,
                attachment_id=pdf_v2.attachment_id,
                extracted_text="[1쪽]\n지원 대상: 만 19세~39세",
                extracted_at=now,
            )

            finish_crawl_run(
                conn,
                run1_id,
                status="completed",
                found_count=3,
                new_count=1,
                changed_count=1,
                failed_count=1,
            )

            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM notice_versions WHERE notice_id = %s", (res1.notice_id,))
                assert cur.fetchone()[0] == 2
        finally:
            conn.rollback()


def test_robots_404_keeps_db_robots_columns_null() -> None:
    cfg = CollectorConfig.from_env()
    source = SourceInfo(
        source_key="synthetic_404",
        organization_name="가상기관(404테스트)",
        board_name="공지사항",
        list_url="https://example.invalid/test-robots-404",
    )

    with psycopg.connect(cfg.dsn(), autocommit=False) as conn:
        try:
            src_id = upsert_source(conn, source, datetime.now(timezone.utc), True)
            src_id_again = upsert_source(conn, source, None, None)
            assert src_id_again == src_id

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT robots_checked_at, robots_allowed FROM sources WHERE id = %s",
                    (src_id,),
                )
                checked_at, allowed = cur.fetchone()
                assert checked_at is None
                assert allowed is None
        finally:
            conn.rollback()


class _ConfigurableSyntheticAdapter:
    def __init__(
        self,
        list_url: str,
        *,
        list_mode: str = "single",  # 'single' | 'empty' | 'parse_error'
        attachments: list[AttachmentCandidate] | None = None,
    ) -> None:
        self.list_mode = list_mode
        self._attachments = attachments or []
        self.source_info = SourceInfo(
            source_key="synthetic_e2e",
            organization_name="가상공공기관(합성)",
            board_name="공고 게시판",
            list_url=list_url,
            terms_status="confirmed",
            terms_note="합성 테스트 전용",
        )

    def build_detail_url(self, notice_id: str) -> str:
        return f"https://synthetic-e2e.invalid/view/{notice_id}"

    def parse_list_html(self, html: str) -> list[ListItem]:
        if self.list_mode == "parse_error":
            raise ListParseError("Simulated broken board layout")
        if self.list_mode == "empty":
            return []
        return [
            ListItem(
                original_no="N-1",
                title="합성 테스트 공고",
                detail_url=self.build_detail_url("N-1"),
                posted_raw="2026-12-16",
            )
        ]

    def parse_detail_html(self, html: str, notice_id: str, detail_url: str) -> NoticeCandidate:
        title = "2026년 가상 지원사업 공고"
        d, t = parse_posted_datetime("2026-12-16")
        return NoticeCandidate(
            original_no=notice_id,
            compare_key=f"id={notice_id}",
            detail_url=detail_url,
            title=title,
            body_html=f"<p>{html}</p>",
            body_text=html,
            posted_raw="2026-12-16",
            posted_date=d,
            posted_time=t,
            content_hash=compute_content_hash(title, html, "2026-12-16", self._attachments),
            attachments=list(self._attachments),
        )


class _ScriptedClient:
    def __init__(
        self,
        *,
        robots_result: RobotsCheckResult,
        text_responses: dict[str, str | Exception] | None = None,
        blob_responses: dict[str, bytes | Exception] | None = None,
    ) -> None:
        self.robots_result = robots_result
        self.text_responses = text_responses or {}
        self.blob_responses = blob_responses or {}
        self.robots_calls: list[str] = []
        self.get_calls: list[str] = []
        self.download_calls: list[str] = []

    def check_robots(self, target_url: str) -> RobotsCheckResult:
        self.robots_calls.append(target_url)
        return self.robots_result

    def get_text(self, url: str, *, referer: str | None = None) -> str:
        self.get_calls.append(url)
        res = self.text_responses.get(url, "합성 공고 본문")
        if isinstance(res, Exception):
            raise res
        return res

    def download_bytes(self, url: str, *, referer: str | None = None) -> bytes:
        self.download_calls.append(url)
        res = self.blob_responses[url]
        if isinstance(res, Exception):
            raise res
        return res

    def close(self) -> None:
        pass


def test_robots_failure_and_404_clear_stale_allowed_in_db(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/robots-stale-clear"
    adapter = _ConfigurableSyntheticAdapter(list_url)
    try:
        # Seed stale robots_allowed=True
        with psycopg.connect(cfg.dsn()) as conn:
            upsert_source(conn, adapter.source_info, datetime.now(timezone.utc), True)
            conn.commit()

        # 1) robots check error -> exit 2 AND stale True cleared to NULL
        err_client = _ScriptedClient(
            robots_result=RobotsCheckResult(
                datetime.now(timezone.utc), "error", None, "https://synthetic-e2e.invalid/robots.txt", "timeout"
            )
        )
        rc_err = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=err_client)
        assert rc_err == 2
        assert err_client.get_calls == []
        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT robots_checked_at, robots_allowed FROM sources WHERE list_url = %s",
                    (list_url,),
                )
                assert cur.fetchone() == (None, None)

        # Re-seed stale True, then test robots 404 blocked -> exit 3 AND stale True cleared to NULL
        with psycopg.connect(cfg.dsn()) as conn:
            upsert_source(conn, adapter.source_info, datetime.now(timezone.utc), True)
            conn.commit()

        client_404 = _ScriptedClient(
            robots_result=RobotsCheckResult(
                datetime.now(timezone.utc), "missing_404", 404, "https://synthetic-e2e.invalid/robots.txt", "404"
            )
        )
        rc_404 = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=client_404)
        assert rc_404 == 3
        assert client_404.get_calls == []
        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT robots_checked_at, robots_allowed FROM sources WHERE list_url = %s",
                    (list_url,),
                )
                assert cur.fetchone() == (None, None)
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_inactive_source_stops_before_any_http_request(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/inactive-source"
    adapter = _ConfigurableSyntheticAdapter(list_url)
    try:
        with psycopg.connect(cfg.dsn()) as conn:
            src_id = upsert_source(conn, adapter.source_info, datetime.now(timezone.utc), True)
            with conn.cursor() as cur:
                cur.execute("UPDATE sources SET is_active = false WHERE id = %s", (src_id,))
            conn.commit()

        spy = _ScriptedClient(
            robots_result=RobotsCheckResult(
                datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
            )
        )
        rc = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=spy)
        assert rc == 4
        assert spy.robots_calls == []
        assert spy.get_calls == []

        # --dry-run must also stop before sending any HTTP request to an inactive source
        spy_dry = _ScriptedClient(
            robots_result=RobotsCheckResult(
                datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
            )
        )
        rc_dry = run_collection(cfg, parse_args(["--limit", "1", "--dry-run"]), adapter=adapter, client=spy_dry)
        assert rc_dry == 4
        assert spy_dry.robots_calls == []
        assert spy_dry.get_calls == []

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM crawl_runs WHERE source_id = %s", (src_id,))
                assert cur.fetchone()[0] == 0
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_attachment_content_change_creates_v2_while_failures_and_partial_recovery_do_not(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/att-versioning"
    doc_url = "https://synthetic-e2e.invalid/files/notice.pdf"
    form_url = "https://synthetic-e2e.invalid/files/form.hwpx"

    pdf_v1 = build_minimal_pdf("Notice Document V1")
    pdf_v2 = build_minimal_pdf("Notice Document V2 Updated Criteria")
    form_bytes = b"HWPX-SYNTHETIC-FORM-V1"

    attachments = [
        AttachmentCandidate(kind="file", position=None, original_name="공고문.pdf", file_ext="pdf", source_url=doc_url),
        AttachmentCandidate(kind="file", position=None, original_name="신청서.hwpx", file_ext="hwpx", source_url=form_url),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Run 1: notice v1 saved, doc.pdf downloaded, form.hwpx download FAILS
        c1 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={doc_url: pdf_v1, form_url: HttpFetchError("503 temporary")},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1) == 0

        # Run 2: doc.pdf download FAILS transiently, form.hwpx retry SUCCEEDS -> NO new version!
        c2 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={doc_url: HttpFetchError("timeout"), form_url: form_bytes},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c2) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                assert cur.fetchone()[0] == 1  # Download failure + retry must NOT create v2!

                cur.execute(
                    """
                    SELECT na.storage_key, na.file_hash, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s AND na.original_name = '공고문.pdf'
                    """,
                    (list_url,),
                )
                v1_key, v1_hash, v1_text = cur.fetchone()
                assert v1_hash == sha256_bytes(pdf_v1)
                assert "Notice Document V1" in v1_text

        # Corrupt/truncate the v1 file on disk, then re-run with SAME pdf_v1 bytes -> recovers file, NO v2!
        v1_disk_path = tmp_path / v1_key
        v1_disk_path.write_bytes(pdf_v1[:15])
        assert sha256_file(v1_disk_path) != v1_hash

        c3 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={doc_url: pdf_v1, form_url: form_bytes},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c3) == 0
        assert sha256_file(v1_disk_path) == v1_hash  # Partial file recovered!

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                assert cur.fetchone()[0] == 1

        # Run 4: same filename & URL, but server now returns DIFFERENT pdf_v2 bytes -> creates v2, preserves v1 & old file!
        c4 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={doc_url: pdf_v2, form_url: form_bytes},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c4) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT nv.version_no, na.original_name, na.download_status,
                           na.storage_key, na.file_hash, na.extracted_text
                    FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    JOIN notice_attachments na ON na.notice_version_id = nv.id
                    WHERE s.list_url = %s
                    ORDER BY nv.version_no ASC, na.original_name ASC
                    """,
                    (list_url,),
                )
                rows = cur.fetchall()
                assert len(rows) == 4  # 2 attachments on v1 + 2 attachments on v2
                v1_pdf_row = [r for r in rows if r[0] == 1 and r[1] == "공고문.pdf"][0]
                v2_pdf_row = [r for r in rows if r[0] == 2 and r[1] == "공고문.pdf"][0]
                v2_form_row = [r for r in rows if r[0] == 2 and r[1] == "신청서.hwpx"][0]

                assert v1_pdf_row[4] == sha256_bytes(pdf_v1)
                assert "Notice Document V1" in v1_pdf_row[5]
                assert v2_pdf_row[4] == sha256_bytes(pdf_v2)
                assert "Notice Document V2 Updated Criteria" in v2_pdf_row[5]
                assert v1_pdf_row[3] != v2_pdf_row[3]
                assert (tmp_path / v1_pdf_row[3]).read_bytes() == pdf_v1  # Old file preserved!
                assert (tmp_path / v2_pdf_row[3]).read_bytes() == pdf_v2  # New file saved!
                assert v2_form_row[2] == "downloaded"
                assert v2_form_row[4] == sha256_bytes(form_bytes)
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_empty_list_vs_parse_error_vs_total_detail_failure(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/list-states"
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )
    try:
        # 1) Genuine empty list -> completed, found_count=0
        adapter_empty = _ConfigurableSyntheticAdapter(list_url, list_mode="empty")
        rc_empty = run_collection(
            cfg, parse_args(["--limit", "1"]), adapter=adapter_empty, client=_ScriptedClient(robots_result=robots_ok)
        )
        assert rc_empty == 0

        # 2) List parse failure -> failed, found_count=NULL
        adapter_parse_err = _ConfigurableSyntheticAdapter(list_url, list_mode="parse_error")
        rc_parse = run_collection(
            cfg, parse_args(["--limit", "1"]), adapter=adapter_parse_err, client=_ScriptedClient(robots_result=robots_ok)
        )
        assert rc_parse == 1

        # 3) Total detail fetch failure -> failed, found_count=1, failed_count=1
        adapter_detail = _ConfigurableSyntheticAdapter(list_url, list_mode="single")
        detail_fail_client = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={adapter_detail.build_detail_url("N-1"): HttpFetchError("HTTP 500 detail")},
        )
        rc_detail = run_collection(
            cfg, parse_args(["--limit", "1"]), adapter=adapter_detail, client=detail_fail_client
        )
        assert rc_detail == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT cr.status, cr.found_count, cr.failed_count
                    FROM crawl_runs cr
                    JOIN sources s ON s.id = cr.source_id
                    WHERE s.list_url = %s
                    ORDER BY cr.id ASC
                    """,
                    (list_url,),
                )
                runs = cur.fetchall()
                assert runs == [
                    ("completed", 0, 0),
                    ("failed", None, 1),
                    ("failed", 1, 1),
                ]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_db_error_finalizes_crawl_run_as_failed_not_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/db-error-finalize"
    adapter = _ConfigurableSyntheticAdapter(list_url)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )
    try:
        def _boom(*args, **kwargs):
            raise psycopg.OperationalError("Simulated mid-run DB failure")

        monkeypatch.setattr("morph_collector.main.save_notice_with_version", _boom)

        rc = run_collection(
            cfg, parse_args(["--limit", "1"]), adapter=adapter, client=_ScriptedClient(robots_result=robots_ok)
        )
        assert rc == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT cr.status, cr.finished_at IS NOT NULL, cr.failed_count
                    FROM crawl_runs cr
                    JOIN sources s ON s.id = cr.source_id
                    WHERE s.list_url = %s
                    ORDER BY cr.id DESC LIMIT 1
                    """,
                    (list_url,),
                )
                status, has_finished_at, failed_count = cur.fetchone()
                assert status == "failed"
                assert has_finished_at is True
                assert failed_count >= 1
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_pdf_maintenance_html_is_rejected_before_saving_or_creating_new_version(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/pdf-maintenance-html"
    doc_url = "https://synthetic-e2e.invalid/files/notice.pdf"
    pdf_v1 = build_minimal_pdf("Valid Original Notice PDF V1")
    maintenance_html = (
        "<!DOCTYPE html><html><head><title>시스템 점검 안내</title></head>"
        "<body><h1>시스템 점검 중입니다. 잠시 후 다시 이용해 주세요.</h1></body></html>"
    ).encode("utf-8")

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="공고문.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Run 1: valid PDF saved as v1
        c1 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_v1})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.id, na.storage_key, na.file_hash, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                v1_att_id, v1_key, v1_hash, v1_text = cur.fetchone()
                assert v1_hash == sha256_bytes(pdf_v1)
                assert "Valid Original Notice PDF V1" in v1_text

        html_hash = sha256_bytes(maintenance_html)
        html_expected_path = tmp_path / f"{html_hash[:2]}/{html_hash}.pdf"

        # Run 2: same PDF URL now returns HTTP 200 maintenance HTML -> must reject before saving or v2
        c2 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: maintenance_html})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c2) == 0

        # Run 3: even with --no-extract-pdf, maintenance HTML must still be rejected before saving or v2
        c3 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: maintenance_html})
        assert run_collection(cfg, parse_args(["--limit", "1", "--no-extract-pdf"]), adapter=adapter, client=c3) == 0

        assert not html_expected_path.exists()
        assert (tmp_path / v1_key).read_bytes() == pdf_v1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                assert cur.fetchone()[0] == 1  # Must NOT create v2 from maintenance HTML!

                cur.execute(
                    """
                    SELECT download_status, storage_key, file_hash, extracted_text
                    FROM notice_attachments WHERE id = %s
                    """,
                    (v1_att_id,),
                )
                dl_status, cur_key, cur_hash, cur_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert cur_key == v1_key
                assert cur_hash == v1_hash
                assert cur_text == v1_text

                cur.execute(
                    """
                    SELECT cf.stage, cf.notice_attachment_id
                    FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s
                    ORDER BY cf.id DESC LIMIT 1
                    """,
                    (list_url,),
                )
                fail_stage, fail_att_id = cur.fetchone()
                assert fail_stage == "download_file"
                assert fail_att_id == v1_att_id
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_new_notice_pdf_maintenance_html_not_saved_as_downloaded(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/new-pdf-maintenance-html"
    doc_url = "https://synthetic-e2e.invalid/files/new-notice.pdf"
    maintenance_html = b"<html><body><h1>Maintenance</h1></body></html>"

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="신규공고문.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )
    html_hash = sha256_bytes(maintenance_html)
    html_expected_path = tmp_path / f"{html_hash[:2]}/{html_hash}.pdf"

    try:
        c1 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: maintenance_html})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1) == 0

        assert not html_expected_path.exists()
        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.download_status, na.storage_key, na.file_hash
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                dl_status, storage_key, file_hash = cur.fetchone()
                assert dl_status == "failed"
                assert storage_key is None
                assert file_hash is None

                cur.execute(
                    """
                    SELECT cf.stage
                    FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                assert [r[0] for r in cur.fetchall()] == ["download_file"]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_db_error_saving_extracted_text_after_retry_download_marks_run_failed_not_download_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/extract-text-db-error"
    doc_url = "https://synthetic-e2e.invalid/files/retry-doc.pdf"
    pdf_v1 = build_minimal_pdf("Retry Downloaded Valid PDF 2026")

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="재시도공고문.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Run 1: initial download fails so attachment is left in 'failed' (attempts=1)
        c1 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={doc_url: HttpFetchError("503 temporary error")},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1) == 0

        # Run 2: retry download succeeds, then DB fails while saving extracted_text
        def _db_boom(*args, **kwargs):
            raise psycopg.OperationalError("Simulated DB error saving extracted_text")

        monkeypatch.setattr("morph_collector.main.save_attachment_extracted_text", _db_boom)
        c2 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_v1})
        rc2 = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c2)
        assert rc2 == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.download_status, na.download_attempts, na.file_hash, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                dl_status, attempts, file_hash, extracted_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert attempts == 2
                assert file_hash == sha256_bytes(pdf_v1)
                assert extracted_text is None

                cur.execute(
                    """
                    SELECT cr.id, cr.status, cr.finished_at IS NOT NULL, cr.failed_count
                    FROM crawl_runs cr
                    JOIN sources s ON s.id = cr.source_id
                    WHERE s.list_url = %s
                    ORDER BY cr.id DESC LIMIT 1
                    """,
                    (list_url,),
                )
                run2_id, run2_status, has_finished, failed_count = cur.fetchone()
                assert run2_status == "failed"
                assert has_finished is True
                assert failed_count >= 1

                cur.execute(
                    """
                    SELECT stage FROM crawl_failures
                    WHERE crawl_run_id = %s
                    ORDER BY id ASC
                    """,
                    (run2_id,),
                )
                run2_stages = [r[0] for r in cur.fetchall()]
                assert "download_file" not in run2_stages
                assert run2_stages == ["extract_text"]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_db_error_saving_extracted_text_after_initial_download_marks_run_failed_not_download_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/initial-extract-text-db-error"
    doc_url = "https://synthetic-e2e.invalid/files/initial-doc.pdf"
    pdf_v1 = build_minimal_pdf("Initial Downloaded Valid PDF 2026")

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="신규추출오류.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        def _db_boom(*args, **kwargs):
            raise psycopg.OperationalError("Simulated DB error on initial extracted_text save")

        monkeypatch.setattr("morph_collector.main.save_attachment_extracted_text", _db_boom)
        c1 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_v1})
        rc = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1)
        assert rc == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.download_status, na.download_attempts, na.file_hash, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                dl_status, attempts, file_hash, extracted_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert attempts == 1
                assert file_hash == sha256_bytes(pdf_v1)
                assert extracted_text is None

                cur.execute(
                    """
                    SELECT cr.id, cr.status, cr.finished_at IS NOT NULL, cr.failed_count
                    FROM crawl_runs cr
                    JOIN sources s ON s.id = cr.source_id
                    WHERE s.list_url = %s
                    ORDER BY cr.id DESC LIMIT 1
                    """,
                    (list_url,),
                )
                run_id, run_status, has_finished, failed_count = cur.fetchone()
                assert run_status == "failed"
                assert has_finished is True
                assert failed_count >= 1

                cur.execute(
                    "SELECT stage FROM crawl_failures WHERE crawl_run_id = %s ORDER BY id ASC",
                    (run_id,),
                )
                assert [r[0] for r in cur.fetchall()] == ["extract_text"]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_truncated_pdf_rejected_before_saving_or_creating_v2_while_scanned_pdf_preserved(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path)
    list_url_new = "https://synthetic-e2e.invalid/truncated-pdf-new"
    list_url_existing = "https://synthetic-e2e.invalid/truncated-pdf-existing"
    list_url_scanned = "https://synthetic-e2e.invalid/scanned-pdf-preserved"

    doc_url = "https://synthetic-e2e.invalid/files/notice.pdf"
    pdf_v1 = build_minimal_pdf("Valid Full Notice PDF V1")
    truncated_half = pdf_v1[: len(pdf_v1) // 2]
    truncated_no_eof = pdf_v1[:-8]
    scanned_pdf = build_minimal_pdf(None)

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="공고문.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Part A: New notice gets truncated PDF -> rejected before disk save, download_status='failed'
        adapter_new = _ConfigurableSyntheticAdapter(list_url_new, attachments=attachments)
        trunc_hash = sha256_bytes(truncated_half)
        trunc_path = tmp_path / f"{trunc_hash[:2]}/{trunc_hash}.pdf"
        c_new = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: truncated_half})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_new, client=c_new) == 0
        assert not trunc_path.exists()

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.download_status, na.storage_key, na.file_hash
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_new,),
                )
                assert cur.fetchone() == ("failed", None, None)

                cur.execute(
                    """
                    SELECT cf.stage FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_new,),
                )
                assert [r[0] for r in cur.fetchall()] == ["download_file"]

        # Part B: Existing valid v1 notice gets truncated PDF on re-run -> keeps v1 & old PDF intact
        adapter_existing = _ConfigurableSyntheticAdapter(list_url_existing, attachments=attachments)
        c_v1 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_v1})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_existing, client=c_v1) == 0

        no_eof_hash = sha256_bytes(truncated_no_eof)
        no_eof_path = tmp_path / f"{no_eof_hash[:2]}/{no_eof_hash}.pdf"
        c_trunc = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: truncated_no_eof})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_existing, client=c_trunc) == 0
        assert not no_eof_path.exists()

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_existing,),
                )
                assert cur.fetchone()[0] == 1

                cur.execute(
                    """
                    SELECT na.download_status, na.file_hash, na.storage_key
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_existing,),
                )
                dl_status, cur_hash, cur_key = cur.fetchone()
                assert dl_status == "downloaded"
                assert cur_hash == sha256_bytes(pdf_v1)
                assert (tmp_path / cur_key).read_bytes() == pdf_v1

        # Part C: Valid scanned/image-only PDF is saved as downloaded, fails only at extract_text
        adapter_scanned = _ConfigurableSyntheticAdapter(list_url_scanned, attachments=attachments)
        c_scan = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: scanned_pdf})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_scanned, client=c_scan) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.download_status, na.file_hash, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_scanned,),
                )
                dl_status, cur_hash, ext_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert cur_hash == sha256_bytes(scanned_pdf)
                assert ext_text is None

                cur.execute(
                    """
                    SELECT cf.stage FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_scanned,),
                )
                assert [r[0] for r in cur.fetchall()] == ["extract_text"]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url_new)
        _cleanup_synthetic_source(cfg.dsn(), list_url_existing)
        _cleanup_synthetic_source(cfg.dsn(), list_url_scanned)


def test_extraction_failure_reprocessed_on_rerun_and_bounded_by_max_extract_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base_cfg = _make_config(tmp_path)
    cfg = CollectorConfig(
        db_host=base_cfg.db_host,
        db_port=base_cfg.db_port,
        db_name=base_cfg.db_name,
        db_user=base_cfg.db_user,
        db_password=base_cfg.db_password,
        storage_dir=tmp_path,
        user_agent=base_cfg.user_agent,
        request_delay_sec=0.0,
        max_attachment_attempts=3,
        max_extract_attempts=2,
    )
    list_url_recover = "https://synthetic-e2e.invalid/extract-retry-recover"
    list_url_bounded = "https://synthetic-e2e.invalid/extract-retry-bounded"
    doc_url = "https://synthetic-e2e.invalid/files/extract-doc.pdf"
    pdf_valid = build_minimal_pdf("Recovered PDF Text After Retry 2026")
    pdf_scanned = build_minimal_pdf(None)

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="추출재시도.pdf",
            file_ext="pdf",
            source_url=doc_url,
        ),
    ]
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Part A: Run 1 downloads cleanly, extraction fails transiently -> Run 2 retries extraction in-place
        adapter_rec = _ConfigurableSyntheticAdapter(list_url_recover, attachments=attachments)
        calls = {"n": 0}

        def _flaky_extract(path: Path) -> str:
            calls["n"] += 1
            if calls["n"] == 1:
                raise PdfTextExtractionError("Transient extraction worker failure")
            return extract_pdf_text(path)

        monkeypatch.setattr("morph_collector.main.extract_pdf_text", _flaky_extract)

        c1 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_valid})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_rec, client=c1) == 0
        capsys.readouterr()

        c2 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_valid})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_rec, client=c2) == 0
        out_r2 = json.loads(capsys.readouterr().out)
        assert out_r2["pdf_text_retried"] == 1
        assert out_r2["pdf_text_extracted"] == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM notice_versions nv
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_recover,),
                )
                assert cur.fetchone()[0] == 1  # No bogus v2 created!

                cur.execute(
                    """
                    SELECT na.download_status, na.download_attempts, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_recover,),
                )
                dl_status, dl_attempts, ext_text = cur.fetchone()
                assert dl_status == "downloaded"
                assert dl_attempts == 1  # Extraction retry never increments download_attempts!
                assert "Recovered PDF Text After Retry 2026" in ext_text

        # Part B: Scanned PDF fails up to max_extract_attempts=2, then Run 3 skips without spamming failures
        monkeypatch.setattr("morph_collector.main.extract_pdf_text", extract_pdf_text)
        adapter_bnd = _ConfigurableSyntheticAdapter(list_url_bounded, attachments=attachments)

        for _ in range(2):
            c_scan = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_scanned})
            assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_bnd, client=c_scan) == 0
            capsys.readouterr()

        # Run 3: must skip extraction retry because extract_failures_count == 2 == max_extract_attempts
        c_scan3 = _ScriptedClient(robots_result=robots_ok, blob_responses={doc_url: pdf_scanned})
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter_bnd, client=c_scan3) == 0
        out_r3 = json.loads(capsys.readouterr().out)
        assert out_r3["pdf_text_retried"] == 0
        assert out_r3["pdf_text_failed"] == 0
        assert out_r3["pdf_text_skipped_max_attempts"] == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(*) FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s AND cf.stage = 'extract_text'
                    """,
                    (list_url_bounded,),
                )
                assert cur.fetchone()[0] == 2

                cur.execute(
                    """
                    SELECT na.download_status, na.download_attempts
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url_bounded,),
                )
                assert cur.fetchone() == ("downloaded", 1)
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url_recover)
        _cleanup_synthetic_source(cfg.dsn(), list_url_bounded)


@pytest.mark.parametrize("extension", ["docx", "hwpx"])
def test_download_only_then_extract_document_into_db(tmp_path: Path, capsys, extension: str) -> None:
    cfg = _make_config(tmp_path)
    list_url = f"https://synthetic-e2e.invalid/{extension}"
    file_url = f"https://synthetic-e2e.invalid/files/notice.{extension}"
    adapter = _ConfigurableSyntheticAdapter(
        list_url,
        attachments=[AttachmentCandidate("file", None, f"notice.{extension}", extension, file_url)],
    )
    adapter.source_info = replace(adapter.source_info, terms_status="unverified")
    client = _ScriptedClient(
        robots_result=RobotsCheckResult(
            datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
        ),
        blob_responses={file_url: document_bytes(tmp_path / f"source.{extension}", extension)},
    )
    query = """
        SELECT a.extracted_text, a.download_attempts
        FROM notice_attachments a JOIN notice_versions v ON v.id = a.notice_version_id
        JOIN notices n ON n.id = v.notice_id JOIN sources s ON s.id = n.source_id
        WHERE s.list_url = %s
    """
    try:
        download_args = parse_args(["--download-only", "--terms-no-prohibition", "--limit", "1"])
        assert run_collection(cfg, download_args, adapter=adapter, client=client) == 0
        capsys.readouterr()
        with psycopg.connect(cfg.dsn()) as conn:
            assert conn.execute(query, (list_url,)).fetchall() == [(None, 1)]

        retry_args = parse_args(["--retry-extract", "--terms-no-prohibition", "--limit", "1"])
        with psycopg.connect(cfg.dsn()) as conn:
            conn.execute(
                "UPDATE sources SET robots_allowed=false WHERE list_url = %s", (list_url,)
            )
        assert run_collection(cfg, retry_args, adapter=adapter) == 3
        with psycopg.connect(cfg.dsn()) as conn:
            assert conn.execute(query, (list_url,)).fetchall() == [(None, 1)]
            conn.execute(
                "UPDATE sources SET robots_allowed=true WHERE list_url = %s", (list_url,)
            )
        assert run_collection(cfg, retry_args, adapter=adapter) == 0
        assert json.loads(capsys.readouterr().out)["document_text"] == {"extracted": 1}
        with psycopg.connect(cfg.dsn()) as conn:
            assert conn.execute(query, (list_url,)).fetchall() == [("신청 마감 2026-12-31 18:00", 1)]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_interest_filter_requests_analysis_for_saved_version(tmp_path: Path, capsys, monkeypatch) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/interest-analysis"
    adapter = _ConfigurableSyntheticAdapter(list_url)
    client = _ScriptedClient(
        robots_result=RobotsCheckResult(
            datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
        )
    )
    args = parse_args(["--keyword", "합성", "--analysis-api", "http://api:8080", "--limit", "1"])
    calls = []

    class Response:
        status_code = 201

        def json(self):
            return {"extraction_run_id": 123}

    def post(url, *, json, timeout, allow_redirects):
        calls.append((url, json))
        return Response()

    monkeypatch.setattr("morph_collector.main.requests.post", post)
    try:
        excluded = parse_args(["--keyword", "없는 단어", "--analysis-api", "http://api:8080"])
        assert run_collection(cfg, excluded, adapter=adapter, client=client) == 0
        assert json.loads(capsys.readouterr().out)["analysis_requests"] == []
        assert calls == []

        assert run_collection(cfg, args, adapter=adapter, client=client) == 0
        requests_sent = json.loads(capsys.readouterr().out)["analysis_requests"]
        with psycopg.connect(cfg.dsn()) as conn:
            version_id = conn.execute(
                """SELECT v.id FROM notice_versions v JOIN notices n ON n.id = v.notice_id
                   JOIN sources s ON s.id = n.source_id WHERE s.list_url = %s""",
                (list_url,),
            ).fetchone()[0]
        assert calls == [("http://api:8080/runs", {
            "task_id": "notice_reading", "notice_version_id": version_id,
        })]
        assert requests_sent == [{"version_id": version_id, "run_id": 123, "status": "requested"}]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


@pytest.mark.parametrize("has_body, phase, extension, pdf_text", [
    (True, "completed", "pdf", "Recovered attachment"),
    (True, "queued", "pdf", "Recovered before the runner starts"),
    (True, "running", "pdf", "Recovered while the runner is active"),
    (False, "completed", "pdf", "Recovered attachment"),
    (True, "completed", "zip", None),
    (True, "completed", "xlsx", None),
    (True, "completed", "pdf", None),
])
def test_analysis_waits_for_download_limit_then_rechecks_recovered_files(
    tmp_path: Path, capsys, monkeypatch, has_body: bool, phase: str, extension: str, pdf_text: str | None,
) -> None:
    cfg = replace(_make_config(tmp_path), max_attachment_attempts=2, max_extract_attempts=1)
    list_url = "https://synthetic-e2e.invalid/attachment-recovery"
    filename = f"notice.{extension}"
    file_url = f"https://synthetic-e2e.invalid/download/{filename}"
    body = "모집기간: 2026.12.10. ~ 12.27." if has_body else ""
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=[
        AttachmentCandidate(kind="file", position=None, original_name=filename, file_ext=extension,
                            source_url=file_url),
    ])
    client = _ScriptedClient(
        robots_result=RobotsCheckResult(
            datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
        ),
        text_responses={adapter.build_detail_url("N-1"): body},
        blob_responses={file_url: b"<!doctype html><html>Unavailable</html>"},
    )
    argv = ["--notice-id", "N-1", "--analysis-api", "http://api:8080"]
    run_ids = []

    class Response:
        status_code = 201

        def __init__(self, run_id: int) -> None:
            self.run_id = run_id

        def json(self):
            return {"extraction_run_id": self.run_id}

    def post(url, *, json, timeout, allow_redirects):
        with psycopg.connect(cfg.dsn()) as conn:
            run_id = conn.execute(
                "INSERT INTO extraction_runs (notice_version_id) VALUES (%s) RETURNING id",
                (json["notice_version_id"],),
            ).fetchone()[0]
        run_ids.append(run_id)
        return Response(run_id)

    def collect(*options):
        args = parse_args([*argv, *options])
        assert run_collection(cfg, args, adapter=adapter, client=client) == 0
        return json.loads(capsys.readouterr().out)["analysis_requests"][0]

    def finish(run_id):
        with psycopg.connect(cfg.dsn()) as conn:
            conn.execute(
                """UPDATE extraction_runs
                      SET status = 'completed', started_at = COALESCE(started_at, now()), finished_at = now()
                   WHERE id = %s""",
                (run_id,),
            )

    monkeypatch.setattr("morph_collector.main.requests.post", post)
    try:
        assert collect()["status"] == "waiting_for_attachments"
        fallback = collect()
        if has_body:
            assert fallback["status"] == "requested"
            assert fallback["needs_attachment_review"] is True
            assert len(fallback["unverified_attachment_ids"]) == 1
            assert collect()["status"] == "already_in_progress"
            if phase == "completed":
                finish(fallback["run_id"])
                assert collect()["status"] == "already_completed"
            elif phase == "running":
                with psycopg.connect(cfg.dsn()) as conn:
                    conn.execute(
                        "UPDATE extraction_runs SET status = 'running', started_at = now() WHERE id = %s",
                        (fallback["run_id"],),
                    )
        else:
            assert fallback["status"] == "waiting_for_attachments"
            assert not run_ids
        assert client.download_calls == [file_url, file_url]

        client.blob_responses[file_url] = (
            build_minimal_pdf(pdf_text) if extension == "pdf" else b"Recovered opaque download"
        )
        recovered = collect("--retry-exhausted-downloads")
        assert recovered["version_id"] == fallback["version_id"]
        with psycopg.connect(cfg.dsn()) as conn:
            download_status, extracted_text = conn.execute(
                "SELECT download_status, extracted_text FROM notice_attachments WHERE notice_version_id = %s",
                (fallback["version_id"],),
            ).fetchone()
        assert download_status == "downloaded"
        if pdf_text is None:
            assert extracted_text is None
            assert recovered["status"] == "already_completed"
            assert len(run_ids) == 1
            return

        assert pdf_text in extracted_text
        assert "needs_attachment_review" not in recovered
        expected_run_count = 2 if has_body and phase != "queued" else 1
        if phase == "queued":
            assert recovered["status"] == "already_in_progress"
            assert "message" not in recovered
            finish(fallback["run_id"])
        else:
            if phase == "running":
                assert recovered["status"] == "already_in_progress"
                assert "반영되지 않을 수 있습니다" in recovered["message"]
                assert "--analysis-api" in recovered["message"]
                assert len(run_ids) == 1
                finish(fallback["run_id"])
                recovered = collect()
            assert recovered["status"] == "requested"
            assert collect()["status"] == "already_in_progress"
            finish(recovered["run_id"])
        assert collect()["status"] == "already_completed"
        assert len(run_ids) == expected_run_count
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_standalone_retry_extract_reprocesses_locally_without_http_and_separates_download_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_cfg = _make_config(tmp_path)
    cfg = CollectorConfig(
        db_host=base_cfg.db_host,
        db_port=base_cfg.db_port,
        db_name=base_cfg.db_name,
        db_user=base_cfg.db_user,
        db_password=base_cfg.db_password,
        storage_dir=tmp_path,
        user_agent=base_cfg.user_agent,
        request_delay_sec=0.0,
        max_attachment_attempts=3,
        max_extract_attempts=2,
    )
    list_url = "https://synthetic-e2e.invalid/standalone-retry-extract"
    scanned_pdf_url = "https://synthetic-e2e.invalid/files/scanned.pdf"
    ok_pdf_url = "https://synthetic-e2e.invalid/files/ok.pdf"
    failed_dl_pdf_url = "https://synthetic-e2e.invalid/files/failed-dl.pdf"
    scanned_bytes = build_minimal_pdf(None)
    pdf_bytes = build_minimal_pdf("Standalone Local Re-Extraction 2026")

    attachments = [
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="01_스캔미추출.pdf",
            file_ext="pdf",
            source_url=scanned_pdf_url,
        ),
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="02_다운완료미추출.pdf",
            file_ext="pdf",
            source_url=ok_pdf_url,
        ),
        AttachmentCandidate(
            kind="file",
            position=None,
            original_name="03_다운실패.pdf",
            file_ext="pdf",
            source_url=failed_dl_pdf_url,
        ),
    ]
    adapter = _ConfigurableSyntheticAdapter(list_url, attachments=attachments)
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # Run 1: download scanned.pdf and ok.pdf with --no-extract-pdf, while failed-dl.pdf fails download
        c1 = _ScriptedClient(
            robots_result=robots_ok,
            blob_responses={
                scanned_pdf_url: scanned_bytes,
                ok_pdf_url: pdf_bytes,
                failed_dl_pdf_url: HttpFetchError("503 download error"),
            },
        )
        assert (
            run_collection(cfg, parse_args(["--limit", "1", "--no-extract-pdf"]), adapter=adapter, client=c1)
            == 0
        )
        capsys.readouterr()

        # Run 2a: --retry-extract --dry-run (no HTTP client!) previews only the downloaded PDFs
        rc_dry = run_collection(
            cfg, parse_args(["--limit", "10", "--retry-extract", "--dry-run"]), adapter=adapter
        )
        assert rc_dry == 0
        dry_payload = json.loads(capsys.readouterr().out)
        assert dry_payload["mode"] == "retry_extract_dry_run"
        assert [a["original_name"] for a in dry_payload["attachments"]] == [
            "01_스캔미추출.pdf",
            "02_다운완료미추출.pdf",
        ]
        assert all(a["download_status"] == "downloaded" and a["download_attempts"] == 1 for a in dry_payload["attachments"])
        assert all(a["extract_status"] == "pending" and a["eligible_for_retry"] is True for a in dry_payload["attachments"])

        # Exhaust scanned.pdf (first by att_id) with limit=1 twice, verifying crawl_run_id IS NULL
        for _ in range(2):
            assert run_collection(cfg, parse_args(["--limit", "1", "--retry-extract"]), adapter=adapter) == 0
            p = json.loads(capsys.readouterr().out)
            assert p["pdf_text_failed"] == 1
            assert p["pdf_text_extracted"] == 0

        # Now scanned.pdf has 2 failures (== max_extract_attempts=2).
        # With limit=1, eligible ok.pdf MUST NOT be starved by exhausted scanned.pdf!
        rc_run = run_collection(cfg, parse_args(["--limit", "1", "--retry-extract"]), adapter=adapter)
        assert rc_run == 0
        run_payload = json.loads(capsys.readouterr().out)
        assert run_payload["pdf_text_extracted"] == 1
        assert run_payload["pdf_text_failed"] == 0

        # Subsequent run sees only exhausted scanned.pdf and skips it cleanly
        rc_skip = run_collection(cfg, parse_args(["--limit", "10", "--retry-extract"]), adapter=adapter)
        assert rc_skip == 0
        skip_payload = json.loads(capsys.readouterr().out)
        assert skip_payload["pdf_text_extracted"] == 0
        assert skip_payload["pdf_text_failed"] == 0
        assert skip_payload["pdf_text_skipped_max_attempts"] == 1

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT na.original_name, na.download_status, na.download_attempts, na.extracted_text
                    FROM notice_attachments na
                    JOIN notice_versions nv ON nv.id = na.notice_version_id
                    JOIN notices n ON n.id = nv.notice_id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    ORDER BY na.original_name ASC
                    """,
                    (list_url,),
                )
                rows = cur.fetchall()
                by_name = {r[0]: r[1:] for r in rows}
                assert by_name["01_스캔미추출.pdf"] == ("downloaded", 1, None)
                assert by_name["02_다운완료미추출.pdf"][0] == "downloaded"
                assert by_name["02_다운완료미추출.pdf"][1] == 1
                assert "Standalone Local Re-Extraction 2026" in by_name["02_다운완료미추출.pdf"][2]
                assert by_name["03_다운실패.pdf"] == ("failed", 1, None)

                cur.execute(
                    """
                    SELECT cf.stage, cf.crawl_run_id IS NULL
                    FROM crawl_failures cf
                    JOIN sources s ON s.id = cf.source_id
                    WHERE s.list_url = %s AND cf.stage = 'extract_text'
                    """,
                    (list_url,),
                )
                ext_failures = cur.fetchall()
                assert ext_failures == [("extract_text", True), ("extract_text", True)]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_robots_200_html_error_page_clears_stale_allowed_in_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/robots-200-html"
    adapter = _ConfigurableSyntheticAdapter(list_url)

    class _SimpleResp:
        def __init__(self, status_code: int, text: str, headers: dict[str, str]) -> None:
            self.status_code = status_code
            self.text = text
            self.headers = headers
            self.encoding = "utf-8"
            self.apparent_encoding = "utf-8"

        def close(self) -> None:
            pass

    try:
        with psycopg.connect(cfg.dsn()) as conn:
            upsert_source(conn, adapter.source_info, datetime.now(timezone.utc), True)
            conn.commit()

        requested: list[str] = []
        client = PoliteHttpClient(
            user_agent="MORPH-DB-Test/1.0",
            max_retries=1,
            request_delay_sec=0.0,
            allowed_origins=("https://synthetic-e2e.invalid",),
        )

        def _fake_session_get(url: str, **kwargs):
            requested.append(url)
            if url.endswith("/robots.txt"):
                return _SimpleResp(
                    200,
                    "<!DOCTYPE html><html><body><h1>페이지 오류 안내</h1></body></html>",
                    {"Content-Type": "text/html; charset=utf-8"},
                )
            raise AssertionError(f"Should never fetch notice URL when robots.txt returns HTML: {url}")

        monkeypatch.setattr(client._session, "get", _fake_session_get)
        try:
            rc = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=client)
            assert rc == 2
            assert requested == ["https://synthetic-e2e.invalid/robots.txt"]
        finally:
            client.close()

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT robots_checked_at, robots_allowed FROM sources WHERE list_url = %s",
                    (list_url,),
                )
                assert cur.fetchone() == (None, None)
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_seoul_campustown_synthetic_pipeline_dedup_and_pdf_versioning(tmp_path: Path) -> None:
    """Verify Seoul Campustown adapter E2E: parse -> PDF extract -> V2 save -> dedup -> PDF v2."""
    from morph_collector.sources.seoul_campustown import (
        parse_detail_html as parse_ct_detail_html,
        parse_list_html as parse_ct_list_html,
    )

    cfg = _make_config(tmp_path)
    list_url = "https://campustown.synthetic.invalid/site/main/board/university_news/list"
    detail_url = "https://campustown.seoul.go.kr/site/main/board/university_news/3418"
    pdf_url = "https://campustown.seoul.go.kr/site/main/file/download/uu/ctpdf01"

    list_html = """
    <table><tbody>
      <tr>
        <td class="num">10</td>
        <td class="category">창업경진대회</td>
        <td class="title"><a href="/site/main/board/university_news/3418?cp=1">2027년 가상대 캠퍼스타운 청년 창업 모집</a></td>
        <td class="date">2026-12-18</td>
      </tr>
    </tbody></table>
    """
    detail_html = """
    <div class="board_detail_wrap">
      <div class="board_detail_top">
        <div class="detail_title"><h3>2027년 가상대 캠퍼스타운 청년 창업 모집</h3></div>
        <div class="detail_sub"><ul><li>등록일 : 2026-12-18</li></ul></div>
      </div>
      <div class="board_detail_cont">
        <p>서울 청년 예비창업자 모집 본문입니다. 상세 조건은 공고문 PDF 참고.</p>
      </div>
      <div class="board_detail_file">
        <ul>
          <li>
            <a href="/site/main/file/download/uu/ctpdf01" class="file_download">
              <strong>가상대_청년창업_모집공고문.pdf</strong> (1.1MB)
            </a>
          </li>
        </ul>
      </div>
    </div>
    """

    class _SyntheticCampustownAdapter:
        source_info = SourceInfo(
            source_key="seoul_campustown_syn",
            organization_name="서울특별시 캠퍼스타운 (합성)",
            board_name="캠타프로그램",
            list_url=list_url,
            terms_status="confirmed",
            default_active=True,
        )

        def build_detail_url(self, notice_id: str) -> str:
            return f"https://campustown.seoul.go.kr/site/main/board/university_news/{notice_id}"

        def parse_list_html(self, html: str) -> list[ListItem]:
            return parse_ct_list_html(html)

        def parse_detail_html(self, html: str, notice_id: str, url: str) -> NoticeCandidate:
            return parse_ct_detail_html(html, notice_id, url)

    adapter = _SyntheticCampustownAdapter()
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://campustown.synthetic.invalid/robots.txt"
    )
    pdf_v1 = build_minimal_pdf("CampusTown Youth Startup Eligibility V1 Deadline 2027-01-14")
    pdf_v2 = build_minimal_pdf("CampusTown Youth Startup Eligibility V2 Extended 2027-01-21")

    try:
        # Run 1: initial save + PDF text extraction
        c1 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html, detail_url: detail_html},
            blob_responses={pdf_url: pdf_v1},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c1) == 0

        # Run 2: duplicate re-run with identical notice & PDF -> no duplicate notice or v2
        c2 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html, detail_url: detail_html},
            blob_responses={pdf_url: pdf_v1},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c2) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT count(DISTINCT n.id), count(nv.id)
                    FROM notices n
                    JOIN notice_versions nv ON nv.notice_id = n.id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    """,
                    (list_url,),
                )
                assert cur.fetchone() == (1, 1)

        # Run 3: same notice URL/filename, PDF bytes updated -> same notice_id, version_no=2, v1 preserved
        c3 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html, detail_url: detail_html},
            blob_responses={pdf_url: pdf_v2},
        )
        assert run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c3) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT n.id, n.original_no, nv.version_no, na.file_hash, na.storage_key, na.extracted_text
                    FROM notices n
                    JOIN notice_versions nv ON nv.notice_id = n.id
                    JOIN notice_attachments na ON na.notice_version_id = nv.id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    ORDER BY nv.version_no ASC
                    """,
                    (list_url,),
                )
                rows = cur.fetchall()
                assert len(rows) == 2
                assert rows[0][0] == rows[1][0]  # Same notice_id
                assert rows[0][1] == "3418"
                assert rows[0][2] == 1 and rows[1][2] == 2
                assert rows[0][3] == sha256_bytes(pdf_v1)
                assert rows[1][3] == sha256_bytes(pdf_v2)
                assert "Deadline 2027-01-14" in rows[0][5]
                assert "Extended 2027-01-21" in rows[1][5]
                assert (tmp_path / rows[0][4]).read_bytes() == pdf_v1
                assert (tmp_path / rows[1][4]).read_bytes() == pdf_v2
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_gh_synthetic_pipeline_pdf_versioning_and_separate_correction_post(tmp_path: Path) -> None:
    """Verify GH adapter E2E: dedup, in-place PDF change (v2), and separate correction post (distinct notice_id)."""
    from morph_collector.sources.gh_apply import (
        GH_PURCHASE_RENT_BOARD_CODE,
        build_detail_url as build_gh_detail_url,
        parse_detail_html as parse_gh_detail_html,
        parse_list_html as parse_gh_list_html,
    )

    cfg = _make_config(tmp_path)
    list_url = "https://gh.synthetic.invalid/sb/sr/sr7155/selectPbancRentHouseList.do"
    orig_detail_url = build_gh_detail_url(GH_PURCHASE_RENT_BOARD_CODE, "855:01")
    corr_detail_url = build_gh_detail_url(GH_PURCHASE_RENT_BOARD_CODE, "960:02")
    orig_pdf_url = "https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=855&atchFileSn=10&atchFileDtlSn=2&mode=1&v=1"
    corr_pdf_url = "https://apply-cdn.gh.or.kr/sr/sr7155/selectFileDown.do?pbancNo=960&atchFileSn=20&atchFileDtlSn=2&mode=1&v=1"

    list_html_initial = """
    <table>
      <tr><th>번호</th><th>유형</th><th>공고명</th><th>지역</th><th>첨부</th><th>게시일</th></tr>
      <tr>
        <td>1</td><td>매입임대</td>
        <td><a href="#a" data-pbancNo="855" data-pbancKndCd="01" data-bizTyNm="매입임대">2026년 2차 청년 매입임대주택 입주자 모집공고</a></td>
        <td>경기도<td><img src="/images/sub/pdf.png" alt="pdf파일"></td><td>2026-11-27</td>
      </tr>
    </table>
    """
    list_html_with_separate_corr = """
    <table>
      <tr><th>번호</th><th>유형</th><th>공고명</th><th>지역</th><th>첨부</th><th>게시일</th></tr>
      <tr>
        <td>1</td><td>매입임대</td>
        <td><a href="#a" data-pbancNo="960" data-pbancKndCd="02" data-bizTyNm="매입임대">[정정공고] 2026년 2차 청년 매입임대주택 입주자 모집공고</a></td>
        <td>경기도<td><img src="/images/sub/pdf.png" alt="pdf파일"></td><td>2026-12-03</td>
      </tr>
      <tr>
        <td>2</td><td>매입임대</td>
        <td><a href="#a" data-pbancNo="855" data-pbancKndCd="01" data-bizTyNm="매입임대">2026년 2차 청년 매입임대주택 입주자 모집공고</a></td>
        <td>경기도<td><img src="/images/sub/pdf.png" alt="pdf파일"></td><td>2026-11-27</td>
      </tr>
    </table>
    """

    def _detail_html(title: str, posted: str, pdf_href: str, pdf_name: str, note: str) -> str:
        return f"""
        <div class="sub_textbox">
          <table>
            <tr><th>공고명</th><td colspan="3"><b>{title}</b></td></tr>
            <tr><th>공고상태</th><td>접수중</td><th>유형</th><td>매입임대</td></tr>
            <tr><th>공고일</th><td colspan="3">{posted}</td></tr>
            <tr><th>공고문</th><td colspan="3">
              <p>
                <a href="{pdf_href}">{pdf_name} (328488 Byte)</a>
                <a href="{pdf_href}"><img src="/images/common/btn_atch_download.png" alt="다운로드"></a>
              </p>
            </td></tr>
          </table>
          <div class="bg_box"><span>{note}</span></div>
        </div>
        """

    orig_detail_html = _detail_html(
        "2026년 2차 청년 매입임대주택 입주자 모집공고",
        "2026.11.27",
        orig_pdf_url,
        "붙임1_청년매입임대_공고문.pdf",
        "경기도 청년(만 19세~39세) 대상 매입임대주택 모집입니다.",
    )
    corr_detail_html = _detail_html(
        "[정정공고] 2026년 2차 청년 매입임대주택 입주자 모집공고",
        "2026.12.03",
        corr_pdf_url,
        "붙임1_청년매입임대_정정공고문.pdf",
        "별도 게시물로 등록된 정정 공고입니다. 접수 마감일이 12월 18일로 변경되었습니다.",
    )

    class _SyntheticGhAdapter:
        source_info = SourceInfo(
            source_key="gh_purchase_rent_syn",
            organization_name="경기주택도시공사(GH) 주택청약·임대센터 (합성)",
            board_name="청약공고 · 매입임대",
            list_url=list_url,
            terms_status="confirmed",
            default_active=True,
        )

        def build_detail_url(self, notice_id: str) -> str:
            return build_gh_detail_url(GH_PURCHASE_RENT_BOARD_CODE, notice_id)

        def parse_list_html(self, html: str) -> list[ListItem]:
            return parse_gh_list_html(html, board_code=GH_PURCHASE_RENT_BOARD_CODE)

        def parse_detail_html(self, html: str, notice_id: str, url: str) -> NoticeCandidate:
            return parse_gh_detail_html(html, notice_id, url)

    adapter = _SyntheticGhAdapter()
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://gh.synthetic.invalid/robots.txt"
    )
    pdf_v1 = build_minimal_pdf("GH Youth Rental V1 Income Tier 1")
    pdf_v2 = build_minimal_pdf("GH Youth Rental V2 Updated PDF Table")
    pdf_corr = build_minimal_pdf("GH Separate Correction Post PBANC 960")

    try:
        # Run 1: Original notice pbancNo=855 saved as v1
        c1 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html_initial, orig_detail_url: orig_detail_html},
            blob_responses={orig_pdf_url: pdf_v1},
        )
        assert run_collection(cfg, parse_args(["--limit", "2"]), adapter=adapter, client=c1) == 0

        # Run 2: Duplicate re-run -> unchanged (still 1 notice, 1 version)
        c2 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html_initial, orig_detail_url: orig_detail_html},
            blob_responses={orig_pdf_url: pdf_v1},
        )
        assert run_collection(cfg, parse_args(["--limit", "2"]), adapter=adapter, client=c2) == 0

        # Run 3: Same post pbancNo=855 PDF changed in-place -> SAME notice_id, version_no=2
        c3 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={list_url: list_html_initial, orig_detail_url: orig_detail_html},
            blob_responses={orig_pdf_url: pdf_v2},
        )
        assert run_collection(cfg, parse_args(["--limit", "2"]), adapter=adapter, client=c3) == 0

        # Run 4: Separate correction post pbancNo=960 added -> DISTINCT notice_id (v1), original stays v2
        c4 = _ScriptedClient(
            robots_result=robots_ok,
            text_responses={
                list_url: list_html_with_separate_corr,
                orig_detail_url: orig_detail_html,
                corr_detail_url: corr_detail_html,
            },
            blob_responses={orig_pdf_url: pdf_v2, corr_pdf_url: pdf_corr},
        )
        assert run_collection(cfg, parse_args(["--limit", "5"]), adapter=adapter, client=c4) == 0

        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT n.id, n.original_no, n.compare_key, nv.version_no, nv.title, na.extracted_text
                    FROM notices n
                    JOIN notice_versions nv ON nv.notice_id = n.id
                    JOIN notice_attachments na ON na.notice_version_id = nv.id
                    JOIN sources s ON s.id = n.source_id
                    WHERE s.list_url = %s
                    ORDER BY n.original_no ASC, nv.version_no ASC
                    """,
                    (list_url,),
                )
                rows = cur.fetchall()
                assert len(rows) == 3  # pbancNo=855 (v1, v2) + pbancNo=960 (v1)

                orig_v1, orig_v2, sep_corr = rows
                assert orig_v1[1] == "855" and orig_v2[1] == "855"
                assert orig_v1[0] == orig_v2[0]  # Same notice_id for in-place edit
                assert (orig_v1[3], orig_v2[3]) == (1, 2)
                assert "Income Tier 1" in orig_v1[5]
                assert "Updated PDF Table" in orig_v2[5]

                assert sep_corr[1] == "960"
                assert sep_corr[2] == "pbancNo=960"
                assert sep_corr[0] != orig_v1[0]  # Separate notice_id for separate correction post!
                assert sep_corr[3] == 1
                assert "[정정공고]" in sep_corr[4]
                assert "PBANC 960" in sep_corr[5]
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)


def test_default_inactive_source_blocks_until_explicitly_activated_in_db(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    list_url = "https://synthetic-e2e.invalid/default-inactive-candidate"

    class _DefaultInactiveAdapter(_ConfigurableSyntheticAdapter):
        def __init__(self) -> None:
            super().__init__(list_url)
            self.source_info = SourceInfo(
                source_key="synthetic_default_inactive",
                organization_name="후보기관(기본비활성)",
                board_name="후보 게시판",
                list_url=list_url,
                terms_status="confirmed",
                default_active=False,
            )

    adapter = _DefaultInactiveAdapter()
    robots_ok = RobotsCheckResult(
        datetime.now(timezone.utc), "allowed", 200, "https://synthetic-e2e.invalid/robots.txt"
    )

    try:
        # 1) Not yet in DB + default_active=False -> blocked with exit 4, 0 HTTP calls
        spy1 = _ScriptedClient(robots_result=robots_ok)
        rc1 = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=spy1)
        assert rc1 == 4
        assert spy1.robots_calls == []
        assert spy1.get_calls == []

        # 2) Even if inserted via upsert_source, default_active=False stores is_active=false
        with psycopg.connect(cfg.dsn()) as conn:
            src_id = upsert_source(conn, adapter.source_info, datetime.now(timezone.utc), True)
            conn.commit()
            with conn.cursor() as cur:
                cur.execute("SELECT is_active FROM sources WHERE id = %s", (src_id,))
                assert cur.fetchone()[0] is False

        spy2 = _ScriptedClient(robots_result=robots_ok)
        rc2 = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=spy2)
        assert rc2 == 4
        assert spy2.robots_calls == []

        # 3) Explicitly activating in DB allows execution
        with psycopg.connect(cfg.dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE sources SET is_active = true WHERE id = %s", (src_id,))
            conn.commit()

        c3 = _ScriptedClient(robots_result=robots_ok)
        rc3 = run_collection(cfg, parse_args(["--limit", "1"]), adapter=adapter, client=c3)
        assert rc3 == 0
        assert len(c3.get_calls) >= 2
    finally:
        _cleanup_synthetic_source(cfg.dsn(), list_url)
