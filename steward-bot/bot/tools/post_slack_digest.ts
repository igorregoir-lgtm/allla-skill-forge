import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { claim } from "../lib/claim.js";
import { isoWeekKey } from "../lib/engine.js";
import { configuredSlackChannel, refuseInGitHubSession } from "../lib/policy.js";

/** Long enough for one Slack post; a claim older than this was left by a run that died. */
const POSTING_TTL_MS = 5 * 60 * 1000;

export default defineTool({
  description: prompt`
    Post a weekly or on-demand skill stocktake digest to the team's Slack
    channel, the one set in SKILLFORGE_SLACK_CHANNEL. There is no other target.
    Not available in GitHub sessions.
    Deduplicates by ISO week in durable host KV. force posts the week again, when a
    human asks for a repost, but never while another post of the same week is going out.
  `,
  // Repeatable when deduplicated; non-idempotent write when force bypasses KV dedupe.
  effect: ({ force }) => (force ? "write" : "idempotent"),
  inputSchema: z.object({
    weekKey: z
      .string()
      .regex(/^\d{4}-W\d{2}$/, "Expected ISO week format YYYY-Www")
      .optional()
      .describe("ISO week key used for idempotency. Defaults to current UTC week."),
    summary: z
      .string()
      .min(10)
      .max(3500)
      .describe("Concise Slack mrkdwn summary of doctor, stocktake, and proposal findings."),
    threadTs: z
      .string()
      .regex(/^\d+\.\d+$/, "Expected a Slack thread timestamp such as 1718000000.000100")
      .optional()
      .describe("Optional Slack thread timestamp to reply inside."),
    force: z
      .boolean()
      .default(false)
      .describe("Bypass weekly deduplication when a human explicitly requests a repost."),
  }),
  dryRunResult: ({ weekKey }) => ({
    posted: false,
    dryRun: true,
    deduplicated: false,
    channelId: process.env.SKILLFORGE_SLACK_CHANNEL ?? "unset",
    weekKey: weekKey ?? isoWeekKey(),
    ts: null,
  }),
  async execute({ weekKey, summary, threadTs, force }, ctx) {
    const week = weekKey ?? isoWeekKey();

    if (ctx.session.purpose === "eval") {
      return {
        posted: false,
        reason: "eval",
        deduplicated: false,
        channelId: "eval-channel",
        weekKey: week,
        ts: null,
      };
    }

    refuseInGitHubSession("post_slack_digest", ctx.session.continuationKey);
    const resolvedChannel = configuredSlackChannel();

    const kvKey = `weekly-digest:${resolvedChannel}:${week}`;
    const alreadyPosted = async () => {
      const existing = await ctx.host.kv.get(kvKey);
      if (existing && typeof existing === "object" && !Array.isArray(existing)) {
        return { posted: false, deduplicated: true, channelId: resolvedChannel, weekKey: week,
          ts: typeof existing.ts === "string" ? existing.ts : null };
      }
      return null;
    };
    if (!force) {
      const earlier = await alreadyPosted();
      if (earlier) return earlier;
    }

    // One post of a week at a time, forced or not (T-37): a second call while the first is still
    // going out gets the week's existing digest, or nothing, but never a second message.
    const held = await claim(ctx.host.kv, `${kvKey}:posting`, POSTING_TTL_MS);
    if (!held) {
      return { posted: false, deduplicated: true, inProgress: true, channelId: resolvedChannel, weekKey: week, ts: null };
    }
    let resp;
    try {
      if (!force) {
        const raced = await alreadyPosted();
        if (raced) return raced;
      }
      const client = await ctx.host.slack.getClient();
      resp = await client.chat.postMessage({
        channel: resolvedChannel,
        text: summary,
        ...(threadTs ? { thread_ts: threadTs } : {}),
      });

      if (resp.ok !== true || typeof resp.ts !== "string" || resp.ts === "") {
        throw new Error(
          `Slack chat.postMessage failed: ${typeof resp.error === "string" ? resp.error : "missing ok/ts"}`,
        );
      }

      await ctx.host.kv.put(kvKey, {
        channelId: resolvedChannel,
        weekKey: week,
        ts: resp.ts,
        postedAt: new Date().toISOString(),
      });
    } finally {
      await held.release();
    }

    return {
      posted: true,
      deduplicated: false,
      channelId: resolvedChannel,
      weekKey: week,
      ts: resp.ts,
    };
  },
});
