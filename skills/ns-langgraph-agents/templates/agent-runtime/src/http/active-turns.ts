/**
 * One running turn per thread, cancellable from another request.
 * Process-local: with more than one replica, route by thread id or move this to a shared store.
 */
const activeTurns = new Map<string, AbortController>();

export type ActiveTurn = {
  signal: AbortSignal;
  end: () => void;
};

/** Returns null when the thread already has a running turn. */
export function beginTurn(threadId: string): ActiveTurn | null {
  if (activeTurns.has(threadId)) {
    return null;
  }
  const controller = new AbortController();
  activeTurns.set(threadId, controller);
  return {
    signal: controller.signal,
    end: () => {
      activeTurns.delete(threadId);
    },
  };
}

/** Idempotent: false when nothing is running. */
export function cancelTurn(threadId: string): boolean {
  const controller = activeTurns.get(threadId);
  if (!controller) {
    return false;
  }
  controller.abort();
  return true;
}
