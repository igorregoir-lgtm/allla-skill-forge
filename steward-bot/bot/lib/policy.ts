/**
 * Who may wake the bot and where it may write. These limits live in code, not in the
 * prompt, because the bot reads pull requests and comments written by strangers.
 */

const TRUSTED_ASSOCIATIONS = new Set(["OWNER", "MEMBER", "COLLABORATOR"]);

/** GitHub's `author_association` of people who belong to the repository. Anything else is no. */
export function isTrustedAssociation(value: unknown): boolean {
  return typeof value === "string" && TRUSTED_ASSOCIATIONS.has(value);
}

/** The association carried by a comment webhook, or undefined when the event has none. */
export function commentAssociation(payload: unknown): unknown {
  if (typeof payload !== "object" || payload === null) return undefined;
  const comment = (payload as { comment?: unknown }).comment;
  if (typeof comment !== "object" || comment === null) return undefined;
  return (comment as { author_association?: unknown }).author_association;
}

/**
 * Throws in a session opened from GitHub, whether a pull request or an issue. The text there is
 * written by strangers and the answers are public, so the team's Slack and the team's private
 * data stay out of reach.
 */
export function refuseInGitHubSession(tool: string, continuationKey: string | null | undefined): void {
  if (/^(?:cont:)?github-/.test(continuationKey ?? "")) {
    throw new Error(`${tool} is not available in a GitHub session.`);
  }
}

/** Throws unless owner/repo is the one repository the operator configured. */
export function assertConfiguredRepo(owner: string, repo: string): void {
  const configured = process.env.SKILLFORGE_GITHUB_REPO?.trim() ?? "";
  if (configured === "" || configured.toLowerCase() !== `${owner}/${repo}`.toLowerCase()) {
    throw new Error(
      `Refusing to write to ${owner}/${repo}: SKILLFORGE_GITHUB_REPO is ${configured === "" ? "not set" : configured}.`,
    );
  }
}

/** The one Slack channel the operator configured. */
export function configuredSlackChannel(): string {
  const channel = process.env.SKILLFORGE_SLACK_CHANNEL?.trim() ?? "";
  if (channel === "") {
    throw new Error("SKILLFORGE_SLACK_CHANNEL is not set: there is no channel to post to.");
  }
  return channel;
}
