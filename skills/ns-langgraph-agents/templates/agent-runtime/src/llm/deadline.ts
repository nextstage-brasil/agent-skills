import { getRunCtx } from "../observability/run-context.js";
import { readPositiveNumberEnv } from "../shared/env-number.js";
import { AGENT_ERROR } from "../shared/error-codes.js";

/** @env LLM_SILENCE_TIMEOUT_MS — abort one LLM call after this long without output (default 45000) */
function readLlmSilenceTimeoutMs(): number {
  return readPositiveNumberEnv("LLM_SILENCE_TIMEOUT_MS", 45_000);
}

/** The provider stalled. A failed call, not a stopped turn: the caller may degrade. */
export class LlmDeadlineError extends Error {
  readonly code = AGENT_ERROR.LLM_TIMEOUT;

  constructor(timeoutMs: number) {
    super(`LLM call silent for ${timeoutMs} ms`);
    this.name = "LlmDeadlineError";
  }
}

function rejectOnAbort(signal: AbortSignal): Promise<never> {
  return new Promise((_resolve, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  });
}

/**
 * Runs one LLM call under the turn signal plus a silence deadline.
 * Call `onOutput` only when visible text grew; empty keep-alive chunks must not extend the deadline.
 */
export async function withLlmDeadline<T>(
  run: (signal: AbortSignal, onOutput: () => void) => Promise<T>,
  timeoutMs = readLlmSilenceTimeoutMs(),
): Promise<T> {
  const turnSignal = getRunCtx()?.turnSignal;
  turnSignal?.throwIfAborted();

  const deadline = new AbortController();
  const arm = () =>
    setTimeout(() => deadline.abort(new LlmDeadlineError(timeoutMs)), timeoutMs);
  let timer = arm();
  const onOutput = () => {
    clearTimeout(timer);
    timer = arm();
  };
  const signal = turnSignal
    ? AbortSignal.any([turnSignal, deadline.signal])
    : deadline.signal;

  try {
    return await Promise.race([run(signal, onOutput), rejectOnAbort(signal)]);
  } catch (err) {
    throw signal.aborted ? signal.reason : err;
  } finally {
    clearTimeout(timer);
  }
}
