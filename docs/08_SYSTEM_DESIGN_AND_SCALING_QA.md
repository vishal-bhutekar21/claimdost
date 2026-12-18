# 8. System Design, Scaling & Rapid-Fire Interview Cheat Sheet

In senior or internship-conversion rounds, interviewers often ask: *"Your laptop demo uses SQLite and runs synchronously. How would you scale ClaimDost for 100,000 claims per day at HDFC ERGO?"*

---

## 1. Current Prototype vs. Enterprise Production Architecture

| Component | Current ClaimDost (Free Local Stack) | Enterprise Production Upgrade (100k+ Claims/Day) |
|---|---|---|
| **Database** | Local `SQLite` (`data/claimdost.db`) | Managed **PostgreSQL** with read replicas, connection pooling (`PgBouncer`), and row-level encryption |
| **LangGraph Checkpointer** | `SqliteSaver` (`data/checkpoints.db`) | **`PostgresSaver`** (`langgraph-checkpoint-postgres`) shared across stateless API pods |
| **Document Storage** | Local `data/uploads/` folder | **S3 / GCS** with pre-signed URLs, virus scanning, and KMS encryption at rest |
| **OCR Engine** | `pypdf` + macOS Vision / Pillow | GPU OCR workers (**PaddleOCR / RapidOCR / AWS Textract / Google Document AI**) behind a message queue |
| **Execution Model** | Synchronous `POST /claims/process` | **Async Queue (Celery / Temporal / SQS)**: API returns `202 Accepted` + `claim_id`, workers update status + push webhooks |
| **Policy RAG** | Clause-chunked JSON + Hybrid TF-IDF / Chroma | **Qdrant / `pgvector`** with hybrid dense + BM25 search, cross-encoder reranking, and policy version effective dates |
| **Security & PII** | Regex PII redaction + injection regex | **Regex + Presidio NER + LLM Guardrail classifier** + Vault tokenization (reversible tokens only for authorized officers) |
| **HITL Queue** | Single-queue Streamlit Review tab | **SLA-routed Officer Workbench** (Role-Based Access Control, senior adjuster escalation for `> ₹2L`, dual-approval controls) |
| **Observability** | SQLite `audit_logs` + `eval_runs` | **OpenTelemetry traces + LangSmith / Langfuse + Prometheus/Grafana** alerting on latency spikes, fallback rate, and drift |

---

## 2. Scaling & Design Questions You Might Be Asked

### Q1: "How would you handle a sudden 10x spike in motor claims after a city flood?"
- **Answer:**
  1. Decouple ingestion from OCR/LLM execution: FastAPI uploads the bill to S3 and pushes a job to an async queue (SQS/Kafka), immediately returning a tracking `claim_id`.
  2. Autoscale stateless worker pods based on queue depth.
  3. Cache policy clause RAG results per `(plan_type, category)` in Redis to avoid redundant vector lookups during identical flood claims (`waterlogged engine` / `Clause M3.1`).
  4. Apply rate-limit-aware LLM routing across multiple free/paid keys or self-hosted vLLM workers so one provider's 429 throttle doesn't stall the queue.

### Q2: "What if a policy wording PDF gets updated mid-year? How do you avoid citing the wrong clause for an old claim?"
- **Answer:** Add `policy_version` and `effective_from` / `effective_to` metadata to every chunk during `ingest_policies()`, then filter RAG retrieval by both `plan_type` AND the policy's `start_date` version so a 2025 claim is always judged against 2025 clauses, not 2027 revisions.

### Q3: "How do you detect subtle fraud beyond exact duplicate dates?"
- **Answer:** Right now `find_similar_claims()` checks same `policy_id` + `incident_date` + normalized vendor or amount within ₹500. In production, I would add:
  - **Perceptual image hashing (pHash)** on scanned bills to catch the same receipt image reused with edited dates.
  - **Cross-policy anomaly checks** (same hospital bill invoice number appearing across two different policyholders).
  - **Velocity rules** (multiple unrelated claims from the same device/IP or garage within 48 hours).

### Q4: "How do you test changes before deploying to production?"
- **Answer:** Run `pytest` on every PR plus `evals/run_eval.py` in CI as a release gate: block deployment if Decision Accuracy drops below `100%`, Payout MAE `> 0`, PII Leakage `> 0`, or Injection Defense `< 100%`.

---

## 3. Rapid-Fire Cheat Sheet (Memorize These Numbers)

- **Workflow Nodes:** `6` (`extract_and_sanitize` → `sql_policy_and_duplicate_check` → `rag_policy_clauses` → `compute_decision_and_payout` → `human_approval_gate` → `finalize_and_audit`)
- **Database Tables:** `5` (`policies`, `claims`, `audit_logs`, `hitl_decisions`, `eval_runs`)
- **Policy Plans & Clauses:** `3` plans (`HEALTH`, `MOTOR`, `TRAVEL`) + shared exclusions = `21` indexed clauses
- **Governance Thresholds:** High value `> INR 25,000` · Low OCR confidence `< 0.75` · Initial health waiting period `30 days`
- **Payout Formula:** `min(round(max(0, claimed - deductible) * (1 - copay / 100)), remaining_sum_insured)`
- **LLM Fallback Chain:** `Gemini (gemini-3.5-flash-lite)` → `Groq (llama-3.3-70b-versatile)` → `mock (deterministic)`
- **Verified Benchmarks:** `10/10` pytest passing · `12/12` evals passing (`100%` decision accuracy, `INR 0.0` payout MAE, `0` PII leaks, `100%` injection defense)
