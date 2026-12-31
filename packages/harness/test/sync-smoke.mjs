import { mkdtempSync, readFileSync, rmSync, writeFileSync, mkdirSync, copyFileSync, lstatSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { scaffoldProject } from '../src/scaffold.js';
import { syncRules, hashBody, stripFrontmatter } from '../src/syncRules.js';
import { syncSkills } from '../src/syncSkills.js';
import { syncDockerignore, buildDockerignoreBlock } from '../src/syncDockerignore.js';
import { syncGitignore, buildGitignoreBlock } from '../src/syncGitignore.js';
import { generateAgentsMd } from '../src/generateAgentsMd.js';
import { AGENTS_MD_REFRESH_COMMAND, REVIEW_GATE_HEADING, agentsMdWarnings } from '../src/agentsMdChecks.js';
import { JUDGE_HOOK_COMMAND, REVIEW_HOOK_COMMAND, syncClaudeHooks } from '../src/syncClaudeHooks.js';
import { skillInstallWarnings } from '../src/skillInstallWarnings.js';
import { pruneRetiredSkills, assessPruneRetiredSkills } from '../src/pruneRetiredSkills.js';
import { migrateRetiredSkillRefs } from '../src/migrateRetiredSkillRefs.js';
import { pruneRemovedExternals, thirdPartySuggestions } from '../src/thirdPartySkills.js';
import { pruneExcludedAgentAdapters } from '../src/pruneExcludedAgentAdapters.js';
import { listSkillsToUpdate } from '../src/update.js';
import { computeSkillFolderHash, planSkillUpdates } from '../src/skillUpdateDiff.js';
import { resolveAgentsConfig, CLAUDE_MD_CONTENT, LEGACY_CLAUDE_MD_CONTENTS } from '../src/agentsLayout.js';
import { syncClaudeMd } from '../src/syncClaudeMd.js';
import { skillsCliAgents, SKILLS_CLI } from '../src/installer.js';
import { buildPostInstallNotes } from '../src/postInstallNotes.js';
import { writeManifestAgents, writeManifestSkills, readManifestSkills } from '../src/manifest.js';
import { untrackManagedSkills } from '../src/untrackManagedSkills.js';
import { syncRootReadme, stripRootReadme } from '../src/syncRootReadme.js';
import { syncSubagents } from '../src/syncSubagents.js';
import { buildSubagentBody } from '../src/subagentCanonical.js';
import { ensureSubagents } from '../src/ensureSubagents.js';
import { runUninstall, assessUninstall } from '../src/uninstall.js';
import { patchIgnoreContent, stripIgnoreContent } from '../src/patchIgnoreContent.js';
import { allSkillNames, alwaysInstallSkills, getPreset } from '../src/catalog.js';
import { presetSummaries } from '../src/listCatalog.js';
import {
  AGENTS_HOME,
  DOCKERIGNORE_BLOCK_HEADER,
  DOCKERIGNORE_ENTRIES,
  GITIGNORE_BLOCK_HEADER,
  GITIGNORE_ENTRIES,
} from '../src/agentsLayout.js';

const __dirname = dirname(fileURLToPath(import.meta.url));
const harnessRoot = join(__dirname, '..');
const cliPath = join(harnessRoot, 'bin', 'cli.js');

function assert(condition, message) {
  if (!condition) {
    throw new Error(`assert failed: ${message}`);
  }
}

/** Expected absorb warnings (e.g. conflict-rule fixture) — not test failures. */
const silentAbsorbWarn = () => { };

function runCli(args, cwd) {
  const result = spawnSync(process.execPath, [cliPath, ...args], {
    cwd,
    encoding: 'utf8',
  });
  return result;
}

let tempDir;
try {
  await (async () => {
    tempDir = mkdtempSync(join(tmpdir(), 'harness-sync-'));

    // 1. Scaffold creates .nextstage-harness/
    const scaffoldResult = scaffoldProject(tempDir, { agents: true, docs: true });
    assert(
      scaffoldResult.created.some((f) => f.includes('.nextstage-harness/manifest.json')),
      'scaffold should create manifest.json',
    );
    assert(
      scaffoldResult.created.some((f) => f.includes('.nextstage-harness/rules/architecture-rules.md')),
      'scaffold should create architecture-rules stub',
    );
    assert(
      scaffoldResult.created.some((f) => f.includes('.nextstage-harness/rules/project-rules.md')),
      'scaffold should create project-rules stub',
    );
    const scaffoldManifest = JSON.parse(
      readFileSync(join(tempDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
    );
    assert(
      scaffoldManifest.rules.some((r) => r.name === 'project-rules' && r.cursor?.alwaysApply === true),
      'scaffold manifest should include project-rules entry',
    );
    assert(
      scaffoldResult.created.some((f) => f.includes('.nextstage-harness/README.md')),
      'scaffold should create .nextstage-harness/README.md',
    );
    assert(
      readFileSync(join(tempDir, '.nextstage-harness', 'README.md'), 'utf8').includes('add-rule'),
      'harness README should mention add-rule',
    );
    for (const dir of ['docs/context', 'docs/specs', 'docs/specs/_pending', 'docs/versions']) {
      assert(existsSync(join(tempDir, ...dir.split('/'))), `scaffold should create ${dir}`);
      assert(
        existsSync(join(tempDir, ...dir.split('/'), '.gitkeep')),
        `scaffold should create ${dir}/.gitkeep`,
      );
    }
    assert(!existsSync(join(tempDir, '.agents', 'docs')), 'scaffold must not create .agents/docs');

    writeFileSync(join(tempDir, '.nextstage-harness', 'README.md'), '# stale guide\n', 'utf8');
    const readmeResync = scaffoldProject(tempDir, { agents: true, docs: false });
    assert(
      readmeResync.created.some((entry) => entry.includes('README.md (updated)')),
      'scaffold should refresh existing harness README',
    );
    assert(
      readFileSync(join(tempDir, '.nextstage-harness', 'README.md'), 'utf8').includes('Start here'),
      'refreshed README should match current template',
    );

    const legacyManifestDir = mkdtempSync(join(tmpdir(), 'harness-legacy-manifest-'));
    const legacyManifestPath = join(legacyManifestDir, '.nextstage-harness', 'manifest.json');
    const legacyRulesDir = join(legacyManifestDir, '.nextstage-harness', 'rules');
    mkdirSync(legacyRulesDir, { recursive: true });
    writeFileSync(
      legacyManifestPath,
      `${JSON.stringify(
        {
          version: 1,
          agents: ['cursor', 'claude-code'],
          rules: [
            {
              name: 'architecture-rules',
              canonical: 'rules/architecture-rules.md',
              cursor: {
                alwaysApply: true,
                description: 'Technical constitution for AI agents',
              },
              claude: { paths: null },
            },
          ],
          subagents: [],
        },
        null,
        2,
      )}\n`,
      'utf8',
    );
    copyFileSync(
      join(harnessRoot, 'templates', 'rules', 'architecture-rules.stub.md'),
      join(legacyRulesDir, 'architecture-rules.md'),
    );
    const legacyMigrate = scaffoldProject(legacyManifestDir, { agents: true, docs: false });
    assert(
      legacyMigrate.created.some((entry) => entry.includes('project-rules entry added')),
      'scaffold should append project-rules to existing manifest',
    );
    assert(
      existsSync(join(legacyRulesDir, 'project-rules.md')),
      'scaffold should create missing project-rules on existing project',
    );
    const legacyManifest = JSON.parse(readFileSync(legacyManifestPath, 'utf8'));
    assert(
      legacyManifest.rules.some((r) => r.name === 'project-rules'),
      'migrated manifest should include project-rules',
    );
    rmSync(legacyManifestDir, { recursive: true, force: true });

    // 2. sync generates adapters with matching hash
    const canonicalPath = join(tempDir, '.nextstage-harness', 'rules', 'architecture-rules.md');
    const edited = `${readFileSync(canonicalPath, 'utf8')}\n\n## Test marker\n\nSmoke test content.\n`;
    writeFileSync(canonicalPath, edited, 'utf8');

    const syncResult = syncRules(tempDir, { agents: ['cursor', 'claude-code', 'antigravity'], absorbWarn: silentAbsorbWarn });
    assert(syncResult.written.length >= 6, 'sync should write cursor, claude, and antigravity adapters for both rules');

    const cursorAdapter = join(tempDir, '.cursor', 'rules', 'architecture-rules.mdc');
    const claudeAdapter = join(tempDir, '.claude', 'rules', 'architecture-rules.md');
    const antigravityAdapter = join(tempDir, '.agents', 'rules', 'architecture-rules.md');
    const projectCursorAdapter = join(tempDir, '.cursor', 'rules', 'project-rules.mdc');
    const projectClaudeAdapter = join(tempDir, '.claude', 'rules', 'project-rules.md');
    const projectAntigravityAdapter = join(tempDir, '.agents', 'rules', 'project-rules.md');
    assert(existsSync(projectCursorAdapter), 'sync should write project-rules cursor adapter');
    assert(existsSync(projectClaudeAdapter), 'sync should write project-rules claude adapter');
    assert(existsSync(projectAntigravityAdapter), 'sync should write project-rules antigravity adapter');
    assert(readFileSync(cursorAdapter, 'utf8').includes('Smoke test content'), 'cursor adapter should contain body');
    assert(readFileSync(claudeAdapter, 'utf8').includes('Smoke test content'), 'claude adapter should contain body');
    assert(readFileSync(antigravityAdapter, 'utf8').includes('Smoke test content'), 'antigravity adapter should contain body');

    const body = stripFrontmatter(edited);
    const expectedHash = hashBody(body);
    assert(
      readFileSync(cursorAdapter, 'utf8').includes(`sha256=${expectedHash}`),
      'cursor adapter should embed canonical hash',
    );
    assert(
      readFileSync(antigravityAdapter, 'utf8').includes(`sha256=${expectedHash}`),
      'antigravity adapter should embed canonical hash',
    );

    // 3. sync --check passes after sync
    let check = runCli(['sync', '--check', '--dir', tempDir], harnessRoot);
    assert(check.status === 0, `sync --check should pass: ${check.stderr}${check.stdout}`);

    // 4. sync --check fails when canonical changes without re-sync
    writeFileSync(canonicalPath, `${readFileSync(canonicalPath, 'utf8')}\nDrift line.\n`, 'utf8');
    check = runCli(['sync', '--check', '--dir', tempDir], harnessRoot);
    assert(check.status === 1, 'sync --check should fail when canonical changed without re-sync');

    // Re-sync before absorb / add-rule sections need clean state
    syncRules(tempDir, { agents: ['cursor', 'claude-code', 'antigravity'], absorbWarn: silentAbsorbWarn });
    check = runCli(['sync', '--check', '--dir', tempDir], harnessRoot);
    assert(check.status === 0, `sync --check should pass after re-sync: ${check.stderr}${check.stdout}`);

    // 5. skill adapters — Claude only (Cursor reads .agents/skills/ directly)
    const skillsCanonical = join(tempDir, '.agents', 'skills', 'ns-coder');
    mkdirSync(skillsCanonical, { recursive: true });
    writeFileSync(join(skillsCanonical, 'SKILL.md'), '---\nname: ns-coder\ndescription: test\n---\n\n# Code Coder\n', 'utf8');
    const skillSync = syncSkills(tempDir, { agents: ['cursor', 'claude-code'] });
    assert(skillSync.written.some((entry) => entry.includes('.claude/skills')), 'syncSkills should write claude adapter');
    assert(
      !skillSync.written.some((entry) => entry.includes('.cursor/skills') && !entry.includes('removed-legacy-adapter')),
      'syncSkills should not create cursor skill adapters',
    );
    const claudeSkill = join(tempDir, '.claude', 'skills', 'ns-coder');
    assert(exists(claudeSkill), 'claude skill symlink missing');
    assert(
      lstatSync(claudeSkill).isSymbolicLink() || skillSync.written.some((entry) => entry.includes('copy')),
      'claude skill should be symlink unless copy fallback',
    );

    // 6. agents-md from installed skills layout
    const skillsDir = join(tempDir, '.agents', 'skills', 'ns-harness');
    mkdirSync(skillsDir, { recursive: true });
    writeFileSync(join(skillsDir, 'SKILL.md'), '# stub\n', 'utf8');
    const agentsMd = generateAgentsMd(tempDir, { force: true });
    assert(!agentsMd.skipped, 'agents-md should write files');
    assert(exists(join(tempDir, 'AGENTS.md')), 'AGENTS.md missing');
    const claudeMd = readFileSync(join(tempDir, 'CLAUDE.md'), 'utf8');
    assert(claudeMd.includes('\n@AGENTS.md\n'), 'CLAUDE.md must import AGENTS.md (Claude Code does not load it natively)');
    assert(claudeMd.includes('AGENTS.local.md'), 'CLAUDE.md must require AGENTS.local.md');
    assert(claudeMd.includes('.claude/rules/'), 'CLAUDE.md must point at injected rule adapters');
    assert(claudeMd.includes('.claude/agents/'), 'CLAUDE.md must point to project subagents');
    assert(!claudeMd.includes('@.claude/agents'), 'CLAUDE.md must not @-import a directory');

    // 6a. Claude-only install still lands in canonical .agents/skills/
    assert(
      skillsCliAgents(['claude-code']).join(',') === 'claude-code,universal',
      'claude-only install must add universal agent for .agents/skills/',
    );
    assert(
      skillsCliAgents(['cursor', 'claude-code']).join(',') === 'cursor,claude-code',
      'cursor already targets .agents/skills/',
    );
    assert(skillsCliAgents(['claude-code'], true).join(',') === 'claude-code', 'global install unchanged');

    // 6b. legacy stub upgraded in place; hand-edited CLAUDE.md left alone
    const legacyDir = join(tempDir, 'claude-legacy');
    mkdirSync(legacyDir, { recursive: true });
    writeFileSync(join(legacyDir, 'CLAUDE.md'), LEGACY_CLAUDE_MD_CONTENTS.at(-1), 'utf8');
    const legacyCheck = syncClaudeMd(legacyDir, { agents: ['claude-code'], check: true });
    assert(legacyCheck.drifts.includes('CLAUDE.md'), 'sync --check should report legacy CLAUDE.md stub as drift');
    const legacySync = syncClaudeMd(legacyDir, { agents: ['claude-code'] });
    assert(legacySync.upgraded, 'legacy CLAUDE.md stub should be upgraded');
    assert(
      readFileSync(join(legacyDir, 'CLAUDE.md'), 'utf8') === CLAUDE_MD_CONTENT,
      'upgraded CLAUDE.md should equal current stub',
    );
    writeFileSync(join(legacyDir, 'CLAUDE.md'), `${LEGACY_CLAUDE_MD_CONTENTS[0]}\nTeam note.\n`, 'utf8');
    const editedSync = syncClaudeMd(legacyDir, { agents: ['claude-code'] });
    assert(editedSync.written.length === 0, 'hand-edited CLAUDE.md must not be overwritten');
    const agentsMdPath = join(tempDir, 'AGENTS.md');
    let agentsMdText = readFileSync(agentsMdPath, 'utf8');
    assert(agentsMdText.includes('ns-harness'), 'AGENTS.md should list installed skill');
    assert(
      agentsMdText.includes('references/acceptance-tier.md'),
      'AGENTS.md Docker and testing should point to the acceptance tier',
    );
    assert(
      !agentsMdText.includes('## Acceptance tier'),
      'AGENTS.md must not inline the acceptance tier without ns-qa-homologation',
    );
    const acceptanceDir = join(tempDir, 'acceptance-tier');
    const acceptanceSkillDir = join(acceptanceDir, '.agents', 'skills', 'ns-qa-homologation');
    mkdirSync(acceptanceSkillDir, { recursive: true });
    writeFileSync(join(acceptanceSkillDir, 'SKILL.md'), '# stub\n', 'utf8');
    generateAgentsMd(acceptanceDir, { force: true, agents: ['cursor'] });
    const acceptanceAgentsMd = readFileSync(join(acceptanceDir, 'AGENTS.md'), 'utf8');
    assert(
      acceptanceAgentsMd.includes('## Acceptance tier'),
      'AGENTS.md must inline the acceptance tier when ns-qa-homologation is installed',
    );
    assert(
      acceptanceAgentsMd.indexOf('## Acceptance tier') > acceptanceAgentsMd.indexOf('## Docker and testing'),
      'acceptance tier must follow Docker and testing',
    );
    assert(!agentsMdText.includes('harness-sync-managed'), 'AGENTS.md must not include sync marker');
    assert(
      !agentsMdText.includes('harness-agents-md: generated'),
      'AGENTS.md must not include agents-md generated comment',
    );
    const withLegacyMarkers = `<!-- harness-agents-md: generated by @nextstage-brasil/harness agents-md -->\n<!-- harness-sync-managed: last-sync=2026-08-18T00:00:00.000Z -->\n${agentsMdText}`;
    writeFileSync(agentsMdPath, withLegacyMarkers, 'utf8');
    syncRules(tempDir, { agents: ['cursor', 'claude-code', 'antigravity'], absorbWarn: silentAbsorbWarn });
    agentsMdText = readFileSync(agentsMdPath, 'utf8');
    assert(!agentsMdText.includes('last-sync='), 'sync should strip legacy last-sync once');
    assert(!agentsMdText.includes('harness-sync-managed'), 'sync should strip sync marker once');
    assert(
      !agentsMdText.includes('harness-agents-md: generated'),
      'sync should strip agents-md generated comment once',
    );
    const agentsMdAfterStrip = agentsMdText;
    syncRules(tempDir, { agents: ['cursor', 'claude-code', 'antigravity'], absorbWarn: silentAbsorbWarn });
    assert(
      readFileSync(agentsMdPath, 'utf8') === agentsMdAfterStrip,
      'second sync must not rewrite AGENTS.md',
    );

    // 7. sync absorbs orphan .cursor/rules/*.mdc into canonical + manifest
    const absorbDir = mkdtempSync(join(tmpdir(), 'harness-absorb-'));
    try {
      scaffoldProject(absorbDir, { agents: true, docs: false });
      const orphanDir = join(absorbDir, '.cursor', 'rules');
      mkdirSync(orphanDir, { recursive: true });

      writeFileSync(
        join(orphanDir, 'always-on-extra.mdc'),
        `---
description: Always-on orphan from Cursor UI
alwaysApply: true
---

# Always On Extra

Must load every session.
`,
        'utf8',
      );
      writeFileSync(
        join(orphanDir, 'scoped-frontend.mdc'),
        `---
description: Scoped frontend orphan
globs: apps/web/**,packages/ui/**
---

# Scoped Frontend

Path-scoped conventions.
`,
        'utf8',
      );
      writeFileSync(
        join(orphanDir, 'conflict-rule.mdc'),
        `---
description: Conflict alwaysApply wins
alwaysApply: true
globs: src/**
---

# Conflict Rule

alwaysApply should win.
`,
        'utf8',
      );
      writeFileSync(
        join(orphanDir, 'no-desc-rule.mdc'),
        `---
alwaysApply: false
---

# No Desc Rule

Default description expected.
`,
        'utf8',
      );
      // fixture without harness bootstrap (legacy body)
      copyFileSync(
        join(__dirname, 'fixtures', 'legacy-rule.mdc'),
        join(orphanDir, 'backend-rules.mdc'),
      );

      const absorbCheck = syncRules(absorbDir, {
        agents: ['cursor', 'claude-code'],
        check: true,
        absorbWarn: silentAbsorbWarn,
      });
      assert(!absorbCheck.ok, 'sync --check should report orphan .mdc as drift');
      assert(
        absorbCheck.drifts.some((p) => p.endsWith('always-on-extra.mdc')),
        'check drifts should include orphan always-on-extra.mdc',
      );
      assert(
        !existsSync(join(absorbDir, '.nextstage-harness', 'rules', 'always-on-extra.md')),
        'check mode must not absorb orphans',
      );

      const absorbResult = syncRules(absorbDir, {
        agents: ['cursor', 'claude-code'],
        absorbWarn: silentAbsorbWarn,
      });
      assert(
        absorbResult.absorbed.includes('always-on-extra')
        && absorbResult.absorbed.includes('scoped-frontend')
        && absorbResult.absorbed.includes('backend-rules')
        && absorbResult.absorbed.includes('conflict-rule')
        && absorbResult.absorbed.includes('no-desc-rule'),
        `sync should absorb orphans: ${absorbResult.absorbed.join(',')}`,
      );

      const absorbedManifest = JSON.parse(
        readFileSync(join(absorbDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
      );
      const alwaysEntry = absorbedManifest.rules.find((r) => r.name === 'always-on-extra');
      assert(alwaysEntry?.cursor?.description === 'Always-on orphan from Cursor UI', 'always-on description');
      assert(alwaysEntry?.cursor?.alwaysApply === true, 'always-on alwaysApply true');
      assert(!alwaysEntry?.cursor?.globs, 'always-on must not keep globs');

      const scopedEntry = absorbedManifest.rules.find((r) => r.name === 'scoped-frontend');
      assert(scopedEntry?.cursor?.description === 'Scoped frontend orphan', 'scoped description');
      assert(scopedEntry?.cursor?.globs === 'apps/web/**,packages/ui/**', 'scoped globs');
      assert(
        Array.isArray(scopedEntry?.claude?.paths) && scopedEntry.claude.paths.length === 2,
        'scoped claude.paths from globs',
      );
      assert(!Object.prototype.hasOwnProperty.call(scopedEntry.cursor, 'alwaysApply')
        || scopedEntry.cursor.alwaysApply !== true, 'scoped must not be alwaysApply true');

      const backendEntry = absorbedManifest.rules.find((r) => r.name === 'backend-rules');
      assert(backendEntry?.cursor?.globs === 'backend/**', 'backend globs from fixture');
      assert(
        readFileSync(join(absorbDir, '.nextstage-harness', 'rules', 'backend-rules.md'), 'utf8')
          .includes('repository pattern'),
        'absorbed canonical should contain rule body',
      );

      const conflictEntry = absorbedManifest.rules.find((r) => r.name === 'conflict-rule');
      assert(conflictEntry?.cursor?.alwaysApply === true, 'conflict prefers alwaysApply');
      assert(!conflictEntry?.cursor?.globs, 'conflict drops globs when alwaysApply true');
      assert(conflictEntry?.claude?.paths == null, 'conflict claude.paths null');

      const noDescEntry = absorbedManifest.rules.find((r) => r.name === 'no-desc-rule');
      assert(
        noDescEntry?.cursor?.description === 'Project rule: no-desc-rule',
        'missing description gets default',
      );
      assert(noDescEntry?.cursor?.alwaysApply === false, 'no-desc alwaysApply false');
      assert(
        readFileSync(join(absorbDir, '.cursor', 'rules', 'always-on-extra.mdc'), 'utf8')
          .includes('alwaysApply: true'),
        'regenerated adapter should emit alwaysApply',
      );
      assert(
        readFileSync(join(absorbDir, '.cursor', 'rules', 'always-on-extra.mdc'), 'utf8')
          .includes('Always-on orphan from Cursor UI'),
        'regenerated adapter should emit description',
      );

      // Registered rule: hand-edit orphan path must NOT reverse-overwrite canonical
      const archCanonical = join(absorbDir, '.nextstage-harness', 'rules', 'architecture-rules.md');
      const beforeArch = readFileSync(archCanonical, 'utf8');
      writeFileSync(
        join(orphanDir, 'architecture-rules.mdc'),
        `---
description: Hijack attempt
alwaysApply: true
---

# Hijacked

Should not land in canonical.
`,
        'utf8',
      );
      syncRules(absorbDir, { agents: ['cursor', 'claude-code'], absorbWarn: silentAbsorbWarn });
      assert(
        readFileSync(archCanonical, 'utf8') === beforeArch,
        'sync must not reverse-overwrite registered canonical from .mdc',
      );
      assert(
        !readFileSync(archCanonical, 'utf8').includes('Hijacked'),
        'registered canonical stays source of truth',
      );
    } finally {
      rmSync(absorbDir, { recursive: true, force: true });
    }

    // 8. add-rule creates canonical + manifest + adapters
    const addResult = runCli(
      [
        'add-rule',
        'api-conventions',
        '--description',
        'API conventions for agents',
        '--dir',
        tempDir,
      ],
      harnessRoot,
    );
    assert(addResult.status === 0, `add-rule should succeed: ${addResult.stderr}${addResult.stdout}`);

    const addedCanonical = join(tempDir, '.nextstage-harness', 'rules', 'api-conventions.md');
    assert(exists(addedCanonical), 'add-rule should create canonical file');
    assert(
      readFileSync(addedCanonical, 'utf8').includes('# Api Conventions'),
      'add-rule stub should use title-cased name',
    );

    const manifest = JSON.parse(
      readFileSync(join(tempDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
    );
    assert(
      manifest.rules.some(
        (r) => r.name === 'api-conventions' && r.cursor?.alwaysApply === false,
      ),
      'add-rule should register alwaysApply false by default',
    );
    assert(
      exists(join(tempDir, '.cursor', 'rules', 'api-conventions.mdc')),
      'add-rule should sync cursor adapter',
    );
    assert(
      exists(join(tempDir, '.claude', 'rules', 'api-conventions.md')),
      'add-rule should sync claude adapter',
    );
    assert(
      exists(join(tempDir, '.agents', 'rules', 'api-conventions.md')),
      'add-rule should sync antigravity adapter',
    );
    assert(
      readFileSync(addedCanonical, 'utf8').includes('harness-rule: body only'),
      'add-rule stub should include body-only manifest hint',
    );
    assert(
      !readFileSync(join(tempDir, '.cursor', 'rules', 'api-conventions.mdc'), 'utf8').includes(
        'harness-rule: body only',
      ),
      'cursor adapter must strip body-only hint',
    );
    assert(
      readFileSync(join(tempDir, '.cursor', 'rules', 'api-conventions.mdc'), 'utf8').includes(
        'alwaysApply: false',
      ),
      'cursor adapter should emit alwaysApply: false by default',
    );

    const alwaysOn = runCli(
      [
        'add-rule',
        'constitution-extra',
        '--description',
        'Always-on extra constitution',
        '--always-apply',
        '--dir',
        tempDir,
      ],
      harnessRoot,
    );
    assert(alwaysOn.status === 0, `add-rule --always-apply should succeed: ${alwaysOn.stderr}`);
    const manifestAlways = JSON.parse(
      readFileSync(join(tempDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
    );
    assert(
      manifestAlways.rules.some(
        (r) => r.name === 'constitution-extra' && r.cursor?.alwaysApply === true,
      ),
      'add-rule --always-apply should set alwaysApply true',
    );

    const dup = runCli(['add-rule', 'api-conventions', '--dir', tempDir], harnessRoot);
    assert(dup.status === 1, 'add-rule without --force should fail on existing rule');

    const globsResult = runCli(
      [
        'add-rule',
        'frontend-rules',
        '--globs',
        'apps/web/**,packages/ui/**',
        '--description',
        'Frontend conventions',
        '--dir',
        tempDir,
      ],
      harnessRoot,
    );
    assert(
      globsResult.status === 0,
      `add-rule with --globs should succeed: ${globsResult.stderr}${globsResult.stdout}`,
    );
    const manifestAfterGlobs = JSON.parse(
      readFileSync(join(tempDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
    );
    const frontendEntry = manifestAfterGlobs.rules.find((r) => r.name === 'frontend-rules');
    assert(frontendEntry?.cursor?.globs === 'apps/web/**,packages/ui/**', 'globs should be in manifest');
    assert(
      Array.isArray(frontendEntry?.claude?.paths) && frontendEntry.claude.paths.length === 2,
      'claude.paths should mirror globs',
    );
    assert(!frontendEntry.cursor.alwaysApply, 'globs mode should not set alwaysApply');

    const noDesc = runCli(['add-rule', 'orphan-rules', '--dir', tempDir], harnessRoot);
    assert(noDesc.status === 1, 'add-rule without --description should fail');

    const badManifestPath = join(tempDir, '.nextstage-harness', 'manifest.json');
    const badManifest = JSON.parse(readFileSync(badManifestPath, 'utf8'));
    badManifest.rules.push({
      name: 'broken-meta',
      canonical: 'rules/broken-meta.md',
      cursor: {},
      claude: { paths: null },
    });
    writeFileSync(
      join(tempDir, '.nextstage-harness', 'rules', 'broken-meta.md'),
      '# Broken\n',
      'utf8',
    );
    writeFileSync(badManifestPath, `${JSON.stringify(badManifest, null, 2)}\n`, 'utf8');
    let syncThrew = false;
    try {
      syncRules(tempDir, { absorbWarn: silentAbsorbWarn });
    } catch (err) {
      syncThrew = /cursor\.description required/.test(String(err.message));
    }
    assert(syncThrew, 'sync should reject rules missing cursor.description');
    badManifest.rules = badManifest.rules.filter((r) => r.name !== 'broken-meta');
    writeFileSync(badManifestPath, `${JSON.stringify(badManifest, null, 2)}\n`, 'utf8');
    rmSync(join(tempDir, '.nextstage-harness', 'rules', 'broken-meta.md'), { force: true });
    // restore healthy sync baseline
    syncRules(tempDir, { absorbWarn: silentAbsorbWarn });
    const dockerignoreCreateDir = join(tempDir, 'dockerignore-create');
    mkdirSync(dockerignoreCreateDir, { recursive: true });
    const createdDockerignore = syncDockerignore(dockerignoreCreateDir);
    const createdDockerignorePath = join(dockerignoreCreateDir, '.dockerignore');
    assert(createdDockerignore.written.length === 1, 'syncDockerignore should create .dockerignore when missing');
    assert(existsSync(createdDockerignorePath), 'syncDockerignore should write .dockerignore file');
    const createdDockerignoreContent = readFileSync(createdDockerignorePath, 'utf8');
    for (const entry of ['/docs/', '/.agents/', '/.cursor/', '/.claude/', '/AGENTS.md', '/CLAUDE.md']) {
      assert(createdDockerignoreContent.includes(entry), `created dockerignore should include ${entry}`);
    }

    const dockerignorePath = join(tempDir, '.dockerignore');
    writeFileSync(dockerignorePath, 'node_modules\n', 'utf8');
    const dockerignoreSync = syncDockerignore(tempDir);
    assert(dockerignoreSync.written.length === 1, 'syncDockerignore should update .dockerignore');
    const dockerignoreContent = readFileSync(dockerignorePath, 'utf8');
    assert(dockerignoreContent.startsWith('node_modules\n'), 'syncDockerignore should preserve existing entries');
    assert(dockerignoreContent.includes('/docs/'), 'dockerignore should include /docs/');
    assert(dockerignoreContent.includes('/.agents/'), 'dockerignore should include /.agents/');
    assert(dockerignoreContent.includes('/.cursor/'), 'dockerignore should include /.cursor/');
    assert(dockerignoreContent.includes('/.claude/'), 'dockerignore should include /.claude/');
    assert(dockerignoreContent.includes('/AGENTS.md'), 'dockerignore should include /AGENTS.md');
    assert(dockerignoreContent.includes('/AGENTS.local.md'), 'dockerignore should include /AGENTS.local.md');
    assert(dockerignoreContent.includes('/.worktrees/'), 'dockerignore should include /.worktrees/');
    assert(dockerignoreContent.includes('/CLAUDE.md'), 'dockerignore should include /CLAUDE.md');
    assert(dockerignoreContent.includes('/skills-lock.json'), 'dockerignore should include /skills-lock.json');
    assert(
      dockerignoreContent.includes(buildDockerignoreBlock().trim()),
      'dockerignore should contain full managed block',
    );

    const dockerignoreResync = syncDockerignore(tempDir);
    assert(dockerignoreResync.written.length === 0, 'syncDockerignore should be idempotent');

    // 10. syncGitignore patches existing .gitignore
    const gitignorePath = join(tempDir, '.gitignore');
    writeFileSync(gitignorePath, 'vendor/\n', 'utf8');
    const gitignoreSync = syncGitignore(tempDir);
    assert(gitignoreSync.written.length === 1, 'syncGitignore should update .gitignore');
    const gitignoreContent = readFileSync(gitignorePath, 'utf8');
    assert(gitignoreContent.startsWith('vendor/\n'), 'syncGitignore should preserve existing entries');
    assert(gitignoreContent.includes('/AGENTS.local.md'), 'gitignore should include /AGENTS.local.md');
    assert(gitignoreContent.includes('/.worktrees/'), 'gitignore should include /.worktrees/');
    assert(gitignoreContent.includes('/.cursor/rules/'), 'gitignore should include /.cursor/rules/');
    assert(gitignoreContent.includes('/.cursor/agents/'), 'gitignore should include /.cursor/agents/');
    for (const entry of ['/.claude/skills/', '/.claude/agents/', '/.claude/rules/', '/.claude/settings.local.json']) {
      assert(gitignoreContent.includes(entry), `gitignore should include ${entry}`);
    }
    assert(!/^\/\.claude\/$/m.test(gitignoreContent), 'gitignore must not ignore all of .claude/ (team settings.json)');
    assert(gitignoreContent.includes('/docs/qa/'), 'gitignore should include /docs/qa/ (QA evidence never versioned)');
    assert(
      gitignoreContent.includes(buildGitignoreBlock().trim()),
      'gitignore should contain full managed block',
    );

    const legacyGitignoreDir = join(tempDir, 'gitignore-legacy');
    mkdirSync(legacyGitignoreDir, { recursive: true });
    writeFileSync(
      join(legacyGitignoreDir, '.gitignore'),
      'vendor/\n\n# Nextstage-harness ignore files\n/.agents/skills/ns-*\n/.claude/\n/.worktrees/\n',
      'utf8',
    );
    syncGitignore(legacyGitignoreDir);
    const legacyMigratedGitignore = readFileSync(join(legacyGitignoreDir, '.gitignore'), 'utf8');
    assert(!/^\/\.claude\/$/m.test(legacyMigratedGitignore), 'sync should drop legacy /.claude/ entry');
    assert(legacyMigratedGitignore.includes('/.claude/skills/'), 'sync should add granular .claude entries');
    assert(legacyMigratedGitignore.includes('/.worktrees/'), 'sync should keep managed entries after legacy line');
    assert(syncGitignore(legacyGitignoreDir).written.length === 0, 'legacy migration should be idempotent');

    const gitignoreResync = syncGitignore(tempDir);
    assert(gitignoreResync.written.length === 0, 'syncGitignore should be idempotent');

    writeFileSync(
      gitignorePath,
      `vendor/\n\n${GITIGNORE_BLOCK_HEADER}\nAGENTS.local.md\n.worktrees/\n.cursor/rules/\n.cursor/agents/\n.claude/\n`,
      'utf8',
    );
    const gitignoreMigrate = syncGitignore(tempDir);
    assert(gitignoreMigrate.written.length === 1, 'syncGitignore should rewrite unprefixed managed paths');
    const migratedGitignore = readFileSync(gitignorePath, 'utf8');
    assert(migratedGitignore.includes('/.cursor/rules/'), 'migrated gitignore should root-anchor /.cursor/rules/');
    assert(
      !migratedGitignore.split('\n').includes('.cursor/rules/'),
      'migrated gitignore should drop unprefixed .cursor/rules/',
    );

    // 10b. ignore merge never duplicates, keeps existing order and widens bare .DS_Store
    const patchIgnore = (content) => patchIgnoreContent(content, '# H', ['/a/', '/b/', '**/.DS_Store']);
    for (const [label, input, expected] of [
      ['empty file', '', '# H\n/a/\n/b/\n**/.DS_Store\n'],
      ['entry before new block', 'z/\n**/.DS_Store\nc/\n', 'z/\n**/.DS_Store\nc/\n\n# H\n/a/\n/b/\n'],
      ['entry outside old block', '**/.DS_Store\n\n# H\n/a/\n/b/\n', '**/.DS_Store\n\n# H\n/a/\n/b/\n'],
      ['old block', 'z/\n\n# H\n/b/\n/a/\n\nc/\n', 'z/\n\n# H\n/b/\n/a/\n**/.DS_Store\n\nc/\n'],
      ['custom line inside block', '# H\n/a/\ncustom\n/b/\n', '# H\n/a/\n**/.DS_Store\ncustom\n/b/\n'],
      ['bare form', 'z/\n.DS_Store\nc/\n\n# H\n/a/\n/b/\n', 'z/\n**/.DS_Store\nc/\n\n# H\n/a/\n/b/\n'],
      ['bare form, other casing', '.DS_store\n\n# H\n/a/\n/b/\n', '**/.DS_Store\n\n# H\n/a/\n/b/\n'],
      ['root-anchored form', '/.DS_Store\n\n# H\n/a/\n/b/\n', '**/.DS_Store\n\n# H\n/a/\n/b/\n'],
      ['bare and canonical', '.DS_Store\n\n# H\n/a/\n/b/\n**/.DS_Store\n', '**/.DS_Store\n\n# H\n/a/\n/b/\n'],
      ['CRLF', '# H\r\n/a/\r\n/b/\r\n', '# H\r\n/a/\r\n/b/\r\n**/.DS_Store\r\n'],
      ['mixed line endings', 'z/\r\nc/\n# H\n/a/\n/b/\n', 'z/\r\nc/\n# H\n/a/\n/b/\n**/.DS_Store\r\n'],
      ['no trailing newline', '# H\r\n/a/\r\n/b/', '# H\r\n/a/\r\n/b/\r\n**/.DS_Store\r\n'],
      ['all entries, no block', '/b/\n/a/\n.DS_Store\n', '/b/\n/a/\n**/.DS_Store\n'],
    ]) {
      const patched = patchIgnore(input);
      assert(patched === expected, `ignore merge (${label}): got ${JSON.stringify(patched)}`);
      assert(patchIgnore(patched) === patched, `ignore merge (${label}) should be idempotent`);
    }

    const crlfPatched = patchIgnore('z/\r\n');
    assert(
      stripIgnoreContent(crlfPatched, '# H', ['/a/', '/b/', '**/.DS_Store']) === 'z/\r\n',
      'strip should remove the managed block from CRLF files and keep user lines',
    );

    // 11. prune-retired-skills removes old dirs only when replacement exists
    const agentsSkillsDir = join(tempDir, '.agents', 'skills');
    const oldSkillDir = join(agentsSkillsDir, 'task-generator');
    const newSkillDir = join(agentsSkillsDir, 'ns-spec-driven');
    const cursorOldSkill = join(tempDir, '.cursor', 'skills', 'task-generator');
    mkdirSync(oldSkillDir, { recursive: true });
    writeFileSync(join(oldSkillDir, 'SKILL.md'), '# old\n', 'utf8');
    mkdirSync(dirname(cursorOldSkill), { recursive: true });
    mkdirSync(cursorOldSkill, { recursive: true });
    writeFileSync(join(cursorOldSkill, 'SKILL.md'), '# old adapter\n', 'utf8');

    const blocked = assessPruneRetiredSkills(tempDir);
    assert(
      blocked.skipped.some((entry) => entry.oldName === 'task-generator'),
      'prune should skip when replacement is missing',
    );
    assert(blocked.removable.length === 0, 'prune should not remove without replacement');

    mkdirSync(newSkillDir, { recursive: true });
    writeFileSync(join(newSkillDir, 'SKILL.md'), '# new\n', 'utf8');
    writeFileSync(
      join(tempDir, 'skills-lock.json'),
      JSON.stringify({ version: 1, skills: { 'task-generator': { source: 'test' } } }, null, 2),
      'utf8',
    );

    const pruned = pruneRetiredSkills(tempDir);
    assert(pruned.removed.length >= 2, 'prune should remove canonical and adapter paths');
    assert(!existsSync(oldSkillDir), 'old canonical skill dir should be removed');
    assert(!existsSync(cursorOldSkill), 'old cursor adapter should be removed');
    assert(existsSync(newSkillDir), 'replacement skill dir should remain');

    const dryRunCli = runCli(['prune-retired-skills', '--dry-run', '--dir', tempDir], harnessRoot);
    assert(dryRunCli.status === 0, `prune-retired-skills --dry-run should pass: ${dryRunCli.stderr}${dryRunCli.stdout}`);

    // 11b. third-party skills: harness-installed copies are removed; same-name project skills stay
    const removeDir = mkdtempSync(join(tmpdir(), 'harness-remove-external-'));
    try {
      scaffoldProject(removeDir, { agents: true, docs: false });
      const removeManifestPath = join(removeDir, '.nextstage-harness', 'manifest.json');
      const removeManifest = JSON.parse(readFileSync(removeManifestPath, 'utf8'));
      removeManifest.skills = {
        preset: null,
        ns: ['ns-harness'],
        external: ['langchain-fundamentals', 'skill-creator'],
      };
      writeFileSync(removeManifestPath, `${JSON.stringify(removeManifest, null, 2)}\n`, 'utf8');
      writeFileSync(join(removeDir, 'skills-lock.json'), `${JSON.stringify({
        version: 1,
        skills: {
          vitest: { source: 'antfu/skills', sourceType: 'github' },
          'postgresql-table-design': { source: 'someone-else/fork', sourceType: 'github' },
          'ns-harness': { source: 'nextstage-brasil/agent-skills', sourceType: 'github' },
          // Project installed before the repository rename: old source must stay valid.
          'ns-coder': { source: 'nextstage-brasil/skills', sourceType: 'github' },
        },
      }, null, 2)}\n`, 'utf8');
      for (const name of ['langchain-fundamentals', 'skill-creator', 'vitest', 'postgresql-table-design']) {
        mkdirSync(join(removeDir, '.agents', 'skills', name), { recursive: true });
        writeFileSync(join(removeDir, '.agents', 'skills', name, 'SKILL.md'), '# x\n', 'utf8');
      }
      mkdirSync(join(removeDir, '.claude', 'skills', 'vitest'), { recursive: true });

      const dryRemove = pruneRemovedExternals(removeDir, { dryRun: true, agents: ['claude-code'] });
      const assessed = dryRemove.removable.map((e) => e.name).sort();
      assert(
        JSON.stringify(assessed) === JSON.stringify(['langchain-fundamentals', 'skill-creator', 'vitest']),
        `only harness-owned third-party skills are removable, got ${assessed}`,
      );
      assert(dryRemove.removed.length === 0, 'dry-run must not delete');
      assert(existsSync(join(removeDir, '.agents', 'skills', 'vitest')), 'dry-run keeps dirs');

      const removedRun = pruneRemovedExternals(removeDir, { agents: ['claude-code'] });
      assert(!existsSync(join(removeDir, '.agents', 'skills', 'vitest')), 'lock-owned third-party skill removed');
      assert(!existsSync(join(removeDir, '.claude', 'skills', 'vitest')), 'adapter removed');
      assert(!existsSync(join(removeDir, '.agents', 'skills', 'skill-creator')), 'manifest-owned third-party skill removed');
      assert(existsSync(join(removeDir, '.agents', 'skills', 'postgresql-table-design')), 'same name from other source stays');
      assert(removedRun.removable.length === 3, 'three skills removed');
      assert((readManifestSkills(removeDir)?.external ?? []).length === 0, 'manifest externals cleared');
      const lockAfter = JSON.parse(readFileSync(join(removeDir, 'skills-lock.json'), 'utf8'));
      assert(!lockAfter.skills.vitest && lockAfter.skills['ns-harness'] && lockAfter.skills['postgresql-table-design'], 'lock drops only removed entries');
      assert(lockAfter.skills['ns-coder']?.source === 'nextstage-brasil/skills', 'lock entry with the pre-rename source stays untouched');
    } finally {
      rmSync(removeDir, { recursive: true, force: true });
    }

    // 12. third-party skills are suggested, never installed; skills CLI pinned
    assert(/^skills@\d+\.\d+\.\d+$/.test(SKILLS_CLI), 'skills CLI must be pinned to an exact version');
    const plainProject = thirdPartySuggestions(['ns-harness', 'ns-coder']).map((s) => s.id);
    assert(plainProject.includes('skill-creator') && !plainProject.includes('vitest'), 'always-on stack only without agent skills');
    const agentProject = thirdPartySuggestions(['ns-harness', 'ns-graphrag']);
    assert(agentProject.some((s) => s.id === 'vitest'), 'agent skills enable agents stack suggestions');
    assert(!agentProject.some((s) => s.id === 'langchain-fundamentals' || s.id === 'postgresql-table-design'), 'suggest:false entries hidden');
    const notes = buildPostInstallNotes({ installedSkills: ['ns-harness'], thirdPartySuggestions: agentProject });
    assert(notes.includes('NOT installed') && notes.includes('vitest (antfu/skills)'), 'post-install notes list suggestions with review warning');

    const agentsDryRun = runCli(['--dry-run', '--yes', '--preset', 'agents', '--dir', tempDir], harnessRoot);
    assert(agentsDryRun.status === 0, `agents preset dry-run should pass: ${agentsDryRun.stderr}${agentsDryRun.stdout}`);
    assert(
      agentsDryRun.stdout.includes('ns-spec-driven') &&
      agentsDryRun.stdout.includes('ns-bug-report-diagnosis') &&
      agentsDryRun.stdout.includes('ns-langgraph-agents') &&
      agentsDryRun.stdout.includes('ns-agent-app-integration') &&
      agentsDryRun.stdout.includes('ns-postgres-rag') &&
      agentsDryRun.stdout.includes('ns-graphrag') &&
      !agentsDryRun.stdout.includes('langchain-build-agent') &&
      !agentsDryRun.stdout.includes('External'),
      'agents dry-run should list NextStage skills only',
    );

    const agentsAliasDryRun = runCli(['--dry-run', '--yes', '--preset', 'agents-api', '--dir', tempDir], harnessRoot);
    assert(agentsAliasDryRun.status === 0, `agents-api alias dry-run should pass: ${agentsAliasDryRun.stderr}${agentsAliasDryRun.stdout}`);
    assert(agentsAliasDryRun.stdout.includes('ns-spec-driven'), 'agents-api alias should install the unified agents preset');

    const frontendPrototypeDryRun = runCli(['--dry-run', '--yes', '--preset', 'frontend-prototype', '--dir', tempDir], harnessRoot);
    assert(frontendPrototypeDryRun.status === 0, `frontend-prototype preset dry-run should pass: ${frontendPrototypeDryRun.stderr}${frontendPrototypeDryRun.stdout}`);
    assert(
      frontendPrototypeDryRun.stdout.includes('ns-proto-creator') &&
      frontendPrototypeDryRun.stdout.includes('ns-proto-visual-guide') &&
      frontendPrototypeDryRun.stdout.includes('ns-frontend-design'),
      'frontend-prototype dry-run should list proto + design skills',
    );

    // 13. update — only installed skills, dry-run
    const updateEmptyDir = mkdtempSync(join(tmpdir(), 'harness-update-empty-'));
    try {
      const updateEmpty = runCli(['update', '--dir', updateEmptyDir], harnessRoot);
      assert(updateEmpty.status === 0, `update with no skills should succeed: ${updateEmpty.stderr}${updateEmpty.stdout}`);
      assert(
        updateEmpty.stdout.includes('No installed skills to update'),
        'update should report when nothing is installed',
      );
    } finally {
      rmSync(updateEmptyDir, { recursive: true, force: true });
    }

    const plan = listSkillsToUpdate(tempDir, ['ns-harness', 'missing-skill']);
    assert(plan.skills.length === 1 && plan.skills[0] === 'ns-harness', 'update plan should filter to installed only');
    assert(plan.notInstalled.includes('missing-skill'), 'update plan should track missing skills');

    // cursor-only scaffold must not create CLAUDE.md
    const cursorOnlyDir = mkdtempSync(join(tmpdir(), 'harness-cursor-only-'));
    try {
      scaffoldProject(cursorOnlyDir, { agents: true, docs: false, activeAgents: ['cursor'] });
      assert(!existsSync(join(cursorOnlyDir, 'CLAUDE.md')), 'cursor-only scaffold must not write CLAUDE.md');
    } finally {
      rmSync(cursorOnlyDir, { recursive: true, force: true });
    }

    // manifest.skills restores skills missing on disk and drives gitignore/untrack
    const restoreDir = mkdtempSync(join(tmpdir(), 'harness-restore-'));
    try {
      scaffoldProject(restoreDir, { agents: true, docs: false });
      writeManifestSkills(restoreDir, { preset: 'p', ns: ['ns-harness'], external: ['legacy-ext'] });
      writeManifestSkills(restoreDir, { ns: ['ns-coder'] });
      const recorded = readManifestSkills(restoreDir);
      assert(recorded.preset === 'p' && recorded.ns.length === 2, 'manifest skills should merge, keep preset');
      const restorePlan = listSkillsToUpdate(restoreDir);
      assert(
        restorePlan.skills.includes('ns-harness') && !restorePlan.skills.includes('legacy-ext'),
        'update plan should include manifest NS skills missing on disk, never externals',
      );
      writeFileSync(join(restoreDir, 'README.md'), '# App\n', 'utf8');
      assert(syncRootReadme(restoreDir).written, 'root README should get harness block');
      assert(!syncRootReadme(restoreDir).written, 'root README sync should be idempotent');
      const readmeBody = readFileSync(join(restoreDir, 'README.md'), 'utf8');
      assert(readmeBody.startsWith('# App') && readmeBody.includes('harness update') && readmeBody.includes('--help'), 'README block should keep content and list commands');
      assert(stripRootReadme(readmeBody) === '# App\n', 'strip should restore original README');
      const ignored = buildGitignoreBlock(restoreDir);
      assert(
        ignored.includes('/.agents/skills/ns-*') && ignored.includes('/.agents/skills/legacy-ext/'),
        'gitignore block should cover ns-* and manifest externals',
      );

      const gitRun = (args) => spawnSync('git', ['-c', 'user.email=t@t', '-c', 'user.name=t', ...args], { cwd: restoreDir, encoding: 'utf8' });
      gitRun(['init', '-q']);
      for (const file of ['.agents/skills/ns-x/SKILL.md', '.agents/skills/legacy-ext/SKILL.md', '.agents/skills/mine/SKILL.md', 'skills-lock.json']) {
        mkdirSync(dirname(join(restoreDir, file)), { recursive: true });
        writeFileSync(join(restoreDir, file), 'x\n', 'utf8');
      }
      gitRun(['add', '-A']);
      gitRun(['commit', '-q', '-m', 'seed']);
      const { untracked } = untrackManagedSkills(restoreDir);
      assert(
        untracked.includes('.agents/skills/ns-x') && untracked.includes('.agents/skills/legacy-ext') && untracked.includes('skills-lock.json'),
        'untrack should drop ns-*, manifest externals and skills-lock.json',
      );
      const tracked = gitRun(['ls-files']).stdout;
      assert(tracked.includes('.agents/skills/mine/SKILL.md'), 'project-authored skills stay tracked');
      assert(!tracked.includes('ns-x'), 'ns-* should leave the index');
      assert(existsSync(join(restoreDir, '.agents/skills/ns-x/SKILL.md')), 'untrack must keep files on disk');
    } finally {
      rmSync(restoreDir, { recursive: true, force: true });
    }

    // Selective update: identical source vs installed → skip
    const sourceSkill = join(tempDir, 'fake-source', 'skills', 'ns-harness');
    mkdirSync(sourceSkill, { recursive: true });
    const skillBody = readFileSync(join(tempDir, '.agents', 'skills', 'ns-harness', 'SKILL.md'), 'utf8');
    writeFileSync(join(sourceSkill, 'SKILL.md'), skillBody, 'utf8');
    const sameHash = computeSkillFolderHash(join(tempDir, '.agents', 'skills', 'ns-harness'));
    assert(
      sameHash === computeSkillFolderHash(sourceSkill),
      'content hash should match identical skill trees',
    );
    const selectiveUpToDate = await planSkillUpdates(tempDir, ['ns-harness'], {
      source: join(tempDir, 'fake-source'),
    });
    assert(selectiveUpToDate.upToDate.includes('ns-harness'), 'unchanged skill should be up to date');
    assert(selectiveUpToDate.toUpdate.length === 0, 'unchanged skill should not be queued');

    writeFileSync(join(sourceSkill, 'SKILL.md'), `${skillBody}\n# changed\n`, 'utf8');
    const selectiveChanged = await planSkillUpdates(tempDir, ['ns-harness'], {
      source: join(tempDir, 'fake-source'),
    });
    assert(selectiveChanged.toUpdate.includes('ns-harness'), 'changed skill should be queued');
    assert(selectiveChanged.upToDate.length === 0, 'changed skill should not be up to date');

    const forced = await planSkillUpdates(tempDir, ['ns-harness'], {
      force: true,
      source: join(tempDir, 'fake-source'),
    });
    assert(forced.toUpdate.includes('ns-harness'), '--force should queue all skills');

    mkdirSync(join(tempDir, '.agents', 'skills', 'langchain-build-agent'), { recursive: true });
    writeFileSync(join(tempDir, '.agents', 'skills', 'langchain-build-agent', 'SKILL.md'), '# external\n', 'utf8');
    const foreignPlan = await planSkillUpdates(tempDir, ['ns-harness', 'langchain-build-agent'], {
      source: join(tempDir, 'fake-source'),
    });
    assert(foreignPlan.upToDate.includes('langchain-build-agent'), 'skill missing from local --source must not queue marketplace update');
    assert(!foreignPlan.toUpdate.includes('langchain-build-agent'), 'foreign skill should stay out of toUpdate');

    const updateDryRun = runCli(['update', '--dry-run', '--dir', tempDir, '--source', join(tempDir, 'fake-source')], harnessRoot);
    assert(updateDryRun.status === 0, `update --dry-run should pass: ${updateDryRun.stderr}${updateDryRun.stdout}`);
    assert(
      updateDryRun.stdout.includes('ns-harness') || updateDryRun.stdout.includes('up to date') || updateDryRun.stdout.includes('Would update'),
      'update dry-run should report plan',
    );

    const updateMissing = runCli(['update', '--skill', 'missing-skill', '--dir', tempDir], harnessRoot);
    assert(updateMissing.status === 1, 'update --skill for missing skill should fail');

    mkdirSync(join(tempDir, '.claude', 'skills', 'ns-harness'), { recursive: true });
    writeFileSync(join(tempDir, '.claude', 'skills', 'ns-harness', 'SKILL.md'), '# claude\n', 'utf8');
    writeFileSync(join(tempDir, 'CLAUDE.md'), '@AGENTS.md\n', 'utf8');
    const prunedAgents = pruneExcludedAgentAdapters(tempDir, ['cursor']);
    assert(prunedAgents.removed.some((path) => path.endsWith('.claude')), 'cursor-only should remove .claude adapters');
    assert(!existsSync(join(tempDir, '.claude')), '.claude should be removed after cursor-only prune');
    assert(prunedAgents.removed.some((path) => path.endsWith('CLAUDE.md')), 'cursor-only should remove CLAUDE.md');
    assert(!existsSync(join(tempDir, 'CLAUDE.md')), 'CLAUDE.md should be removed after cursor-only prune');
    assert(prunedAgents.removed.some((path) => path.endsWith('.agents/rules')), 'cursor-only should remove .agents/rules');
    assert(!existsSync(join(tempDir, '.agents', 'rules')), '.agents/rules should be removed after cursor-only prune');

    const keepSettingsDir = join(tempDir, 'prune-keep-settings');
    mkdirSync(join(keepSettingsDir, '.claude', 'agents'), { recursive: true });
    writeFileSync(join(keepSettingsDir, '.claude', 'agents', 'coder-agent.md'), '# gen\n', 'utf8');
    writeFileSync(join(keepSettingsDir, '.claude', 'settings.json'), '{}\n', 'utf8');
    pruneExcludedAgentAdapters(keepSettingsDir, ['cursor']);
    assert(!existsSync(join(keepSettingsDir, '.claude', 'agents')), 'prune should remove generated .claude/agents');
    assert(
      existsSync(join(keepSettingsDir, '.claude', 'settings.json')),
      'prune must keep team .claude/settings.json',
    );
    assert(existsSync(join(tempDir, '.agents', 'skills')), '.agents/skills must be kept after prune');

    const missingClaudeCheck = runCli(['sync', '--check', '--dir', tempDir], harnessRoot);
    assert(missingClaudeCheck.status === 1, 'sync --check should fail when claude-code is active and CLAUDE.md is missing');
    assert(
      missingClaudeCheck.stderr.includes('CLAUDE.md') || missingClaudeCheck.stdout.includes('CLAUDE.md'),
      'sync --check should name CLAUDE.md drift',
    );

    const recreateClaude = runCli(['sync', '--dir', tempDir], harnessRoot);
    assert(recreateClaude.status === 0, `sync should recreate CLAUDE.md: ${recreateClaude.stderr}${recreateClaude.stdout}`);
    assert(existsSync(join(tempDir, 'CLAUDE.md')), 'sync should create CLAUDE.md when claude-code is active');
    const recreatedClaudeMd = readFileSync(join(tempDir, 'CLAUDE.md'), 'utf8');
    assert(recreatedClaudeMd === CLAUDE_MD_CONTENT, 'recreated CLAUDE.md must use the boot stub');
    assert(recreatedClaudeMd.includes('.claude/agents/'), 'recreated CLAUDE.md must point at .claude/agents');

    writeFileSync(join(tempDir, 'CLAUDE.md'), '# custom claude entry\n', 'utf8');
    const keepCustomClaude = runCli(['sync', '--dir', tempDir], harnessRoot);
    assert(keepCustomClaude.status === 0, `sync should pass with existing CLAUDE.md: ${keepCustomClaude.stderr}`);
    assert(
      readFileSync(join(tempDir, 'CLAUDE.md'), 'utf8') === '# custom claude entry\n',
      'sync must not overwrite an existing CLAUDE.md',
    );

    const agentsOnlyDir = mkdtempSync(join(tmpdir(), 'harness-agents-manifest-'));
    try {
      scaffoldProject(agentsOnlyDir, { agents: true, docs: false });
      writeManifestAgents(agentsOnlyDir, ['cursor']);
      const resolved = resolveAgentsConfig(agentsOnlyDir, []);
      assert(
        resolved.agents.length === 1 && resolved.agents[0] === 'cursor' && resolved.source === 'manifest',
        'resolveAgentsConfig should read manifest.agents',
      );

      const agentsSet = runCli(['agents', 'set', 'cursor', '--dir', agentsOnlyDir], harnessRoot);
      assert(agentsSet.status === 0, `agents set should pass: ${agentsSet.stderr}${agentsSet.stdout}`);
      const manifestAfterSet = JSON.parse(
        readFileSync(join(agentsOnlyDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
      );
      assert(
        JSON.stringify(manifestAfterSet.agents) === JSON.stringify(['cursor']),
        'agents set should persist cursor in manifest',
      );

      const agySet = runCli(['agents', 'set', 'agy', '--dir', agentsOnlyDir], harnessRoot);
      assert(agySet.status === 0, `agents set agy should pass: ${agySet.stderr}${agySet.stdout}`);
      const manifestAfterAgy = JSON.parse(
        readFileSync(join(agentsOnlyDir, '.nextstage-harness', 'manifest.json'), 'utf8'),
      );
      assert(
        JSON.stringify(manifestAfterAgy.agents) === JSON.stringify(['antigravity']),
        'agents set agy should normalize to antigravity in manifest',
      );

      const agentsShow = runCli(['agents', '--dir', agentsOnlyDir], harnessRoot);
      assert(agentsShow.status === 0, `agents show should pass: ${agentsShow.stderr}${agentsShow.stdout}`);
      assert(agentsShow.stdout.includes('cursor'), 'agents show should list cursor');

      mkdirSync(join(agentsOnlyDir, '.agents', 'skills', 'ns-harness'), { recursive: true });
      writeFileSync(join(agentsOnlyDir, '.agents', 'skills', 'ns-harness', 'SKILL.md'), '# stub\n', 'utf8');
      generateAgentsMd(agentsOnlyDir, { force: true });
      assert(!existsSync(join(agentsOnlyDir, 'CLAUDE.md')), 'agents-md must not write CLAUDE.md for cursor-only projects');
      pruneExcludedAgentAdapters(agentsOnlyDir, ['cursor']);
      assert(
        !existsSync(join(agentsOnlyDir, 'CLAUDE.md')),
        'cursor-only install must prune CLAUDE.md after agents-md',
      );
    } finally {
      rmSync(agentsOnlyDir, { recursive: true, force: true });
    }

    // Subagents: seed from installed skills, preserve model on re-ensure, write adapters
    const subagentsDir = mkdtempSync(join(tmpdir(), 'harness-subagents-'));
    try {
      scaffoldProject(subagentsDir, { agents: true, docs: false });
      for (const skill of ['ns-coder', 'ns-reviewer', 'ns-spec-driven', 'ns-qa-homologation']) {
        const skillDir = join(subagentsDir, AGENTS_HOME, 'skills', skill);
        mkdirSync(skillDir, { recursive: true });
        writeFileSync(join(skillDir, 'SKILL.md'), `# ${skill}\n`, 'utf8');
      }

      const firstSync = syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'] });
      assert(firstSync.seeded.includes('coder-agent'), 'should seed coder-agent');
      assert(firstSync.seeded.includes('reviewer-agent'), 'should seed reviewer-agent');
      assert(firstSync.seeded.includes('task-writer-agent'), 'should seed task-writer-agent');
      assert(firstSync.seeded.includes('qa-agent'), 'should seed qa-agent');
      const cursorQa = readFileSync(join(subagentsDir, '.cursor', 'agents', 'qa-agent.md'), 'utf8');
      assert(cursorQa.includes('name: qa-agent'), 'cursor qa-agent adapter should have name');
      assert(cursorQa.includes('readonly: false'), 'qa-agent should not be readonly');
      assert(cursorQa.includes('model: inherit'), 'qa-agent default cursor model');
      assert(
        cursorQa.includes('.agents/skills/ns-qa-homologation/SKILL.md'),
        'qa-agent adapter should point at ns-qa-homologation',
      );
      assert(
        readFileSync(join(subagentsDir, '.claude', 'agents', 'qa-agent.md'), 'utf8').includes('model: sonnet'),
        'qa-agent default claude model is sonnet',
      );
      assert(
        existsSync(join(subagentsDir, '.nextstage-harness', 'agents', 'coder-agent.md')),
        'should create canonical coder-agent.md',
      );
      assert(
        existsSync(join(subagentsDir, '.cursor', 'agents', 'coder-agent.md')),
        'should write cursor coder-agent.md',
      );
      assert(
        existsSync(join(subagentsDir, '.claude', 'agents', 'task-writer-agent.md')),
        'should write claude task-writer-agent.md',
      );

      const cursorCoder = readFileSync(join(subagentsDir, '.cursor', 'agents', 'coder-agent.md'), 'utf8');
      assert(cursorCoder.includes('name: coder-agent'), 'cursor adapter should have name');
      assert(cursorCoder.includes('readonly: false'), 'coder-agent should not be readonly');
      assert(cursorCoder.includes('model: inherit'), 'coder-agent default cursor model');
      assert(cursorCoder.includes('Obey `AGENTS.md`'), 'adapter body should require AGENTS.md');
      assert(cursorCoder.includes('.agents/skills/ns-coder/SKILL.md'), 'adapter should point at skill');

      const cursorReviewer = readFileSync(
        join(subagentsDir, '.cursor', 'agents', 'reviewer-agent.md'),
        'utf8',
      );
      assert(cursorReviewer.includes('readonly: true'), 'reviewer-agent must be readonly');
      assert(cursorReviewer.includes('model: inherit'), 'reviewer-agent default cursor model');

      const claudeTask = readFileSync(
        join(subagentsDir, '.claude', 'agents', 'task-writer-agent.md'),
        'utf8',
      );
      assert(claudeTask.includes('model: haiku'), 'task-writer default claude model is haiku');
      assert(!claudeTask.includes('readonly:'), 'claude adapter must not emit unsupported readonly field');
      assert(!claudeTask.includes('disallowedTools'), 'task-writer-agent keeps write tools in Claude');
      const claudeReviewer = readFileSync(
        join(subagentsDir, '.claude', 'agents', 'reviewer-agent.md'),
        'utf8',
      );
      assert(
        claudeReviewer.includes('disallowedTools: Edit, Write, NotebookEdit'),
        'readonly reviewer-agent must drop write tools in Claude',
      );
      assert(!claudeReviewer.includes('readonly:'), 'claude reviewer must not emit readonly field');
      assert(
        claudeTask.includes('references/task-generator.md'),
        'task-writer-agent should point at ns-spec-driven task-generator reference',
      );
      assert(
        readFileSync(join(subagentsDir, '.claude', 'agents', 'coder-agent.md'), 'utf8').includes(
          'model: sonnet',
        ),
        'coder-agent default claude model is sonnet',
      );
      assert(
        readFileSync(join(subagentsDir, '.claude', 'agents', 'reviewer-agent.md'), 'utf8').includes(
          'model: opus',
        ),
        'reviewer-agent default claude model is opus',
      );

      const manifestPath = join(subagentsDir, '.nextstage-harness', 'manifest.json');
      const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
      const coderManifest = manifest.subagents.find((entry) => entry.name === 'coder-agent');
      assert(coderManifest?.canonical === 'agents/coder-agent.md', 'manifest should reference canonical path');

      writeFileSync(
        join(subagentsDir, '.nextstage-harness', 'agents', 'task-writer-agent.md'),
        '# Custom task writer body\n\nFollow the skill exactly.\n',
        'utf8',
      );
      const resyncCustom = syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'] });
      assert(resyncCustom.ok, 'sync after canonical edit should succeed');
      assert(
        readFileSync(join(subagentsDir, '.cursor', 'agents', 'task-writer-agent.md'), 'utf8').includes(
          'Custom task writer body',
        ),
        'adapter should reflect canonical body edits',
      );

      const taskEntry = manifest.subagents.find((entry) => entry.name === 'task-writer-agent');
      taskEntry.model.claude = 'sonnet';
      taskEntry.model.cursor = 'composer-2';
      writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');

      const secondEnsure = ensureSubagents(subagentsDir, { write: true });
      const taskAfter = secondEnsure.subagents.find((entry) => entry.name === 'task-writer-agent');
      assert(taskAfter.model.claude === 'sonnet', 'ensure must preserve project claude model');
      assert(taskAfter.model.cursor === 'composer-2', 'ensure must preserve project cursor model');
      assert(secondEnsure.seeded.length === 0, 'second ensure should not re-seed');

      const secondSync = syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'] });
      assert(secondSync.ok, 'second sync should succeed');
      const updatedClaude = readFileSync(
        join(subagentsDir, '.claude', 'agents', 'task-writer-agent.md'),
        'utf8',
      );
      assert(updatedClaude.includes('model: sonnet'), 'sync should apply preserved project model');

      const checkOk = syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'], check: true });
      assert(checkOk.ok, 'sync --check equivalent should pass after sync');

      writeFileSync(
        join(subagentsDir, '.cursor', 'agents', 'task-writer-agent.md'),
        '# drift\n',
        'utf8',
      );
      const checkDrift = syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'], check: true });
      assert(!checkDrift.ok, 'drift should fail check');

      const agentsMd = generateAgentsMd(subagentsDir, { force: true });
      assert(agentsMd.written.includes('AGENTS.md'), 'agents-md should write');
      const agentsContent = readFileSync(join(subagentsDir, 'AGENTS.md'), 'utf8');
      assert(agentsContent.includes('coder-agent'), 'AGENTS.md should list coder-agent');
      assert(agentsContent.includes('Project subagents'), 'AGENTS.md should have subagents section');
      assert(
        agentsContent.includes('spawn gate') &&
        agentsContent.includes('subagent-dispatch.md') &&
        agentsContent.includes('FORBIDDEN') &&
        agentsContent.includes('except the closure review') &&
        agentsContent.includes('current session'),
        'AGENTS.md subagents section should cite spawn gate, forbid inherit stand-in',
      );

      assert(agentsContent.includes('`qa-agent`'), 'AGENTS.md should list qa-agent when skill installed');
      assert(agentsContent.includes('Priority scan **0 → 5**'), 'AGENTS.md scan starts at 0 when ns-qa-homologation installed');
      assert(
        agentsContent.includes('| 0 |') &&
        agentsContent.includes('homologation keyword') &&
        agentsContent.includes('Exception: homologation keyword + issue URL'),
        'AGENTS.md should route homologation keyword + URL when ns-qa-homologation installed',
      );

      assert(
        buildSubagentBody({ name: 'coder-agent', skill: 'ns-coder' }).includes('AGENTS.md'),
        'buildSubagentBody should mention AGENTS.md',
      );
      assert(
        agentsContent.includes('`PAUSED: <reason> <path>`') && agentsContent.includes("human's literal reply"),
        'AGENTS.md QA note must tell the parent session how to relay qa-agent pauses',
      );

      // qa-agent bridge mode: pause relay steps in the body; older unedited body upgraded, edited body kept
      const qaCanonical = join(subagentsDir, '.nextstage-harness', 'agents', 'qa-agent.md');
      const qaEntry = { name: 'qa-agent', skill: 'ns-qa-homologation' };
      const qaBody = readFileSync(qaCanonical, 'utf8');
      assert(
        qaBody.includes('PAUSED: <reason> <path>') && qaBody.includes('Never answer for the human'),
        'qa-agent canonical body must carry the bridge-mode pause rules',
      );
      assert(
        !buildSubagentBody({ name: 'coder-agent', skill: 'ns-coder' }).includes('PAUSED'),
        'bridge-mode steps belong to qa-agent only',
      );
      assert(
        !buildSubagentBody({ name: 'qa-agent', skill: 'ns-coder' }).includes('PAUSED'),
        'a qa-agent remapped to another skill gets no QA bridge steps',
      );
      writeFileSync(qaCanonical, buildSubagentBody(qaEntry, { legacy: true }), 'utf8');
      syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'] });
      assert(readFileSync(qaCanonical, 'utf8') === qaBody, 'unedited older qa-agent body must be upgraded on sync');
      assert(
        readFileSync(join(subagentsDir, '.claude', 'agents', 'qa-agent.md'), 'utf8').includes('PAUSED: <reason> <path>'),
        'qa-agent adapter must carry the upgraded body',
      );
      const editedQa = `${buildSubagentBody(qaEntry, { legacy: true })}4. Team rule: ask in Slack.\n`;
      writeFileSync(qaCanonical, editedQa, 'utf8');
      syncSubagents(subagentsDir, { agents: ['cursor', 'claude-code'] });
      assert(readFileSync(qaCanonical, 'utf8') === editedQa, 'hand-edited qa-agent body must be kept');
    } finally {
      rmSync(subagentsDir, { recursive: true, force: true });
    }

    // Without ns-qa-homologation: no qa-agent, no homologation routing in AGENTS.md
    const noQaDir = mkdtempSync(join(tmpdir(), 'harness-noqa-'));
    try {
      scaffoldProject(noQaDir, { agents: true, docs: false });
      for (const skill of ['ns-coder', 'ns-reviewer', 'ns-execution-gitlab-issue']) {
        const skillDir = join(noQaDir, AGENTS_HOME, 'skills', skill);
        mkdirSync(skillDir, { recursive: true });
        writeFileSync(join(skillDir, 'SKILL.md'), `# ${skill}\n`, 'utf8');
      }
      const noQaSync = syncSubagents(noQaDir, { agents: ['cursor', 'claude-code'] });
      assert(!noQaSync.seeded.includes('qa-agent'), 'qa-agent must not seed without ns-qa-homologation');
      generateAgentsMd(noQaDir, { force: true });
      const noQaContent = readFileSync(join(noQaDir, 'AGENTS.md'), 'utf8');
      assert(
        !noQaContent.includes('qa-agent') &&
        !noQaContent.includes('| 0 |') &&
        !noQaContent.includes('Exception: homologation keyword') &&
        !/homologation keyword|homologar|acceptance QA/i.test(noQaContent) &&
        noQaContent.includes('Priority scan **1 → 5**'),
        'AGENTS.md must not mention homologation/QA routing without ns-qa-homologation',
      );
    } finally {
      rmSync(noQaDir, { recursive: true, force: true });
    }

    // Existing project adds ns-qa-homologation: AGENTS.md kept, routing gap warned, refresh needs --force
    // review gate: AGENTS.md section + Claude Code Stop hook
    const reviewDir = mkdtempSync(join(tmpdir(), 'harness-review-gate-'));
    try {
      const receiptScript = join(reviewDir, AGENTS_HOME, 'skills', 'ns-reviewer', 'scripts', 'review_receipt.py');
      const settingsPath = join(reviewDir, '.claude', 'settings.json');
      const readSettings = () => JSON.parse(readFileSync(settingsPath, 'utf8'));
      const withClaude = { agents: ['claude-code'] };

      assert(syncClaudeHooks(reviewDir, withClaude).written.length === 0, 'no hook without ns-reviewer');
      mkdirSync(dirname(receiptScript), { recursive: true });
      copyFileSync(join(harnessRoot, '..', '..', 'skills', 'ns-reviewer', 'scripts', 'review_receipt.py'), receiptScript);
      writeFileSync(join(reviewDir, AGENTS_HOME, 'skills', 'ns-reviewer', 'SKILL.md'), '---\nname: ns-reviewer\n---\n', 'utf8');
      assert(syncClaudeHooks(reviewDir, { agents: ['cursor'] }).written.length === 0, 'no hook for cursor-only projects');

      mkdirSync(join(reviewDir, '.claude'));
      const teamSettings = {
        permissions: { allow: ['Bash(ls:*)'] },
        hooks: { Stop: [{ hooks: [{ type: 'command', command: 'echo team' }] }] },
      };
      writeFileSync(settingsPath, JSON.stringify(teamSettings), 'utf8');
      assert(syncClaudeHooks(reviewDir, { ...withClaude, check: true }).drifts.length === 1, 'check reports missing hook');
      syncClaudeHooks(reviewDir, withClaude);
      const merged = readSettings();
      assert(merged.permissions.allow[0] === 'Bash(ls:*)', 'hook merge keeps team permissions');
      assert(merged.hooks.Stop[0].hooks[0].command === 'echo team', 'hook merge keeps team hooks');
      assert(merged.hooks.Stop[1].hooks[0].command === REVIEW_HOOK_COMMAND, 'hook merge adds the review hook');
      assert(syncClaudeHooks(reviewDir, withClaude).written.length === 0, 'hook sync is idempotent');

      const runHook = (message, projectDir = reviewDir, command = REVIEW_HOOK_COMMAND) => spawnSync('sh', ['-c', command], {
        input: JSON.stringify({ last_assistant_message: message, cwd: reviewDir }),
        env: { ...process.env, CLAUDE_PROJECT_DIR: projectDir },
        encoding: 'utf8',
      });
      assert(JSON.parse(runHook('Code Review: Approved').stdout).decision === 'block', 'hook blocks an unbacked verdict');
      assert(runHook('Done.').stdout === '', 'hook ignores other messages');
      assert(runHook('Code Review: Approved', tmpdir()).status === 0, 'hook must not block when the skill is not installed');

      const judgeScripts = join(reviewDir, AGENTS_HOME, 'skills', 'ns-judge', 'scripts');
      mkdirSync(judgeScripts, { recursive: true });
      for (const file of ['judge_receipt.py', 'review_gate.py', 'prove_ac.py']) {
        copyFileSync(join(harnessRoot, '..', '..', 'skills', 'ns-judge', 'scripts', file), join(judgeScripts, file));
      }
      syncClaudeHooks(reviewDir, withClaude);
      const gateCommands = readSettings().hooks.Stop.flatMap((group) => group.hooks.map((hook) => hook.command));
      assert(
        JSON.stringify(gateCommands) === JSON.stringify(['echo team', REVIEW_HOOK_COMMAND, JUDGE_HOOK_COMMAND]),
        'installing ns-judge adds its hook next to the review hook, once',
      );
      const judged = runHook('Delivery Review: Approved', reviewDir, JUDGE_HOOK_COMMAND);
      assert(JSON.parse(judged.stdout).decision === 'block', 'judge hook blocks an unbacked delivery verdict');
      rmSync(judgeScripts, { recursive: true });
      syncClaudeHooks(reviewDir, withClaude);
      assert(!JSON.stringify(readSettings()).includes('judge_receipt.py'), 'removing ns-judge removes its hook');

      syncClaudeHooks(reviewDir, { agents: ['cursor'] });
      assert(JSON.stringify(readSettings()) === JSON.stringify(teamSettings), 'excluding claude-code restores team settings');

      writeFileSync(settingsPath, '{ // comment\n}', 'utf8');
      const unreadable = syncClaudeHooks(reviewDir, withClaude);
      assert(unreadable.warning && readFileSync(settingsPath, 'utf8') === '{ // comment\n}', 'unparseable settings are left alone');

      rmSync(settingsPath);
      syncClaudeHooks(reviewDir, withClaude);
      runUninstall(reviewDir);
      assert(!existsSync(settingsPath), 'uninstall removes a settings file that held only the review hook');

      mkdirSync(dirname(receiptScript), { recursive: true });
      writeFileSync(join(reviewDir, AGENTS_HOME, 'skills', 'ns-reviewer', 'SKILL.md'), '---\nname: ns-reviewer\n---\n', 'utf8');
      writeFileSync(join(reviewDir, 'AGENTS.md'), '# Old agents\n', 'utf8');
      assert(agentsMdWarnings(reviewDir)[0].includes(REVIEW_GATE_HEADING), 'old AGENTS.md without review gate should warn');
      generateAgentsMd(reviewDir, { force: true, agents: ['cursor'] });
      const reviewAgentsMd = readFileSync(join(reviewDir, 'AGENTS.md'), 'utf8');
      const reviewSection = (md) => md.slice(md.indexOf(REVIEW_GATE_HEADING), md.indexOf('## Workflows'));
      const agentsMdTemplate = readFileSync(
        join(harnessRoot, '..', '..', 'skills', 'ns-harness', 'references', 'agents-md', 'template.md'),
        'utf8',
      );
      assert(reviewAgentsMd.includes(REVIEW_GATE_HEADING), 'AGENTS.md carries the review gate');
      assert(
        reviewSection(reviewAgentsMd) === reviewSection(agentsMdTemplate),
        'review gate text must match between generateAgentsMd.js and agents-md/template.md',
      );
    } finally {
      rmSync(reviewDir, { recursive: true, force: true });
    }

    const qaRoutingDir = mkdtempSync(join(tmpdir(), 'harness-qa-routing-'));
    try {
      const qaSkillDir = join(qaRoutingDir, AGENTS_HOME, 'skills', 'ns-qa-homologation');
      assert(agentsMdWarnings(qaRoutingDir).length === 0, 'no routing warning without ns-qa-homologation');
      mkdirSync(qaSkillDir, { recursive: true });
      writeFileSync(join(qaSkillDir, 'SKILL.md'), '# stub\n', 'utf8');
      assert(agentsMdWarnings(qaRoutingDir).length === 0, 'no routing warning before AGENTS.md exists (init writes it)');
      writeFileSync(join(qaRoutingDir, 'AGENTS.md'), '# Old agents\n\nGitLab `ISSUE_URL` → `ns-execution-gitlab-issue`.\n', 'utf8');
      const [gap] = agentsMdWarnings(qaRoutingDir);
      assert(
        gap?.includes('ns-qa-homologation') && gap.includes(AGENTS_MD_REFRESH_COMMAND),
        'old AGENTS.md without QA routing must warn with the --force refresh command',
      );
      assert(
        generateAgentsMd(qaRoutingDir, { force: false, agents: ['cursor'] }).skipped,
        'agents-md without --force keeps the existing AGENTS.md',
      );
      generateAgentsMd(qaRoutingDir, { force: true, agents: ['cursor'] });
      const refreshed = readFileSync(join(qaRoutingDir, 'AGENTS.md'), 'utf8');
      assert(agentsMdWarnings(qaRoutingDir).length === 0, 'regenerated AGENTS.md carries the QA routing');
      assert(
        refreshed.includes(`Refresh this file: \`${AGENTS_MD_REFRESH_COMMAND}\``),
        'AGENTS.md refresh line must include --force (plain agents-md never overwrites)',
      );
    } finally {
      rmSync(qaRoutingDir, { recursive: true, force: true });
    }

    assert(
      skillInstallWarnings(['ns-coder', 'ns-qa-homologation']).some((line) => line.includes('Python 3.9+'))
      && skillInstallWarnings(['ns-coder']).length === 0,
      'Python requirement belongs to ns-qa-homologation, not to a preset',
    );
    const qaSkillDry = runCli(['--dry-run', '--yes', '--skill', 'ns-qa-homologation'], harnessRoot);
    assert(qaSkillDry.status === 0, `--skill ns-qa-homologation dry run should pass: ${qaSkillDry.stderr}`);
    assert(
      qaSkillDry.stdout.includes('Python 3.9+'),
      '--skill ns-qa-homologation must warn about Python 3.9+ (not only --preset qa)',
    );
    const qaPresetDry = runCli(['--dry-run', '--yes', '--preset', 'qa'], harnessRoot);
    assert(
      qaPresetDry.stdout.split('Python 3.9+').length === 2,
      '--preset qa must warn about Python 3.9+ exactly once',
    );

    const qaPreset = getPreset('qa').skills;
    assert(
      ['ns-qa-homologation', 'ns-gitlab-board-sync'].every((skill) => qaPreset.includes(skill))
      && !['ns-spec-driven', 'ns-coder', 'ns-execution-gitlab-issue'].some((skill) => qaPreset.includes(skill)),
      'preset qa must homologate without installing the development cycle',
    );
    assert(
      ['gitlab', 'qa'].every((id) => getPreset(id).skills.every((skill) => getPreset('full').skills.includes(skill))),
      'preset full must contain gitlab and qa',
    );
    const qaOnlyDir = mkdtempSync(join(tmpdir(), 'harness-qa-only-'));
    try {
      for (const skill of qaPreset) {
        mkdirSync(join(qaOnlyDir, '.agents', 'skills', skill), { recursive: true });
        writeFileSync(join(qaOnlyDir, '.agents', 'skills', skill, 'SKILL.md'), `---\nname: ${skill}\n---\n`, 'utf8');
      }
      generateAgentsMd(qaOnlyDir, { force: true });
      const qaOnlyMd = readFileSync(join(qaOnlyDir, 'AGENTS.md'), 'utf8');
      for (const entry of ['`/ns-spec-driven`', '`/ns-coder`', '→ `ns-execution-gitlab-issue`']) {
        assert(qaOnlyMd.includes(`${entry} _(not installed)_`), `QA-only AGENTS.md must mark ${entry} as not installed`);
      }
    } finally {
      rmSync(qaOnlyDir, { recursive: true, force: true });
    }

    const listOut = runCli(['list'], harnessRoot);
    assert(listOut.status === 0, `list should pass: ${listOut.stderr}${listOut.stdout}`);
    for (const command of ['--preset <name> --yes', '--skill <name> --no-scaffold', 'list --skills', '--help']) {
      assert(listOut.stdout.includes(command), `list should show command: ${command}`);
    }
    assert(
      listOut.stdout.split('ns-coder').length === 2,
      'list must show a skill only in the preset that adds it (not again in presets that extend it)',
    );
    assert(
      Math.max(...listOut.stdout.split('\n').map((line) => line.length)) <= 80 && !listOut.stdout.includes('\u001b'),
      'piped list must fit 80 columns, without color codes',
    );
    for (const preset of presetSummaries()) {
      const shown = new Set([...alwaysInstallSkills(), ...preset.adds, ...preset.parents.flatMap((id) => getPreset(id).skills)]);
      assert(
        shown.size === preset.skills.length && preset.skills.every((skill) => shown.has(skill)),
        `list ${preset.name}: parents + added skills must equal what the preset installs`,
      );
    }
    const listSkillsOut = runCli(['list', '--skills'], harnessRoot);
    assert(listSkillsOut.status === 0, `list --skills should pass: ${listSkillsOut.stderr}`);
    assert(
      allSkillNames().every((skill) => listSkillsOut.stdout.includes(`  ${skill} `)),
      'list --skills must show every catalog skill',
    );
    assert(/ns-qa-homologation +qa, full/.test(listSkillsOut.stdout), 'list --skills must name the presets of a skill');

    // 14. uninstall removes harness install, keeps docs/
    mkdirSync(join(tempDir, 'docs', 'context'), { recursive: true });
    writeFileSync(join(tempDir, 'docs', 'context', 'keep-me.md'), '# keep\n', 'utf8');
    writeFileSync(join(tempDir, 'user-rule.md'), '# mine\n', 'utf8');
    mkdirSync(join(tempDir, '.cursor', 'rules'), { recursive: true });
    writeFileSync(join(tempDir, '.cursor', 'rules', 'user-rule.mdc'), '# not harness\n', 'utf8');

    const uninstallDry = runCli(['uninstall', '--dry-run', '--dir', tempDir], harnessRoot);
    assert(uninstallDry.status === 0, `uninstall --dry-run should pass: ${uninstallDry.stderr}${uninstallDry.stdout}`);
    assert(uninstallDry.stdout.includes('Dry run'), 'uninstall dry-run should say dry run');
    assert(existsSync(join(tempDir, '.nextstage-harness')), 'dry-run must not delete harness root');

    const assessed = assessUninstall(tempDir);
    assert(assessed.found, 'assessUninstall should find harness install');
    assert(
      assessed.removable.some((path) => path.endsWith('.nextstage-harness')),
      'assess should include harness root',
    );

    const strippedDocker = stripIgnoreContent(
      readFileSync(dockerignorePath, 'utf8'),
      DOCKERIGNORE_BLOCK_HEADER,
      DOCKERIGNORE_ENTRIES,
    );
    assert(strippedDocker.includes('node_modules'), 'strip dockerignore should keep user entries');
    assert(!strippedDocker.includes(DOCKERIGNORE_BLOCK_HEADER), 'strip dockerignore should drop header');

    const strippedGit = stripIgnoreContent(
      readFileSync(gitignorePath, 'utf8'),
      GITIGNORE_BLOCK_HEADER,
      GITIGNORE_ENTRIES,
    );
    assert(strippedGit.includes('vendor/'), 'strip gitignore should keep user entries');
    assert(!strippedGit.includes(GITIGNORE_BLOCK_HEADER), 'strip gitignore should drop header');

    const uninstalled = runUninstall(tempDir, { dryRun: false });
    assert(uninstalled.removed.length > 0, 'uninstall should remove paths');
    assert(!existsSync(join(tempDir, '.nextstage-harness')), 'uninstall should remove harness root');
    assert(!existsSync(join(tempDir, '.agents', 'skills')), 'uninstall should remove skills');
    assert(!existsSync(join(tempDir, 'AGENTS.md')), 'uninstall should remove AGENTS.md');
    assert(!existsSync(join(tempDir, 'CLAUDE.md')), 'uninstall should remove CLAUDE.md');
    assert(!existsSync(join(tempDir, 'skills-lock.json')), 'uninstall should remove skills-lock.json');
    assert(existsSync(join(tempDir, 'docs', 'context', 'keep-me.md')), 'uninstall must keep docs/');
    assert(
      existsSync(join(tempDir, '.cursor', 'rules', 'user-rule.mdc')),
      'uninstall must keep non-harness rule adapters',
    );
    assert(
      !readFileSync(dockerignorePath, 'utf8').includes(DOCKERIGNORE_BLOCK_HEADER),
      'uninstall should strip dockerignore block',
    );
    assert(
      readFileSync(dockerignorePath, 'utf8').includes('node_modules'),
      'uninstall should preserve user dockerignore entries',
    );

    const keepMdDir = mkdtempSync(join(tmpdir(), 'harness-uninstall-keep-'));
    try {
      scaffoldProject(keepMdDir, { agents: true, docs: false });
      writeFileSync(join(keepMdDir, 'AGENTS.md'), '# keep\n', 'utf8');
      writeFileSync(join(keepMdDir, 'CLAUDE.md'), '@AGENTS.md\n', 'utf8');
      const keepResult = runUninstall(keepMdDir, { keepAgentsMd: true });
      assert(existsSync(join(keepMdDir, 'AGENTS.md')), '--keep-agents-md should keep AGENTS.md');
      assert(existsSync(join(keepMdDir, 'CLAUDE.md')), '--keep-agents-md should keep CLAUDE.md');
      assert(!existsSync(join(keepMdDir, '.nextstage-harness')), 'keep-agents-md still removes harness root');
      assert(keepResult.removed.length > 0, 'keep-agents-md uninstall should still remove harness files');
    } finally {
      rmSync(keepMdDir, { recursive: true, force: true });
    }

    const emptyUninstall = runCli(['uninstall', '--yes', '--dir', tempDir], harnessRoot);
    assert(emptyUninstall.status === 0, `second uninstall should succeed: ${emptyUninstall.stderr}${emptyUninstall.stdout}`);
    assert(
      emptyUninstall.stdout.includes('Nothing to uninstall')
      || emptyUninstall.stdout.includes('no harness install'),
      'second uninstall should report nothing left',
    );

    console.log('OK: harness sync smoke tests passed');
  })();
} catch (error) {
  console.error('FAIL: harness sync smoke');
  console.error(error instanceof Error ? (error.stack || error.message) : String(error));
  process.exit(1);
} finally {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true });
  }
}

function exists(path) {
  return existsSync(path);
}
