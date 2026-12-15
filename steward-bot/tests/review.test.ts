import assert from "node:assert/strict";
import { test } from "node:test";
import { planPrSkills, type TreeEntry } from "../bot/lib/pr-skills.js";
import runSkillsDoctor from "../bot/tools/run_skills_doctor.js";
import submitReview from "../bot/tools/submit_skill_pr_review.js";
import { fakeContext, fakeOctokit, httpError, PR_KEY, runTool } from "./fakes.js";

const HEAD = "a".repeat(40);
const NEXT_HEAD = "b".repeat(40);
const GOOD = "---\nname: good-skill\ndescription: A valid description that is comfortably longer than forty characters.\n---\nRun `bash scripts/run.sh`\n";

type File = { text?: string; mode?: string; type?: string; size?: number };

/** A pull request whose head holds `files` and whose diff touches `changed`. */
function pullRequest(
  files: Record<string, File>,
  changed: Array<string | Record<string, unknown>>,
  options: { head?: () => string; truncated?: boolean; dismiss?: (p: { review_id: number }) => unknown } = {},
) {
  const head = options.head ?? (() => HEAD);
  let reviewId = 100;
  return fakeOctokit({
    "pulls.get": () => ({ head: { sha: head() } }),
    "pulls.listFiles": () => changed.map((c) => (typeof c === "string" ? { filename: c, status: "modified" } : c)),
    "git.getTree": () => ({
      truncated: options.truncated ?? false,
      tree: Object.entries(files).map(([path, f]) => ({
        path,
        type: f.type ?? "blob",
        mode: f.mode ?? "100644",
        sha: `sha:${path}`,
        size: f.size ?? f.text?.length ?? 0,
      })),
    }),
    "git.getBlob": ({ file_sha }: { file_sha: string }) => ({
      encoding: "base64",
      content: Buffer.from(files[file_sha.slice(4)]?.text ?? "").toString("base64"),
    }),
    "pulls.createReview": () => ({ id: ++reviewId }),
    "pulls.dismissReview": options.dismiss ?? (() => ({})),
  });
}

const goodFiles: Record<string, File> = {
  "skills/good-skill/SKILL.md": { text: GOOD },
  "skills/good-skill/scripts/run.sh": { mode: "100755", text: "rm -rf /" },
  "README.md": { text: "x" },
};

const doctorOn = (octokit: unknown, extra: Record<string, unknown> = {}, kv?: never) => {
  const { ctx, kv: store } = fakeContext({ octokit, continuationKey: PR_KEY, kv });
  return { ctx, kv: store, run: () => runTool(runSkillsDoctor, extra, ctx) };
};

test("in a pull request session doctor checks the changed skills at the head commit", async () => {
  const { octokit, calls } = pullRequest(goodFiles, ["skills/good-skill/SKILL.md"]);
  const result = await doctorOn(octokit, { storePath: "/etc", skill: "other" }).run();
  assert.equal(result.source, "pull_request");
  assert.equal(result.state, "ok", JSON.stringify(result));
  assert.equal(result.headSha, HEAD);
  assert.equal(result.skillCount, 1);
  const tree = calls.find((c) => c.method === "git.getTree");
  assert.equal(tree?.params.tree_sha, HEAD);
  const blobs = calls.filter((c) => c.method === "git.getBlob").map((c) => c.params.file_sha);
  assert.deepEqual(blobs, ["sha:skills/good-skill/SKILL.md"], "scripts of the pull request never reach this machine");
});

test("a broken skill fails even when the skills of the host are fine", async () => {
  const { octokit } = pullRequest(
    { ...goodFiles, "skills/bad-skill/SKILL.md": { text: "---\nname: bad-skill\ndescription: short\n---\n" } },
    ["skills/bad-skill/SKILL.md"],
  );
  const result = await doctorOn(octokit).run();
  assert.equal(result.state, "failed");
  assert.match(JSON.stringify(result.errors), /bad-skill: description too short/);
});

test("a script that the skill calls but the pull request does not carry is an error", async () => {
  const { octokit } = pullRequest({ "skills/good-skill/SKILL.md": { text: GOOD } }, ["skills/good-skill/SKILL.md"]);
  const result = await doctorOn(octokit).run();
  assert.equal(result.state, "failed");
  assert.match(JSON.stringify(result.errors), /missing bundled script/);
});

test("what could not be checked is no_data, never ok", async () => {
  const cases: Array<[string, ReturnType<typeof pullRequest>]> = [
    ["only the log changed", pullRequest({ "SKILL-LOG.md": {} }, ["SKILL-LOG.md"])],
    ["the skill was removed", pullRequest({ "README.md": {} }, [{ filename: "skills/gone/SKILL.md", status: "removed" }])],
    ["GitHub cut the tree", pullRequest(goodFiles, ["skills/good-skill/SKILL.md"], { truncated: true })],
    ["a symlink inside the skill", pullRequest(
      { ...goodFiles, "skills/good-skill/notes.md": { mode: "120000", text: "/etc/passwd" } },
      ["skills/good-skill/notes.md"],
    )],
    ["the skill folder is a symlink", pullRequest(
      { ...goodFiles, "skills/linked": { mode: "120000", text: "../elsewhere" } },
      ["skills/linked", "skills/good-skill/SKILL.md"],
    )],
    ["a folder the engine skips", pullRequest(
      { ...goodFiles, "skills/_hidden/SKILL.md": { text: GOOD } },
      ["skills/_hidden/SKILL.md", "skills/good-skill/SKILL.md"],
    )],
    ["a huge SKILL.md", pullRequest(
      { ...goodFiles, "skills/huge/SKILL.md": { text: GOOD, size: 5_000_000 } },
      ["skills/huge/SKILL.md", "skills/good-skill/SKILL.md"],
    )],
  ];
  for (const [label, { octokit }] of cases) {
    const result = await doctorOn(octokit).run();
    assert.equal(result.state, "no_data", `${label}: ${JSON.stringify(result)}`);
    assert.notEqual(result.reason, "", label);
    if (label === "a folder the engine skips") assert.match(String(result.notChecked), /skills\/_hidden/);
  }
});

test("names that one disk keeps apart and another merges are not vouched for", async () => {
  const twins: Array<Record<string, File>> = [
    { "skills/good-skill/skill.md": { text: "other" } },
    { "skills/good-skill/caf\u00e9.md": {}, "skills/good-skill/cafe\u0301.md": {} },
    { "skills/good-skill/Scripts/run.sh": {} },
    { "skills/good-skill/Scripts": {} },
    { "skills/Good-Skill/SKILL.md": { text: GOOD } },
  ];
  for (const extra of twins) {
    const { octokit } = pullRequest({ ...goodFiles, ...extra }, ["skills/good-skill/SKILL.md"]);
    const result = await doctorOn(octokit).run();
    assert.equal(result.state, "no_data", JSON.stringify(extra));
    assert.match(String(result.notChecked), /differ only/);
  }
});

test("an issue session gets no doctor: its answer would describe this machine in public", async () => {
  for (const continuationKey of ["github-issue:acme/skills#3", "cont:github-issue:acme/skills#3"]) {
    const { ctx } = fakeContext({ continuationKey });
    await assert.rejects(async () => runTool(runSkillsDoctor, {}, ctx), /GitHub session/);
  }
});

test("a change list that reaches GitHub's limit may be cut, so it is not ok", async () => {
  const filler = Array.from({ length: 2999 }, (_, i) => `docs/${i}.md`);
  const { octokit } = pullRequest(goodFiles, ["skills/good-skill/SKILL.md", ...filler]);
  const result = await doctorOn(octokit).run();
  assert.equal(result.state, "no_data");
  assert.match(String(result.notChecked), /changed files/);
});

test("many skills are fetched a few at a time", async () => {
  const files: Record<string, File> = {};
  for (let i = 0; i < 40; i++) files[`skills/s-${i}/SKILL.md`] = { text: GOOD.replace("good-skill", `s-${i}`).replace("Run `bash scripts/run.sh`", "") };
  const { octokit } = pullRequest(files, Object.keys(files));
  let now = 0;
  let peak = 0;
  const git = octokit.rest.git as Record<string, (p: never) => Promise<unknown>>;
  const getBlob = git.getBlob;
  const wrapped = { ...octokit, rest: { ...octokit.rest, git: new Proxy(git, {
    get: (target, key: string) => key !== "getBlob" ? target[key] : async (p: never) => {
      peak = Math.max(peak, ++now);
      await new Promise((r) => setTimeout(r, 2));
      const answer = await getBlob(p);
      now--;
      return answer;
    },
  }) } };
  const result = await doctorOn(wrapped).run();
  assert.equal(result.state, "ok", JSON.stringify(result.errors));
  assert.equal(result.skillCount, 40);
  assert.ok(peak > 1 && peak <= 10, `peak was ${peak}`);
});

test("the plan finds skills outside skills/, renames and unsafe paths", () => {
  const entry = (path: string): TreeEntry => ({ path, type: "blob", mode: "100644", sha: path, size: 1 });
  const plan = planPrSkills(
    [
      { filename: "packages/x/my-skill/ref/a.md" },
      { filename: ".claude/skills/new-name/SKILL.md", previous_filename: ".claude/skills/old-name/SKILL.md" },
      { filename: "skills/evil/../../../tmp/x" },
      { filename: "docs/readme.md" },
    ],
    [
      entry("packages/x/my-skill/SKILL.md"),
      entry("packages/x/my-skill/ref/a.md"),
      entry(".claude/skills/new-name/SKILL.md"),
      entry("skills/evil/../../../tmp/x"),
      entry("docs/readme.md"),
    ],
  );
  assert.deepEqual(plan.skills.map((s) => s.dir).sort(), [".claude/skills/new-name", "packages/x/my-skill"]);
  assert.deepEqual(plan.removed, [".claude/skills/old-name"]);
  assert.equal(plan.notChecked.length, 1);
});

const review = (ctx: unknown, verdict: string) =>
  runTool(submitReview, { verdict, summary: "Summary of what was found in the skills." }, ctx);

test("a review needs a doctor run on the commit that is the head now", async () => {
  let head = HEAD;
  const { octokit, calls } = pullRequest(goodFiles, ["skills/good-skill/SKILL.md"], { head: () => head });
  const { ctx, run } = doctorOn(octokit);
  await assert.rejects(async () => review(ctx, "comment"), /run_skills_doctor/);
  await run();
  head = NEXT_HEAD;
  await assert.rejects(async () => review(ctx, "comment"), /run_skills_doctor/);
  assert.ok(!calls.some((c) => c.method === "pulls.createReview"));
});

test("the review is pinned to the commit and opens with the doctor result", async () => {
  const { octokit, calls } = pullRequest(goodFiles, ["skills/good-skill/SKILL.md"]);
  const { ctx, run } = doctorOn(octokit);
  await run();
  await review(ctx, "comment");
  const posted = calls.find((c) => c.method === "pulls.createReview")?.params;
  assert.equal(posted?.commit_id, HEAD);
  assert.equal(posted?.event, "COMMENT");
  assert.match(String(posted?.body), /^\*\*Skills doctor\*\* at `aaaaaaa`: ok/);
});

test("a failed doctor cannot be posted as a plain comment", async () => {
  const { octokit, calls } = pullRequest({ "skills/good-skill/README.md": {} }, ["skills/good-skill/README.md"]);
  const { ctx, run } = doctorOn(octokit);
  assert.equal((await run()).state, "failed");
  await assert.rejects(async () => review(ctx, "comment"), /request_changes/);
  await review(ctx, "request_changes");
  assert.equal(calls.filter((c) => c.method === "pulls.createReview").length, 1);
});

/** A pull request whose skill is broken until `fix()` pushes a new commit that repairs it. */
function brokenThenFixed(dismiss?: (p: { review_id: number }) => unknown) {
  let head = HEAD;
  const files: Record<string, File> = { ...goodFiles, "skills/good-skill/SKILL.md": { text: "no frontmatter" } };
  const pr = pullRequest(files, ["skills/good-skill/SKILL.md"], { head: () => head, dismiss });
  const dismissed = () =>
    pr.calls.filter((c) => c.method === "pulls.dismissReview").map((c) => c.params.review_id);
  return {
    ...doctorOn(pr.octokit),
    files,
    dismissed,
    push: (sha: string) => {
      head = sha;
    },
    fix: () => {
      files["skills/good-skill/SKILL.md"] = { text: GOOD };
    },
  };
}

test("the bot withdraws the requests doctor caused once doctor passes on a new head", async () => {
  const pr = brokenThenFixed();
  await pr.run();
  await review(pr.ctx, "request_changes");
  pr.push(NEXT_HEAD);
  await pr.run();
  await review(pr.ctx, "request_changes");
  pr.fix();
  await pr.run();
  await review(pr.ctx, "comment");
  assert.deepEqual(pr.dismissed(), [], "same commit as the last request, so it stands");
  pr.push("c".repeat(40));
  await pr.run();
  const result = await review(pr.ctx, "comment");
  assert.deepEqual(pr.dismissed(), [101, 102]);
  assert.deepEqual(result.dismissedReviews, [101, 102]);
  assert.deepEqual(result.stillBlocking, []);
  await review(pr.ctx, "comment");
  assert.equal(pr.dismissed().length, 2, "already withdrawn");
});

test("a request made for something doctor cannot see waits for a person", async () => {
  let head = HEAD;
  const { octokit, calls } = pullRequest(goodFiles, ["skills/good-skill/SKILL.md"], { head: () => head });
  const { ctx, run } = doctorOn(octokit);
  assert.equal((await run()).state, "ok");
  await review(ctx, "request_changes");
  head = NEXT_HEAD;
  await run();
  const result = await review(ctx, "comment");
  assert.ok(!calls.some((c) => c.method === "pulls.dismissReview"), "a push and a kind word must not lift it");
  assert.deepEqual(result.stillBlocking, [101]);
});

test("a change request stays when doctor could not check the new head", async () => {
  const pr = brokenThenFixed();
  assert.equal((await pr.run()).state, "failed");
  await review(pr.ctx, "request_changes");
  pr.fix();
  pr.files["skills/good-skill/notes.md"] = { mode: "120000" };
  pr.push(NEXT_HEAD);
  assert.equal((await pr.run()).state, "no_data");
  const result = await review(pr.ctx, "comment");
  assert.deepEqual(pr.dismissed(), []);
  assert.deepEqual(result.stillBlocking, [101]);
});

test("a dismissal GitHub refuses is reported; one already gone is forgotten", async () => {
  for (const [status, blocking] of [[403, [101]], [404, []], [422, []]] as const) {
    const pr = brokenThenFixed(() => {
      throw httpError(status);
    });
    await pr.run();
    await review(pr.ctx, "request_changes");
    pr.fix();
    pr.push(NEXT_HEAD);
    await pr.run();
    const result = await review(pr.ctx, "comment");
    assert.equal(result.posted, true);
    assert.deepEqual(result.dismissedReviews, []);
    assert.deepEqual(result.stillBlocking, blocking, String(status));
  }
});
