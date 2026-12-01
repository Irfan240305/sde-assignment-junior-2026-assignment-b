from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    max_attempts INTEGER NOT NULL CHECK (max_attempts > 0),
    config_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    campaign_id TEXT NOT NULL,
    lead_id TEXT NOT NULL,
    phone TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    state TEXT NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'completed', 'exhausted', 'dnd_blocked')),
    next_action TEXT NOT NULL DEFAULT 'fresh'
        CHECK (next_action IN ('fresh', 'retry', 'callback')),
    eligible_at TEXT,
    callback_at TEXT,
    last_status TEXT,
    last_disposition TEXT,
    PRIMARY KEY (campaign_id, lead_id),
    FOREIGN KEY (campaign_id) REFERENCES campaigns(campaign_id)
);

CREATE TABLE IF NOT EXISTS calls (
    request_id TEXT PRIMARY KEY,
    call_sid TEXT UNIQUE,
    campaign_id TEXT NOT NULL,
    lead_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    phone TEXT NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),
    state TEXT NOT NULL
        CHECK (state IN ('reserved', 'accepted', 'ended', 'not_placed')),
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    result_json TEXT,
    UNIQUE (campaign_id, lead_id, attempt_number),
    FOREIGN KEY (campaign_id, lead_id)
        REFERENCES leads(campaign_id, lead_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_open_call_per_phone
    ON calls(phone)
    WHERE state IN ('reserved', 'accepted');

CREATE INDEX IF NOT EXISTS calls_by_tenant_and_state
    ON calls(tenant_id, state);

CREATE TABLE IF NOT EXISTS webhook_events (
    request_id TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    received_at TEXT NOT NULL,
    FOREIGN KEY (request_id) REFERENCES calls(request_id)
);

CREATE TABLE IF NOT EXISTS dnd_phones (
    phone TEXT PRIMARY KEY,
    dnd_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, db_path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def initialize(self):
        connection = self.connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    @contextmanager
    def transaction(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()