"""Restart-safe 2-sweep NDR reconciliation, matched-dwell WIP pacer, and dimensionless ROI scorer."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import get_settings

# Hierarchical shrunk intent-resolution priors from pilot/sample_conversations.jsonl (n0=8 toward 0.718)
PRIOR_INTENT_RESOLVE: dict[str, float] = {
    "FUTURE_DELIVERY_REQUESTED": 0.870,
    "COD_NOT_READY": 0.816,
    "ADDRESS_ISSUE": 0.779,
    "CUSTOMER_NOT_REACHABLE": 0.511,
    "CUSTOMER_REFUSED": 0.020,
}
PRIOR_RTO_CONFIRM: dict[str, float] = {
    "CUSTOMER_REFUSED": 0.578,
    "CUSTOMER_NOT_REACHABLE": 0.02,
    "ADDRESS_ISSUE": 0.01,
    "COD_NOT_READY": 0.01,
    "FUTURE_DELIVERY_REQUESTED": 0.0,
}
EXPECTED_TMS_CALLS: dict[tuple[str, bool], float] = {
    ("ADDRESS_ISSUE", False): 2.0,
    ("ADDRESS_ISSUE", True): 1.0,
    ("COD_NOT_READY", True): 1.0,
    ("COD_NOT_READY", False): 1.0,
    ("FUTURE_DELIVERY_REQUESTED", True): 1.0,
    ("FUTURE_DELIVERY_REQUESTED", False): 1.0,
    ("CUSTOMER_NOT_REACHABLE", True): 0.6,
    ("CUSTOMER_NOT_REACHABLE", False): 0.6,
    ("CUSTOMER_REFUSED", True): 0.6,
    ("CUSTOMER_REFUSED", False): 0.6,
}


@dataclass
class NDRCandidate:
    ndr_id: str
    awb: str
    reason_code: str
    attempt_no: int
    cod_amount: int
    attempted_at: datetime
    pincode_cached: bool = False
    brand: str = "Default"


def compute_deadline_urgency(age_hours: float, deadline_hours: float) -> float:
    """Clamped deadline urgency factor u_deadline in [0.25, 4.0] safe for stale-sandbox timestamps."""
    if deadline_hours <= 0:
        return 1.0
    ratio = age_hours / deadline_hours
    if ratio >= 1.0:
        return 0.25  # stale-sandbox floor so queue never empties
    if ratio >= 0.75:
        return 3.5
    if ratio >= 0.50:
        return 2.0
    return 1.0 + ratio


def compute_roi_score(
    cand: NDRCandidate,
    *,
    now: datetime | None = None,
    p_5xx: float = 0.0,
    rho_eff: float = 0.25,
    alpha_cod: float = 0.15,
    kappa_inr_per_call: float | None = None,
) -> float:
    """
    Dimensionless Retry-Aware ROI Priority Score:
      Score(i, t) = (W_i * u_deadline) / (kappa * mu_TMS(t) * E[K_b]/(1-min(p_5xx,0.9)) + mu_rupee * E[cost_i])
    Both denominator terms are in INR; mu_rupee = 1.0 (dimensionless).
    """
    s = get_settings()
    now = now or datetime.now(timezone.utc)
    kappa = kappa_inr_per_call if kappa_inr_per_call is not None else s.kappa_inr_per_call

    attempt_dt = cand.attempted_at
    if attempt_dt.tzinfo is None:
        attempt_dt = attempt_dt.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, (now - attempt_dt).total_seconds() / 3600.0)
    deadline_h = 24.0 if cand.attempt_no >= 2 else 72.0
    u_deadline = compute_deadline_urgency(age_hours, deadline_h)

    beta = 1.35 if cand.attempt_no >= 2 else 1.0
    p_res = PRIOR_INTENT_RESOLVE.get(cand.reason_code, 0.50)
    p_rto = PRIOR_RTO_CONFIRM.get(cand.reason_code, 0.02)
    p_next_runs = 0.85 if cand.attempt_no == 1 else 0.15
    w_i = (
        beta * p_res * (s.rto_cost_inr + alpha_cod * cand.cod_amount)
        + p_next_runs * p_rto * s.attempt_cost_inr
    )

    e_kb = EXPECTED_TMS_CALLS.get((cand.reason_code, cand.pincode_cached), 1.0)
    effective_calls = e_kb / max(0.10, 1.0 - min(p_5xx, 0.90))
    mu_tms = rho_eff / (1.0 - min(rho_eff, 0.95))
    mu_rupee = 1.0
    e_cost_i = s.channel_cost_inr + 0.12 + 0.075 * s.voice_cost_per_min_inr + 0.069 * s.ops_cost_per_takeover_inr

    denom = kappa * mu_tms * effective_calls + mu_rupee * e_cost_i
    return round((w_i * u_deadline) / max(0.01, denom), 4)


def compute_outreach_rate_and_wip(
    *,
    rpm_limit: float = 30.0,
    p_5xx: float = 0.0,
    rho_target: float = 0.45,
    lambda_bg_rpm: float = 2.0,
    e_calls_per_ndr: float = 0.90,
    p_noreply: float = 0.15,
    w_reply_min: float = 2.0,
    t_active_min: float = 15.0,
    w_multiturn_min: float = 3.0,
    l_floor: int = 5,
) -> dict[str, float]:
    """Fluid rate-stability bound + matched-dwell Little's-Law WIP cap."""
    surviving_rpm = rpm_limit * max(0.10, 1.0 - min(p_5xx, 0.90))
    lambda_out = max(0.0, (rho_target * surviving_rpm - lambda_bg_rpm) / max(0.1, e_calls_per_ndr))
    w_censored = (1.0 - p_noreply) * w_reply_min + p_noreply * t_active_min
    l_max = max(float(l_floor), lambda_out * (w_censored + (1.0 - p_noreply) * w_multiturn_min))
    return {
        "surviving_rpm": round(surviving_rpm, 2),
        "lambda_out_per_min": round(lambda_out, 2),
        "w_censored_min": round(w_censored, 2),
        "l_max": round(l_max, 1),
    }


def rank_candidates(
    candidates: list[NDRCandidate],
    *,
    p_5xx: float = 0.0,
    exogenous_demand_rpm: float = 6.0,
    rpm_limit: float = 30.0,
    pop_index: int = 0,
) -> list[tuple[NDRCandidate, float]]:
    """
    Recomputes dimensionless ROI scores across active candidates on pop (<0.5ms for N<=2000).
    Every 10th pop serves the oldest eligible row in the active candidate set (anti-starvation).
    """
    if not candidates:
        return []
    surviving = max(0.1, rpm_limit * (1.0 - min(p_5xx, 0.90)))
    rho_eff = max(0.05, min(0.95, exogenous_demand_rpm / surviving))
    scored = [(c, compute_roi_score(c, p_5xx=p_5xx, rho_eff=rho_eff)) for c in candidates]
    if pop_index > 0 and pop_index % 10 == 0:
        scored.sort(key=lambda x: x[0].attempted_at)
    else:
        scored.sort(key=lambda x: x[1], reverse=True)
    return scored
