import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { createMemoryKv } from "@grok/agent-sdk/kv";
import { KIT_ROOT, isoWeekKey } from "../bot/lib/engine.js";
import { STOCKTAKE_SEEN_KEY } from "../bot/lib/seen.js";
import weekly from "../bot/schedules/weekly-stocktake.js";
import listPendingProposals from "../bot/tools/list_pending_proposals.js";
import runSkillsDoctor from "../bot/tools/run_skills_doctor.js";
import runStocktakeAudit from "../bot/tools/run_stocktake_audit.js";
import { fakeContext, runTool, withEnv } from "./fakes.js";

const doctorOk = { state: "ok", skillCount: 2, errorCount: 0, warningCount: 0 };
const quiet = { pending: 0, acceptedUnapplied: 0, unreadableCount: 0 };
const audit = (changedSkills: string[] | null, sha = "1") => ({
  totalSkills: 2,
  changedCount: changedSkills === null ? null : changedSkills.length,
  changedSkills: changedSkills ?? [],
  oversizedCount: 0,
  skills: [
    { name: "a", sha256: sha },
    { name: "b", sha256: "2" },
  ],
});

type Results = { doctor?: unknown; stocktake?: unknown; proposals?: unknown };

async function runWeek(results: Results, kv = createMemoryKv()) {
  const posts: string[] = [];
  const received: string[] = [];
  const byTool: Record<string, unknown> = {
    run_skills_doctor: results.doctor ?? doctorOk,
    run_stocktake_audit: results.stocktake ?? audit([]),
    list_pending_proposals: results.proposals ?? quiet,
  };
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF", SKILLFORGE_GITHUB_REPO: undefined });
  try {
    await (weekly as unknown as { run: (args: unknown) => Promise<void> }).run({
      callTool: async (name: string) =>
        byTool[name] === "error" ? { isError: true } : { isError: false, result: byTool[name] },
      receive: async (_channel: string, args: { message: unknown }) => {
        received.push(String(args.message));
      },
      host: {
        kv,
        slack: {
          getClient: async () => ({
            auth: { test: async () => ({ team_id: "T1" }) },
            chat: {
              postMessage: async ({ text }: { text: string }) => {
                posts.push(text);
                return { ok: true, ts: "1.2" };
              },
            },
          }),
        },
      },
    });
  } finally {
    restore();
  }
  return { posts, received, kv, seen: await kv.get(STOCKTAKE_SEEN_KEY) };
}

test("a quiet week with a clean doctor posts nothing", async () => {
  const { posts, kv } = await runWeek({});
  assert.deepEqual(posts, []);
  assert.equal(((await kv.get(`weekly-schedule:${isoWeekKey()}`)) as { status: string }).status, "completed");
});

test("only proposal counts reach the team, even when a private file cannot be read", async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "private-marker-"));
  const restore = withEnv({ SKILLFORGE_DATA: data, SKILLFORGE_ENGINE_DIR: undefined });
  try {
    const dir = path.join(data, "state", "proposals");
    fs.mkdirSync(dir, { recursive: true });
    // Legacy items have no ledger. A reviewed item always requires its original ledger.
    const proposal = {
      title: "private-marker title", skill: "private-marker-skill", decided_by: "private-marker owner",
      text: "private-marker change",
    };
    for (const status of ["pending", "accepted", "rejected"]) {
      fs.writeFileSync(path.join(dir, `private-marker-${status}.json`), JSON.stringify({ ...proposal, status }));
    }
    const { ctx } = fakeContext({});
    const counts = { total: 3, pending: 1, acceptedUnapplied: 1, accepted: 1, rejected: 1, unreadableCount: 0 };
    assert.deepEqual(await runTool(listPendingProposals, {}, ctx), counts);
    fs.writeFileSync(path.join(dir, "private-marker-damaged.json"), "{");
    const proposals = await runTool(listPendingProposals, {}, ctx);
    assert.deepEqual(proposals, { ...counts, unreadableCount: 1 });
    const { received, posts, kv } = await runWeek({ proposals });
    assert.match(received[0] ?? "", /1 pending, 1 accepted-unapplied, 1 unreadable/);
    const snapshot = await kv.get(`weekly-schedule:${isoWeekKey()}`);
    assert.doesNotMatch(JSON.stringify({ received, posts, snapshot }), /private-marker/);
    fs.writeFileSync(path.join(dir, "private-marker-orphan.json"), JSON.stringify({
      ...proposal, status: "accepted", review: { fit: "private-marker style", why: "private-marker reason" },
    }));
    await assert.rejects(runTool(listPendingProposals, {}, ctx),
      (error: unknown) => error instanceof Error && /proposal counts/i.test(error.message) &&
        !error.message.includes("private-marker"));
  } finally {
    restore();
    fs.rmSync(data, { recursive: true });
  }
});

test("global doctor reports ledger damage without naming private proposals", async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "sf-doctor-"));
  const restore = withEnv({
    HOME: data, SKILLFORGE_DATA: data, SKILLFORGE_STATE: undefined, SKILLFORGE_ENGINE_DIR: undefined,
    SKILLFORGE_STORE: path.join(KIT_ROOT, "skills"),
  });
  try {
    const dir = path.join(data, "state", "proposals");
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, "private-marker-title.json"), JSON.stringify({
      slug: "private-marker-title", status: "pending", review: {},
    }));
    const { ctx } = fakeContext({});
    const report = await runTool(runSkillsDoctor, { checkGlobals: true }, ctx);
    assert.match(JSON.stringify(report), /ledger/);
    assert.doesNotMatch(JSON.stringify(report), /private-marker/);
  } finally {
    restore();
    fs.rmSync(data, { recursive: true });
  }
});

test("proposal failures and inconsistent counts never expose raw engine output or paths", async () => {
  const engine = fs.mkdtempSync(path.join(os.tmpdir(), "private-marker-"));
  const restore = withEnv({ SKILLFORGE_DATA: engine, SKILLFORGE_ENGINE_DIR: engine });
  try {
    const { ctx } = fakeContext({});
    const rejected = () => assert.rejects(
      runTool(listPendingProposals, {}, ctx),
      (error: unknown) => error instanceof Error && /proposal counts/i.test(error.message) &&
        !error.message.includes("private-marker"),
    );
    await rejected(); // Missing engine path.
    const empty = { total: 0, pending: 0, accepted: 0, accepted_unapplied: 0, rejected: 0, unreadable: [] };
    for (const [output, exit] of [
      ["private-marker invalid JSON", 1], [empty, 2], [empty, 1],
      [{ ...empty, unreadable: ["private-marker.json"] }, 0],
      [{ ...empty, unreadable: undefined }, 0],
      [{ ...empty, pending: "private-marker" }, 0],
      [{ ...empty, total: -1, pending: -1 }, 0],
      [{ ...empty, total: 0.5, accepted: 0.5 }, 0],
      [{ ...empty, accepted_unapplied: 1 }, 0], [{ ...empty, total: 2 }, 0],
    ] as const) {
      const stdout = typeof output === "string" ? output : JSON.stringify(output);
      fs.writeFileSync(path.join(engine, "session_learning.py"),
        `import sys\nprint(${JSON.stringify(stdout)})\nprint('private-marker stderr', file=sys.stderr)\nsys.exit(${exit})\n`);
      await rejected();
    }
  } finally {
    restore();
    fs.rmSync(engine, { recursive: true });
  }
});

test("a doctor that checked nothing is a finding, not a quiet week", async () => {
  const { posts, received } = await runWeek({ doctor: { ...doctorOk, state: "no_data", skillCount: 0 } });
  assert.equal(posts.length, 1);
  assert.match(received[0] ?? "", /no_data/);
});

test("the first run says there is nothing to compare with, once", async () => {
  const first = await runWeek({ stocktake: audit(null) });
  assert.equal(first.posts.length, 1);
  assert.match(first.received[0] ?? "", /no earlier report/);
  assert.deepEqual((first.seen as { skills: unknown }).skills, { a: "1", b: "2" });
});

test("what was reported is remembered; a failed audit does not overwrite the memory", async () => {
  const kv = createMemoryKv();
  await runWeek({ stocktake: audit(["a"], "9") }, kv);
  await kv.delete(`weekly-schedule:${isoWeekKey()}`);
  const { seen, posts } = await runWeek({ stocktake: "error" }, kv);
  assert.equal(posts.length, 1);
  assert.deepEqual((seen as { skills: unknown }).skills, { a: "9", b: "2" });
});

test("the audit compares the store with the last report by content", async () => {
  const data = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "skill-forge-audit-")));
  const restore = withEnv({ SKILLFORGE_DATA: data, SKILLFORGE_STORE: path.join(KIT_ROOT, "skills") });
  try {
    const { ctx, kv } = fakeContext({});
    const first = await runTool(runStocktakeAudit, {}, ctx);
    assert.equal(first.changedCount, null, "no earlier report is not the same as no change");
    const skills = first.skills as Array<{ name: string; sha256: string }>;
    const seen = Object.fromEntries(skills.map((s) => [s.name, s.sha256]));
    await kv.put(STOCKTAKE_SEEN_KEY, { skills: seen, reportedAt: "then" });
    assert.equal((await runTool(runStocktakeAudit, {}, ctx)).changedCount, 0);
    await kv.put(STOCKTAKE_SEEN_KEY, { skills: { ...seen, "skill-end": "old", gone: "x" }, reportedAt: "then" });
    const changed = await runTool(runStocktakeAudit, {}, ctx);
    assert.deepEqual(changed.changedSkills, ["gone", "skill-end"]);
    assert.equal(changed.awaitingVerdictCount, skills.length, "no human verdict was saved, and the bot does not invent one");
    const elsewhere = await runTool(runStocktakeAudit, { storePath: path.join(KIT_ROOT, "skills") }, ctx);
    assert.equal(elsewhere.changedCount, null, "an explicit store has no report to compare with");
  } finally {
    restore();
    fs.rmSync(data, { recursive: true });
  }
});
