import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import {
  resolveDataDir,
  resolveResultsPath,
  resolveStoreDir,
  runEngineScript,
} from "../lib/engine.js";
import { refuseInGitHubSession } from "../lib/policy.js";
import { changedSince, readSeen, STOCKTAKE_SEEN_KEY } from "../lib/seen.js";

const MAX_RECOMMENDED_LINES = 450;

type ScannedSkill = {
  name: string;
  dir: string;
  path: string;
  mtime: string;
  lines: number;
  use_7d: number;
  use_30d: number;
  description: string;
  sha256: string;
};

export default defineTool({
  description: prompt`
    Run Skill-Forge stocktake.py scan and quick-diff against a skills store.
    Returns inventory metrics, 7d/30d usage counts, oversized skills (>= 450
    lines), skills changed since the last weekly report ("changedSkills"), and
    skills waiting for a person's verdict ("awaitingVerdict"). A null
    "changedCount" means there is no earlier report to compare with. Not
    available in GitHub sessions.
  `,
  effect: "read",
  inputSchema: z.object({
    storePath: z
      .string()
      .optional()
      .describe("Optional path to a skills directory inside allowed Skill-Forge roots."),
    dataDir: z
      .string()
      .optional()
      .describe("Optional Skill-Forge data directory containing stocktake-results.json."),
    resultsPath: z
      .string()
      .optional()
      .describe("Optional explicit path to stocktake-results.json inside allowed Skill-Forge roots."),
  }),
  async execute({ storePath, dataDir, resultsPath }, ctx) {
    refuseInGitHubSession("run_stocktake_audit", ctx.session.continuationKey);
    const store = resolveStoreDir(storePath);
    const resolvedData = resolveDataDir(dataDir);
    const resolvedResults = resultsPath ? resolveResultsPath(resultsPath) : undefined;

    const scanRes = await runEngineScript(
      "stocktake.py",
      ["scan", "--store", store, "--json", "--hash"],
      { storeDir: store, dataDir: resolvedData },
    );
    if (scanRes.exitCode !== 0) {
      throw new Error(
        `stocktake scan failed (exit ${scanRes.exitCode}): ${scanRes.stderr.trim() || scanRes.stdout.trim()}`,
      );
    }

    const diffArgs = ["quick-diff", "--store", store];
    if (resolvedResults) {
      diffArgs.push("--results", resolvedResults);
    }
    const diffRes = await runEngineScript("stocktake.py", diffArgs, {
      storeDir: store,
      dataDir: resolvedData,
    });
    if (diffRes.exitCode !== 0) {
      throw new Error(
        `stocktake quick-diff failed (exit ${diffRes.exitCode}): ${diffRes.stderr.trim() || diffRes.stdout.trim()}`,
      );
    }

    const skills = JSON.parse(scanRes.stdout) as ScannedSkill[];
    const awaitingVerdict = JSON.parse(diffRes.stdout) as string[];
    // The report covers the default store, so any other one has nothing to be compared with.
    const seen = storePath ? undefined : readSeen(await ctx.host.kv.get(STOCKTAKE_SEEN_KEY));
    const changedSkills = seen === undefined ? [] : changedSince(seen, skills);
    const oversizedSkills = skills
      .filter((s) => s.lines >= MAX_RECOMMENDED_LINES)
      .map((s) => ({ name: s.name, lines: s.lines }));
    const unused30d = skills
      .filter((s) => s.use_30d === 0)
      .map((s) => s.name);

    return {
      store,
      totalSkills: skills.length,
      changedCount: seen === undefined ? null : changedSkills.length,
      changedSkills,
      lastReportAt: seen?.reportedAt ?? null,
      awaitingVerdictCount: awaitingVerdict.length,
      awaitingVerdict: awaitingVerdict.slice(0, 25),
      oversizedCount: oversizedSkills.length,
      oversizedSkills,
      unused30dCount: unused30d.length,
      unused30d: unused30d.slice(0, 25),
      skills: skills.map((s) => ({
        name: s.name,
        lines: s.lines,
        use_7d: s.use_7d,
        use_30d: s.use_30d,
        mtime: s.mtime,
        sha256: s.sha256,
      })),
    };
  },
});
