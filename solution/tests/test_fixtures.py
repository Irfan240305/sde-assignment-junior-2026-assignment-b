from pathlib import Path

from solution.dispatcher.database import Database
from solution.dispatcher.fixtures import load_and_seed


FIXTURES_DIR = (
    Path(__file__).resolve().parents[2]
    / "assignment-b-workflow"
    / "fixtures"
)


def test_loads_all_fixture_campaigns_and_leads(tmp_path):
    database = Database(tmp_path / "state.sqlite3")

    config = load_and_seed(database, FIXTURES_DIR)

    connection = database.connect()
    try:
        campaign_count = connection.execute(
            "SELECT COUNT(*) FROM campaigns"
        ).fetchone()[0]
        lead_count = connection.execute(
            "SELECT COUNT(*) FROM leads"
        ).fetchone()[0]
    finally:
        connection.close()

    assert campaign_count == len(config["campaigns"])
    assert lead_count == 200


def test_reloading_fixtures_preserves_lead_progress(tmp_path):
    database = Database(tmp_path / "state.sqlite3")
    load_and_seed(database, FIXTURES_DIR)

    with database.transaction() as connection:
        connection.execute(
            """
            UPDATE leads
            SET attempts = 2
            WHERE campaign_id = ? AND lead_id = ?
            """,
            ("c_acme_renewals", "ren_0001"),
        )

    load_and_seed(database, FIXTURES_DIR)

    connection = database.connect()
    try:
        row = connection.execute(
            """
            SELECT attempts
            FROM leads
            WHERE campaign_id = ? AND lead_id = ?
            """,
            ("c_acme_renewals", "ren_0001"),
        ).fetchone()
    finally:
        connection.close()

    assert row["attempts"] == 2