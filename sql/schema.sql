-- Shramii Voice AI Agent - PostgreSQL Schema
-- Stores relational, strongly-typed operational data where transactions
-- and uniqueness constraints prevent double-booking.

CREATE TABLE IF NOT EXISTS customers (
    customer_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL UNIQUE,
    address       TEXT NOT NULL,
    landmark      TEXT,
    language      TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'hi', 'hinglish')),
    do_not_call   BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    skills        TEXT NOT NULL, -- comma-separated appliances: AC,Fridge,Washing Machine,Microwave,Geyser
    zone          TEXT NOT NULL,
    active        BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id        TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    appliance       TEXT NOT NULL,
    issue_summary   TEXT,
    visit_date      DATE NOT NULL,
    original_slot   TEXT NOT NULL, -- e.g. '09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00'
    status          TEXT NOT NULL DEFAULT 'scheduled'
                    CHECK (status IN (
                        'scheduled', 'confirmed', 'rescheduled', 'cancelled',
                        'no_answer', 'wrong_key', 'needs_human', 'urgent_human', 'dnd'
                    )),
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS waiting_list (
    wait_id         TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    appliance       TEXT NOT NULL,
    issue_summary   TEXT NOT NULL,
    preferred_date  DATE NOT NULL,
    preferred_slot  TEXT NOT NULL,
    priority        INT NOT NULL DEFAULT 1, -- 1 = highest priority
    status          TEXT NOT NULL DEFAULT 'waiting'
                    CHECK (status IN ('waiting', 'assigned', 'expired'))
);

CREATE TABLE IF NOT EXISTS call_responses (
    response_id     TEXT PRIMARY KEY,
    visit_id        TEXT NOT NULL REFERENCES visits(visit_id),
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    dtmf_input      TEXT, -- '1', '2', '3', '7', 'NO_ANSWER', etc.
    outcome         TEXT NOT NULL
                    CHECK (outcome IN ('confirmed', 'cancelled', 'rescheduled', 'no_answer', 'wrong_key', 'dnd', 'urgent_human')),
    agent_reply     TEXT NOT NULL,
    recorded_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id     TEXT PRIMARY KEY,
    technician_id   TEXT NOT NULL REFERENCES technicians(technician_id),
    visit_id        TEXT NOT NULL UNIQUE REFERENCES visits(visit_id),
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    visit_date      DATE NOT NULL,
    time_slot       TEXT NOT NULL,
    source          TEXT NOT NULL CHECK (source IN ('booked', 'waitlist')),
    decision_reason TEXT NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    -- HARD GUARANTEE: The same technician cannot be booked twice in the same date + slot
    CONSTRAINT uq_technician_date_slot UNIQUE (technician_id, visit_date, time_slot)
);

CREATE INDEX IF NOT EXISTS idx_visits_date ON visits(visit_date);
CREATE INDEX IF NOT EXISTS idx_schedule_tech_date ON final_schedule(technician_id, visit_date);
CREATE INDEX IF NOT EXISTS idx_waitlist_status ON waiting_list(status, priority);
