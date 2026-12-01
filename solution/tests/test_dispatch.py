from datetime import datetime
from pathlib import Path

from solution.dispatcher.database import Database
from solution.dispatcher.dispatch import choose_candidate
from solution.dispatcher.fixtures import load_and_seed


FIXTURES_DIR = (
    Path(__file__).resolve().parents[2]
    / "assignment-b-workflow"
    / "fixtures"
)


def test_due_callback_is_chosen_before_retry_and_fresh_lead(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    config = load_and_seed(database, FIXTURES_DIR)
    now = datetime.fromisoformat("2026-11-12T12:00:00+05:30")

    connection = database.connect()
    try:
        leads = connection.execute(
            """
            SELECT lead_id FROM leads
            WHERE campaign_id = 'c_acme_renewals'
            ORDER BY lead_id LIMIT 3
            """
        ).fetchall()
    finally:
        connection.close()

    callback_id, retry_id, fresh_id = [row["lead_id"] for row in leads]
    ready_at = "2026-11-12T11:00:00+05:30"

    with database.transaction() as connection:
        connection.execute(
            """
            UPDATE leads SET next_action = 'callback', eligible_at = ?
            WHERE campaign_id = 'c_acme_renewals' AND lead_id = ?
            """,
            (ready_at, callback_id),
        )
        connection.execute(
            """
            UPDATE leads SET next_action = 'retry', eligible_at = ?
            WHERE campaign_id = 'c_acme_renewals' AND lead_id = ?
            """,
            (ready_at, retry_id),
        )

    candidate = choose_candidate(database, config, now)

    assert candidate["lead_id"] == callback_id
    assert candidate["next_action"] == "callback"
    assert fresh_id != callback_id


def test_no_candidate_is_returned_outside_regulatory_window(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    config = load_and_seed(database, FIXTURES_DIR)
    now = datetime.fromisoformat("2026-11-12T21:15:00+05:30")

    assert choose_candidate(database, config, now) is None