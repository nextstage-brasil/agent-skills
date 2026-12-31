import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { AGENTS_HOME } from './agentsLayout.js';

export const QA_SKILL = 'ns-qa-homologation';
export const REVIEW_SKILL = 'ns-reviewer';
export const REVIEW_GATE_HEADING = '## Review gate';
export const AGENTS_MD_REFRESH_COMMAND = 'npx @nextstage-brasil/harness agents-md --force';

/**
 * Routing row 0 written by `harness agents-md` and by `/ns-harness agents-md`
 * (`agents-md/template.md`): names the skill next to the homologation keyword.
 */
function hasQaRouting(agentsMd) {
  return agentsMd.includes(QA_SKILL) && /homologation keyword/i.test(agentsMd);
}

const REQUIRED_SECTIONS = [
  {
    skill: QA_SKILL,
    isPresent: hasQaRouting,
    problem: `AGENTS.md has no ${QA_SKILL} routing: "homologate <issue URL>" may start the dev flow instead.`,
  },
  {
    skill: REVIEW_SKILL,
    isPresent: (agentsMd) => agentsMd.includes(REVIEW_GATE_HEADING),
    problem: `AGENTS.md has no "${REVIEW_GATE_HEADING}" section: agents may review without loading ${REVIEW_SKILL}.`,
  },
];

/**
 * `init` never overwrites AGENTS.md and `sync`/`update` never regenerate it, so an older file
 * misses sections that installed skills rely on. Returns one warning per missing section; none
 * when AGENTS.md is absent (init writes it).
 */
export function agentsMdWarnings(projectRoot) {
  const agentsPath = join(projectRoot, 'AGENTS.md');
  if (!existsSync(agentsPath)) return [];
  const agentsMd = readFileSync(agentsPath, 'utf8');
  return REQUIRED_SECTIONS
    .filter(({ skill, isPresent }) =>
      existsSync(join(projectRoot, AGENTS_HOME, 'skills', skill)) && !isPresent(agentsMd))
    .map(({ problem }) => `${problem} Regenerate it: ${AGENTS_MD_REFRESH_COMMAND} (overwrites AGENTS.md; `
      + 're-apply hand edits) or run /ns-harness agents-md (refresh keeps custom sections).');
}
