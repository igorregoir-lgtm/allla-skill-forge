import { createMemoryKv } from "@grok/agent-sdk/kv";

/** Records every call by method name, so a test can assert what did and did not happen. */
export type Calls = Array<{ method: string; params: Record<string, unknown> }>;

type Handler = (params: never) => unknown;

/** A fake Octokit: only the methods given exist, and anything else fails loudly. */
export function fakeOctokit(handlers: Record<string, Handler>) {
  const calls: Calls = [];
  const group = (name: string) =>
    new Proxy(
      {},
      {
        get: (_target, method: string) => {
          const key = `${name}.${method}`;
          return async (params: Record<string, unknown>) => {
            calls.push({ method: key, params });
            const handler = handlers[key];
            if (!handler) throw new Error(`unexpected GitHub call: ${key}`);
            return { data: await handler(params as never) };
          };
        },
      },
    );
  const rest = { pulls: group("pulls"), git: group("git"), repos: group("repos"), issues: group("issues") };
  const paginate = async (
    fn: (params: Record<string, unknown>) => Promise<{ data: unknown }>,
    params: Record<string, unknown>,
  ) => (await fn(params)).data;
  return { octokit: { rest, paginate }, calls };
}

export function httpError(status: number): Error {
  return Object.assign(new Error(`HTTP ${status}`), { status });
}

export const PR_KEY = "github-pr:acme/skills#7";
/** Every form of session that GitHub text can open. */
export const GITHUB_KEYS = [PR_KEY, `cont:${PR_KEY}`, "github-issue:acme/skills#3", "cont:github-issue:acme/skills#3"];

export function fakeContext(options: {
  octokit?: unknown;
  continuationKey?: string;
  slack?: unknown;
  kv?: ReturnType<typeof createMemoryKv>;
}) {
  const kv = options.kv ?? createMemoryKv();
  return {
    kv,
    ctx: {
      session: { purpose: "turn", continuationKey: options.continuationKey },
      host: {
        kv,
        github: { getOctokit: async () => options.octokit },
        slack: { getClient: async () => options.slack },
      },
    } as never,
  };
}

/** Sets environment variables for one test and returns the function that restores them. */
export function withEnv(values: Record<string, string | undefined>): () => void {
  const before = new Map(Object.keys(values).map((k) => [k, process.env[k]]));
  for (const [k, v] of Object.entries(values)) {
    if (v === undefined) delete process.env[k];
    else process.env[k] = v;
  }
  return () => {
    for (const [k, v] of before) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  };
}

/** Runs a tool the way the runtime does after approval: validated input, then execute. */
export async function runTool(
  tool: unknown,
  input: Record<string, unknown>,
  ctx: unknown,
): Promise<Record<string, unknown>> {
  const t = tool as {
    inputSchema: { parse: (value: unknown) => unknown };
    execute: (input: unknown, ctx: unknown) => unknown;
  };
  return (await t.execute(t.inputSchema.parse(input), ctx)) as Record<string, unknown>;
}
