import { AGENT_ERROR } from "../shared/error-codes.js";
import { asRecord } from "../shared/records.js";
import type { InterruptPayload } from "./stream-types.js";
import {
  collectInterruptBuckets,
  interruptValue,
} from "./pending-interrupt.js";

export type HitlResumeBody = {
  /** Option id, or approve/reject. */
  decision?: string;
  /** Free text, for questions that are not approvals. */
  answer?: string;
  approver_id?: string;
  approver_role?: string;
  always_escalate?: boolean;
  intent_category?: string;
  edited_args?: unknown;
  resume?: unknown;
};

export class HitlResumeError extends Error {
  readonly code: string;

  constructor(code: string, message?: string) {
    super(message ?? code);
    this.name = "HitlResumeError";
    this.code = code;
  }
}

/** Approval needs an explicit yes: a missing or unknown decision is a rejection. */
export function canonicalDecisionOutcome(
  decision: string | undefined,
): "approved" | "rejected" {
  const raw = decision?.trim().toLowerCase();
  return raw === "approve" || raw === "approved" ? "approved" : "rejected";
}

type HitlDecision = {
  decision: string;
  outcome: "approved" | "rejected" | "answered";
  answer?: string;
};

function isApprovalGate(pending: InterruptPayload): boolean {
  return pending.options.some(
    (option) => canonicalDecisionOutcome(option.id) === "approved",
  );
}

const YES_NO = /^(approved?|reject(ed)?)$/i;

/**
 * The pending interrupt is the source of truth for what may be answered:
 * an offered option always counts; an approval gate otherwise resolves to approved/rejected;
 * a question gate otherwise needs free text.
 */
export function resolveHitlDecision(
  body: HitlResumeBody,
  pending: InterruptPayload | null = null,
): HitlDecision {
  const option = pending?.options.find((o) => o.id === body.decision);
  if (option && !YES_NO.test(option.id)) {
    return { decision: option.id, outcome: "answered", answer: option.label };
  }
  if (!pending || isApprovalGate(pending)) {
    const outcome = canonicalDecisionOutcome(body.decision);
    return { decision: outcome, outcome };
  }
  const answer = body.answer?.trim();
  if (!answer) {
    throw new HitlResumeError(AGENT_ERROR.HITL_INVALID_DECISION);
  }
  return { decision: "answered", outcome: "answered", answer };
}

function payloadAlwaysEscalate(item: unknown): boolean {
  const value = interruptValue(item);
  return value?.always_escalate === true;
}

/** Interrupt snapshot is SoT. Client `always_escalate` flag is not sufficient. */
export function interruptRequiresApprover(state: unknown): boolean {
  return collectInterruptBuckets(state).some((item) =>
    payloadAlwaysEscalate(item),
  );
}

export function alwaysEscalateEffective(
  body: HitlResumeBody,
  graphState: unknown,
): boolean {
  return interruptRequiresApprover(graphState) || body.always_escalate === true;
}

/** Always-escalate HITL resume MUST identify the human approver. */
export function assertHitlResumeApprover(body: HitlResumeBody): void {
  if (body.always_escalate !== true) {
    return;
  }
  const id = body.approver_id?.trim();
  const role = body.approver_role?.trim();
  if (!id || !role) {
    throw new HitlResumeError(AGENT_ERROR.HITL_APPROVER_REQUIRED);
  }
}

export function buildHitlResumePayload(
  body: HitlResumeBody,
  alwaysEscalate: boolean,
  pending: InterruptPayload | null = null,
): Record<string, unknown> {
  const nested = asRecord(body.resume) ?? {};
  return {
    ...nested,
    ...resolveHitlDecision(body, pending),
    approver_id: body.approver_id ?? nested.approver_id ?? null,
    approver_role: body.approver_role ?? nested.approver_role ?? null,
    intent_category: body.intent_category ?? nested.intent_category ?? null,
    always_escalate: alwaysEscalate,
    edited_args: body.edited_args ?? nested.edited_args ?? null,
  };
}

export function hitlTurnDecisionEvent(
  resumePayload: Record<string, unknown>,
  decidedAt: Date,
): Record<string, unknown> {
  return {
    decision_actor: "human",
    approver_id: resumePayload.approver_id ?? null,
    approver_role: resumePayload.approver_role ?? null,
    decided_at: decidedAt.toISOString(),
    decision_outcome: resumePayload.outcome ?? null,
    always_escalate: resumePayload.always_escalate === true,
    intent_category: resumePayload.intent_category ?? null,
  };
}
