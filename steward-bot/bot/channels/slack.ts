import { slackChannel } from "@grok/agent-sdk/channels/slack";

export default slackChannel({
  // Reads SKILLFORGE_SLACK_BOT_TOKEN + SKILLFORGE_SLACK_APP_TOKEN so this bot
  // never collides with other Slack agents running on the same host.
  envPrefix: "SKILLFORGE",
  // Surfaces Approve / Deny Block Kit cards in Slack for needsApproval tools
  // (such as open_stocktake_pr).
  toolApprovals: true,
  reply: {
    mode: "post",
    status: {
      reasoning: true,
      tools: true,
      idle: [
        "Auditing skills store...",
        "Checking stocktake diff...",
        "Reviewing pending proposals...",
      ],
    },
  },
  toolLabels: {
    run_skills_doctor: "Running skills doctor",
    run_stocktake_audit: "Running stocktake audit",
    list_pending_proposals: "Checking pending proposals",
    post_slack_digest: "Posting Slack digest",
    open_stocktake_pr: "Opening stocktake pull request",
    submit_skill_pr_review: "Submitting PR review",
  },
});
