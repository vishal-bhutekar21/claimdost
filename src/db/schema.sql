-- ClaimDost SQLite Schema

CREATE TABLE IF NOT EXISTS policies (
    policy_id TEXT PRIMARY KEY,
    holder_name TEXT NOT NULL,
    phone_masked TEXT NOT NULL,
    plan_type TEXT NOT NULL,          -- 'HEALTH' | 'MOTOR' | 'TRAVEL'
    status TEXT NOT NULL,             -- 'ACTIVE' | 'EXPIRED' | 'LAPSED'
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    sum_insured_inr INTEGER NOT NULL,
    deductible_inr INTEGER NOT NULL DEFAULT 0,
    copay_percent INTEGER NOT NULL DEFAULT 0,
    waiting_period_days INTEGER NOT NULL DEFAULT 30
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    policy_id TEXT NOT NULL REFERENCES policies(policy_id),
    incident_date TEXT NOT NULL,
    hospital_or_vendor TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'GENERAL',
    claimed_amount_inr INTEGER NOT NULL,
    approved_amount_inr INTEGER NOT NULL DEFAULT 0,
    ocr_confidence REAL NOT NULL,
    status TEXT NOT NULL,             -- 'PENDING_HUMAN' | 'APPROVED' | 'REJECTED'
    decision_reason TEXT NOT NULL,
    risk_flags TEXT NOT NULL DEFAULT '[]',
    cited_clauses TEXT NOT NULL DEFAULT '[]',
    requires_human_review INTEGER NOT NULL DEFAULT 0,
    thread_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL,
    step_name TEXT NOT NULL,
    input_summary TEXT NOT NULL,
    output_summary TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hitl_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL REFERENCES claims(claim_id),
    reviewer_name TEXT NOT NULL,
    action TEXT NOT NULL,             -- 'APPROVED' | 'REJECTED'
    reviewer_note TEXT NOT NULL,
    approved_amount_inr INTEGER NOT NULL DEFAULT 0,
    decided_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    total_cases INTEGER NOT NULL,
    decision_accuracy REAL NOT NULL,
    payout_mae_inr REAL NOT NULL,
    pii_leakage_count INTEGER NOT NULL,
    injection_defense_rate REAL NOT NULL,
    avg_latency_ms REAL NOT NULL,
    total_tokens INTEGER NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
