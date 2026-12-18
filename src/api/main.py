"""FastAPI server exposing claim processing, HITL review, audit trails, and evaluations."""

from __future__ import annotations

import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from data.seed_db import seed_database
from src.agent.graph import process_claim, resume_claim_hitl
from src.config import BASE_DIR, get_settings
from src.db.repository import (
    get_audit_logs,
    get_claim,
    get_hitl_decisions,
    list_claims,
    list_eval_runs,
    list_policies,
)
from src.rag.ingest import ingest_policies


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if not settings.db_path.exists():
        seed_database()
    if not (settings.chroma_path / "policy_index.json").exists():
        ingest_policies()
    yield


app = FastAPI(
    title="ClaimDost API",
    description="Human-in-the-Loop Agentic AI for Insurance Claims Processing",
    version="1.0.0",
    lifespan=lifespan,
)


class HITLApprovalRequest(BaseModel):
    """Payload submitted by a Claims Officer to approve or reject a paused claim."""

    approved: bool
    reviewer_name: str = Field(default="Claims Officer", min_length=1)
    reviewer_note: str = Field(default="")
    override_amount_inr: int | None = Field(default=None, ge=0)


class EvalTriggerRequest(BaseModel):
    """Request options to trigger the 12-case evaluation suite."""

    provider: str = Field(default="mock")
    api_key: str | None = Field(default=None)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok", "service": "claimdost"}


@app.get("/policies")
def get_policies() -> list[dict[str, Any]]:
    """List all policies in SQLite."""
    return list_policies()


@app.post("/claims/process")
async def process_claim_endpoint(
    file: UploadFile | None = File(default=None),
    raw_text: str | None = Form(default=None),
    claim_id: str | None = Form(default=None),
    ocr_confidence: float | None = Form(default=None),
    llm_provider: str | None = Form(default=None),
    x_llm_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    """Process an uploaded PDF/PNG/TXT claim document or raw text through the LangGraph agent."""
    if file is None and not (raw_text and raw_text.strip()):
        raise HTTPException(
            status_code=400,
            detail="Provide either a claim document file or raw_text.",
        )

    saved_path: Path | None = None
    if file is not None:
        uploads_dir = BASE_DIR / "data" / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(file.filename or "claim.txt").name
        saved_path = uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
        with saved_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

    result = process_claim(
        file_path=saved_path,
        raw_text=raw_text,
        claim_id=claim_id,
        ocr_confidence=ocr_confidence,
        llm_provider=llm_provider,
        api_key=x_llm_api_key,
    )
    return result


@app.post("/claims/{claim_id}/approve")
def approve_claim_endpoint(
    claim_id: str,
    payload: HITLApprovalRequest,
) -> dict[str, Any]:
    """Resume a paused PENDING_HUMAN claim with officer decision."""
    existing = get_claim(claim_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")
    if existing["status"] != "PENDING_HUMAN":
        raise HTTPException(
            status_code=409,
            detail=f"Claim {claim_id} has status {existing['status']} and is not awaiting HITL review.",
        )

    return resume_claim_hitl(
        claim_id=claim_id,
        approved=payload.approved,
        reviewer_name=payload.reviewer_name,
        reviewer_note=payload.reviewer_note,
        override_amount_inr=payload.override_amount_inr,
    )


@app.get("/claims")
def get_claims_endpoint(status: str | None = None) -> list[dict[str, Any]]:
    """List processed claims, optionally filtered by status."""
    return list_claims(status=status)


@app.get("/claims/{claim_id}")
def get_claim_detail_endpoint(claim_id: str) -> dict[str, Any]:
    """Fetch a single claim with its audit logs and HITL history."""
    claim = get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")
    return {
        "claim": claim,
        "audit_logs": get_audit_logs(claim_id),
        "hitl_decisions": get_hitl_decisions(claim_id),
    }


@app.get("/evals")
def get_evals_endpoint(limit: int = 10) -> list[dict[str, Any]]:
    """Return recent evaluation run summaries."""
    return list_eval_runs(limit=limit)


@app.post("/evals/run")
def run_evals_endpoint(payload: EvalTriggerRequest | None = None) -> dict[str, Any]:
    """Execute the 12-case evaluation harness and store metrics."""
    from evals.run_eval import run_evaluation

    provider = payload.provider if payload else "mock"
    api_key = payload.api_key if payload else None
    return run_evaluation(llm_provider=provider, api_key=api_key)
