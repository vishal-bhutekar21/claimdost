# 2. LangGraph Agent & Human-in-the-Loop (HITL) Deep Dive

## Why LangGraph Instead of a Plain Python `if/else` Loop or Basic Prompt Chain?
In real insurance workflows, a claim cannot just run from start to finish in memory:
- High-value claims (`> INR 25,000`), blurry scans (`ocr_confidence < 0.75`), or suspected duplicates must **pause**, wait hours or days for a Claims Officer, and then **resume** right where they left off—even if the server restarts.
- **LangGraph** provides:
  1. A typed shared state (`ClaimState`) across all steps.
  2. Explicit conditional edges (`_route_after_decision`).
  3. Native `interrupt(payload)` + `Command(resume=...)` backed by `SqliteSaver` checkpoints (`data/checkpoints.db`).

---

## State Machine & HITL Interrupt/Resume Flow

![LangGraph HITL State Machine](images/02_langgraph_hitl_state_machine.png)

> **Simple Analogy:** Imagine filling out a bank loan application online and reaching a step that needs manager sign-off. Instead of keeping your browser tab frozen for 2 days, the system **saves your progress to a bookmark (`SqliteSaver` in `data/checkpoints.db`)** and goes to sleep using 0% CPU. Two days later, when the manager clicks Approve, the system opens that exact bookmark (`thread_id = claim_id`) and finishes the rest of the workflow!

---

## Inside `ClaimState` (`src/agent/state.py`)
`ClaimState` is a `TypedDict` passed from node to node. Each node returns only the keys it updates:
- **Document & Security:** `raw_file_path`, `raw_text`, `sanitized_text`, `ocr_confidence`, `ocr_method`, `pii_masked`, `injection_detected`, `injection_matches`
- **Extraction & SQL Context:** `extracted`, `policy_record`, `prior_claims`, `similar_claims`, `remaining_sum_insured_inr`, `waiting_period_check`
- **RAG & Payout:** `policy_clauses`, `payout_calculation`
- **Governance & Output:** `risk_flags`, `requires_human_review`, `human_decision`, `final_status`, `approved_amount_inr`, `decision_reason`
- **Observability:** `provider_used`, `total_tokens`, `total_latency_ms`, `trace`

---

## Node-by-Node Breakdown (`src/agent/graph.py`)

1. **`extract_and_sanitize`**
   - Reads PDF/PNG/TXT via `extract_document()` (or uses pasted `raw_text`).
   - Sanitizes text with `sanitize_ocr_text()`.
   - Calls `extract_claim_structured()` to produce the `ExtractedClaim` Pydantic model.
   - Logs a sanitized summary to `audit_logs` (zero raw PII written to logs).

2. **`sql_policy_and_duplicate_check`**
   - Runs `lookup_policy_and_history()` against SQLite.
   - Adds deterministic flags: `PROMPT_INJECTION_DETECTED`, `LOW_OCR_CONFIDENCE`, `POLICY_NOT_FOUND`, `POLICY_INACTIVE_OR_EXPIRED`, `OUT_OF_POLICY_TERM`, `WAITING_PERIOD_NOT_MET`, `POSSIBLE_DUPLICATE`, `HIGH_VALUE_CLAIM`, `SUM_INSURED_EXHAUSTED`.

3. **`rag_policy_clauses`**
   - Builds a targeted search query from category, diagnosis/reason, vendor, and active risk flags.
   - Calls `retrieve_policy_clauses(query, plan_type, top_k=4)` to fetch matching policy rules and exclusions.

4. **`compute_decision_and_payout`**
   - Checks explicit exclusions (`COSMETIC_EXCLUDED`, motor unlicensed/intoxicated keywords, travel extreme sports) and ambiguous keywords (`pre-existing`, `waterlogged`, `experimental`).
   - Computes exact rupee payout via `calculate_payout()`.
   - Applies 3-tier governance routing:
     - **Hard Reject (`REJECTED`):** Prompt injection, missing/inactive policy, out-of-term incident, waiting period breach, explicit exclusion, or zero remaining Sum Insured.
     - **Escalate (`PENDING_HUMAN`):** High value (`> 25000`), low OCR confidence (`< 0.75`), possible duplicate, or ambiguous exclusion.
     - **Auto-Approve (`APPROVED`):** Clean claim eligible for immediate payout.
   - Writes the initial claim row into SQLite so `PENDING_HUMAN` claims appear immediately in the Review Queue.

5. **`human_approval_gate`**
   - Calls `interrupt(payload)` which saves the full graph state into `data/checkpoints.db` under `thread_id = claim_id` and pauses execution.
   - When the Claims Officer clicks **Approve** or **Reject** (in Streamlit or `POST /claims/{claim_id}/approve`), `resume_claim_hitl()` invokes the graph with `Command(resume={"approved": ..., "reviewer_name": ..., "reviewer_note": ..., "override_amount_inr": ...})`.
   - Records the decision in `hitl_decisions` and passes control to `finalize_and_audit`.

6. **`finalize_and_audit`**
   - Updates the `claims` table with final status and `approved_amount_inr`, and appends the closing entry to `audit_logs`.

---

## Common Technical Interview Questions on LangGraph & HITL

- **Q: How does `resume_claim_hitl` know which paused claim to resume if the FastAPI server restarts?**
  - **A:** Every claim uses `thread_id = claim_id` persisted in `SqliteSaver` (`data/checkpoints.db`). Even after a server restart, `graph.invoke(Command(resume=...), config={"configurable": {"thread_id": claim_id}})` reloads the exact checkpointed state at `human_approval_gate` and continues to `finalize_and_audit`.
- **Q: Why use `interrupt()` instead of just saving `status = PENDING_HUMAN` in SQL and writing a second separate endpoint?**
  - **A:** With `interrupt()`, the entire execution state (`extracted`, `payout_calculation`, `policy_clauses`, `trace`, `total_tokens`) stays consistent inside a single state graph, preventing drift between "submission logic" and "approval logic" and guaranteeing the final audit trail is written by the same `finalize_and_audit` node.
- **Q: What happens if two claims arrive concurrently?**
  - **A:** Each claim gets a unique `claim_id` and isolated LangGraph `thread_id`, and SQLite connections use `check_same_thread=False` with per-invocation checkpoints.
