import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import {
  resolveDataDir,
  resolveResultsPath,
  resolveStoreDir,
  runEngineScript,
} from "../lib/engine.js";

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
};

export default defineTool({
  description: prompt`
    Run Skill-Forge stocktake.py scan and quick-diff against a skills store.
    Returns inventory metrics, 7d/30d usage counts, oversized skills (>= 450
    lines), and skills changed since the last saved baseline.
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
  async execute({ storePath, dataDir, resultsPath }) {
    const store = resolveStoreDir(storePath);
    const resolvedData = resolveDataDir(dataDir);
    const resolvedResults = resultsPath ? resolveResultsPath(resultsPath) : undefined;

    const scanRes = await runEngineScript(
      "stocktake.py",
      ["scan", "--store", store, "--json"],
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
    const changedSkills = JSON.parse(diffRes.stdout) as string[];
    const oversizedSkills = skills
      .filter((s) => s.lines >= MAX_RECOMMENDED_LINES)
      .map((s) => ({ name: s.name, lines: s.lines }));
    const unused30d = skills
      .filter((s) => s.use_30d === 0)
      .map((s) => s.name);

    return {
      store,
      totalSkills: skills.length,
      changedCount: changedSkills.length,
      changedSkills,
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
      })),
    };
  },
});
