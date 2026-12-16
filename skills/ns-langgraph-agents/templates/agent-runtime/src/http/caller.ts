import { createHash, timingSafeEqual } from "node:crypto";
import type { IncomingMessage } from "node:http";
import { AGENT_ERROR } from "../shared/error-codes.js";

/** Identity asserted by the application backend. Never read from body or path. */
export type Caller = {
  tenantId: string;
  userId?: string;
  /** Short-lived user token for tool calls; lives in RunCtx only. */
  userToken?: string;
};

export class CallerAuthError extends Error {
  constructor(
    readonly status: 400 | 401,
    readonly code: string,
  ) {
    super(code);
    this.name = "CallerAuthError";
  }
}

const DEV_TENANT_ID = "1";

/** @env AGENT_SERVICE_KEY — shared secret proving the caller is the application backend */
function readServiceKey(): string | undefined {
  return process.env.AGENT_SERVICE_KEY?.trim() || undefined;
}

/** Without a service key anyone on the network can claim any user. */
export function assertServiceKeyConfigured(): void {
  if (process.env.NODE_ENV === "production" && !readServiceKey()) {
    throw new Error("AGENT_SERVICE_KEY is required when NODE_ENV=production");
  }
}

function header(req: IncomingMessage, name: string): string | undefined {
  const raw = req.headers[name];
  return (Array.isArray(raw) ? raw[0] : raw)?.trim() || undefined;
}

/** Hashing first gives equal lengths, which timingSafeEqual requires. */
function sameSecret(a: string, b: string): boolean {
  const digest = (value: string) => createHash("sha256").update(value).digest();
  return timingSafeEqual(digest(a), digest(b));
}

function bearerToken(req: IncomingMessage): string | undefined {
  return header(req, "authorization")?.match(/^Bearer\s+(\S+)$/i)?.[1];
}

/**
 * Key set: `X-Agent-Key` + `X-Tenant-Id` + `X-User-Id` are mandatory.
 * Key unset (local dev): single tenant, optional user.
 */
export function authenticateCaller(req: IncomingMessage): Caller {
  const expected = readServiceKey();
  const tenantId = header(req, "x-tenant-id");
  const userId = header(req, "x-user-id");
  const userToken = bearerToken(req);

  if (!expected) {
    return { tenantId: tenantId ?? DEV_TENANT_ID, userId, userToken };
  }
  const presented = header(req, "x-agent-key");
  if (!presented || !sameSecret(presented, expected)) {
    throw new CallerAuthError(401, AGENT_ERROR.UNAUTHORIZED);
  }
  if (!tenantId || !userId) {
    throw new CallerAuthError(400, AGENT_ERROR.IDENTITY_REQUIRED);
  }
  return { tenantId, userId, userToken };
}
