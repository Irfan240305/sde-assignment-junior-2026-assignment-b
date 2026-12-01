import csv


FINAL_STATES = {"completed", "exhausted", "dnd_blocked"}


def finalize_leads(database):
    with database.transaction() as connection:
        connection.execute(
            """
            UPDATE leads
            SET state = 'exhausted', eligible_at = NULL
            WHERE state = 'pending'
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
            """
        )
        connection.execute(
            """
            UPDATE leads
            SET state = 'dnd_blocked', eligible_at = NULL
            WHERE state = 'pending'
              AND phone IN (SELECT phone FROM dnd_phones)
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
            """
        )


def all_leads_final(database):
    connection = database.connect()
    try:
        unfinished = connection.execute(
            "SELECT COUNT(*) FROM leads WHERE state NOT IN "
            "('completed', 'exhausted', 'dnd_blocked')"
        ).fetchone()[0]
        open_calls = connection.execute(
            "SELECT COUNT(*) FROM calls WHERE state IN ('reserved', 'accepted')"
        ).fetchone()[0]
    finally:
        connection.close()

    return unfinished == 0 and open_calls == 0


def write_final_state(database, output_path):
    connection = database.connect()
    try:
        rows = connection.execute(
            """
            SELECT campaign_id, lead_id, state, attempts,
                   COALESCE(last_status, '') AS last_status,
                   COALESCE(last_disposition, '') AS last_disposition
            FROM leads
            ORDER BY campaign_id, lead_id
            """
        ).fetchall()
        rows = [dict(row) for row in rows]
    finally:
        connection.close()

    if any(row["state"] not in FINAL_STATES for row in rows):
        raise RuntimeError("Cannot write final_state.csv while leads are unfinished")

    with open(output_path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "campaign_id",
                "lead_id",
                "final_state",
                "attempts",
                "last_status",
                "last_disposition",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "campaign_id": row["campaign_id"],
                    "lead_id": row["lead_id"],
                    "final_state": row["state"],
                    "attempts": row["attempts"],
                    "last_status": row["last_status"],
                    "last_disposition": row["last_disposition"],
                }
            )