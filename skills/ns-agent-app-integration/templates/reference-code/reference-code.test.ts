import { describe, expect, it, vi } from "vitest";
import { createBridge } from "./embed-bridge.js";
import { RELAY_ERROR, relayTurn, type TurnEnvelope } from "./relay-turn.js";
import { runTurn, type TurnPorts, type TurnRejection } from "./run-turn.js";
import { IDLE, isTurnRunning, turnReducer, type TurnState } from "./turn-state.js";

const frame = (status: string, message = "", extra = {}) =>
  `event: ${status}\ndata: ${JSON.stringify({ status, message, error_code: null, ...extra })}\n\n`;

describe("relayTurn", () => {
  function setup(
    chunks: (string | Uint8Array)[],
    options: { hang?: boolean; fail?: Error; persist?: () => Promise<void> } = {},
  ) {
    const log: string[] = [];
    const encoder = new TextEncoder();
    const upstream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
        }
        if (options.fail) controller.error(options.fail);
        else if (!options.hang) controller.close();
      },
    });
    const saved: TurnEnvelope[] = [];
    const result = relayTurn({
      upstream,
      send: (text) => log.push(text),
      persist: async (terminal) => {
        log.push(`persist:${terminal.status}`);
        saved.push(terminal);
        await options.persist?.();
      },
      onActivity: () => undefined,
      idleTimeoutMs: 30,
      onError: () => undefined,
    });
    return { log, saved, result };
  }

  it("forwards frames unchanged and saves the answer before showing it", async () => {
    const { log, result } = setup([frame("thinking", "Looking"), frame("completed", "Done")]);
    expect((await result).message).toBe("Done");
    expect(log).toEqual([
      frame("thinking", "Looking"),
      "persist:completed",
      frame("completed", "Done"),
    ]);
  });

  it("rebuilds frames split anywhere, even inside a character", async () => {
    const bytes = new TextEncoder().encode(frame("response_streaming", "ação") + frame("completed", "ação"));
    const { log, result } = setup(Array.from(bytes, (byte) => new Uint8Array([byte])));
    await result;
    expect(log[0]).toBe(frame("response_streaming", "ação"));
  });

  it("keeps the interrupt for the conversation", async () => {
    const interrupt = { kind: "disambiguation", question: "Which?", options: [] };
    const { saved, result } = setup([frame("interrupted", "Which?", { interrupt })]);
    await result;
    expect(saved[0].interrupt).toEqual(interrupt);
  });

  it.each([
    ["ends without a terminal", [frame("thinking"), "event: compl"], {}, RELAY_ERROR.NO_TERMINAL],
    ["goes silent", [frame("thinking")], { hang: true }, RELAY_ERROR.IDLE],
    ["breaks", [], { fail: new Error("reset") }, RELAY_ERROR.TRANSPORT],
  ])("turns an upstream that %s into a saved failure", async (_name, chunks, options, code) => {
    const { log, saved, result } = setup(chunks, options);
    expect(await result).toMatchObject({ status: "failed", error_code: code });
    expect(saved).toHaveLength(1);
    expect(log.at(-1)).toContain(code);
    expect(log.join("")).not.toContain("event: compl\n");
  });

  it("does not show an answer that could not be saved", async () => {
    const { log, result } = setup([frame("completed", "Done")], {
      persist: async () => {
        throw new Error("db down");
      },
    });
    expect((await result).error_code).toBe(RELAY_ERROR.PERSIST);
    expect(log.join("")).not.toContain("Done");
  });

  it("ignores what comes after the terminal", async () => {
    const { log, saved, result } = setup([frame("completed", "Done") + frame("thinking", "late")]);
    await result;
    expect(saved).toHaveLength(1);
    expect(log.join("")).not.toContain("late");
  });
});

describe("runTurn", () => {
  const request = {
    conversationId: "c1",
    userId: "u1",
    question: "Hi",
    agentBody: { message: "Hi" },
    action: "message" as const,
  };
  const limits = { maxRunningPerUser: 2, idleTimeoutMs: 50, lockRefreshMs: 1000 };

  function setup(
    store: Partial<TurnPorts["conversations"]> = {},
    open: TurnPorts["openAgentStream"] = async () =>
      new Blob([frame("completed", "Done")]).stream() as ReadableStream<Uint8Array>,
  ) {
    const log: string[] = [];
    const note = (entry: string) => async () => void log.push(entry);
    const ports: TurnPorts = {
      conversations: {
        findOwned: async () => ({ readOnlyReason: null }),
        countRunning: async () => 0,
        takeLock: async () => {
          log.push("lock");
          return true;
        },
        refreshLock: note("refresh"),
        releaseLock: note("release"),
        saveQuestion: note("question"),
        saveOutcome: async (_id, terminal) => void log.push(`outcome:${terminal.status}`),
        ...store,
      },
      openAgentStream: (turn) => {
        log.push("open");
        return open(turn);
      },
      onError: () => undefined,
    };
    const response = {
      sendHeaders: () => void log.push("headers"),
      write: () => void log.push("frame"),
      end: () => void log.push("end"),
    };
    return { log, run: () => runTurn(ports, limits, request, response) };
  }

  it("saves the question before the agent and the outcome before the answer", async () => {
    const { log, run } = setup();
    expect(await run()).toBeNull();
    expect(log).toEqual(["lock", "question", "open", "headers", "outcome:completed", "frame", "end"]);
  });

  it.each<[string, Partial<TurnPorts["conversations"]>, TurnRejection]>([
    ["foreign conversation", { findOwned: async () => null }, { status: 404, code: "conversation_not_found" }],
    ["archived", { findOwned: async () => ({ readOnlyReason: "archived" }) }, { status: 409, code: "archived" }],
    ["user limit", { countRunning: async () => 2 }, { status: 429, code: "too_many_turns" }],
    ["busy", { takeLock: async () => false }, { status: 409, code: "turn_running" }],
  ])("refuses as plain HTTP without reaching the agent: %s", async (_name, store, expected) => {
    const { log, run } = setup(store);
    expect(await run()).toEqual(expected);
    expect(log).not.toContain("open");
    expect(log).not.toContain("headers");
  });

  it.each<[string, TurnPorts["openAgentStream"], number]>([
    ["is down", async () => Promise.reject(new Error("refused")), 503],
    ["rejects the call", async () => ({ status: 502, code: "agent_rejected" }), 502],
  ])("frees the conversation when the agent %s", async (_name, open, status) => {
    const { log, run } = setup({}, open);
    expect((await run())?.status).toBe(status);
    expect(log).toEqual(["lock", "question", "open", "release"]);
  });
});

describe("turnReducer", () => {
  const run = (state: TurnState, ...envelopes: [string, string, object?][]) =>
    envelopes.reduce(
      (current, [status, message, extra]) =>
        turnReducer(current, {
          type: "envelope",
          conversationId: "a",
          envelope: { status, message, error_code: null, ...extra },
        }),
      state,
    );
  const sent = turnReducer(IDLE, { type: "sent", conversationId: "a" });

  it("overwrites one status line and replaces cumulative text", () => {
    const thinking = run(sent, ["thinking", "Reading orders"], ["tool_started", "Comparing months"]);
    expect(thinking).toMatchObject({ phase: "thinking", status: "Comparing months" });
    const responding = run(thinking, ["response_streaming", "Sales"], ["response_streaming", "Sales grew"]);
    expect(responding).toMatchObject({ phase: "responding", status: null, answer: "Sales grew" });
    expect(isTurnRunning(responding)).toBe(true);
    expect(isTurnRunning(run(responding, ["completed", "Sales grew"]))).toBe(false);
  });

  it("drops events of a conversation that is no longer open", () => {
    const other = turnReducer(sent, { type: "opened", conversationId: "b", pendingInterrupt: null });
    expect(run(other, ["response_streaming", "from a"])).toBe(other);
  });

  it("waits on an interrupt, live or restored from history", () => {
    const interrupt = { kind: "tool_approval", question: "Send?", options: [] };
    expect(run(sent, ["interrupted", "Send?", { interrupt }])).toMatchObject({ phase: "waiting", interrupt });
    expect(
      turnReducer(IDLE, { type: "opened", conversationId: "a", pendingInterrupt: interrupt }).phase,
    ).toBe("waiting");
  });

  it("drops partial text when the turn fails", () => {
    const failed = run(sent, ["response_streaming", "Sal"], ["failed", "", { error_code: "AGENT-INTERNAL" }]);
    expect(failed).toMatchObject({ phase: "idle", answer: "", errorCode: "AGENT-INTERNAL" });
  });
});

describe("createBridge", () => {
  const ORIGIN = "https://app.example";
  const isSubject = (p: unknown): p is { id: string } =>
    typeof (p as { id?: unknown } | null)?.id === "string";

  function setup(queueUntilReady = false) {
    const listeners = new Set<(event: MessageEvent) => void>();
    const peer = { postMessage: vi.fn() };
    const handle = vi.fn();
    const bridge = createBridge<{ "set-subject": { id: string } }, { "open-record": { id: string } }>({
      self: {
        addEventListener: (_type, listener) => void listeners.add(listener),
        removeEventListener: (_type, listener) => void listeners.delete(listener),
      },
      peer: () => peer,
      origin: ORIGIN,
      channel: "agent-chat",
      accept: { "open-record": { validate: isSubject, handle } },
      queueUntilReady,
    });
    const receive = (over: object = {}) => {
      const event = {
        origin: ORIGIN,
        source: peer,
        data: { channel: "agent-chat", type: "open-record", payload: { id: "1" } },
        ...over,
      } as unknown as MessageEvent;
      listeners.forEach((listener) => listener(event));
    };
    return { bridge, peer, handle, receive };
  }

  it("delivers only a valid message from the expected peer", () => {
    const { handle, receive } = setup();
    receive();
    expect(handle).toHaveBeenCalledWith({ id: "1" });

    receive({ origin: "https://evil.example" });
    receive({ source: {} });
    receive({ data: { channel: "other", type: "open-record", payload: { id: "1" } } });
    receive({ data: { channel: "agent-chat", type: "toString", payload: {} } });
    receive({ data: { channel: "agent-chat", type: "open-record", payload: { id: 1 } } });
    receive({ data: null });
    expect(handle).toHaveBeenCalledOnce();
  });

  it("holds host messages until ready and keeps only the latest record", () => {
    const { bridge, peer } = setup(true);
    bridge.send("set-subject", { id: "1" });
    bridge.send("set-subject", { id: "2" });
    expect(peer.postMessage).not.toHaveBeenCalled();
    bridge.markReady();
    expect(peer.postMessage.mock.calls).toEqual([
      [{ channel: "agent-chat", type: "set-subject", payload: { id: "2" } }, ORIGIN],
    ]);
  });

  it("stops listening after dispose", () => {
    const { bridge, handle, receive } = setup();
    bridge.dispose();
    receive();
    expect(handle).not.toHaveBeenCalled();
  });
});
