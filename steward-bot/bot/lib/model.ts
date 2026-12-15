/**
 * The model the steward runs on is configuration, not code (RF-35).
 *
 * The Agent SDK runs the agent loop at Cursor and calls the model this id names, so the id also picks
 * the model's vendor; there is no separate provider setting in the SDK. README, "Data and providers",
 * says what leaves the machine and to whom.
 */
export const DEFAULT_MODEL_ID = "grok-4.7";
const DEFAULT_PARAMS = [
  { id: "reasoning_effort", value: "high" },
  { id: "fast", value: "true" },
];
const PARAM_RE = /^([A-Za-z0-9_.-]+)=([^,=]+)$/;

export type ModelChoice = { id: string; params: Array<{ id: string; value: string }> };

/**
 * SKILLFORGE_MODEL picks the model; SKILLFORGE_MODEL_PARAMS ("key=value,key=value") sets its
 * parameters. The default model keeps its default parameters; another model gets only the ones given,
 * because parameters are model-specific. A malformed parameter list throws: guessing would run the
 * team's reviews on a setting nobody chose.
 */
export function modelChoice(env: Record<string, string | undefined> = process.env): ModelChoice {
  const id = env.SKILLFORGE_MODEL?.trim() || DEFAULT_MODEL_ID;
  const raw = env.SKILLFORGE_MODEL_PARAMS?.trim();
  if (!raw) {
    return { id, params: id === DEFAULT_MODEL_ID ? DEFAULT_PARAMS.map((p) => ({ ...p })) : [] };
  }
  const params = raw.split(",").map((pair) => {
    const m = PARAM_RE.exec(pair.trim());
    if (!m) {
      throw new Error(`SKILLFORGE_MODEL_PARAMS must be key=value pairs separated by commas; got "${pair.trim()}"`);
    }
    return { id: m[1]!, value: m[2]!.trim() };
  });
  return { id, params };
}
