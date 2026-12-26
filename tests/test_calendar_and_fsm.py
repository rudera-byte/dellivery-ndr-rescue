"""Unit tests for Engine B (IST Sunday-shift calendar, STOP lookbehinds, FSM invariants)."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent.calendar_ist import resolve_ist_date, validate_frozen_date_at_commit
from app.agent.orchestrator import is_exact_confirm, is_exact_reject, is_explicit_stop

IST = ZoneInfo("Asia/Kolkata")


def test_sunday_shift_forward_and_thursday_offset3_backward():
    sat = datetime(2026, 12, 26, 10, 0, tzinfo=IST)
    r1 = resolve_ist_date(1, ref_now=sat)  # Sunday Dec 27 -> Monday Dec 28
    assert r1.target_date == "2026-12-28"
    assert r1.shifted_from_sunday is True
    assert r1.shift_direction == "forward"

    thu = datetime(2026, 12, 24, 10, 0, tzinfo=IST)
    r3 = resolve_ist_date(3, ref_now=thu)  # Sunday Dec 27 -> Saturday Dec 26 (NOT Monday offset=4!)
    assert r3.target_date == "2026-12-26"
    assert r3.effective_offset == 2
    assert r3.shift_direction == "backward"


def test_midnight_rollover_validation():
    sun_early = datetime(2026, 12, 27, 0, 2, tzinfo=IST)
    ok, reason = validate_frozen_date_at_commit("2026-12-26", "evening", ref_now=sun_early)
    assert ok is False and reason == "midnight_past_date"

    mon_eve = datetime(2026, 12, 28, 18, 0, tzinfo=IST)
    ok2, reason2 = validate_frozen_date_at_commit("2026-12-28", "morning", ref_now=mon_eve)
    assert ok2 is False and reason2 == "slot_elapsed_today"


def test_stop_detector_negations_and_false_positives():
    assert is_explicit_stop("STOP") is True
    assert is_explicit_stop("stop bhejna band karo") is True
    assert is_explicit_stop("रोको") is True
    assert is_explicit_stop("நிறுத்து") is True
    # Must NOT false-positive on abuse, address, Hindi phone-off, or negations
    assert is_explicit_stop("You people are useless idiots, stop wasting my time") is False
    assert is_explicit_stop("don\u2019t stop sending updates") is False
    assert is_explicit_stop("dont stop messaging") is False
    assert is_explicit_stop("never stop sending") is False
    assert is_explicit_stop("stop messaging my sister, message me instead") is False
    assert is_explicit_stop("Near Bus Stop, MG Road") is False
    assert is_explicit_stop("मेरा फ़ोन बंद था") is False


def test_confirm_and_reject_guards():
    assert is_exact_confirm("Yes, correct") is True
    assert is_exact_confirm("Haan sahi hai") is True
    assert is_exact_confirm("हाँ, सही है") is True
    assert is_exact_confirm("ஆம், சரி") is True
    # Compound amendments must NOT fast-commit
    assert is_exact_confirm("Haan sahi hai, par evening kar do") is False
    assert is_exact_confirm("Yes, STOP") is False
    assert is_exact_reject("Nahi") is True
    assert is_exact_reject("Galat hai") is True
