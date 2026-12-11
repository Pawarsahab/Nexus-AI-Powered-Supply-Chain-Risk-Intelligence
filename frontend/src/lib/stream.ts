import { ApiError, leaveForLogin, toError } from "./api";
import { words } from "./format";
import type { AgentAnswer, AgentProgress, Envelope } from "./types";

type Line = AgentProgress | ({ event: "result" } & Envelope<AgentAnswer>) | { event: "error"; request_id?: string; error: { code: string; message: string } };

/**
 * Asks the analyst and reports each step as it finishes. The API answers with one JSON object per line and the
 * last line is the answer, so a line can arrive in pieces and is only read once it is complete.
 */
export async function askAgent(question: string, useLlm: boolean, onProgress: (p: AgentProgress) => void): Promise<AgentAnswer> {
  let r: Response;
  try {
    r = await fetch("/api/nexus/agents/ask/stream", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question, use_llm: useLlm }),
    });
  } catch {
    throw new ApiError(0, "network", "The site could not be reached. Check that the frontend server is running.");
  }
  if (r.status === 401) leaveForLogin();
  if (!r.ok || !r.body) throw await toError(r);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  let answer: AgentAnswer | null = null;
  const read = (line: string) => {
    if (!line.trim()) return;
    const x = JSON.parse(line) as Line;
    if (x.event === "progress") onProgress(x);
    else if (x.event === "result") answer = x.data;
    else throw new ApiError(500, x.error.code, x.error.message, [], x.request_id ?? null);
  };
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n");
      rest = lines.pop() ?? "";
      lines.forEach(read);
    }
    read(rest);
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(0, "interrupted", "The connection ended before the answer was complete. Ask again.");
  }
  if (!answer) throw new ApiError(0, "interrupted", "The connection ended before the answer was complete. Ask again.");
  return answer;
}

/** One step in words, or null for a step the reader does not need to see. */
export function stepText(p: AgentProgress): string | null {
  if (p.step === "orchestrator") return p.tools?.length ? `Planned ${p.tools.length} data lookup${p.tools.length === 1 ? "" : "s"}: ${p.tools.map(words).join(", ")}` : "Read the question";
  if (p.tool) return `${words(p.tool)}${p.status === "ok" ? `: ${p.rows ?? 0} row${p.rows === 1 ? "" : "s"}` : ": no result"}`;
  if (p.step === "writer") return "Wrote a draft";
  if (p.step === "answer_check") return { ok: "Checked every number", rewrite: "A number did not match its source, so the draft is being rewritten", replaced: "Used the tables themselves" }[p.status ?? ""] ?? null;
  return null;
}
