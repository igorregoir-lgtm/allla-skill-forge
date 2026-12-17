import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { isoWeekKey } from "../lib/engine.js";
import { assertConfiguredRepo, refuseInGitHubSession } from "../lib/policy.js";

function httpStatus(err: unknown): number | undefined {
  if (typeof err === "object" && err !== null && "status" in err) {
    const s = (err as { status?: unknown }).status;
    return typeof s === "number" ? s : undefined;
  }
  return undefined;
}

function isSafeRepoSegment(val: string): boolean {
  return (
    val !== "." &&
    val !== ".." &&
    !val.includes("..") &&
    !val.startsWith(".") &&
    !val.endsWith(".") &&
    !val.endsWith(".git")
  );
}

function isSafeBranchName(val: string): boolean {
  return (
    !val.startsWith("/") &&
    !val.endsWith("/") &&
    !val.startsWith(".") &&
    !val.endsWith(".") &&
    !val.includes("..") &&
    !val.includes("//") &&
    !val.includes("@{") &&
    !val.endsWith(".lock")
  );
}

/** The only commit the reset below may discard: the bot's own weekly report. */
const REPORT_COMMIT_RE = /^chore\(skills\): weekly stocktake report \d{4}-W\d{2}$/;
const reportCommitMessage = (week: string) => `chore(skills): weekly stocktake report ${week}`;

export default defineTool({
  description: prompt`
    Open a governed weekly skill-stocktake consolidation pull request in GitHub.
    Commits a Markdown stocktake report to a dedicated branch and opens a PR for
    human review. Requires explicit human approval before executing.
  `,
  effect: "write",
  needsApproval: true,
  inputSchema: z.object({
    owner: z
      .string()
      .regex(/^[A-Za-z0-9_.-]+$/, "Invalid GitHub owner")
      .refine(isSafeRepoSegment, "Unsafe GitHub owner segment")
      .describe("GitHub repository owner or organization."),
    repo: z
      .string()
      .regex(/^[A-Za-z0-9_.-]+$/, "Invalid GitHub repository name")
      .refine(isSafeRepoSegment, "Unsafe GitHub repository segment")
      .describe("GitHub repository name."),
    baseBranch: z
      .string()
      .regex(/^[A-Za-z0-9._/-]+$/, "Invalid branch name")
      .refine(isSafeBranchName, "Unsafe Git branch reference")
      .default("main")
      .describe("Target base branch for the pull request."),
    weekKey: z
      .string()
      .regex(/^\d{4}-W\d{2}$/, "Expected ISO week format YYYY-Www")
      .optional()
      .describe("ISO week key for branch naming and deduplication."),
    title: z
      .string()
      .min(8)
      .max(140)
      .describe("Concise pull request title."),
    body: z
      .string()
      .min(20)
      .max(8000)
      .describe("Markdown pull request description with findings and checklist."),
    reportMarkdown: z
      .string()
      .min(20)
      .max(40000)
      .describe("Markdown stocktake report written to docs/stocktake-reports/<week>.md."),
    force: z
      .boolean()
      .default(false)
      .describe("Bypass weekly KV cache if recreating a PR after a previous one was closed."),
  }),
  dryRunResult: ({ owner, repo, baseBranch, weekKey, title }) => {
    const week = weekKey ?? isoWeekKey();
    return {
      created: false,
      dryRun: true,
      deduplicated: false,
      repo: `${owner}/${repo}`,
      baseBranch,
      branch: `skill-forge/stocktake-${week}`,
      title,
      prUrl: null,
      prNumber: null,
    };
  },
  async execute(
    { owner, repo, baseBranch, weekKey, title, body, reportMarkdown, force },
    ctx,
  ) {
    // The diff and the comments of a GitHub session are written by strangers: nothing there may
    // lead to a write in the repository.
    refuseInGitHubSession("open_stocktake_pr", ctx.session.continuationKey);
    const week = weekKey ?? isoWeekKey();
    const branch = `skill-forge/stocktake-${week}`;
    const reportPath = `docs/stocktake-reports/${week}.md`;

    if (ctx.session.purpose === "eval") {
      return {
        created: false,
        reason: "eval",
        deduplicated: false,
        repo: `${owner}/${repo}`,
        baseBranch,
        branch,
        title,
        prUrl: null,
        prNumber: null,
      };
    }

    assertConfiguredRepo(owner, repo);
    const octokit = await ctx.host.github.getOctokit();
    const kvKey = `weekly-pr:${owner}/${repo}:${baseBranch}:${week}`;

    if (!force) {
      const cached = await ctx.host.kv.get(kvKey);
      if (cached && typeof cached === "object" && !Array.isArray(cached)) {
        const cachedNumber =
          typeof cached.prNumber === "number" ? cached.prNumber : null;
        if (cachedNumber !== null) {
          try {
            const livePr = await octokit.rest.pulls.get({
              owner,
              repo,
              pull_number: cachedNumber,
            });
            if (livePr.data.state === "open") {
              return {
                created: false,
                deduplicated: true,
                repo: `${owner}/${repo}`,
                baseBranch,
                branch,
                title: livePr.data.title,
                prUrl: livePr.data.html_url,
                prNumber: livePr.data.number,
              };
            }
          } catch (err: unknown) {
            if (httpStatus(err) !== 404) {
              throw err;
            }
          }
        }
      }
    }

    const openPrs = await octokit.rest.pulls.list({
      owner,
      repo,
      head: `${owner}:${branch}`,
      base: baseBranch,
      state: "open",
      per_page: 1,
    });
    if (openPrs.data.length > 0) {
      const existing = openPrs.data[0];
      await ctx.host.kv.put(kvKey, {
        prUrl: existing.html_url,
        prNumber: existing.number,
        title: existing.title,
        branch,
        baseBranch,
        createdAt: existing.created_at,
      });
      return {
        created: false,
        deduplicated: true,
        repo: `${owner}/${repo}`,
        baseBranch,
        branch,
        title: existing.title,
        prUrl: existing.html_url,
        prNumber: existing.number,
      };
    }

    const baseRef = await octokit.rest.git.getRef({
      owner,
      repo,
      ref: `heads/${baseBranch}`,
    });

    try {
      await octokit.rest.git.createRef({
        owner,
        repo,
        ref: `refs/heads/${branch}`,
        sha: baseRef.data.object.sha,
      });
    } catch (err: unknown) {
      if (httpStatus(err) !== 422) {
        throw err;
      }
      // Verify the branch truly already exists (rethrow other 422 errors), then reset to base SHA.
      await octokit.rest.git.getRef({
        owner,
        repo,
        ref: `heads/${branch}`,
      });
      // The reset below drops commits, so it only runs over the bot's own weekly report.
      const leftover = await octokit.rest.repos.compareCommitsWithBasehead({
        owner,
        repo,
        basehead: `${baseBranch}...${branch}`,
      });
      const files = leftover.data.files;
      const foreign = files?.find((f) => f.filename !== reportPath);
      if (foreign !== undefined || (files === undefined && leftover.data.ahead_by > 0)) {
        throw new Error(
          `Branch ${branch} has changes from somebody else (${foreign?.filename ?? "unknown files"}). Merge, move or delete it first.`,
        );
      }
      // A person may have edited the report itself: every commit must be the bot's own (T-37).
      const commits = leftover.data.commits ?? [];
      const total = leftover.data.total_commits ?? leftover.data.ahead_by;
      if (commits.length < total) {
        throw new Error(
          `Branch ${branch} has ${total} commits and GitHub listed ${commits.length}: it cannot be checked, so it is not reset. Merge, move or delete it first.`,
        );
      }
      const personal = commits.find((c) => !REPORT_COMMIT_RE.test(c.commit.message.trim()));
      if (personal !== undefined) {
        throw new Error(
          `Branch ${branch} has a commit from somebody else ("${personal.commit.message.split("\n")[0]}"). Merge, move or delete it first.`,
        );
      }
      await octokit.rest.git.updateRef({
        owner,
        repo,
        ref: `heads/${branch}`,
        sha: baseRef.data.object.sha,
        force: true,
      });
    }

    let existingFileSha: string | undefined;
    try {
      const fileResp = await octokit.rest.repos.getContent({
        owner,
        repo,
        path: reportPath,
        ref: branch,
      });
      if (!Array.isArray(fileResp.data) && "sha" in fileResp.data) {
        existingFileSha = fileResp.data.sha;
      }
    } catch (err: unknown) {
      if (httpStatus(err) !== 404) {
        throw err;
      }
    }

    await octokit.rest.repos.createOrUpdateFileContents({
      owner,
      repo,
      path: reportPath,
      branch,
      message: reportCommitMessage(week),
      content: Buffer.from(reportMarkdown, "utf-8").toString("base64"),
      ...(existingFileSha ? { sha: existingFileSha } : {}),
    });

    try {
      const pr = await octokit.rest.pulls.create({
        owner,
        repo,
        title,
        head: branch,
        base: baseBranch,
        body,
      });

      await ctx.host.kv.put(kvKey, {
        prUrl: pr.data.html_url,
        prNumber: pr.data.number,
        title: pr.data.title,
        branch,
        baseBranch,
        createdAt: pr.data.created_at,
      });

      return {
        created: true,
        deduplicated: false,
        repo: `${owner}/${repo}`,
        baseBranch,
        branch,
        title: pr.data.title,
        prUrl: pr.data.html_url,
        prNumber: pr.data.number,
      };
    } catch (err: unknown) {
      if (httpStatus(err) === 422) {
        const raced = await octokit.rest.pulls.list({
          owner,
          repo,
          head: `${owner}:${branch}`,
          base: baseBranch,
          state: "open",
          per_page: 1,
        });
        if (raced.data.length > 0) {
          const existing = raced.data[0];
          await ctx.host.kv.put(kvKey, {
            prUrl: existing.html_url,
            prNumber: existing.number,
            title: existing.title,
            branch,
            baseBranch,
            createdAt: existing.created_at,
          });
          return {
            created: false,
            deduplicated: true,
            repo: `${owner}/${repo}`,
            baseBranch,
            branch,
            title: existing.title,
            prUrl: existing.html_url,
            prNumber: existing.number,
          };
        }
      }
      throw err;
    }
  },
});
