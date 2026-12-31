import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { AGENTS_SKILLS_DIR } from './agentsLayout.js';

const SETTINGS_REL = join('.claude', 'settings.json');
const RECEIPT_SCRIPT = `${AGENTS_SKILLS_DIR.split('\\').join('/')}/ns-reviewer/scripts/review_receipt.py`;

/**
 * Stop hook: blocks `Code Review: Approved` without a valid review receipt.
 * Skills are gitignored while settings.json is shared, and Python exits 2 (= block) on a
 * missing file, so the command must succeed when the script is not installed yet.
 */
export const REVIEW_HOOK_COMMAND = `f="$CLAUDE_PROJECT_DIR/${RECEIPT_SCRIPT}"; [ ! -f "$f" ] || python3 "$f" hook`;

function isReviewHook(hook) {
  return typeof hook?.command === 'string' && hook.command.includes(RECEIPT_SCRIPT);
}

function withoutReviewHook(settings) {
  const groups = settings.hooks?.Stop;
  if (!Array.isArray(groups) || !groups.some((group) => group.hooks?.some(isReviewHook))) return settings;

  const { Stop: _stop, ...otherEvents } = settings.hooks;
  const kept = groups
    .map((group) => (group.hooks?.some(isReviewHook)
      ? { ...group, hooks: group.hooks.filter((hook) => !isReviewHook(hook)) }
      : group))
    .filter((group) => group.hooks?.length !== 0);
  const hooks = kept.length > 0 ? { ...otherEvents, Stop: kept } : otherEvents;
  if (Object.keys(hooks).length > 0) return { ...settings, hooks };

  const { hooks: _hooks, ...rest } = settings;
  return rest;
}

function hasCurrentHook(settings) {
  const groups = settings.hooks?.Stop;
  const found = Array.isArray(groups) ? groups.flatMap((group) => group.hooks ?? []).filter(isReviewHook) : [];
  return found.length === 1 && found[0].command === REVIEW_HOOK_COMMAND;
}

function withReviewHook(settings) {
  if (hasCurrentHook(settings)) return settings;
  const clean = withoutReviewHook(settings);
  const entry = { hooks: [{ type: 'command', command: REVIEW_HOOK_COMMAND }] };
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
 * `next: null` = the file held only the harness hook and must be deleted.
 */
function planSettings(projectRoot, transform) {
  const path = join(projectRoot, SETTINGS_REL);
  const settings = readSettings(path);
  if (settings === null) return { path, unreadable: true };
  const next = transform(settings);
  if (next === settings) return null;
  return { path, next: Object.keys(next).length > 0 ? `${JSON.stringify(next, null, 2)}\n` : null };
}

export function planReviewHookRemoval(projectRoot) {
  const plan = planSettings(projectRoot, withoutReviewHook);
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
 * Keep the review Stop hook in `.claude/settings.json` in step with the install: present when
 * `claude-code` is active and ns-reviewer is installed, absent otherwise. Other settings are preserved.
 */
export function syncClaudeHooks(projectRoot, options = {}) {
  const { agents = [], check = false } = options;
  const wanted = agents.includes('claude-code') && existsSync(join(projectRoot, RECEIPT_SCRIPT));
  const plan = planSettings(projectRoot, wanted ? withReviewHook : withoutReviewHook);

  if (!plan) return { written: [], drifts: [], warning: null };
  if (plan.unreadable) {
    const warning = wanted
      ? `${SETTINGS_REL} is not mergeable JSON: review hook not installed. Fix the file and run harness sync.`
      : null;
    return { written: [], drifts: [], warning };
  }
  if (check) return { written: [], drifts: [plan.path], warning: null };
  applySettingsPlan(plan);
  return { written: [plan.path], drifts: [], warning: null };
}
