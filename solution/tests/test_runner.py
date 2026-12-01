from datetime import datetime
from pathlib import Path

from solution.dispatcher.database import Database
from solution.dispatcher.fixtures import load_and_seed
from solution.dispatcher.provider import Placement
from solution.dispatcher.runner import CallDispatcher


FIXTURES_DIR = (
    Path(__file__).resolve().parents[2]
    / "assignment-b-workflow"
    / "fixtures"
)
NOW = datetime.fromisoformat("2026-11-12T12:00:00+05:30")


class FakeProvider:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def get_clock(self):
        return NOW

    def find_call(self, request_id):
        return None

    def place_call(self, payload):
        self.requests.append(payload)
        outcome = self.outcomes.pop(0)
        if outcome == "unknown":
            return Placement("unknown")
        if outcome == "retry":
            return Placement("retry")
        return Placement(
            "accepted",
            {
                "request_id": payload["request_id"],
                "call_sid": f"CA{len(self.requests)}",
                "state": "active",
            },
        )


def setup_dispatcher(tmp_path, outcomes):
    database = Database(tmp_path / "state.sqlite3")
    config = load_and_seed(database, FIXTURES_DIR)
    provider = FakeProvider(outcomes)
    dispatcher = CallDispatcher(
        database,
        provider,
        config,
        "http://127.0.0.1:8200/webhooks/telephony",
    )
    return database, provider, dispatcher


def test_503_does_not_count_attempt_and_reuses_request_id(tmp_path):
    database, provider, dispatcher = setup_dispatcher(
        tmp_path, ["retry", "accepted"]
    )

    assert dispatcher.dispatch_once()
    assert dispatcher.dispatch_once()

    assert len(provider.requests) == 2
    assert provider.requests[0]["request_id"] == provider.requests[1]["request_id"]

    connection = database.connect()
    try:
        attempts = connection.execute(
            "SELECT MAX(attempts) FROM leads"
        ).fetchone()[0]
        accepted_calls = connection.execute(
            "SELECT COUNT(*) FROM calls WHERE state = 'accepted'"
        ).fetchone()[0]
    finally:
        connection.close()

    assert attempts == 1
    assert accepted_calls == 1


def test_ambiguous_request_is_retried_with_same_idempotency_key(tmp_path):
    _, provider, dispatcher = setup_dispatcher(
        tmp_path, ["unknown", "accepted"]
    )

    assert dispatcher.dispatch_once()
    assert dispatcher.dispatch_once()

    assert len(provider.requests) == 2
    assert provider.requests[0]["request_id"] == provider.requests[1]["request_id"]