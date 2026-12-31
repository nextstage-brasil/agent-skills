import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { AGENTS_SKILLS_DIR } from './agentsLayout.js';

const SETTINGS_REL = join('.claude', 'settings.json');
const SKILLS_REL = AGENTS_SKILLS_DIR.split('\\').join('/');

/** Stop hooks: each blocks an `Approved` verdict without a valid receipt from its skill. */
const GATE_SCRIPTS = [
  `${SKILLS_REL}/ns-reviewer/scripts/review_receipt.py`,
  `${SKILLS_REL}/ns-judge/scripts/judge_receipt.py`,
];

/**
 * Skills are gitignored while settings.json is shared, and Python exits 2 (= block) on a
 * missing file, so the command must succeed when the script is not installed yet.
 */
function hookCommand(script) {
  return `f="$CLAUDE_PROJECT_DIR/${script}"; [ ! -f "$f" ] || python3 "$f" hook`;
}

export const [REVIEW_HOOK_COMMAND, JUDGE_HOOK_COMMAND] = GATE_SCRIPTS.map(hookCommand);

function isGateHook(hook) {
  return typeof hook?.command === 'string' && GATE_SCRIPTS.some((script) => hook.command.includes(script));
}

function withoutGateHooks(settings) {
  const groups = settings.hooks?.Stop;
  if (!Array.isArray(groups) || !groups.some((group) => group.hooks?.some(isGateHook))) return settings;

  const { Stop: _stop, ...otherEvents } = settings.hooks;
  const kept = groups
    .map((group) => (group.hooks?.some(isGateHook)
      ? { ...group, hooks: group.hooks.filter((hook) => !isGateHook(hook)) }
      : group))
    .filter((group) => group.hooks?.length !== 0);
  const hooks = kept.length > 0 ? { ...otherEvents, Stop: kept } : otherEvents;
  if (Object.keys(hooks).length > 0) return { ...settings, hooks };

  const { hooks: _hooks, ...rest } = settings;
  return rest;
}

function installedCommands(settings) {
  return (settings.hooks?.Stop ?? [])
    .flatMap((group) => group.hooks ?? [])
    .filter(isGateHook)
    .map((hook) => hook.command);
}

/** Settings holding exactly the given gate commands; same object when already right. */
function withGateHooks(settings, commands) {
  if (installedCommands(settings).join('\n') === commands.join('\n')) return settings;
  const clean = withoutGateHooks(settings);
  if (commands.length === 0) return clean;
  const entry = { hooks: commands.map((command) => ({ type: 'command', command })) };
  return { ...clean, hooks: { ...clean.hooks, Stop: [...(clean.hooks?.Stop ?? []), entry] } };
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** Settings the harness can merge into; null when the file is not in a shape it understands. */
function readSettings(path) {
  if (!existsSync(path)) return {};
  try {
    const settings = JSON.parse(readFileSync(path, 'utf8'));
    const mergeable = isPlainObject(settings)
      && (settings.hooks === undefined || isPlainObject(settings.hooks))
      && (settings.hooks?.Stop === undefined || Array.isArray(settings.hooks.Stop));
    return mergeable ? settings : null;
  } catch {
    return null;
  }
}

/**
 * Pending change to the team-owned `.claude/settings.json`, or null when it is already right.
 * `next: null` = the file held only harness hooks and must be deleted.
 */
function planSettings(projectRoot, transform) {
  const path = join(projectRoot, SETTINGS_REL);
  const settings = readSettings(path);
  if (settings === null) return { path, unreadable: true };
  const next = transform(settings);
  if (next === settings) return null;
  return { path, next: Object.keys(next).length > 0 ? `${JSON.stringify(next, null, 2)}\n` : null };
}

export function planGateHooksRemoval(projectRoot) {
  const plan = planSettings(projectRoot, withoutGateHooks);
  return plan?.unreadable ? null : plan;
}

export function applySettingsPlan({ path, next }) {
  if (next === null) {
    unlinkSync(path);
    return;
  }
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, next, 'utf8');
}

/**
 * Keep the gate Stop hooks in `.claude/settings.json` in step with the install: each present when
 * `claude-code` is active and its skill is installed, absent otherwise. Other settings are preserved.
 */
export function syncClaudeHooks(projectRoot, options = {}) {
  const { agents = [], check = false } = options;
  const commands = agents.includes('claude-code')
    ? GATE_SCRIPTS.filter((script) => existsSync(join(projectRoot, script))).map(hookCommand)
    : [];
  const plan = planSettings(projectRoot, (settings) => withGateHooks(settings, commands));

  if (!plan) return { written: [], drifts: [], warning: null };
  if (plan.unreadable) {
    const warning = commands.length > 0
      ? `${SETTINGS_REL} is not mergeable JSON: gate hooks not installed. Fix the file and run harness sync.`
      : null;
    return { written: [], drifts: [], warning };
  }
  if (check) return { written: [], drifts: [plan.path], warning: null };
  applySettingsPlan(plan);
  return { written: [plan.path], drifts: [], warning: null };
}
