from dataclasses import dataclass
from datetime import datetime

import httpx


@dataclass(frozen=True)
class Placement:
    state: str
    call: dict | None = None


class ProviderRuleViolation(RuntimeError):
    pass


class Provider:
    def __init__(self, base_url, timeout=10.0, transport=None):
        self._client = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            timeout=timeout,
            transport=transport,
        )

    def close(self):
        self._client.close()

    def get_clock(self):
        response = self._client.get("/v1/clock")
        response.raise_for_status()
        return datetime.fromisoformat(response.json()["sim_now"])

    def find_call(self, request_id):
        response = self._client.get(
            "/v1/calls",
            params={"request_id": request_id},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def get_call(self, call_sid):
        response = self._client.get(f"/v1/calls/{call_sid}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def place_call(self, payload):
        try:
            response = self._client.post("/v1/calls", json=payload)
        except (httpx.TimeoutException, httpx.NetworkError):
            existing = self.find_call(payload["request_id"])
            if existing is not None:
                return Placement("accepted", existing)
            return Placement("unknown")

        if response.status_code in (200, 201):
            return Placement("accepted", response.json())

        if response.status_code == 503:
            return Placement("retry")

        if response.status_code == 504:
            existing = self.find_call(payload["request_id"])
            if existing is not None:
                return Placement("accepted", existing)
            return Placement("unknown")

        if response.status_code in (409, 422, 429):
            raise ProviderRuleViolation(
                f"Provider rejected call with HTTP {response.status_code}: "
                f"{response.text}"
            )

        response.raise_for_status()
        raise RuntimeError(
            f"Unexpected provider response: HTTP {response.status_code}"
        )