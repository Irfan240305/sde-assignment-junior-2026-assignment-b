from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
PRIORITY = {"callback": 0, "retry": 1, "fresh": 2}


def _aware_ist(moment):
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Datetime must include a timezone")
    return moment.astimezone(IST)


def _window(campaign, regulatory):
    campaign_window = campaign["window"]
    start = max(
        time.fromisoformat(campaign_window["start"]),
        time.fromisoformat(regulatory["start"]),
    )
    end = min(
        time.fromisoformat(campaign_window["end"]),
        time.fromisoformat(regulatory["end"]),
    )
    if start >= end:
        raise ValueError("Campaign and regulatory windows do not overlap")

    days = set(campaign_window["days"])
    invalid = days.difference(DAYS)
    if invalid:
        raise ValueError(f"Invalid campaign weekdays: {sorted(invalid)}")
    if not days:
        raise ValueError("Campaign must allow at least one weekday")

    return start, end, days


def is_in_calling_window(moment, campaign, regulatory):
    """Check both calling windows in IST; the end time is exclusive."""
    local = _aware_ist(moment)
    start, end, days = _window(campaign, regulatory)
    local_time = local.timetz().replace(tzinfo=None)

    return DAYS[local.weekday()] in days and start <= local_time < end


def next_eligible_time(not_before, campaign, regulatory):
    """Return the next instant inside both calling windows."""
    local = _aware_ist(not_before)
    start, end, days = _window(campaign, regulatory)

    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        if DAYS[day.weekday()] not in days:
            continue

        opening = datetime.combine(day, start, tzinfo=IST)
        closing = datetime.combine(day, end, tzinfo=IST)
        candidate = max(local, opening)
        if candidate < closing:
            return candidate

    raise ValueError("No eligible time found in the next seven days")


def candidate_order_key(kind, eligible_at, campaign_id, lead_id):
    """Sort eligible candidates: callbacks, retries, then fresh leads."""
    if kind not in PRIORITY:
        raise ValueError(f"Unknown candidate kind: {kind!r}")

    return (
        PRIORITY[kind],
        _aware_ist(eligible_at),
        campaign_id,
        lead_id,
    )