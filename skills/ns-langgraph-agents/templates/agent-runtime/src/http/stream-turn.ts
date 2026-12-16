import type { ServerResponse } from "node:http";
import { AGENT_ERROR, agentErrorCodeOf } from "../shared/error-codes.js";
import {
  progressMessage,
  turnFailureMessage,
} from "../conversation/presentation/progress.js";
import { readLatencyBudgetMs } from "../shared/latency-budget.js";
import { asRecord } from "../shared/records.js";
import { extractPendingInterrupt } from "./pending-interrupt.js";
import { getRunCtx, setTurnSignal } from "../observability/run-context.js";
import type { GuardRefusal } from "../state.js";
import {
  endSse,
  envelope,
  initSse,
  writeSseEvent,
} from "./sse.js";

/** Minimal surface used by the HTTP turn streamer (avoids coupling to LangGraph generics). */
export type CompiledGraph = {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  stream: (
    input: any,
    config: any,
  ) => AsyncIterable<unknown> | Promise<AsyncIterable<unknown>>;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  getState: (config: any) => Promise<unknown>;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  invoke: (input: any, config: any) => Promise<unknown>;
};

function pickResponseMarkdown(values: unknown): string {
  const rec = asRecord(values);
  if (!rec) {
    return "";
  }
  if (typeof rec.responseMarkdown === "string") {
    return rec.responseMarkdown;
  }
  return "";
}

function pickLocale(values: unknown): string | null {
  const rec = asRecord(values);
  if (!rec) {
    return null;
  }
  return typeof rec.turnLocale === "string" ? rec.turnLocale : null;
}

function pickOptionalField(
  values: unknown,
  key: "render_spec" | "paint",
): unknown {
  const rec = asRecord(values);
  if (!rec || !(key in rec) || rec[key] === undefined || rec[key] === null) {
    return undefined;
  }
  return rec[key];
}

type AbortReason = "budget" | "client_close" | "cancel";

function endAborted(res: ServerResponse, reason: AbortReason | null): void {
  if (res.writableEnded || res.destroyed) {
    return;
  }
  if (reason === "budget") {
    endSse(
      res,
      envelope("failed", "Latency budget exceeded", {
        error_code: AGENT_ERROR.LATENCY_BUDGET,
      }),
    );
    return;
  }
  endSse(
    res,
    envelope("cancelled", "", { error_code: AGENT_ERROR.CLIENT_CANCEL }),
  );
}

function pickGuardVerdict(values: unknown): GuardRefusal | undefined {
  const verdict = asRecord(asRecord(values)?.guardVerdict);
  if (
    typeof verdict?.category !== "string" ||
    typeof verdict.reason !== "string"
  ) {
    return undefined;
  }
  return { category: verdict.category, reason: verdict.reason };
}

function pickErrorCode(values: unknown): string | null {
  const code = asRecord(values)?.errorCode;
  return typeof code === "string" ? code : null;
}

/** Multi-mode graph.stream yields `[mode, data]`; single-mode yields bare data. */
function isModeTuple(chunk: unknown): chunk is [string, unknown] {
  return (
    Array.isArray(chunk) &&
    chunk.length === 2 &&
    typeof chunk[0] === "string" &&
    (chunk[0] === "values" || chunk[0] === "custom")
  );
}

function emitCustomTick(res: ServerResponse, data: unknown): void {
  const rec = asRecord(data);
  if (!rec) {
    return;
  }
  const status =
    typeof rec.status === "string"
      ? rec.status
      : typeof rec.type === "string"
        ? rec.type
        : null;
  if (status !== "response_streaming") {
    return;
  }
  const message = typeof rec.message === "string" ? rec.message : "";
  writeSseEvent(res, envelope("response_streaming", message));
}

type LiveTurn = {
  locale: string | null;
  lastIntent: string | null;
  lastValues: unknown;
};

function pickIntent(values: unknown): string | null {
  const intent = asRecord(asRecord(values)?.analysis)?.userFacingIntent;
  return typeof intent === "string" && intent.trim() ? intent.trim() : null;
}

function handleValuesChunk(
  chunk: unknown,
  live: LiveTurn,
  res: ServerResponse,
): void {
  // The first chunk is the checkpoint before any node ran: its intent belongs to the previous turn.
  const isCheckpoint = live.lastValues === null;
  live.lastValues = chunk;
  live.locale = pickLocale(chunk) ?? live.locale;
  const intent = pickIntent(chunk);
  if (isCheckpoint || !intent || intent === live.lastIntent) {
    return;
  }
  live.lastIntent = intent;
  writeSseEvent(res, envelope("thinking", intent));
}

/**
 * Stream graph updates over SSE. Abort on cancel, client disconnect or latency budget.
 * Composer custom ticks → `response_streaming` as they arrive (not only at end).
 * After stream: pending interrupt → terminal `interrupted`; else `completed`.
 */
export async function streamGraphTurn(params: {
  res: ServerResponse;
  graph: CompiledGraph;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  input: any;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  runConfig: any;
  /** Aborts when another request cancels this turn. */
  cancelSignal?: AbortSignal;
}): Promise<void> {
  const { res, graph, input, runConfig, cancelSignal } = params;
  initSse(res);

  const ac = new AbortController();
  let abortReason: AbortReason | null = null;
  const abort = (reason: AbortReason) => {
    if (!ac.signal.aborted) {
      abortReason = reason;
      ac.abort();
    }
  };
  // The request emits `close` as soon as its body is consumed; only the response tracks the client.
  const onClose = () => abort("client_close");
  const onCancel = () => abort("cancel");
  res.on("close", onClose);
  cancelSignal?.addEventListener("abort", onCancel);
  if (cancelSignal?.aborted) {
    onCancel();
  }
  const timer = setTimeout(() => abort("budget"), readLatencyBudgetMs());
  setTurnSignal(ac.signal);

  const live: LiveTurn = { locale: null, lastIntent: null, lastValues: null };

  try {
    writeSseEvent(
      res,
      envelope("thinking", progressMessage("thinking", live.locale)),
    );

    const streamOrPromise = graph.stream(input, {
      ...runConfig,
      streamMode: ["values", "custom"],
      signal: ac.signal,
    });
    const stream = await streamOrPromise;

    for await (const chunk of stream) {
      if (ac.signal.aborted || res.writableEnded) {
        break;
      }
      if (isModeTuple(chunk)) {
        const [mode, data] = chunk;
        if (mode === "custom") {
          emitCustomTick(res, data);
          continue;
        }
        handleValuesChunk(data, live, res);
        continue;
      }
      handleValuesChunk(chunk, live, res);
    }

    if (ac.signal.aborted) {
      endAborted(res, abortReason);
      return;
    }

    const graphState = await graph.getState(runConfig);
    const interrupt = extractPendingInterrupt(graphState);
    if (interrupt) {
      endSse(
        res,
        envelope("interrupted", interrupt.question, { interrupt }),
      );
      return;
    }

    const values = asRecord(graphState)?.values ?? live.lastValues ?? {};
    const md = pickResponseMarkdown(values);
    const renderSpec = pickOptionalField(values, "render_spec");
    const paint = pickOptionalField(values, "paint");
    const usage = getRunCtx()?.turnUsage ?? null;
    const guard = pickGuardVerdict(values);
    endSse(
      res,
      envelope("completed", md, {
        usage,
        error_code: pickErrorCode(values),
        ...(guard ? { guard } : {}),
        ...(renderSpec !== undefined ? { render_spec: renderSpec } : {}),
        ...(paint !== undefined ? { paint } : {}),
      }),
    );
  } catch (err) {
    if (res.writableEnded) {
      return;
    }
    if (ac.signal.aborted) {
      endAborted(res, abortReason);
      return;
    }
    console.error("[turn] failed", err);
    endSse(
      res,
      envelope("failed", turnFailureMessage(live.locale), {
        error_code: agentErrorCodeOf(err),
      }),
    );
  } finally {
    clearTimeout(timer);
    res.off("close", onClose);
    cancelSignal?.removeEventListener("abort", onCancel);
  }
}
