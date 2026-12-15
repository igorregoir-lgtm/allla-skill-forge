import { randomUUID } from "node:crypto";
import type { JsonValue } from "@grok/agent-sdk";
import { supportsKvCas, type HostKvApi } from "@grok/agent-sdk/kv";

/** A held claim. `release` gives it up only while it is still this run's. */
export type HeldClaim = { release: () => Promise<void> };

function isStale(value: JsonValue | undefined, ttlMs: number, now: number): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return true;
  if (value.released === true) return true;
  const startedAt = typeof value.startedAt === "string" ? Date.parse(value.startedAt) : Number.NaN;
  return Number.isNaN(startedAt) || now - startedAt >= ttlMs;
}

/**
 * Takes `key` for one run, or returns null while another run holds it and has not gone stale.
 *
 * A claim older than `ttlMs`, or released, is taken over with a version check: two runs that both
 * find the same stale claim cannot both take it (RF-22, T-37). A store without compare-and-swap
 * cannot arbitrate, so there the claim is granted, as it always was; the SDK's hosted store has it.
 */
export async function claim(kv: HostKvApi, key: string, ttlMs: number): Promise<HeldClaim | null> {
  if (!supportsKvCas(kv)) return { release: async () => {} };
  const token = randomUUID();
  const mine = { token, startedAt: new Date().toISOString() };
  let attempt = await kv.putIfAbsent(key, mine);
  if (!attempt.ok) {
    const current = attempt.current;
    if (current === undefined) {
      attempt = await kv.putIfAbsent(key, mine); // deleted between the two calls: try once more
    } else if (isStale(current.value, ttlMs, Date.now())) {
      attempt = await kv.putIfVersion(key, mine, current.version);
    } else {
      return null;
    }
    if (!attempt.ok) return null;
  }
  const version = attempt.version;
  return {
    release: async () => {
      // A run that took the claim over since then moved the version, and keeps it.
      await kv.putIfVersion(key, { token, released: true, releasedAt: new Date().toISOString() }, version);
    },
  };
}
