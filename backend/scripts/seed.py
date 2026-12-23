"""Seed SQLite with 10 doctors per location (each with a different specialization).

Usage (from backend/):
    python -m scripts.seed --reset
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import connect, get_db_path, init_db

SPECIALIZATIONS = [
    "Cardiology",
    "Dermatology",
    "Neurology",
    "Orthopedics",
    "Pediatrics",
    "General Medicine",
    "Gynecology",
    "Ophthalmology",
    "ENT",
    "Psychiatry",
]

LOCATIONS = [
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Chennai",
]

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Arjun", "Rohan", "Karthik", "Siddharth", "Nikhil",
    "Pranav", "Rahul", "Vikram", "Rajesh", "Ananya", "Diya", "Priya", "Kavya",
    "Meera", "Neha", "Pooja", "Sneha", "Riya", "Divya", "Shruti", "Nandini",
]

LAST_NAMES = [
    "Sharma", "Verma", "Reddy", "Nair", "Iyer", "Patel", "Kulkarni", "Menon",
    "Gupta", "Singh", "Rao", "Deshmukh", "Joshi", "Kapoor", "Bhat", "Shetty",
]

TIME_SLOTS = [
    ("10:00", "10:30"),
    ("11:00", "11:30"),
    ("12:00", "12:30"),
    ("14:00", "14:30"),
    ("15:00", "15:30"),
    ("16:00", "16:30"),
    ("17:00", "17:30"),
    ("18:00", "18:30"),
    ("19:00", "19:30"),
    ("19:30", "20:00"),
]


def seed_database(
    *,
    num_days: int = 7,
    reset: bool = False,
    db_path: Path | None = None,
) -> None:
    target = Path(db_path) if db_path else get_db_path()
    if reset and target.exists():
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(f"{target}{suffix}")
            if candidate.exists():
                candidate.unlink()

    init_db(target)
    started = time.perf_counter()
    rng = random.Random(42)

    conn = connect(target)
    try:
        existing_doctors = int(conn.execute("SELECT COUNT(*) FROM doctors;").fetchone()[0])
        if existing_doctors > 0 and not reset:
            print(
                f"Database already seeded with {existing_doctors} doctors at {target}. "
                "Use --reset to rebuild."
            )
            return

        conn.execute("BEGIN IMMEDIATE;")

        if reset:
            conn.execute("DELETE FROM booking_events;")
            conn.execute("DELETE FROM bookings;")
            conn.execute("DELETE FROM slots;")
            conn.execute("DELETE FROM doctors;")
            conn.execute("DELETE FROM sessions;")
            conn.execute("DELETE FROM users;")

        # Exactly 10 doctors per location, each with a different specialization
        doctor_rows: list[tuple[str, str, str]] = []
        used_names: set[str] = set()
        for loc in LOCATIONS:
            for spec in SPECIALIZATIONS:
                while True:
                    candidate = f"Dr. {rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
                    if candidate not in used_names:
                        used_names.add(candidate)
                        break
                doctor_rows.append((candidate, spec, loc))

        conn.executemany(
            "INSERT INTO doctors (name, specialization, location) VALUES (?, ?, ?);",
            doctor_rows,
        )

        doctor_ids = [
            int(r[0]) for r in conn.execute("SELECT id FROM doctors ORDER BY id;").fetchall()
        ]

        base_date = datetime.now(IST).date()
        slot_dates = [(base_date + timedelta(days=offset)).isoformat() for offset in range(num_days)]

        slot_rows: list[tuple[int, str, str, str]] = []
        for doc_id in doctor_ids:
            for sdate in slot_dates:
                for start_t, end_t in TIME_SLOTS:
                    slot_rows.append((doc_id, sdate, start_t, end_t))

        conn.executemany(
            "INSERT INTO slots (doctor_id, slot_date, start_time, end_time) VALUES (?, ?, ?, ?);",
            slot_rows,
        )

        conn.execute("COMMIT;")
        conn.execute("ANALYZE;")
        elapsed = time.perf_counter() - started
        print(
            f"Seeded {len(doctor_rows)} doctors ({len(SPECIALIZATIONS)} per location x "
            f"{len(LOCATIONS)} locations) and {len(slot_rows)} slots "
            f"in {elapsed:.2f}s -> {target}"
        )
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed appointment booking SQLite database.")
    parser.add_argument("--days", type=int, default=7, help="Number of days of slots per doctor.")
    parser.add_argument("--reset", action="store_true", help="Drop existing data and re-seed.")
    args = parser.parse_args()
    seed_database(num_days=args.days, reset=args.reset)


if __name__ == "__main__":
    main()
