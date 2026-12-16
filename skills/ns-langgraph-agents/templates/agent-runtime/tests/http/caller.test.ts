import { afterEach, describe, expect, it } from "vitest";
import type { IncomingMessage } from "node:http";
import {
  assertServiceKeyConfigured,
  authenticateCaller,
} from "../../src/http/caller.js";
import { AGENT_ERROR } from "../../src/shared/error-codes.js";

const request = (headers: Record<string, string>) =>
  ({ headers }) as unknown as IncomingMessage;

const codeOf = (headers: Record<string, string>) => {
  try {
    authenticateCaller(request(headers));
    return null;
  } catch (err) {
    return (err as { code: string }).code;
  }
};

describe("authenticateCaller", () => {
  afterEach(() => {
    delete process.env.AGENT_SERVICE_KEY;
    delete process.env.NODE_ENV;
  });

  const identity = { "x-tenant-id": "acme", "x-user-id": "u1" };

  it("rejects a missing or wrong service key even with a full identity", () => {
    process.env.AGENT_SERVICE_KEY = "right";
    expect(codeOf(identity)).toBe(AGENT_ERROR.UNAUTHORIZED);
    expect(codeOf({ ...identity, "x-agent-key": "wrong" })).toBe(AGENT_ERROR.UNAUTHORIZED);
  });

  it("requires tenant and user when the key is valid", () => {
    process.env.AGENT_SERVICE_KEY = "right";
    expect(codeOf({ "x-agent-key": "right", "x-user-id": "u1" })).toBe(
      AGENT_ERROR.IDENTITY_REQUIRED,
    );
  });

  it("keeps the user token apart from the service key", () => {
    process.env.AGENT_SERVICE_KEY = "right";
    expect(
      authenticateCaller(
        request({ ...identity, "x-agent-key": "right", authorization: "Bearer tok" }),
      ),
    ).toEqual({ tenantId: "acme", userId: "u1", userToken: "tok" });
  });

  it("runs open in local dev and refuses to start that way in production", () => {
    expect(authenticateCaller(request({})).tenantId).toBe("1");
    expect(() => assertServiceKeyConfigured()).not.toThrow();
    process.env.NODE_ENV = "production";
    expect(() => assertServiceKeyConfigured()).toThrow(/AGENT_SERVICE_KEY/);
  });
});
