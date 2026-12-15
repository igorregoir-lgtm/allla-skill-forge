import { prompt, type JsonObject } from "@grok/agent-sdk";
import { buildSlackAuthContext } from "@grok/agent-sdk/channels/slack";
import { supportsKvCas } from "@grok/agent-sdk/kv";
import { defineSchedule } from "@grok/agent-sdk/schedules";
import type { DoctorState } from "../lib/doctor.js";
import { isoWeekKey } from "../lib/engine.js";
import { STOCKTAKE_SEEN_KEY, toSeen, type SkillHash } from "../lib/seen.js";

type DoctorSummary = {
  state: DoctorState;
  skillCount: number;
  errorCount: number;
  warningCount: number;
};

type StocktakeSummary = {
  totalSkills: number;
  /** Null when there is no earlier report to compare with. */
  changedCount: number | null;
  changedSkills: string[];
  oversizedCount: number;
  skills: SkillHash[];
};

type ProposalSummary = {
  pending: number;
  acceptedUnapplied: number;
  unreadableCount?: number;
};

const CLAIM_TTL_MS = 30 * 60 * 1000;

export default defineSchedule({
  // Every Monday at 12:00 UTC
  cron: "0 12 * * 1",
  async run({ callTool, receive, host }) {
    const week = isoWeekKey();
    const runKey = `weekly-schedule:${week}`;
    const claimKey = `weekly-schedule-claim:${week}`;

    const existing = await host.kv.get(runKey);
    if (
      existing &&
      typeof existing === "object" &&
      !Array.isArray(existing) &&
      existing.status === "completed"
    ) {
      return;
    }

    let claimed = false;
    if (supportsKvCas(host.kv)) {
      const claimRes = await host.kv.putIfAbsent(claimKey, {
        startedAt: new Date().toISOString(),
      });
      if (!claimRes.ok) {
        const current = claimRes.current?.value;
        const startedAt =
          current &&
          typeof current === "object" &&
          !Array.isArray(current) &&
          typeof current.startedAt === "string"
            ? Date.parse(current.startedAt)
            : Number.NaN;
        if (!Number.isNaN(startedAt) && Date.now() - startedAt < CLAIM_TTL_MS) {
          return;
        }
        await host.kv.put(claimKey, { startedAt: new Date().toISOString() });
      }
      claimed = true;
    }

    try {
      const [doctorCall, stocktakeCall, proposalCall] = await Promise.all([
        callTool("run_skills_doctor", {}),
        callTool("run_stocktake_audit", {}),
        callTool("list_pending_proposals", {}),
      ]);

      const doctor = (doctorCall.isError ? null : doctorCall.result) as DoctorSummary | null;
      const stocktake = (stocktakeCall.isError ? null : stocktakeCall.result) as StocktakeSummary | null;
      const proposals = (proposalCall.isError ? null : proposalCall.result) as ProposalSummary | null;

      const hasFindings =
        doctorCall.isError ||
        stocktakeCall.isError ||
        proposalCall.isError ||
        (doctor !== null && (doctor.state !== "ok" || doctor.warningCount > 0)) ||
        (stocktake !== null && (stocktake.changedCount !== 0 || stocktake.oversizedCount > 0)) ||
        (proposals !== null &&
          (proposals.pending > 0 ||
            proposals.acceptedUnapplied > 0 ||
            (proposals.unreadableCount ?? 0) > 0));

      const doctorRecord: JsonObject = doctor
        ? {
            state: doctor.state,
            skills: doctor.skillCount,
            errors: doctor.errorCount,
            warnings: doctor.warningCount,
          }
        : { error: true };

      const stocktakeRecord: JsonObject = stocktake
        ? {
            total: stocktake.totalSkills,
            changed: stocktake.changedCount,
            oversized: stocktake.oversizedCount,
          }
        : { error: true };

      const proposalsRecord: JsonObject = proposals
        ? {
            pending: proposals.pending,
            acceptedUnapplied: proposals.acceptedUnapplied,
            unreadable: proposals.unreadableCount ?? 0,
          }
        : { error: true };

      const snapshot: JsonObject = {
        weekKey: week,
        ranAt: new Date().toISOString(),
        hasFindings,
        doctor: doctorRecord,
        stocktake: stocktakeRecord,
        proposals: proposalsRecord,
      };

      // Next week is compared with what this run saw. An audit that failed saw nothing.
      const rememberReported = async () => {
        if (stocktake !== null) {
          await host.kv.put(STOCKTAKE_SEEN_KEY, toSeen(stocktake.skills, new Date()));
        }
      };

      // Skip waking the model on completely clean weeks with no errors, changes, or proposals.
      if (!hasFindings) {
        await host.kv.put(runKey, { ...snapshot, status: "completed" });
        await rememberReported();
        return;
      }

      const slackChannelId = process.env.SKILLFORGE_SLACK_CHANNEL?.trim();
      if (!slackChannelId) {
        throw new Error(
          `Weekly stocktake (${week}) found actionable items, but SKILLFORGE_SLACK_CHANNEL is not set; leaving week unmarked for retry.`,
        );
      }

      const repoTarget = process.env.SKILLFORGE_GITHUB_REPO?.trim() ?? "";
      const client = await host.slack.getClient();
      const authInfo = await client.auth.test();
      const teamId =
        typeof authInfo.team_id === "string" && authInfo.team_id !== ""
          ? authInfo.team_id
          : undefined;

      const opener = await client.chat.postMessage({
        channel: slackChannelId,
        text: `Weekly Skill-Forge stocktake (${week}) found actionable items — starting Steward review in this thread.`,
      });

      if (opener.ok !== true || typeof opener.ts !== "string" || opener.ts === "") {
        throw new Error(
          `Slack chat.postMessage failed when starting weekly stocktake thread: ${typeof opener.error === "string" ? opener.error : "missing ok/ts"}`,
        );
      }

      const message = prompt`
        Weekly Skill-Forge Stocktake (${week})

        Preflight counts:
        - Doctor: ${doctor ? `${doctor.state}, ${doctor.skillCount} skills (${doctor.errorCount} errors, ${doctor.warningCount} warnings)` : "failed"}
        - Stocktake: ${stocktake ? `${stocktake.totalSkills} skills, ${stocktake.changedCount === null ? "no earlier report to compare with" : `${stocktake.changedCount} changed since the last report`}, ${stocktake.oversizedCount} oversized` : "failed"}
        - Proposals: ${proposals ? `${proposals.pending} pending, ${proposals.acceptedUnapplied} accepted-unapplied, ${proposals.unreadableCount ?? 0} unreadable file(s)` : "failed"}
        ${repoTarget ? `- Target GitHub repository: ${repoTarget}` : "- Target GitHub repository: unset (summarize in Slack without opening a PR unless asked)"}

        Re-verify with tools if needed, post a concise team summary in this thread,
        and if a target GitHub repository is configured and actionable changes exist,
        prepare one consolidation PR via open_stocktake_pr for human approval.
      `;

      const threadAuth = buildSlackAuthContext({
        channelId: slackChannelId,
        threadTs: opener.ts,
        ...(teamId ? { teamId } : {}),
      });

      await receive("slack", {
        message,
        auth: threadAuth,
        target: {
          channelId: slackChannelId,
          threadTs: opener.ts,
          ...(teamId ? { teamId } : {}),
        },
      });

      await host.kv.put(runKey, {
        ...snapshot,
        status: "completed",
        channelId: slackChannelId,
        threadTs: opener.ts,
      });
      await rememberReported();
    } finally {
      if (claimed) {
        await host.kv.delete(claimKey);
      }
    }
  },
});
