import { randomBytes } from "node:crypto";

/**
 * Fail closed on signing secrets.
 *
 * A public package must never ship a usable signing secret. `"supersecret"`
 * shipped as the JWT/cookie fallback means every deployment that forgets the
 * env var signs tokens with a string anyone can read on GitHub — so a
 * placeholder is treated as "not set":
 *
 *   - production (NODE_ENV === "production"): throw, naming the variable;
 *   - development: log one warning and use a random per-boot value.
 *
 * The dev value is memoised PER VARIABLE: the Payload config secret and the
 * captcha HMAC secret are the same variable read from different modules, so a
 * fresh random per call would make every captcha token fail verification.
 */

const REJECTED_LITERALS = new Set(["supersecret", "supersecret-dev-only", "change-me"]);
const REJECTED_PREFIXES = ["change-me", "dev-"];

const devFallbacks = new Map<string, string>();
const warnedDevFallbacks = new Set<string>();

/** False for undefined/empty and for every known placeholder shape. */
export function isUsableSecret(value?: string | null): boolean {
  const candidate = typeof value === "string" ? value.trim() : "";
  if (candidate.length === 0) {
    return false;
  }
  if (REJECTED_LITERALS.has(candidate)) {
    return false;
  }
  return !REJECTED_PREFIXES.some((prefix) => candidate.startsWith(prefix));
}

function devFallback(name: string): string {
  const existing = devFallbacks.get(name);
  if (existing) {
    return existing;
  }
  const generated = randomBytes(32).toString("hex");
  devFallbacks.set(name, generated);
  return generated;
}

function warnOnceInDev(message: string, name: string): void {
  if (warnedDevFallbacks.has(name)) {
    return;
  }
  warnedDevFallbacks.add(name);
  console.warn(message);
}

/**
 * Resolve a required secret. Throws in production when it is missing or is a
 * published placeholder; returns a random per-boot value in development.
 */
export function requireSecret(name: string, value: string | undefined = process.env[name]): string {
  if (isUsableSecret(value)) {
    return value as string;
  }
  if (process.env.NODE_ENV === "production") {
    throw new Error(
      `${name} must be set to a unique value in production — refusing to start with a development fallback. ` +
        `Generate one with: openssl rand -hex 32`
    );
  }
  const generated = devFallback(name);
  warnOnceInDev(
    `[secrets] ${name} is not set (or is a known placeholder). Using a random per-boot value for this process — ` +
      `set ${name} in your .env to keep sessions stable across restarts.`,
    name
  );
  return generated;
}

/** Test hook: forget memoised development fallbacks. */
export function resetDevSecretCache(): void {
  devFallbacks.clear();
  warnedDevFallbacks.clear();
}
