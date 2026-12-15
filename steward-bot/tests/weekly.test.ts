import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { createMemoryKv } from "@grok/agent-sdk/kv";
import { KIT_ROOT, isoWeekKey } from "../bot/lib/engine.js";
import { STOCKTAKE_SEEN_KEY } from "../bot/lib/seen.js";
import weekly from "../bot/schedules/weekly-stocktake.js";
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
