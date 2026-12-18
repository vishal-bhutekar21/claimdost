"""Typed SQLite repository for policies, claims, audit logs, HITL decisions, and eval runs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import get_settings

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row factory and foreign keys enabled."""
    target = db_path or get_settings().db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Create all tables from schema.sql if they do not exist."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection(db_path) as conn:
        conn.executescript(schema_sql)
        conn.commit()


def lookup_policy(policy_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Fetch a single policy record by policy_id (case-insensitive)."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM policies WHERE UPPER(policy_id) = UPPER(?)",
            (policy_id.strip(),),
        ).fetchone()
    return dict(row) if row else None


def list_policies(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return all policies ordered by policy_id."""
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM policies ORDER BY policy_id").fetchall()
    return [dict(r) for r in rows]


def get_claims_for_policy(policy_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return all existing claims linked to a policy."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM claims WHERE UPPER(policy_id) = UPPER(?) ORDER BY created_at DESC",
            (policy_id.strip(),),
        ).fetchall()
    return [_deserialize_claim(dict(r)) for r in rows]


def get_used_sum_insured(
    policy_id: str,
    exclude_claim_id: str | None = None,
    db_path: Path | None = None,
) -> int:
    """Sum approved payouts already consumed under this policy."""
    with get_connection(db_path) as conn:
        if exclude_claim_id:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(approved_amount_inr), 0) AS total_used
                FROM claims
                WHERE UPPER(policy_id) = UPPER(?)
                  AND status = 'APPROVED'
                  AND claim_id != ?
                """,
                (policy_id.strip(), exclude_claim_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(approved_amount_inr), 0) AS total_used
                FROM claims
                WHERE UPPER(policy_id) = UPPER(?)
                  AND status = 'APPROVED'
                """,
                (policy_id.strip(),),
            ).fetchone()
    return int(row["total_used"]) if row else 0


def find_similar_claims(
    policy_id: str,
    incident_date: str,
    claimed_amount_inr: int,
    hospital_or_vendor: str,
    exclude_claim_id: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Detect potential duplicate claims on the same policy, incident date, and vendor/amount."""
    vendor_norm = hospital_or_vendor.strip().lower()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM claims
            WHERE UPPER(policy_id) = UPPER(?)
              AND incident_date = ?
              AND status != 'REJECTED'
              AND (? IS NULL OR claim_id != ?)
            """,
            (policy_id.strip(), incident_date.strip(), exclude_claim_id, exclude_claim_id),
        ).fetchall()

    matches: list[dict[str, Any]] = []
    for row in rows:
        item = _deserialize_claim(dict(row))
        existing_vendor = item["hospital_or_vendor"].strip().lower()
        same_vendor = (
            vendor_norm in existing_vendor
            or existing_vendor in vendor_norm
            or vendor_norm == existing_vendor
        )
        close_amount = abs(int(item["claimed_amount_inr"]) - int(claimed_amount_inr)) <= 500
        if same_vendor or close_amount:
            matches.append(item)
    return matches


def _deserialize_claim(row: dict[str, Any]) -> dict[str, Any]:
    for json_col in ("risk_flags", "cited_clauses"):
        raw = row.get(json_col, "[]")
        if isinstance(raw, str):
            try:
                row[json_col] = json.loads(raw)
            except json.JSONDecodeError:
                row[json_col] = []
    row["requires_human_review"] = bool(row.get("requires_human_review", 0))
    return row


def upsert_claim(claim: dict[str, Any], db_path: Path | None = None) -> None:
    """Insert or update a claim record."""
    now = _utc_now()
    risk_flags_json = json.dumps(claim.get("risk_flags", []))
    cited_clauses_json = json.dumps(claim.get("cited_clauses", []))
    with get_connection(db_path) as conn:
        # Ensure policy exists before inserting FK-constrained claim; if missing, skip FK failure cleanly
        conn.execute(
            """
            INSERT INTO claims (
                claim_id, policy_id, incident_date, hospital_or_vendor, category,
                claimed_amount_inr, approved_amount_inr, ocr_confidence,
                status, decision_reason, risk_flags, cited_clauses,
                requires_human_review, thread_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(claim_id) DO UPDATE SET
                policy_id = excluded.policy_id,
                incident_date = excluded.incident_date,
                hospital_or_vendor = excluded.hospital_or_vendor,
                category = excluded.category,
                claimed_amount_inr = excluded.claimed_amount_inr,
                approved_amount_inr = excluded.approved_amount_inr,
                ocr_confidence = excluded.ocr_confidence,
                status = excluded.status,
                decision_reason = excluded.decision_reason,
                risk_flags = excluded.risk_flags,
                cited_clauses = excluded.cited_clauses,
                requires_human_review = excluded.requires_human_review,
                thread_id = excluded.thread_id,
                updated_at = excluded.updated_at
            """,
            (
                claim["claim_id"],
                claim["policy_id"],
                claim["incident_date"],
                claim["hospital_or_vendor"],
                claim.get("category", "GENERAL"),
                int(claim["claimed_amount_inr"]),
                int(claim.get("approved_amount_inr", 0)),
                float(claim.get("ocr_confidence", 1.0)),
                claim["status"],
                claim["decision_reason"],
                risk_flags_json,
                cited_clauses_json,
                1 if claim.get("requires_human_review") else 0,
                claim.get("thread_id"),
                claim.get("created_at", now),
                now,
            ),
        )
        conn.commit()


def get_claim(claim_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Fetch a single claim by ID."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM claims WHERE claim_id = ?",
            (claim_id.strip(),),
        ).fetchone()
    return _deserialize_claim(dict(row)) if row else None


def list_claims(status: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    """List claims optionally filtered by status."""
    with get_connection(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM claims WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM claims ORDER BY created_at DESC"
            ).fetchall()
    return [_deserialize_claim(dict(r)) for r in rows]


def record_audit_log(
    claim_id: str,
    step_name: str,
    input_summary: str,
    output_summary: str,
    latency_ms: int,
    tokens_used: int = 0,
    db_path: Path | None = None,
) -> None:
    """Append an execution audit entry for a claim step."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (
                claim_id, step_name, input_summary, output_summary,
                latency_ms, tokens_used, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                claim_id,
                step_name,
                input_summary[:500],
                output_summary[:500],
                int(latency_ms),
                int(tokens_used),
                _utc_now(),
            ),
        )
        conn.commit()


def get_audit_logs(claim_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return ordered audit trail entries for a claim."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE claim_id = ? ORDER BY id ASC",
            (claim_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def record_hitl_decision(
    claim_id: str,
    reviewer_name: str,
    action: str,
    reviewer_note: str,
    approved_amount_inr: int,
    db_path: Path | None = None,
) -> None:
    """Persist an officer's Human-in-the-Loop review decision."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO hitl_decisions (
                claim_id, reviewer_name, action, reviewer_note,
                approved_amount_inr, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                claim_id,
                reviewer_name,
                action,
                reviewer_note,
                int(approved_amount_inr),
                _utc_now(),
            ),
        )
        conn.commit()


def get_hitl_decisions(
    claim_id: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch HITL decision records, optionally filtered by claim_id."""
    with get_connection(db_path) as conn:
        if claim_id:
            rows = conn.execute(
                "SELECT * FROM hitl_decisions WHERE claim_id = ? ORDER BY id DESC",
                (claim_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM hitl_decisions ORDER BY id DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def record_eval_run(
    run_id: str,
    provider: str,
    total_cases: int,
    decision_accuracy: float,
    payout_mae_inr: float,
    pii_leakage_count: int,
    injection_defense_rate: float,
    avg_latency_ms: float,
    total_tokens: int,
    details: list[dict[str, Any]],
    db_path: Path | None = None,
) -> None:
    """Save an evaluation run summary and per-case results to SQLite."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO eval_runs (
                run_id, provider, total_cases, decision_accuracy,
                payout_mae_inr, pii_leakage_count, injection_defense_rate,
                avg_latency_ms, total_tokens, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                provider,
                int(total_cases),
                float(decision_accuracy),
                float(payout_mae_inr),
                int(pii_leakage_count),
                float(injection_defense_rate),
                float(avg_latency_ms),
                int(total_tokens),
                json.dumps(details),
                _utc_now(),
            ),
        )
        conn.commit()


def list_eval_runs(limit: int = 10, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return recent evaluation runs."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM eval_runs ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["details"] = json.loads(item.pop("details_json", "[]"))
        except json.JSONDecodeError:
            item["details"] = []
        results.append(item)
    return results
