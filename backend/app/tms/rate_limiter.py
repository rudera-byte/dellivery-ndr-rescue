"""Per-tenant 3-lane preemptive token bucket with split health EWMAs and AIMD brownout throttle."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field


@dataclass
class TenantHealthMetrics:
    p_5xx: float = 0.0
    p_429: float = 0.0
    auth_failed: bool = False
    last_request_mono: float = 0.0
    last_probe_mono: float = 0.0
    total_requests: int = 0
    total_5xx: int = 0
    total_429: int = 0
    lane0_inflight: int = 0
    lane1_depth: int = 0
    lane2_depth: int = 0
    lane2_rpm_cap: float = 30.0
    retry_after_until_mono: float = 0.0
    alpha: float = 0.25

    def record_outcome(self, status_code: int | None) -> None:
        now = time.monotonic()
        self.last_request_mono = now
        self.total_requests += 1
        if status_code in (401, 403):
            self.auth_failed = True
            return
        if status_code == 429:
            self.total_429 += 1
            self.p_429 = (1 - self.alpha) * self.p_429 + self.alpha * 1.0
            self.lane2_rpm_cap = max(0.0, self.lane2_rpm_cap * 0.5)
            return
        self.p_429 = (1 - self.alpha) * self.p_429
        if status_code is None or status_code >= 500:
            self.total_5xx += 1
            self.p_5xx = (1 - self.alpha) * self.p_5xx + self.alpha * 1.0
            # AIMD multiplicative decrease: drop Lane 2 immediately on 5xx burst
            self.lane2_rpm_cap = 0.0 if self.p_5xx >= 0.30 else max(0.0, self.lane2_rpm_cap * 0.5)
        else:
            self.p_5xx = (1 - self.alpha) * self.p_5xx
            # AIMD additive increase
            self.lane2_rpm_cap = min(30.0, self.lane2_rpm_cap + 2.0)

    def decay_toward_baseline(self, now: float | None = None) -> None:
        now = now if now is not None else time.monotonic()
        if self.last_request_mono and (now - self.last_request_mono) > 60.0:
            self.p_5xx *= 0.90
            self.p_429 *= 0.90


class TenantRateController:
    """Strict 3-lane preemptive token bucket enforcing <= rpm per tenant using time.monotonic()."""

    def __init__(self, tenant_id: str, rpm: int = 30, burst: float = 1.0):
        self.tenant_id = tenant_id
        self.rpm = rpm
        self.rate_per_sec = rpm / 60.0
        self.capacity = max(1.0, burst)
        self.tokens = self.capacity
        self.last_refill = time.monotonic()
        self.metrics = TenantHealthMetrics(lane2_rpm_cap=float(rpm))
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = max(0.0, now - self.last_refill)
        self.last_refill = now
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_sec)
        self.metrics.decay_toward_baseline(now)

    def set_retry_after(self, seconds: float) -> None:
        if seconds > 0:
            now = time.monotonic()
            self.metrics.retry_after_until_mono = max(
                self.metrics.retry_after_until_mono, now + min(seconds, 60.0)
            )

    def should_probe(self, encrypted_key_present: bool, interval_s: float = 30.0) -> bool:
        m = self.metrics
        if not encrypted_key_present or m.auth_failed:
            return False
        if not (m.lane1_depth > 0 or m.lane2_depth > 0 or m.p_5xx > 0.05):
            return False
        now = time.monotonic()
        return (now - m.last_probe_mono) >= interval_s

    def mark_probed(self) -> None:
        self.metrics.last_probe_mono = time.monotonic()

    async def acquire(self, lane: int, deadline_mono: float | None = None) -> bool:
        """Acquire 1 token. Returns False if deadline expires before a token is available."""
        while True:
            now = time.monotonic()
            if deadline_mono is not None and now >= deadline_mono:
                return False
            wait_s = 0.0
            async with self._lock:
                self._refill()
                now = time.monotonic()
                if now < self.metrics.retry_after_until_mono:
                    wait_s = self.metrics.retry_after_until_mono - now
                elif lane == 2 and (self.metrics.lane0_inflight > 0 or self.metrics.lane2_rpm_cap <= 0.1):
                    wait_s = 0.5
                elif self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return True
                else:
                    wait_s = (1.0 - self.tokens) / self.rate_per_sec
            if deadline_mono is not None:
                rem = deadline_mono - time.monotonic()
                if rem <= 0:
                    return False
                wait_s = min(wait_s, rem)
            await asyncio.sleep(max(0.02, min(wait_s, 1.0)))

    def snapshot(self) -> dict:
        m = self.metrics
        return {
            "tenant_id": self.tenant_id,
            "rpm_limit": self.rpm,
            "tokens_available": round(self.tokens, 2),
            "p_5xx": round(m.p_5xx, 3),
            "p_429": round(m.p_429, 3),
            "auth_failed": m.auth_failed,
            "lane2_rpm_cap": round(m.lane2_rpm_cap, 1),
            "lane0_inflight": m.lane0_inflight,
            "lane1_depth": m.lane1_depth,
            "lane2_depth": m.lane2_depth,
            "total_requests": m.total_requests,
            "total_5xx": m.total_5xx,
            "total_429": m.total_429,
        }


class RateLimiterRegistry:
    def __init__(self, default_rpm: int = 30):
        self.default_rpm = default_rpm
        self._controllers: dict[str, TenantRateController] = {}

    def for_tenant(self, tenant_id: str) -> TenantRateController:
        ctrl = self._controllers.get(tenant_id)
        if ctrl is None:
            ctrl = TenantRateController(tenant_id, rpm=self.default_rpm, burst=1.0)
            self._controllers[tenant_id] = ctrl
        return ctrl

    def all_snapshots(self) -> list[dict]:
        return [c.snapshot() for c in self._controllers.values()]


_registry: RateLimiterRegistry | None = None


def get_rate_registry() -> RateLimiterRegistry:
    global _registry
    if _registry is None:
        _registry = RateLimiterRegistry(default_rpm=30)
    return _registry
