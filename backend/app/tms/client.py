"""Async TMS HTTP client with rate-limiting, idempotency headers, and redacted error logging."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.crypto import normalize_digits_len_preserving
from app.tms.rate_limiter import TenantRateController, get_rate_registry

logger = logging.getLogger("dellivery.tms")

_REDACT_HEADER_RE = re.compile(r"tms_[a-zA-Z0-9]+")


def sanitize_error_text(text: str) -> str:
    """Never leak API keys or large request bodies into logs."""
    cleaned = _REDACT_HEADER_RE.sub("tms_***", text or "")
    return cleaned[:240]


@dataclass
class TMSResponse:
    ok: bool
    status_code: int | None
    data: Any
    retry_after: float = 0.0
    error: str | None = None
    is_ambiguous: bool = False  # True on timeout / network drop after request may have been sent


class TMSClient:
    def __init__(
        self,
        tenant_id: str,
        api_key: str,
        base_url: str | None = None,
        rate_controller: TenantRateController | None = None,
        http_client: httpx.AsyncClient | None = None,
    ):
        s = get_settings()
        self.tenant_id = tenant_id
        self._api_key = api_key
        self.base_url = (base_url or s.tms_base_url).rstrip("/")
        self.ctrl = rate_controller or get_rate_registry().for_tenant(tenant_id)
        self._external_client = http_client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        lane: int = 0,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        deadline_mono: float | None = None,
        timeout_s: float = 8.0,
        pre_send_guard: Any | None = None,
    ) -> TMSResponse:
        if lane == 0:
            self.ctrl.metrics.lane0_inflight += 1
        try:
            acquired = await self.ctrl.acquire(lane, deadline_mono=deadline_mono)
            if not acquired:
                return TMSResponse(False, None, None, error="deadline_exceeded_waiting_for_token")

            # Wire-time guard immediately post-token-bucket acquisition
            if pre_send_guard is not None:
                allowed, reason = await pre_send_guard()
                if not allowed:
                    return TMSResponse(False, None, None, error=reason or "pre_send_blocked")

            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            }
            if idempotency_key:
                headers["Idempotency-Key"] = idempotency_key

            url = f"{self.base_url}{path}"
            try:
                if self._external_client is not None:
                    resp = await self._external_client.request(
                        method, url, params=params, json=json_body, headers=headers, timeout=timeout_s
                    )
                else:
                    async with httpx.AsyncClient(timeout=timeout_s) as client:
                        resp = await client.request(
                            method, url, params=params, json=json_body, headers=headers
                        )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                self.ctrl.metrics.record_outcome(None)
                logger.warning("TMS %s %s ambiguous failure: %s", method, path, sanitize_error_text(str(exc)))
                return TMSResponse(
                    False,
                    None,
                    None,
                    error=sanitize_error_text(type(exc).__name__),
                    is_ambiguous=(method.upper() != "GET"),
                )

            sc = resp.status_code
            self.ctrl.metrics.record_outcome(sc)
            retry_after = 0.0
            if sc == 429:
                ra = resp.headers.get("Retry-After", "2")
                try:
                    retry_after = float(ra)
                except ValueError:
                    retry_after = 2.0
                self.ctrl.set_retry_after(retry_after)

            try:
                data = resp.json() if resp.content else {}
            except Exception:
                data = {"raw": sanitize_error_text(resp.text)}

            ok = 200 <= sc < 300
            err = None if ok else sanitize_error_text(str(data.get("error") or data.get("detail") or f"HTTP {sc}") if isinstance(data, dict) else f"HTTP {sc}")
            return TMSResponse(ok=ok, status_code=sc, data=data, retry_after=retry_after, error=err)
        finally:
            if lane == 0:
                self.ctrl.metrics.lane0_inflight = max(0, self.ctrl.metrics.lane0_inflight - 1)

    async def get_ndr_page(
        self, status: str = "open", page: int = 1, per_page: int = 50, lane: int = 2
    ) -> TMSResponse:
        return await self._request(
            "GET",
            "/v1/ndr",
            lane=lane,
            params={"status": status, "page": page, "per_page": per_page},
        )

    async def get_ndr_by_awb(self, awb: str, status: str = "open", lane: int = 0) -> TMSResponse:
        return await self._request(
            "GET", "/v1/ndr", lane=lane, params={"awb": awb, "status": status}
        )

    async def get_shipment(self, awb: str, lane: int = 0) -> TMSResponse:
        return await self._request("GET", f"/v1/shipments/{awb}", lane=lane)

    async def get_pincode(self, pincode: str, lane: int = 0) -> TMSResponse:
        clean = normalize_digits_len_preserving(pincode).replace(" ", "")
        return await self._request("GET", f"/v1/pincodes/{clean}", lane=lane)

    async def register_webhook(self, url: str, lane: int = 2) -> TMSResponse:
        return await self._request("POST", "/v1/webhooks", lane=lane, json_body={"url": url})

    async def create_sandbox_ndr(
        self, reason_code: str, language: str = "en", customer_name: str = "Demo Customer"
    ) -> TMSResponse:
        return await self._request(
            "POST",
            "/v1/sandbox/ndr",
            lane=0,
            json_body={
                "reason_code": reason_code,
                "language": language,
                "customer_name": customer_name,
            },
        )

    async def post_action(
        self,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str,
        *,
        lane: int = 0,
        deadline_mono: float | None = None,
        pre_send_guard: Any | None = None,
    ) -> TMSResponse:
        # Ensure pincode / numeric string fields serialize as ASCII digits
        clean_payload = dict(payload)
        if "pincode" in clean_payload and isinstance(clean_payload["pincode"], str):
            clean_payload["pincode"] = normalize_digits_len_preserving(clean_payload["pincode"]).replace(" ", "")
        return await self._request(
            "POST",
            endpoint,
            lane=lane,
            json_body=clean_payload,
            idempotency_key=idempotency_key,
            deadline_mono=deadline_mono,
            pre_send_guard=pre_send_guard,
        )
