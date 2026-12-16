/**
 * Application service around one chat turn: everything before the first byte, then the relay.
 * Framework-free. The route handler validates the body, resolves the logged user and calls runTurn;
 * "message" and "resume" differ only in `question` and `agentBody`.
 */
import { relayTurn, type TurnEnvelope } from "./relay-turn.js";

export type TurnRejection = { status: number; code: string };

export type TurnRequest = {
  conversationId: string;
  userId: string;
  /** Human-readable text saved in the history: the message, or the label of the chosen option. */
  question: string;
  /** `{ message }`, `{ decision }` or `{ answer }`. */
  agentBody: Record<string, unknown>;
  action: "message" | "resume";
};

/** Ports. Each store method is one short transaction; none stays open during the stream. */
export type TurnPorts = {
  conversations: {
    /** Null when it does not exist or belongs to someone else. */
    findOwned: (id: string, userId: string) => Promise<{ readOnlyReason: string | null } | null>;
    countRunning: (userId: string) => Promise<number>;
    /** Conditional update; false when a fresh lock exists. */
    takeLock: (id: string) => Promise<boolean>;
    refreshLock: (id: string) => Promise<void>;
    releaseLock: (id: string) => Promise<void>;
    saveQuestion: (id: string, text: string) => Promise<void>;
    /** Saves the outcome and releases the lock in the same transaction. */
    saveOutcome: (id: string, terminal: TurnEnvelope) => Promise<void>;
  };
  /** Mints the agent token, adds service key, identity, agent and subject, and opens the stream. */
  openAgentStream: (request: TurnRequest) => Promise<ReadableStream<Uint8Array> | TurnRejection>;
  onError: (error: unknown) => void;
};

/** The response of the web framework, reduced to what a turn needs. */
export type SseResponse = {
  sendHeaders: () => void;
  /** Writes and flushes; does nothing once the browser is gone. */
  write: (frame: string) => void;
  end: () => void;
};

export type TurnLimits = {
  maxRunningPerUser: number;
  idleTimeoutMs: number;
  lockRefreshMs: number;
};

const reject = (status: number, code: string): TurnRejection => ({ status, code });

/** Runs `work` at most once per interval. */
function throttle(work: () => void, intervalMs: number): () => void {
  let last = Date.now();
  return () => {
    if (Date.now() - last >= intervalMs) {
      last = Date.now();
      work();
    }
  };
}

/**
 * Returns a rejection to answer as plain HTTP, or null once the SSE response has ended.
 * Do not tie it to the browser connection: a closed tab must not stop the turn.
 */
export async function runTurn(
  ports: TurnPorts,
  limits: TurnLimits,
  request: TurnRequest,
  response: SseResponse,
): Promise<TurnRejection | null> {
  const { conversations, openAgentStream, onError } = ports;
  const id = request.conversationId;

  const conversation = await conversations.findOwned(id, request.userId);
  if (!conversation) return reject(404, "conversation_not_found");
  if (conversation.readOnlyReason) return reject(409, conversation.readOnlyReason);
  if ((await conversations.countRunning(request.userId)) >= limits.maxRunningPerUser) {
    return reject(429, "too_many_turns");
  }
  if (!(await conversations.takeLock(id))) return reject(409, "turn_running");

  let upstream: ReadableStream<Uint8Array>;
  try {
    await conversations.saveQuestion(id, request.question);
    const opened = await openAgentStream(request);
    if (!(opened instanceof ReadableStream)) {
      await conversations.releaseLock(id);
      return opened;
    }
    upstream = opened;
  } catch (error) {
    onError(error);
    await conversations.releaseLock(id);
    return reject(503, "agent_unavailable");
  }

  response.sendHeaders();
  await relayTurn({
    upstream,
    send: response.write,
    persist: (terminal) => conversations.saveOutcome(id, terminal),
    onActivity: throttle(() => {
      conversations.refreshLock(id).catch(onError);
    }, limits.lockRefreshMs),
    idleTimeoutMs: limits.idleTimeoutMs,
    onError,
  });
  response.end();
  return null;
}
