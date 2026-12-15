import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

const THIS_DIR = path.dirname(fileURLToPath(import.meta.url));
export const BOT_ROOT = path.resolve(THIS_DIR, "..", "..");
export const KIT_ROOT = path.resolve(BOT_ROOT, "..");

const ALLOWED_ENGINE_SCRIPTS = new Set([
  "skills_doctor.py",
  "stocktake.py",
  "session_learning.py",
  "skill_match.py",
]);

export type EngineRunResult = {
  exitCode: number;
  stdout: string;
  stderr: string;
};

function realOrResolved(target: string): string {
  const abs = path.resolve(target);
  if (fs.existsSync(abs)) {
    return fs.realpathSync(abs);
  }
  const parent = path.dirname(abs);
  if (fs.existsSync(parent)) {
    return path.join(fs.realpathSync(parent), path.basename(abs));
  }
  return abs;
}

/** Where the engine writes when nothing is configured; same rule as `data_dir()` in engine/paths.py. */
const defaultDataDir = () => path.join(os.homedir(), ".skillforge");

function allowedRoots(): string[] {
  const roots = new Set<string>();
  const add = (candidate?: string) => {
    const trimmed = candidate?.trim();
    if (!trimmed) return;
    roots.add(realOrResolved(trimmed));
  };

  add(KIT_ROOT);
  add(BOT_ROOT);
  add(process.env.SKILLFORGE_STORE);
  add(process.env.SKILLFORGE_DATA);
  add(process.env.PLUGIN_DATA);
  add(defaultDataDir());
  add(process.env.SKILLFORGE_ENGINE_DIR);

  const extra = process.env.SKILLFORGE_ALLOWED_ROOTS?.trim();
  if (extra) {
    for (const part of extra.split(path.delimiter)) {
      add(part);
    }
  }
  return Array.from(roots);
}

function assertWithinAllowedRoots(candidate: string, label: string): string {
  const resolved = realOrResolved(candidate);
  const roots = allowedRoots();
  const permitted = roots.some(
    (root) => resolved === root || resolved.startsWith(root + path.sep),
  );
  if (!permitted) {
    throw new Error(
      `${label} is outside allowed Skill-Forge roots (${resolved}). Configure SKILLFORGE_ALLOWED_ROOTS to permit additional paths.`,
    );
  }
  return resolved;
}

export function resolveEngineDir(): string {
  const envDir = process.env.SKILLFORGE_ENGINE_DIR?.trim();
  const dir = envDir ? path.resolve(envDir) : path.join(KIT_ROOT, "engine");
  if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) {
    throw new Error(`Skill-Forge engine directory not found: ${dir}`);
  }
  return fs.realpathSync(dir);
}

export function resolveStoreDir(explicitStore?: string): string {
  const candidate =
    explicitStore?.trim() ||
    process.env.SKILLFORGE_STORE?.trim() ||
    path.join(KIT_ROOT, "skills");
  const resolved = assertWithinAllowedRoots(candidate, "storePath");
  if (!fs.existsSync(resolved) || !fs.statSync(resolved).isDirectory()) {
    throw new Error(`Skills store directory not found: ${resolved}`);
  }
  return resolved;
}

export function resolveDataDir(explicitData?: string): string {
  const candidate =
    explicitData?.trim() ||
    process.env.SKILLFORGE_DATA?.trim() ||
    process.env.PLUGIN_DATA?.trim() ||
    defaultDataDir();
  return assertWithinAllowedRoots(candidate, "dataDir");
}

export function resolveResultsPath(explicitResults: string): string {
  return assertWithinAllowedRoots(explicitResults.trim(), "resultsPath");
}

export async function runEngineScript(
  scriptName: string,
  args: readonly string[],
  options?: { storeDir?: string; dataDir?: string; timeoutMs?: number },
): Promise<EngineRunResult> {
  if (!ALLOWED_ENGINE_SCRIPTS.has(scriptName)) {
    throw new Error(`Unsupported engine script: ${scriptName}`);
  }
  const engineDir = resolveEngineDir();
  const scriptPath = path.join(engineDir, scriptName);
  if (!fs.existsSync(scriptPath)) {
    throw new Error(`Engine script missing: ${scriptPath}`);
  }

  const env: NodeJS.ProcessEnv = { ...process.env };
  env.SKILLFORGE_ROOT = path.dirname(engineDir);
  if (options?.storeDir) {
    env.SKILLFORGE_STORE = options.storeDir;
  }
  if (options?.dataDir) {
    env.SKILLFORGE_DATA = options.dataDir;
    // Prevent ambient host env vars from overriding an explicitly requested dataDir.
    delete env.SKILLFORGE_STATE;
    delete env.SKILLFORGE_RESULTS;
  }

  const pythonBin = process.env.SKILLFORGE_PYTHON?.trim() || "python3";

  try {
    const { stdout, stderr } = await execFileAsync(
      pythonBin,
      [scriptPath, ...args],
      {
        env,
        timeout: options?.timeoutMs ?? 30_000,
        maxBuffer: 2 * 1024 * 1024,
      },
    );
    return { exitCode: 0, stdout, stderr };
  } catch (err: unknown) {
    if (
      typeof err === "object" &&
      err !== null &&
      "code" in err &&
      typeof (err as { code?: unknown }).code === "number"
    ) {
      const execErr = err as {
        code: number;
        stdout?: string;
        stderr?: string;
      };
      return {
        exitCode: execErr.code,
        stdout: execErr.stdout ?? "",
        stderr: execErr.stderr ?? "",
      };
    }
    throw err;
  }
}

/** ISO-8601 week identifier in UTC, e.g. "2026-W50". */
export function isoWeekKey(now: Date = new Date()): string {
  const d = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
  );
  const dayNum = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
  const weekNo = Math.ceil(
    ((d.getTime() - yearStart.getTime()) / 86_400_000 + 1) / 7,
  );
  return `${d.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
}
