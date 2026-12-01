import sqlite3

import pytest

from solution.dispatcher.database import Database


def seed_two_leads(database):
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO campaigns (campaign_id, tenant_id, max_attempts, config_json)
            VALUES (?, ?, ?, ?)
            """,
            ("c_test", "tenant_test", 3, "{}"),
        )
        connection.executemany(
            """
            INSERT INTO leads (campaign_id, lead_id, phone)
            VALUES (?, ?, ?)
            """,
            [
                ("c_test", "lead_1", "+919999999999"),
                ("c_test", "lead_2", "+919999999999"),
            ],
        )


def insert_call(database, request_id, lead_id):
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO calls (
                request_id, campaign_id, lead_id, tenant_id, phone,
                attempt_number, state, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                "c_test",
                lead_id,
                "tenant_test",
                "+919999999999",
                1,
                "reserved",
                "2026-11-12T12:00:00+05:30",
            ),
        )


def test_transaction_persists_lead(tmp_path):
    db_path = tmp_path / "state.sqlite3"
    database = Database(db_path)
    seed_two_leads(database)

    reopened_database = Database(db_path)
    connection = reopened_database.connect()
    try:
        row = connection.execute(
            "SELECT phone, attempts, state FROM leads "
            "WHERE campaign_id = ? AND lead_id = ?",
            ("c_test", "lead_1"),
        ).fetchone()
    finally:
        connection.close()

    assert row["phone"] == "+919999999999"
    assert row["attempts"] == 0
    assert row["state"] == "pending"


def test_database_blocks_two_open_calls_to_same_phone(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    seed_two_leads(database)

    insert_call(database, "request_1", "lead_1")

    with pytest.raises(sqlite3.IntegrityError):
        insert_call(database, "request_2", "lead_2")

    with database.transaction() as connection:
        connection.execute(
            "UPDATE calls SET state = 'ended' WHERE request_id = ?",
            ("request_1",),
        )

    insert_call(database, "request_2", "lead_2")