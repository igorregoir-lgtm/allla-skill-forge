import {
  defaultGitHubAuth,
  githubChannel,
  shouldDispatchGitHubComment,
  type GitHubComment,
  type GitHubEventContext,
} from "@grok/agent-sdk/channels/github";
import { commentAssociation, isTrustedAssociation } from "../lib/policy.js";

const SKILL_FILE_RE = /(^|\/)(skills\/|SKILL\.md$|SKILL-LOG\.md$)/;

/**
 * True only when GitHub says the author belongs to the repository. The webhook carries the
 * association; when an event arrives without it, the comment is read back from GitHub. If
 * that fails too, the answer is no.
 */
async function isFromRepositoryPeople(
  ctx: GitHubEventContext,
  comment: GitHubComment,
): Promise<boolean> {
  const carried = commentAssociation(ctx.payload);
  if (carried !== undefined) {
    return isTrustedAssociation(carried);
  }
  try {
    const octokit = await ctx.github.getOctokit();
    const target = {
      owner: ctx.repository.owner,
      repo: ctx.repository.name,
      comment_id: comment.id,
    };
    const fetched =
      comment.path === undefined
        ? await octokit.rest.issues.getComment(target)
        : await octokit.rest.pulls.getReviewComment(target);
    return isTrustedAssociation(fetched.data.author_association);
  } catch {
    return false;
  }
}

export default githubChannel({
  botName: "skill-forge-steward",
  // Keep watched repositories out of source for portability: pass --repo on
  // `agent-sdk serve --cursor-events` or --cursor-events-repo on `deploy`.
  // `checks: true` opts the Cursor Account token up to `contents-write` so
  // human-approved `open_stocktake_pr` calls can create branches and commits.
  // Those calls come from the weekly Slack thread: the tool refuses a session opened from GitHub.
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
  onComment: async (ctx, comment) => {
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
    // Anyone on GitHub can comment on a public repository; only its own people give orders.
    if (!(await isFromRepositoryPeople(ctx, comment))) {
      return null;
    }
    return { auth: defaultGitHubAuth(ctx), admission: "coalesce" };
  },
});
