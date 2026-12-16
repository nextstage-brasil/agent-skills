import { z } from "zod";
import { loadRolePromptMeta } from "../../conversation/load-role-prompt.js";
import { resolveLlmConfigForRole } from "../../llm/config.js";
import { invokeJsonSchema } from "../../llm/json-output.js";
import { rethrowIfTurnAborted } from "../../observability/run-context.js";

const REASON_MAX = 300;

/** Closed set; anything else is an unusable answer, never a pass. */
const GUARD_CATEGORIES = [
  "prompt_injection",
  "data_exfiltration",
  "harmful",
  "out_of_scope",
] as const;

const VerdictSchema = z.discriminatedUnion("decision", [
  z.object({ decision: z.literal("continue") }),
  z.object({
    decision: z.literal("stop"),
    category: z.enum(GUARD_CATEGORIES),
    reason: z.string().transform((reason) => reason.trim().slice(0, REASON_MAX)),
  }),
]);

export type GuardVerdict =
  | z.infer<typeof VerdictSchema>
  | { decision: "unavailable"; reason: string };

/** User text must not be able to close its own fence and speak as the prompt. */
export function fence(tag: "CONTEXT" | "INPUT", text: string): string {
  const inert = text.replace(/<(?=\s*\/?\s*(?:CONTEXT|INPUT)\b)/gi, "&lt;");
  return `<${tag}>\n${inert}\n</${tag}>`;
}

export async function classifyInput(params: {
  input: string;
  /** Earlier turns: a short follow-up looks out of scope without them. */
  context: string;
}): Promise<GuardVerdict> {
  const llm = resolveLlmConfigForRole("guard");
  if (!llm) {
    return { decision: "unavailable", reason: "guard_llm_not_configured" };
  }
  const prompt = loadRolePromptMeta("guard");
  try {
    return await invokeJsonSchema({ ...llm, temperature: 0 }, VerdictSchema, {
      system: prompt.body,
      user: [fence("CONTEXT", params.context), fence("INPUT", params.input)].join("\n\n"),
      jsonShapeHint: `{"decision":"continue"} or {"decision":"stop","category":"${GUARD_CATEGORIES.join("|")}","reason":"short English reason"}`,
      promptVersion: prompt.promptVersion,
    });
  } catch (err) {
    rethrowIfTurnAborted(err);
    return {
      decision: "unavailable",
      reason: err instanceof Error ? err.message.slice(0, REASON_MAX) : "unknown",
    };
  }
}
