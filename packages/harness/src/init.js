import { existsSync } from 'node:fs';
import * as p from '@clack/prompts';
import { detectProject, isHarnessInstalled } from './detect.js';
import {
  allSkillNames,
  alwaysInstallSkills,
  getPreset,
  listCategories,
  assertPresetHarnessCompatible,
  warnMissingDepends,
  resolveDepends,
} from './catalog.js';
import { installSkills } from './installer.js';
import {
  formatRemovedExternalsSummary,
  pruneRemovedExternals,
  thirdPartySuggestions,
} from './thirdPartySkills.js';
import { scaffoldProject } from './scaffold.js';
import { resolveSource } from './source.js';
import { syncRules } from './syncRules.js';
import { syncSkills } from './syncSkills.js';
import { syncSubagents } from './syncSubagents.js';
import { syncDockerignore } from './syncDockerignore.js';
import { syncGitignore } from './syncGitignore.js';
import { generateAgentsMd } from './generateAgentsMd.js';
import { agentsMdWarnings } from './agentsMdChecks.js';
import { skillInstallWarnings } from './skillInstallWarnings.js';
import { buildPostInstallNotes } from './postInstallNotes.js';
import { pruneRetiredSkills } from './pruneRetiredSkills.js';
import { normalizeAgentIds } from './agentIds.js';
import { resolveAgentsConfig, HARNESS_ROOT } from './agentsLayout.js';
import { writeManifestAgents, writeManifestSkills, manifestPath } from './manifest.js';
import { untrackManagedSkills } from './untrackManagedSkills.js';
import { refreshHarnessReadme } from './refreshHarnessReadme.js';
import { syncRootReadme } from './syncRootReadme.js';
import { logResolvedAgents } from './logResolvedAgents.js';
import { pruneExcludedAgentAdapters } from './pruneExcludedAgentAdapters.js';
import { syncClaudeMd } from './syncClaudeMd.js';
import { syncClaudeHooks } from './syncClaudeHooks.js';
import { resolveRepoRoot, listPresetDocuments } from './presets.js';
import { join } from 'node:path';

export async function runInit(argv = {}) {
  p.intro('NextStage harness');

  const projectDir = await resolveProjectDir(argv.dir);
  const detection = detectProject(projectDir);

  p.log.info(
    detection.kind === 'existing'
      ? 'Existing project detected — manual skill selection starts empty unless you pick a preset.'
      : 'New or empty project — all skills are pre-selected by default.',
  );

  const plan = await resolveInstallPlanFromArgv(argv, detection);
  if (plan.nsSkills.length === 0) {
    p.cancel('No skills selected.');
    process.exit(1);
  }

  for (const warning of installWarnings(plan)) {
    p.log.warn(warning);
  }

  if (plan.dependsWarnings?.length && !argv['dry-run']) {
    for (const warning of plan.dependsWarnings) {
      p.log.warn(warning);
    }
  }

  p.log.step(`NextStage (${plan.nsSkills.length}): ${plan.nsSkills.join(', ')}`);

  const scaffoldOptions = resolveScaffoldOptions(argv);
  const agentFlags = argv.agent ?? [];
  const { agents } = agentFlags.length > 0
    ? { agents: normalizeAgentIds(agentFlags) }
    : resolveAgentsConfig(detection.projectRoot, []);
  const installOptions = {
    projectRoot: detection.projectRoot,
    global: Boolean(argv.global),
    agents,
    copy: Boolean(argv.copy),
    source: argv.source,
  };

  const resolvedSource = resolveSource(argv.source);

  if (argv['dry-run']) {
    p.log.info(`Source: ${resolvedSource}`);
    if (plan.presetIncludes?.length) {
      p.log.info(`Preset includes (${plan.presetIncludes.length}): ${plan.presetIncludes.join(', ')}`);
    }
    p.log.info(`Agents: ${agents.join(', ')}`);
    if (agentFlags.length === 0) {
      logResolvedAgents(detection.projectRoot, []);
    }
    p.log.info('Skill adapters → .claude/skills/ when Claude Code is targeted; Cursor reads `.agents/skills/` directly');
    p.log.info('Dry run — no files written, no skills installed.');
    p.outro('Done.');
    return;
  }

  const spinner = p.spinner();
  spinner.start('Installing skills via npx skills add…');

  try {
    installSkills(plan.nsSkills, installOptions);
    spinner.stop('Skills installed.');
  } catch (error) {
    spinner.stop('Installation failed.');
    p.cancel(error instanceof Error ? error.message : String(error));
    process.exit(1);
  }

  try {
    const summary = formatRemovedExternalsSummary(
      pruneRemovedExternals(detection.projectRoot, { agents }),
    );
    if (summary) {
      p.log.success(summary);
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const pruneResult = pruneRetiredSkills(detection.projectRoot, { agents });
    if (pruneResult.removed.length > 0) {
      const names = pruneResult.removable.map((entry) => entry.oldName).join(', ');
      p.log.success(`Removed retired skills: ${names}`);
    }
    if (pruneResult.skipped.length > 0) {
      const names = pruneResult.skipped.map((entry) => entry.oldName).join(', ');
      p.log.warn(`Retired skills kept (replacement missing): ${names}`);
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const skillsSyncResult = syncSkills(detection.projectRoot, {
      agents,
      copy: Boolean(argv.copy),
    });
    if (skillsSyncResult.written.length > 0) {
      p.log.success(`Skill adapters: ${skillsSyncResult.written.length} symlink(s)`);
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  let scaffoldRan = false;
  if (!scaffoldOptions.skip) {
    const result = scaffoldProject(detection.projectRoot, { ...scaffoldOptions, activeAgents: agents });
    scaffoldRan = result.created.length > 0;
    if (result.created.length > 0) {
      p.log.success(`Created: ${result.created.join(', ')}`);
    }
    if (result.skipped.length > 0) {
      p.log.warn(`Skipped (already exist): ${result.skipped.join(', ')}`);
    }

    try {
      const syncResult = syncRules(detection.projectRoot, { agents });
      if (syncResult.written.length > 0) {
        p.log.success(`Synced rule adapters: ${syncResult.written.length} file(s)`);
      }
    } catch (error) {
      p.log.warn(
        error instanceof Error ? error.message : String(error),
      );
    }

    try {
      const subagentsResult = syncSubagents(detection.projectRoot, { agents });
      if (subagentsResult.seeded.length > 0) {
        p.log.success(`Seeded subagents: ${subagentsResult.seeded.join(', ')}`);
      }
      if (subagentsResult.written.length > 0) {
        p.log.success(`Synced subagent adapters: ${subagentsResult.written.length} file(s)`);
      }
    } catch (error) {
      p.log.warn(
        error instanceof Error ? error.message : String(error),
      );
    }

    try {
      const dockerignoreResult = syncDockerignore(detection.projectRoot);
      if (dockerignoreResult.written.length > 0) {
        p.log.success('Ensured .dockerignore has harness ignore paths');
      }
    } catch (error) {
      p.log.warn(error instanceof Error ? error.message : String(error));
    }

    try {
      writeManifestSkills(detection.projectRoot, {
        preset: argv.preset ?? null,
        ns: plan.nsSkills,
      });
      const gitignoreResult = syncGitignore(detection.projectRoot, { create: true });
      if (gitignoreResult.written.length > 0) {
        p.log.success('Updated .gitignore with harness ignore paths');
      }
      const { untracked } = untrackManagedSkills(detection.projectRoot);
      if (untracked.length > 0) {
        p.log.success(
          `Removed ${untracked.length} harness-managed path(s) from the git index (files kept) — commit .gitignore + manifest.json`,
        );
      }
    } catch (error) {
      p.log.warn(error instanceof Error ? error.message : String(error));
    }
  }

  if (!scaffoldOptions.skip) {
    try {
      const agentsMdResult = generateAgentsMd(detection.projectRoot, { force: false, agents });
      if (agentsMdResult.skipped) {
        p.log.info(agentsMdResult.reason);
      } else {
        p.log.success(`Generated: ${agentsMdResult.written.join(', ')}`);
      }
    } catch (error) {
      p.log.warn(error instanceof Error ? error.message : String(error));
    }
  }

  for (const warning of agentsMdWarnings(detection.projectRoot)) {
    p.log.warn(warning);
  }

  try {
    if (existsSync(manifestPath(detection.projectRoot))) {
      writeManifestAgents(detection.projectRoot, agents);
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const prunedAdapters = pruneExcludedAgentAdapters(detection.projectRoot, agents);
    if (prunedAdapters.removed.length > 0) {
      p.log.success(`Removed adapters for excluded agents: ${prunedAdapters.removed.length} path(s)`);
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const claudeMd = syncClaudeMd(detection.projectRoot, { agents });
    if (claudeMd.written.length > 0) {
      p.log.success(claudeMd.upgraded ? 'Upgraded CLAUDE.md (legacy Claude Code boot stub)' : 'Created CLAUDE.md (Claude Code boot stub)');
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const claudeHooks = syncClaudeHooks(detection.projectRoot, { agents });
    if (claudeHooks.warning) p.log.warn(claudeHooks.warning);
    if (claudeHooks.written.length > 0) {
      p.log.success('Updated .claude/settings.json (review Stop hook)');
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  try {
    const readmeResult = refreshHarnessReadme(detection.projectRoot);
    if (readmeResult.updated) {
      p.log.success(`Updated: ${HARNESS_ROOT}/README.md`);
    }
    if (syncRootReadme(detection.projectRoot).written) {
      p.log.success('Updated README.md with harness usage');
    }
  } catch (error) {
    p.log.warn(error instanceof Error ? error.message : String(error));
  }

  p.note(
    buildPostInstallNotes({
      preset: argv.preset,
      installedSkills: plan.nsSkills,
      projectRoot: detection.projectRoot,
      scaffoldRan,
      noScaffold: Boolean(scaffoldOptions.skip),
      thirdPartySuggestions: thirdPartySuggestions(plan.nsSkills),
    }),
    'Next steps',
  );

  p.outro('NextStage harness ready.');
}

/** Preset warnings, then host requirements of every skill to install (same text printed once). */
function installWarnings(plan) {
  return [...new Set([...(plan.presetWarnings ?? []), ...skillInstallWarnings(plan.nsSkills)])];
}

async function resolveProjectDir(argvDir) {
  if (argvDir) return argvDir;

  const cwd = process.cwd();
  if (!process.stdin.isTTY) {
    return cwd;
  }

  if (isHarnessInstalled(cwd)) {
    p.log.info(`Using ${cwd} (harness already installed)`);
    return cwd;
  }

  const dir = await p.text({
    message: 'Project directory',
    placeholder: cwd,
    defaultValue: cwd,
  });

  if (p.isCancel(dir)) {
    p.cancel('Init cancelled.');
    process.exit(0);
  }

  return dir || cwd;
}

async function resolveInstallPlanFromArgv(argv, detection) {
  if (argv.all) {
    return wrapInstallPlan(allSkillNames());
  }

  if (argv.preset) {
    return planFromPresetId(argv.preset);
  }

  if (argv.skill?.length) {
    return wrapInstallPlan(argv.skill);
  }

  if (!process.stdin.isTTY || argv.yes) {
    return wrapInstallPlan(allSkillNames());
  }

  const presetDocs = listPresetDocuments(resolveRepoRoot());
  const mode = await p.select({
    message: 'What do you want to install?',
    initialValue: 'spec-driven',
    options: [
      ...presetDocs.map((doc) => ({
        value: doc.name,
        label: `${doc.name} (${doc.description})`,
      })),
      { value: 'all', label: 'All NextStage skills' },
      { value: 'manual', label: 'Choose manually' },
    ],
  });

  if (p.isCancel(mode)) {
    p.cancel('Init cancelled.');
    process.exit(0);
  }

  if (mode === 'all') {
    return wrapInstallPlan(allSkillNames());
  }

  if (mode !== 'manual') {
    return planFromPresetId(mode);
  }

  return selectSkillsManually(detection);
}

function planFromPresetId(presetId) {
  const indexed = getPreset(presetId);
  if (!indexed) {
    throw new Error(`Unknown preset: ${presetId}`);
  }

  assertPresetHarnessCompatible(indexed.requires_harness);

  return wrapInstallPlan(indexed.skills, {
    presetIncludes: indexed.includes ?? [],
    presetWarnings: indexed.warnings ?? [],
    dependsWarnings: warnMissingDepends(indexed.skills),
  });
}

function wrapInstallPlan(nsSkillIds, extras = {}) {
  return {
    nsSkills: resolveDepends([...new Set(nsSkillIds)]),
    presetIncludes: extras.presetIncludes ?? [],
    presetWarnings: extras.presetWarnings ?? [],
    dependsWarnings: extras.dependsWarnings ?? [],
  };
}

async function selectSkillsManually(detection) {
  const categories = listCategories();
  const selectedNs = new Set(
    detection.kind === 'new' ? alwaysInstallSkills() : [],
  );

  for (const category of categories) {
    const options = category.skills.map((skill) => ({
      value: skill,
      label: skill,
    }));

    const picked = await p.multiselect({
      message: category.label,
      options,
      required: false,
      initialValues: [...selectedNs].filter((skill) => category.skills.includes(skill)),
    });

    if (p.isCancel(picked)) {
      p.cancel('Init cancelled.');
      process.exit(0);
    }

    for (const skill of picked) {
      selectedNs.add(skill);
    }
  }

  return wrapInstallPlan([...selectedNs]);
}

function resolveScaffoldOptions(argv) {
  if (argv['no-scaffold']) {
    return { skip: true };
  }

  return {
    skip: false,
    agents: true,
    docs: true,
    force: false,
  };
}
