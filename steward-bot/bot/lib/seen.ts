/**
 * What the team was last told about: the content hash of each skill in the last weekly
 * report. It is the bot's own memory, kept apart from the verdicts that people save with
 * `stocktake.py save-results`: reporting a skill is not reviewing it.
 */
export const STOCKTAKE_SEEN_KEY = "stocktake-seen";

export type SkillHash = { name: string; sha256: string };
export type Seen = { skills: Record<string, string>; reportedAt: string };

export function readSeen(value: unknown): Seen | undefined {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return undefined;
  const { skills, reportedAt } = value as { skills?: unknown; reportedAt?: unknown };
  if (typeof skills !== "object" || skills === null || Array.isArray(skills)) return undefined;
  return { skills: skills as Record<string, string>, reportedAt: String(reportedAt ?? "") };
}

export function toSeen(skills: readonly SkillHash[], now: Date): Seen {
  return {
    skills: Object.fromEntries(skills.map((s) => [s.name, s.sha256])),
    reportedAt: now.toISOString(),
  };
}

/** Names of the skills added, edited or removed since `seen`, sorted. */
export function changedSince(seen: Seen, skills: readonly SkillHash[]): string[] {
  const now = new Map(skills.map((s) => [s.name, s.sha256]));
  const names = new Set([...Object.keys(seen.skills), ...now.keys()]);
  return [...names].filter((name) => seen.skills[name] !== now.get(name)).sort();
}
