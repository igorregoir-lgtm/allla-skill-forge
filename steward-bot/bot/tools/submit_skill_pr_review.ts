import { prompt } from "@grok/agent-sdk";
import { parseGitHubPrContinuationKey } from "@grok/agent-sdk/channels/github";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { currentHeadSha, prDoctorKey, prRequestsKey } from "../lib/pr-skills.js";

type DoctorRecord = {
  headSha: string;
  state: string;
  skillCount: number;
  errorCount: number;
  warningCount: number;
  reason: string;
};

/** A change request of this bot that nobody has lifted yet. */
type OpenRequest = { id: number; headSha: string; doctorFailed: boolean };

function asObject(value: unknown): Record<string, unknown> | undefined {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

function httpStatus(err: unknown): unknown {
  return typeof err === "object" && err !== null ? (err as { status?: unknown }).status : undefined;
}

/** One line the model does not write: what doctor found, and on which commit. */
function doctorLine(d: DoctorRecord): string {
  const counts = `${d.skillCount} skill(s), ${d.errorCount} error(s), ${d.warningCount} warning(s)`;
  const label = d.state === "no_data" ? `not fully checked (${d.reason})` : d.state;
  return `**Skills doctor** at \`${d.headSha.slice(0, 7)}\`: ${label}. ${counts}.`;
}

export default defineTool({
  description: prompt`
    Post a review on the current GitHub pull request session: request changes,
    or leave a comment. It never approves, because approval stays with a human
    reviewer. Bound to the session PR so it can never post to an unrelated pull
    request, and to the commit that run_skills_doctor checked: call that tool
    first, and again after a new push. The doctor result is added to the review
    automatically. When doctor failed, the verdict must be request_changes. A
    comment on a new commit that doctor passes withdraws the change requests
    this bot left because doctor failed. A request made for any other reason
    stays until a person dismisses it.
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
    const headSha = await currentHeadSha(octokit, ref);
    const doctor = asObject(await ctx.host.kv.get(prDoctorKey(ref))) as DoctorRecord | undefined;
    if (doctor === undefined || doctor.headSha !== headSha) {
      throw new Error(
        `Call run_skills_doctor first: it has not checked the current head commit (${headSha.slice(0, 7)}).`,
      );
    }
    if (doctor.state === "failed" && verdict !== "request_changes") {
      throw new Error("Doctor found errors on this commit, so the verdict must be request_changes.");
    }

    const review = await octokit.rest.pulls.createReview({
      owner: ref.owner,
      repo: ref.repo,
      pull_number: ref.number,
      commit_id: headSha,
      event: eventMap[verdict],
      body: `${doctorLine(doctor)}\n\n${summary}`,
    });

    const stored = await ctx.host.kv.get(prRequestsKey(ref));
    let open = (Array.isArray(stored) ? stored : []) as OpenRequest[];
    const dismissed: number[] = [];
    if (verdict === "request_changes") {
      open = [...open, { id: review.data.id, headSha, doctorFailed: doctor.state === "failed" }];
    } else if (doctor.state === "ok" && open.every((r) => r.headSha !== headSha)) {
      // The bot cannot approve, so its old requests would block the pull request for good. It
      // lifts only what doctor can vouch for: a request that doctor caused, after a new commit
      // that doctor passes. The text of a pull request may talk the model into a kinder verdict,
      // and that must not lift a request made for a reason doctor cannot see.
      for (const { id } of open.filter((r) => r.doctorFailed)) {
        try {
          await octokit.rest.pulls.dismissReview({
            owner: ref.owner,
            repo: ref.repo,
            pull_number: ref.number,
            review_id: id,
            message: `Skills doctor passes at ${headSha.slice(0, 7)}. A human reviewer still has to approve.`,
          });
          dismissed.push(id);
        } catch (err: unknown) {
          // 404 and 422: the review is gone or was already dismissed. Anything else, such as
          // dismissal kept to administrators, leaves the request open for a person.
          if (httpStatus(err) !== 404 && httpStatus(err) !== 422) continue;
        }
        open = open.filter((r) => r.id !== id);
      }
    }
    if (open.length === 0) {
      await ctx.host.kv.delete(prRequestsKey(ref));
    } else {
      await ctx.host.kv.put(prRequestsKey(ref), open);
    }

    return {
      posted: true,
      verdict,
      pr: `${ref.owner}/${ref.repo}#${ref.number}`,
      headSha,
      dismissedReviews: dismissed,
      stillBlocking: open.map((r) => r.id),
    };
  },
});
