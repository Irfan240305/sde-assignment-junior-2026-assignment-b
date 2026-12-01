import csv
import json
from pathlib import Path

from solution.dispatcher.database import Database


def load_and_seed(database: Database, fixtures_dir):
    fixtures_path = Path(fixtures_dir)
    config_path = fixtures_path / "campaigns.json"

    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)

    tenants = {}
    for tenant in config.get("tenants", []):
        tenant_id = tenant.get("tenant_id")
        if not tenant_id or tenant_id in tenants:
            raise ValueError(f"Missing or duplicate tenant_id: {tenant_id!r}")
        tenants[tenant_id] = tenant

    campaigns = {}
    leads_by_campaign = {}

    for campaign in config.get("campaigns", []):
        campaign_id = campaign.get("campaign_id")
        tenant_id = campaign.get("tenant_id")
        max_attempts = campaign.get("max_attempts")
        filename = campaign.get("leads_file")

        if not campaign_id or campaign_id in campaigns:
            raise ValueError(f"Missing or duplicate campaign_id: {campaign_id!r}")
        if tenant_id not in tenants:
            raise ValueError(f"Unknown tenant {tenant_id!r} in campaign {campaign_id!r}")
        if not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError(f"Invalid max_attempts for campaign {campaign_id!r}")
        if not filename or Path(filename).name != filename:
            raise ValueError(f"Invalid leads_file for campaign {campaign_id!r}")

        csv_path = fixtures_path / filename
        with csv_path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames or not {"lead_id", "phone"}.issubset(reader.fieldnames):
                raise ValueError(f"{filename} must contain lead_id and phone columns")

            rows = []
            seen_leads = set()
            for row in reader:
                lead_id = (row.get("lead_id") or "").strip()
                phone = (row.get("phone") or "").strip()

                if not lead_id or not phone:
                    raise ValueError(f"Blank lead_id or phone in {filename}")
                if lead_id in seen_leads:
                    raise ValueError(f"Duplicate lead_id {lead_id!r} in {filename}")

                seen_leads.add(lead_id)
                rows.append((lead_id, phone))

        campaigns[campaign_id] = campaign
        leads_by_campaign[campaign_id] = rows

    if not campaigns:
        raise ValueError("No campaigns found in campaigns.json")

    with database.transaction() as connection:
        for campaign_id, campaign in campaigns.items():
            tenant_id = campaign["tenant_id"]
            config_json = json.dumps(campaign, sort_keys=True, separators=(",", ":"))

            connection.execute(
                """
                INSERT OR IGNORE INTO campaigns
                    (campaign_id, tenant_id, max_attempts, config_json)
                VALUES (?, ?, ?, ?)
                """,
                (
                    campaign_id,
                    tenant_id,
                    campaign["max_attempts"],
                    config_json,
                ),
            )

            stored_campaign = connection.execute(
                "SELECT tenant_id, max_attempts, config_json "
                "FROM campaigns WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()

            expected_campaign = (
                tenant_id,
                campaign["max_attempts"],
                config_json,
            )
            actual_campaign = (
                stored_campaign["tenant_id"],
                stored_campaign["max_attempts"],
                stored_campaign["config_json"],
            )
            if actual_campaign != expected_campaign:
                raise ValueError(
                    f"Stored campaign {campaign_id!r} differs from fixture configuration"
                )

            for lead_id, phone in leads_by_campaign[campaign_id]:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO leads (campaign_id, lead_id, phone)
                    VALUES (?, ?, ?)
                    """,
                    (campaign_id, lead_id, phone),
                )

                stored_lead = connection.execute(
                    "SELECT phone FROM leads WHERE campaign_id = ? AND lead_id = ?",
                    (campaign_id, lead_id),
                ).fetchone()
                if stored_lead["phone"] != phone:
                    raise ValueError(
                        f"Stored phone differs for lead {campaign_id}/{lead_id}"
                    )

            stored_ids = {
                row["lead_id"]
                for row in connection.execute(
                    "SELECT lead_id FROM leads WHERE campaign_id = ?",
                    (campaign_id,),
                )
            }
            expected_ids = {
                lead_id for lead_id, _ in leads_by_campaign[campaign_id]
            }
            if stored_ids != expected_ids:
                raise ValueError(
                    f"Stored lead list differs from fixtures for {campaign_id!r}"
                )

        stored_campaign_ids = {
            row["campaign_id"]
            for row in connection.execute("SELECT campaign_id FROM campaigns")
        }
        if stored_campaign_ids != set(campaigns):
            raise ValueError("Stored campaign list differs from campaigns.json")

    return config