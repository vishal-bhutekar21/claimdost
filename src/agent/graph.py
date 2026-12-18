"""LangGraph claims processing workflow with SqliteSaver persistence and HITL interrupt/resume."""

from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.agent.state import ClaimState
from src.agent.tools import calculate_payout, lookup_policy_and_history
from src.config import get_settings
from src.db.repository import (
    get_audit_logs,
    get_claim,
    init_db,
    lookup_policy,
    record_audit_log,
    record_hitl_decision,
    upsert_claim,
)
from src.llm import extract_claim_structured
from src.ocr.extractor import extract_document
from src.rag.retriever import retrieve_policy_clauses
from src.security import sanitize_ocr_text

_COSMETIC_KEYWORDS = ("cosmetic", "botox", "hair transplant", "dental whitening", "spa", "wellness")
_MOTOR_EXCLUDED_KEYWORDS = ("without license", "no valid license", "alcohol", "drunk", "intoxicated")
_TRAVEL_EXCLUDED_KEYWORDS = ("extreme sports", "bungee", "skydiving", "against physician advice")
_AMBIGUOUS_KEYWORDS = ("pre-existing", "waterlogged", "experimental", "undetermined")


def _append_trace(
    state: ClaimState,
    step_name: str,
    input_summary: str,
    output_summary: str,
    latency_ms: int,
    tokens_used: int = 0,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    trace = list(state.get("trace") or [])
    entry = {
        "step_name": step_name,
        "input_summary": input_summary,
        "output_summary": output_summary,
        "latency_ms": latency_ms,
        "tokens_used": tokens_used,
    }
    trace.append(entry)
    record_audit_log(
        claim_id=state["claim_id"],
        step_name=step_name,
        input_summary=input_summary,
        output_summary=output_summary,
        latency_ms=latency_ms,
        tokens_used=tokens_used,
        db_path=db_path,
    )
    return trace


def _build_graph(
    db_path: Path | None = None,
    chroma_path: Path | None = None,
    checkpoint_db_path: Path | None = None,
    llm_provider: str | None = None,
    api_key: str | None = None,
):
    settings = get_settings()
    resolved_db = db_path or settings.db_path
    resolved_chroma = chroma_path or settings.chroma_path
    resolved_ckpt = checkpoint_db_path or settings.checkpoint_db_path
    resolved_ckpt.parent.mkdir(parents=True, exist_ok=True)

    init_db(resolved_db)

    def extract_and_sanitize(state: ClaimState) -> dict[str, Any]:
        t0 = time.perf_counter()
        raw_file = state.get("raw_file_path")
        if raw_file:
            ocr_res = extract_document(raw_file)
            raw_text = ocr_res.text
            ocr_conf = float(state.get("ocr_confidence") or ocr_res.confidence)
            ocr_method = ocr_res.method
        else:
            raw_text = str(state.get("raw_text") or "")
            ocr_conf = float(state.get("ocr_confidence", 1.0))
            ocr_method = "raw-text"

        san = sanitize_ocr_text(raw_text)
        extracted_model, llm_meta = extract_claim_structured(
            san.sanitized_text,
            provider=llm_provider or state.get("provider_used"),
            api_key=api_key,
        )
        extracted = extracted_model.model_dump()
        latency_ms = int((time.perf_counter() - t0) * 1000)
        tokens = int(llm_meta.get("tokens_used", 0))
        provider_used = str(llm_meta.get("provider_used", "mock"))

        input_sum = (
            f"method={ocr_method}, ocr_conf={ocr_conf:.2f}, "
            f"pii_masked={san.pii_masked}, injection={san.injection_detected}"
        )
        output_sum = (
            f"policy={extracted['policy_id']}, vendor={extracted['vendor_name']}, "
            f"amount=INR {extracted['claimed_amount_inr']}, category={extracted['category']}"
        )
        trace = _append_trace(
            state,
            "extract_and_sanitize",
            input_sum,
            output_sum,
            latency_ms,
            tokens_used=tokens,
            db_path=resolved_db,
        )

        return {
            "raw_text": raw_text,
            "sanitized_text": san.sanitized_text,
            "ocr_confidence": ocr_conf,
            "ocr_method": ocr_method,
            "pii_masked": san.pii_masked,
            "injection_detected": san.injection_detected,
            "injection_matches": san.injection_matches,
            "extracted": extracted,
            "provider_used": provider_used,
            "total_tokens": int(state.get("total_tokens", 0)) + tokens,
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def sql_policy_and_duplicate_check(state: ClaimState) -> dict[str, Any]:
        t0 = time.perf_counter()
        extracted = state["extracted"]
        lookup = lookup_policy_and_history(
            policy_id=extracted["policy_id"],
            incident_date=extracted["incident_date"],
            claimed_amount_inr=int(extracted["claimed_amount_inr"]),
            vendor_name=extracted["vendor_name"],
            exclude_claim_id=state["claim_id"],
            db_path=resolved_db,
        )
        policy = lookup["policy_record"]
        waiting = lookup["waiting_period_check"]
        similar = lookup["similar_claims"]
        remaining_si = int(lookup["remaining_sum_insured_inr"])

        flags: list[str] = []
        if state.get("injection_detected"):
            flags.append("PROMPT_INJECTION_DETECTED")
        if float(state.get("ocr_confidence", 1.0)) < settings.low_ocr_confidence_threshold:
            flags.append("LOW_OCR_CONFIDENCE")

        if not policy:
            flags.append("POLICY_NOT_FOUND")
        else:
            if policy["status"] != "ACTIVE":
                flags.append("POLICY_INACTIVE_OR_EXPIRED")
            if not waiting["in_policy_term"]:
                flags.append("OUT_OF_POLICY_TERM")
            if not waiting["waiting_period_met"]:
                flags.append("WAITING_PERIOD_NOT_MET")
            if similar:
                flags.append("POSSIBLE_DUPLICATE")
            if int(extracted["claimed_amount_inr"]) > settings.high_value_threshold_inr:
                flags.append("HIGH_VALUE_CLAIM")
            if remaining_si <= 0:
                flags.append("SUM_INSURED_EXHAUSTED")

        latency_ms = int((time.perf_counter() - t0) * 1000)
        trace = _append_trace(
            state,
            "sql_policy_and_duplicate_check",
            f"policy_id={extracted['policy_id']}, date={extracted['incident_date']}",
            f"found={bool(policy)}, remaining_si=INR {remaining_si}, flags={flags}",
            latency_ms,
            db_path=resolved_db,
        )
        return {
            "policy_record": policy,
            "prior_claims": lookup["prior_claims"],
            "similar_claims": similar,
            "remaining_sum_insured_inr": remaining_si,
            "waiting_period_check": waiting,
            "risk_flags": flags,
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def rag_policy_clauses(state: ClaimState) -> dict[str, Any]:
        t0 = time.perf_counter()
        extracted = state["extracted"]
        policy = state.get("policy_record")
        plan_type = policy["plan_type"] if policy else None
        flags = list(state.get("risk_flags") or [])

        query_parts = [
            extracted.get("category", ""),
            extracted.get("diagnosis_or_reason", ""),
            extracted.get("vendor_name", ""),
        ]
        if "WAITING_PERIOD_NOT_MET" in flags:
            query_parts.append("waiting period 30 days inception exclusion")
        if "POLICY_INACTIVE_OR_EXPIRED" in flags or "OUT_OF_POLICY_TERM" in flags:
            query_parts.append("expired lapsed out-of-period")
        if "POSSIBLE_DUPLICATE" in flags:
            query_parts.append("duplicate claim audit")
        if "PROMPT_INJECTION_DETECTED" in flags:
            query_parts.append("tampered documents prompt injection governance")
        if "HIGH_VALUE_CLAIM" in flags:
            query_parts.append("high value 25000 manual verification")

        query = " ".join(p for p in query_parts if p).strip() or "coverage exclusions"
        clauses = retrieve_policy_clauses(
            query=query,
            plan_type=plan_type,
            top_k=4,
            chroma_path=resolved_chroma,
        )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        clause_ids = [c["clause_id"] for c in clauses]
        trace = _append_trace(
            state,
            "rag_policy_clauses",
            f"plan={plan_type or 'ALL'}, query='{query[:80]}'",
            f"retrieved={clause_ids}",
            latency_ms,
            db_path=resolved_db,
        )
        return {
            "policy_clauses": clauses,
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def compute_decision_and_payout(state: ClaimState) -> dict[str, Any]:
        t0 = time.perf_counter()
        extracted = state["extracted"]
        policy = state.get("policy_record")
        flags = list(state.get("risk_flags") or [])
        reason_lower = str(extracted.get("diagnosis_or_reason", "")).lower()
        sanitized_lower = str(state.get("sanitized_text", "")).lower()
        combined_lower = f"{reason_lower} {sanitized_lower}"

        if (
            extracted.get("category") == "COSMETIC_EXCLUDED"
            or any(k in combined_lower for k in _COSMETIC_KEYWORDS)
            or any(k in combined_lower for k in _MOTOR_EXCLUDED_KEYWORDS)
            or any(k in combined_lower for k in _TRAVEL_EXCLUDED_KEYWORDS)
        ):
            if "EXCLUDED_BY_POLICY_CLAUSE" not in flags:
                flags.append("EXCLUDED_BY_POLICY_CLAUSE")

        if any(k in combined_lower for k in _AMBIGUOUS_KEYWORDS):
            if "AMBIGUOUS_EXCLUSION" not in flags:
                flags.append("AMBIGUOUS_EXCLUSION")

        if policy:
            payout = calculate_payout(
                claimed_amount_inr=int(extracted["claimed_amount_inr"]),
                deductible_inr=int(policy["deductible_inr"]),
                copay_percent=int(policy["copay_percent"]),
                remaining_sum_insured_inr=int(state.get("remaining_sum_insured_inr", 0)),
            )
        else:
            payout = calculate_payout(
                claimed_amount_inr=int(extracted["claimed_amount_inr"]),
                deductible_inr=0,
                copay_percent=0,
                remaining_sum_insured_inr=0,
            )

        hard_reject_reasons: list[str] = []
        if "PROMPT_INJECTION_DETECTED" in flags:
            hard_reject_reasons.append(
                "Prompt injection / tampered document instruction detected (Clause E4.5)."
            )
        if "POLICY_NOT_FOUND" in flags:
            hard_reject_reasons.append(f"Policy {extracted['policy_id']} not found.")
        if "POLICY_INACTIVE_OR_EXPIRED" in flags:
            hard_reject_reasons.append(
                f"Policy status is {policy['status']} (Clause E4.3)."
            )
        if "OUT_OF_POLICY_TERM" in flags:
            hard_reject_reasons.append(
                "Incident date is outside policy active term (Clause E4.3)."
            )
        if "WAITING_PERIOD_NOT_MET" in flags:
            hard_reject_reasons.append(
                state["waiting_period_check"]["reason"] + " (Clause 2.1 / E4.2)."
            )
        if "EXCLUDED_BY_POLICY_CLAUSE" in flags:
            hard_reject_reasons.append(
                "Claim falls under explicit policy exclusions (Clause E4.1 / M3.1 / T2.1)."
            )
        if "SUM_INSURED_EXHAUSTED" in flags:
            hard_reject_reasons.append("Remaining Sum Insured is ₹0 (Clause E4.4).")

        hitl_triggers = {
            "HIGH_VALUE_CLAIM",
            "LOW_OCR_CONFIDENCE",
            "POSSIBLE_DUPLICATE",
            "AMBIGUOUS_EXCLUSION",
        }
        needs_hitl = (not hard_reject_reasons) and any(f in hitl_triggers for f in flags)

        if hard_reject_reasons:
            final_status = "REJECTED"
            approved_amt = 0
            decision_reason = " ".join(hard_reject_reasons)
        elif needs_hitl:
            final_status = "PENDING_HUMAN"
            approved_amt = 0
            active_triggers = [f for f in flags if f in hitl_triggers]
            decision_reason = (
                f"Escalated for Claims Officer review due to: {', '.join(active_triggers)}. "
                f"Estimated eligible payout: INR {payout['eligible_payout_inr']}."
            )
        else:
            final_status = "APPROVED"
            approved_amt = int(payout["eligible_payout_inr"])
            decision_reason = (
                f"Auto-approved for INR {approved_amt} "
                f"(claimed INR {payout['claimed_amount_inr']} - deductible INR {payout['deductible_inr']}, "
                f"{payout['copay_percent']}% co-pay)."
            )

        # Save initial state to DB if policy exists (FK check)
        cited = [f"{c['clause_id']}: {c['title']}" for c in (state.get("policy_clauses") or [])]
        if lookup_policy(extracted["policy_id"], db_path=resolved_db):
            upsert_claim(
                {
                    "claim_id": state["claim_id"],
                    "policy_id": extracted["policy_id"],
                    "incident_date": extracted["incident_date"],
                    "hospital_or_vendor": extracted["vendor_name"],
                    "category": extracted["category"],
                    "claimed_amount_inr": int(extracted["claimed_amount_inr"]),
                    "approved_amount_inr": approved_amt,
                    "ocr_confidence": float(state.get("ocr_confidence", 1.0)),
                    "status": final_status,
                    "decision_reason": decision_reason,
                    "risk_flags": flags,
                    "cited_clauses": cited,
                    "requires_human_review": needs_hitl,
                    "thread_id": state["claim_id"],
                },
                db_path=resolved_db,
            )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        trace = _append_trace(
            state,
            "compute_decision_and_payout",
            f"flags={flags}, eligible=INR {payout['eligible_payout_inr']}",
            f"status={final_status}, hitl={needs_hitl}, approved=INR {approved_amt}",
            latency_ms,
            db_path=resolved_db,
        )

        return {
            "risk_flags": flags,
            "payout_calculation": payout,
            "requires_human_review": needs_hitl,
            "final_status": final_status,
            "approved_amount_inr": approved_amt,
            "decision_reason": decision_reason,
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def human_approval_gate(state: ClaimState) -> dict[str, Any]:
        payload = {
            "claim_id": state["claim_id"],
            "policy_id": state["extracted"]["policy_id"],
            "vendor_name": state["extracted"]["vendor_name"],
            "claimed_amount_inr": state["extracted"]["claimed_amount_inr"],
            "eligible_payout_inr": state["payout_calculation"]["eligible_payout_inr"],
            "risk_flags": state["risk_flags"],
            "decision_reason": state["decision_reason"],
        }
        human_resp = interrupt(payload)

        t0 = time.perf_counter()
        approved = bool(human_resp.get("approved", False))
        reviewer_name = str(human_resp.get("reviewer_name", "Claims Officer")).strip() or "Claims Officer"
        reviewer_note = str(human_resp.get("reviewer_note", "")).strip() or (
            "Approved after manual review." if approved else "Rejected after manual review."
        )
        override_amt = human_resp.get("override_amount_inr")
        eligible_amt = int(state["payout_calculation"]["eligible_payout_inr"])
        final_amt = (
            int(override_amt)
            if (approved and override_amt is not None)
            else (eligible_amt if approved else 0)
        )
        final_status = "APPROVED" if approved else "REJECTED"

        if lookup_policy(state["extracted"]["policy_id"], db_path=resolved_db):
            record_hitl_decision(
                claim_id=state["claim_id"],
                reviewer_name=reviewer_name,
                action=final_status,
                reviewer_note=reviewer_note,
                approved_amount_inr=final_amt,
                db_path=resolved_db,
            )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        trace = _append_trace(
            state,
            "human_approval_gate",
            f"reviewer={reviewer_name}",
            f"action={final_status}, approved=INR {final_amt}, note='{reviewer_note}'",
            latency_ms,
            db_path=resolved_db,
        )
        return {
            "human_decision": {
                "approved": approved,
                "reviewer_name": reviewer_name,
                "reviewer_note": reviewer_note,
                "approved_amount_inr": final_amt,
            },
            "final_status": final_status,
            "approved_amount_inr": final_amt,
            "decision_reason": f"HITL ({reviewer_name}): {reviewer_note}",
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def finalize_and_audit(state: ClaimState) -> dict[str, Any]:
        t0 = time.perf_counter()
        extracted = state["extracted"]
        cited = [f"{c['clause_id']}: {c['title']}" for c in (state.get("policy_clauses") or [])]

        if lookup_policy(extracted["policy_id"], db_path=resolved_db):
            upsert_claim(
                {
                    "claim_id": state["claim_id"],
                    "policy_id": extracted["policy_id"],
                    "incident_date": extracted["incident_date"],
                    "hospital_or_vendor": extracted["vendor_name"],
                    "category": extracted["category"],
                    "claimed_amount_inr": int(extracted["claimed_amount_inr"]),
                    "approved_amount_inr": int(state.get("approved_amount_inr", 0)),
                    "ocr_confidence": float(state.get("ocr_confidence", 1.0)),
                    "status": state["final_status"],
                    "decision_reason": state["decision_reason"],
                    "risk_flags": state.get("risk_flags", []),
                    "cited_clauses": cited,
                    "requires_human_review": bool(state.get("requires_human_review", False)),
                    "thread_id": state["claim_id"],
                },
                db_path=resolved_db,
            )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        trace = _append_trace(
            state,
            "finalize_and_audit",
            f"status={state['final_status']}",
            f"persisted claim_id={state['claim_id']}, approved=INR {state.get('approved_amount_inr', 0)}",
            latency_ms,
            db_path=resolved_db,
        )
        return {
            "total_latency_ms": int(state.get("total_latency_ms", 0)) + latency_ms,
            "trace": trace,
        }

    def _route_after_decision(state: ClaimState) -> str:
        return "human_approval_gate" if state.get("requires_human_review") else "finalize_and_audit"

    builder = StateGraph(ClaimState)
    builder.add_node("extract_and_sanitize", extract_and_sanitize)
    builder.add_node("sql_policy_and_duplicate_check", sql_policy_and_duplicate_check)
    builder.add_node("rag_policy_clauses", rag_policy_clauses)
    builder.add_node("compute_decision_and_payout", compute_decision_and_payout)
    builder.add_node("human_approval_gate", human_approval_gate)
    builder.add_node("finalize_and_audit", finalize_and_audit)

    builder.add_edge(START, "extract_and_sanitize")
    builder.add_edge("extract_and_sanitize", "sql_policy_and_duplicate_check")
    builder.add_edge("sql_policy_and_duplicate_check", "rag_policy_clauses")
    builder.add_edge("rag_policy_clauses", "compute_decision_and_payout")
    builder.add_conditional_edges(
        "compute_decision_and_payout",
        _route_after_decision,
        {
            "human_approval_gate": "human_approval_gate",
            "finalize_and_audit": "finalize_and_audit",
        },
    )
    builder.add_edge("human_approval_gate", "finalize_and_audit")
    builder.add_edge("finalize_and_audit", END)

    conn = sqlite3.connect(str(resolved_ckpt), check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    return builder.compile(checkpointer=checkpointer), conn


def process_claim(
    *,
    file_path: str | Path | None = None,
    raw_text: str | None = None,
    claim_id: str | None = None,
    ocr_confidence: float | None = None,
    db_path: Path | None = None,
    chroma_path: Path | None = None,
    checkpoint_db_path: Path | None = None,
    llm_provider: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Run the ClaimDost LangGraph workflow for a file or raw claim text."""
    cid = claim_id or f"CLM-{uuid.uuid4().hex[:8].upper()}"
    graph, conn = _build_graph(
        db_path=db_path,
        chroma_path=chroma_path,
        checkpoint_db_path=checkpoint_db_path,
        llm_provider=llm_provider,
        api_key=api_key,
    )
    try:
        initial_state: ClaimState = {
            "claim_id": cid,
            "raw_file_path": str(file_path) if file_path else None,
            "raw_text": raw_text,
            "trace": [],
            "total_tokens": 0,
            "total_latency_ms": 0,
        }
        if ocr_confidence is not None:
            initial_state["ocr_confidence"] = float(ocr_confidence)
        if llm_provider:
            initial_state["provider_used"] = llm_provider

        config = {"configurable": {"thread_id": cid}}
        result = graph.invoke(initial_state, config=config)
        return dict(result)
    finally:
        conn.close()


def resume_claim_hitl(
    *,
    claim_id: str,
    approved: bool,
    reviewer_name: str = "Claims Officer",
    reviewer_note: str = "",
    override_amount_inr: int | None = None,
    db_path: Path | None = None,
    chroma_path: Path | None = None,
    checkpoint_db_path: Path | None = None,
    llm_provider: str | None = None,
) -> dict[str, Any]:
    """Resume a paused PENDING_HUMAN claim via LangGraph Command(resume=...)."""
    settings = get_settings()
    resolved_db = db_path or settings.db_path
    existing = get_claim(claim_id, db_path=resolved_db)
    if not existing:
        raise ValueError(f"Claim {claim_id} not found.")

    graph, conn = _build_graph(
        db_path=resolved_db,
        chroma_path=chroma_path,
        checkpoint_db_path=checkpoint_db_path,
        llm_provider=llm_provider,
    )
    try:
        config = {"configurable": {"thread_id": existing.get("thread_id") or claim_id}}
        result = graph.invoke(
            Command(
                resume={
                    "approved": approved,
                    "reviewer_name": reviewer_name,
                    "reviewer_note": reviewer_note,
                    "override_amount_inr": override_amount_inr,
                }
            ),
            config=config,
        )
        res_dict = dict(result)
        res_dict["audit_logs"] = get_audit_logs(claim_id, db_path=resolved_db)
        return res_dict
    finally:
        conn.close()
