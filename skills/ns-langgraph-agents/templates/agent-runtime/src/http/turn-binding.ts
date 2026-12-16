import { z } from "zod";
import { PRODUCT_SYSTEM_PROMPT_KEY } from "../conversation/system-prompt.js";
import { SUBJECT_ID_KEY } from "../graph/analyst/payload.js";
import type { ThreadOwner } from "../observability/postgres.js";
import type { Caller } from "./caller.js";

const ID_MAX = 255;
const PERSONA_MAX = 20_000;

const TurnBindingSchema = z.object({
  agent: z
    .object({
      id: z.string().trim().min(1).max(ID_MAX),
      system_prompt: z.string().max(PERSONA_MAX).optional(),
    })
    .optional(),
  subject_id: z.string().trim().min(1).max(ID_MAX).optional(),
});

/** Which persona and which record this turn is about; sent by the application every time. */
export type TurnBinding = z.infer<typeof TurnBindingSchema>;

export function parseTurnBinding(body: unknown): TurnBinding | null {
  const parsed = TurnBindingSchema.safeParse(body ?? {});
  return parsed.success ? parsed.data : null;
}

export function toThreadOwner(caller: Caller, binding: TurnBinding): ThreadOwner {
  return {
    tenantId: caller.tenantId,
    userId: caller.userId ?? null,
    agentId: binding.agent?.id ?? null,
    subjectId: binding.subject_id ?? null,
  };
}

export function isOwnedBy(owner: ThreadOwner, caller: Caller): boolean {
  return (
    owner.tenantId === caller.tenantId && owner.userId === (caller.userId ?? null)
  );
}

/** An omitted agent or subject counts as a mismatch: the turn would run with the wrong persona. */
export function matchesBinding(owner: ThreadOwner, binding: TurnBinding): boolean {
  return (
    owner.agentId === (binding.agent?.id ?? null) &&
    owner.subjectId === (binding.subject_id ?? null)
  );
}

export function bindingConfigurable(
  binding: TurnBinding,
): Record<string, string> {
  const persona = binding.agent?.system_prompt?.trim();
  return {
    ...(persona ? { [PRODUCT_SYSTEM_PROMPT_KEY]: persona } : {}),
    ...(binding.subject_id ? { [SUBJECT_ID_KEY]: binding.subject_id } : {}),
  };
}
