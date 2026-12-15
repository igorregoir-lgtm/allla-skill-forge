import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { readDoctorRun } from "../bot/lib/doctor.js";
import { isoWeekKey, KIT_ROOT, resolveDataDir, resolveResultsPath, resolveStoreDir } from "../bot/lib/engine.js";
import { withEnv } from "./fakes.js";

const noOverrides = {
  SKILLFORGE_DATA: undefined,
  PLUGIN_DATA: undefined,
  SKILLFORGE_STORE: undefined,
  SKILLFORGE_ALLOWED_ROOTS: undefined,
};

test("the bot reads the data directory the engine writes", () => {
  const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "skill-forge-home-")));
  const restore = withEnv({ ...noOverrides, HOME: home });
  try {
    assert.equal(resolveDataDir(), path.join(home, ".skillforge"));
  } finally {
    restore();
    fs.rmSync(home, { recursive: true });
  }
});

test("an explicit data directory wins over the default", () => {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "skill-forge-data-")));
  const restore = withEnv({ ...noOverrides, SKILLFORGE_DATA: dir });
  try {
    assert.equal(resolveDataDir(), dir);
  } finally {
    restore();
    fs.rmSync(dir, { recursive: true });
  }
});

test("paths outside the allowed roots are refused, siblings and symlinks included", () => {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "skill-forge-roots-")));
  const root = path.join(base, "root");
  fs.mkdirSync(root);
  fs.mkdirSync(path.join(base, "root-evil"));
  fs.symlinkSync("/etc", path.join(root, "link"));
  const restore = withEnv({ ...noOverrides, SKILLFORGE_ALLOWED_ROOTS: root });
  try {
    assert.equal(resolveResultsPath(path.join(root, "r.json")), path.join(root, "r.json"));
    for (const bad of ["/etc/passwd", path.join(base, "root-evil", "r.json"), path.join(root, "link", "passwd")]) {
      assert.throws(() => resolveResultsPath(bad), /outside allowed/, bad);
    }
    assert.throws(() => resolveStoreDir("/etc"), /outside allowed/);
    assert.equal(resolveStoreDir(), path.join(fs.realpathSync(KIT_ROOT), "skills"));
  } finally {
    restore();
    fs.rmSync(base, { recursive: true });
  }
});

test("ISO weeks at the edges of the year", () => {
  const week = (y: number, m: number, d: number) => isoWeekKey(new Date(Date.UTC(y, m - 1, d)));
  assert.equal(week(2024, 12, 30), "2025-W01");
  assert.equal(week(2026, 12, 31), "2026-W53");
  assert.equal(week(2027, 1, 3), "2026-W53");
  assert.equal(week(2027, 1, 4), "2027-W01");
});

test("doctor output has three readings, and silence is not health", () => {
  const run = (exitCode: number, stdout: string) => readDoctorRun({ exitCode, stdout, stderr: "" });
  assert.equal(run(0, "skills_doctor: 4 skills (0 errors, 2 warnings)\n  [WARN]  a: b").state, "ok");
  assert.equal(run(2, "skills_doctor: 4 skills (1 errors, 0 warnings)\n  [ERROR] a: b").state, "failed");
  // An engine older than 1.3.0 exits 1 on errors; the errors it lists still fail.
  assert.equal(run(1, "skills_doctor: 4 skills (1 errors, 0 warnings)\n  [ERROR] a: b").state, "failed");
  assert.equal(run(2, "skills_doctor: 4 skills (0 errors, 0 warnings)").state, "failed");
  assert.equal(run(1, "skills_doctor: 4 skills (0 errors, 0 warnings)").state, "no_data");
  assert.equal(run(3, "skills_doctor: 4 skills (0 errors, 0 warnings)").state, "no_data");
  assert.equal(run(0, "skills_doctor: 4 skills (1 errors, 0 warnings)").state, "failed");
  assert.equal(run(1, "skills_doctor: 0 skills (1 errors, 0 warnings)\n  [ERROR] store has no skills").state, "no_data");
  assert.equal(run(0, "").state, "no_data");
  assert.equal(run(0, "something else").state, "no_data");
  assert.throws(() => run(1, "Traceback"), /failed/);
});
