import { afterEach, describe, expect, it, vi } from "vitest";
import {
  isUsableSecret,
  requireSecret,
  requireSeedPassword,
  resetDevSecretCache,
} from "./require-secret";

/**
 * B1: the storefront ships in the public Core edition, so no signing secret may
 * fall back to a string anyone can read on GitHub.
 */

function withNodeEnv<T>(value: string, fn: () => T): T {
  const previous = process.env.NODE_ENV;
  process.env.NODE_ENV = value;
  try {
    return fn();
  } finally {
    process.env.NODE_ENV = previous;
  }
}

afterEach(() => {
  resetDevSecretCache();
  vi.restoreAllMocks();
});

describe("isUsableSecret", () => {
  it.each([
    ["undefined", undefined],
    ["empty", ""],
    ["the shipped fallback", "supersecret"],
    ["the dev fallback", "supersecret-dev-only"],
    ["change-me", "change-me"],
    ["a change-me prefix", "change-me-please"],
    ["a dev- prefix", "dev-payload-secret-change-me"],
  ])("treats %s as not set", (_label, value) => {
    expect(isUsableSecret(value)).toBe(false);
  });

  it("accepts a real secret", () => {
    expect(isUsableSecret("9f2c1b7a4e6d8f0a1b2c3d4e5f607182")).toBe(true);
  });
});

describe("requireSecret — production fails closed", () => {
  it.each([["supersecret"], ["change-me"], ["dev-payload-secret-change-me"], [""], [undefined]])(
    "throws for PAYLOAD_SECRET=%p instead of signing with a public fallback",
    (value) => {
      withNodeEnv("production", () => {
        expect(() => requireSecret("PAYLOAD_SECRET", value)).toThrow(/PAYLOAD_SECRET/);
      });
    }
  );

  it("returns a real secret unchanged", () => {
    const real = "9f2c1b7a4e6d8f0a1b2c3d4e5f607182";
    expect(withNodeEnv("production", () => requireSecret("PAYLOAD_SECRET", real))).toBe(real);
  });
});

describe("requireSecret — development warns and randomises", () => {
  it("warns once and returns a random hex value instead of the literal", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const value = withNodeEnv("development", () => requireSecret("PAYLOAD_SECRET", "dev-payload-secret-change-me"));
    expect(value).not.toBe("dev-payload-secret-change-me");
    expect(value).toMatch(/^[0-9a-f]{64}$/);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0]?.[0])).toContain("PAYLOAD_SECRET");
  });

  it("keeps Payload and the captcha HMAC in agreement (one value per variable)", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const payloadSecret = withNodeEnv("development", () => requireSecret("PAYLOAD_SECRET", undefined));
    const captchaSecret = withNodeEnv("development", () => requireSecret("PAYLOAD_SECRET", undefined));
    expect(captchaSecret).toBe(payloadSecret);
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("never reuses a fixed literal: two variables get different values", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const first = withNodeEnv("development", () => requireSecret("SECRET_ONE", undefined));
    const second = withNodeEnv("development", () => requireSecret("SECRET_TWO", undefined));
    expect(first).not.toBe(second);
    expect(warn).toHaveBeenCalledTimes(2);
  });
});

describe("requireSeedPassword", () => {
  it("throws outside development instead of seeding a published default password", () => {
    withNodeEnv("production", () => {
      expect(() => requireSeedPassword("PAYLOAD_SEED_PASSWORD", undefined)).toThrow(
        /PAYLOAD_SEED_PASSWORD/
      );
      expect(() => requireSeedPassword("PAYLOAD_SEED_PASSWORD", "supersecret")).toThrow(
        /PAYLOAD_SEED_PASSWORD/
      );
    });
  });

  it("returns a configured password unchanged", () => {
    const real = "not-a-placeholder-password";
    expect(withNodeEnv("production", () => requireSeedPassword("PAYLOAD_SEED_PASSWORD", real))).toBe(real);
    expect(withNodeEnv("development", () => requireSeedPassword("PAYLOAD_SEED_PASSWORD", real))).toBe(real);
  });

  it("generates a one-off password in development instead of 'supersecret'", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const value = withNodeEnv("development", () => requireSeedPassword("PAYLOAD_SEED_PASSWORD", "supersecret"));
    expect(value).not.toBe("supersecret");
    expect(value.length).toBeGreaterThanOrEqual(32);
    expect(warn).toHaveBeenCalledTimes(1);
  });
});
