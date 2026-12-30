import { isUsableSecret, requireSecret } from "../src/lib/require-secret";

/**
 * B1 RED/GREEN: a public package must never sign with a fallback anyone can
 * read on GitHub. Production refuses to start without a real secret; dev gets a
 * per-boot random value instead of a fixed literal.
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
  it.each([
    ["supersecret"],
    ["supersecret-dev-only"],
    ["change-me"],
    ["change-me-now"],
    ["dev-payload-secret-change-me"],
    [""],
    [undefined],
  ])("throws for JWT_SECRET=%p instead of signing with a public fallback", (value) => {
    withNodeEnv("production", () => {
      expect(() => requireSecret("JWT_SECRET", value)).toThrow(/JWT_SECRET/);
    });
  });

  it("names the offending variable in the message", () => {
    withNodeEnv("production", () => {
      expect(() => requireSecret("COOKIE_SECRET", "supersecret")).toThrow(/COOKIE_SECRET/);
    });
  });

  it("returns a real secret unchanged", () => {
    const real = "9f2c1b7a4e6d8f0a1b2c3d4e5f607182";
    expect(withNodeEnv("production", () => requireSecret("JWT_SECRET", real))).toBe(real);
  });
});

describe("requireSecret — development warns and randomises", () => {
  it("warns and returns a 64-hex random value instead of the literal", () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    try {
      const value = withNodeEnv("development", () => requireSecret("DEV_TEST_SECRET_A", "supersecret"));
      expect(value).not.toBe("supersecret");
      expect(value).toMatch(/^[0-9a-f]{64}$/);
      expect(warn).toHaveBeenCalledTimes(1);
      expect(String(warn.mock.calls[0]?.[0])).toContain("DEV_TEST_SECRET_A");
    } finally {
      warn.mockRestore();
    }
  });

  it("never reuses a fixed literal: two variables get different values", () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    try {
      const first = withNodeEnv("development", () => requireSecret("DEV_TEST_SECRET_B", undefined));
      const second = withNodeEnv("development", () => requireSecret("DEV_TEST_SECRET_C", undefined));
      expect(first).not.toBe(second);
    } finally {
      warn.mockRestore();
    }
  });

  it("is stable per variable within one process (Payload + captcha must agree)", () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    try {
      const first = withNodeEnv("development", () => requireSecret("DEV_TEST_SECRET_D", "change-me"));
      const second = withNodeEnv("development", () => requireSecret("DEV_TEST_SECRET_D", "change-me"));
      expect(second).toBe(first);
      expect(warn).toHaveBeenCalledTimes(1);
    } finally {
      warn.mockRestore();
    }
  });
});
