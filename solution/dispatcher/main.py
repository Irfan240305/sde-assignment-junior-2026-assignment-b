from pathlib import Path
import threading
import time

import httpx
import uvicorn

from solution.dispatcher.database import Database
from solution.dispatcher.final_state import (
    all_leads_final,
    finalize_leads,
    write_final_state,
)
from solution.dispatcher.fixtures import load_and_seed
from solution.dispatcher.provider import Provider
from solution.dispatcher.recovery import reconcile_ended_calls
from solution.dispatcher.runner import CallDispatcher
from solution.dispatcher.webhooks import create_webhook_app


ROOT = Path(__file__).resolve().parents[2]
PROVIDER_URL = "http://127.0.0.1:8099"
WEBHOOK_HOST = "127.0.0.1"
WEBHOOK_PORT = 8200


def start_webhook_server(app):
    thread = threading.Thread(
        target=uvicorn.run,
        kwargs={
            "app": app,
            "host": WEBHOOK_HOST,
            "port": WEBHOOK_PORT,
            "log_level": "warning",
        },
        daemon=True,
    )
    thread.start()

    deadline = time.monotonic() + 10
    with httpx.Client(timeout=0.5) as client:
        while time.monotonic() < deadline:
            try:
                response = client.get(
                    f"http://{WEBHOOK_HOST}:{WEBHOOK_PORT}/health"
                )
                response.raise_for_status()
                return thread
            except (httpx.ConnectError, httpx.TimeoutException):
                time.sleep(0.1)

    raise RuntimeError("Webhook server did not start on port 8200")


def main():
    fixtures_dir = ROOT / "assignment-b-workflow" / "fixtures"
    database = Database(ROOT / "dispatcher.sqlite3")
    config = load_and_seed(database, fixtures_dir)
    provider = Provider(PROVIDER_URL)

    try:
        app = create_webhook_app(database, config)
        start_webhook_server(app)

        dispatcher = CallDispatcher(
            database,
            provider,
            config,
            f"http://{WEBHOOK_HOST}:{WEBHOOK_PORT}/webhooks/telephony",
        )

        while True:
            reconcile_ended_calls(
                database,
                provider,
                config["retry_policy"],
            )
            finalize_leads(database)

            if all_leads_final(database):
                output = ROOT / "final_state.csv"
                write_final_state(database, output)
                print(f"Finished. Wrote {output}")
                return

            if not dispatcher.dispatch_once():
                time.sleep(0.1)
    finally:
        provider.close()


if __name__ == "__main__":
    main()