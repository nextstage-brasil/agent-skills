import type { ServerResponse } from "node:http";

export function json(res: ServerResponse, status: number, data: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(data));
}

export function jsonError(
  res: ServerResponse,
  status: number,
  code: string,
): void {
  json(res, status, { error: code, error_code: code });
}
