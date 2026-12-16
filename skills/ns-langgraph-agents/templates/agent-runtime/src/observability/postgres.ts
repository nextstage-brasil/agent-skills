import { getPool } from "../db/client.js";
import { runMigrations } from "../db/migrate.js";
import { mergeTurnDecisions } from "./merge-turn-decisions.js";

let dbReady = false;

export async function initDb(): Promise<void> {
  if (dbReady) return;
  await runMigrations();
  dbReady = true;
  console.info("[db] migrations applied");
}

export async function syncTenant(id: string, name: string): Promise<void> {
  const pool = getPool();
  await pool.query(
    `INSERT INTO tenants (id, name) VALUES ($1, $2)
     ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, updated_at = NOW()`,
    [id, name],
  );
}

export type ThreadOwner = {
  tenantId: string;
  userId: string | null;
  /** Application agent this thread is bound to; null when the runtime serves one persona. */
  agentId: string | null;
  /** Business record the conversation is anchored to, if any. */
  subjectId: string | null;
};

export async function createThread(
  threadId: string,
  owner: ThreadOwner,
): Promise<void> {
  await getPool().query(
    `INSERT INTO threads (id, tenant_id, user_id, agent_id, subject_id, status)
     VALUES ($1, $2, $3, $4, $5, 'active')`,
    [threadId, owner.tenantId, owner.userId, owner.agentId, owner.subjectId],
  );
}

export async function findThreadOwner(
  threadId: string,
): Promise<ThreadOwner | null> {
  const result = await getPool().query<ThreadOwner>(
    `SELECT tenant_id AS "tenantId", user_id AS "userId",
            agent_id AS "agentId", subject_id AS "subjectId"
       FROM threads WHERE id = $1`,
    [threadId],
  );
  return result.rows[0] ?? null;
}

export async function touchThread(threadId: string): Promise<void> {
  await getPool().query(`UPDATE threads SET updated_at = NOW() WHERE id = $1`, [
    threadId,
  ]);
}

export async function updateThreadStatus(
  threadId: string,
  status: string,
): Promise<void> {
  const pool = getPool();
  await pool.query(
    `UPDATE threads SET status = $2, updated_at = NOW() WHERE id = $1`,
    [threadId, status],
  );
}

export async function logCheckpoint(
  threadId: string,
  stepNumber: number,
  nodeName: string,
  stateData: unknown,
): Promise<string> {
  const pool = getPool();
  const result = await pool.query<{ id: string }>(
    `INSERT INTO agent_checkpoints (thread_id, step_number, node_name, state_data)
     VALUES ($1, $2, $3, $4)
     RETURNING id`,
    [threadId, stepNumber, nodeName, JSON.stringify(stateData)],
  );
  return result.rows[0].id;
}

export async function logLlmCall(params: {
  checkpointId: string;
  modelName: string;
  promptRaw: string;
  responseRaw: string;
  promptTokens: number;
  completionTokens: number;
  latencyMs: number;
  stage?: string | null;
  promptVersion?: string | null;
}): Promise<string> {
  const pool = getPool();
  const hideInputs = process.env.LANGCHAIN_HIDE_INPUTS === "true";
  const promptRaw = hideInputs ? "[REDACTED]" : params.promptRaw;
  const responseRaw = hideInputs ? "[REDACTED]" : params.responseRaw;
  const result = await pool.query<{ id: string }>(
    `INSERT INTO llm_logs
       (checkpoint_id, model_name, prompt_raw, response_raw, prompt_tokens, completion_tokens, latency_ms, stage, prompt_version)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
     RETURNING id`,
    [
      params.checkpointId,
      params.modelName,
      promptRaw,
      responseRaw,
      params.promptTokens,
      params.completionTokens,
      params.latencyMs,
      params.stage ?? null,
      params.promptVersion ?? null,
    ],
  );
  return result.rows[0].id;
}

/**
 * Merge incoming events onto the latest checkpoint `turn_decisions` array.
 * Resume after interrupt MUST append — never replace the pre-interrupt flush.
 */
export async function upsertTurnDecisions(
  threadId: string,
  decisions: unknown,
): Promise<void> {
  const pool = getPool();
  const incoming = mergeTurnDecisions([], decisions);
  await pool.query(
    `UPDATE agent_checkpoints
     SET turn_decisions = CASE
       WHEN turn_decisions IS NULL THEN $2::jsonb
       WHEN jsonb_typeof(turn_decisions) = 'array' THEN turn_decisions || $2::jsonb
       ELSE jsonb_build_array(turn_decisions) || $2::jsonb
     END
     WHERE id = (
       SELECT id FROM agent_checkpoints
       WHERE thread_id = $1
       ORDER BY step_number DESC
       LIMIT 1
       FOR UPDATE
     )`,
    [threadId, JSON.stringify(incoming)],
  );
}

export async function logHitlDecision(params: {
  threadId: string;
  checkpointId?: string | null;
  intentCategory?: string | null;
  decisionActor?: string;
  approverId?: string | null;
  approverRole?: string | null;
  decidedAt?: Date;
  decisionOutcome: string;
  alwaysEscalate: boolean;
  resumePayload: unknown;
}): Promise<void> {
  const pool = getPool();
  await pool.query(
    `INSERT INTO hitl_decisions
       (thread_id, checkpoint_id, intent_category, decision_actor,
        approver_id, approver_role, decided_at, decision_outcome,
        always_escalate, resume_payload)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)`,
    [
      params.threadId,
      params.checkpointId ?? null,
      params.intentCategory ?? null,
      params.decisionActor ?? "human",
      params.approverId ?? null,
      params.approverRole ?? null,
      params.decidedAt ?? new Date(),
      params.decisionOutcome,
      params.alwaysEscalate,
      JSON.stringify(params.resumePayload),
    ],
  );
}

export async function logToolExecution(params: {
  llmLogId: string;
  toolName: string;
  args: unknown;
  output: string;
  latencyMs: number;
  isSuccess: boolean;
  server?: string | null;
  toolKind?: "local" | "mcp" | "skill" | null;
  classification?: string | null;
  argFingerprint?: string | null;
}): Promise<void> {
  const pool = getPool();
  await pool.query(
    `INSERT INTO tool_executions
       (llm_log_id, tool_name, arguments, output_raw, latency_ms, is_success,
        server, tool_kind, classification, arg_fingerprint)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)`,
    [
      params.llmLogId,
      params.toolName,
      JSON.stringify(params.args),
      params.output,
      params.latencyMs,
      params.isSuccess,
      params.server ?? null,
      params.toolKind ?? null,
      params.classification ?? null,
      params.argFingerprint ?? null,
    ],
  );
}

export async function getLatestCheckpointId(
  threadId: string,
): Promise<string | null> {
  const pool = getPool();
  const result = await pool.query<{ id: string }>(
    `SELECT id FROM agent_checkpoints WHERE thread_id = $1 ORDER BY step_number DESC LIMIT 1`,
    [threadId],
  );
  return result.rows[0]?.id ?? null;
}

export async function getNextStepNumber(threadId: string): Promise<number> {
  const pool = getPool();
  const result = await pool.query<{ max: string | null }>(
    `SELECT MAX(step_number) AS max FROM agent_checkpoints WHERE thread_id = $1`,
    [threadId],
  );
  const max = result.rows[0]?.max;
  return max === null || max === undefined ? 0 : Number(max) + 1;
}
