import assert from "node:assert/strict";
import { test } from "node:test";
import { getGitHubChannelOptions } from "@grok/agent-sdk/channels/github";
import channel from "../bot/channels/github.js";
import openStocktakePr from "../bot/tools/open_stocktake_pr.js";
import postSlackDigest from "../bot/tools/post_slack_digest.js";
import listPendingProposals from "../bot/tools/list_pending_proposals.js";
import runStocktakeAudit from "../bot/tools/run_stocktake_audit.js";
import { fakeContext, fakeOctokit, GITHUB_KEYS, httpError, runTool, withEnv } from "./fakes.js";

const mention = { id: 11, body: "@skill-forge-steward please review", author: { login: "someone", type: "User" } };

async function wakes(association: unknown, fetched?: unknown, extra: Record<string, unknown> = {}) {
  const { octokit, calls } = fakeOctokit({
    "issues.getComment": () => {
      if (fetched instanceof Error) throw fetched;
      return { author_association: fetched };
    },
    "pulls.getReviewComment": () => ({ author_association: fetched }),
  });
  const options = getGitHubChannelOptions(channel);
  const result = await options?.onComment?.(
    {
      repository: { owner: "acme", name: "skills", fullName: "acme/skills" },
      conversation: { kind: "pull_request", number: 7, url: "" },
      payload: association === undefined ? {} : { comment: { author_association: association } },
      github: { getOctokit: async () => octokit },
    } as never,
    { ...mention, ...extra } as never,
  );
  return { woke: result !== null && result !== undefined, calls };
}

test("only people of the repository wake the bot with a comment", async () => {
  for (const association of ["OWNER", "MEMBER", "COLLABORATOR"]) {
    assert.equal((await wakes(association)).woke, true, association);
  }
  for (const association of ["NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "MANNEQUIN", "owner", 1, null]) {
    assert.equal((await wakes(association)).woke, false, String(association));
  }
});

test("an event without the association asks GitHub, and no answer means no", async () => {
  assert.equal((await wakes(undefined, "MEMBER")).woke, true);
  assert.equal((await wakes(undefined, "NONE")).woke, false);
  assert.equal((await wakes(undefined, undefined)).woke, false);
  assert.equal((await wakes(undefined, httpError(500))).woke, false);
  const inline = await wakes(undefined, "MEMBER", { path: "skills/a/SKILL.md" });
  assert.equal(inline.calls[0]?.method, "pulls.getReviewComment");
});

test("a comment that does not mention the bot never reaches GitHub", async () => {
  const { woke, calls } = await wakes(undefined, "MEMBER", { body: "nice work" });
  assert.equal(woke, false);
  assert.deepEqual(calls, []);
});

const prInput = {
  owner: "acme",
  repo: "skills",
  baseBranch: "main",
  weekKey: "2026-W51",
  title: "Weekly stocktake",
  body: "Findings of the week, with a checklist.",
  reportMarkdown: "# Report\n\nFindings of the week.",
  force: false,
};

test("the stocktake pull request only goes to the configured repository", async () => {
  for (const configured of [undefined, "", "acme/other", "evil/skills", "skills"]) {
    const restore = withEnv({ SKILLFORGE_GITHUB_REPO: configured });
    const { octokit, calls } = fakeOctokit({});
    const { ctx } = fakeContext({ octokit });
    try {
      await assert.rejects(async () => runTool(openStocktakePr, prInput, ctx), /SKILLFORGE_GITHUB_REPO/);
      assert.deepEqual(calls, [], "nothing may reach GitHub before the repository is checked");
    } finally {
      restore();
    }
  }
});

const BOT_REPORT_COMMIT = "chore(skills): weekly stocktake report 2026-W50";

function branchExists(files: string[], messages: string[] = [BOT_REPORT_COMMIT], totalCommits?: number) {
  return fakeOctokit({
    "pulls.list": () => [],
    "git.getRef": () => ({ object: { sha: "base-sha" } }),
    "git.createRef": () => {
      throw httpError(422);
    },
    "repos.compareCommitsWithBasehead": () => ({
      ahead_by: messages.length,
      total_commits: totalCommits ?? messages.length,
      commits: messages.map((message) => ({ commit: { message } })),
      files: files.map((filename) => ({ filename })),
    }),
    "git.updateRef": () => ({}),
    "repos.getContent": () => {
      throw httpError(404);
    },
    "repos.createOrUpdateFileContents": () => ({}),
    "pulls.create": () => ({ html_url: "https://example.test/9", number: 9, title: "t", created_at: "now" }),
  });
}

test("a leftover branch is reset only when it holds nothing but the bot's report", async () => {
  const restore = withEnv({ SKILLFORGE_GITHUB_REPO: "Acme/Skills" });
  try {
    const own = branchExists(["docs/stocktake-reports/2026-W51.md"]);
    const created = await runTool(openStocktakePr, prInput, fakeContext({ octokit: own.octokit }).ctx);
    assert.equal(created.created, true);
    assert.ok(own.calls.some((c) => c.method === "git.updateRef"));

    const shared = branchExists(["docs/stocktake-reports/2026-W51.md", "skills/a/SKILL.md"]);
    await assert.rejects(
      async () => runTool(openStocktakePr, prInput, fakeContext({ octokit: shared.octokit }).ctx),
      /somebody else/,
    );
    assert.ok(!shared.calls.some((c) => c.method === "git.updateRef"), "a person's commits must survive");
  } finally {
    restore();
  }
});

test("a person's edit of the report itself also stops the reset", async () => {
  const restore = withEnv({ SKILLFORGE_GITHUB_REPO: "Acme/Skills" });
  try {
    const report = ["docs/stocktake-reports/2026-W51.md"];
    for (const [why, branch] of [
      ["a person's commit", branchExists(report, [BOT_REPORT_COMMIT, "Fix a typo in the report"])],
      ["a comparison GitHub cut short", branchExists(report, [BOT_REPORT_COMMIT], 251)],
    ] as const) {
      await assert.rejects(
        async () => runTool(openStocktakePr, prInput, fakeContext({ octokit: branch.octokit }).ctx),
        /somebody else|cannot be checked/,
        why,
      );
      assert.ok(!branch.calls.some((c) => c.method === "git.updateRef"), why);
    }
  } finally {
    restore();
  }
});

function fakeSlack() {
  const posts: Array<Record<string, unknown>> = [];
  return {
    posts,
    slack: {
      chat: {
        postMessage: async (params: Record<string, unknown>) => {
          posts.push(params);
          return { ok: true, ts: "1.2" };
        },
      },
    },
  };
}

const digest = { summary: "Two skills changed this week.", weekKey: "2026-W51", force: false };

test("the digest only goes to the configured channel, whatever the model sends", async () => {
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF" });
  try {
    const { slack, posts } = fakeSlack();
    await runTool(postSlackDigest, { ...digest, channelId: "C0000EVIL" }, fakeContext({ slack }).ctx);
    assert.deepEqual(posts.map((p) => p.channel), ["C0000CONF"]);
  } finally {
    restore();
  }
});

test("the digest refuses a missing channel, a bad thread and every GitHub session", async () => {
  const { slack, posts } = fakeSlack();
  const unset = withEnv({ SKILLFORGE_SLACK_CHANNEL: undefined });
  await assert.rejects(async () => runTool(postSlackDigest, digest, fakeContext({ slack }).ctx), /SKILLFORGE_SLACK_CHANNEL/);
  unset();
  const restore = withEnv({ SKILLFORGE_SLACK_CHANNEL: "C0000CONF" });
  try {
    const schema = postSlackDigest.inputSchema as { safeParse: (v: unknown) => { success: boolean } };
    assert.equal(schema.safeParse({ ...digest, threadTs: "1718000000.000100" }).success, true);
    assert.equal(schema.safeParse({ ...digest, threadTs: "latest" }).success, false);
    for (const continuationKey of GITHUB_KEYS) {
      await assert.rejects(
        async () => runTool(postSlackDigest, digest, fakeContext({ slack, continuationKey }).ctx),
        /GitHub session/,
        continuationKey,
      );
    }
    assert.deepEqual(posts, []);
  } finally {
    restore();
  }
});

test("a consolidation pull request is never opened from a GitHub session", async () => {
  // The diff and the comments there are written by strangers, and this tool writes to the repository.
  const { octokit, calls } = fakeOctokit({});
  const restore = withEnv({ SKILLFORGE_GITHUB_REPO: "acme/skills" });
  try {
    for (const continuationKey of GITHUB_KEYS) {
      await assert.rejects(
        async () => runTool(openStocktakePr, prInput, fakeContext({ octokit, continuationKey }).ctx),
        /GitHub session/,
        continuationKey,
      );
    }
    assert.deepEqual(calls, []);
  } finally {
    restore();
  }
});

test("the team's private data stays out of GitHub sessions", async () => {
  // Proposals, names and usage counts could otherwise end up in a public review.
  for (const tool of [listPendingProposals, runStocktakeAudit]) {
    for (const continuationKey of GITHUB_KEYS) {
      await assert.rejects(async () => runTool(tool, {}, fakeContext({ continuationKey }).ctx), /GitHub session/);
    }
  }
});
