from __future__ import annotations

import os
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import connect, read_connection
from app.errors import ConflictError, ForbiddenError
from app.services import auth as auth_service
from app.services import booking as booking_service
from app.services import doctors as doctors_service
from scripts.seed import seed_database


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "test_booking.db"
    monkeypatch.setenv("BOOKING_DB_PATH", str(db_path))
    seed_database(num_days=3, reset=True, db_path=db_path)
    return db_path


def _create_users(count: int) -> list[dict]:
    users = []
    for i in range(count):
        res = auth_service.register_user(
            name=f"Patient {i}",
            email=f"patient{i}@test.in",
            phone=f"9999900{i:03d}",
            password="Password@123",
        )
        users.append(res["user"])
    return users


def _assert_db_invariants(db_path: Path) -> None:
    with read_connection(db_path) as conn:
        booked_slots = conn.execute(
            "SELECT COUNT(*) FROM slots WHERE status = 'BOOKED';"
        ).fetchone()[0]
        confirmed_bookings = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'CONFIRMED';"
        ).fetchone()[0]
        assert booked_slots == confirmed_bookings, (
            f"Invariant broken: {booked_slots} booked slots vs {confirmed_bookings} confirmed bookings"
        )

        # Every CONFIRMED booking must point to a BOOKED slot with matching doctor_id
        mismatches = conn.execute(
            """
            SELECT COUNT(*)
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            WHERE b.status = 'CONFIRMED'
              AND (s.status != 'BOOKED' OR s.doctor_id != b.doctor_id);
            """
        ).fetchone()[0]
        assert mismatches == 0

        # No slot may have more than one CONFIRMED booking
        dups = conn.execute(
            """
            SELECT slot_id, COUNT(*) AS c
            FROM bookings
            WHERE status = 'CONFIRMED'
            GROUP BY slot_id
            HAVING c > 1;
            """
        ).fetchall()
        assert len(dups) == 0


def test_auth_lifecycle(temp_db: Path) -> None:
    reg = auth_service.register_user(
        name="Test User",
        email="alice@test.in",
        phone="9876543210",
        password="SecretPassword1",
    )
    assert reg["token"]
    assert auth_service.get_authenticated_user(reg["token"])["email"] == "alice@test.in"

    with pytest.raises(ConflictError):
        auth_service.register_user(
            name="Duplicate",
            email="ALICE@TEST.IN",
            phone="",
            password="SecretPassword1",
        )

    login = auth_service.login_user(email="alice@test.in", password="SecretPassword1")
    assert login["user"]["id"] == reg["user"]["id"]

    auth_service.logout_token(login["token"])
    with pytest.raises(Exception):
        auth_service.get_authenticated_user(login["token"])


def test_search_uses_indexes(temp_db: Path) -> None:
    filters = doctors_service.get_filter_options()
    slot_date = filters["dates"][0]
    res = doctors_service.search_doctors(
        specialization="Cardiology",
        location="Bengaluru",
        search=None,
        slot_date=slot_date,
        only_available=True,
        page=1,
        page_size=10,
    )
    assert res["total"] > 0
    assert all(d["specialization"] == "Cardiology" and d["location"] == "Bengaluru" for d in res["items"])
    assert all(d["available_slots"] > 0 for d in res["items"])

    with read_connection(temp_db) as conn:
        plan = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT id, start_time, end_time, status, version
            FROM slots
            WHERE doctor_id = 1 AND slot_date = ? AND status = 'AVAILABLE'
            ORDER BY start_time;
            """,
            (slot_date,),
        ).fetchall()
    plan_text = " ".join(row[3] for row in plan)
    assert "idx_slots_doctor_date_status" in plan_text


def test_idempotent_booking(temp_db: Path) -> None:
    users = _create_users(1)
    uid = int(users[0]["id"])
    with read_connection(temp_db) as conn:
        slot_id = int(
            conn.execute("SELECT id FROM slots WHERE status = 'AVAILABLE' LIMIT 1;").fetchone()[0]
        )

    first = booking_service.book_slot(
        user_id=uid,
        slot_id=slot_id,
        reason="Initial check",
        idempotency_key="retry-key-12345",
    )
    second = booking_service.book_slot(
        user_id=uid,
        slot_id=slot_id,
        reason="Initial check",
        idempotency_key="retry-key-12345",
    )
    assert first["replayed"] is False
    assert second["replayed"] is True
    assert first["booking"]["id"] == second["booking"]["id"]
    _assert_db_invariants(temp_db)


def test_concurrent_booking_race_20_users(temp_db: Path) -> None:
    users = _create_users(20)
    with read_connection(temp_db) as conn:
        slot_id = int(
            conn.execute("SELECT id FROM slots WHERE status = 'AVAILABLE' LIMIT 1;").fetchone()[0]
        )

    barrier = threading.Barrier(len(users))
    successes: list[dict] = []
    conflicts: list[str] = []
    unexpected: list[Exception] = []
    lock = threading.Lock()

    def attempt(user: dict) -> None:
        barrier.wait()
        try:
            res = booking_service.book_slot(
                user_id=int(user["id"]),
                slot_id=slot_id,
                reason="Concurrent test",
            )
            with lock:
                successes.append(res["booking"])
        except ConflictError as exc:
            with lock:
                conflicts.append(exc.code)
        except Exception as exc:  # pragma: no cover
            with lock:
                unexpected.append(exc)

    with ThreadPoolExecutor(max_workers=20) as pool:
        list(pool.map(attempt, users))

    assert unexpected == []
    assert len(successes) == 1
    assert len(conflicts) == 19
    _assert_db_invariants(temp_db)


def test_partial_unique_index_blocks_direct_sql_double_booking(temp_db: Path) -> None:
    users = _create_users(2)
    with read_connection(temp_db) as conn:
        row = conn.execute(
            "SELECT id, doctor_id FROM slots WHERE status = 'AVAILABLE' LIMIT 1;"
        ).fetchone()
        slot_id, doc_id = int(row[0]), int(row[1])

    booking_service.book_slot(user_id=int(users[0]["id"]), slot_id=slot_id)

    conn = connect(temp_db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO bookings (user_id, doctor_id, slot_id, status, reason)
                VALUES (?, ?, ?, 'CONFIRMED', 'Bypass attempt');
                """,
                (int(users[1]["id"]), doc_id, slot_id),
            )
    finally:
        conn.close()


def test_concurrent_cancel_and_ownership(temp_db: Path) -> None:
    users = _create_users(2)
    owner_id, other_id = int(users[0]["id"]), int(users[1]["id"])
    with read_connection(temp_db) as conn:
        slot_id = int(
            conn.execute("SELECT id FROM slots WHERE status = 'AVAILABLE' LIMIT 1;").fetchone()[0]
        )

    created = booking_service.book_slot(user_id=owner_id, slot_id=slot_id)["booking"]
    booking_id = int(created["id"])

    with pytest.raises(ForbiddenError):
        booking_service.cancel_booking(user_id=other_id, booking_id=booking_id)

    barrier = threading.Barrier(10)
    ok_count = 0
    conflict_count = 0
    lock = threading.Lock()

    def race_cancel(_idx: int) -> None:
        nonlocal ok_count, conflict_count
        barrier.wait()
        try:
            booking_service.cancel_booking(user_id=owner_id, booking_id=booking_id)
            with lock:
                ok_count += 1
        except ConflictError:
            with lock:
                conflict_count += 1

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(race_cancel, range(10)))

    assert ok_count == 1
    assert conflict_count == 9
    _assert_db_invariants(temp_db)


def test_concurrent_reschedule_race_preserves_original_bookings(temp_db: Path) -> None:
    users = _create_users(10)
    with read_connection(temp_db) as conn:
        # Pick 10 distinct starting slots on day 1 and 1 shared target slot on day 2
        dates = [r[0] for r in conn.execute("SELECT DISTINCT slot_date FROM slots ORDER BY slot_date;").fetchall()]
        start_slots = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM slots WHERE status = 'AVAILABLE' AND slot_date = ? LIMIT 10;",
                (dates[0],),
            ).fetchall()
        ]
        target_slot_id = int(
            conn.execute(
                "SELECT id FROM slots WHERE status = 'AVAILABLE' AND slot_date = ? LIMIT 1;",
                (dates[1],),
            ).fetchone()[0]
        )

    initial_bookings = [
        booking_service.book_slot(user_id=int(u["id"]), slot_id=sid)["booking"]
        for u, sid in zip(users, start_slots)
    ]

    barrier = threading.Barrier(10)
    winners = 0
    losers = 0
    lock = threading.Lock()

    def race_reschedule(item: tuple[dict, dict]) -> None:
        nonlocal winners, losers
        user, bk = item
        barrier.wait()
        try:
            booking_service.reschedule_booking(
                user_id=int(user["id"]),
                booking_id=int(bk["id"]),
                new_slot_id=target_slot_id,
            )
            with lock:
                winners += 1
        except ConflictError:
            with lock:
                losers += 1

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(race_reschedule, zip(users, initial_bookings)))

    assert winners == 1
    assert losers == 9
    # Every single user must still have exactly 1 CONFIRMED booking!
    for user in users:
        active = booking_service.list_booking_history(user_id=int(user["id"]), status="CONFIRMED")
        assert len(active) == 1
    _assert_db_invariants(temp_db)
