"""Deterministic SQL, waiting-period, and payout calculation tools for the claims agent."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from src.db.repository import (
    find_similar_claims,
    get_claims_for_policy,
    get_used_sum_insured,
    lookup_policy,
)


def _parse_iso_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        return None


def check_waiting_period(policy: dict[str, Any], incident_date: str) -> dict[str, Any]:
    """Verify policy date bounds and initial waiting-period eligibility."""
    start_dt = _parse_iso_date(str(policy.get("start_date", "")))
    end_dt = _parse_iso_date(str(policy.get("end_date", "")))
    inc_dt = _parse_iso_date(incident_date)
    waiting_days = int(policy.get("waiting_period_days", 0))

    if not (start_dt and end_dt and inc_dt):
        return {
            "valid_dates": False,
            "in_policy_term": False,
            "waiting_period_met": False,
            "days_since_start": -1,
            "required_waiting_days": waiting_days,
            "reason": f"Invalid policy or incident date ({incident_date}).",
        }

    in_term = start_dt <= inc_dt <= end_dt
    days_since_start = (inc_dt - start_dt).days
    waiting_met = days_since_start >= waiting_days

    return {
        "valid_dates": True,
        "in_policy_term": in_term,
        "waiting_period_met": waiting_met,
        "days_since_start": days_since_start,
        "required_waiting_days": waiting_days,
        "reason": (
            "Incident within policy term and past waiting period."
            if (in_term and waiting_met)
            else (
                "Incident date falls outside policy coverage period."
                if not in_term
                else f"Incident occurred {days_since_start} days after inception; requires {waiting_days}-day waiting period."
            )
        ),
    }


def calculate_payout(
    claimed_amount_inr: int,
    deductible_inr: int,
    copay_percent: int,
    remaining_sum_insured_inr: int,
) -> dict[str, Any]:
    """Compute exact eligible INR payout: max(0, claimed - deductible) * (1 - copay/100), capped at remaining SI."""
    claimed = max(0, int(claimed_amount_inr))
    deductible = max(0, int(deductible_inr))
    copay = min(100, max(0, int(copay_percent)))
    remaining_si = max(0, int(remaining_sum_insured_inr))

    after_deductible = max(0, claimed - deductible)
    after_copay = int(round(after_deductible * (1.0 - (copay / 100.0))))
    eligible = min(after_copay, remaining_si)

    return {
        "claimed_amount_inr": claimed,
        "deductible_inr": deductible,
        "after_deductible_inr": after_deductible,
        "copay_percent": copay,
        "after_copay_inr": after_copay,
        "remaining_sum_insured_inr": remaining_si,
        "eligible_payout_inr": eligible,
        "capped_by_sum_insured": after_copay > remaining_si,
    }


def lookup_policy_and_history(
    policy_id: str,
    incident_date: str,
    claimed_amount_inr: int,
    vendor_name: str,
    exclude_claim_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic SQL policy lookup, duplicate detection, and sum-insured check."""
    policy = lookup_policy(policy_id, db_path=db_path)
    if not policy:
        return {
            "policy_record": None,
            "prior_claims": [],
            "similar_claims": [],
            "used_sum_insured_inr": 0,
            "remaining_sum_insured_inr": 0,
            "waiting_period_check": {
                "valid_dates": False,
                "in_policy_term": False,
                "waiting_period_met": False,
                "days_since_start": -1,
                "required_waiting_days": 0,
                "reason": f"Policy {policy_id} not found.",
            },
        }

    prior_claims = get_claims_for_policy(policy_id, db_path=db_path)
    similar_claims = find_similar_claims(
        policy_id=policy_id,
        incident_date=incident_date,
        claimed_amount_inr=claimed_amount_inr,
        hospital_or_vendor=vendor_name,
        exclude_claim_id=exclude_claim_id,
        db_path=db_path,
    )
    used_si = get_used_sum_insured(
        policy_id, exclude_claim_id=exclude_claim_id, db_path=db_path
    )
    remaining_si = max(0, int(policy["sum_insured_inr"]) - used_si)
    waiting = check_waiting_period(policy, incident_date)

    return {
        "policy_record": policy,
        "prior_claims": prior_claims,
        "similar_claims": similar_claims,
        "used_sum_insured_inr": used_si,
        "remaining_sum_insured_inr": remaining_si,
        "waiting_period_check": waiting,
    }
