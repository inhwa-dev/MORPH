from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg

from morph_collector.document_extractor import EXTRACTABLE_EXTENSIONS
from morph_collector.hash_util import sha256_file
from morph_collector.models import AttachmentCandidate, NoticeCandidate, SourceInfo


@dataclass(frozen=True)
class StoredAttachmentTask:
    attachment_id: int
    candidate: AttachmentCandidate
    download_status: str
    download_attempts: int
    storage_key: str | None
    file_hash: str | None
    size_bytes: int | None
    downloaded_at: datetime | None
    extracted_text: str | None
    text_extracted_at: datetime | None
    extract_failures_count: int = 0

    @property
    def is_extractable(self) -> bool:
        return self.candidate.kind == "file" and self.candidate.file_ext in EXTRACTABLE_EXTENSIONS

    @property
    def extract_status(self) -> str:
        """Separate text extraction status derived without modifying V2 schema."""
        if not self.is_extractable:
            return "not_applicable"
        if self.extracted_text is not None and self.text_extracted_at is not None:
            return "extracted"
        if self.extract_failures_count > 0:
            return "failed"
        return "pending"

    @property
    def extract_attempts(self) -> int:
        if not self.is_extractable:
            return 0
        return self.extract_failures_count + (1 if self.extract_status == "extracted" else 0)

    def can_retry_extraction(self, max_extract_attempts: int) -> bool:
        return (
            self.download_status == "downloaded"
            and self.is_extractable
            and self.extract_status in ("pending", "failed")
            and self.extract_failures_count < max_extract_attempts
        )


@dataclass(frozen=True)
class PendingExtractionTask:
    source_id: int
    notice_id: int
    notice_version_id: int
    version_no: int
    notice_title: str
    attachment: StoredAttachmentTask


@dataclass(frozen=True)
class DownloadedBlobInfo:
    storage_key: str
    local_path: Path
    file_hash: str
    size_bytes: int
    downloaded_at: datetime


@dataclass(frozen=True)
class SaveNoticeResult:
    notice_id: int
    notice_version_id: int
    version_no: int
    outcome: str  # 'new', 'changed', 'unchanged'
    attachments: list[StoredAttachmentTask]


def get_source_active_status(conn: psycopg.Connection, list_url: str) -> tuple[int, bool] | None:
    """Return (source_id, is_active) if a source row already exists, else None."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, is_active FROM sources WHERE list_url = %s", (list_url,))
        row = cur.fetchone()
        if row is None:
            return None
        return int(row[0]), bool(row[1])


def clear_source_robots_status(conn: psycopg.Connection, list_url: str) -> bool:
    """Clear stale robots_checked_at/robots_allowed on an existing source row."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE sources
            SET robots_checked_at = NULL,
                robots_allowed = NULL
            WHERE list_url = %s
            """,
            (list_url,),
        )
        return cur.rowcount > 0


def upsert_source(
    conn: psycopg.Connection,
    source: SourceInfo,
    robots_checked_at: datetime | None,
    robots_allowed: bool | None,
) -> int:
    if (robots_checked_at is None) != (robots_allowed is None):
        raise ValueError("robots_checked_at and robots_allowed must both be set or both be None")

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO sources (
                organization_name, board_name, list_url, is_active,
                robots_checked_at, robots_allowed
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (list_url) DO UPDATE
            SET organization_name = EXCLUDED.organization_name,
                board_name = EXCLUDED.board_name,
                robots_checked_at = EXCLUDED.robots_checked_at,
                robots_allowed = EXCLUDED.robots_allowed
            RETURNING id
            """,
            (
                source.organization_name,
                source.board_name,
                source.list_url,
                source.default_active,
                robots_checked_at,
                robots_allowed,
            ),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])


def create_crawl_run(conn: psycopg.Connection, source_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO crawl_runs (source_id, status)
            VALUES (%s, 'running')
            RETURNING id
            """,
            (source_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])


def finish_crawl_run(
    conn: psycopg.Connection,
    crawl_run_id: int,
    *,
    status: str,
    found_count: int | None,
    new_count: int,
    changed_count: int,
    failed_count: int,
) -> None:
    if status not in ("completed", "failed"):
        raise ValueError(f"Invalid finish status: {status}")
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE crawl_runs
            SET status = %s,
                finished_at = now(),
                found_count = %s,
                new_count = %s,
                changed_count = %s,
                failed_count = %s
            WHERE id = %s
            """,
            (status, found_count, new_count, changed_count, failed_count, crawl_run_id),
        )


def record_failure(
    conn: psycopg.Connection,
    *,
    source_id: int,
    crawl_run_id: int | None,
    stage: str,
    reason: str,
    notice_id: int | None = None,
    notice_attachment_id: int | None = None,
    target_title: str | None = None,
    target_url: str | None = None,
) -> int:
    if stage not in ("connect", "fetch_body", "download_file", "extract_text"):
        raise ValueError(f"Invalid failure stage: {stage}")
    if stage != "connect" and not target_title and not target_url:
        target_title = "(unknown target)"
    if notice_attachment_id is not None and stage not in ("download_file", "extract_text"):
        raise ValueError("notice_attachment_id is only allowed for download_file or extract_text")

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO crawl_failures (
                source_id, crawl_run_id, stage,
                notice_id, notice_attachment_id,
                target_title, target_url, reason
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                source_id,
                crawl_run_id,
                stage,
                notice_id,
                notice_attachment_id,
                target_title,
                target_url,
                reason[:2000],
            ),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])


def _find_existing_notice_id(
    conn: psycopg.Connection,
    source_id: int,
    original_no: str | None,
    compare_key: str | None,
) -> int | None:
    with conn.cursor() as cur:
        if original_no is not None:
            cur.execute(
                "SELECT id FROM notices WHERE source_id = %s AND original_no = %s",
                (source_id, original_no),
            )
            row = cur.fetchone()
            if row:
                return int(row[0])
        if compare_key is not None:
            cur.execute(
                "SELECT id FROM notices WHERE source_id = %s AND compare_key = %s",
                (source_id, compare_key),
            )
            row = cur.fetchone()
            if row:
                return int(row[0])
    return None


def _insert_attachments(
    conn: psycopg.Connection,
    notice_version_id: int,
    attachments: list[AttachmentCandidate],
) -> list[StoredAttachmentTask]:
    tasks: list[StoredAttachmentTask] = []
    with conn.cursor() as cur:
        for att in attachments:
            cur.execute(
                """
                INSERT INTO notice_attachments (
                    notice_version_id, kind, position,
                    original_name, file_ext, source_url,
                    download_status, download_attempts
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'pending', 0)
                RETURNING id
                """,
                (
                    notice_version_id,
                    att.kind,
                    att.position,
                    att.original_name,
                    att.file_ext,
                    att.source_url,
                ),
            )
            row = cur.fetchone()
            assert row is not None
            tasks.append(
                StoredAttachmentTask(
                    attachment_id=int(row[0]),
                    candidate=att,
                    download_status="pending",
                    download_attempts=0,
                    storage_key=None,
                    file_hash=None,
                    size_bytes=None,
                    downloaded_at=None,
                    extracted_text=None,
                    text_extracted_at=None,
                )
            )
    return tasks


def _load_existing_attachments(
    conn: psycopg.Connection,
    notice_version_id: int,
) -> list[StoredAttachmentTask]:
    tasks: list[StoredAttachmentTask] = []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT na.id, na.kind, na.position, na.original_name, na.file_ext, na.source_url,
                   na.download_status, na.download_attempts, na.storage_key, na.file_hash,
                   na.size_bytes, na.downloaded_at, na.extracted_text, na.text_extracted_at,
                   COALESCE(
                       (
                           SELECT count(*)
                           FROM crawl_failures cf
                           WHERE cf.notice_attachment_id = na.id
                             AND cf.stage = 'extract_text'
                       ),
                       0
                   ) AS extract_failures_count
            FROM notice_attachments na
            WHERE na.notice_version_id = %s
            ORDER BY na.kind ASC, na.position ASC NULLS LAST, na.id ASC
            """,
            (notice_version_id,),
        )
        for row in cur.fetchall():
            tasks.append(
                StoredAttachmentTask(
                    attachment_id=int(row[0]),
                    candidate=AttachmentCandidate(
                        kind=row[1],
                        position=row[2],
                        original_name=row[3],
                        file_ext=row[4],
                        source_url=row[5] or "",
                    ),
                    download_status=row[6],
                    download_attempts=int(row[7]),
                    storage_key=row[8],
                    file_hash=row[9],
                    size_bytes=int(row[10]) if row[10] is not None else None,
                    downloaded_at=row[11],
                    extracted_text=row[12],
                    text_extracted_at=row[13],
                    extract_failures_count=int(row[14]),
                )
            )
    return tasks


def load_pending_extractions(
    conn: psycopg.Connection,
    *,
    source_id: int | None = None,
    max_extract_attempts: int | None = None,
    limit: int = 50,
) -> list[PendingExtractionTask]:
    """Load already-downloaded supported attachments that still lack extracted_text.

    When max_extract_attempts is provided, eligible attachments (below max_extract_attempts)
    are ordered ahead of already-exhausted ones so exhausted scanned PDFs cannot starve retries.
    """
    tasks: list[PendingExtractionTask] = []
    where_clause = """
        WHERE na.download_status = 'downloaded'
          AND na.kind = 'file'
          AND na.file_ext = ANY(%s)
          AND na.extracted_text IS NULL
          AND na.storage_key IS NOT NULL
          AND na.file_hash IS NOT NULL
    """
    params: list[object] = [list(EXTRACTABLE_EXTENSIONS)]
    if source_id is not None:
        where_clause += "  AND n.source_id = %s\n"
        params.append(source_id)

    if max_extract_attempts is not None:
        order_clause = "ORDER BY (CASE WHEN extract_failures_count < %s THEN 0 ELSE 1 END) ASC, collected_at DESC, att_id ASC"
        params.append(max_extract_attempts)
    else:
        order_clause = "ORDER BY collected_at DESC, att_id ASC"
    params.append(max(1, limit))

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT source_id, notice_id, notice_version_id, version_no, title,
                   att_id, kind, position, original_name, file_ext, source_url,
                   download_status, download_attempts, storage_key, file_hash,
                   size_bytes, downloaded_at, extracted_text, text_extracted_at,
                   extract_failures_count
            FROM (
                SELECT n.source_id AS source_id,
                       n.id AS notice_id,
                       nv.id AS notice_version_id,
                       nv.version_no AS version_no,
                       nv.title AS title,
                       nv.collected_at AS collected_at,
                       na.id AS att_id,
                       na.kind AS kind,
                       na.position AS position,
                       na.original_name AS original_name,
                       na.file_ext AS file_ext,
                       na.source_url AS source_url,
                       na.download_status AS download_status,
                       na.download_attempts AS download_attempts,
                       na.storage_key AS storage_key,
                       na.file_hash AS file_hash,
                       na.size_bytes AS size_bytes,
                       na.downloaded_at AS downloaded_at,
                       na.extracted_text AS extracted_text,
                       na.text_extracted_at AS text_extracted_at,
                       COALESCE(
                           (
                               SELECT count(*)
                               FROM crawl_failures cf
                               WHERE cf.notice_attachment_id = na.id
                                 AND cf.stage = 'extract_text'
                           ),
                           0
                       ) AS extract_failures_count
                FROM notice_attachments na
                JOIN notice_versions nv ON nv.id = na.notice_version_id
                JOIN notices n ON n.id = nv.notice_id
                {where_clause}
            ) sub
            {order_clause}
            LIMIT %s
            """,
            tuple(params),
        )
        for row in cur.fetchall():
            att_task = StoredAttachmentTask(
                attachment_id=int(row[5]),
                candidate=AttachmentCandidate(
                    kind=row[6],
                    position=row[7],
                    original_name=row[8],
                    file_ext=row[9],
                    source_url=row[10] or "",
                ),
                download_status=row[11],
                download_attempts=int(row[12]),
                storage_key=row[13],
                file_hash=row[14],
                size_bytes=int(row[15]) if row[15] is not None else None,
                downloaded_at=row[16],
                extracted_text=row[17],
                text_extracted_at=row[18],
                extract_failures_count=int(row[19]),
            )
            tasks.append(
                PendingExtractionTask(
                    source_id=int(row[0]),
                    notice_id=int(row[1]),
                    notice_version_id=int(row[2]),
                    version_no=int(row[3]),
                    notice_title=row[4],
                    attachment=att_task,
                )
            )
    return tasks


def save_notice_with_version(
    conn: psycopg.Connection,
    *,
    source_id: int,
    crawl_run_id: int,
    candidate: NoticeCandidate,
) -> SaveNoticeResult:
    """Save notice + version with duplicate prevention and V2 version increments."""
    existing_notice_id = _find_existing_notice_id(
        conn, source_id, candidate.original_no, candidate.compare_key
    )

    if existing_notice_id is None:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO notices (source_id, original_no, compare_key, detail_url)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (source_id, candidate.original_no, candidate.compare_key, candidate.detail_url),
            )
            notice_id = int(cur.fetchone()[0])

            cur.execute(
                """
                INSERT INTO notice_versions (
                    notice_id, version_no, title, body_html, body_text,
                    posted_raw, posted_date, posted_time, content_hash, crawl_run_id
                )
                VALUES (%s, 1, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    notice_id,
                    candidate.title,
                    candidate.body_html,
                    candidate.body_text,
                    candidate.posted_raw,
                    candidate.posted_date,
                    candidate.posted_time,
                    candidate.content_hash,
                    crawl_run_id,
                ),
            )
            version_id = int(cur.fetchone()[0])

        tasks = _insert_attachments(conn, version_id, candidate.attachments)
        return SaveNoticeResult(
            notice_id=notice_id,
            notice_version_id=version_id,
            version_no=1,
            outcome="new",
            attachments=tasks,
        )

    # Existing notice: always update last_seen_at and detail_url
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE notices
            SET last_seen_at = now(),
                detail_url = %s,
                original_no = COALESCE(original_no, %s),
                compare_key = COALESCE(compare_key, %s)
            WHERE id = %s
            """,
            (candidate.detail_url, candidate.original_no, candidate.compare_key, existing_notice_id),
        )
        cur.execute(
            """
            SELECT id, version_no, content_hash
            FROM notice_versions
            WHERE notice_id = %s
            ORDER BY version_no DESC
            LIMIT 1
            """,
            (existing_notice_id,),
        )
        latest = cur.fetchone()

    if latest is not None and latest[2] == candidate.content_hash:
        latest_version_id = int(latest[0])
        latest_version_no = int(latest[1])
        tasks = _load_existing_attachments(conn, latest_version_id)
        return SaveNoticeResult(
            notice_id=existing_notice_id,
            notice_version_id=latest_version_id,
            version_no=latest_version_no,
            outcome="unchanged",
            attachments=tasks,
        )

    next_version_no = (int(latest[1]) + 1) if latest is not None else 1
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO notice_versions (
                notice_id, version_no, title, body_html, body_text,
                posted_raw, posted_date, posted_time, content_hash, crawl_run_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                existing_notice_id,
                next_version_no,
                candidate.title,
                candidate.body_html,
                candidate.body_text,
                candidate.posted_raw,
                candidate.posted_date,
                candidate.posted_time,
                candidate.content_hash,
                crawl_run_id,
            ),
        )
        new_version_id = int(cur.fetchone()[0])

    tasks = _insert_attachments(conn, new_version_id, candidate.attachments)
    return SaveNoticeResult(
        notice_id=existing_notice_id,
        notice_version_id=new_version_id,
        version_no=next_version_no,
        outcome="changed",
        attachments=tasks,
    )


def create_version_for_attachment_changes(
    conn: psycopg.Connection,
    *,
    notice_id: int,
    crawl_run_id: int,
    candidate: NoticeCandidate,
    previous_tasks: list[StoredAttachmentTask],
    updated_blobs: dict[int, DownloadedBlobInfo],
) -> tuple[SaveNoticeResult, list[tuple[StoredAttachmentTask, DownloadedBlobInfo]]]:
    """Create a new notice_versions row when downloaded attachment binary content changed.

    Preserves the prior notice_versions row, its notice_attachments rows, and its on-disk files.
    Copies unchanged already-downloaded attachments onto the new version and inserts freshly
    downloaded rows for changed attachments.
    """
    if not updated_blobs:
        raise ValueError("updated_blobs must not be empty when creating an attachment-change version")

    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM notice_versions WHERE notice_id = %s",
            (notice_id,),
        )
        next_version_no = int(cur.fetchone()[0])

        cur.execute(
            """
            INSERT INTO notice_versions (
                notice_id, version_no, title, body_html, body_text,
                posted_raw, posted_date, posted_time, content_hash, crawl_run_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                notice_id,
                next_version_no,
                candidate.title,
                candidate.body_html,
                candidate.body_text,
                candidate.posted_raw,
                candidate.posted_date,
                candidate.posted_time,
                candidate.content_hash,
                crawl_run_id,
            ),
        )
        new_version_id = int(cur.fetchone()[0])

    new_tasks: list[StoredAttachmentTask] = []
    changed_pdf_targets: list[tuple[StoredAttachmentTask, DownloadedBlobInfo]] = []

    with conn.cursor() as cur:
        for prev in previous_tasks:
            att = prev.candidate
            if prev.attachment_id in updated_blobs:
                blob_info = updated_blobs[prev.attachment_id]
                cur.execute(
                    """
                    INSERT INTO notice_attachments (
                        notice_version_id, kind, position,
                        original_name, file_ext, source_url,
                        download_status, download_attempts,
                        storage_key, file_hash, size_bytes, downloaded_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'downloaded', 1, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        new_version_id,
                        att.kind,
                        att.position,
                        att.original_name,
                        att.file_ext,
                        att.source_url,
                        blob_info.storage_key,
                        blob_info.file_hash,
                        blob_info.size_bytes,
                        blob_info.downloaded_at,
                    ),
                )
                new_att_id = int(cur.fetchone()[0])
                task = StoredAttachmentTask(
                    attachment_id=new_att_id,
                    candidate=att,
                    download_status="downloaded",
                    download_attempts=1,
                    storage_key=blob_info.storage_key,
                    file_hash=blob_info.file_hash,
                    size_bytes=blob_info.size_bytes,
                    downloaded_at=blob_info.downloaded_at,
                    extracted_text=None,
                    text_extracted_at=None,
                )
                new_tasks.append(task)
                changed_pdf_targets.append((task, blob_info))
            elif (
                prev.download_status == "downloaded"
                and prev.storage_key is not None
                and prev.file_hash is not None
                and prev.size_bytes is not None
                and prev.downloaded_at is not None
            ):
                cur.execute(
                    """
                    INSERT INTO notice_attachments (
                        notice_version_id, kind, position,
                        original_name, file_ext, source_url,
                        download_status, download_attempts,
                        storage_key, file_hash, size_bytes, downloaded_at,
                        extracted_text, text_extracted_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'downloaded', 1, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        new_version_id,
                        att.kind,
                        att.position,
                        att.original_name,
                        att.file_ext,
                        att.source_url,
                        prev.storage_key,
                        prev.file_hash,
                        prev.size_bytes,
                        prev.downloaded_at,
                        prev.extracted_text,
                        prev.text_extracted_at,
                    ),
                )
                new_att_id = int(cur.fetchone()[0])
                new_tasks.append(
                    StoredAttachmentTask(
                        attachment_id=new_att_id,
                        candidate=att,
                        download_status="downloaded",
                        download_attempts=1,
                        storage_key=prev.storage_key,
                        file_hash=prev.file_hash,
                        size_bytes=prev.size_bytes,
                        downloaded_at=prev.downloaded_at,
                        extracted_text=prev.extracted_text,
                        text_extracted_at=prev.text_extracted_at,
                    )
                )
            else:
                cur.execute(
                    """
                    INSERT INTO notice_attachments (
                        notice_version_id, kind, position,
                        original_name, file_ext, source_url,
                        download_status, download_attempts
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'pending', 0)
                    RETURNING id
                    """,
                    (
                        new_version_id,
                        att.kind,
                        att.position,
                        att.original_name,
                        att.file_ext,
                        att.source_url,
                    ),
                )
                new_att_id = int(cur.fetchone()[0])
                new_tasks.append(
                    StoredAttachmentTask(
                        attachment_id=new_att_id,
                        candidate=att,
                        download_status="pending",
                        download_attempts=0,
                        storage_key=None,
                        file_hash=None,
                        size_bytes=None,
                        downloaded_at=None,
                        extracted_text=None,
                        text_extracted_at=None,
                    )
                )

    result = SaveNoticeResult(
        notice_id=notice_id,
        notice_version_id=new_version_id,
        version_no=next_version_no,
        outcome="changed",
        attachments=new_tasks,
    )
    return result, changed_pdf_targets


def find_existing_storage_key(conn: psycopg.Connection, file_hash: str) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT storage_key
            FROM notice_attachments
            WHERE file_hash = %s AND storage_key IS NOT NULL
            LIMIT 1
            """,
            (file_hash,),
        )
        row = cur.fetchone()
        return str(row[0]) if row else None


def persist_attachment_blob(
    storage_dir: Path,
    file_hash: str,
    file_ext: str | None,
    data: bytes,
    existing_storage_key: str | None = None,
) -> tuple[str, Path]:
    """Store binary content atomically via temp file and verify SHA-256 before reusing.

    If a file already exists at the destination path, its actual SHA-256 on disk is
    verified before reuse; partially written or corrupted files are atomically replaced.
    """
    if existing_storage_key:
        rel_key = existing_storage_key
    else:
        ext_suffix = f".{file_ext}" if file_ext else ".bin"
        rel_key = f"{file_hash[:2]}/{file_hash}{ext_suffix}"

    target_path = storage_dir / rel_key
    target_path.parent.mkdir(parents=True, exist_ok=True)

    if target_path.is_file():
        try:
            if sha256_file(target_path) == file_hash:
                return rel_key, target_path
        except OSError:
            pass

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target_path.parent,
            prefix=f".{file_hash[:12]}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_fh:
            tmp_path = Path(tmp_fh.name)
            tmp_fh.write(data)
            tmp_fh.flush()
            os.fsync(tmp_fh.fileno())
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    return rel_key, target_path


def mark_attachment_downloaded(
    conn: psycopg.Connection,
    *,
    attachment_id: int,
    storage_key: str,
    file_hash: str,
    size_bytes: int,
    downloaded_at: datetime,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE notice_attachments
            SET download_status = 'downloaded',
                download_attempts = download_attempts + 1,
                storage_key = %s,
                file_hash = %s,
                size_bytes = %s,
                downloaded_at = %s
            WHERE id = %s
            """,
            (storage_key, file_hash, size_bytes, downloaded_at, attachment_id),
        )


def mark_attachment_failed(conn: psycopg.Connection, *, attachment_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE notice_attachments
            SET download_status = 'failed',
                download_attempts = download_attempts + 1
            WHERE id = %s
            """,
            (attachment_id,),
        )


def save_attachment_extracted_text(
    conn: psycopg.Connection,
    *,
    attachment_id: int,
    extracted_text: str,
    extracted_at: datetime,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE notice_attachments
            SET extracted_text = %s,
                text_extracted_at = %s
            WHERE id = %s
            """,
            (extracted_text, extracted_at, attachment_id),
        )
