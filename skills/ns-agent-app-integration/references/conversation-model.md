# Conversation model

Application DB = source of truth. UI and audit never read checkpointer.

## Tables

| Table | Columns beyond id, tenant, timestamps |
| ----- | ------------------------------------- |
| `agents` | name, description, icon, color, `kind`, system_prompt, sort order, active, `is_system`, deleted_at |
| `agent_suggestions` | agent, text, sort order |
| `conversations` | user, agent, subject_id?, title, `thread_id`, favorite, archived_at, deleted_at, `turn_started_at?`, `turn_seen_at?` |
| `messages` | conversation, role, content, `blocks` JSON?, `interrupt` JSON?, `error_code?` |

| Rule | Why |
| ---- | --- |
| Conversation bound to one agent and one subject forever | Thread memory belongs to them. Switch = new conversation |
| `thread_id` created by agent-api, stored, hidden from API resource | Browser has no use for it |
| User message saved **before** calling agent | Crash keeps the question |
| Assistant message, interrupt, mark clear: one transaction | No answered-but-busy state |
| Partial text of a failed or cancelled turn | Not saved as answer |
| Title from first message, trimmed; editable | No LLM call |
| Agent deactivated or subject gone | Conversation read-only with reason; history stays |
| Deleting conversation | Cancel turn, soft delete; purge job removes thread too |

`turn_started_at` = one-turn lock across processes. Take with conditional update, not read then write:

```sql
UPDATE conversations
   SET turn_started_at = now(), turn_seen_at = now()
 WHERE id = :id AND (turn_seen_at IS NULL OR turn_seen_at < now() - :stale);
```

Zero rows = `409`.

Per-user limit, same freshness rule:

```sql
SELECT count(*) FROM conversations
 WHERE user_id = :user AND turn_seen_at >= now() - :stale;
```

Release = both columns `NULL`, inside transaction that saves outcome.

## API to browser

| Route | Returns |
| ----- | ------- |
| List agents | id, name, description, icon, color, `requires_subject`, `available`; never system_prompt |
| List conversations | Page, filters (agent, favorite, archived, search), counts per agent |
| Get conversation | Messages, `turn_running`, `read_only_reason?` |
| Send, resume | SSE |
| Cancel, rename, favorite, archive, delete | JSON |

Foreign conversation = `404`. Every route behind same permission as screen.

## Usage audit

| Event | Payload |
| ----- | ------- |
| Chat opened | Agent, surface |
| Record consulted through agent | Record id, from **tool route**, not from model text |
| Access denied | Resource type, id |
| Guard refusal | `category`, `reason` from terminal envelope |
| Limit reached | Which limit |
| Agent created, changed, removed | Before and after, capped length |

Never question or answer text. Audit write failure: logged, turn continues.
