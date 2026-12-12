import {
  defaultGitHubAuth,
  githubChannel,
  shouldDispatchGitHubComment,
} from "@grok/agent-sdk/channels/github";

const SKILL_FILE_RE = /(^|\/)(skills\/|SKILL\.md$|SKILL-LOG\.md$)/;

export default githubChannel({
  botName: "skill-forge-steward",
  // Keep watched repositories out of source for portability: pass --repo on
  // `agent-sdk serve --cursor-events` or --cursor-events-repo on `deploy`.
  // `checks: true` opts the Cursor Account token up to `contents-write` so
  // human-approved `open_stocktake_pr` calls can create branches and commits.
  cursorAccount: true,
  checks: true,
  onPullRequest: async (ctx, pr) => {
    if (pr.draft) {
      return null;
    }
    if (
      pr.action !== "opened" &&
      pr.action !== "ready_for_review" &&
      pr.action !== "synchronize"
    ) {
      return null;
    }

    const octokit = await ctx.github.getOctokit();
    let touchesSkills = false;
    for await (const page of octokit.paginate.iterator(
      octokit.rest.pulls.listFiles,
      {
        owner: ctx.repository.owner,
        repo: ctx.repository.name,
        pull_number: pr.number,
        per_page: 100,
      },
    )) {
      if (page.data.some((f) => SKILL_FILE_RE.test(f.filename))) {
        touchesSkills = true;
        break;
      }
    }

    if (!touchesSkills) {
      return null;
    }

    return { auth: defaultGitHubAuth(ctx) };
  },
  onComment: (ctx, comment) => {
    if (comment.author?.type === "Bot") {
      return null;
    }
    if (
      !shouldDispatchGitHubComment({
        body: comment.body,
        author: comment.author,
        botName: "skill-forge-steward",
      })
    ) {
      return null;
    }
    return { auth: defaultGitHubAuth(ctx), admission: "coalesce" };
  },
});
