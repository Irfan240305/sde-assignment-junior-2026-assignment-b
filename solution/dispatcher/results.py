import hashlib
import hmac
import json
from datetime import datetime, timedelta


TERMINAL_DISPOSITIONS = {
    "interested",
    "not_interested",
    "wrong_number",
    "dnd",
}
RETRY_STATUSES = {"no_answer", "busy", "failed"}


def signature_is_valid(raw_body, signature, secret):
    if not signature:
        return False

    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _parse_aware_datetime(value, field_name):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty datetime string")

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Invalid datetime in {field_name}") from exc

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone")
    return parsed


def apply_result(database, result, retry_policy):
    required = (
        "event",
        "call_sid",
        "request_id",
        "tenant_id",
        "campaign_id",
        "lead_id",
        "phone",
        "status",
        "ended_at",
    )
    missing = [field for field in required if not result.get(field)]
    if missing:
        raise ValueError(f"Missing result fields: {', '.join(missing)}")
    if result["event"] != "call.completed":
        raise ValueError("Unsupported webhook event")

    status = result["status"]
    disposition = result.get("disposition")
    ended_at = _parse_aware_datetime(result["ended_at"], "ended_at")

    if status == "completed":
        if not isinstance(disposition, str) or not disposition:
            raise ValueError("Completed calls must include a disposition")
        if disposition == "callback_requested":
            callback_at = _parse_aware_datetime(
                result.get("callback_at"), "callback_at"
            )
        elif disposition not in TERMINAL_DISPOSITIONS:
            raise ValueError(f"Unsupported disposition: {disposition!r}")
    elif status in RETRY_STATUSES:
        if disposition is not None:
            raise ValueError("Unanswered calls must not include a disposition")
    else:
        raise ValueError(f"Unsupported call status: {status!r}")

    canonical = json.dumps(result, sort_keys=True, separators=(",", ":"))
    payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    with database.transaction() as connection:
        call = connection.execute(
            """
            SELECT campaign_id, lead_id, tenant_id, phone, attempt_number,
                   call_sid
            FROM calls
            WHERE request_id = ?
            """,
            (result["request_id"],),
        ).fetchone()

        if call is None:
            raise LookupError(f"Unknown request_id: {result['request_id']}")

        expected = (
            call["campaign_id"],
            call["lead_id"],
            call["tenant_id"],
            call["phone"],
        )
        received = (
            result["campaign_id"],
            result["lead_id"],
            result["tenant_id"],
            result["phone"],
        )
        if expected != received:
            raise ValueError("Webhook identity does not match the reserved call")
        if call["call_sid"] and call["call_sid"] != result["call_sid"]:
            raise ValueError("Webhook call_sid does not match the reserved call")

        existing_event = connection.execute(
            "SELECT payload_hash FROM webhook_events WHERE request_id = ?",
            (result["request_id"],),
        ).fetchone()
        if existing_event:
            if existing_event["payload_hash"] == payload_hash:
                return False
            raise ValueError("Conflicting webhook payload for request_id")

        connection.execute(
            """
            INSERT INTO webhook_events (request_id, payload_hash, received_at)
            VALUES (?, ?, ?)
            """,
            (result["request_id"], payload_hash, ended_at.isoformat()),
        )
        connection.execute(
            """
            UPDATE calls
            SET state = 'ended', call_sid = ?, started_at = ?, ended_at = ?,
                result_json = ?
            WHERE request_id = ?
            """,
            (
                result["call_sid"],
                result.get("started_at"),
                ended_at.isoformat(),
                canonical,
                result["request_id"],
            ),
        )

        lead = connection.execute(
            """
            SELECT l.attempts, c.max_attempts
            FROM leads AS l
            JOIN campaigns AS c ON c.campaign_id = l.campaign_id
            WHERE l.campaign_id = ? AND l.lead_id = ?
            """,
            (call["campaign_id"], call["lead_id"]),
        ).fetchone()
        if lead is None:
            raise LookupError("Webhook call has no matching lead")

        attempts = max(lead["attempts"], call["attempt_number"])

        if status == "completed" and disposition in TERMINAL_DISPOSITIONS:
            state = "completed"
            next_action = "fresh"
            eligible_at = None
            callback_at_value = None
        elif status == "completed":
            state = "pending"
            next_action = "callback"
            eligible_at = callback_at.isoformat()
            callback_at_value = callback_at.isoformat()
        else:
            wait_minutes = retry_policy[f"{status}_minutes"]
            retry_at = ended_at + timedelta(minutes=wait_minutes)
            if attempts >= lead["max_attempts"]:
                state = "exhausted"
                next_action = "retry"
                eligible_at = None
            else:
                state = "pending"
                next_action = "retry"
                eligible_at = retry_at.isoformat()
            callback_at_value = None

        connection.execute(
            """
            UPDATE leads
            SET attempts = ?, state = ?, next_action = ?, eligible_at = ?,
                callback_at = ?, last_status = ?, last_disposition = ?
            WHERE campaign_id = ? AND lead_id = ?
            """,
            (
                attempts,
                state,
                next_action,
                eligible_at,
                callback_at_value,
                status,
                disposition or "",
                call["campaign_id"],
                call["lead_id"],
            ),
        )

        if status == "completed" and disposition == "dnd":
            connection.execute(
                """
                INSERT INTO dnd_phones (phone, dnd_at)
                VALUES (?, ?)
                ON CONFLICT(phone) DO NOTHING
                """,
                (result["phone"], ended_at.isoformat()),
            )
            connection.execute(
                """
                UPDATE leads
                SET state = 'exhausted', eligible_at = NULL
                WHERE phone = ? AND state = 'pending'
                  AND attempts >= (
                      SELECT max_attempts FROM campaigns
                      WHERE campaigns.campaign_id = leads.campaign_id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM calls
                      WHERE calls.campaign_id = leads.campaign_id
                        AND calls.lead_id = leads.lead_id
                        AND calls.state IN ('reserved', 'accepted')
                  )
                """,
                (result["phone"],),
            )
            connection.execute(
                """
                UPDATE leads
                SET state = 'dnd_blocked', eligible_at = NULL
                WHERE phone = ? AND state = 'pending'
                  AND attempts < (
                      SELECT max_attempts FROM campaigns
                      WHERE campaigns.campaign_id = leads.campaign_id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM calls
                      WHERE calls.campaign_id = leads.campaign_id
                        AND calls.lead_id = leads.lead_id
                        AND calls.state IN ('reserved', 'accepted')
                  )
                """,
                (result["phone"],),
            )

    return True