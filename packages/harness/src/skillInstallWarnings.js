/**
 * Host requirements a skill needs at run time. Warned on every install path
 * (preset, --skill, --all, manual pick) — not only by the preset that bundles the skill.
 */
const SKILL_INSTALL_WARNINGS = {
  'ns-qa-homologation':
    'ns-qa-homologation requires Python 3.9+ (python3 on PATH): its deterministic gate stops the run at Q0 when Python is missing.',
};

/** Warnings for the skills about to be installed (catalog depends already resolved), sorted by skill name. */
export function skillInstallWarnings(skills) {
  return [...new Set(skills)]
    .sort()
    .filter((skill) => Object.hasOwn(SKILL_INSTALL_WARNINGS, skill))
    .map((skill) => SKILL_INSTALL_WARNINGS[skill]);
}
