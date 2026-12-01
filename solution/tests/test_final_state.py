import csv

from solution.dispatcher.database import Database
from solution.dispatcher.final_state import (
    all_leads_final,
    finalize_leads,
    write_final_state,
)


def test_final_csv_is_sorted_and_has_required_columns(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO campaigns
                (campaign_id, tenant_id, max_attempts, config_json)
            VALUES ('c1', 't1', 3, '{}')
            """
        )
        connection.executemany(
            """
            INSERT INTO leads
                (campaign_id, lead_id, phone, state, attempts, last_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                ("c1", "l2", "+912", "completed", 1, "completed"),
                ("c1", "l1", "+911", "exhausted", 3, "no_answer"),
            ],
        )

    assert all_leads_final(database)
    output = tmp_path / "final_state.csv"
    write_final_state(database, output)

    with output.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    assert list(rows[0]) == [
        "campaign_id",
        "lead_id",
        "final_state",
        "attempts",
        "last_status",
        "last_disposition",
    ]
    assert [row["lead_id"] for row in rows] == ["l1", "l2"]


def test_finalize_marks_attempt_limit_as_exhausted(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO campaigns
                (campaign_id, tenant_id, max_attempts, config_json)
            VALUES ('c1', 't1', 3, '{}')
            """
        )
        connection.execute(
            """
            INSERT INTO leads (campaign_id, lead_id, phone, attempts)
            VALUES ('c1', 'l1', '+911', 3)
            """
        )

    finalize_leads(database)

    connection = database.connect()
    try:
        state = connection.execute(
            "SELECT state FROM leads WHERE campaign_id = 'c1' AND lead_id = 'l1'"
        ).fetchone()["state"]
    finally:
        connection.close()

    assert state == "exhausted"
    assert all_leads_final(database)