# ADR 0009: Agent architecture, tool boundary and approval queue (Phase 11)

Status: accepted, 2026-12-09. Requirements: FR-G-1 to FR-G-6, FR-G-8; NFR-SEC (no free-form SQL).

## Context

Phase 11 turns the outputs of Phases 4 to 10 (KPIs, delay predictions, supplier risk, forecasts and inventory
policy, network criticality, optimisation runs and proposals, the document library) into a question-answering
assistant. The LLM is Groq's free tier (decided by the project owner on 2026-12-09): about 30 requests and 8K tokens a
minute, so every question must use few, small LLM calls, and the system must keep working when Groq is down.

## Decisions

1. **LangGraph state graph with one node per agent.** `orchestrator` (classify and plan) routes each planned
   step to the specialist agent that owns its tool (`analytics`, `risk`, `forecast`, `network`, `optimization`,
   `knowledge`), then `validation_agent`, `decision_agent`, `writer` and `answer_check` (which loops back to
   the writer once). Tool ownership is configuration (`configs/agents.yaml`), so routing is auditable.
2. **The LLM never touches the database.** It may only name registered tools and give arguments; every tool has
   a pydantic argument model (enums for metrics and groupings, patterns for codes, bounded integers) and runs
   fixed parameterised SQL or an earlier phase's function. Unknown tools and write tools in a plan are dropped,
   arguments are repaired by dropping invalid fields or the step is dropped.
3. **Two LLM calls per question**: one for classification and plan together (JSON mode), one for the answer.
   Rules classify and plan when Groq is unavailable or its plan is unusable, and a deterministic template
   answer replaces an LLM answer that fails the check, so every question gets an evidence-backed reply.
4. **Numbers are checked, not trusted.** Every figure in an LLM answer must be a rounding or truncation of a
   value in the tool results (or that value x100 for a percentage), and every line with figures must cite its
   result as [T#]. One rewrite with the problems listed, then the template answer.
5. **Bounded execution (FR-G-5).** At most 2 retries per step (transient database errors, or repaired
   arguments), 12 tool calls per question including review requests, 4 plan steps, LangGraph recursion limit 40.
6. **Agents propose, people decide (FR-G-8).** The decision agent derives recommendations from the evidence
   with fixed rules (critical supplier, reorder with stockout probability at least 0.2, infeasible live plan,
   pending proposals). It files at most 3 pending rows in `app.approval_requests`, only when the question asks
   for action and the role is allowed, and never duplicates a pending request. No tool changes an operational
   table; approving or rejecting is left to the Phase 13 API.
7. **Everything is traced** in `app.agent_traces`: plan, every tool attempt with arguments, status, error and
   time, the evidence, LLM and tool call counts, latency and model.
8. **Executive report (FR-G-6)** is built from the same tools with fixed arguments: tables straight from the
   tool results, a summary drafted by Groq that must pass the same check, otherwise a rule-written summary.
   Markdown and PDF (fpdf2, core fonts, no system dependencies).

## Consequences

- Answers can only be as good as the tools: questions outside them get "the results do not answer this".
- The check rejects correct answers that compute new numbers (sums, differences); the writer is told not to.
- The rules path is a baseline, not tuned to the evaluation questions; its misses are reported.
