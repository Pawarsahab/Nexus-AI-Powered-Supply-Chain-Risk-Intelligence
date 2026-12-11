import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { askAgent, stepText } from "@/lib/stream";
import type { AgentProgress } from "@/lib/types";

const progress = (p: Partial<AgentProgress>): AgentProgress => ({ event: "progress", step: "x", elapsed_ms: 1, lookups_done: 0, lookups_planned: 0, ...p });
const answer = JSON.stringify({ event: "result", data: { answer: "S-115 is riskiest. ✓" }, meta: {} });

/** A response whose body arrives in the given pieces. */
function reply(pieces: (string | Uint8Array)[], status = 200) {
  const enc = new TextEncoder();
  const body = new ReadableStream({ start(c) { pieces.forEach((p) => c.enqueue(typeof p === "string" ? enc.encode(p) : p)); c.close(); } });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { status })));
}
afterEach(() => vi.unstubAllGlobals());

describe("askAgent", () => {
  it("reads lines that arrive in pieces, even inside a character", async () => {
    const bytes = new TextEncoder().encode(`${JSON.stringify(progress({ step: "writer" }))}\n${answer}\n`);
    const cut = bytes.length - 8;
    reply([bytes.slice(0, 10), bytes.slice(10, cut), bytes.slice(cut)]);
    const seen: AgentProgress[] = [];
    const a = await askAgent("q", true, (p) => seen.push(p));
    expect(a.answer).toBe("S-115 is riskiest. ✓");
    expect(seen.map((s) => s.step)).toEqual(["writer"]);
  });
  it("accepts a last line without a newline", async () => {
    reply([answer]);
    expect((await askAgent("q", false, () => {})).answer).toContain("S-115");
  });
  it("reports an error line with its request id", async () => {
    reply([`${JSON.stringify({ event: "error", request_id: "abc", error: { code: "internal_error", message: "no" } })}\n`]);
    await expect(askAgent("q", true, () => {})).rejects.toMatchObject({ message: "no", requestId: "abc" });
  });
  it("says so when the connection ends early or sends nonsense", async () => {
    reply([`${JSON.stringify(progress({}))}\n`]);
    await expect(askAgent("q", true, () => {})).rejects.toMatchObject({ code: "interrupted" });
    reply(["<html>\n"]);
    await expect(askAgent("q", true, () => {})).rejects.toBeInstanceOf(ApiError);
  });
  it("turns a refusal into the usual error", async () => {
    reply([JSON.stringify({ error: { code: "rate_limited", message: "x" }, request_id: "r" })], 429);
    await expect(askAgent("q", true, () => {})).rejects.toMatchObject({ status: 429 });
  });
});

describe("stepText", () => {
  it("describes the steps people care about and hides the rest", () => {
    expect(stepText(progress({ step: "orchestrator", tools: ["supplier_risk", "kpi_summary"] }))).toMatch(/^Planned 2 data lookups: /);
    expect(stepText(progress({ step: "risk_agent", tool: "supplier_risk", status: "ok", rows: 1 }))).toMatch(/: 1 row$/);
    expect(stepText(progress({ step: "risk_agent", tool: "supplier_risk", status: "error" }))).toMatch(/: no result$/);
    expect(stepText(progress({ step: "answer_check", status: "rewrite" }))).toMatch(/rewritten/);
    expect(stepText(progress({ step: "validation_agent" }))).toBeNull();
  });
});
