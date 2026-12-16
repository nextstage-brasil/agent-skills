import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { allSkillNames, alwaysInstallSkills, getPreset } from './catalog.js';
import { listPresetAliases, loadPresetFile, resolveRepoRoot } from './presets.js';

const CLI = 'npx @nextstage-brasil/harness';
const SKILL_PATHS = join(dirname(fileURLToPath(import.meta.url)), '..', 'templates', 'skill-paths.json');
const MAX_WIDTH = 100;
const MIN_WIDTH = 40;
const INDENT = '    ';

/** Wrap `items` joined by `separator` to `width` columns; an item is never split. */
export function wrapItems(items, { width, indent = '', separator = ' ' }) {
  const lines = [];
  let line = '';
  for (const [index, item] of items.entries()) {
    const piece = index < items.length - 1 ? `${item}${separator.trimEnd()}` : item;
    const next = line ? `${line} ${piece}` : piece;
    if (line && indent.length + next.length > width) {
      lines.push(indent + line);
      line = piece;
    } else {
      line = next;
    }
  }
  if (line) lines.push(indent + line);
  return lines;
}

/**
 * One entry per preset file: aliases, parents and the skills it installs beyond its parents
 * (dependencies included), so no list repeats what another preset already shows.
 */
export function presetSummaries() {
  const repoRoot = resolveRepoRoot();
  const byFile = new Map();
  for (const { id, name, description, filePath } of listPresetAliases(repoRoot)) {
    const entry = byFile.get(filePath) ?? { name, description, filePath, aliases: [] };
    if (id !== name) entry.aliases.push(id);
    byFile.set(filePath, entry);
  }

  return [...byFile.values()].map(({ name, description, filePath, aliases }) => {
    const parents = [loadPresetFile(repoRoot, filePath).extends ?? []].flat();
    const inherited = new Set([...alwaysInstallSkills(), ...parents.flatMap((parent) => getPreset(parent).skills)]);
    const { skills } = getPreset(name);
    return { name, description, aliases, parents, skills, adds: skills.filter((skill) => !inherited.has(skill)) };
  });
}

/** Every catalog skill with its domain folder (null = skills/ root) and the presets that install it. */
export function skillSummaries(presets = presetSummaries()) {
  const paths = JSON.parse(readFileSync(SKILL_PATHS, 'utf8'));
  return allSkillNames().map((id) => {
    const folders = (paths[id] ?? `skills/${id}`).split('/');
    return {
      id,
      domain: folders.length > 2 ? folders[1] : null,
      presets: presets.filter((preset) => preset.skills.includes(id)).map((preset) => preset.name),
    };
  });
}

function styles(enabled) {
  const paint = (code) => (value) => (enabled ? `\u001b[${code}m${value}\u001b[0m` : value);
  return { bold: paint('1'), dim: paint('2'), name: paint('1;36') };
}

function presetLines(presets, style, width) {
  const lines = [style.bold('Presets'), ''];
  for (const { name, description, aliases, parents, skills, adds } of presets) {
    const alias = aliases.length > 0 ? `  (alias: ${aliases.join(', ')})` : '';
    lines.push(`  ${style.name(name)}  ${skills.length} skills${style.dim(alias)}`);
    lines.push(...wrapItems(description.split(' '), { width, indent: INDENT }));
    const items = [...parents.map((parent) => `[${parent}]`), ...adds];
    lines.push(...wrapItems(items, { width, indent: INDENT, separator: ' +' }).map(style.dim), '');
  }
  lines.push(...wrapItems(
    `[name] = everything in that preset. ${alwaysInstallSkills().join(', ')} is always installed.`.split(' '),
    { width, indent: '  ' },
  ).map(style.dim), '');
  return lines;
}

function skillLines(skills, title, style, width) {
  const always = new Set(alwaysInstallSkills());
  const column = Math.max(0, ...skills.map(({ id }) => id.length)) + 4;
  const lines = [style.bold(title), ''];
  for (const { id, presets } of skills) {
    const where = always.has(id) ? ['always installed'] : presets;
    const items = where.length > 0 ? where : ['no preset: install with --skill'];
    const [first, ...rest] = wrapItems(items, { width, indent: ' '.repeat(column), separator: ',' });
    lines.push(`  ${style.name(id)}${style.dim(first.slice(id.length + 2))}`, ...rest.map(style.dim));
  }
  return [...lines, ''];
}

function commandLines(commands, style) {
  const column = Math.max(...commands.map(([label]) => label.length)) + 2;
  return [
    style.bold('Commands'),
    '',
    ...commands.map(([label, args]) => `  ${label.padEnd(column)}${CLI}${args ? ` ${args}` : ''}`),
  ];
}

/**
 * Text of `harness list`.
 * @param {{ presets?: boolean, skills?: boolean, domain?: string }} options
 * @param {{ columns?: number, color?: boolean }} terminal
 */
export function formatList(options = {}, { columns = 80, color = false } = {}) {
  const style = styles(color);
  const width = Math.max(MIN_WIDTH, Math.min(columns, MAX_WIDTH));
  const wantsSkills = Boolean(options.skills || options.domain);
  const wantsPresets = Boolean(options.presets || !wantsSkills);
  const presets = presetSummaries();
  const lines = [''];

  if (wantsPresets) lines.push(...presetLines(presets, style, width));
  if (wantsSkills) {
    const domain = options.domain === 'root' ? null : options.domain;
    const skills = skillSummaries(presets).filter((skill) => domain === undefined || skill.domain === domain);
    lines.push(...skillLines(skills, `Skills (${skills.length})`, style, width));
  }

  lines.push(...commandLines([
    ['Wizard', ''],
    ['Install preset', '--preset <name> --yes'],
    ['Preview preset', '--preset <name> --dry-run'],
    ['Install skill', '--skill <name> --no-scaffold -y'],
    wantsSkills ? ['List presets', 'list'] : ['List skills', 'list --skills'],
    ['All commands', '--help'],
  ], style), '');
  return lines.join('\n');
}

export function printList(options = {}) {
  const { columns, isTTY } = process.stdout;
  console.log(formatList(options, { columns, color: Boolean(isTTY) && !process.env.NO_COLOR }));
}
