import { randomBytes } from "node:crypto";

/**
 * Fail closed on signing secrets (storefront edition).
 *
 * The storefront ships in the public Core edition, so it must never carry a
 * usable default secret. Apps in this repo do not depend on each other, so this
 * is a deliberate small duplicate of apps/medusa-backend/src/lib/require-secret.ts
 * rather than a cross-app import.
 *
 *   - production (NODE_ENV === "production"): throw, naming the variable;
 *   - development: log one warning and use a random per-boot value.
 *
 * The dev value is memoised PER VARIABLE because payload.config.ts and the
 * contact-captcha HMAC both read PAYLOAD_SECRET: a fresh random per call would
 * make every captcha token fail verification.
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

function devFallback(name: string, bytes: number): string {
  const existing = devFallbacks.get(name);
  if (existing) {
    return existing;
  }
  const generated = randomBytes(bytes).toString(bytes === 32 ? "hex" : "base64url");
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
  const generated = devFallback(name, 32);
  warnOnceInDev(
    `[secrets] ${name} is not set (or is a known placeholder). Using a random per-boot value for this process — ` +
      `set ${name} in your .env to keep sessions stable across restarts.`,
    name
  );
  return generated;
}

/**
 * Resolve the seeded admin password.
 *
 * Outside development there is no fallback at all: a seeded admin with a
 * published default password is a remote-takeover waiting to happen. In
 * development a one-off random password is generated and printed (it exists
 * only to make the local admin usable, and is never persisted anywhere).
 */
export function requireSeedPassword(
  name = "PAYLOAD_SEED_PASSWORD",
  value: string | undefined = process.env[name]
): string {
  if (isUsableSecret(value)) {
    return value as string;
  }
  if (process.env.NODE_ENV === "production") {
    throw new Error(
      `${name} must be set outside development — refusing to seed an admin user with a published default password`
    );
  }
  const generated = devFallback(name, 24);
  warnOnceInDev(
    `[secrets] ${name} is not set — generated a one-off development admin password for this seed run: ${generated}. ` +
      `Set ${name} to use a known password.`,
    name
  );
  return generated;
}

/** Test hook: forget memoised development fallbacks. */
export function resetDevSecretCache(): void {
  devFallbacks.clear();
  warnedDevFallbacks.clear();
}
