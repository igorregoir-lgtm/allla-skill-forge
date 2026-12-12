import { defineAgent } from "@grok/agent-sdk";

export default defineAgent({
  name: "skill-forge-steward",
  description:
    "Team steward bot for Skill-Forge Kit: runs weekly skill stocktake and doctor audits, reviews skill PRs, posts Slack digests, and opens approval-gated consolidation pull requests.",
  model: {
    id: "grok-4.7",
    params: [
      { id: "reasoning_effort", value: "high" },
      { id: "fast", value: "true" },
    ],
  },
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
