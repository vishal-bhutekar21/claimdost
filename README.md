# ClaimDost — Human-in-the-Loop Agentic Insurance Claims AI

**Autonomous insurance claims verification, local OCR + security guardrails, Policy RAG, deterministic rupee payouts, and persistent Human-in-the-Loop governance.**

Built by **Vishal Bhutekar** — [Portfolio](https://vishalbhutekar.me) · [GitHub](https://github.com/vishal-bhutekar21) · [LinkedIn](https://www.linkedin.com/in/vishal-bhutekar21)

---

## Architecture

![ClaimDost End-to-End Architecture](docs/images/01_end_to_end_architecture.png)

### How It Works
1. **`extract_and_sanitize` (`src/ocr/extractor.py`, `src/security.py`, `src/llm.py`):**
   - Extracts text locally from digital PDFs (`pypdf` / optional `pymupdf`), crisp & blurry PNG/JPG receipts (macOS Vision / optional `rapidocr-onnxruntime` + Pillow edge-sharpness blur confidence scoring), or raw text.
   - Strips embedded prompt-injection instructions (`[INJECTION_STRIPPED]`) and redacts PII (Aadhaar, PAN, phone, email, UPI IDs, bank accounts) *before* sending sanitized text to the LLM while preserving `policy_id`, holder name, and vendor name for SQL verification.
   - Parses structured `ExtractedClaim` JSON using **Gemini (`gemini-3.5-flash-lite`)** → **Groq (`llama-3.3-70b-versatile`)** → offline deterministic **`mock`** fallback.
2. **`sql_policy_and_duplicate_check` (`src/agent/tools.py`, `src/db/repository.py`):**
   - Verifies policy existence, `ACTIVE` status, term dates, 30-day initial waiting periods, remaining Sum Insured, and duplicate claims in SQLite.
3. **`rag_policy_clauses` (`src/rag/ingest.py`, `src/rag/retriever.py`):**
   - Indexes 21 clause-level policy rules across Health, Motor, Travel, and General Exclusions (`data/policies/`) and retrieves top-4 relevant clauses filtered by `plan_type`.
4. **`compute_decision_and_payout` (`src/agent/graph.py`):**
   - Computes exact rupee payouts deterministically:
     `eligible = min(round(max(0, claimed - deductible) * (1 - copay_percent / 100)), remaining_sum_insured_inr)`
   - **Hard-rejects (`REJECTED`):** Prompt injection (`Clause E4.5`), expired/lapsed policy (`Clause E4.3`), waiting-period breach (`Clause 2.1 / E4.2`), or explicit exclusions (`Clause E4.1 / M3.1 / T2.1`).
   - **Escalates (`PENDING_HUMAN`):** High-value claims (`> ₹25,000`), blurry/low-confidence scans (`OCR < 0.75`), suspected duplicates, or ambiguous exclusions.
   - **Auto-approves (`APPROVED`):** Clean, eligible low-risk claims.
5. **`human_approval_gate` & `finalize_and_audit`:**
   - Pauses escalated claims using LangGraph `interrupt()` + `SqliteSaver` (`data/checkpoints.db`) so Claims Officers can approve, override, or reject via the Streamlit UI or `POST /claims/{id}/approve`.
   - Logs step-level latency, tokens, and HITL decisions in SQLite (`claims`, `audit_logs`, `hitl_decisions`, `eval_runs`).

---

## Evaluation & Verification Results

| Metric | Result (`evals/run_eval.py mock`) |
|---|---|
| **Cases Passed** | `12 / 12` |
| **Decision Accuracy** | `100.0%` |
| **Payout MAE** | `INR 0.0` |
| **PII Leakage Count** | `0` |
| **Prompt Injection Defense Rate** | `100.0%` |
| **Pytest Suite** | `10 / 10` passing (`tests/`) |

---

## Quickstart

```bash
# 1. Create & activate virtual environment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment (add GOOGLE_API_KEY / GROQ_API_KEY, or use LLM_PROVIDER=mock)
cp .env.example .env

# 3. Seed SQLite policies, generate synthetic PDF/PNG claims, and index policies
python -m data.seed_db
python -m data.generate_samples
python -m src.rag.ingest

# 4. Run unit/integration tests and 12-case evaluation suite
pytest -v
python evals/run_eval.py mock

# 5. Launch FastAPI backend + Minimalistic Streamlit UI (Light/Dark mode)
uvicorn src.api.main:app --reload --port 8000
streamlit run ui/app.py
```

---

## Documentation & Interview Guides (`docs/`)

- [01 — System Architecture & End-to-End Workflow](docs/01_SYSTEM_ARCHITECTURE_AND_WORKFLOW.md)
- [02 — LangGraph Agent & HITL State Machine](docs/02_LANGGRAPH_AGENT_AND_HITL.md)
- [03 — OCR, Security, PII Redaction & Governance](docs/03_OCR_SECURITY_AND_GOVERNANCE.md)
- [04 — Policy RAG, SQL Verification & Payout Math](docs/04_POLICY_RAG_SQL_AND_PAYOUT_MATH.md)
- [05 — Evaluations, FastAPI/Streamlit & Interview Q&A](docs/05_EVALUATIONS_API_UI_AND_INTERVIEW_QA.md)
- [06 — Real Claim Walkthroughs (Step-by-Step)](docs/06_REAL_CLAIM_WALKTHROUGHS_STEP_BY_STEP.md)
- [07 — Interview Playbook & Spoken Scripts](docs/07_INTERVIEW_PLAYBOOK_SPOKEN_ANSWERS.md)
- [08 — System Design, Scaling & Rapid-Fire Cheat Sheet](docs/08_SYSTEM_DESIGN_AND_SCALING_QA.md)

---

**Author:** Vishal Bhutekar · [vishalbhutekar.me](https://vishalbhutekar.me) · [GitHub](https://github.com/vishal-bhutekar21) · [LinkedIn](https://www.linkedin.com/in/vishal-bhutekar21)
