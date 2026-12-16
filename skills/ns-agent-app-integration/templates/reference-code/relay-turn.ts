/**
 * Relays one agent turn to the browser. Reference for the application backend:
 * port the algorithm and the cases in reference-code.test.ts to your language.
 */

export type TurnEnvelope = {
  status: string;
  message: string;
  error_code: string | null;
  [extra: string]: unknown;
};

const TERMINAL: ReadonlySet<string> = new Set([
  "completed",
  "interrupted",
  "cancelled",
  "failed",
]);

const FRAME_END = /\r?\n\r?\n/;

export const RELAY_ERROR = {
  NO_TERMINAL: "AGENT-NO-TERMINAL",
  IDLE: "AGENT-RELAY-IDLE",
  TRANSPORT: "AGENT-RELAY-TRANSPORT",
  PERSIST: "AGENT-RELAY-PERSIST",
} as const;

class IdleTimeoutError extends Error {}

function withIdleTimeout<T>(work: Promise<T>, timeoutMs: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const idle = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new IdleTimeoutError()), timeoutMs);
  });
  return Promise.race([work, idle]).finally(() => clearTimeout(timer));
}

/** Returns null for comments and for data that is not an envelope. */
function parseFrame(frame: string): TurnEnvelope | null {
  const data = frame
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  try {
    const parsed = JSON.parse(data) as TurnEnvelope | null;
    return typeof parsed?.status === "string" ? parsed : null;
  } catch {
    return null;
  }
}

function failedEnvelope(code: string): TurnEnvelope {
  return { status: "failed", message: "", error_code: code };
}

function toFrame(envelope: TurnEnvelope): string {
  return `event: ${envelope.status}\ndata: ${JSON.stringify(envelope)}`;
}

export async function relayTurn(params: {
  upstream: ReadableStream<Uint8Array>;
  /** Writes and flushes. Must be a no-op, not an error, once the browser is gone. */
  send: (frame: string) => void;
  /** Saves the outcome and clears the turn lock in one transaction. */
  persist: (terminal: TurnEnvelope) => Promise<void>;
  /** Refreshes the turn lock; throttle inside. */
  onActivity: () => void;
  /** Longest silence between chunks. There is no limit on the whole turn. */
  idleTimeoutMs: number;
  onError: (error: unknown) => void;
}): Promise<TurnEnvelope> {
  const { upstream, send, persist, onActivity, idleTimeoutMs, onError } = params;

  /** The terminal is saved before it is shown, so a refetch always finds the answer. */
  const finish = async (
    terminal: TurnEnvelope,
    frame = toFrame(terminal),
  ): Promise<TurnEnvelope> => {
    try {
      await persist(terminal);
      send(`${frame}\n\n`);
      return terminal;
    } catch (error) {
      onError(error);
      const failed = failedEnvelope(RELAY_ERROR.PERSIST);
      send(`${toFrame(failed)}\n\n`);
      return failed;
    }
  };

  const reader = upstream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await withIdleTimeout(reader.read(), idleTimeoutMs);
      if (done) {
        return await finish(failedEnvelope(RELAY_ERROR.NO_TERMINAL));
      }
      onActivity();
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(FRAME_END);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const envelope = parseFrame(frame);
        if (envelope && TERMINAL.has(envelope.status)) {
          return await finish(envelope, frame);
        }
        send(`${frame}\n\n`);
      }
    }
  } catch (error) {
    onError(error);
    const code =
      error instanceof IdleTimeoutError ? RELAY_ERROR.IDLE : RELAY_ERROR.TRANSPORT;
    return await finish(failedEnvelope(code));
  } finally {
    reader.cancel().catch(() => undefined);
  }
}
