# 1. System Architecture & End-to-End Workflow

## What Problem Does ClaimDost Solve?
Insurance claim verification involves reading messy hospital/garage/travel bills, checking whether the policyholder's plan is active and past waiting periods, verifying exclusions buried inside long policy documents, computing exact payouts (deductible, co-pay, remaining coverage), and escalating risky claims to a human Claims Officer—all while protecting customer PII (Aadhaar, PAN, phone, bank details) and stopping prompt-injection attacks hidden inside uploaded bills.

**ClaimDost** solves this by combining:
1. **Deterministic Python & SQL rules** for things that must NEVER hallucinate (policy status, waiting period math, duplicate detection, rupee payout calculation).
2. **An LLM + RAG** only where language understanding is genuinely needed (parsing unstructured receipt text into JSON and retrieving matching policy clauses).
3. **A persistent Human-in-the-Loop (HITL) gate** using LangGraph `interrupt()` + `SqliteSaver` so high-risk claims pause cleanly and wait for a Claims Officer.

---

## End-to-End Architecture Flowchart

![ClaimDost End-to-End Architecture](images/01_end_to_end_architecture.png)

> **Simple Analogy:** Think of ClaimDost like a smart hospital billing desk with three specialists:
> 1. **The Security Guard (`security.py`)** blacks out Aadhaar/PAN numbers and throws away fake override notes before anyone reads the bill.
> 2. **The Clerk + Policy Librarian (`llm.py` + `sql` + `rag`)** types the bill neatly into a form, checks the customer's contract in the database, and looks up exact policy clauses.
> 3. **The Branch Manager (`human_approval_gate`)** steps in *only* when the bill is big (`> ₹25,000`), blurry (`OCR < 0.75`), or looks like a duplicate—otherwise it settles cleanly right away.

---

## Tech Stack (Why Each Tool Was Chosen)

| Layer | File / Module | Tool Used | Why We Chose It (Interview Answer) |
|---|---|---|---|
| **Agent Graph** | `src/agent/graph.py` | `langgraph` + `SqliteSaver` | Gives explicit stateful routing, persistence across server restarts, and native `interrupt()` / `Command(resume=...)` for HITL. |
| **LLM Extraction** | `src/llm.py` | Gemini `gemini-3.5-flash-lite` -> Groq `llama-3.3-70b-versatile` -> `mock` | Structured Pydantic output (`ExtractedClaim`) with automatic fallback and token/latency tracking. |
| **OCR & PDFs** | `src/ocr/extractor.py` | `pypdf` + macOS Vision / Pillow (optional `pymupdf` / `rapidocr`) | Reads digital PDFs and scanned images locally at $0 cost and scores scan blurriness via edge variance. |
| **Security** | `src/security.py` | Regex PII Redactor + Injection Stripper | Masks Aadhaar, PAN, phone, email, UPI, and bank accounts before text reaches any LLM, and blocks embedded override commands. |
| **Policy RAG** | `src/rag/ingest.py`, `retriever.py` | Clause chunking + Hybrid TF-IDF / ChromaDB | Splits markdown policies by clause ID (`Clause E4.1`, etc.) and filters by `plan_type` (`HEALTH`, `MOTOR`, `TRAVEL`, `ALL`). |
| **Database** | `src/db/schema.sql`, `repository.py` | SQLite (`sqlite3`) | Zero-setup relational store for `policies`, `claims`, `audit_logs`, `hitl_decisions`, and `eval_runs`. |
| **API & UI** | `src/api/main.py`, `ui/app.py` | FastAPI + Streamlit | Clean REST API + minimalistic hybrid UI that works via HTTP when FastAPI is running or directly in local mode. |
| **Testing & Evals** | `tests/`, `evals/run_eval.py` | `pytest` + 12-case eval harness | Verifies 100% decision accuracy, INR 0.0 payout MAE, 0 PII leaks, and 100% prompt-injection defense. |

---

## 30-Second & 2-Minute Interview Pitch

### 30-Second Version
> "I built **ClaimDost**, an autonomous Human-in-the-Loop insurance claims processing agent using LangGraph, FastAPI, Streamlit, and SQLite. It extracts text locally from PDF and image bills, redacts PII and strips prompt injections before calling Gemini or Groq for structured extraction, checks policy rules and duplicates in SQL, retrieves exact policy clauses via RAG, and computes payouts deterministically in Python—pausing high-risk claims at a persistent LangGraph `interrupt()` gate for officer approval."

### 2-Minute Technical Walkthrough
1. **Ingestion & Safety First:** When a bill arrives, `extract_document()` parses PDFs or runs image OCR with edge-sharpness confidence scoring. Before any LLM sees the text, `sanitize_ocr_text()` strips override instructions and masks Aadhaar, PAN, phone, email, UPI, and bank account numbers while keeping `policy_id`, holder name, and vendor unmasked so SQL lookup still works.
2. **Structured Extraction + Deterministic Verification:** The LLM only converts sanitized text into a strict Pydantic `ExtractedClaim` object. Next, `sql_policy_and_duplicate_check` deterministically checks policy existence, `ACTIVE` status, term dates, 30-day waiting periods, remaining Sum Insured, and duplicate claims.
3. **Policy RAG + Governance Gate:** `rag_policy_clauses` pulls the top-4 relevant policy/exclusion clauses. `compute_decision_and_payout` applies the exact formula `max(0, claimed - deductible) * (1 - copay/100)` capped at remaining Sum Insured, then either hard-rejects violations (including prompt injections under Clause E4.5), auto-approves clean low-value claims, or triggers LangGraph `interrupt()` so a Claims Officer can review and resume from `SqliteSaver`.
4. **Evaluation Harness:** I backed it with 10 `pytest` tests and a 12-case evaluation script measuring decision accuracy, rupee payout error, PII leakage, prompt-injection block rate, latency, and token usage.
