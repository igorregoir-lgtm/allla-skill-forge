import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { resolveDataDir, runEngineScript } from "../lib/engine.js";
import { refuseInGitHubSession } from "../lib/policy.js";

const count = z.int().nonnegative();
const summary = z.object({
  total: count,
  pending: count,
  accepted_unapplied: count,
  accepted: count,
  rejected: count,
  unreadable: z.array(z.string()),
});

export default defineTool({
  description: prompt`
    Count proposals by status and report the number of unreadable files.
    Proposal details stay local. Not available in GitHub sessions.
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
    try {
      const res = await runEngineScript(
        "session_learning.py",
        ["--pending", "--json"],
        { dataDir: resolveDataDir(dataDir) },
      );
      const parsed = summary.parse(JSON.parse(res.stdout));
      // Unreadable files are outside the status counts and cause exit 1.
      const unreadableCount = parsed.unreadable.length;
      if (
        res.exitCode !== (unreadableCount > 0 ? 1 : 0) ||
        parsed.total !== parsed.pending + parsed.accepted + parsed.rejected ||
        parsed.accepted_unapplied > parsed.accepted
      ) {
        throw new Error("Inconsistent summary");
      }
      // The local JSON also contains personal decisions and proposal titles.
      return {
        total: parsed.total,
        pending: parsed.pending,
        acceptedUnapplied: parsed.accepted_unapplied,
        accepted: parsed.accepted,
        rejected: parsed.rejected,
        unreadableCount,
      };
    } catch {
      // Raw engine errors, including validation failures, can contain private paths or text.
      throw new Error("Could not verify proposal counts. Check the local Skill-Forge queue and engine configuration.");
    }
  },
});
