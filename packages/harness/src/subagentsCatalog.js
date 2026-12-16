/**
 * Built-in thin skill bridges. Presets that install the mapped skill get the
 * matching subagent seeded into manifest.subagents (model preserved on update).
 * `extraSteps` = bridge-specific rules appended to the generated canonical body.
 */
export const DEFAULT_SUBAGENTS = [
  {
    name: 'coder-agent',
    skill: 'ns-coder',
    description:
      '(NS) Thin bridge to ns-coder. Invoke for ad-hoc coding — loads AGENTS.md then the skill workflow.',
    model: {
      cursor: 'inherit',
      claude: 'sonnet',
      antigravity: 'inherit',
    },
    readonly: false,
  },
  {
    name: 'reviewer-agent',
    skill: 'ns-reviewer',
    description:
      '(NS) Thin bridge to ns-reviewer. Invoke for the review gate — loads AGENTS.md then the skill workflow.',
    model: {
      cursor: 'inherit',
      claude: 'opus',
      antigravity: 'inherit',
    },
    readonly: true,
  },
  {
    name: 'task-writer-agent',
    skill: 'ns-spec-driven',
    skillReference: 'references/task-generator.md',
    description:
      '(NS) Thin bridge to ns-spec-driven task-generator reference. Invoke to write SDD task files — prefer a cheaper model than planning.',
    model: {
      cursor: 'inherit',
      claude: 'haiku',
      antigravity: 'inherit',
    },
    readonly: false,
  },
  {
    name: 'qa-agent',
    skill: 'ns-qa-homologation',
    description:
      '(NS) Thin bridge to ns-qa-homologation. Invoke only when asked by name for acceptance homologation of a delivered issue — loads AGENTS.md then the skill workflow.',
    model: {
      cursor: 'inherit',
      claude: 'sonnet',
      antigravity: 'inherit',
    },
    readonly: false,
    extraSteps: [
      '**Bridge mode — human pauses** (skill `SKILL.md` → Bridge mode). You have no channel to the human. At any skill pause (`qa_run.py next` action `wait`; Q0 profile errors) record it, then end your turn with the final line `PAUSED: <reason> <path>` exactly as `next` prints it in `bridge`. The parent session shows `<path>` verbatim to the human and re-invokes you with the human\'s literal reply.',
      '**Never answer for the human.** Approval, continue, and publish answers come only from that relayed reply (recorded verbatim as `answer_text`) — never from the request text ("homologate and publish"), never from a paraphrase.',
    ],
  },
];

export function defaultSubagentByName(name) {
  return DEFAULT_SUBAGENTS.find((entry) => entry.name === name) ?? null;
}

export function defaultSubagentBySkill(skill) {
  return DEFAULT_SUBAGENTS.find((entry) => entry.skill === skill) ?? null;
}
