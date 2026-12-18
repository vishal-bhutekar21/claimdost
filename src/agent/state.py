"""TypedDict state definition for the ClaimDost LangGraph workflow."""

from __future__ import annotations

from typing import Any, TypedDict


class ClaimState(TypedDict, total=False):
    """Shared state passed across ClaimDost LangGraph nodes."""

    claim_id: str
    raw_file_path: str | None
    raw_text: str | None
    sanitized_text: str
    ocr_confidence: float
    ocr_method: str
    pii_masked: dict[str, int]
    injection_detected: bool
    injection_matches: list[str]

    extracted: dict[str, Any]
    policy_record: dict[str, Any] | None
    prior_claims: list[dict[str, Any]]
    similar_claims: list[dict[str, Any]]
    remaining_sum_insured_inr: int
    waiting_period_check: dict[str, Any]

    policy_clauses: list[dict[str, Any]]
    payout_calculation: dict[str, Any]

    risk_flags: list[str]
    requires_human_review: bool
    human_decision: dict[str, Any] | None
    final_status: str
    approved_amount_inr: int
    decision_reason: str

    provider_used: str
    total_tokens: int
    total_latency_ms: int
    trace: list[dict[str, Any]]
