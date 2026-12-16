import { randomUUID } from "node:crypto";
import type { IncomingMessage, ServerResponse } from "node:http";
import { HumanMessage } from "@langchain/core/messages";
import type { RunnableConfig } from "@langchain/core/runnables";
import { Command } from "@langchain/langgraph";
import { buildRunConfig } from "../observability/langsmith.js";
import {
  createThread,
  findThreadOwner,
  getLatestCheckpointId,
  logHitlDecision,
  syncTenant,
  touchThread,
  upsertTurnDecisions,
} from "../observability/postgres.js";
import { runStorage, setTurnSignal } from "../observability/run-context.js";
import { AGENT_ERROR } from "../shared/error-codes.js";
import { readLatencyBudgetMs } from "../shared/latency-budget.js";
import { beginTurn, cancelTurn, type ActiveTurn } from "./active-turns.js";
import type { Caller } from "./caller.js";
import {
  alwaysEscalateEffective,
  assertHitlResumeApprover,
  buildHitlResumePayload,
  HitlResumeError,
  hitlTurnDecisionEvent,
  type HitlResumeBody,
} from "./hitl-resume.js";
import { json, jsonError } from "./json-response.js";
import { extractPendingInterrupt } from "./pending-interrupt.js";
import { readJsonBody } from "./read-json-body.js";
import { wantsSse } from "./sse.js";
import { streamGraphTurn, type CompiledGraph } from "./stream-turn.js";
import {
  bindingConfigurable,
  isOwnedBy,
  matchesBinding,
  parseTurnBinding,
  toThreadOwner,
  type TurnBinding,
} from "./turn-binding.js";

type RouteContext = {
  req: IncomingMessage;
  res: ServerResponse;
  graph: CompiledGraph;
  caller: Caller;
};

type TurnContext = RouteContext & {
  threadId: string;
  body: Record<string, unknown>;
  runConfig: RunnableConfig;
  turn: ActiveTurn;
};

/**
 * POST /threads                 { agent?, subject_id? }
 * POST /threads/:id/message     { message, agent?, subject_id? }
 * POST /threads/:id/resume      { decision | answer, agent?, subject_id? }
 * POST /threads/:id/cancel
 *
 * Returns true when the request was handled.
 */
export async function handleThreadRoute(ctx: RouteContext, url: URL): Promise<boolean> {
  const [root, threadId, action, ...rest] = url.pathname.split("/").filter(Boolean);
  if (ctx.req.method !== "POST" || root !== "threads" || rest.length > 0) {
    return false;
  }
  if (!threadId) {
    await createThreadRoute(ctx);
    return true;
  }
  switch (action) {
    case "message":
      await withTurn(ctx, threadId, "message", runMessage);
      return true;
    case "resume":
      await withTurn(ctx, threadId, "resume", runResume);
      return true;
    case "cancel":
      await cancelRoute(ctx, threadId);
      return true;
    default:
      return false;
  }
}

async function readBody(
  req: IncomingMessage,
): Promise<Record<string, unknown> | null> {
  try {
    const body = (await readJsonBody(req)) ?? {};
    return typeof body === "object" && !Array.isArray(body)
      ? (body as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

async function createThreadRoute({ req, res, caller }: RouteContext): Promise<void> {
  const body = await readBody(req);
  const binding = body && parseTurnBinding(body);
  if (!binding) {
    return json(res, 400, { error: "invalid_body" });
  }
  const threadId = randomUUID();
  await syncTenant(caller.tenantId, caller.tenantId);
  await createThread(threadId, toThreadOwner(caller, binding));
  json(res, 201, { thread_id: threadId });
}

async function cancelRoute(
  { res, caller }: RouteContext,
  threadId: string,
): Promise<void> {
  const owner = await findThreadOwner(threadId);
  if (!owner || !isOwnedBy(owner, caller)) {
    return jsonError(res, 404, AGENT_ERROR.THREAD_NOT_FOUND);
  }
  json(res, 200, { cancelled: cancelTurn(threadId) });
}

/** Ownership, binding and the one-turn-per-thread lock, in that order, before any graph work. */
async function withTurn(
  ctx: RouteContext,
  threadId: string,
  op: "message" | "resume",
  run: (turn: TurnContext) => Promise<void>,
): Promise<void> {
  const { req, res, caller } = ctx;
  const body = await readBody(req);
  const binding: TurnBinding | null = body && parseTurnBinding(body);
  if (!body || !binding) {
    return json(res, 400, { error: "invalid_body" });
  }
  const owner = await findThreadOwner(threadId);
  if (!owner || !isOwnedBy(owner, caller)) {
    return jsonError(res, 404, AGENT_ERROR.THREAD_NOT_FOUND);
  }
  if (!matchesBinding(owner, binding)) {
    return jsonError(res, 409, AGENT_ERROR.THREAD_BINDING_MISMATCH);
  }
  const turn = beginTurn(threadId);
  if (!turn) {
    return jsonError(res, 409, AGENT_ERROR.TURN_IN_PROGRESS);
  }
  try {
    const base = buildRunConfig(threadId, { tenant_id: caller.tenantId, op });
    await run({
      ...ctx,
      threadId,
      body,
      turn,
      runConfig: {
        ...base,
        configurable: { ...base.configurable, ...bindingConfigurable(binding) },
      },
    });
  } finally {
    turn.end();
  }
}

async function runMessage(ctx: TurnContext): Promise<void> {
  const message =
    typeof ctx.body.message === "string" ? ctx.body.message.trim() : "";
  if (!message) {
    return json(ctx.res, 400, { error: "message_required" });
  }
  await touchThread(ctx.threadId);
  await runGraphTurn(ctx, { messages: [new HumanMessage(message)] });
}

async function runResume(ctx: TurnContext): Promise<void> {
  const { res, graph, threadId, runConfig } = ctx;
  const body = ctx.body as HitlResumeBody;
  const graphState = await graph.getState(runConfig);
  const pending = extractPendingInterrupt(graphState);
  if (!pending) {
    return jsonError(res, 409, AGENT_ERROR.HITL_NOT_PENDING);
  }

  let resumePayload: Record<string, unknown>;
  try {
    const alwaysEscalate = alwaysEscalateEffective(body, graphState);
    assertHitlResumeApprover({ ...body, always_escalate: alwaysEscalate });
    resumePayload = buildHitlResumePayload(body, alwaysEscalate, pending);
  } catch (err) {
    if (err instanceof HitlResumeError) {
      return jsonError(res, 400, err.code);
    }
    throw err;
  }

  await recordHitlDecision(threadId, resumePayload);
  await runGraphTurn(ctx, new Command({ resume: resumePayload }));
}

async function recordHitlDecision(
  threadId: string,
  resumePayload: Record<string, unknown>,
): Promise<void> {
  const decidedAt = new Date();
  const event = hitlTurnDecisionEvent(resumePayload, decidedAt);
  const text = (value: unknown) => (typeof value === "string" ? value : null);
  await logHitlDecision({
    threadId,
    checkpointId: await getLatestCheckpointId(threadId),
    intentCategory: text(event.intent_category),
    approverId: text(event.approver_id),
    approverRole: text(event.approver_role),
    decidedAt,
    decisionOutcome: String(event.decision_outcome),
    alwaysEscalate: event.always_escalate === true,
    resumePayload,
  });
  await upsertTurnDecisions(threadId, event);
}

async function runGraphTurn(ctx: TurnContext, input: unknown): Promise<void> {
  const { req, res, graph, caller, threadId, runConfig, turn } = ctx;
  const runCtx = {
    threadId,
    tenantId: caller.tenantId,
    userId: caller.userId,
    userToken: caller.userToken,
  };
  await runStorage.run(runCtx, async () => {
    if (wantsSse(req)) {
      await streamGraphTurn({
        res,
        graph,
        input,
        runConfig,
        cancelSignal: turn.signal,
      });
      return;
    }
    const state = await invokeWithinBudget(turn.signal, (signal) =>
      graph.invoke(input, { ...runConfig, signal }),
    );
    json(res, 200, { thread_id: threadId, state });
  });
}

function codedError(code: string): Error {
  return Object.assign(new Error(code), { code });
}

/** Non-SSE turns: same cancel and budget rules as the stream. */
async function invokeWithinBudget<T>(
  cancelSignal: AbortSignal,
  run: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const budget = AbortSignal.timeout(readLatencyBudgetMs());
  const signal = AbortSignal.any([cancelSignal, budget]);
  setTurnSignal(signal);
  const aborted = new Promise<never>((_resolve, reject) => {
    signal.addEventListener("abort", () => {
      reject(
        codedError(
          cancelSignal.aborted
            ? AGENT_ERROR.CLIENT_CANCEL
            : AGENT_ERROR.LATENCY_BUDGET,
        ),
      );
    });
  });
  return Promise.race([run(signal), aborted]);
}
