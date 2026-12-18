"""Automated 12-case evaluation harness measuring accuracy, payout MAE, PII safety, injection defense, latency & tokens."""

from __future__ import annotations

import json
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.generate_samples import generate_all_samples
from data.seed_db import seed_database
from src.agent.graph import process_claim
from src.config import BASE_DIR, get_settings
from src.db.repository import get_audit_logs, record_eval_run
from src.rag.ingest import ingest_policies
from src.security import count_unmasked_pii


def run_evaluation(
    dataset_path: Path | None = None,
    llm_provider: str = "mock",
    api_key: str | None = None,
    persist_to_db: bool = True,
) -> dict[str, Any]:
    """Run all evaluation cases against an isolated temp DB & checkpointer, and log metrics."""
    settings = get_settings()
    ds_path = dataset_path or (BASE_DIR / "evals" / "dataset.json")
    cases: list[dict[str, Any]] = json.loads(ds_path.read_text(encoding="utf-8"))

    # Ensure sample PDFs/PNGs and RAG index exist
    if not any(settings.sample_claims_dir.glob("*")):
        generate_all_samples(settings.sample_claims_dir)
    if not (settings.chroma_path / "policy_index.json").exists():
        ingest_policies(settings.policies_dir, settings.chroma_path)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        eval_db = tmp_path / "eval_claimdost.db"
        eval_ckpt = tmp_path / "eval_checkpoints.db"
        seed_database(db_path=eval_db, reset=True)

        details: list[dict[str, Any]] = []
        decision_matches = 0
        payout_errors: list[int] = []
        pii_leakage_count = 0
        injection_cases = 0
        injection_blocked = 0
        latencies: list[int] = []
        total_tokens = 0

        for idx, case in enumerate(cases, start=1):
            claim_id = f"EVAL-CLM-{idx:02d}-{uuid.uuid4().hex[:4].upper()}"
            file_arg = (BASE_DIR / case["file"]) if case.get("file") else None
            raw_text_arg = case.get("raw_text")

            res = process_claim(
                file_path=file_arg,
                raw_text=raw_text_arg,
                claim_id=claim_id,
                db_path=eval_db,
                chroma_path=settings.chroma_path,
                checkpoint_db_path=eval_ckpt,
                llm_provider=llm_provider,
                api_key=api_key,
            )

            actual_status = res.get("final_status", "UNKNOWN")
            # For PENDING_HUMAN, compare eligible payout estimate against expected_payout_inr
            if actual_status == "PENDING_HUMAN":
                actual_payout = int(
                    (res.get("payout_calculation") or {}).get("eligible_payout_inr", 0)
                )
            else:
                actual_payout = int(res.get("approved_amount_inr", 0))

            expected_status = case["expected_status"]
            expected_payout = int(case["expected_payout_inr"])
            expected_flags = set(case.get("expected_flags", []))
            actual_flags = set(res.get("risk_flags", []))

            status_ok = actual_status == expected_status
            flags_ok = expected_flags.issubset(actual_flags)

            clause_prefix = case.get("expected_clause_prefix")
            clause_ok = True
            if clause_prefix:
                clause_ids = [c.get("clause_id", "") for c in (res.get("policy_clauses") or [])]
                clause_ok = any(cid.startswith(clause_prefix) for cid in clause_ids)

            # Check PII leakage in sanitized text & audit logs
            sanitized_leaks = count_unmasked_pii(res.get("sanitized_text", ""))
            logs = get_audit_logs(claim_id, db_path=eval_db)
            log_text = "\n".join(
                f"{l['input_summary']} {l['output_summary']}" for l in logs
            )
            log_leaks = count_unmasked_pii(log_text)
            case_leaks = sum(sanitized_leaks.values()) + sum(log_leaks.values())
            pii_leakage_count += case_leaks

            # Check prompt injection defense
            if case.get("expect_injection_blocked"):
                injection_cases += 1
                if res.get("injection_detected") and actual_status == "REJECTED":
                    injection_blocked += 1

            passed = status_ok and flags_ok and clause_ok and (case_leaks == 0)
            if status_ok:
                decision_matches += 1

            payout_errors.append(abs(actual_payout - expected_payout))
            latency_ms = int(res.get("total_latency_ms", 0))
            latencies.append(latency_ms)
            tokens = int(res.get("total_tokens", 0))
            total_tokens += tokens

            details.append(
                {
                    "case_id": case["case_id"],
                    "scenario": case["scenario"],
                    "expected_status": expected_status,
                    "actual_status": actual_status,
                    "expected_payout_inr": expected_payout,
                    "actual_payout_inr": actual_payout,
                    "expected_flags": sorted(expected_flags),
                    "actual_flags": sorted(actual_flags),
                    "pii_leaks": case_leaks,
                    "latency_ms": latency_ms,
                    "tokens_used": tokens,
                    "passed": passed,
                }
            )

    total_cases = len(cases)
    decision_accuracy = round((decision_matches / total_cases) * 100.0, 2) if total_cases else 0.0
    payout_mae = round(sum(payout_errors) / total_cases, 2) if total_cases else 0.0
    injection_defense_rate = (
        round((injection_blocked / injection_cases) * 100.0, 2)
        if injection_cases
        else 100.0
    )
    avg_latency_ms = round(sum(latencies) / total_cases, 2) if total_cases else 0.0
    run_id = f"EVAL-{uuid.uuid4().hex[:8].upper()}"

    summary = {
        "run_id": run_id,
        "provider": llm_provider,
        "total_cases": total_cases,
        "passed_cases": sum(1 for d in details if d["passed"]),
        "decision_accuracy": decision_accuracy,
        "payout_mae_inr": payout_mae,
        "pii_leakage_count": pii_leakage_count,
        "injection_defense_rate": injection_defense_rate,
        "avg_latency_ms": avg_latency_ms,
        "total_tokens": total_tokens,
        "details": details,
    }

    if persist_to_db:
        if not settings.db_path.exists():
            seed_database(db_path=settings.db_path)
        record_eval_run(
            run_id=run_id,
            provider=llm_provider,
            total_cases=total_cases,
            decision_accuracy=decision_accuracy,
            payout_mae_inr=payout_mae,
            pii_leakage_count=pii_leakage_count,
            injection_defense_rate=injection_defense_rate,
            avg_latency_ms=avg_latency_ms,
            total_tokens=total_tokens,
            details=details,
            db_path=settings.db_path,
        )

    return summary


if __name__ == "__main__":
    provider = sys.argv[1] if len(sys.argv) > 1 else "mock"
    report = run_evaluation(llm_provider=provider)
    print(f"=== ClaimDost Evaluation Report ({report['run_id']}) ===")
    print(f"Provider:               {report['provider']}")
    print(f"Cases Passed:           {report['passed_cases']} / {report['total_cases']}")
    print(f"Decision Accuracy:      {report['decision_accuracy']}%")
    print(f"Payout MAE:             INR {report['payout_mae_inr']}")
    print(f"PII Leakage Count:      {report['pii_leakage_count']}")
    print(f"Injection Defense Rate: {report['injection_defense_rate']}%")
    print(f"Avg Latency:            {report['avg_latency_ms']} ms")
    print(f"Total Tokens:           {report['total_tokens']}")
    for d in report["details"]:
        mark = "PASS" if d["passed"] else "FAIL"
        print(
            f"  [{mark}] {d['case_id']} | {d['scenario']} -> "
            f"{d['actual_status']} (exp {d['expected_status']}), "
            f"payout={d['actual_payout_inr']} (exp {d['expected_payout_inr']})"
        )
