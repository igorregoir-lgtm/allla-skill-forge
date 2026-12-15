import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { resolveDataDir, runEngineScript } from "../lib/engine.js";
import { refuseInGitHubSession } from "../lib/policy.js";

type PendingSummary = {
  total: number;
  pending: number;
  accepted_unapplied: number;
  accepted: number;
  rejected: number;
  items: Array<{
    slug: string;
    kind: string;
    skill: string;
    title: string;
    status: string;
  }>;
  unreadable?: string[];
};

export default defineTool({
  description: prompt`
    List pending and accepted-but-unapplied skill improvement proposals from
    Skill-Forge session_learning.py. Not available in GitHub sessions.
  `,
  effect: "read",
  inputSchema: z.object({
    dataDir: z
      .string()
      .optional()
      .describe("Optional Skill-Forge state/data directory."),
  }),
  async execute({ dataDir }, ctx) {
    refuseInGitHubSession("list_pending_proposals", ctx.session.continuationKey);
    const resolvedData = resolveDataDir(dataDir);
    const res = await runEngineScript(
      "session_learning.py",
      ["--pending", "--json"],
      { dataDir: resolvedData },
    );
    // Exit code 1 with a JSON summary means some proposal files could not be read. The
    // counts still hold for the readable ones, so report the damage instead of failing blind.
    let parsed: PendingSummary | undefined;
    if (res.exitCode === 0 || res.exitCode === 1) {
      try {
        parsed = JSON.parse(res.stdout) as PendingSummary;
      } catch {
        parsed = undefined;
      }
    }
    if (parsed === undefined || typeof parsed.total !== "number") {
      throw new Error(
        `session_learning --pending failed (exit ${res.exitCode}): ${res.stderr.trim() || res.stdout.trim()}`,
      );
    }
    const unreadable = Array.isArray(parsed.unreadable) ? parsed.unreadable : [];
    return {
      dataDir: resolvedData,
      total: parsed.total,
      pending: parsed.pending,
      acceptedUnapplied: parsed.accepted_unapplied,
      accepted: parsed.accepted,
      rejected: parsed.rejected,
      items: parsed.items,
      unreadableCount: unreadable.length,
      unreadable,
    };
  },
});
