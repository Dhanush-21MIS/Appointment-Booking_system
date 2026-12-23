PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    phone         TEXT    NOT NULL DEFAULT '',
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS doctors (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT    NOT NULL,
    specialization TEXT    NOT NULL,
    location       TEXT    NOT NULL,
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_doctors_spec_loc_name
    ON doctors(specialization, location, name, id);
CREATE INDEX IF NOT EXISTS idx_doctors_loc_spec_name
    ON doctors(location, specialization, name, id);

CREATE TABLE IF NOT EXISTS slots (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id  INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
    slot_date  TEXT    NOT NULL,
    start_time TEXT    NOT NULL,
    end_time   TEXT    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'AVAILABLE' CHECK (status IN ('AVAILABLE', 'BOOKED')),
    version    INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
    UNIQUE (doctor_id, slot_date, start_time)
);

CREATE INDEX IF NOT EXISTS idx_slots_doctor_date_status
    ON slots(doctor_id, slot_date, status, start_time, end_time, version);

CREATE INDEX IF NOT EXISTS idx_slots_available_by_date
    ON slots(slot_date, doctor_id)
    WHERE status = 'AVAILABLE';

CREATE TABLE IF NOT EXISTS bookings (
    id                           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    doctor_id                    INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
    slot_id                      INTEGER NOT NULL REFERENCES slots(id) ON DELETE RESTRICT,
    status                       TEXT    NOT NULL CHECK (status IN ('CONFIRMED', 'CANCELLED', 'RESCHEDULED')),
    reason                       TEXT    NOT NULL DEFAULT '',
    idempotency_key              TEXT    UNIQUE,
    version                      INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
    rescheduled_from_booking_id  INTEGER REFERENCES bookings(id),
    created_at                   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at                   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Storage-level guarantee: at most one CONFIRMED booking per slot.
CREATE UNIQUE INDEX IF NOT EXISTS ux_bookings_active_slot
    ON bookings(slot_id)
    WHERE status = 'CONFIRMED';

CREATE INDEX IF NOT EXISTS idx_bookings_user_created
    ON bookings(user_id, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_bookings_user_status_slot
    ON bookings(user_id, status, slot_id);

CREATE TABLE IF NOT EXISTS booking_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id    INTEGER NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
    actor_user_id INTEGER NOT NULL REFERENCES users(id),
    event_type    TEXT    NOT NULL CHECK (event_type IN ('BOOKED', 'CANCELLED', 'RESCHEDULED_OUT', 'RESCHEDULED_IN')),
    slot_id       INTEGER NOT NULL REFERENCES slots(id),
    note          TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_booking_events_booking
    ON booking_events(booking_id, id);
