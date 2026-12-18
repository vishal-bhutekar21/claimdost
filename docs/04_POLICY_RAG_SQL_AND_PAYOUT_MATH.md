# 4. Policy RAG, SQL Verification & Deterministic Payout Math

## Why Combine RAG + SQL Instead of Pure RAG?
- **SQL (`src/db/repository.py`)** handles exact structured facts that change per customer: Is policy `POL-HLTH-1003` `ACTIVE` or `EXPIRED`? Did `CLM-SEED-001` already claim ₹14,500 on `2026-10-12` at `Apollo Spectra Hospital`? How much Sum Insured remains after prior approved claims?
- **RAG (`src/rag/ingest.py` & `retriever.py`)** handles unstructured policy wording rules and exclusions: Is cosmetic dermatology (`Clause E4.1`), windshield glass (`Clause M1.2`), or a 9-hour flight delay (`Clause T1.2`) covered?

---

## Data & Decision Flow Diagram

![Policy RAG, SQL and Deterministic Payout Flow](images/04_rag_sql_payout_flow.png)

> **Interview Soundbite:** *"I split the brain into two halves: **SQLite** owns hard facts that belong to one customer (policy active dates, waiting period days, duplicate claims, remaining cover), while **RAG** owns unstructured legal rules across policy PDFs (like Clause E4.1 cosmetic exclusions)."*

---

## How Policy RAG Works (`src/rag/`)

### 1. Clause-Aware Chunking (`src/rag/ingest.py`)
Instead of blindly splitting text every 500 characters (which cuts clauses in half!), `parse_policy_chunks()` parses markdown headings matching:
`^##\s+(Clause\s+[A-Z]?\d+(?:\.\d+)?)\s*:\s*(.+)$`
Each chunk stores structured metadata:
- `clause_id` (e.g., `Clause E4.1`, `Clause M1.2`, `Clause T1.2`)
- `title` (e.g., `Cosmetic, Wellness & Non-Medical Expenses`)
- `plan_type` (`HEALTH`, `MOTOR`, `TRAVEL`, or `ALL` for shared exclusions)
- `source` (`health_shield_policy.md`, etc.)

### 2. Metadata-Filtered Retrieval (`src/rag/retriever.py`)
- Filters chunks to `{plan_type, "ALL"}` so a Motor claim never accidentally retrieves Health-only waiting rules.
- Supports **ChromaDB + `all-MiniLM-L6-v2`** when available and includes a persistent **Hybrid TF-IDF Cosine + Keyword Overlap** index (`data/chroma_db/policy_index.json`) so retrieval runs instantaneously in pure Python/NumPy with zero model download failures.

---

## SQLite Database Schema (`src/db/schema.sql`)

| Table | Purpose | Key Columns |
|---|---|---|
| `policies` | Policyholder contracts | `policy_id`, `plan_type`, `status`, `start_date`, `end_date`, `sum_insured_inr`, `deductible_inr`, `copay_percent`, `waiting_period_days` |
| `claims` | Processed & pending claims | `claim_id`, `policy_id`, `claimed_amount_inr`, `approved_amount_inr`, `ocr_confidence`, `status`, `risk_flags`, `cited_clauses`, `thread_id` |
| `audit_logs` | Step-by-step observability | `claim_id`, `step_name`, `input_summary`, `output_summary`, `latency_ms`, `tokens_used` |
| `hitl_decisions` | Officer review records | `claim_id`, `reviewer_name`, `action`, `reviewer_note`, `approved_amount_inr`, `decided_at` |
| `eval_runs` | Historical eval benchmarks | `run_id`, `provider`, `decision_accuracy`, `payout_mae_inr`, `pii_leakage_count`, `injection_defense_rate`, `details_json` |

---

## Deterministic Payout Formula (`src/agent/tools.py`)

LLMs are notoriously unreliable at arithmetic. In ClaimDost, `calculate_payout()` computes every rupee deterministically:

$$\text{after\_deductible} = \max(0,\ \text{claimed\_amount\_inr} - \text{deductible\_inr})$$
$$\text{after\_copay} = \text{round}\left(\text{after\_deductible} \times \left(1 - \frac{\text{copay\_percent}}{100}\right)\right)$$
$$\text{eligible\_payout\_inr} = \min(\text{after\_copay},\ \max(0,\ \text{remaining\_sum\_insured\_inr}))$$

**Example (from `EVAL-01`):**
- Claimed = ₹18,000 | Deductible = ₹2,000 | Co-pay = 10% | Remaining Sum Insured = ₹500,000
- `after_deductible` = `18,000 - 2,000 = 16,000`
- `after_copay` = `16,000 * 0.90 = 14,400`
- `eligible_payout_inr` = `min(14,400, 500,000) = ₹14,400`

**Example with Remaining Sum Insured Cap (`POL-HLTH-1002`):**
- Total Sum Insured = ₹100,000, prior approved claim `CLM-SEED-002` used ₹85,000 → `remaining_sum_insured_inr = ₹15,000`.
- Even if a new claim computes `after_copay = ₹26,100`, `eligible_payout_inr` is automatically capped at `₹15,000` (`capped_by_sum_insured = True`).

---

## Technical Interview Q&A on RAG, SQL & Payout Math

- **Q: Why chunk policies by heading instead of fixed token size?**
  - **A:** Legal policy clauses are self-contained units. Splitting by `## Clause X.Y` preserves complete rules and allows exact clause citation (`Clause E4.1`) in the UI, database, and officer review queue.
- **Q: How do you prevent duplicate claim payouts?**
  - **A:** `find_similar_claims()` queries non-rejected claims matching `(policy_id, incident_date)` and checks whether the normalized `hospital_or_vendor` matches or the claimed amount is within ₹500—raising `POSSIBLE_DUPLICATE` and routing to HITL.
