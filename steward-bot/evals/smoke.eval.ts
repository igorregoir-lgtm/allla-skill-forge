import { defineEval } from "@grok/agent-sdk/evals";

export default defineEval({
  tags: ["smoke"],
  description:
    "The steward audits a skills store using deterministic doctor and stocktake tools cleanly without firing external writes.",
  async test(t) {
    await t.send(
      "Run a quick skill stocktake and doctor check on the default skills store and report whether everything is healthy.",
    );
    t.succeeded();
    t.noFailedActions();
    t.calledTool("run_skills_doctor", { status: "completed" });
    t.calledTool("run_stocktake_audit", { status: "completed" });
    t.notCalledTool("open_stocktake_pr");
    t.notCalledTool("post_slack_digest");
  },
});
