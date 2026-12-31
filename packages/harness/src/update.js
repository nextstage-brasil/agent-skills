import { existsSync } from 'node:fs';
import { join } from 'node:path';
import * as p from '@clack/prompts';
import { listInstalledSkillNames } from './prepare.js';
import { allSkillNames } from './catalog.js';
import { formatRemovedExternalsSummary, pruneRemovedExternals } from './thirdPartySkills.js';
import { readManifestSkills, writeManifestSkills } from './manifest.js';
import { syncGitignore } from './syncGitignore.js';
import { untrackManagedSkills } from './untrackManagedSkills.js';
import { installSkills } from './installer.js';
import { isRetiredSkillName, pruneRetiredSkills } from './pruneRetiredSkills.js';
import {
  migrateRetiredSkillRefs,
  skillInstalledOnDisk,
} from './migrateRetiredSkillRefs.js';
import { syncSkills } from './syncSkills.js';
import { syncRules } from './syncRules.js';
import { syncSubagents } from './syncSubagents.js';
import { syncClaudeMd } from './syncClaudeMd.js';
import { syncClaudeHooks } from './syncClaudeHooks.js';
import { pruneExcludedAgentAdapters } from './pruneExcludedAgentAdapters.js';
import { HARNESS_ROOT, resolveAgents } from './agentsLayout.js';
import { logResolvedAgents } from './logResolvedAgents.js';
import { refreshHarnessReadme } from './refreshHarnessReadme.js';
import { syncRootReadme } from './syncRootReadme.js';
import { planSkillUpdates } from './skillUpdateDiff.js';
import { agentsMdWarnings } from './agentsMdChecks.js';

function isManaged(name) {
  return allSkillNames().includes(name);
}

/** Installed skills plus those recorded in manifest.skills (restores a deleted .agents/). */
function knownSkillNames(projectRoot) {
  const recorded = readManifestSkills(projectRoot);
  const wanted = recorded ? [...recorded.ns, ...recorded.external].filter(isManaged) : [];
  return [...new Set([...listInstalledSkillNames(projectRoot), ...wanted])]
    .filter((name) => !isRetiredSkillName(name))
    .sort();
}

export function listSkillsToUpdate(projectRoot, requested = []) {
  const installed = knownSkillNames(projectRoot);

  if (requested.length === 0) {
    return { skills: installed, skipped: [], notInstalled: [] };
  }

  const installedSet = new Set(installed);
  return {
    skills: requested.filter((name) => installedSet.has(name)),
    skipped: requested.filter((name) => !installedSet.has(name)),
    notInstalled: requested.filter((name) => !installedSet.has(name)),
  };
}

/** Record skills in the manifest, ignore them in git and drop them from the index. */
function reconcileSkillTracking(projectRoot, skills) {
  const managed = skills.filter(isManaged);
  const details = [];

  writeManifestSkills(projectRoot, { ns: managed });

  if (syncGitignore(projectRoot, { create: true }).written.length > 0) {
    details.push('Updated .gitignore with harness ignore paths');
  }

  if (syncRootReadme(projectRoot).written) {
    details.push('Updated README.md with harness usage');
  }

  const { untracked } = untrackManagedSkills(projectRoot);
  if (untracked.length > 0) {
    details.push(
      `Removed ${untracked.length} harness-managed path(s) from the git index (files kept): commit .gitignore + manifest.json`,
    );
  }
  return details;
}

/** update never regenerates AGENTS.md: say so when it lacks a section installed skills rely on. */
function warnStaleAgentsMd(projectRoot) {
  for (const warning of agentsMdWarnings(projectRoot)) {
    p.log.warn(warning);
  }
}

export async function runUpdate(argv = {}) {
  const projectRoot = argv.dir ?? process.cwd();
  const agentFlags = argv.agent ?? [];
  logResolvedAgents(projectRoot, agentFlags);
  const agents = resolveAgents(projectRoot, agentFlags);
  const dryRun = Boolean(argv['dry-run']);

  const migration = migrateRetiredSkillRefs(projectRoot, { dryRun });
  if (migration.migrations.length > 0) {
    const label = dryRun ? 'Would migrate retired skills' : 'Migrated retired skills';
    p.log.info(
      `${label}: ${migration.migrations.map((entry) => `${entry.oldName} → ${entry.newName}`).join(', ')}`,
    );
  }

  // Third-party skills are no longer shipped: delete harness-installed copies first.
  const removedSummary = formatRemovedExternalsSummary(
    pruneRemovedExternals(projectRoot, { dryRun, agents }),
  );
  if (removedSummary) {
    p.log.info(removedSummary);
  }

  const { skills: listed, notInstalled } = listSkillsToUpdate(projectRoot, argv.skill ?? []);
  const skills = [...new Set([...listed, ...migration.replacements])].sort();

  if (notInstalled.length > 0) {
    throw new Error(`Not installed (skipped): ${notInstalled.join(', ')}`);
  }

  if (skills.length === 0) {
    p.log.warn('No installed skills to update.');
    return { skills: [], skipped: true };
  }

  const diff = await planSkillUpdates(projectRoot, skills, {
    force: Boolean(argv.force),
    source: argv.source,
  });

  for (const name of migration.replacements) {
    if (!skillInstalledOnDisk(projectRoot, name) && !diff.toUpdate.includes(name)) {
      diff.toUpdate.push(name);
    }
  }

  if (dryRun) {
    p.log.info(
      `Would update ${diff.toUpdate.length} skill(s)`
      + (diff.upToDate.length > 0 ? `; ${diff.upToDate.length} already up to date` : ''),
    );
    if (diff.toUpdate.length > 0) {
      p.log.message(`Update: ${diff.toUpdate.join(', ')}`);
    }
    if (diff.upToDate.length > 0) {
      p.log.message(`Up to date: ${diff.upToDate.join(', ')}`);
    }
    if (diff.unchecked.length > 0 && diff.toUpdate.length > 0) {
      const uncheckedNames = diff.unchecked.map((entry) => entry.name);
      p.log.message(`No baseline hash (will refresh): ${uncheckedNames.join(', ')}`);
    }
    return { skills: diff.toUpdate, upToDate: diff.upToDate, dryRun: true, migration };
  }

  if (diff.upToDate.length > 0) {
    p.log.info(`${diff.upToDate.length} skill(s) already up to date`);
  }

  const trackingDetails = reconcileSkillTracking(projectRoot, skills);

  if (diff.toUpdate.length === 0) {
    p.log.success('All installed skills are up to date');
    for (const line of trackingDetails) {
      p.log.message(line);
    }
    const pruneOnly = pruneRetiredSkills(projectRoot, { agents });
    if (pruneOnly.removed.length > 0) {
      p.log.message(`Retired skills removed: ${pruneOnly.removable.map((e) => e.oldName).join(', ')}`);
    }
    warnStaleAgentsMd(projectRoot);
    return { skills: [], upToDate: diff.upToDate, skipped: false, migration };
  }

  const installOptions = {
    projectRoot,
    global: Boolean(argv.global),
    agents,
    copy: Boolean(argv.copy),
    source: argv.source,
  };

  installSkills(diff.toUpdate, installOptions);

  const details = [...trackingDetails];

  const pruneResult = pruneRetiredSkills(projectRoot, { agents });
  if (pruneResult.removed.length > 0) {
    const names = pruneResult.removable.map((entry) => entry.oldName).join(', ');
    details.push(`Retired skills removed: ${names}`);
  }

  const skillsSync = syncSkills(projectRoot, { agents, copy: Boolean(argv.copy) });
  if (skillsSync.written.length > 0) {
    details.push(`Skill adapters synced: ${skillsSync.written.length}`);
  }

  if (existsSync(join(projectRoot, HARNESS_ROOT))) {
    const rulesSync = syncRules(projectRoot, { agents });
    if (rulesSync.written.length > 0) {
      details.push(`Rule adapters synced: ${rulesSync.written.length}`);
    }
    const subagentsSync = syncSubagents(projectRoot, { agents });
    if (subagentsSync.seeded.length > 0) {
      details.push(`Subagents seeded: ${subagentsSync.seeded.join(', ')}`);
    }
    if (subagentsSync.written.length > 0) {
      details.push(`Subagent adapters synced: ${subagentsSync.written.length}`);
    }
  }

  const prunedAdapters = pruneExcludedAgentAdapters(projectRoot, agents);
  if (prunedAdapters.removed.length > 0) {
    details.push(`Excluded-agent adapters removed: ${prunedAdapters.removed.length}`);
  }

  const claudeMd = syncClaudeMd(projectRoot, { agents });
  if (claudeMd.written.length > 0) {
    details.push(claudeMd.upgraded ? 'Upgraded CLAUDE.md (legacy Claude Code boot stub)' : 'Created CLAUDE.md (Claude Code boot stub)');
  }

  const claudeHooks = syncClaudeHooks(projectRoot, { agents });
  if (claudeHooks.warning) details.push(claudeHooks.warning);
  if (claudeHooks.written.length > 0) {
    details.push('Updated .claude/settings.json (review Stop hook)');
  }

  const readmeResult = refreshHarnessReadme(projectRoot);
  if (readmeResult.updated) {
    details.push(`Refreshed ${HARNESS_ROOT}/README.md`);
  }

  p.log.success(
    `Updated ${diff.toUpdate.length} skill${diff.toUpdate.length === 1 ? '' : 's'}`
    + (diff.upToDate.length > 0 ? ` (${diff.upToDate.length} unchanged)` : ''),
  );
  for (const line of details) {
    p.log.message(line);
  }

  warnStaleAgentsMd(projectRoot);

  const installed = listInstalledSkillNames(projectRoot);
  if (installed.includes('ns-harness')) {
    p.note(
      [
        '/ns-harness prepare this repo',
        '',
        'Builds architecture rules, brownfield context, and AGENTS.md.',
        'Skip only if greenfield (no application code yet).',
      ].join('\n'),
      'Next — run in your AI agent',
    );
  }

  return { skills: diff.toUpdate, upToDate: diff.upToDate, skipped: false, migration };
}
