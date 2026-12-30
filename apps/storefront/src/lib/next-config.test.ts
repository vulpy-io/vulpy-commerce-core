import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  buildStorefrontCsp,
  frameAncestorsValue,
  xFrameOptionsValue,
} from "../../next.config.mjs";

const ORIGINAL = process.env.STORE_FRAME_ANCESTORS;

describe("storefront iframe framing policy (next.config.mjs)", () => {
  beforeEach(() => {
    process.env.STORE_FRAME_ANCESTORS = undefined;
  });

  afterEach(() => {
    if (ORIGINAL === undefined) {
      process.env.STORE_FRAME_ANCESTORS = undefined;
    } else {
      process.env.STORE_FRAME_ANCESTORS = ORIGINAL;
    }
  });

  it("defaults to self-only framing (no cross-origin allowlist)", () => {
    expect(frameAncestorsValue()).toBe("'self'");
    expect(xFrameOptionsValue()).toBe("SAMEORIGIN");
    expect(buildStorefrontCsp()).toContain("frame-ancestors 'self'");
  });

  it("adds a configured Fox origin to frame-ancestors", () => {
    process.env.STORE_FRAME_ANCESTORS = "https://vulpy.io";
    expect(frameAncestorsValue()).toBe("'self' https://vulpy.io");
    expect(buildStorefrontCsp()).toContain(
      "frame-ancestors 'self' https://vulpy.io",
    );
  });

  it("supports multiple comma-separated Fox origins", () => {
    process.env.STORE_FRAME_ANCESTORS =
      "https://vulpy.io, https://fixture-tailnet.invalid:4327";
    expect(frameAncestorsValue()).toBe(
      "'self' https://vulpy.io https://fixture-tailnet.invalid:4327",
    );
  });

  it("drops X-Frame-Options SAMEORIGIN when a cross-origin allowlist is set (so it cannot defeat the CSP allowlist)", () => {
    process.env.STORE_FRAME_ANCESTORS = "https://vulpy.io";
    expect(xFrameOptionsValue()).toBeNull();
  });

  it("rejects wildcard origins (no * allowed)", () => {
    process.env.STORE_FRAME_ANCESTORS = "*";
    expect(frameAncestorsValue()).toBe("'self'");
    expect(xFrameOptionsValue()).toBe("SAMEORIGIN");
  });

  it("drops invalid/non-origin values instead of emitting them", () => {
    process.env.STORE_FRAME_ANCESTORS =
      "https://vulpy.io, not-a-url, https://*.example.com";
    expect(frameAncestorsValue()).toBe("'self' https://vulpy.io");
  });
});
