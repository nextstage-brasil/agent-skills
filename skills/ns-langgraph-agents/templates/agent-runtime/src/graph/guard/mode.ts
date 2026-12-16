const GUARD_MODES = ["off", "fail-open", "fail-closed"] as const;

export type GuardMode = (typeof GUARD_MODES)[number];

/** @env AGENT_GUARD_MODE — off (default) | fail-open | fail-closed; must match graph-spec `guard_fail_mode` */
export function readGuardMode(): GuardMode {
  const raw = process.env.AGENT_GUARD_MODE?.trim() || "off";
  const mode = GUARD_MODES.find((m) => m === raw);
  if (!mode) {
    throw new Error(`AGENT_GUARD_MODE must be one of ${GUARD_MODES.join(", ")}`);
  }
  return mode;
}
