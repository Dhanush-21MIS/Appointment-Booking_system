from __future__ import annotations

import os
import random
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, TypeVar

from app.errors import ServiceBusyError

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "booking.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

BUSY_TIMEOUT_MS = 5000
MAX_BUSY_RETRIES = 6

T = TypeVar("T")


def get_db_path() -> Path:
    override = os.getenv("BOOKING_DB_PATH")
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Create a SQLite connection configured for explicit transactions and concurrency.

    isolation_level=None puts sqlite3 in manual-transaction mode so write paths
    explicitly issue BEGIN IMMEDIATE / COMMIT / ROLLBACK without hidden implicit
    DEFERRED transactions that cause lock-upgrade deadlocks.
    """
    target = Path(db_path) if db_path else get_db_path()
    conn = sqlite3.connect(
        str(target),
        timeout=BUSY_TIMEOUT_MS / 1000.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Initialize WAL mode and idempotently apply schema.sql."""
    target = Path(db_path) if db_path else get_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(target)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(schema_sql)
        # Ensure foreign_keys remains enabled after executescript
        conn.execute("PRAGMA foreign_keys = ON;")
    finally:
        conn.close()


@contextmanager
def read_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Read-only connection scope (WAL allows readers to run concurrently with writers)."""
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def _is_busy_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Execute a block inside BEGIN IMMEDIATE ... COMMIT / ROLLBACK.

    Acquiring the RESERVED write lock at transaction start prevents the classic
    SQLite DEFERRED read-then-write lock-upgrade deadlock where two concurrent
    writers both fail immediately with SQLITE_BUSY.
    """
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        conn.execute("COMMIT;")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise


def run_write_transaction(
    fn: Callable[[sqlite3.Connection], T],
    *,
    db_path: Path | None = None,
    max_retries: int = MAX_BUSY_RETRIES,
) -> T:
    """Run a transactional write unit with bounded jittered retry on SQLITE_BUSY."""
    conn = connect(db_path)
    try:
        for attempt in range(max_retries + 1):
            try:
                with immediate_transaction(conn):
                    return fn(conn)
            except sqlite3.OperationalError as exc:
                if _is_busy_error(exc) and attempt < max_retries:
                    delay = min(0.02 * (2**attempt), 0.3) + random.uniform(0.0, 0.02)
                    time.sleep(delay)
                    continue
                if _is_busy_error(exc):
                    raise ServiceBusyError(
                        "Database is currently busy handling concurrent bookings. Please retry."
                    ) from exc
                raise
        raise ServiceBusyError("Could not acquire database write lock.")
    finally:
        conn.close()