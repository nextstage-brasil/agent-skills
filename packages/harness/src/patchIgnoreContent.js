/**
 * Append a managed ignore block or merge missing entries into an existing block.
 * Entries already present anywhere in the file are never inserted again; existing lines keep their order and line endings.
 * Unprefixed managed paths are rewritten to root-anchored form (`/path`).
 * Bare forms of any-depth (globstar) entries are widened in place.
 * Lines in `retiredEntries` found inside the managed block are removed.
 */
export function patchIgnoreContent(existingContent, header, entries, retiredEntries = []) {
  const byKey = new Map(entries.map((entry) => [ignoreEntryKey(entry), entry]));
  const retiredKeys = new Set(retiredEntries.map(ignoreEntryKey));
  const lines = splitLines(existingContent);
  const eol = fileEol(lines);
  let changed = widenAnyDepthEntries(lines, entries);

  const headerIndex = lines.findIndex((line) => line.trim() === header);
  if (headerIndex === -1) {
    const missing = missingEntries(lines, entries);
    if (missing.length === 0) {
      return changed ? lines.join('') : existingContent;
    }
    const block = [header, ...missing, ''].join(eol);
    const trimmed = lines.join('').replace(/\s+$/, '');
    return trimmed.length === 0 ? block : `${trimmed}${eol}${eol}${block}`;
  }

  let i = headerIndex + 1;
  let insertAt = i;

  while (i < lines.length) {
    const line = lines[i];
    if (line.trim() === '') {
      i += 1;
      continue;
    }
    if (retiredKeys.has(ignoreEntryKey(line))) {
      lines.splice(i, 1);
      changed = true;
      continue;
    }
    const canonical = byKey.get(ignoreEntryKey(line));
    if (!canonical) {
      break;
    }
    changed = replaceLine(lines, i, canonical) || changed;
    i += 1;
    insertAt = i;
  }

  const missing = missingEntries(lines, entries);
  if (missing.length > 0) {
    if (lineEnding(lines[insertAt - 1]) === '') {
      lines[insertAt - 1] += eol;
    }
    lines.splice(insertAt, 0, ...missing.map((entry) => `${entry}${eol}`));
    changed = true;
  }

  return changed ? lines.join('') : existingContent;
}

function missingEntries(lines, entries) {
  const presentKeys = new Set(lines.map(ignoreEntryKey));
  return entries.filter((entry) => !presentKeys.has(ignoreEntryKey(entry)));
}

/** Rewrite the first form of each any-depth entry to its canonical line and drop the redundant ones. */
function widenAnyDepthEntries(lines, entries) {
  let changed = false;
  for (const entry of entries.filter((item) => item.startsWith('**/'))) {
    const name = anyDepthName(entry);
    let found = false;
    for (let i = 0; i < lines.length; i += 1) {
      if (anyDepthName(lines[i]) !== name) {
        continue;
      }
      if (found) {
        lines.splice(i, 1);
        i -= 1;
        changed = true;
        continue;
      }
      found = true;
      changed = replaceLine(lines, i, entry) || changed;
    }
  }
  return changed;
}

/** Split keeping each line's own terminator, so untouched lines are written back byte for byte. */
function splitLines(content) {
  return content.match(/[^\n]*\n|[^\n]+$/g) ?? [];
}

function lineEnding(line) {
  return line.match(/\r?\n$/)?.[0] ?? '';
}

function fileEol(lines) {
  return lineEnding(lines[0] ?? '') || '\n';
}

/** Swap the text of a line, keeping its terminator. Returns whether the line changed. */
function replaceLine(lines, index, text) {
  const next = `${text}${lineEnding(lines[index])}`;
  if (lines[index] === next) {
    return false;
  }
  lines[index] = next;
  return true;
}

function anyDepthName(line) {
  return line.trim().replace(/^(\*\*)?\/+/, '').toLowerCase();
}

/**
 * Remove a managed ignore header and its known entry lines.
 * Leaves non-managed content untouched.
 */
export function stripIgnoreContent(existingContent, header, entries) {
  const lines = splitLines(existingContent);
  if (!lines.some((line) => line.trim() === header)) {
    return existingContent;
  }

  const entryKeys = new Set(entries.map(ignoreEntryKey));
  const out = [];
  let i = 0;

  while (i < lines.length) {
    if (lines[i].trim() === header) {
      i += 1;
      while (i < lines.length) {
        const line = lines[i];
        if (entryKeys.has(ignoreEntryKey(line)) || line.trim() === '') {
          i += 1;
          continue;
        }
        break;
      }
      continue;
    }
    out.push(lines[i]);
    i += 1;
  }

  const body = out.join('').replace(/(\r?\n){3,}/g, '$1$1').replace(/^(\r?\n)+/, '').replace(/\s+$/, '');
  return `${body}${fileEol(lines)}`;
}

function ignoreEntryKey(line) {
  return line.trim().replace(/^\/+/, '');
}
