import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { assertServiceKeyConfigured, authenticateCaller, CallerAuthError } from "./caller.js";
import { isDevChatEnabled, renderDevChatHtml, serveDevChatApp } from "./dev-chat.js";
import { json, jsonError } from "./json-response.js";
import { handleMemoryRoute } from "./memory-routes.js";
import type { CompiledGraph } from "./stream-turn.js";
import { handleThreadRoute } from "./thread-routes.js";
import { getGraph } from "../graph/graph.js";
import { initLangSmith } from "../observability/langsmith.js";
import { initOtel } from "../observability/otel.js";
import { initDb } from "../observability/postgres.js";
import { resolveCheckpointerMode } from "../memory/checkpointer.js";
import { bootstrapSkillsRegistry } from "../skills/registry.js";
import { AGENT_ERROR, errorCodeOf } from "../shared/error-codes.js";

initLangSmith();

const STATUS_BY_CODE: Record<string, number> = {
  [AGENT_ERROR.LATENCY_BUDGET]: 504,
  [AGENT_ERROR.CLIENT_CANCEL]: 409,
};

/** Routes that answer before caller authentication. */
function handlePublicRoute(
  req: IncomingMessage,
  res: ServerResponse,
  url: URL,
): boolean {
  if (req.method !== "GET") {
    return false;
  }
  switch (url.pathname.replace(/\/$/, "")) {
    case "/health":
      json(res, 200, { status: "ok" });
      return true;
    case "/dev-chat":
      if (!isDevChatEnabled()) {
        json(res, 404, { error: "not_found" });
        return true;
      }
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end(renderDevChatHtml());
      return true;
    case "/dev-chat/app.js":
      serveDevChatApp(res);
      return true;
    default:
      return false;
  }
}

/** Raw error text stays in the log; the caller gets a stable code. */
function handleFailure(res: ServerResponse, err: unknown): void {
  if (err instanceof CallerAuthError) {
    return jsonError(res, err.status, err.code);
  }
  const code = errorCodeOf(err) ?? "";
  const status = STATUS_BY_CODE[code];
  if (!status) {
    console.error("[http] unhandled error", err);
  }
  if (res.headersSent) {
    res.end();
    return;
  }
  jsonError(res, status ?? 500, status ? code : AGENT_ERROR.INTERNAL);
}

export function createAgentServer() {
  return createServer(async (req: IncomingMessage, res: ServerResponse) => {
    const url = new URL(req.url ?? "/", "http://localhost");
    try {
      if (handlePublicRoute(req, res, url)) {
        return;
      }
      const caller = authenticateCaller(req);
      const owner = caller.userId
        ? { tenantId: caller.tenantId, userId: caller.userId }
        : null;
      if (await handleMemoryRoute(req, res, url, owner)) {
        return;
      }
      const graph = (await getGraph()) as CompiledGraph;
      if (await handleThreadRoute({ req, res, graph, caller }, url)) {
        return;
      }
      json(res, 404, { error: "not_found" });
    } catch (err) {
      handleFailure(res, err);
    }
  });
}

export async function startServer(port = Number(process.env.PORT ?? 3100)) {
  assertServiceKeyConfigured();
  const mode = resolveCheckpointerMode();
  await initDb();
  await initOtel();
  await bootstrapSkillsRegistry();
  await getGraph();
  const server = createAgentServer();
  server.listen(port, () => {
    console.info(`[memory] checkpointer=${mode}`);
    console.info(`[db] observability ready`);
    console.log(`{{PRODUCT_SLUG}}-agent-api listening on ${port}`);
  });
  return server;
}

if (process.env.RUN_HTTP === "1") {
  startServer();
}
