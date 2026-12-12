import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { isoWeekKey } from "../lib/engine.js";

export default defineTool({
  description: prompt`
    Post a weekly or on-demand skill stocktake digest to a Slack channel.
    Deduplicates by ISO week in durable host KV unless force is true.
  `,
  // Repeatable when deduplicated; non-idempotent write when force bypasses KV dedupe.
  effect: ({ force }) => (force ? "write" : "idempotent"),
  inputSchema: z.object({
    channelId: z
      .string()
      .regex(/^[CGD][A-Z0-9]{6,}$/, "Expected a Slack channel ID (C..., G..., or D...)")
      .optional()
      .describe("Target Slack channel ID. Defaults to SKILLFORGE_SLACK_CHANNEL."),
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
      .optional()
      .describe("Optional Slack thread timestamp to reply inside."),
    force: z
      .boolean()
      .default(false)
      .describe("Bypass weekly deduplication when a human explicitly requests a repost."),
  }),
  dryRunResult: ({ channelId, weekKey }) => ({
    posted: false,
    dryRun: true,
    deduplicated: false,
    channelId: channelId ?? process.env.SKILLFORGE_SLACK_CHANNEL ?? "unset",
    weekKey: weekKey ?? isoWeekKey(),
    ts: null,
  }),
  async execute({ channelId, weekKey, summary, threadTs, force }, ctx) {
    const resolvedChannel =
      channelId ?? process.env.SKILLFORGE_SLACK_CHANNEL?.trim();
    const week = weekKey ?? isoWeekKey();

    if (ctx.session.purpose === "eval") {
      return {
        posted: false,
        reason: "eval",
        deduplicated: false,
        channelId: resolvedChannel ?? "eval-channel",
        weekKey: week,
        ts: null,
      };
    }

    if (!resolvedChannel) {
      throw new Error(
        "Missing Slack channelId: pass channelId or configure SKILLFORGE_SLACK_CHANNEL.",
      );
    }

    const kvKey = `weekly-digest:${resolvedChannel}:${week}`;
    if (!force) {
      const existing = await ctx.host.kv.get(kvKey);
      if (existing && typeof existing === "object" && !Array.isArray(existing)) {
        const tsVal = typeof existing.ts === "string" ? existing.ts : null;
        return {
          posted: false,
          deduplicated: true,
          channelId: resolvedChannel,
          weekKey: week,
          ts: tsVal,
        };
      }
    }

    const client = await ctx.host.slack.getClient();
    const resp = await client.chat.postMessage({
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

    return {
      posted: true,
      deduplicated: false,
      channelId: resolvedChannel,
      weekKey: week,
      ts: resp.ts,
    };
  },
});
