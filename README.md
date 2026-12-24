# Doctor Appointment Booking System

A simple full-stack appointment slot booking platform built with **React**, **Python (FastAPI)**, and **SQLite**. Users can register/sign in, search doctors by specialization and location, view available time slots, book appointments, cancel or reschedule them, and track their booking history.

## Features

- User registration, sign-in, and logout (with `scrypt` password hashing and server-side session tokens)
- Search doctors by **specialization**, **location**, and **date**
- View real-time available 30-minute appointment slots
- Book appointments with double-booking prevention
- Cancel appointments (releases the slot back to `AVAILABLE`)
- Reschedule appointments atomically (original booking stays intact if the new slot is taken)
- Booking history filtered by status (`CONFIRMED`, `CANCELLED`, `RESCHEDULED`)

## Tech Stack

- **Frontend:** React 19, Vite 6, native `fetch`, plain CSS
- **Backend:** Python 3.12, FastAPI, Uvicorn (stdlib `sqlite3`, `hashlib`, `hmac`, `secrets`)
- **Database:** SQLite (WAL mode, explicit transactions, parameterized SQL)
- **Testing:** `pytest` (including multithreaded race-condition tests)

## Project Structure

```text
backend/
  app/
    db.py                  # SQLite connection, WAL mode, BEGIN IMMEDIATE transactions
    deps.py                # Bearer token auth dependency
    errors.py              # Domain exceptions mapped to HTTP status codes
    main.py                # FastAPI app, CORS, startup DB init, /api/health
    schema.sql             # Database tables, constraints, and indexes
    schemas.py             # Pydantic request/response models
    repositories/
      queries.py           # Parameterized SQL queries
    services/
      auth.py              # Password hashing & session management
      doctors.py           # Doctor search & slot listing
      booking.py           # Transactional book, cancel, reschedule logic
    routers/
      auth.py              # /api/auth/*
      doctors.py           # /api/doctors/*
      bookings.py          # /api/bookings/*
  scripts/
    seed.py                # Seeds 50 doctors (10 per location x 5 cities) & 2,000 slots
  tests/
    test_booking.py        # Functional & concurrency stress tests
  requirements.txt
frontend/
  src/
    api.js                 # Fetch wrapper, auth token & idempotency key helpers
    App.jsx                # Session gate & page switcher
    AuthPage.jsx           # Sign In / Register form
    BookingPage.jsx        # Doctor search, slot selection, booking history
    App.css
    index.css
    main.jsx
  vite.config.js           # Dev server proxy (/api -> localhost:8000)
  package.json
```

## Preventing Double Booking

To handle multiple users trying to book the same slot at the same time:

1. **SQLite WAL mode + `BEGIN IMMEDIATE`:** Acquires the write lock upfront to avoid read-then-write lock-upgrade deadlocks, with bounded retries on `SQLITE_BUSY`.
2. **Idempotency key (`Idempotency-Key` header):** Safe retries return the existing booking instead of creating duplicates.
3. **Conditional atomic `UPDATE`:** Updates a slot from `AVAILABLE` to `BOOKED` only if it is still `AVAILABLE` (and matches `version`), checking `rowcount == 1`.
4. **Partial unique index:** `UNIQUE (slot_id) WHERE status = 'CONFIRMED'` enforces uniqueness at the database level.

## Run Locally

### Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python -m scripts.seed --reset
python -m uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

Open the URL shown by Vite (usually `http://localhost:5173`).

## Running Tests

```bash
cd backend
python -m pytest -v
```

Covers auth lifecycle, index-backed search, idempotency replay, a 20-thread simultaneous booking race, direct SQL duplicate prevention via the partial unique index, concurrent cancel + ownership checks, and a 10-thread reschedule race.

## Seed Data

- 5 cities: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`
- 10 doctors per city (different specializations) — **50 doctors total**
- 5 days × 8 thirty-minute slots/day — **2,000 slots**
