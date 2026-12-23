from __future__ import annotations

import sqlite3
from typing import Any


# ---------------------------------------------------------------------------
# Users & Sessions
# ---------------------------------------------------------------------------

def get_user_by_email(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, name, email, phone, password_hash, created_at
        FROM users
        WHERE email = ?
        """,
        (email,),
    ).fetchone()


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, name, email, phone, created_at
        FROM users
        WHERE id = ?
        """,
        (user_id,),
    ).fetchone()


def insert_user(
    conn: sqlite3.Connection,
    *,
    name: str,
    email: str,
    phone: str,
    password_hash: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO users (name, email, phone, password_hash)
        VALUES (?, ?, ?, ?)
        """,
        (name, email, phone, password_hash),
    )
    return int(cursor.lastrowid)


def insert_session(
    conn: sqlite3.Connection,
    *,
    token_hash: str,
    user_id: int,
    expires_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO sessions (token_hash, user_id, expires_at)
        VALUES (?, ?, ?)
        """,
        (token_hash, user_id, expires_at),
    )


def get_session_user(
    conn: sqlite3.Connection,
    *,
    token_hash: str,
    now_iso: str,
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT u.id, u.name, u.email, u.phone, u.created_at
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ?
          AND s.expires_at > ?
        """,
        (token_hash, now_iso),
    ).fetchone()


def delete_session(conn: sqlite3.Connection, token_hash: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_expired_sessions(conn: sqlite3.Connection, now_iso: str) -> None:
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso,))


# ---------------------------------------------------------------------------
# Doctors & Availability
# ---------------------------------------------------------------------------

def get_filter_options(conn: sqlite3.Connection, *, min_date: str | None = None) -> dict[str, Any]:
    specs = [
        row["specialization"]
        for row in conn.execute(
            "SELECT DISTINCT specialization FROM doctors ORDER BY specialization"
        ).fetchall()
    ]
    locs = [
        row["location"]
        for row in conn.execute(
            "SELECT DISTINCT location FROM doctors ORDER BY location"
        ).fetchall()
    ]
    if min_date:
        dates = [
            row["slot_date"]
            for row in conn.execute(
                "SELECT DISTINCT slot_date FROM slots WHERE slot_date >= ? ORDER BY slot_date",
                (min_date,),
            ).fetchall()
        ]
    else:
        dates = [
            row["slot_date"]
            for row in conn.execute(
                "SELECT DISTINCT slot_date FROM slots ORDER BY slot_date"
            ).fetchall()
        ]
    total_doctors = int(conn.execute("SELECT COUNT(*) AS c FROM doctors").fetchone()["c"])
    total_slots = int(conn.execute("SELECT COUNT(*) AS c FROM slots").fetchone()["c"])
    available_slots = int(
        conn.execute("SELECT COUNT(*) AS c FROM slots WHERE status = 'AVAILABLE'").fetchone()["c"]
    )
    return {
        "specializations": specs,
        "locations": locs,
        "dates": dates,
        "total_doctors": total_doctors,
        "total_slots": total_slots,
        "available_slots": available_slots,
    }


def _build_doctor_where(
    *,
    specialization: str | None,
    location: str | None,
    search: str | None,
    slot_date: str,
    only_available: bool,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if specialization:
        clauses.append("d.specialization = ?")
        params.append(specialization)
    if location:
        clauses.append("d.location = ?")
        params.append(location)
    if search:
        like_term = f"%{search.strip()}%"
        clauses.append("(d.name LIKE ? OR d.specialization LIKE ? OR d.location LIKE ?)")
        params.extend([like_term, like_term, like_term])
    if only_available:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM slots s
                WHERE s.doctor_id = d.id
                  AND s.slot_date = ?
                  AND s.status = 'AVAILABLE'
            )
            """
        )
        params.append(slot_date)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def search_doctors(
    conn: sqlite3.Connection,
    *,
    specialization: str | None,
    location: str | None,
    search: str | None,
    slot_date: str,
    only_available: bool,
    page: int,
    page_size: int,
) -> tuple[list[sqlite3.Row], int]:
    where_sql, params = _build_doctor_where(
        specialization=specialization,
        location=location,
        search=search,
        slot_date=slot_date,
        only_available=only_available,
    )

    total = int(
        conn.execute(f"SELECT COUNT(*) AS c FROM doctors d {where_sql}", params).fetchone()["c"]
    )
    if total == 0:
        return [], 0

    offset = (page - 1) * page_size

    sql = f"""
        WITH paged_doctors AS (
            SELECT d.id, d.name, d.specialization, d.location
            FROM doctors d
            {where_sql}
            ORDER BY d.location ASC, d.specialization ASC, d.id ASC
            LIMIT ? OFFSET ?
        )
        SELECT
            pd.id,
            pd.name,
            pd.specialization,
            pd.location,
            COALESCE(SUM(CASE WHEN s.status = 'AVAILABLE' THEN 1 ELSE 0 END), 0) AS available_slots,
            COUNT(s.id) AS total_slots
        FROM paged_doctors pd
        LEFT JOIN slots s
               ON s.doctor_id = pd.id
              AND s.slot_date = ?
        GROUP BY pd.id
        ORDER BY pd.location ASC, pd.specialization ASC, pd.id ASC
    """
    rows = conn.execute(sql, [*params, page_size, offset, slot_date]).fetchall()
    return rows, total


def get_doctor_with_counts(
    conn: sqlite3.Connection,
    *,
    doctor_id: int,
    slot_date: str,
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT
            d.id,
            d.name,
            d.specialization,
            d.location,
            COALESCE(SUM(CASE WHEN s.status = 'AVAILABLE' THEN 1 ELSE 0 END), 0) AS available_slots,
            COUNT(s.id) AS total_slots
        FROM doctors d
        LEFT JOIN slots s
               ON s.doctor_id = d.id
              AND s.slot_date = ?
        WHERE d.id = ?
        GROUP BY d.id
        """,
        (slot_date, doctor_id),
    ).fetchone()


def get_doctor_slots(
    conn: sqlite3.Connection,
    *,
    doctor_id: int,
    slot_date: str,
    user_id: int,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            s.id,
            s.doctor_id,
            s.slot_date,
            s.start_time,
            s.end_time,
            s.status,
            s.version,
            CASE WHEN b.user_id = ? THEN 1 ELSE 0 END AS is_mine,
            CASE WHEN b.user_id = ? THEN b.id ELSE NULL END AS my_booking_id
        FROM slots s
        LEFT JOIN bookings b
               ON b.slot_id = s.id
              AND b.status = 'CONFIRMED'
        WHERE s.doctor_id = ?
          AND s.slot_date = ?
        ORDER BY s.start_time ASC
        """,
        (user_id, user_id, doctor_id, slot_date),
    ).fetchall()


# ---------------------------------------------------------------------------
# Slots & Bookings (Transactional Primitives)
# ---------------------------------------------------------------------------

def get_slot_by_id(conn: sqlite3.Connection, slot_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, doctor_id, slot_date, start_time, end_time, status, version
        FROM slots
        WHERE id = ?
        """,
        (slot_id,),
    ).fetchone()


def claim_slot_atomic(
    conn: sqlite3.Connection,
    *,
    slot_id: int,
    expected_version: int | None = None,
) -> int:
    """Atomically transition slot AVAILABLE -> BOOKED with optimistic version check."""
    if expected_version is not None:
        cursor = conn.execute(
            """
            UPDATE slots
            SET status = 'BOOKED',
                version = version + 1
            WHERE id = ?
              AND status = 'AVAILABLE'
              AND version = ?
            """,
            (slot_id, expected_version),
        )
    else:
        cursor = conn.execute(
            """
            UPDATE slots
            SET status = 'BOOKED',
                version = version + 1
            WHERE id = ?
              AND status = 'AVAILABLE'
            """,
            (slot_id,),
        )
    return int(cursor.rowcount)


def release_slot_atomic(conn: sqlite3.Connection, *, slot_id: int) -> int:
    """Atomically transition slot BOOKED -> AVAILABLE."""
    cursor = conn.execute(
        """
        UPDATE slots
        SET status = 'AVAILABLE',
            version = version + 1
        WHERE id = ?
          AND status = 'BOOKED'
        """,
        (slot_id,),
    )
    return int(cursor.rowcount)


_BOOKING_SELECT = """
    SELECT
        b.id,
        b.user_id,
        b.doctor_id,
        d.name AS doctor_name,
        d.specialization,
        d.location,
        b.slot_id,
        s.slot_date,
        s.start_time,
        s.end_time,
        b.status,
        b.reason,
        b.version,
        b.rescheduled_from_booking_id,
        b.created_at,
        b.updated_at
    FROM bookings b
    JOIN doctors d ON d.id = b.doctor_id
    JOIN slots s ON s.id = b.slot_id
"""


def get_booking_by_idempotency_key(
    conn: sqlite3.Connection,
    *,
    idempotency_key: str,
) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {_BOOKING_SELECT}
        WHERE b.idempotency_key = ?
        """,
        (idempotency_key,),
    ).fetchone()


def find_user_overlapping_booking(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    slot_date: str,
    start_time: str,
    exclude_booking_id: int | None = None,
) -> sqlite3.Row | None:
    if exclude_booking_id is not None:
        return conn.execute(
            """
            SELECT b.id, s.slot_date, s.start_time, d.name AS doctor_name
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            JOIN doctors d ON d.id = b.doctor_id
            WHERE b.user_id = ?
              AND b.status = 'CONFIRMED'
              AND s.slot_date = ?
              AND s.start_time = ?
              AND b.id != ?
            LIMIT 1
            """,
            (user_id, slot_date, start_time, exclude_booking_id),
        ).fetchone()
    return conn.execute(
        """
        SELECT b.id, s.slot_date, s.start_time, d.name AS doctor_name
        FROM bookings b
        JOIN slots s ON s.id = b.slot_id
        JOIN doctors d ON d.id = b.doctor_id
        WHERE b.user_id = ?
          AND b.status = 'CONFIRMED'
          AND s.slot_date = ?
          AND s.start_time = ?
        LIMIT 1
        """,
        (user_id, slot_date, start_time),
    ).fetchone()


def get_booking_detail(conn: sqlite3.Connection, *, booking_id: int) -> sqlite3.Row | None:
    return conn.execute(f"{_BOOKING_SELECT} WHERE b.id = ?", (booking_id,)).fetchone()


def get_booking_raw(conn: sqlite3.Connection, *, booking_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, user_id, doctor_id, slot_id, status, reason, version
        FROM bookings
        WHERE id = ?
        """,
        (booking_id,),
    ).fetchone()


def list_user_bookings(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    status: str | None = None,
    limit: int = 100,
) -> list[sqlite3.Row]:
    if status:
        return conn.execute(
            f"""
            {_BOOKING_SELECT}
            WHERE b.user_id = ?
              AND b.status = ?
            ORDER BY b.created_at DESC, b.id DESC
            LIMIT ?
            """,
            (user_id, status, limit),
        ).fetchall()
    return conn.execute(
        f"""
        {_BOOKING_SELECT}
        WHERE b.user_id = ?
        ORDER BY b.created_at DESC, b.id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()


def insert_booking(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    doctor_id: int,
    slot_id: int,
    reason: str,
    idempotency_key: str | None,
    rescheduled_from_booking_id: int | None = None,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO bookings (
            user_id, doctor_id, slot_id, status, reason,
            idempotency_key, rescheduled_from_booking_id
        )
        VALUES (?, ?, ?, 'CONFIRMED', ?, ?, ?)
        """,
        (user_id, doctor_id, slot_id, reason, idempotency_key, rescheduled_from_booking_id),
    )
    return int(cursor.lastrowid)


def transition_booking_status(
    conn: sqlite3.Connection,
    *,
    booking_id: int,
    user_id: int,
    new_status: str,
    expected_version: int | None = None,
) -> int:
    if expected_version is not None:
        cursor = conn.execute(
            """
            UPDATE bookings
            SET status = ?,
                version = version + 1,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE id = ?
              AND user_id = ?
              AND status = 'CONFIRMED'
              AND version = ?
            """,
            (new_status, booking_id, user_id, expected_version),
        )
    else:
        cursor = conn.execute(
            """
            UPDATE bookings
            SET status = ?,
                version = version + 1,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE id = ?
              AND user_id = ?
              AND status = 'CONFIRMED'
            """,
            (new_status, booking_id, user_id),
        )
    return int(cursor.rowcount)


def insert_booking_event(
    conn: sqlite3.Connection,
    *,
    booking_id: int,
    actor_user_id: int,
    event_type: str,
    slot_id: int,
    note: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO booking_events (booking_id, actor_user_id, event_type, slot_id, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (booking_id, actor_user_id, event_type, slot_id, note),
    )


def list_booking_events(
    conn: sqlite3.Connection,
    *,
    booking_id: int,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            e.id,
            e.booking_id,
            e.actor_user_id,
            e.event_type,
            e.slot_id,
            s.slot_date,
            s.start_time,
            s.end_time,
            e.note,
            e.created_at
        FROM booking_events e
        JOIN slots s ON s.id = e.slot_id
        WHERE e.booking_id = ?
        ORDER BY e.id ASC
        """,
        (booking_id,),
    ).fetchall()
