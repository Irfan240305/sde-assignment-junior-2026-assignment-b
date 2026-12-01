from datetime import datetime

from solution.dispatcher.scheduling import (
    candidate_order_key,
    is_in_calling_window,
    next_eligible_time,
)

REGULATORY = {"start": "09:00", "end": "21:00"}
WEEKDAYS = {
    "window": {
        "start": "10:00",
        "end": "19:00",
        "days": ["mon", "tue", "wed", "thu", "fri"],
    }
}


def dt(value):
    return datetime.fromisoformat(value)


def test_calling_window_includes_start_but_excludes_end():
    assert is_in_calling_window(
        dt("2026-11-12T10:00:00+05:30"), WEEKDAYS, REGULATORY
    )
    assert not is_in_calling_window(
        dt("2026-11-12T19:00:00+05:30"), WEEKDAYS, REGULATORY
    )


def test_regulatory_window_limits_campaign_window():
    campaign = {
        "window": {
            "start": "08:00",
            "end": "22:00",
            "days": ["thu"],
        }
    }
    assert not is_in_calling_window(
        dt("2026-11-12T08:30:00+05:30"), campaign, REGULATORY
    )
    assert is_in_calling_window(
        dt("2026-11-12T09:00:00+05:30"), campaign, REGULATORY
    )
    assert not is_in_calling_window(
        dt("2026-11-12T21:00:00+05:30"), campaign, REGULATORY
    )


def test_next_open_skips_weekend_and_excluded_hours():
    result = next_eligible_time(
        dt("2026-11-13T19:30:00+05:30"), WEEKDAYS, REGULATORY
    )
    assert result == dt("2026-11-16T10:00:00+05:30")


def test_next_open_respects_regulatory_start():
    campaign = {
        "window": {
            "start": "08:00",
            "end": "22:00",
            "days": ["thu"],
        }
    }
    result = next_eligible_time(
        dt("2026-11-12T08:00:00+05:30"), campaign, REGULATORY
    )
    assert result == dt("2026-11-12T09:00:00+05:30")


def test_due_candidate_priority():
    candidates = [
        ("fresh", "c1", "l1"),
        ("retry", "c1", "l2"),
        ("callback", "c1", "l3"),
    ]
    ready_at = dt("2026-11-12T12:00:00+05:30")

    ordered = sorted(
        candidates,
        key=lambda item: candidate_order_key(
            item[0], ready_at, item[1], item[2]
        ),
    )
    assert [item[0] for item in ordered] == ["callback", "retry", "fresh"]