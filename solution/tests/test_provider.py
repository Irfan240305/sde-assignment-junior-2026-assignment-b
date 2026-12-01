import httpx
import pytest

from solution.dispatcher.provider import (
    Placement,
    Provider,
    ProviderRuleViolation,
)


def make_provider(handler):
    return Provider(
        "http://provider.test",
        transport=httpx.MockTransport(handler),
    )


def test_201_means_call_was_accepted():
    def handler(request):
        return httpx.Response(
            201,
            json={"request_id": "r1", "call_sid": "CA1", "state": "active"},
        )

    provider = make_provider(handler)
    try:
        result = provider.place_call({"request_id": "r1"})
    finally:
        provider.close()

    assert result == Placement(
        "accepted",
        {"request_id": "r1", "call_sid": "CA1", "state": "active"},
    )


def test_503_means_call_was_not_placed():
    def handler(request):
        return httpx.Response(503, json={"error": "service_unavailable"})

    provider = make_provider(handler)
    try:
        result = provider.place_call({"request_id": "r1"})
    finally:
        provider.close()

    assert result == Placement("retry")


def test_504_with_missing_call_is_ambiguous():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(504, json={"error": "upstream_timeout"})
        return httpx.Response(404, json={"error": "not_found"})

    provider = make_provider(handler)
    try:
        result = provider.place_call({"request_id": "r1"})
    finally:
        provider.close()

    assert result == Placement("unknown")


def test_504_finds_call_that_provider_already_placed():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(504, json={"error": "upstream_timeout"})
        return httpx.Response(
            200,
            json={"request_id": "r1", "call_sid": "CA1", "state": "active"},
        )

    provider = make_provider(handler)
    try:
        result = provider.place_call({"request_id": "r1"})
    finally:
        provider.close()

    assert result.state == "accepted"
    assert result.call["call_sid"] == "CA1"


def test_rule_rejection_is_raised_not_hidden():
    def handler(request):
        return httpx.Response(422, json={"error": "outside_calling_window"})

    provider = make_provider(handler)
    try:
        with pytest.raises(ProviderRuleViolation):
            provider.place_call({"request_id": "r1"})
    finally:
        provider.close()