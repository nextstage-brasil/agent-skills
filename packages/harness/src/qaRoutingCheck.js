import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { AGENTS_HOME } from './agentsLayout.js';

export const QA_SKILL = 'ns-qa-homologation';
export const AGENTS_MD_REFRESH_COMMAND = 'npx @nextstage-brasil/harness agents-md --force';

/**
 * Routing row 0 written by `harness agents-md` and by `/ns-harness agents-md`
 * (`agents-md/template.md`): names the skill next to the homologation keyword.
 */
function hasQaRouting(agentsMd) {
  return agentsMd.includes(QA_SKILL) && /homologation keyword/i.test(agentsMd);
}

/**
 * `init` never overwrites AGENTS.md and `sync`/`update` never regenerate it, so a project that
 * adds the QA skill keeps routing every issue URL to the dev flow. Returns the warning, or null
 * when the skill is absent, AGENTS.md is absent (init writes it) or the routing is already there.
 */
export function qaRoutingWarning(projectRoot) {
  if (!existsSync(join(projectRoot, AGENTS_HOME, 'skills', QA_SKILL))) return null;
  const agentsPath = join(projectRoot, 'AGENTS.md');
  if (!existsSync(agentsPath)) return null;
  if (hasQaRouting(readFileSync(agentsPath, 'utf8'))) return null;
  return `AGENTS.md has no ${QA_SKILL} routing (written before the skill was installed): "homologate <issue URL>" `
    + `may start the dev flow instead. Regenerate it: ${AGENTS_MD_REFRESH_COMMAND} (overwrites AGENTS.md; `
    + 're-apply hand edits) or run /ns-harness agents-md (refresh keeps custom sections).';
}
