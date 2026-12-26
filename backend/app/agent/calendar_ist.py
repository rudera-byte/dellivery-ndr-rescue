"""Frozen-IST Sunday-shift calendar solver (today..+3 days, never Sunday, midnight-safe)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

SLOT_END_HOUR = {
    "morning": 12,
    "afternoon": 17,
    "evening": 21,
}

DAY_PATTERNS = [
    (0, re.compile(r"\b(today|aaj|आज|இன்று|inru)\b", re.IGNORECASE)),
    (2, re.compile(r"\b(day\s+after(?:\s+tomorrow)?|parso|parson|परसों|நாளை\s+மறுநாள்|naalai\s+marunaal)\b", re.IGNORECASE)),
    (1, re.compile(r"\b(tomorrow|kal|कल|நாளை|naalai)\b", re.IGNORECASE)),
    (3, re.compile(r"\b(in\s+3\s+days|3\s+din\s+baad|तीन\s+दिन\s+बाद)\b", re.IGNORECASE)),
]

SLOT_PATTERNS = [
    ("morning", re.compile(r"\b(morning|subah|savere|सुबह|காலை|kaalai|am\b|9\s*am|10\s*am|11\s*am)", re.IGNORECASE)),
    ("afternoon", re.compile(r"\b(afternoon|dopahar|dopehar|दोपहर|மதியம்|madhiyam|12\s*pm|1\s*pm|2\s*pm|3\s*pm)", re.IGNORECASE)),
    ("evening", re.compile(r"\b(evening|shaam|sham|शाम|மாலை|maalai|4\s*pm|5\s*pm|6\s*pm|7\s*pm|night|raat)", re.IGNORECASE)),
]


def now_ist() -> datetime:
    return datetime.now(IST)


@dataclass
class ResolvedDate:
    target_date: str  # YYYY-MM-DD frozen in IST
    requested_offset: int
    effective_offset: int
    shifted_from_sunday: bool = False
    shift_direction: str | None = None  # 'forward' | 'backward'


def extract_day_offset(text: str) -> int | None:
    for offset, pat in DAY_PATTERNS:
        if pat.search(text or ""):
            return offset
    return None


def extract_slot(text: str) -> str | None:
    for slot, pat in SLOT_PATTERNS:
        if pat.search(text or ""):
            return slot
    return None


def resolve_ist_date(requested_offset: int, ref_now: datetime | None = None) -> ResolvedDate:
    """
    Resolve requested day_offset (0..3) into a concrete non-Sunday IST YYYY-MM-DD date.
    - offset 0,1,2 landing on Sunday -> shift forward to Monday (effective_offset + 1 <= 3)
    - offset 3 (e.g. Thursday -> Sunday) landing on Sunday -> shift backward to Saturday (effective_offset = 2)
    """
    now = ref_now.astimezone(IST) if ref_now else now_ist()
    today = now.date()
    clamped = max(0, min(3, int(requested_offset)))
    target = today + timedelta(days=clamped)
    shifted = False
    direction = None
    if target.weekday() == 6:  # Sunday
        shifted = True
        if clamped == 3:
            target = target - timedelta(days=1)  # Saturday (offset=2)
            direction = "backward"
        else:
            target = target + timedelta(days=1)  # Monday (offset+1 <= 3)
            direction = "forward"
    return ResolvedDate(
        target_date=target.isoformat(),
        requested_offset=requested_offset,
        effective_offset=(target - today).days,
        shifted_from_sunday=shifted,
        shift_direction=direction,
    )


def validate_frozen_date_at_commit(
    target_date_str: str, slot: str, ref_now: datetime | None = None
) -> tuple[bool, str]:
    """
    Re-validate frozen YYYY-MM-DD at WRITING_TMS commit time to catch IST midnight rollover
    and elapsed slots on today (offset=0).
    Returns (is_valid, reason).
    """
    now = ref_now.astimezone(IST) if ref_now else now_ist()
    try:
        target = date.fromisoformat(target_date_str)
    except ValueError:
        return False, "invalid_date"
    offset = (target - now.date()).days
    if offset < 0:
        return False, "midnight_past_date"
    if offset > 3:
        return False, "beyond_3_days"
    if target.weekday() == 6:
        return False, "sunday_closed"
    if offset == 0:
        end_hour = SLOT_END_HOUR.get(slot, 21)
        if now.hour >= end_hour:
            return False, "slot_elapsed_today"
    return True, "ok"


def next_valid_ist_date_from_today(ref_now: datetime | None = None) -> ResolvedDate:
    """Return earliest non-Sunday date >= today IST (used when reverting past-midnight 'aaj')."""
    now = ref_now.astimezone(IST) if ref_now else now_ist()
    return resolve_ist_date(0 if now.date().weekday() != 6 else 1, ref_now=now)
