from collections import Counter
from datetime import datetime

from solution.dispatcher.scheduling import (
    candidate_order_key,
    is_in_calling_window,
    next_eligible_time,
)


def choose_candidate(database, config, now: datetime):
    campaigns = {item["campaign_id"]: item for item in config["campaigns"]}
    tenant_limits = {
        item["tenant_id"]: item["max_concurrent_calls"]
        for item in config["tenants"]
    }

    connection = database.connect()
    try:
        leads = connection.execute(
            """
            SELECT l.*, c.tenant_id, c.max_attempts
            FROM leads AS l
            JOIN campaigns AS c ON c.campaign_id = l.campaign_id
            WHERE l.state = 'pending'
            """
        ).fetchall()

        open_calls = connection.execute(
            """
            SELECT campaign_id, lead_id, tenant_id, phone
            FROM calls
            WHERE state IN ('reserved', 'accepted')
            """
        ).fetchall()

        dnd_phones = {
            row["phone"]
            for row in connection.execute("SELECT phone FROM dnd_phones")
        }
    finally:
        connection.close()

    active_tenants = Counter(row["tenant_id"] for row in open_calls)
    active_phones = {row["phone"] for row in open_calls}
    active_leads = {
        (row["campaign_id"], row["lead_id"])
        for row in open_calls
    }

    ready = []
    for lead in leads:
        campaign_id = lead["campaign_id"]
        lead_id = lead["lead_id"]
        phone = lead["phone"]
        tenant_id = lead["tenant_id"]
        campaign = campaigns[campaign_id]

        if lead["attempts"] >= lead["max_attempts"]:
            continue
        if phone in dnd_phones or phone in active_phones:
            continue
        if (campaign_id, lead_id) in active_leads:
            continue
        if active_tenants[tenant_id] >= tenant_limits[tenant_id]:
            continue

        eligible_at = (
            datetime.fromisoformat(lead["eligible_at"])
            if lead["eligible_at"]
            else now
        )
        if eligible_at > now:
            continue

        next_time = next_eligible_time(
            eligible_at,
            campaign,
            config["regulatory_window"],
        )
        if next_time > now:
            continue
        if not is_in_calling_window(
            now,
            campaign,
            config["regulatory_window"],
        ):
            continue

        item = dict(lead)
        ready.append(
            (
                candidate_order_key(
                    lead["next_action"],
                    eligible_at,
                    campaign_id,
                    lead_id,
                ),
                item,
            )
        )

    if not ready:
        return None

    ready.sort(key=lambda entry: entry[0])
    return ready[0][1]