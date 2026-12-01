import hashlib
import hmac
import json

from solution.dispatcher.database import Database
from solution.dispatcher.results import (
    apply_result,
    signature_is_valid,
)


RETRY_POLICY = {
    "no_answer_minutes": 60,
    "busy_minutes": 60,
    "failed_minutes": 15,
}


def make_database(path, max_attempts=3):
    database = Database(path)
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO campaigns
                (campaign_id, tenant_id, max_attempts, config_json)
            VALUES ('c1', 't1', ?, '{}')
            """,
            (max_attempts,),
        )
        connection.execute(
            """
            INSERT INTO leads (campaign_id, lead_id, phone)
            VALUES ('c1', 'l1', '+919999999999')
            """
        )
        connection.execute(
            """
            INSERT INTO calls (
                request_id, campaign_id, lead_id, tenant_id, phone,
                attempt_number, state, created_at
            )
            VALUES (
                'r1', 'c1', 'l1', 't1', '+919999999999',
                1, 'reserved', '2026-11-12T11:00:00+05:30'
            )
            """
        )
    return database


def test_webhook_signature_uses_hmac_sha256():
    raw_body = b'{"event":"call.completed"}'
    secret = "test-secret"
    signature = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

    assert signature_is_valid(raw_body, signature, secret)
    assert not signature_is_valid(raw_body, "incorrect", secret)


def test_duplicate_result_is_idempotent_and_schedules_retry(tmp_path):
    database = make_database(tmp_path / "state.sqlite3")
    result = {
        "event": "call.completed",
        "call_sid": "CA1",
        "request_id": "r1",
        "tenant_id": "t1",
        "campaign_id": "c1",
        "lead_id": "l1",
        "phone": "+919999999999",
        "status": "no_answer",
        "disposition": None,
        "callback_at": None,
        "started_at": None,
        "ended_at": "2026-11-12T12:00:00+05:30",
        "duration_sec": 0,
    }

    assert apply_result(database, result, RETRY_POLICY)
    assert not apply_result(database, result, RETRY_POLICY)

    connection = database.connect()
    try:
        lead = connection.execute(
            "SELECT attempts, next_action, eligible_at FROM leads "
            "WHERE campaign_id = 'c1' AND lead_id = 'l1'"
        ).fetchone()
        events = connection.execute(
            "SELECT COUNT(*) FROM webhook_events"
        ).fetchone()[0]
    finally:
        connection.close()

    assert lead["attempts"] == 1
    assert lead["next_action"] == "retry"
    assert lead["eligible_at"] == "2026-11-12T13:00:00+05:30"
    assert events == 1


def test_dnd_blocks_other_leads_but_exhausted_takes_precedence(tmp_path):
    database = make_database(tmp_path / "state.sqlite3")
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO campaigns
                (campaign_id, tenant_id, max_attempts, config_json)
            VALUES ('c2', 't2', 3, '{}')
            """
        )
        connection.execute(
            """
            INSERT INTO leads (campaign_id, lead_id, phone, attempts)
            VALUES
                ('c1', 'l2', '+919999999999', 1),
                ('c2', 'l3', '+919999999999', 3)
            """
        )

    result = {
        "event": "call.completed",
        "call_sid": "CA1",
        "request_id": "r1",
        "tenant_id": "t1",
        "campaign_id": "c1",
        "lead_id": "l1",
        "phone": "+919999999999",
        "status": "completed",
        "disposition": "dnd",
        "callback_at": None,
        "started_at": "2026-11-12T11:00:00+05:30",
        "ended_at": "2026-11-12T12:00:00+05:30",
        "duration_sec": 60,
    }
    apply_result(database, result, RETRY_POLICY)

    connection = database.connect()
    try:
        states = {
            row["lead_id"]: row["state"]
            for row in connection.execute(
                "SELECT lead_id, state FROM leads WHERE campaign_id = 'c1'"
            )
        }
        exhausted_state = connection.execute(
            "SELECT state FROM leads WHERE campaign_id = 'c2' AND lead_id = 'l3'"
        ).fetchone()["state"]
    finally:
        connection.close()

    assert states["l1"] == "completed"
    assert states["l2"] == "dnd_blocked"
    assert exhausted_state == "exhausted"