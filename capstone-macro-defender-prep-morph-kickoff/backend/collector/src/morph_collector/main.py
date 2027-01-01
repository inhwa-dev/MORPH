from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from urllib.parse import urlsplit

import psycopg
import requests

from morph_collector.config import CollectorConfig
from morph_collector.hash_util import normalize_text, sha256_bytes, sha256_file
from morph_collector.http_client import InvalidAttachmentContentError, PoliteHttpClient
from morph_collector.models import AttachmentCandidate, ListItem, NoticeCandidate, RunSummary
from morph_collector.document_extractor import (
    DOCUMENT_EXTENSIONS,
    DocumentTextExtractionError,
    extract_document_text,
)
from morph_collector.pdf_extractor import (
    PdfIntegrityError,
    PdfTextExtractionError,
    extract_pdf_text,
    validate_pdf_bytes,
)
from morph_collector.repository import (
    DownloadedBlobInfo,
    StoredAttachmentTask,
    clear_source_robots_status,
    create_crawl_run,
    create_version_for_attachment_changes,
    find_existing_storage_key,
    finish_crawl_run,
    get_source_active_status,
    load_notice_attachments,
    load_pending_extractions,
    mark_attachment_downloaded,
    mark_attachment_failed,
    persist_attachment_blob,
    record_failure,
    save_attachment_extracted_text,
    save_notice_with_version,
    upsert_source,
)
from morph_collector.sources.base import ListParseError, NoticeSiteAdapter
from morph_collector.sources.registry import DEFAULT_SOURCE, get_adapter, list_sources


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MORPH 공공기관 공고 수집기 (공통 수집 엔진 → PostgreSQL V2)"
    )
    parser.add_argument(
        "--source",
        type=str,
        default=DEFAULT_SOURCE,
        choices=list_sources(),
        help=f"수집할 사이트 어댑터 선택 (기본: {DEFAULT_SOURCE})",
    )
    parser.add_argument(
        "--list-sources",
        action="store_true",
        help="등록된 수집 사이트 목록과 이용 조건 확인 상태를 출력하고 종료",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=2,
        help="수집할 최대 공고 수 (기본 2, 최대 20)",
    )
    parser.add_argument(
        "--notice-id",
        type=str,
        default="",
        help="특정 공고 ID만 지정해 수집할 때 쉼표로 입력 (예: 2612010003,2608270014)",
    )
    parser.add_argument(
        "--keyword",
        action="append",
        default=[],
        help="목록 제목에 포함할 관심 단어 (여러 번 지정하면 모든 단어가 포함된 제목만 선택)",
    )
    parser.add_argument(
        "--analysis-api",
        help="정상 저장한 공고의 분석을 요청할 서비스 API 주소 (예: http://api:8080)",
    )
    parser.add_argument(
        "--pst-sn",
        type=str,
        default="",
        help="[호환 별칭] --notice-id와 동일하게 특정 공고 ID를 쉼표로 지정",
    )
    parser.add_argument(
        "--require-pdf",
        action="store_true",
        help="목록에서 PDF 첨부가 있는 공고를 우선 선택 (--scan-limit 범위 내 탐색)",
    )
    parser.add_argument(
        "--scan-limit",
        type=int,
        default=10,
        help="--require-pdf 사용 시 상세 페이지를 확인할 최대 목록 수 (기본 10, 최대 20)",
    )
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="첨부파일을 내려받지 않고 메타데이터(pending)만 저장",
    )
    parser.add_argument(
        "--no-extract-pdf",
        action="store_true",
        help="PDF와 지원 문서의 텍스트 추출 생략 (기존 옵션 이름)",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="약관 및 robots.txt 검사 후 원본 파일만 저장하고 첨부 텍스트 추출은 생략",
    )
    parser.add_argument(
        "--retry-extract",
        action="store_true",
        help="이미 다운로드된 지원 문서 중 텍스트 추출이 미완료·실패한 첨부만 외부 요청 없이 로컬에서 재추출",
    )
    parser.add_argument(
        "--retry-exhausted-downloads",
        action="store_true",
        help="명시한 공고의 다운로드 한도에 도달한 실패 파일을 이번 실행에 한 번 더 시도",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB에 저장하지 않고 수집·파싱 결과만 JSON으로 출력",
    )
    parser.add_argument(
        "--terms-no-prohibition",
        action="store_true",
        help="기관 약관을 검토해 이번 실행의 수집·보관·텍스트 처리 범위를 금지하는 조항이 없음을 기록",
    )
    args = parser.parse_args(argv)
    args.keyword = [normalize_text(keyword).casefold() for keyword in args.keyword]
    if any(not keyword for keyword in args.keyword):
        parser.error("--keyword must not be blank")
    if args.keyword and (args.notice_id or args.pst_sn):
        parser.error("--keyword cannot be combined with --notice-id or --pst-sn")
    if args.download_only:
        if args.no_download or args.dry_run or args.retry_extract:
            parser.error("--download-only cannot be combined with --no-download, --dry-run, or --retry-extract")
        args.no_extract_pdf = True
    if args.limit < 1 or args.limit > 20:
        parser.error("--limit must be between 1 and 20")
    if args.scan_limit < 1 or args.scan_limit > 20:
        parser.error("--scan-limit must be between 1 and 20")
    if args.retry_extract and args.no_extract_pdf:
        parser.error("--retry-extract cannot be combined with --no-extract-pdf")
    if args.retry_exhausted_downloads and (
        not _resolve_notice_ids(args) or args.no_download or args.dry_run or args.retry_extract
    ):
        parser.error("--retry-exhausted-downloads requires --notice-id and a download run")
    if args.analysis_api and (args.no_download or args.no_extract_pdf or args.dry_run or args.retry_extract):
        parser.error("--analysis-api is available only for normal collection with text extraction")
    if args.analysis_api:
        try:
            api = urlsplit(args.analysis_api)
            if api.scheme not in ("http", "https") or not api.hostname or api.username or api.password or api.query or api.fragment:
                raise ValueError
        except ValueError:
            parser.error("--analysis-api must be an HTTP or HTTPS service URL without credentials, a query, or a fragment")
    return args


def _resolve_notice_ids(args: argparse.Namespace) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for raw in (args.notice_id, args.pst_sn):
        if not raw:
            continue
        for token in raw.split(","):
            val = token.strip()
            if val and val not in seen:
                seen.add(val)
                ids.append(val)
    return ids


def _select_candidates(
    client: PoliteHttpClient,
    adapter: NoticeSiteAdapter,
    args: argparse.Namespace,
) -> tuple[int, list[tuple[ListItem, NoticeCandidate | None, str | None]]]:
    """Fetch list and detail pages politely using the given site adapter."""
    source_info = adapter.source_info
    explicit_ids = _resolve_notice_ids(args)
    if explicit_ids:
        target_items = [
            ListItem(
                original_no=notice_id,
                title=f"notice_id={notice_id}",
                detail_url=adapter.build_detail_url(notice_id),
                has_attachment_hint=True,
            )
            for notice_id in explicit_ids[: args.limit]
        ]
        results: list[tuple[ListItem, NoticeCandidate | None, str | None]] = []
        for item in target_items:
            try:
                html = client.get_text(item.detail_url, referer=source_info.list_url)
                candidate = adapter.parse_detail_html(html, item.original_no, item.detail_url)
                results.append((item, candidate, None))
            except Exception as exc:
                results.append((item, None, str(exc)))
        return len(target_items), results

    list_html = client.get_text(source_info.list_url)
    all_items = adapter.parse_list_html(list_html)
    if not all_items:
        return 0, []
    if args.keyword:
        all_items = [
            item for item in all_items
            if all(keyword in normalize_text(item.title).casefold() for keyword in args.keyword)
        ]

    if not args.require_pdf:
        selected_items = all_items[: args.limit]
        results = []
        for item in selected_items:
            try:
                html = client.get_text(item.detail_url, referer=source_info.list_url)
                candidate = adapter.parse_detail_html(html, item.original_no, item.detail_url)
                results.append((item, candidate, None))
            except Exception as exc:
                results.append((item, None, str(exc)))
        return len(all_items), results

    matched: list[tuple[ListItem, NoticeCandidate | None, str | None]] = []
    fallbacks: list[tuple[ListItem, NoticeCandidate | None, str | None]] = []
    errors: list[tuple[ListItem, NoticeCandidate | None, str | None]] = []
    for item in all_items[: args.scan_limit]:
        if len(matched) >= args.limit:
            break
        try:
            html = client.get_text(item.detail_url, referer=source_info.list_url)
            candidate = adapter.parse_detail_html(html, item.original_no, item.detail_url)
            has_pdf = any(a.kind == "file" and a.file_ext == "pdf" for a in candidate.attachments)
            if has_pdf:
                matched.append((item, candidate, None))
            elif len(fallbacks) < args.limit:
                fallbacks.append((item, candidate, None))
        except Exception as exc:
            errors.append((item, None, str(exc)))

    if len(matched) < args.limit:
        for fb in fallbacks:
            if len(matched) >= args.limit:
                break
            matched.append(fb)
    return len(all_items), matched + errors


_HTML_PREFIXES = (
    b"<!doctype html",
    b"<html",
    b"<head",
    b"<body",
    b"<script",
)


def _looks_like_html(blob: bytes) -> bool:
    head = blob[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith(_HTML_PREFIXES)


def validate_downloaded_attachment(candidate: AttachmentCandidate, blob: bytes) -> None:
    """Validate downloaded bytes before persisting to disk or confirming a new notice version."""
    if not blob:
        raise InvalidAttachmentContentError("Downloaded empty attachment payload (0 bytes)")

    ext = (candidate.file_ext or "").lower()
    if ext == "pdf":
        if not blob.startswith(b"%PDF-"):
            if _looks_like_html(blob):
                raise InvalidAttachmentContentError(
                    "Expected PDF (%PDF-) attachment but received HTML response"
                )
            raise InvalidAttachmentContentError(
                "Expected PDF (%PDF-) attachment header, got invalid response content"
            )
        try:
            validate_pdf_bytes(blob)
        except PdfIntegrityError as exc:
            raise InvalidAttachmentContentError(str(exc)) from exc
        return

    if ext not in ("", "html", "htm", "xhtml") and _looks_like_html(blob):
        raise InvalidAttachmentContentError(
            f"Expected .{ext} attachment but received HTML response"
        )


def _record_extract_db_failure_best_effort(
    config: CollectorConfig,
    conn: psycopg.Connection,
    *,
    source_id: int,
    crawl_run_id: int | None,
    notice_id: int,
    notice_attachment_id: int,
    target_title: str,
    target_url: str,
    reason: str,
) -> None:
    try:
        if not conn.closed:
            conn.rollback()
            record_failure(
                conn,
                source_id=source_id,
                crawl_run_id=crawl_run_id,
                stage="extract_text",
                notice_id=notice_id,
                notice_attachment_id=notice_attachment_id,
                target_title=target_title,
                target_url=target_url,
                reason=reason,
            )
            conn.commit()
            return
    except Exception:
        pass

    try:
        with psycopg.connect(config.dsn()) as recovery_conn:
            record_failure(
                recovery_conn,
                source_id=source_id,
                crawl_run_id=crawl_run_id,
                stage="extract_text",
                notice_id=notice_id,
                notice_attachment_id=notice_attachment_id,
                target_title=target_title,
                target_url=target_url,
                reason=reason,
            )
            recovery_conn.commit()
    except Exception as rec_exc:
        print(
            f"[WARN] extract_text DB 오류 기록 건너뜀 (attachment_id={notice_attachment_id}): {rec_exc}",
            file=sys.stderr,
        )


def _read_attachment_text(local_path, extension: str | None) -> str:
    if extension in DOCUMENT_EXTENSIONS:
        return extract_document_text(local_path, extension)
    return extract_pdf_text(local_path)


def _extract_attachment_text(
    config: CollectorConfig,
    conn: psycopg.Connection,
    *,
    source_id: int,
    crawl_run_id: int,
    notice_id: int,
    notice_title: str,
    att_task: StoredAttachmentTask,
    local_path,
    summary: RunSummary,
) -> tuple[str, datetime] | None:
    try:
        extracted = _read_attachment_text(local_path, att_task.candidate.file_ext)
    except (PdfTextExtractionError, DocumentTextExtractionError) as exc:
        conn.rollback()
        record_failure(
            conn,
            source_id=source_id,
            crawl_run_id=crawl_run_id,
            stage="extract_text",
            notice_id=notice_id,
            notice_attachment_id=att_task.attachment_id,
            target_title=att_task.candidate.original_name or notice_title,
            target_url=att_task.candidate.source_url,
            reason=str(exc),
        )
        conn.commit()
        summary.record_extraction(att_task.candidate.file_ext, "failed")
        return None

    extracted_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
    try:
        save_attachment_extracted_text(
            conn,
            attachment_id=att_task.attachment_id,
            extracted_text=extracted,
            extracted_at=extracted_at,
        )
        conn.commit()
        summary.record_extraction(att_task.candidate.file_ext, "extracted")
        return extracted, extracted_at
    except Exception as exc:
        summary.record_extraction(att_task.candidate.file_ext, "failed")
        summary.failed_count += 1
        _record_extract_db_failure_best_effort(
            config,
            conn,
            source_id=source_id,
            crawl_run_id=crawl_run_id,
            notice_id=notice_id,
            notice_attachment_id=att_task.attachment_id,
            target_title=att_task.candidate.original_name or notice_title,
            target_url=att_task.candidate.source_url,
            reason=f"DB error saving extracted text: {exc}",
        )
        raise


def _finalize_failed_run(
    config: CollectorConfig,
    conn: psycopg.Connection,
    summary: RunSummary,
) -> None:
    """Best-effort finalization so crawl_runs never remains stuck in 'running' after DB errors."""
    failed_count = max(1, summary.failed_count)
    try:
        if not conn.closed:
            conn.rollback()
            finish_crawl_run(
                conn,
                summary.crawl_run_id,
                status="failed",
                found_count=summary.found_count,
                new_count=summary.new_count,
                changed_count=summary.changed_count,
                failed_count=failed_count,
            )
            conn.commit()
            return
    except Exception:
        pass

    try:
        with psycopg.connect(config.dsn()) as recovery_conn:
            finish_crawl_run(
                recovery_conn,
                summary.crawl_run_id,
                status="failed",
                found_count=summary.found_count,
                new_count=summary.new_count,
                changed_count=summary.changed_count,
                failed_count=failed_count,
            )
            recovery_conn.commit()
    except Exception as rec_exc:
        print(
            f"[ERROR] crawl_run(id={summary.crawl_run_id}) 실패 상태 복구 기록 실패: {rec_exc}",
            file=sys.stderr,
        )


def _clear_stale_robots_best_effort(config: CollectorConfig, list_url: str) -> None:
    try:
        with psycopg.connect(config.dsn()) as conn:
            clear_source_robots_status(conn, list_url)
            conn.commit()
    except Exception as exc:
        print(f"[WARN] 기존 robots 상태 초기화 건너뜀: {exc}", file=sys.stderr)


def _lookup_source_active_status(config: CollectorConfig, list_url: str) -> tuple[int, bool] | None:
    with psycopg.connect(config.dsn()) as pre_conn:
        return get_source_active_status(pre_conn, list_url)


def retry_failed_extractions(
    config: CollectorConfig,
    args: argparse.Namespace,
    *,
    adapter: NoticeSiteAdapter,
) -> int:
    """Reprocess already-downloaded attachments lacking extracted_text locally without external HTTP calls."""
    source_info = adapter.source_info
    storage_root = config.storage_dir.resolve()
    try:
        with psycopg.connect(config.dsn()) as conn:
            source_status = get_source_active_status(conn, source_info.list_url)
            if source_status is None:
                print(
                    json.dumps(
                        {
                            "mode": "retry_extract",
                            "source_key": source_info.source_key or args.source,
                            "source_id": None,
                            "attachments_scanned": 0,
                            "pdf_text_extracted": 0,
                            "pdf_text_failed": 0,
                            "pdf_text_skipped_max_attempts": 0,
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 0

            source_id = source_status[0]
            if not source_status[1]:
                print(f"[SKIPPED] 비활성 출처입니다 (source_id={source_id}).", file=sys.stderr)
                return 4
            robots_record = conn.execute(
                "SELECT robots_allowed FROM sources WHERE id = %s", (source_id,)
            ).fetchone()
            if robots_record is None or robots_record[0] is not True:
                print(
                    f"[BLOCKED] 출처의 robots.txt 허용 기록이 없습니다 (source_id={source_id}).",
                    file=sys.stderr,
                )
                return 3
            pending_tasks = load_pending_extractions(
                conn,
                source_id=source_id,
                max_extract_attempts=config.max_extract_attempts,
                limit=args.limit,
            )

            if args.dry_run:
                preview = {
                    "mode": "retry_extract_dry_run",
                    "source_key": source_info.source_key or args.source,
                    "source_id": source_id,
                    "max_extract_attempts": config.max_extract_attempts,
                    "attachments": [
                        {
                            "notice_id": t.notice_id,
                            "version_no": t.version_no,
                            "attachment_id": t.attachment.attachment_id,
                            "original_name": t.attachment.candidate.original_name,
                            "download_status": t.attachment.download_status,
                            "download_attempts": t.attachment.download_attempts,
                            "extract_status": t.attachment.extract_status,
                            "extract_attempts": t.attachment.extract_attempts,
                            "eligible_for_retry": t.attachment.can_retry_extraction(
                                config.max_extract_attempts
                            ),
                        }
                        for t in pending_tasks
                    ],
                }
                print(json.dumps(preview, ensure_ascii=False, indent=2))
                return 0

            extraction = RunSummary(source_id, 0, "completed", None)

            for task in pending_tasks:
                att = task.attachment
                if not att.can_retry_extraction(config.max_extract_attempts):
                    extraction.record_extraction(att.candidate.file_ext, "skipped_max_attempts")
                    continue

                assert att.storage_key is not None and att.file_hash is not None
                local_path = (config.storage_dir / att.storage_key).resolve()
                if (
                    not local_path.is_relative_to(storage_root)
                    or not local_path.is_file()
                    or sha256_file(local_path) != att.file_hash
                ):
                    record_failure(
                        conn,
                        source_id=task.source_id,
                        crawl_run_id=None,
                        stage="extract_text",
                        notice_id=task.notice_id,
                        notice_attachment_id=att.attachment_id,
                        target_title=att.candidate.original_name or task.notice_title,
                        target_url=att.candidate.source_url,
                        reason="Local downloaded attachment is missing or failed SHA-256 verification on disk",
                    )
                    conn.commit()
                    extraction.record_extraction(att.candidate.file_ext, "failed")
                    continue

                try:
                    extracted = _read_attachment_text(local_path, att.candidate.file_ext)
                except (PdfTextExtractionError, DocumentTextExtractionError) as exc:
                    conn.rollback()
                    record_failure(
                        conn,
                        source_id=task.source_id,
                        crawl_run_id=None,
                        stage="extract_text",
                        notice_id=task.notice_id,
                        notice_attachment_id=att.attachment_id,
                        target_title=att.candidate.original_name or task.notice_title,
                        target_url=att.candidate.source_url,
                        reason=str(exc),
                    )
                    conn.commit()
                    extraction.record_extraction(att.candidate.file_ext, "failed")
                    continue

                extracted_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
                try:
                    save_attachment_extracted_text(
                        conn,
                        attachment_id=att.attachment_id,
                        extracted_text=extracted,
                        extracted_at=extracted_at,
                    )
                    conn.commit()
                    extraction.record_extraction(att.candidate.file_ext, "extracted")
                except Exception as exc:
                    _record_extract_db_failure_best_effort(
                        config,
                        conn,
                        source_id=task.source_id,
                        crawl_run_id=None,
                        notice_id=task.notice_id,
                        notice_attachment_id=att.attachment_id,
                        target_title=att.candidate.original_name or task.notice_title,
                        target_url=att.candidate.source_url,
                        reason=f"DB error saving extracted text during retry: {exc}",
                    )
                    print(
                        f"[ERROR] 텍스트 재추출 결과 DB 저장 실패 (attachment_id={att.attachment_id}): {exc}",
                        file=sys.stderr,
                    )
                    return 1

            print(
                json.dumps(
                    {
                        "mode": "retry_extract",
                        "source_key": source_info.source_key or args.source,
                        "source_id": source_id,
                        "attachments_scanned": len(pending_tasks),
                        "pdf_text_extracted": extraction.pdf_text_extracted,
                        "pdf_text_failed": extraction.pdf_text_failed,
                        "pdf_text_skipped_max_attempts": extraction.pdf_text_skipped_max_attempts,
                        "document_text": extraction.document_text,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
    except psycopg.Error as exc:
        print(f"[ERROR] 텍스트 재추출 DB 연결 실패: {exc}", file=sys.stderr)
        return 1


def request_notice_analysis(
    conn: psycopg.Connection,
    config: CollectorConfig,
    api_url: str,
    version_id: int,
) -> dict:
    result = {"version_id": version_id}
    with conn.transaction():
        # Use a collector lock distinct from the one POST /runs takes.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"collector_analysis:{version_id}",),
        )
        unverified = []
        text_ready_at = []
        waiting_for_attachments = False
        for attachment in load_notice_attachments(conn, version_id):
            if attachment.candidate.kind != "file":
                continue
            if attachment.download_status != "downloaded":
                if attachment.download_attempts < config.max_attachment_attempts:
                    waiting_for_attachments = True
                else:
                    unverified.append(attachment.attachment_id)
            elif attachment.can_retry_extraction(config.max_extract_attempts):
                waiting_for_attachments = True
            elif attachment.is_extractable:
                if attachment.text_extracted_at is None:
                    unverified.append(attachment.attachment_id)
                elif (attachment.extracted_text or "").strip():
                    text_ready_at.append(attachment.text_extracted_at)

        if unverified:
            body = conn.execute(
                "SELECT body_text FROM notice_versions WHERE id = %s", (version_id,)
            ).fetchone()[0]
            if not (body or "").strip():
                waiting_for_attachments = True
            else:
                result["needs_attachment_review"] = True
                result["unverified_attachment_ids"] = unverified

        active, running_started_at, last_analysis_started_at = conn.execute(
            """SELECT bool_or(status IN ('queued', 'running')),
                      min(started_at) FILTER (WHERE status = 'running'),
                      max(started_at) FILTER (WHERE status = 'completed')
                 FROM extraction_runs
                WHERE notice_version_id = %s""",
            (version_id,),
        ).fetchone()
        if running_started_at is not None and any(when > running_started_at for when in text_ready_at):
            return {
                **result,
                "status": "already_in_progress",
                "message": (
                    "실행 중인 분석에 새 첨부 텍스트가 반영되지 않을 수 있습니다. "
                    "분석이 끝나면 같은 공고를 --analysis-api 옵션과 함께 다시 수집하세요."
                ),
            }
        if waiting_for_attachments:
            return {"version_id": version_id, "status": "waiting_for_attachments"}
        if active:
            return {**result, "status": "already_in_progress"}
        # The runner reads attachments after claiming the run, not when it is queued.
        if last_analysis_started_at is not None and not any(
            when > last_analysis_started_at for when in text_ready_at
        ):
            return {**result, "status": "already_completed"}

        try:
            response = requests.post(
                f"{api_url.rstrip('/')}/runs",
                json={"task_id": "notice_reading", "notice_version_id": version_id},
                timeout=10,
                allow_redirects=False,
            )
            if response.status_code not in (200, 201):
                raise requests.RequestException(f"HTTP {response.status_code}")
            run_id = response.json()["extraction_run_id"]
            if type(run_id) is not int:
                raise ValueError("Analysis API did not return a numeric run ID")
            return {**result, "run_id": run_id, "status": "requested"}
        except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
            return {**result, "status": "failed", "reason": str(exc)}


def run_collection(
    config: CollectorConfig,
    args: argparse.Namespace,
    *,
    adapter: NoticeSiteAdapter | None = None,
    client: PoliteHttpClient | None = None,
) -> int:
    if args.list_sources:
        listing = []
        for key in list_sources():
            info = get_adapter(key).source_info
            listing.append(
                {
                    "source_key": key,
                    "organization_name": info.organization_name,
                    "board_name": info.board_name,
                    "list_url": info.list_url,
                    "allowed_origins": list(info.effective_allowed_origins()),
                    "default_active": info.default_active,
                    "terms_status": info.terms_status,
                    "terms_note": info.terms_note,
                    "policy_url": info.policy_url,
                }
            )
        print(json.dumps(listing, ensure_ascii=False, indent=2))
        return 0

    active_adapter = adapter if adapter is not None else get_adapter(args.source)
    source_info = active_adapter.source_info

    terms_status = source_info.terms_status
    if terms_status == "prohibited":
        print(
            f"[BLOCKED] '{source_info.organization_name} / {source_info.board_name}' 약관에 금지 조항이 있습니다. "
            f"사유: {source_info.terms_note or '출처 약관 검토 결과 참고'}.",
            file=sys.stderr,
        )
        return 3
    if args.terms_no_prohibition:
        terms_status = "no_prohibition"
    if terms_status not in ("no_prohibition", "confirmed", "site_policy_silent"):
        print(
            f"[BLOCKED] '{source_info.organization_name} / {source_info.board_name}'의 약관 검토 결과가 "
            f"확정되지 않았습니다 (terms_status={terms_status}). "
            f"참고: {source_info.terms_note or '기관 이용약관 검토 필요'}. "
            "이번 작업 범위의 금지 조항이 없음을 검토한 뒤 --terms-no-prohibition을 지정하세요.",
            file=sys.stderr,
        )
        return 3

    # Local reprocessing reads saved files and does not make HTTP requests.
    if args.retry_extract:
        return retry_failed_extractions(config, args, adapter=active_adapter)

    # Gate 1.5: Inactive source check before sending any external requests (including --dry-run)
    try:
        existing_status = _lookup_source_active_status(config, source_info.list_url)
    except psycopg.Error as exc:
        print(
            f"[ERROR] 출처 활성 상태(sources.is_active) 확인 실패: {exc}",
            file=sys.stderr,
        )
        return 2
    if existing_status is not None and not existing_status[1]:
        print(
            f"[SKIPPED] 비활성 출처입니다 (source_id={existing_status[0]}, is_active=false). "
            "외부 요청을 보내지 않고 중단합니다.",
            file=sys.stderr,
        )
        return 4
    if existing_status is None and not source_info.default_active:
        print(
            f"[SKIPPED] '{source_info.organization_name} / {source_info.board_name}'은(는) "
            "기본 설정에서 비활성(default_active=false)인 후보 출처입니다. "
            "외부 요청을 보내지 않고 중단합니다. 팀 채택 및 이용 범위 확인 후 "
            "DB sources 테이블에서 활성(is_active=true)으로 등록해 실행하세요.",
            file=sys.stderr,
        )
        return 4

    owns_client = client is None
    active_client = (
        client
        if client is not None
        else PoliteHttpClient(
            user_agent=config.user_agent,
            connect_timeout_sec=config.connect_timeout_sec,
            read_timeout_sec=config.read_timeout_sec,
            max_retries=config.max_retries,
            request_delay_sec=config.request_delay_sec,
            allowed_origins=source_info.effective_allowed_origins(),
        )
    )
    try:
        # Gate 2: Origin & robots.txt check for list_url (404/error is NEVER treated as allowed=True)
        robots_res = active_client.check_robots(source_info.list_url)
        robots_checked_at, robots_allowed = robots_res.db_robots_pair

        if robots_res.status == "error":
            if not args.dry_run:
                _clear_stale_robots_best_effort(config, source_info.list_url)
            print(
                f"[ERROR] robots.txt 확인 실패 ({robots_res.robots_url}): {robots_res.reason}",
                file=sys.stderr,
            )
            return 2

        if robots_res.status in ("disallowed", "forbidden"):
            print(
                f"[BLOCKED] robots.txt가 {source_info.list_url} 수집을 허용하지 않습니다 "
                f"(status={robots_res.status}, http={robots_res.http_status}).",
                file=sys.stderr,
            )
            if not args.dry_run:
                with psycopg.connect(config.dsn()) as conn:
                    upsert_source(conn, source_info, robots_checked_at, robots_allowed)
                    conn.commit()
            return 3

        if robots_res.status == "missing_404":
            if not args.dry_run:
                _clear_stale_robots_best_effort(config, source_info.list_url)
            print(
                f"[BLOCKED] {robots_res.robots_url} 응답이 404입니다. "
                "robots.txt 허용을 확인할 수 없어 수집을 중단합니다.",
                file=sys.stderr,
            )
            return 3

        if args.dry_run:
            found_count, fetched = _select_candidates(active_client, active_adapter, args)
            output = {
                "source": {
                    "source_key": source_info.source_key or args.source,
                    "organization_name": source_info.organization_name,
                    "board_name": source_info.board_name,
                    "list_url": source_info.list_url,
                    "terms_status": terms_status,
                    "robots_status": robots_res.status,
                    "robots_checked_at": robots_checked_at.isoformat() if robots_checked_at else None,
                    "robots_allowed": robots_allowed,
                },
                "found_count": found_count,
                "notices": [
                    {
                        "original_no": cand.original_no,
                        "compare_key": cand.compare_key,
                        "title": cand.title,
                        "posted_raw": cand.posted_raw,
                        "posted_date": cand.posted_date.isoformat() if cand.posted_date else None,
                        "posted_time": cand.posted_time.isoformat() if cand.posted_time else None,
                        "detail_url": cand.detail_url,
                        "body_text_length": len(cand.body_text),
                        "content_hash": cand.content_hash,
                        "attachments": [
                            {
                                "kind": a.kind,
                                "position": a.position,
                                "original_name": a.original_name,
                                "file_ext": a.file_ext,
                                "source_url": a.source_url,
                            }
                            for a in cand.attachments
                        ],
                    }
                    if cand is not None
                    else {"original_no": item.original_no, "error": err}
                    for item, cand, err in fetched
                ],
            }
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0

        with psycopg.connect(config.dsn()) as conn:
            source_id = upsert_source(conn, source_info, robots_checked_at, robots_allowed)
            crawl_run_id = create_crawl_run(conn, source_id)
            conn.commit()

            summary = RunSummary(
                source_id=source_id,
                crawl_run_id=crawl_run_id,
                status="running",
                found_count=None,
            )

            try:
                try:
                    found_count, fetched = _select_candidates(active_client, active_adapter, args)
                    summary.found_count = found_count
                except ListParseError as exc:
                    record_failure(
                        conn,
                        source_id=source_id,
                        crawl_run_id=crawl_run_id,
                        stage="connect",
                        target_title=source_info.board_name,
                        target_url=source_info.list_url,
                        reason=f"List parse error: {exc}",
                    )
                    finish_crawl_run(
                        conn,
                        crawl_run_id,
                        status="failed",
                        found_count=None,
                        new_count=0,
                        changed_count=0,
                        failed_count=1,
                    )
                    conn.commit()
                    print(f"[ERROR] 목록 구조 파싱 실패: {exc}", file=sys.stderr)
                    return 1
                except Exception as exc:
                    record_failure(
                        conn,
                        source_id=source_id,
                        crawl_run_id=crawl_run_id,
                        stage="connect",
                        target_title=source_info.board_name,
                        target_url=source_info.list_url,
                        reason=str(exc),
                    )
                    finish_crawl_run(
                        conn,
                        crawl_run_id,
                        status="failed",
                        found_count=None,
                        new_count=0,
                        changed_count=0,
                        failed_count=1,
                    )
                    conn.commit()
                    print(f"[ERROR] 목록 접속 실패: {exc}", file=sys.stderr)
                    return 1

                detail_attempted = len(fetched)
                detail_succeeded = 0
                analysis_versions = []

                for item, candidate, fetch_err in fetched:
                    if fetch_err is not None or candidate is None:
                        summary.failed_count += 1
                        record_failure(
                            conn,
                            source_id=source_id,
                            crawl_run_id=crawl_run_id,
                            stage="fetch_body",
                            target_title=item.title,
                            target_url=item.detail_url,
                            reason=fetch_err or "Unknown detail fetch error",
                        )
                        conn.commit()
                        continue

                    detail_succeeded += 1
                    save_res = save_notice_with_version(
                        conn,
                        source_id=source_id,
                        crawl_run_id=crawl_run_id,
                        candidate=candidate,
                    )
                    conn.commit()
                    version_id = save_res.notice_version_id

                    if save_res.outcome == "new":
                        summary.new_count += 1
                    elif save_res.outcome == "changed":
                        summary.changed_count += 1
                    else:
                        summary.unchanged_count += 1

                    if args.no_download:
                        continue

                    if save_res.outcome in ("new", "changed"):
                        for att_task in save_res.attachments:
                            if att_task.download_attempts >= config.max_attachment_attempts:
                                continue
                            if not att_task.candidate.source_url:
                                continue
                            try:
                                blob = active_client.download_bytes(
                                    att_task.candidate.source_url,
                                    referer=candidate.detail_url,
                                )
                                validate_downloaded_attachment(att_task.candidate, blob)
                                file_hash = sha256_bytes(blob)
                                existing_key = find_existing_storage_key(conn, file_hash)
                                storage_key, local_path = persist_attachment_blob(
                                    config.storage_dir,
                                    file_hash,
                                    att_task.candidate.file_ext,
                                    blob,
                                    existing_storage_key=existing_key,
                                )
                                mark_attachment_downloaded(
                                    conn,
                                    attachment_id=att_task.attachment_id,
                                    storage_key=storage_key,
                                    file_hash=file_hash,
                                    size_bytes=len(blob),
                                    downloaded_at=conn.execute("SELECT clock_timestamp()").fetchone()[0],
                                )
                                conn.commit()
                                summary.attachments_downloaded += 1
                            except psycopg.Error:
                                raise
                            except Exception as exc:
                                conn.rollback()
                                mark_attachment_failed(conn, attachment_id=att_task.attachment_id)
                                record_failure(
                                    conn,
                                    source_id=source_id,
                                    crawl_run_id=crawl_run_id,
                                    stage="download_file",
                                    notice_id=save_res.notice_id,
                                    notice_attachment_id=att_task.attachment_id,
                                    target_title=att_task.candidate.original_name or candidate.title,
                                    target_url=att_task.candidate.source_url,
                                    reason=str(exc),
                                )
                                conn.commit()
                                summary.attachments_download_failed += 1
                                summary.failed_count += 1
                                continue

                            if (
                                not args.no_extract_pdf
                                and att_task.is_extractable
                            ):
                                _extract_attachment_text(
                                    config,
                                    conn,
                                    source_id=source_id,
                                    crawl_run_id=crawl_run_id,
                                    notice_id=save_res.notice_id,
                                    notice_title=candidate.title,
                                    att_task=att_task,
                                    local_path=local_path,
                                    summary=summary,
                                )
                    else:
                        # Unchanged notice metadata:
                        # 1) Retry pending/failed attachments in-place (never creates a new version).
                        # 2) Re-check already-downloaded attachments for binary content changes:
                        #    - download error -> keep v1 & previous file intact, never create new version
                        #    - same hash -> verify/heal local file via persist_attachment_blob
                        #    - different hash -> preserve v1 & old file, create ONE new version v(n+1)
                        updated_blobs: dict[int, DownloadedBlobInfo] = {}
                        refreshed_tasks: list[StoredAttachmentTask] = []

                        for att_task in save_res.attachments:
                            if not att_task.candidate.source_url:
                                refreshed_tasks.append(att_task)
                                continue

                            if att_task.download_status != "downloaded":
                                retry_exhausted = (
                                    args.retry_exhausted_downloads
                                    and att_task.candidate.kind == "file"
                                    and att_task.download_status == "failed"
                                )
                                if att_task.download_attempts >= config.max_attachment_attempts and not retry_exhausted:
                                    refreshed_tasks.append(att_task)
                                    continue
                                try:
                                    blob = active_client.download_bytes(
                                        att_task.candidate.source_url,
                                        referer=candidate.detail_url,
                                    )
                                    validate_downloaded_attachment(att_task.candidate, blob)
                                    file_hash = sha256_bytes(blob)
                                    existing_key = find_existing_storage_key(conn, file_hash)
                                    storage_key, local_path = persist_attachment_blob(
                                        config.storage_dir,
                                        file_hash,
                                        att_task.candidate.file_ext,
                                        blob,
                                        existing_storage_key=existing_key,
                                    )
                                    dl_time = conn.execute("SELECT clock_timestamp()").fetchone()[0]
                                    mark_attachment_downloaded(
                                        conn,
                                        attachment_id=att_task.attachment_id,
                                        storage_key=storage_key,
                                        file_hash=file_hash,
                                        size_bytes=len(blob),
                                        downloaded_at=dl_time,
                                    )
                                    conn.commit()
                                    summary.attachments_downloaded += 1
                                except psycopg.Error:
                                    raise
                                except Exception as exc:
                                    conn.rollback()
                                    mark_attachment_failed(conn, attachment_id=att_task.attachment_id)
                                    record_failure(
                                        conn,
                                        source_id=source_id,
                                        crawl_run_id=crawl_run_id,
                                        stage="download_file",
                                        notice_id=save_res.notice_id,
                                        notice_attachment_id=att_task.attachment_id,
                                        target_title=att_task.candidate.original_name or candidate.title,
                                        target_url=att_task.candidate.source_url,
                                        reason=str(exc),
                                    )
                                    conn.commit()
                                    summary.attachments_download_failed += 1
                                    summary.failed_count += 1
                                    refreshed_tasks.append(att_task)
                                    continue

                                updated_task = StoredAttachmentTask(
                                    attachment_id=att_task.attachment_id,
                                    candidate=att_task.candidate,
                                    download_status="downloaded",
                                    download_attempts=att_task.download_attempts + 1,
                                    storage_key=storage_key,
                                    file_hash=file_hash,
                                    size_bytes=len(blob),
                                    downloaded_at=dl_time,
                                    extracted_text=None,
                                    text_extracted_at=None,
                                )
                                extracted_pair = None
                                if (
                                    not args.no_extract_pdf
                                    and att_task.is_extractable
                                ):
                                    extracted_pair = _extract_attachment_text(
                                        config,
                                        conn,
                                        source_id=source_id,
                                        crawl_run_id=crawl_run_id,
                                        notice_id=save_res.notice_id,
                                        notice_title=candidate.title,
                                        att_task=updated_task,
                                        local_path=local_path,
                                        summary=summary,
                                    )
                                if extracted_pair is not None:
                                    updated_task = StoredAttachmentTask(
                                        attachment_id=updated_task.attachment_id,
                                        candidate=updated_task.candidate,
                                        download_status=updated_task.download_status,
                                        download_attempts=updated_task.download_attempts,
                                        storage_key=updated_task.storage_key,
                                        file_hash=updated_task.file_hash,
                                        size_bytes=updated_task.size_bytes,
                                        downloaded_at=updated_task.downloaded_at,
                                        extracted_text=extracted_pair[0],
                                        text_extracted_at=extracted_pair[1],
                                    )
                                refreshed_tasks.append(updated_task)
                                continue

                            # Already downloaded attachment: compare downloaded binary hash
                            same_hash_local_path = None
                            try:
                                blob = active_client.download_bytes(
                                    att_task.candidate.source_url,
                                    referer=candidate.detail_url,
                                )
                                validate_downloaded_attachment(att_task.candidate, blob)
                                new_hash = sha256_bytes(blob)
                                if new_hash == att_task.file_hash:
                                    # Verify on-disk integrity & heal partial/corrupted files atomically
                                    _, same_hash_local_path = persist_attachment_blob(
                                        config.storage_dir,
                                        new_hash,
                                        att_task.candidate.file_ext,
                                        blob,
                                        existing_storage_key=att_task.storage_key,
                                    )
                                else:
                                    existing_key = find_existing_storage_key(conn, new_hash)
                                    new_key, new_path = persist_attachment_blob(
                                        config.storage_dir,
                                        new_hash,
                                        att_task.candidate.file_ext,
                                        blob,
                                        existing_storage_key=existing_key,
                                    )
                                    updated_blobs[att_task.attachment_id] = DownloadedBlobInfo(
                                        storage_key=new_key,
                                        local_path=new_path,
                                        file_hash=new_hash,
                                        size_bytes=len(blob),
                                        downloaded_at=conn.execute("SELECT clock_timestamp()").fetchone()[0],
                                    )
                                    summary.attachments_downloaded += 1
                                    refreshed_tasks.append(att_task)
                            except psycopg.Error:
                                raise
                            except Exception as exc:
                                conn.rollback()
                                record_failure(
                                    conn,
                                    source_id=source_id,
                                    crawl_run_id=crawl_run_id,
                                    stage="download_file",
                                    notice_id=save_res.notice_id,
                                    notice_attachment_id=att_task.attachment_id,
                                    target_title=att_task.candidate.original_name or candidate.title,
                                    target_url=att_task.candidate.source_url,
                                    reason=str(exc),
                                )
                                conn.commit()
                                summary.attachments_download_failed += 1
                                summary.failed_count += 1
                                refreshed_tasks.append(att_task)
                                continue

                            if same_hash_local_path is not None:
                                # Separate extraction retry outside download try/except:
                                # never changes download_status/download_attempts or creates a new version.
                                refreshed_att = att_task
                                if not args.no_extract_pdf and att_task.can_retry_extraction(
                                    config.max_extract_attempts
                                ):
                                    summary.record_extraction(att_task.candidate.file_ext, "retried")
                                    extracted_pair = _extract_attachment_text(
                                        config,
                                        conn,
                                        source_id=source_id,
                                        crawl_run_id=crawl_run_id,
                                        notice_id=save_res.notice_id,
                                        notice_title=candidate.title,
                                        att_task=att_task,
                                        local_path=same_hash_local_path,
                                        summary=summary,
                                    )
                                    if extracted_pair is not None:
                                        refreshed_att = StoredAttachmentTask(
                                            attachment_id=att_task.attachment_id,
                                            candidate=att_task.candidate,
                                            download_status=att_task.download_status,
                                            download_attempts=att_task.download_attempts,
                                            storage_key=att_task.storage_key,
                                            file_hash=att_task.file_hash,
                                            size_bytes=att_task.size_bytes,
                                            downloaded_at=att_task.downloaded_at,
                                            extracted_text=extracted_pair[0],
                                            text_extracted_at=extracted_pair[1],
                                            extract_failures_count=att_task.extract_failures_count,
                                        )
                                    else:
                                        refreshed_att = StoredAttachmentTask(
                                            attachment_id=att_task.attachment_id,
                                            candidate=att_task.candidate,
                                            download_status=att_task.download_status,
                                            download_attempts=att_task.download_attempts,
                                            storage_key=att_task.storage_key,
                                            file_hash=att_task.file_hash,
                                            size_bytes=att_task.size_bytes,
                                            downloaded_at=att_task.downloaded_at,
                                            extracted_text=None,
                                            text_extracted_at=None,
                                            extract_failures_count=att_task.extract_failures_count + 1,
                                        )
                                elif (
                                    not args.no_extract_pdf
                                    and att_task.is_extractable
                                    and att_task.extracted_text is None
                                    and att_task.extract_failures_count >= config.max_extract_attempts
                                ):
                                    summary.record_extraction(att_task.candidate.file_ext, "skipped_max_attempts")
                                refreshed_tasks.append(refreshed_att)

                        if updated_blobs:
                            new_ver_res, changed_targets = create_version_for_attachment_changes(
                                conn,
                                notice_id=save_res.notice_id,
                                crawl_run_id=crawl_run_id,
                                candidate=candidate,
                                previous_tasks=refreshed_tasks,
                                updated_blobs=updated_blobs,
                            )
                            conn.commit()
                            version_id = new_ver_res.notice_version_id
                            summary.unchanged_count = max(0, summary.unchanged_count - 1)
                            summary.changed_count += 1
                            if not args.no_extract_pdf:
                                for new_att_task, blob_info in changed_targets:
                                    if new_att_task.is_extractable:
                                        _extract_attachment_text(
                                            config,
                                            conn,
                                            source_id=source_id,
                                            crawl_run_id=crawl_run_id,
                                            notice_id=new_ver_res.notice_id,
                                            notice_title=candidate.title,
                                            att_task=new_att_task,
                                            local_path=blob_info.local_path,
                                            summary=summary,
                                        )

                    if args.analysis_api:
                        analysis_versions.append(version_id)

                # Distinguish total detail fetch failure from partial/normal completion
                if detail_attempted > 0 and detail_succeeded == 0:
                    summary.status = "failed"
                    finish_crawl_run(
                        conn,
                        crawl_run_id,
                        status="failed",
                        found_count=summary.found_count,
                        new_count=summary.new_count,
                        changed_count=summary.changed_count,
                        failed_count=summary.failed_count,
                    )
                    conn.commit()
                    print(
                        json.dumps(
                            {
                                "source_key": source_info.source_key or args.source,
                                "source_id": summary.source_id,
                                "crawl_run_id": summary.crawl_run_id,
                                "terms_status": terms_status,
                                "robots_status": robots_res.status,
                                "status": summary.status,
                                "found_count": summary.found_count,
                                "new_count": summary.new_count,
                                "changed_count": summary.changed_count,
                                "unchanged_count": summary.unchanged_count,
                                "failed_count": summary.failed_count,
                                "attachments_downloaded": summary.attachments_downloaded,
                                "attachments_download_failed": summary.attachments_download_failed,
                                "pdf_text_extracted": summary.pdf_text_extracted,
                                "pdf_text_failed": summary.pdf_text_failed,
                                "pdf_text_retried": summary.pdf_text_retried,
                                "pdf_text_skipped_max_attempts": summary.pdf_text_skipped_max_attempts,
                                "document_text": summary.document_text,
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                    return 1

                summary.status = "completed"
                finish_crawl_run(
                    conn,
                    crawl_run_id,
                    status="completed",
                    found_count=summary.found_count,
                    new_count=summary.new_count,
                    changed_count=summary.changed_count,
                    failed_count=summary.failed_count,
                )
                conn.commit()

                analysis_requests = [
                    request_notice_analysis(conn, config, args.analysis_api, version_id)
                    for version_id in dict.fromkeys(analysis_versions)
                ]

                print(
                    json.dumps(
                        {
                            "source_key": source_info.source_key or args.source,
                            "source_id": summary.source_id,
                            "crawl_run_id": summary.crawl_run_id,
                            "terms_status": terms_status,
                            "robots_status": robots_res.status,
                            "status": summary.status,
                            "found_count": summary.found_count,
                            "new_count": summary.new_count,
                            "changed_count": summary.changed_count,
                            "unchanged_count": summary.unchanged_count,
                            "failed_count": summary.failed_count,
                            "attachments_downloaded": summary.attachments_downloaded,
                            "attachments_download_failed": summary.attachments_download_failed,
                            "pdf_text_extracted": summary.pdf_text_extracted,
                            "pdf_text_failed": summary.pdf_text_failed,
                            "pdf_text_retried": summary.pdf_text_retried,
                            "pdf_text_skipped_max_attempts": summary.pdf_text_skipped_max_attempts,
                            "document_text": summary.document_text,
                            **({"analysis_requests": analysis_requests} if args.analysis_api else {}),
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 1 if any(request["status"] == "failed" for request in analysis_requests) else 0
            except Exception as exc:
                _finalize_failed_run(config, conn, summary)
                print(f"[ERROR] 수집 실행 중 예외 발생 (crawl_run_id={crawl_run_id}): {exc}", file=sys.stderr)
                return 1
    finally:
        if owns_client:
            active_client.close()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = CollectorConfig.from_env()
    return run_collection(config, args)


if __name__ == "__main__":
    raise SystemExit(main())
