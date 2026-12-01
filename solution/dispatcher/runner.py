import json
import uuid
from datetime import datetime

from solution.dispatcher.dispatch import choose_candidate
from solution.dispatcher.provider import Placement
from solution.dispatcher.scheduling import (
    is_in_calling_window,
    next_eligible_time,
)


REQUEST_NAMESPACE = uuid.UUID("ef832a73-49c0-4b6c-a6ef-44670688691f")
OPEN_CALL_STATES = ("reserved", "accepted")


class CallDispatcher:
    def __init__(self, database, provider, config, callback_url):
        self.database = database
        self.provider = provider
        self.config = config
        self.callback_url = callback_url
        self.campaigns = {
            item["campaign_id"]: item for item in config["campaigns"]
        }
        self.tenant_limits = {
            item["tenant_id"]: item["max_concurrent_calls"]
            for item in config["tenants"]
        }

    def dispatch_once(self):
        reservation = self._oldest_reservation()
        if reservation is not None:
            return self._resume_reservation(reservation)

        now = self.provider.get_clock()
        candidate = choose_candidate(self.database, self.config, now)
        if candidate is None:
            return False

        reservation = self._reserve(candidate, now)
        if reservation is None:
            return False

        self._place(reservation)
        return True

    def _oldest_reservation(self):
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT request_id, campaign_id, lead_id, tenant_id, phone,
                       attempt_number, created_at
                FROM calls
                WHERE state = 'reserved'
                ORDER BY created_at, request_id
                LIMIT 1
                """
            ).fetchone()
            return dict(row) if row else None
        finally:
            connection.close()

    def _resume_reservation(self, reservation):
        existing = self.provider.find_call(reservation["request_id"])
        if existing is not None:
            self._record_accepted(reservation["request_id"], existing)
            return True

        now = self.provider.get_clock()
        campaign = self.campaigns[reservation["campaign_id"]]

        connection = self.database.connect()
        try:
            lead = connection.execute(
                """
                SELECT next_action, eligible_at
                FROM leads
                WHERE campaign_id = ? AND lead_id = ?
                """,
                (reservation["campaign_id"], reservation["lead_id"]),
            ).fetchone()
        finally:
            connection.close()

        if lead is None:
            raise RuntimeError("Reserved call has no matching lead")

        eligible_at = (
            datetime.fromisoformat(lead["eligible_at"])
            if lead["eligible_at"]
            else now
        )
        next_time = next_eligible_time(
            eligible_at,
            campaign,
            self.config["regulatory_window"],
        )
        if (
            eligible_at > now
            or next_time > now
            or not is_in_calling_window(
                now, campaign, self.config["regulatory_window"]
            )
        ):
            self._mark_not_placed(reservation["request_id"])
            return True

        self._place(reservation)
        return True

    def _reserve(self, candidate, now):
        campaign_id = candidate["campaign_id"]
        lead_id = candidate["lead_id"]
        campaign = self.campaigns[campaign_id]

        with self.database.transaction() as connection:
            lead = connection.execute(
                """
                SELECT l.phone, l.attempts, l.state, l.eligible_at,
                       c.tenant_id, c.max_attempts
                FROM leads AS l
                JOIN campaigns AS c ON c.campaign_id = l.campaign_id
                WHERE l.campaign_id = ? AND l.lead_id = ?
                """,
                (campaign_id, lead_id),
            ).fetchone()

            if lead is None or lead["state"] != "pending":
                return None
            if lead["attempts"] != candidate["attempts"]:
                return None
            if lead["attempts"] >= lead["max_attempts"]:
                return None

            eligible_at = (
                datetime.fromisoformat(lead["eligible_at"])
                if lead["eligible_at"]
                else now
            )
            if (
                eligible_at > now
                or next_eligible_time(
                    eligible_at, campaign, self.config["regulatory_window"]
                ) > now
                or not is_in_calling_window(
                    now, campaign, self.config["regulatory_window"]
                )
            ):
                return None

            phone = lead["phone"]
            tenant_id = lead["tenant_id"]

            if connection.execute(
                "SELECT 1 FROM dnd_phones WHERE phone = ?",
                (phone,),
            ).fetchone():
                return None

            if connection.execute(
                """
                SELECT 1 FROM calls
                WHERE phone = ? AND state IN ('reserved', 'accepted')
                """,
                (phone,),
            ).fetchone():
                return None

            active_count = connection.execute(
                """
                SELECT COUNT(*) FROM calls
                WHERE tenant_id = ? AND state IN ('reserved', 'accepted')
                """,
                (tenant_id,),
            ).fetchone()[0]
            if active_count >= self.tenant_limits[tenant_id]:
                return None

            attempt_number = lead["attempts"] + 1
            previous = connection.execute(
                """
                SELECT request_id, state FROM calls
                WHERE campaign_id = ? AND lead_id = ? AND attempt_number = ?
                """,
                (campaign_id, lead_id, attempt_number),
            ).fetchone()

            if previous is not None:
                if previous["state"] != "not_placed":
                    return None
                request_id = previous["request_id"]
                connection.execute(
                    """
                    UPDATE calls
                    SET state = 'reserved', created_at = ?,
                        call_sid = NULL, result_json = NULL
                    WHERE request_id = ?
                    """,
                    (now.isoformat(), request_id),
                )
            else:
                request_id = uuid.uuid5(
                    REQUEST_NAMESPACE,
                    f"{campaign_id}:{lead_id}:{attempt_number}",
                ).hex
                connection.execute(
                    """
                    INSERT INTO calls (
                        request_id, campaign_id, lead_id, tenant_id, phone,
                        attempt_number, state, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'reserved', ?)
                    """,
                    (
                        request_id,
                        campaign_id,
                        lead_id,
                        tenant_id,
                        phone,
                        attempt_number,
                        now.isoformat(),
                    ),
                )

            return {
                "request_id": request_id,
                "campaign_id": campaign_id,
                "lead_id": lead_id,
                "tenant_id": tenant_id,
                "phone": phone,
                "attempt_number": attempt_number,
            }

    def _place(self, reservation):
        payload = {
            "request_id": reservation["request_id"],
            "campaign_id": reservation["campaign_id"],
            "lead_id": reservation["lead_id"],
            "phone": reservation["phone"],
            "callback_url": self.callback_url,
        }
        placement = self.provider.place_call(payload)

        if placement.state == "retry":
            self._mark_not_placed(reservation["request_id"])
        elif placement.state == "accepted":
            self._record_accepted(reservation["request_id"], placement.call)
        elif placement.state != "unknown":
            raise RuntimeError(f"Unknown placement state: {placement.state!r}")

    def _mark_not_placed(self, request_id):
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE calls
                SET state = 'not_placed', call_sid = NULL
                WHERE request_id = ? AND state = 'reserved'
                """,
                (request_id,),
            )

    def _record_accepted(self, request_id, provider_call):
        result = provider_call.get("result")
        ended = provider_call.get("state") == "ended" and result is not None
        call_state = "ended" if ended else "accepted"

        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT campaign_id, lead_id, attempt_number, state
                FROM calls WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError(f"Unknown reserved request_id: {request_id}")

            if row["state"] != "ended":
                connection.execute(
                    """
                    UPDATE calls
                    SET state = ?, call_sid = ?, started_at = ?, ended_at = ?,
                        result_json = ?
                    WHERE request_id = ?
                    """,
                    (
                        call_state,
                        provider_call["call_sid"],
                        result.get("started_at") if ended else None,
                        result.get("ended_at") if ended else None,
                        json.dumps(result, sort_keys=True) if ended else None,
                        request_id,
                    ),
                )

            connection.execute(
                """
                UPDATE leads
                SET attempts = CASE
                    WHEN attempts < ? THEN ?
                    ELSE attempts
                END
                WHERE campaign_id = ? AND lead_id = ?
                """,
                (
                    row["attempt_number"],
                    row["attempt_number"],
                    row["campaign_id"],
                    row["lead_id"],
                ),
            )