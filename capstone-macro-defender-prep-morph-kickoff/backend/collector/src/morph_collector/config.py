from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from psycopg.conninfo import make_conninfo


@dataclass(frozen=True)
class CollectorConfig:
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    storage_dir: Path
    user_agent: str
    connect_timeout_sec: float = 5.0
    read_timeout_sec: float = 15.0
    max_retries: int = 3
    request_delay_sec: float = 1.0
    max_attachment_attempts: int = 3
    max_extract_attempts: int = 3

    @classmethod
    def from_env(cls) -> "CollectorConfig":
        return cls(
            db_host=os.getenv("DB_HOST", "127.0.0.1"),
            db_port=int(os.getenv("DB_PORT", "5433")),
            db_name=os.getenv("DB_NAME", "morph"),
            db_user=os.getenv("DB_USER", "morph"),
            db_password=os.getenv("DB_PASSWORD", "morph-local-dev"),
            storage_dir=Path(os.getenv("COLLECTOR_STORAGE_DIR", "./data/attachments")),
            user_agent=os.getenv("COLLECTOR_USER_AGENT", "MORPH-Capstone-Collector/1.0"),
            connect_timeout_sec=float(os.getenv("COLLECTOR_CONNECT_TIMEOUT_SEC", "5.0")),
            read_timeout_sec=float(os.getenv("COLLECTOR_READ_TIMEOUT_SEC", "15.0")),
            max_retries=int(os.getenv("COLLECTOR_MAX_RETRIES", "3")),
            request_delay_sec=float(os.getenv("COLLECTOR_REQUEST_DELAY_SEC", "1.0")),
            max_attachment_attempts=int(os.getenv("COLLECTOR_MAX_ATTACHMENT_ATTEMPTS", "3")),
            max_extract_attempts=int(os.getenv("COLLECTOR_MAX_EXTRACT_ATTEMPTS", "3")),
        )

    def dsn(self) -> str:
        return make_conninfo(
            host=self.db_host,
            port=self.db_port,
            dbname=self.db_name,
            user=self.db_user,
            password=self.db_password,
        )
