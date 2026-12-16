import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import type { CompiledGraph } from "../../src/http/stream-turn.js";
import type { ThreadOwner } from "../../src/observability/postgres.js";
import { getRunCtx } from "../../src/observability/run-context.js";
import { AGENT_ERROR } from "../../src/shared/error-codes.js";

const threads = vi.hoisted(() => new Map<string, unknown>());
const fake = vi.hoisted(() => ({ graph: null as unknown }));
const decisions = vi.hoisted(() => [] as { decisionOutcome: string }[]);

vi.mock("../../src/observability/postgres.js", () => ({
  initDb: async () => undefined,
  syncTenant: async () => undefined,
  touchThread: async () => undefined,
  getLatestCheckpointId: async () => null,
  upsertTurnDecisions: async () => undefined,
  logHitlDecision: async (d: { decisionOutcome: string }) => {
    decisions.push(d);
  },
  createThread: async (id: string, owner: ThreadOwner) => {
    threads.set(id, owner);
  },
  findThreadOwner: async (id: string) => threads.get(id) ?? null,
}));
vi.mock("../../src/graph/graph.js", () => ({ getGraph: async () => fake.graph }));

const { createAgentServer } = await import("../../src/http/server.js");

let server: Server;
let base: string;

type CallOptions = {
  user?: string;
  tenant?: string;
  body?: unknown;
  sse?: boolean;
  token?: string;
  signal?: AbortSignal;
};

async function post(path: string, opts: CallOptions = {}) {
  const res = await fetch(`${base}${path}`, {
    method: "POST",
    signal: opts.signal,
    headers: {
      "Content-Type": "application/json",
      "X-Tenant-Id": opts.tenant ?? "acme",
      "X-User-Id": opts.user ?? "alice",
      ...(opts.token ? { Authorization: `Bearer ${opts.token}` } : {}),
      ...(opts.sse ? { Accept: "text/event-stream" } : {}),
    },
    body: JSON.stringify(opts.body ?? {}),
  });
  const text = await res.text();
  return { status: res.status, text, body: opts.sse ? null : JSON.parse(text) };
}

async function newThread(opts: CallOptions = {}): Promise<string> {
  return (await post("/threads", opts)).body.thread_id;
}

function terminal(sse: string): Record<string, unknown> {
  const last = sse.trim().split("\n\n").at(-1) ?? "";
  return JSON.parse(last.split("data: ")[1] ?? "{}");
}

/** A turn that runs until its signal aborts. */
function hangingGraph(onAbort: () => void): { graph: CompiledGraph; started: Promise<void> } {
  let markStarted = () => {};
  const started = new Promise<void>((resolve) => {
    markStarted = resolve;
  });
  return {
    started,
    graph: {
      stream: async function* (_input, config) {
        markStarted();
        await new Promise<void>((_resolve, reject) => {
          config.signal.addEventListener("abort", () => {
            onAbort();
            reject(new Error("aborted"));
          });
        });
        yield {};
      },
      getState: async () => ({}),
      invoke: async () => ({}),
    },
  };
}

const echoGraph = (onConfig?: (config: Record<string, unknown>) => void): CompiledGraph => ({
  stream: async function* (_input, config) {
    onConfig?.(config.configurable);
    yield { responseMarkdown: "ok" };
  },
  getState: async () => ({ values: { responseMarkdown: "ok" } }),
  invoke: async () => ({}),
});

describe("/threads", () => {
  beforeAll(async () => {
    server = createAgentServer();
    await new Promise<void>((resolve) => server.listen(0, resolve));
    base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  });
  afterAll(async () => {
    await new Promise((resolve) => server.close(resolve));
  });
  beforeEach(() => {
    threads.clear();
    decisions.length = 0;
    fake.graph = echoGraph();
  });

  it("creates unguessable ids and hides threads from other users and tenants", async () => {
    const id = await newThread();
    expect(id).toMatch(/^[0-9a-f-]{36}$/);
    for (const other of [{ user: "bob" }, { tenant: "other" }]) {
      for (const action of ["message", "resume", "cancel"]) {
        const res = await post(`/threads/${id}/${action}`, { ...other, body: { message: "hi" } });
        expect(res.status).toBe(404);
        expect(res.body.error_code).toBe(AGENT_ERROR.THREAD_NOT_FOUND);
      }
    }
  });

  it("does not create a thread from an unknown id", async () => {
    expect((await post("/threads/made-up/message", { body: { message: "hi" } })).status).toBe(404);
  });

  it("binds a thread to its agent and record", async () => {
    const binding = { agent: { id: "7" }, subject_id: "42" };
    const id = await newThread({ body: binding });
    for (const wrong of [{}, { agent: { id: "8" }, subject_id: "42" }, { agent: { id: "7" } }]) {
      const res = await post(`/threads/${id}/message`, { body: { message: "hi", ...wrong } });
      expect(res.status).toBe(409);
      expect(res.body.error_code).toBe(AGENT_ERROR.THREAD_BINDING_MISMATCH);
    }
    expect((await post(`/threads/${id}/message`, { sse: true, body: { message: "hi", ...binding } })).status).toBe(200);
  });

  it("injects persona and record through configurable, and the user token only through the run context", async () => {
    let configurable: Record<string, unknown> = {};
    let token: string | undefined;
    fake.graph = echoGraph((c) => {
      configurable = c;
      token = getRunCtx()?.userToken;
    });
    const binding = { agent: { id: "7", system_prompt: "Persona" }, subject_id: "42" };
    const id = await newThread({ body: binding });
    await post(`/threads/${id}/message`, { sse: true, token: "tok", body: { message: "hi", ...binding } });
    expect(configurable).toEqual({ thread_id: id, product_system_prompt: "Persona", subject_id: "42" });
    expect(token).toBe("tok");
  });

  it("allows one turn per thread and ends it when cancelled", async () => {
    const onAbort = vi.fn();
    const hanging = hangingGraph(onAbort);
    fake.graph = hanging.graph;
    const id = await newThread();
    const running = post(`/threads/${id}/message`, { sse: true, body: { message: "hi" } });
    await hanging.started;

    const second = await post(`/threads/${id}/message`, { body: { message: "again" } });
    expect(second.status).toBe(409);
    expect(second.body.error_code).toBe(AGENT_ERROR.TURN_IN_PROGRESS);

    expect((await post(`/threads/${id}/cancel`)).body).toEqual({ cancelled: true });
    expect(terminal((await running).text)).toMatchObject({
      status: "cancelled",
      error_code: AGENT_ERROR.CLIENT_CANCEL,
    });
    expect(onAbort).toHaveBeenCalledOnce();
    expect((await post(`/threads/${id}/cancel`)).body).toEqual({ cancelled: false });
  });

  it("aborts the turn and frees the thread when the caller disconnects", async () => {
    const onAbort = vi.fn();
    const hanging = hangingGraph(onAbort);
    fake.graph = hanging.graph;
    const id = await newThread();
    const client = new AbortController();
    const running = post(`/threads/${id}/message`, {
      sse: true,
      signal: client.signal,
      body: { message: "hi" },
    }).catch(() => undefined);
    await hanging.started;
    client.abort();
    await running;
    await vi.waitFor(() => expect(onAbort).toHaveBeenCalledOnce());

    fake.graph = echoGraph();
    const next = await post(`/threads/${id}/message`, { sse: true, body: { message: "hi" } });
    expect(terminal(next.text).status).toBe("completed");
  });

  it("does not repeat the previous turn's status line", async () => {
    const intent = (userFacingIntent: string) => ({ analysis: { userFacingIntent } });
    fake.graph = {
      ...echoGraph(),
      stream: async function* () {
        yield intent("Previous turn");
        yield { analysis: null };
        yield intent("This turn");
      },
    };
    const id = await newThread();
    const { text } = await post(`/threads/${id}/message`, { sse: true, body: { message: "hi" } });
    expect(text).toContain("This turn");
    expect(text).not.toContain("Previous turn");
  });

  it("never sends raw error text to the caller", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    fake.graph = {
      ...echoGraph(),
      // eslint-disable-next-line require-yield
      stream: async function* () {
        throw Object.assign(new Error("password=hunter2"), { code: "ECONNREFUSED" });
      },
    };
    const id = await newThread();
    const res = await post(`/threads/${id}/message`, { sse: true, body: { message: "hi" } });
    expect(res.text).not.toContain("hunter2");
    expect(terminal(res.text)).toMatchObject({ status: "failed", error_code: AGENT_ERROR.INTERNAL });
    expect(log).toHaveBeenCalled();
    log.mockRestore();
  });

  it("resumes a question with an offered option and refuses anything else", async () => {
    fake.graph = {
      ...echoGraph(),
      getState: async () => ({
        values: { responseMarkdown: "ok" },
        tasks: [
          {
            interrupts: [
              {
                value: {
                  kind: "disambiguation",
                  question: "Which one?",
                  options: [{ id: "42", label: "North", detail: "opened 2020" }],
                },
              },
            ],
          },
        ],
      }),
    };
    const id = await newThread();
    const bad = await post(`/threads/${id}/resume`, { body: { decision: "99" } });
    expect(bad.status).toBe(400);
    expect(bad.body.error_code).toBe(AGENT_ERROR.HITL_INVALID_DECISION);

    const good = await post(`/threads/${id}/resume`, { sse: true, body: { decision: "42" } });
    expect(decisions).toMatchObject([{ decisionOutcome: "answered" }]);
    expect(terminal(good.text)).toMatchObject({
      status: "interrupted",
      interrupt: { options: [{ id: "42", label: "North", detail: "opened 2020" }] },
    });
  });
});
