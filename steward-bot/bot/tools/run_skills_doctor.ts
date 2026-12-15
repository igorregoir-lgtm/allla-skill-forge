import { prompt } from "@grok/agent-sdk";
import { parseGitHubPrContinuationKey } from "@grok/agent-sdk/channels/github";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { readDoctorRun } from "../lib/doctor.js";
import { resolveStoreDir, runEngineScript } from "../lib/engine.js";
import { refuseInGitHubSession } from "../lib/policy.js";
import { checkPullRequestSkills, prDoctorKey } from "../lib/pr-skills.js";

export default defineTool({
  description: prompt`
    Run Skill-Forge skills_doctor.py to validate YAML frontmatter, bundled local
    scripts, host CLI binaries, and symlinks. In a pull request session it checks
    the skills that pull request changes, at its head commit, and ignores every
    input. Elsewhere it checks the skills store of this host. Not available in
    GitHub issue sessions.

    Read "state": "ok" means checked and clean, "failed" means errors were found,
    and "no_data" means nothing was checked or part of it could not be ("reason"
    and "notChecked" say why). "no_data" is not a pass.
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
  async execute({ storePath, skill, checkGlobals }, ctx) {
    const pr = parseGitHubPrContinuationKey(ctx.session.continuationKey ?? "");
    if (pr !== undefined) {
      const octokit = await ctx.host.github.getOctokit(pr.host ? { host: pr.host } : undefined);
      const report = await checkPullRequestSkills(octokit, pr);
      await ctx.host.kv.put(prDoctorKey(pr), {
        headSha: report.headSha,
        state: report.state,
        skillCount: report.skillCount,
        errorCount: report.errorCount,
        warningCount: report.warningCount,
        reason: report.reason,
      });
      return { source: "pull_request", ...report };
    }

    // From here on the answer describes this machine, so an issue, which is public, gets none.
    refuseInGitHubSession("run_skills_doctor", ctx.session.continuationKey);
    const store = resolveStoreDir(storePath);
    const args: string[] = ["--store", store];
    args.push(checkGlobals ? "--ledger-counts-only" : "--no-globals");
    if (skill) {
      args.push("--skill", skill);
    }
    const report = readDoctorRun(await runEngineScript("skills_doctor.py", args, { storeDir: store }));
    return {
      source: "store",
      store,
      ...report,
      reason: report.state === "no_data" ? "doctor checked no skill" : "",
    };
  },
});
