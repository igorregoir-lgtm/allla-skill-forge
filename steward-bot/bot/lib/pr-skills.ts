import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { ToolContext } from "@grok/agent-sdk/tools";
import { readDoctorRun, type DoctorReport } from "./doctor.js";
import { runEngineScript } from "./engine.js";

export type PrRef = { owner: string; repo: string; number: number; host?: string };
export type TreeEntry = { path?: string; mode?: string; type?: string; sha?: string | null; size?: number };
export type ChangedFile = { filename: string; previous_filename?: string };

type SkillFile = { path: string; executable: boolean; sha: string };
export type PrSkill = { dir: string; parent: string; name: string; files: SkillFile[] };
export type PrSkillPlan = { skills: PrSkill[]; removed: string[]; notChecked: string[] };

export type PrDoctorReport = DoctorReport & {
  headSha: string;
  checkedSkills: string[];
  removedSkills: string[];
  notChecked: string[];
  reason: string;
};

type Octokit = Awaited<ReturnType<ToolContext["host"]["github"]["getOctokit"]>>;

const IN_SKILLS_FOLDER = /^((?:.*?\/)?skills\/[^/]+)\/./;
const ENTRY_OF_SKILLS_FOLDER = /^(?:.*\/)?skills\/[^/]+$/;
const MAX_SKILL_MD_BYTES = 1024 * 1024;
const MAX_SKILLS = 100;
const MAX_FILES = 5000;
/** GitHub lists at most this many changed files, with no sign that it stopped there. */
const MAX_LISTED_CHANGES = 3000;
const FETCHES_AT_ONCE = 10;

const isRegularFile = (e: TreeEntry) =>
  e.type === "blob" && (e.mode === "100644" || e.mode === "100755");

const isSafePath = (p: string) =>
  p.split("/").every((part) => part !== "" && part !== "." && part !== ".." && !/[\\\0]/.test(part));

/**
 * Names that differ only in case or accent form are one name on some disks and two on others,
 * so what doctor sees here would not be what the team gets. Returns one such pair, if any.
 */
function ambiguousNames(paths: readonly string[]): [string, string] | undefined {
  const seen = new Map<string, string>();
  for (const p of paths) {
    const parts = p.split("/");
    for (let i = 1; i <= parts.length; i++) {
      const original = parts.slice(0, i).join("/") + (i < parts.length ? "/" : "");
      const folded = parts.slice(0, i).join("/").normalize("NFC").toLowerCase();
      const other = seen.get(folded);
      if (other !== undefined && other !== original) return [other, original];
      seen.set(folded, original);
    }
  }
  return undefined;
}

/**
 * Decides, from the changed paths and the file tree of the head commit, which skills doctor
 * must see. Whatever it cannot vouch for goes to `notChecked`, which keeps the result from
 * ever being "ok".
 */
export function planPrSkills(changed: readonly ChangedFile[], tree: readonly TreeEntry[]): PrSkillPlan {
  const head = new Map<string, TreeEntry>();
  for (const entry of tree) {
    if (entry.path !== undefined && entry.type !== "tree") head.set(entry.path, entry);
  }

  const dirs = new Set<string>();
  const notChecked = new Set<string>();
  const touched = changed.flatMap((f) => (f.previous_filename ? [f.filename, f.previous_filename] : [f.filename]));
  for (const file of touched) {
    const inFolder = IN_SKILLS_FOLDER.exec(file);
    if (inFolder) {
      dirs.add(inFolder[1]);
      continue;
    }
    const here = head.get(file);
    if (ENTRY_OF_SKILLS_FOLDER.test(file) && here && !isRegularFile(here)) {
      notChecked.add(`${file}: a symlink or submodule in place of a skill folder`);
      continue;
    }
    if (file === "SKILL.md") {
      notChecked.add("SKILL.md at the repository root: it has no folder to be named after");
      continue;
    }
    // Outside skills/, the skill is the nearest folder above the file that has a SKILL.md.
    let dir = path.posix.dirname(file);
    if (path.posix.basename(file) !== "SKILL.md") {
      while (dir !== "." && !head.has(`${dir}/SKILL.md`)) dir = path.posix.dirname(dir);
    }
    if (dir !== ".") dirs.add(dir);
  }

  const skills: PrSkill[] = [];
  const removed: string[] = [];
  for (const dir of [...dirs].sort()) {
    const entries = [...head.entries()].filter(([p]) => p.startsWith(`${dir}/`));
    if (entries.length === 0) {
      if (!head.has(dir)) removed.push(dir);
      else notChecked.add(`${dir}: not a folder at the head commit`);
      continue;
    }
    const name = path.posix.basename(dir);
    if (/^[._]/.test(name)) {
      notChecked.add(`${dir}: the engine skips folders that start with "." or "_"`);
      continue;
    }
    if (!isSafePath(dir) || entries.some(([p]) => !isSafePath(p))) {
      notChecked.add(`${dir}: has an unsafe path`);
      continue;
    }
    const skillMd = head.get(`${dir}/SKILL.md`);
    if ((skillMd?.size ?? 0) > MAX_SKILL_MD_BYTES) {
      notChecked.add(`${dir}/SKILL.md: larger than ${MAX_SKILL_MD_BYTES} bytes`);
      continue;
    }
    const files: SkillFile[] = [];
    for (const [p, entry] of entries) {
      if (isRegularFile(entry) && entry.sha) {
        files.push({ path: p, executable: entry.mode === "100755", sha: entry.sha });
      } else {
        notChecked.add(`${p}: a symlink or submodule`);
      }
    }
    skills.push({ dir, parent: path.posix.dirname(dir), name, files });
  }

  // Every name beside a changed skill counts: a new "Foo" also clashes with an old, untouched "foo".
  const parents = new Set(skills.map((s) => s.parent));
  const twins = ambiguousNames(
    [...head.keys()].filter((p) => [...parents].some((parent) => parent === "." || p.startsWith(`${parent}/`))),
  );
  if (twins !== undefined) {
    notChecked.add(`${twins[0]} and ${twins[1]}: names that differ only in case or accent form`);
    return { skills: [], removed, notChecked: [...notChecked] };
  }

  if (skills.length > MAX_SKILLS || skills.reduce((n, s) => n + s.files.length, 0) > MAX_FILES) {
    notChecked.add(`${skills.length} skills changed: more than one run can check`);
    return { skills: [], removed, notChecked: [...notChecked] };
  }
  return { skills, removed, notChecked: [...notChecked] };
}

/**
 * Writes the skills into an empty directory. Only the text of each SKILL.md is downloaded:
 * every other file becomes an empty one with the same name and mode, which is all doctor
 * looks at. No script of the pull request ever exists on this machine.
 */
async function materialize(octokit: Octokit, ref: PrRef, skills: readonly PrSkill[], dest: string): Promise<void> {
  const place = async (skill: PrSkill) => {
    for (const file of skill.files) {
      const inside = file.path.slice(skill.dir.length + 1);
      const target = path.join(dest, skill.name, ...inside.split("/"));
      let content = Buffer.alloc(0);
      if (inside === "SKILL.md") {
        const blob = await octokit.rest.git.getBlob({ owner: ref.owner, repo: ref.repo, file_sha: file.sha });
        content = Buffer.from(blob.data.content, "base64");
      }
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, content, { mode: file.executable ? 0o755 : 0o644, flag: "wx" });
    }
  };
  for (let i = 0; i < skills.length; i += FETCHES_AT_ONCE) {
    await Promise.all(skills.slice(i, i + FETCHES_AT_ONCE).map(place));
  }
}

export async function currentHeadSha(octokit: Octokit, ref: PrRef): Promise<string> {
  const pr = await octokit.rest.pulls.get({ owner: ref.owner, repo: ref.repo, pull_number: ref.number });
  return pr.data.head.sha;
}

/** Runs skills_doctor.py over the skills a pull request changes, as they are at its head commit. */
export async function checkPullRequestSkills(octokit: Octokit, ref: PrRef): Promise<PrDoctorReport> {
  const headSha = await currentHeadSha(octokit, ref);
  const changed: ChangedFile[] = await octokit.paginate(octokit.rest.pulls.listFiles, {
    owner: ref.owner,
    repo: ref.repo,
    pull_number: ref.number,
    per_page: 100,
  });
  const tree = await octokit.rest.git.getTree({
    owner: ref.owner,
    repo: ref.repo,
    tree_sha: headSha,
    recursive: "true",
  });

  const plan = planPrSkills(changed, tree.data.tree);
  const notChecked = [...plan.notChecked];
  if (tree.data.truncated) notChecked.push("GitHub returned only part of the file tree");
  if (changed.length >= MAX_LISTED_CHANGES) notChecked.push("GitHub returned only part of the changed files");

  const total: DoctorReport = {
    state: "no_data", skillCount: 0, errorCount: 0, warningCount: 0, errors: [], warnings: [],
  };
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "skill-forge-pr-"));
  try {
    const parents = [...new Set(plan.skills.map((s) => s.parent))];
    for (const [i, parent] of parents.entries()) {
      const store = path.join(scratch, String(i));
      fs.mkdirSync(store);
      await materialize(octokit, ref, plan.skills.filter((s) => s.parent === parent), store);
      const report = readDoctorRun(
        await runEngineScript("skills_doctor.py", ["--store", store, "--no-globals"], { storeDir: store }),
      );
      const label = (line: string) => (parents.length > 1 ? `${parent}/${line}` : line);
      total.skillCount += report.skillCount;
      total.errorCount += report.errorCount;
      total.warningCount += report.warningCount;
      total.errors.push(...report.errors.map(label));
      total.warnings.push(...report.warnings.map(label));
    }
  } finally {
    fs.rmSync(scratch, { recursive: true, force: true });
  }

  let reason = "";
  if (total.errorCount > 0) {
    total.state = "failed";
  } else if (notChecked.length > 0) {
    reason = "part of the pull request could not be checked";
  } else if (total.skillCount !== plan.skills.length || total.skillCount === 0) {
    reason = plan.skills.length === 0 ? "no skill to check at the head commit" : "doctor did not see every skill";
  } else {
    total.state = "ok";
  }
  return {
    ...total,
    headSha,
    checkedSkills: plan.skills.map((s) => s.dir),
    removedSkills: plan.removed,
    notChecked,
    reason,
  };
}

const prId = (ref: PrRef) => `${ref.host ? `${ref.host}/` : ""}${ref.owner}/${ref.repo}#${ref.number}`;
/** Where the last doctor run of a pull request is kept, so a review can be tied to it. */
export const prDoctorKey = (ref: PrRef) => `pr-doctor:${prId(ref)}`;
/** Where the change requests this bot still has open on a pull request are kept. */
export const prRequestsKey = (ref: PrRef) => `pr-change-requests:${prId(ref)}`;
