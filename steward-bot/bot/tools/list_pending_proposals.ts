import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { resolveDataDir, runEngineScript } from "../lib/engine.js";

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
};

export default defineTool({
  description: prompt`
    List pending and accepted-but-unapplied skill improvement proposals from
    Skill-Forge session_learning.py.
  `,
  effect: "read",
  inputSchema: z.object({
    dataDir: z
      .string()
      .optional()
      .describe("Optional Skill-Forge state/data directory."),
  }),
  async execute({ dataDir }) {
    const resolvedData = resolveDataDir(dataDir);
    const res = await runEngineScript(
      "session_learning.py",
      ["--pending", "--json"],
      { dataDir: resolvedData },
    );
    if (res.exitCode !== 0) {
      throw new Error(
        `session_learning --pending failed (exit ${res.exitCode}): ${res.stderr.trim() || res.stdout.trim()}`,
      );
    }
    const parsed = JSON.parse(res.stdout) as PendingSummary;
    return {
      dataDir: resolvedData,
      total: parsed.total,
      pending: parsed.pending,
      acceptedUnapplied: parsed.accepted_unapplied,
      accepted: parsed.accepted,
      rejected: parsed.rejected,
      items: parsed.items,
    };
  },
});
