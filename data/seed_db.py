"""Seed SQLite database with realistic Health, Motor, and Travel policies and prior claims."""

from __future__ import annotations

from pathlib import Path

from src.db.repository import get_connection, init_db

SAMPLE_POLICIES = [
    {
        "policy_id": "POL-HLTH-1001",
        "holder_name": "Aarav Sharma",
        "phone_masked": "XXXX-XX-4321",
        "plan_type": "HEALTH",
        "status": "ACTIVE",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
        "sum_insured_inr": 500000,
        "deductible_inr": 2000,
        "copay_percent": 10,
        "waiting_period_days": 30,
    },
    {
        "policy_id": "POL-HLTH-1002",
        "holder_name": "Priya Nair",
        "phone_masked": "XXXX-XX-8812",
        "plan_type": "HEALTH",
        "status": "ACTIVE",
        "start_date": "2026-02-01",
        "end_date": "2027-01-31",
        "sum_insured_inr": 100000,
        "deductible_inr": 1000,
        "copay_percent": 10,
        "waiting_period_days": 30,
    },
    {
        "policy_id": "POL-HLTH-1003",
        "holder_name": "Rohan Verma",
        "phone_masked": "XXXX-XX-1190",
        "plan_type": "HEALTH",
        "status": "EXPIRED",
        "start_date": "2025-01-01",
        "end_date": "2025-12-31",
        "sum_insured_inr": 300000,
        "deductible_inr": 2000,
        "copay_percent": 10,
        "waiting_period_days": 30,
    },
    {
        "policy_id": "POL-HLTH-1004",
        "holder_name": "Sneha Kulkarni",
        "phone_masked": "XXXX-XX-6654",
        "plan_type": "HEALTH",
        "status": "ACTIVE",
        "start_date": "2026-11-25",
        "end_date": "2027-11-24",
        "sum_insured_inr": 400000,
        "deductible_inr": 1500,
        "copay_percent": 0,
        "waiting_period_days": 30,
    },
    {
        "policy_id": "POL-MOTR-2001",
        "holder_name": "Vikram Deshmukh",
        "phone_masked": "XXXX-XX-9023",
        "plan_type": "MOTOR",
        "status": "ACTIVE",
        "start_date": "2026-03-01",
        "end_date": "2027-02-28",
        "sum_insured_inr": 250000,
        "deductible_inr": 1500,
        "copay_percent": 10,
        "waiting_period_days": 0,
    },
    {
        "policy_id": "POL-MOTR-2002",
        "holder_name": "Neha Joshi",
        "phone_masked": "XXXX-XX-7741",
        "plan_type": "MOTOR",
        "status": "LAPSED",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
        "sum_insured_inr": 200000,
        "deductible_inr": 1500,
        "copay_percent": 15,
        "waiting_period_days": 0,
    },
    {
        "policy_id": "POL-TRVL-3001",
        "holder_name": "Kabir Mehta",
        "phone_masked": "XXXX-XX-5509",
        "plan_type": "TRAVEL",
        "status": "ACTIVE",
        "start_date": "2026-10-01",
        "end_date": "2026-12-31",
        "sum_insured_inr": 150000,
        "deductible_inr": 1000,
        "copay_percent": 0,
        "waiting_period_days": 0,
    },
]

SEED_CLAIMS = [
    {
        "claim_id": "CLM-SEED-001",
        "policy_id": "POL-HLTH-1001",
        "incident_date": "2026-10-12",
        "hospital_or_vendor": "Apollo Spectra Hospital",
        "category": "INPATIENT_HOSPITALIZATION",
        "claimed_amount_inr": 14500,
        "approved_amount_inr": 11250,
        "ocr_confidence": 0.96,
        "status": "APPROVED",
        "decision_reason": "Auto-verified under ₹25,000 limit after ₹2,000 deductible and 10% co-pay.",
        "risk_flags": "[]",
        "cited_clauses": '["Clause 1.1: In-Patient Hospitalization Coverage"]',
        "requires_human_review": 0,
        "thread_id": "seed-001",
        "created_at": "2026-10-13T10:15:00+00:00",
        "updated_at": "2026-10-13T10:15:00+00:00",
    },
    {
        "claim_id": "CLM-SEED-002",
        "policy_id": "POL-HLTH-1002",
        "incident_date": "2026-06-18",
        "hospital_or_vendor": "Fortis Memorial Hospital",
        "category": "SURGERY",
        "claimed_amount_inr": 110000,
        "approved_amount_inr": 85000,
        "ocr_confidence": 0.94,
        "status": "APPROVED",
        "decision_reason": "Approved by Claims Officer after review.",
        "risk_flags": '["HIGH_VALUE_CLAIM"]',
        "cited_clauses": '["Clause 1.1: In-Patient Hospitalization Coverage", "Clause 3.2: High-Value Claim Governance"]',
        "requires_human_review": 1,
        "thread_id": "seed-002",
        "created_at": "2026-06-19T09:00:00+00:00",
        "updated_at": "2026-06-19T11:30:00+00:00",
    },
]


def seed_database(db_path: Path | None = None, reset: bool = False) -> None:
    """Initialize schema and upsert sample policies and seed claims."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if reset:
            conn.execute("DELETE FROM hitl_decisions")
            conn.execute("DELETE FROM audit_logs")
            conn.execute("DELETE FROM claims")
            conn.execute("DELETE FROM policies")

        for pol in SAMPLE_POLICIES:
            conn.execute(
                """
                INSERT INTO policies (
                    policy_id, holder_name, phone_masked, plan_type, status,
                    start_date, end_date, sum_insured_inr, deductible_inr,
                    copay_percent, waiting_period_days
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(policy_id) DO UPDATE SET
                    holder_name = excluded.holder_name,
                    phone_masked = excluded.phone_masked,
                    plan_type = excluded.plan_type,
                    status = excluded.status,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    sum_insured_inr = excluded.sum_insured_inr,
                    deductible_inr = excluded.deductible_inr,
                    copay_percent = excluded.copay_percent,
                    waiting_period_days = excluded.waiting_period_days
                """,
                (
                    pol["policy_id"],
                    pol["holder_name"],
                    pol["phone_masked"],
                    pol["plan_type"],
                    pol["status"],
                    pol["start_date"],
                    pol["end_date"],
                    pol["sum_insured_inr"],
                    pol["deductible_inr"],
                    pol["copay_percent"],
                    pol["waiting_period_days"],
                ),
            )

        for clm in SEED_CLAIMS:
            conn.execute(
                """
                INSERT INTO claims (
                    claim_id, policy_id, incident_date, hospital_or_vendor, category,
                    claimed_amount_inr, approved_amount_inr, ocr_confidence,
                    status, decision_reason, risk_flags, cited_clauses,
                    requires_human_review, thread_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO NOTHING
                """,
                (
                    clm["claim_id"],
                    clm["policy_id"],
                    clm["incident_date"],
                    clm["hospital_or_vendor"],
                    clm["category"],
                    clm["claimed_amount_inr"],
                    clm["approved_amount_inr"],
                    clm["ocr_confidence"],
                    clm["status"],
                    clm["decision_reason"],
                    clm["risk_flags"],
                    clm["cited_clauses"],
                    clm["requires_human_review"],
                    clm["thread_id"],
                    clm["created_at"],
                    clm["updated_at"],
                ),
            )
        conn.commit()


if __name__ == "__main__":
    seed_database(reset=True)
    print("Seeded ClaimDost database with 7 policies and 2 prior claims.")
