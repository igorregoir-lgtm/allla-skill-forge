import { prompt } from "@grok/agent-sdk";
import { parseGitHubPrContinuationKey } from "@grok/agent-sdk/channels/github";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";

export default defineTool({
  description: prompt`
    Post a review on the current GitHub pull request session after running
    skills_doctor and stocktake checks: request changes, or leave a comment.
    It never approves, because approval stays with a human reviewer. Bound to
    the session PR so it can never post to an unrelated pull request.
  `,
  effect: "write",
  inputSchema: z.object({
    verdict: z.enum(["request_changes", "comment"]),
    summary: z
      .string()
      .min(10)
      .max(6000)
      .describe("Concise Markdown review summary grounded in tool outputs."),
  }),
  dryRunResult: ({ verdict }) => ({
    posted: false,
    dryRun: true,
    verdict,
    pr: null,
  }),
  async execute({ verdict, summary }, ctx) {
    if (ctx.session.purpose === "eval") {
      return { posted: false, reason: "eval", verdict, pr: null };
    }

    const ref = parseGitHubPrContinuationKey(ctx.session.continuationKey ?? "");
    if (ref === undefined) {
      throw new Error(
        "submit_skill_pr_review requires an active GitHub pull request session.",
      );
    }

    const eventMap = {
      request_changes: "REQUEST_CHANGES",
      comment: "COMMENT",
    } as const;

    const octokit = await ctx.host.github.getOctokit(
      ref.host ? { host: ref.host } : undefined,
    );
    await octokit.rest.pulls.createReview({
      owner: ref.owner,
      repo: ref.repo,
      pull_number: ref.number,
      event: eventMap[verdict],
      body: summary,
    });

    return {
      posted: true,
      verdict,
      pr: `${ref.owner}/${ref.repo}#${ref.number}`,
    };
  },
});
