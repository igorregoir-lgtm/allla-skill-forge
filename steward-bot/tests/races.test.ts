import assert from "node:assert/strict";
import { test } from "node:test";
import { createMemoryKv } from "@grok/agent-sdk/kv";
import { claim } from "../bot/lib/claim.js";
import { isoWeekKey } from "../bot/lib/engine.js";
import weekly from "../bot/schedules/weekly-stocktake.js";
import postSlackDigest from "../bot/tools/post_slack_digest.js";
import { fakeContext, runTool, withEnv } from "./fakes.js";

const tick = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));

test("a fresh claim keeps a second run out, and a released one lets it in", async () => {
  const kv = createMemoryKv();
  const first = await claim(kv, "k", 60_000);
  assert.ok(first);
  assert.equal(await claim(kv, "k", 60_000), null);
  await first.release();
  assert.ok(await claim(kv, "k", 60_000));
});

test("two runs that find the same stale claim cannot both take it", async () => {
  const kv = createMemoryKv();
  await kv.put("k", { token: "old", startedAt: new Date(0).toISOString() });
  const both = await Promise.all([claim(kv, "k", 1_000), claim(kv, "k", 1_000)]);
  assert.equal(both.filter((c) => c !== null).length, 1);
});

test("a run whose claim was taken over does not release the new holder", async () => {
  const kv = createMemoryKv();
  const slow = await claim(kv, "k", 0); // a ttl of 0 makes any claim stale at once
  const fresh = await claim(kv, "k", 0);
  assert.ok(slow && fresh);
  await slow.release();
  assert.equal(await claim(kv, "k", 60_000), null, "the late release freed somebody else's claim");
});

function slowSlack(answer: () => Record<string, unknown> = () => ({ ok: true, ts: "1.2" })) {
  const posts: Array<Record<string, unknown>> = [];
  return {
    posts,
    slack: {
      chat: {
        postMessage: async (params: Record<string, unknown>) => {
          posts.push(params);
          await tick();
          return answer();
        },
      },
    },
  };
}

const digest = { summary: "Two skills changed this week.", weekKey: "2026-W51", force: false };

async function withChannel<T>(run: () => Promise<T>): Promise<T> {
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF" });
  try {
    return await run();
  } finally {
    restore();
  }
}

test("two digests of one week sent at the same time post once", async () => {
  await withChannel(async () => {
    const kv = createMemoryKv();
    const { slack, posts } = slowSlack();
    const results = await Promise.all([
      runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx),
      runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx),
    ]);
    assert.equal(posts.length, 1);
    assert.deepEqual(results.map((r) => r.posted).sort(), [false, true]);
  });
});

test("force posts the week again, but never alongside another post", async () => {
  await withChannel(async () => {
    const kv = createMemoryKv();
    const { slack, posts } = slowSlack();
    await runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx);
    const deduplicated = await runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx);
    assert.equal(deduplicated.deduplicated, true);
    const forced = await runTool(postSlackDigest, { ...digest, force: true }, fakeContext({ slack, kv }).ctx);
    assert.equal(forced.posted, true);
    assert.equal(posts.length, 2);

    const racing = await Promise.all([
      runTool(postSlackDigest, { ...digest, force: true }, fakeContext({ slack, kv }).ctx),
      runTool(postSlackDigest, { ...digest, force: true }, fakeContext({ slack, kv }).ctx),
    ]);
    assert.equal(posts.length, 3, "two forced posts at once went out together");
    assert.deepEqual(racing.map((r) => r.posted).sort(), [false, true]);
  });
});

test("a call that looked before another one posted looks again under the claim", async () => {
  // The order the claim alone does not cover: B reads "not posted", A posts and lets go of the
  // claim, and only then does B take it. The second look inside the claim is what stops B.
  await withChannel(async () => {
    const kv = createMemoryKv();
    const { slack, posts } = slowSlack();
    const weekKey = `weekly-digest:C0000CONF:${digest.weekKey}`;
    let letBGoOn!: () => void;
    const aIsDone = new Promise<void>((resolve) => {
      letBGoOn = resolve;
    });
    let bLooked = false;
    const kvForB = new Proxy(kv, {
      get(target, prop, receiver) {
        if (prop === "get") {
          return async (key: string) => {
            const value = await target.get(key);
            if (key === weekKey && !bLooked) {
              bLooked = true;
              await aIsDone;
            }
            return value;
          };
        }
        const member = Reflect.get(target, prop, receiver);
        return typeof member === "function" ? member.bind(target) : member;
      },
    }) as typeof kv;

    const b = runTool(postSlackDigest, digest, fakeContext({ slack, kv: kvForB }).ctx);
    await tick();
    assert.ok(bLooked, "B has not read the week yet");
    const a = await runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx);
    letBGoOn();
    const late = await b;

    assert.equal(a.posted, true);
    assert.equal(late.posted, false);
    assert.equal(late.deduplicated, true);
    assert.equal(posts.length, 1, "the week went out twice");
  });
});

test("a failed post leaves the week free for a retry", async () => {
  await withChannel(async () => {
    const kv = createMemoryKv();
    let fail = true;
    const { slack, posts } = slowSlack(() => (fail ? { ok: false, error: "rate_limited" } : { ok: true, ts: "3.4" }));
    await assert.rejects(async () => runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx), /rate_limited/);
    fail = false;
    const retried = await runTool(postSlackDigest, digest, fakeContext({ slack, kv }).ctx);
    assert.equal(retried.posted, true);
    assert.equal(posts.length, 2);
  });
});

function weekHost(kv: ReturnType<typeof createMemoryKv>, posts: string[]) {
  return {
    kv,
    slack: {
      getClient: async () => ({
        auth: { test: async () => ({ team_id: "T1" }) },
        chat: {
          postMessage: async ({ text }: { text: string }) => {
            posts.push(text);
            await tick();
            return { ok: true, ts: `${posts.length}.0` };
          },
        },
      }),
    },
  };
}

const findings = {
  run_skills_doctor: { state: "failed", skillCount: 2, errorCount: 1, warningCount: 0 },
  run_stocktake_audit: { totalSkills: 2, changedCount: 0, changedSkills: [], oversizedCount: 0, skills: [] },
  list_pending_proposals: { pending: 0, acceptedUnapplied: 0, unreadableCount: 0 },
} as Record<string, unknown>;

async function runWeekOnce(kv: ReturnType<typeof createMemoryKv>, posts: string[], threads: string[], fail = false) {
  await (weekly as unknown as { run: (args: unknown) => Promise<void> }).run({
    callTool: async (name: string) => ({ isError: false, result: findings[name] }),
    receive: async (_channel: string, args: { target: { threadTs: string } }) => {
      threads.push(args.target.threadTs);
      if (fail) throw new Error("the model run failed");
    },
    host: weekHost(kv, posts),
  });
}

test("a retried week reuses the Slack thread it opened", async () => {
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF", SKILLFORGE_GITHUB_REPO: undefined });
  try {
    const kv = createMemoryKv();
    const posts: string[] = [];
    const threads: string[] = [];
    await assert.rejects(async () => runWeekOnce(kv, posts, threads, true), /model run failed/);
    await runWeekOnce(kv, posts, threads);
    assert.equal(posts.length, 1, "the retry opened a second thread");
    assert.equal(threads.length, 2);
    assert.equal(threads[1], threads[0]);
    const done = (await kv.get(`weekly-schedule:${isoWeekKey()}`)) as { status: string };
    assert.equal(done.status, "completed");
  } finally {
    restore();
  }
});

test("two weekly runs at the same time open one thread", async () => {
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF", SKILLFORGE_GITHUB_REPO: undefined });
  try {
    const kv = createMemoryKv();
    const posts: string[] = [];
    const threads: string[] = [];
    await Promise.all([runWeekOnce(kv, posts, threads), runWeekOnce(kv, posts, threads)]);
    assert.equal(posts.length, 1);
    assert.equal(threads.length, 1);
  } finally {
    restore();
  }
});
