import { defineAgent } from "@grok/agent-sdk";
import { modelChoice } from "./lib/model.js";

export default defineAgent({
  name: "skill-forge-steward",
  description:
    "Team steward bot for Skill-Forge Kit: runs weekly skill stocktake and doctor audits, reviews skill PRs, posts Slack digests, and opens approval-gated consolidation pull requests.",
  // SKILLFORGE_MODEL and SKILLFORGE_MODEL_PARAMS; README, "Data and providers", says where calls go.
  model: modelChoice(),
  // Read-only harness tools (Agent SDK automatically adds "mcp" for bot/tools/*).
  tools: ["read", "grep", "glob", "ls"],
  // Isolate local turns because PR diffs, comments, and Slack threads are untrusted input.
  local: {
    sandbox: true,
  },
  concurrency: {
    maxRunningTurns: 3,
  },
});
