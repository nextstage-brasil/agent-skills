import { describe, expect, it } from "vitest";
import { LlmDeadlineError, withLlmDeadline } from "../../src/llm/deadline.js";
import {
  rethrowIfTurnAborted,
  runStorage,
} from "../../src/observability/run-context.js";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const never = () => new Promise<never>(() => undefined);

describe("withLlmDeadline", () => {
  it("ends a silent call even when the provider ignores the signal", async () => {
    await expect(withLlmDeadline(never, 20)).rejects.toBeInstanceOf(LlmDeadlineError);
  });

  it("lets a slow call finish while it keeps producing output", async () => {
    const result = await withLlmDeadline(async (_signal, onOutput) => {
      for (let i = 0; i < 4; i += 1) {
        await sleep(30);
        onOutput();
      }
      return "done";
    }, 80);
    expect(result).toBe("done");
  });

  it("reports a stopped turn as an abort, not as a provider timeout", async () => {
    const turn = new AbortController();
    const ctx = { threadId: "t", tenantId: "1", turnSignal: turn.signal };
    setTimeout(() => turn.abort(), 10);
    const error = await runStorage.run(ctx, () =>
      withLlmDeadline(never, 500).catch((err: unknown) => err),
    );
    expect(error).not.toBeInstanceOf(LlmDeadlineError);
    runStorage.run(ctx, () => {
      expect(() => rethrowIfTurnAborted(error)).toThrow();
    });
  });

  it("does not start a call on a stopped turn", async () => {
    let started = false;
    const ctx = { threadId: "t", tenantId: "1", turnSignal: AbortSignal.abort() };
    await expect(
      runStorage.run(ctx, () =>
        withLlmDeadline(async () => {
          started = true;
        }),
      ),
    ).rejects.toBeDefined();
    expect(started).toBe(false);
  });
});
