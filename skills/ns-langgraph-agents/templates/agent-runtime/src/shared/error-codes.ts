/** Canonical agent HTTP / SSE error codes. */

export const AGENT_ERROR = {
  LATENCY_BUDGET: "AGENT-LATENCY-BUDGET",
  CLIENT_CANCEL: "AGENT-CLIENT-CANCEL",
  LLM_FAILURE: "AGENT-LLM-FAILURE",
  LLM_TIMEOUT: "AGENT-LLM-TIMEOUT",
  INTERNAL: "AGENT-INTERNAL",
  HITL_APPROVER_REQUIRED: "AGENT-HITL-APPROVER-REQUIRED",
  HITL_NOT_PENDING: "AGENT-HITL-NOT-PENDING",
  HITL_INVALID_DECISION: "AGENT-HITL-INVALID-DECISION",
  UNAUTHORIZED: "AGENT-UNAUTHORIZED",
  IDENTITY_REQUIRED: "AGENT-IDENTITY-REQUIRED",
  THREAD_NOT_FOUND: "AGENT-THREAD-NOT-FOUND",
  THREAD_BINDING_MISMATCH: "AGENT-THREAD-BINDING-MISMATCH",
  TURN_IN_PROGRESS: "AGENT-TURN-IN-PROGRESS",
  GUARD_BLOCKED: "AGENT-GUARD-BLOCKED",
  GUARD_UNAVAILABLE: "AGENT-GUARD-UNAVAILABLE",
} as const;

export type AgentErrorCode =
  (typeof AGENT_ERROR)[keyof typeof AGENT_ERROR];

const AGENT_CODES: ReadonlySet<string> = new Set(Object.values(AGENT_ERROR));

/** Agent code of an error; provider and driver codes stay in the log. */
export function agentErrorCodeOf(err: unknown): string {
  const code = errorCodeOf(err);
  return code && AGENT_CODES.has(code) ? code : AGENT_ERROR.INTERNAL;
}

/** Stable code from thrown errors that carry `.code`. */
export function errorCodeOf(err: unknown): string | undefined {
  if (err && typeof err === "object" && "code" in err) {
    const code = (err as { code: unknown }).code;
    return typeof code === "string" || typeof code === "number"
      ? String(code)
      : undefined;
  }
  return undefined;
}
