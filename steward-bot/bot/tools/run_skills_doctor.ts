import { prompt } from "@grok/agent-sdk";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { resolveStoreDir, runEngineScript } from "../lib/engine.js";

const SUMMARY_RE =
  /skills_doctor:\s+(\d+)\s+skills\s+\((\d+)\s+errors,\s+(\d+)\s+warnings\)/;

export default defineTool({
  description: prompt`
    Run Skill-Forge skills_doctor.py against a skills store to validate YAML
    frontmatter, bundled local scripts, host CLI binaries, and symlinks.
  `,
  effect: "read",
  inputSchema: z.object({
    storePath: z
      .string()
      .optional()
      .describe("Optional path to a skills directory inside allowed Skill-Forge roots."),
    skill: z
      .string()
      .regex(/^[a-z0-9][a-z0-9-]*$/, "Skill slug must match [a-z0-9-]")
      .optional()
      .describe("Optional single skill slug to validate."),
    checkGlobals: z
      .boolean()
      .default(false)
      .describe("Check global tool symlink directories on the serving host."),
  }),
  async execute({ storePath, skill, checkGlobals }) {
    const store = resolveStoreDir(storePath);
    const args: string[] = ["--store", store];
    if (!checkGlobals) {
      args.push("--no-globals");
    }
    if (skill) {
      args.push("--skill", skill);
    }

    const res = await runEngineScript("skills_doctor.py", args, {
      storeDir: store,
    });
    const combined = [res.stdout, res.stderr].filter(Boolean).join("\n").trim();
    const lines = combined.split(/\r?\n/);
    const errors: string[] = [];
    const warnings: string[] = [];
    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith("[ERROR]")) {
        errors.push(trimmed.slice("[ERROR]".length).trim());
      } else if (trimmed.startsWith("[WARN]")) {
        warnings.push(trimmed.slice("[WARN]".length).trim());
      }
    }

    const match = SUMMARY_RE.exec(combined);
    if (res.exitCode !== 0 && !match && errors.length === 0) {
      throw new Error(
        `skills_doctor failed (exit ${res.exitCode}): ${combined || "unknown error"}`,
      );
    }

    const skillCount = match ? Number(match[1]) : 0;
    const errorCount = match ? Number(match[2]) : errors.length;
    const warningCount = match ? Number(match[3]) : warnings.length;

    return {
      ok: res.exitCode === 0,
      exitCode: res.exitCode,
      store,
      skillCount,
      errorCount,
      warningCount,
      errors,
      warnings,
      rawOutput: combined,
    };
  },
});
