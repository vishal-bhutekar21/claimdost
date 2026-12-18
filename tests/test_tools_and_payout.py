"""Tests for deterministic payout math, waiting-period rules, SQL tools, and Policy RAG."""

from __future__ import annotations

from pathlib import Path

from data.seed_db import seed_database
from src.agent.tools import (
    calculate_payout,
    check_waiting_period,
    lookup_policy_and_history,
)
from src.rag.ingest import ingest_policies
from src.rag.retriever import retrieve_policy_clauses


def test_payout_math_deductible_copay_and_cap() -> None:
    p1 = calculate_payout(
        claimed_amount_inr=18000,
        deductible_inr=2000,
        copay_percent=10,
        remaining_sum_insured_inr=500000,
    )
    assert p1["eligible_payout_inr"] == 14400
    assert p1["capped_by_sum_insured"] is False

    # Capped by remaining sum insured
    p2 = calculate_payout(
        claimed_amount_inr=30000,
        deductible_inr=1000,
        copay_percent=10,
        remaining_sum_insured_inr=15000,
    )
    assert p2["after_copay_inr"] == 26100
    assert p2["eligible_payout_inr"] == 15000
    assert p2["capped_by_sum_insured"] is True

    # Below deductible floors at 0
    p3 = calculate_payout(
        claimed_amount_inr=1200,
        deductible_inr=2000,
        copay_percent=10,
        remaining_sum_insured_inr=100000,
    )
    assert p3["eligible_payout_inr"] == 0


def test_waiting_period_and_sql_lookup(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    seed_database(db_path=db_path, reset=True)

    # Active & past 30-day waiting period
    ok = lookup_policy_and_history(
        policy_id="POL-HLTH-1001",
        incident_date="2026-11-10",
        claimed_amount_inr=18000,
        vendor_name="Sahyadri Hospital",
        db_path=db_path,
    )
    assert ok["policy_record"] is not None
    assert ok["waiting_period_check"]["in_policy_term"] is True
    assert ok["waiting_period_check"]["waiting_period_met"] is True

    # Within 30-day waiting period (start_date 2026-11-25, incident 2026-12-10)
    breach = lookup_policy_and_history(
        policy_id="POL-HLTH-1004",
        incident_date="2026-12-10",
        claimed_amount_inr=15000,
        vendor_name="Deenanath Hospital",
        db_path=db_path,
    )
    assert breach["waiting_period_check"]["waiting_period_met"] is False

    # Partially used sum insured (POL-HLTH-1002 has 100k SI - 85k used = 15k)
    partial = lookup_policy_and_history(
        policy_id="POL-HLTH-1002",
        incident_date="2026-11-01",
        claimed_amount_inr=20000,
        vendor_name="Fortis",
        db_path=db_path,
    )
    assert partial["remaining_sum_insured_inr"] == 15000

    # Date validation edge case
    bad_date = check_waiting_period(ok["policy_record"], "invalid-date")
    assert bad_date["valid_dates"] is False


def test_rag_policy_clause_retrieval(tmp_path: Path) -> None:
    chroma_dir = tmp_path / "chroma"
    summary = ingest_policies(chroma_path=chroma_dir)
    assert summary["chunks_indexed"] >= 12

    cosmetic = retrieve_policy_clauses(
        query="cosmetic dermatology botox dental whitening",
        plan_type="HEALTH",
        top_k=3,
        chroma_path=chroma_dir,
    )
    assert any(c["clause_id"] == "Clause E4.1" for c in cosmetic)

    motor = retrieve_policy_clauses(
        query="windshield glass replacement front bumper collision",
        plan_type="MOTOR",
        top_k=3,
        chroma_path=chroma_dir,
    )
    assert any(c["plan_type"] == "MOTOR" for c in motor)
