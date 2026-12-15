import type { EngineRunResult } from "./engine.js";

/**
 * - `ok`: at least one skill was checked and none has an error.
 * - `failed`: at least one error was found.
 * - `no_data`: nothing was checked, or something could not be. Never read it as healthy.
 */
export type DoctorState = "ok" | "failed" | "no_data";

/** Same values as engine/exitcodes.py: 1 could not run, 2 refused by rule. */
export const EXIT_ERROR = 1;
export const EXIT_REFUSED = 2;

export type DoctorReport = {
  state: DoctorState;
  skillCount: number;
  errorCount: number;
  warningCount: number;
  errors: string[];
  warnings: string[];
};

const SUMMARY_RE =
  /skills_doctor:\s+(\d+)\s+skills\s+\((\d+)\s+errors,\s+(\d+)\s+warnings\)/;

/** Reads a skills_doctor.py run. Throws when doctor itself could not run. */
export function readDoctorRun(run: EngineRunResult): DoctorReport {
  const combined = [run.stdout, run.stderr].filter(Boolean).join("\n").trim();
  const errors: string[] = [];
  const warnings: string[] = [];
  for (const line of combined.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (trimmed.startsWith("[ERROR]")) {
      errors.push(trimmed.slice("[ERROR]".length).trim());
    } else if (trimmed.startsWith("[WARN]")) {
      warnings.push(trimmed.slice("[WARN]".length).trim());
    }
  }

  const match = SUMMARY_RE.exec(combined);
  if (run.exitCode !== 0 && !match && errors.length === 0) {
    throw new Error(`skills_doctor failed (exit ${run.exitCode}): ${combined || "unknown error"}`);
  }
  const skillCount = match ? Number(match[1]) : 0;
  const errorCount = match ? Number(match[2]) : errors.length;
  const warningCount = match ? Number(match[3]) : warnings.length;

  let state: DoctorState = "ok";
  if (skillCount === 0) {
    state = "no_data";
  } else if (errorCount > 0 || run.exitCode === EXIT_REFUSED) {
    state = "failed";
  } else if (run.exitCode !== 0) {
    // Exit 1 or anything unknown: doctor could not finish, so nothing was judged.
    state = "no_data";
  }
  return { state, skillCount, errorCount, warningCount, errors, warnings };
}
