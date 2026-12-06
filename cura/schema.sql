-- Cura data model.
-- Written for SQLite in the prototype and kept close to PostgreSQL so it can move
-- to IBM Cloud Databases for PostgreSQL (Toronto) for the pilot.
-- Timestamps are ISO 8601 strings in UTC. Dates are YYYY-MM-DD.
--
-- What we deliberately do NOT store: health card numbers, home addresses,
-- diagnoses, the baby's medical details, photos.

CREATE TABLE IF NOT EXISTS health_units (
    id              TEXT PRIMARY KEY,           -- one partition per unit in the pilot
    name            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nurses (
    id              TEXT PRIMARY KEY,
    unit_id         TEXT NOT NULL REFERENCES health_units(id),
    display_name    TEXT NOT NULL
);

-- Consented mothers. Enrolled by her nurse at the first postpartum call.
CREATE TABLE IF NOT EXISTS mothers (
    id                  TEXT PRIMARY KEY,       -- registry id from the health unit
    unit_id             TEXT NOT NULL REFERENCES health_units(id),
    nurse_id            TEXT NOT NULL REFERENCES nurses(id),
    first_name          TEXT NOT NULL,          -- first name or nickname only
    phone               TEXT NOT NULL,          -- E.164, e.g. +14165550101
    language            TEXT NOT NULL,          -- en, fr, es, zh
    channel             TEXT NOT NULL DEFAULT 'sms',
    discharge_date      TEXT NOT NULL,
    baby_birth_date     TEXT NOT NULL,
    consent_recorded_at TEXT NOT NULL,
    consent_by          TEXT NOT NULL,          -- nurse who recorded consent
    safe_to_text        TEXT NOT NULL,          -- 'yes' or 'neutral' (neutral wording only)
    quiet_start_hour    INTEGER,                -- optional per-mother quiet hours
    quiet_end_hour      INTEGER,
    status              TEXT NOT NULL DEFAULT 'active',  -- active, paused, stopped, completed
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (unit_id, phone)
);

-- Texts from numbers that are not in the registry. Rules only, never the model.
-- Same access rules as mothers: it holds phone numbers and message text, so only the
-- unit's nurses may read it, and neither the number nor the text goes in the audit log.
CREATE TABLE IF NOT EXISTS unmatched_messages (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    phone               TEXT NOT NULL,
    body                TEXT NOT NULL,
    received_at         TEXT NOT NULL,
    rule_tier           TEXT NOT NULL,
    safety_action       TEXT,                   -- baby_emergency, emergency or crisis from the rules, or NULL
    replies             TEXT,                   -- JSON list of the template keys sent back, if any
    replied_at          TEXT
);
CREATE INDEX IF NOT EXISTS unmatched_by_phone ON unmatched_messages (phone, replied_at);

-- One row per scheduled check-in. A check-in is a short conversation of steps.
CREATE TABLE IF NOT EXISTS checkins (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    kind                TEXT NOT NULL,          -- welcome, danger_signs, danger_mood, mood_monthly, neutral
    label               TEXT NOT NULL,          -- e.g. 'Day 3', 'Week 2', 'Month 5'
    due_at              TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled, active, completed, expired, cancelled
    current_step        INTEGER NOT NULL DEFAULT 0,
    started_at          TEXT,
    last_prompt_at      TEXT,
    reminder_sent_at    TEXT,
    nurse_flagged_at    TEXT,
    completed_at        TEXT,
    UNIQUE (mother_id, label)
);

-- Every message in or out. Bodies live only here, never in logs or the audit trail.
CREATE TABLE IF NOT EXISTS messages (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    checkin_id          INTEGER REFERENCES checkins(id),
    direction           TEXT NOT NULL,          -- out, in
    template_key        TEXT,                   -- outbound messages are always templates
    step_key            TEXT,                   -- which question this message asks or answers
    body                TEXT NOT NULL,
    language            TEXT NOT NULL,
    status              TEXT NOT NULL,          -- sent, received, failed
    triage_status       TEXT,                   -- inbound only: pending, done, skipped
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_pending ON messages (triage_status) WHERE triage_status = 'pending';

-- The text mood screen (PHQ-4 + PHQ-9 item 9). One row per answered item.
CREATE TABLE IF NOT EXISTS screen_answers (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    checkin_id          INTEGER NOT NULL REFERENCES checkins(id),
    instrument          TEXT NOT NULL,          -- phq4_item9
    item                INTEGER NOT NULL CHECK (item BETWEEN 1 AND 5),
    option              INTEGER NOT NULL CHECK (option BETWEEN 1 AND 4),
    score               INTEGER NOT NULL CHECK (score BETWEEN 0 AND 3),
    message_id          INTEGER NOT NULL REFERENCES messages(id),
    answered_at         TEXT NOT NULL,
    UNIQUE (checkin_id, instrument, item)
);

-- The EPDS the nurse gives by phone when the text screen is red. Numbers only:
-- the total and whether question 10 (self-harm) was positive.
CREATE TABLE IF NOT EXISTS epds_phone_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    queue_item_id       INTEGER REFERENCES queue_items(id),
    nurse_id            TEXT NOT NULL REFERENCES nurses(id),
    total               INTEGER NOT NULL CHECK (total BETWEEN 0 AND 30),
    q10_positive        INTEGER NOT NULL CHECK (q10_positive IN (0, 1)),
    entered_at          TEXT NOT NULL
);

-- Not used by the text flow (the EPDS is no longer sent by text). Kept so older databases still load.
CREATE TABLE IF NOT EXISTS epds_answers (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    checkin_id          INTEGER NOT NULL REFERENCES checkins(id),
    item                INTEGER NOT NULL CHECK (item BETWEEN 1 AND 10),
    option              INTEGER NOT NULL CHECK (option BETWEEN 1 AND 4),
    score               INTEGER NOT NULL CHECK (score BETWEEN 0 AND 3),
    message_id          INTEGER NOT NULL REFERENCES messages(id),
    answered_at         TEXT NOT NULL,
    UNIQUE (checkin_id, item)
);

-- The result of triaging one inbound message, with every stage kept for review.
CREATE TABLE IF NOT EXISTS triage_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id          INTEGER NOT NULL UNIQUE REFERENCES messages(id),
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    detected_language   TEXT,
    rule_tier           TEXT NOT NULL,
    rule_hits           TEXT NOT NULL,          -- JSON list
    screen_tier         TEXT NOT NULL,          -- the mood screen's tier for this check-in so far
    screen_scores       TEXT,                   -- JSON: gad2, phq2, item9, answered
    guardian_flagged    INTEGER NOT NULL DEFAULT 0,
    model_tier          TEXT,
    model_output        TEXT,                   -- JSON, schema-checked
    model_name          TEXT,
    final_tier          TEXT NOT NULL,
    needs               TEXT NOT NULL,          -- JSON list
    evidence            TEXT NOT NULL,          -- JSON list of the words or scores that set the tier
    translation_en      TEXT,
    safety_action       TEXT,                   -- the strictest fixed message (tiers.ACTIONS), or NULL
    created_at          TEXT NOT NULL
);

-- One open item per mother. Tiers only go up, except when a nurse lowers one with a reason.
CREATE TABLE IF NOT EXISTS queue_items (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    tier                TEXT NOT NULL,          -- green, yellow, red
    reason              TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'open',  -- open, closed
    opened_at           TEXT NOT NULL,
    escalated_at        TEXT NOT NULL,
    closed_at           TEXT,
    closed_by           TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_item_per_mother
    ON queue_items (mother_id) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS nurse_actions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    queue_item_id       INTEGER REFERENCES queue_items(id),
    mother_id           TEXT NOT NULL REFERENCES mothers(id),
    nurse_id            TEXT NOT NULL REFERENCES nurses(id),
    action              TEXT NOT NULL,          -- override, outcome, close, pause, resume, reenrol
    from_tier           TEXT,
    to_tier             TEXT,
    outcome             TEXT,
    reason              TEXT,
    created_at          TEXT NOT NULL
);

-- Append-only audit trail. Holds references, never message content.
CREATE TABLE IF NOT EXISTS audit_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                  TEXT NOT NULL,
    actor               TEXT NOT NULL,          -- 'system' or a nurse id
    action              TEXT NOT NULL,
    mother_id           TEXT,
    ref_table           TEXT,
    ref_id              TEXT,
    details             TEXT NOT NULL DEFAULT '{}'
);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update
    BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
    BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

-- Simulated clock for the demo (fast-forward). NULL means real time.
CREATE TABLE IF NOT EXISTS sim_clock (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    now                 TEXT
);
