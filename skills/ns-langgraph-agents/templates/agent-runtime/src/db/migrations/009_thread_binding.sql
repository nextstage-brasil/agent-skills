-- Conversation binding sent by the application: which agent persona, which business record.
-- Safe to re-run.

ALTER TABLE threads ADD COLUMN IF NOT EXISTS agent_id   VARCHAR(255);
ALTER TABLE threads ADD COLUMN IF NOT EXISTS subject_id VARCHAR(255);

CREATE INDEX IF NOT EXISTS idx_threads_owner ON threads(tenant_id, user_id);
