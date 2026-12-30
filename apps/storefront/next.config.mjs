import path from "node:path";
import { fileURLToPath } from "node:url";
import nextEnv from "@next/env";
import { withPayload } from "@payloadcms/next/withPayload";

const { loadEnvConfig } = nextEnv;

const storefrontDir = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.join(storefrontDir, "../..");

// Shop-wide flags: loadEnvConfig fills vars NOT already set, first call wins.
// Root `.env` fills gaps; app `.env` is the reliable source for dev (verified
// 2026-08-11: root `.env` alone did not reach the turbo dev compile).
loadEnvConfig(rootDir);
loadEnvConfig(storefrontDir);

const isDev = process.env.NODE_ENV === "development";
// Config is also evaluated for `next start` (prod bundle serving) — treat any
// non-dev run as prod so TLS-only CSP directives agree with the served mode.
const isProd = process.env.NODE_ENV === "production";

// External hostnames allowed to reach the dev server (comma-separated), e.g.
// tailnet or dev-zone preview hosts set up by the installer.
const allowedDevOrigins = (process.env.ALLOWED_DEV_ORIGINS ?? "")
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  // Kill "X-Powered-By: Next.js, Payload" — @payloadcms/next's withPayload
  // re-adds it globally via its headers() merge unless we opt out here.
  poweredByHeader: false,
  // Always pass the array (possibly empty). Conditional spread can leave Next's
  // blockCrossSiteDEV with `undefined` if env loads after first config snapshot.
  allowedDevOrigins,
  env: {
    REQUIRE_LOGIN_FOR_PRICES: process.env.REQUIRE_LOGIN_FOR_PRICES ?? "false",
    PRICE_GATE_MODE: process.env.PRICE_GATE_MODE ?? "off",
  },
  images: {
    dangerouslyAllowLocalIP: isDev,
    localPatterns: [
      {
        pathname: "/api/media/**",
        // Omit search so ?v=<updatedAt> cache-busting works for CMS uploads.
      },
      {
        pathname: "/images/**",
        search: "",
      },
    ],
    remotePatterns: [
      {
        protocol: "http",
        hostname: "localhost",
        port: "3000",
        pathname: "/api/media/**",
      },
      {
        protocol: "http",
        hostname: "localhost",
        port: "9000",
        pathname: "/**",
      },
      {
        protocol: "https",
        hostname: "**",
      },
    ],
  },
};

// @payloadcms/next's withPayload() appends a global `/:path*` headers rule
// (Accept-CH / Critical-CH / Vary: Sec-CH-Prefers-Color-Scheme) AFTER any
// headers() from our own config, so plain config cannot override it. We
// post-process the final config: drop withPayload's global client-hint rule
// (with poweredByHeader:false that rule carries ONLY the trio) and re-apply
// the trio scoped to /admin — the only place where the theme hint is used.
// Storefront/API/CDN responses then stop carrying Accept-CH/Critical-CH and
// the extra Vary token that splits cache entries.
const CLIENT_HINT_KEYS = new Set([
  "accept-ch",
  "critical-ch",
  "vary-sec-ch-prefers-color-scheme",
]);

function isClientHintRule(rule) {
  const source = String(rule?.source ?? "");
  return (
    (source === "/:path*" || source === "/(.*)") &&
    Array.isArray(rule?.headers) &&
    rule.headers.some((h) => CLIENT_HINT_KEYS.has(String(h?.key).toLowerCase()))
  );
}

const ADMIN_CLIENT_HINT_RULE = {
  source: "/admin/:path*",
  headers: [
    { key: "Accept-CH", value: "Sec-CH-Prefers-Color-Scheme" },
    { key: "Vary", value: "Sec-CH-Prefers-Color-Scheme" },
    { key: "Critical-CH", value: "Sec-CH-Prefers-Color-Scheme" },
  ],
};

// ---------------------------------------------------------------------------
// Security headers
//
// These apply at the Next.js response layer (the `headers()` config), so they
// ship to Core users out of the box. The Caddy edge (deploy/Caddyfile*) adds a
// defense-in-depth overlay for deployed instances — see deploy/caddy-snippets
// for the edge mirror.
//
// CSP design notes (WHY each chunk is here — do not drop pieces casually):
// - default-src 'self'           : everything same-origin unless overridden.
// - script-src                   : 'self' + 'unsafe-inline' (+ 'unsafe-eval' on
//                                  /admin) because:
//                                   * Payload admin injects inline scripts/styles
//                                     and React runtime needs eval in dev.
//                                   * next/font/google emits a tiny inline
//                                     <script> for self-hosted font subsets.
//                                   * Next hydration/DevTools inject inline
//                                     scripts even on the storefront shell.
//                                  The eventual strict policy (TODO below) must
//                                  re-verify each of these before removing
//                                  'unsafe-inline'.
// - analytics origins            : Matomo.js is loaded dynamically from
//                                  NEXT_PUBLIC_MATOMO_URL (consent-gated) and
//                                  GTM from googletagmanager — both are
//                                  env-driven at deploy time, so the CSP is
//                                  built from the SAME env the app reads.
// - https://js.stripe.com        : Stripe Elements loads embedded iframes/scripts
//                                  when loadStripe() is used; keep until verified
//                                  otherwise. (Bundled @stripe/stripe-js itself is
//                                  'self'.)
// - img-src data:                : favicons / data-URI images.
// - font-src 'self' data:        : next/font/google self-hosts woff2; data: for
//                                  any inlined font.
// - connect-src 'self'           : all API calls are same-origin (Medusa is
//                                  server-side, proxied).
// - frame-ancestors 'self' + XFO : clickjacking guard; demo/preview overrides
//                                  via Caddy (frame-ancestors {env...}).
// - frame-src 'self'             : GTM noscript iframe handled via img-src;
//                                  Stripe iframes use js.stripe.com.
// - base-uri 'self'              : no <base> hijacking.
// - form-action 'self'           : checkout/payment forms stay same-origin.
// - upgrade-insecure-requests    : prod TLS only.
//
// TODO(strict-csp): a Pro-tier lock-down would replace 'unsafe-inline' with a
// verified nonce/hash list, scope /admin to its own relaxed policy, and pin
// Matomo/GTM origins. That needs a real-browser probe of hydration + Payload
// admin before shipping — do NOT tighten blindly or the storefront 500s.
// ---------------------------------------------------------------------------

function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

/**
 * Fox origin(s) allowed to embed the storefront in an iframe (comma-separated
 * env `STORE_FRAME_ANCESTORS`). Default: none — the storefront only allows
 * same-origin framing (`'self'`). Set e.g.
 * `STORE_FRAME_ANCESTORS=https://vulpy.io` to let a Fox UI served from that
 * origin embed the storefront. No wildcards; each entry must be a clean origin
 * (scheme://host[:port]) — anything else is dropped.
 */
function configuredFrameAncestors() {
  const raw = (process.env.STORE_FRAME_ANCESTORS ?? "").trim();
  if (!raw) return [];
  return raw
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean)
    .filter((origin) => {
      // Reject wildcards and anything that isn't a clean origin (a path or
      // malformed host makes `new URL().origin` differ from the input).
      if (origin.includes("*")) return false;
      const parsed = originOf(origin);
      return parsed !== null && parsed === origin;
    });
}

/** CSP `frame-ancestors` value: `'self'` plus any configured Fox origins. */
export function frameAncestorsValue() {
  const extra = configuredFrameAncestors();
  return extra.length ? ["'self'", ...extra].join(" ") : "'self'";
}

/**
 * X-Frame-Options value. `SAMEORIGIN` by default; when a cross-origin Fox
 * allowlist is configured it must be dropped (null) because `SAMEORIGIN`
 * would otherwise defeat the CSP `frame-ancestors` allowlist in browsers
 * that enforce both headers.
 */
export function xFrameOptionsValue() {
  return configuredFrameAncestors().length ? null : "SAMEORIGIN";
}

/** Origin to allow in script-src/frame-src for env-driven analytics hosts. */
function cspAnalyticsOrigins() {
  const origins = new Set(["https://js.stripe.com"]);

  const matomoUrl = process.env.NEXT_PUBLIC_MATOMO_URL?.trim();
  if (matomoUrl) {
    const origin = originOf(matomoUrl);
    // Skip obviously-broken dev placeholders; 'self' already covers same-host.
    if (origin) {
      origins.add(origin);
    }
  }

  if (process.env.NEXT_PUBLIC_GTM_ID?.trim()) {
    origins.add("https://www.googletagmanager.com");
  }

  return [...origins].sort();
}

/** Build the storefront CSP from the same env the app reads at runtime. */
export function buildStorefrontCsp() {
  const analytics = cspAnalyticsOrigins().join(" ");
  const directives = [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline' ${analytics}`.trim(),
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https://www.googletagmanager.com",
    "font-src 'self' data:",
    "connect-src 'self'",
    "frame-src 'self' https://www.googletagmanager.com https://js.stripe.com",
    `frame-ancestors ${frameAncestorsValue()}`,
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ];

  // Only meaningful over TLS. In dev (plain HTTP on localhost) the directive
  // upgrades every subresource fetch to https and the storefront would stop
  // loading fonts/images/scripts — a non-breaking storefront wins over a
  // prod-only nicety. The Caddy edge terminates TLS and can add
  // `upgrade-insecure-requests` itself if wanted.
  if (isProd) {
    directives.push("upgrade-insecure-requests");
  }

  return directives.join("; ");
}

/**
 * Payload admin CSP — looser than the storefront because the admin UI injects
 * inline scripts/styles and (in dev) relies on 'unsafe-eval' for React's
 * runtime. Keeping it scoped to /admin means the shop can ship a tighter
 * policy. Remove 'unsafe-eval' once a prod browser probe confirms the admin
 * bundle no longer needs it.
 */
function buildAdminCsp() {
  return [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "frame-src 'self' https://js.stripe.com",
    `frame-ancestors ${frameAncestorsValue()}`,
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join("; ");
}

/** Standard security headers shared by every scope. */
const SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // X-Frame-Options is the legacy clickjacking guard — CSP `frame-ancestors`
  // (set per-scope below) supersedes it in modern browsers; keep both so
  // older clients still get framing protection.
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  {
    key: "Permissions-Policy",
    value:
      "camera=(), microphone=(), geolocation=(), fullscreen=(), payment=()",
  },
];

const STOREFRONT_SECURITY_RULE = {
  // Keep /admin on its own CSP. Overlapping CSP response headers are enforced
  // together by browsers, which would make the relaxed admin policy ineffective.
  source: "/((?!admin(?:/|$)).*)",
  headers: [
    ...SECURITY_HEADERS.filter((header) => header.key !== "X-Frame-Options"),
    ...(xFrameOptionsValue()
      ? [{ key: "X-Frame-Options", value: xFrameOptionsValue() }]
      : []),
    // Storefront CSP. See buildStorefrontCsp() for the per-directive WHY.
    { key: "Content-Security-Policy", value: buildStorefrontCsp() },
  ],
};

const ADMIN_SECURITY_RULE = {
  source: "/admin/:path*",
  headers: [
    ...SECURITY_HEADERS.filter((header) => header.key !== "X-Frame-Options"),
    ...(xFrameOptionsValue()
      ? [{ key: "X-Frame-Options", value: xFrameOptionsValue() }]
      : []),
    // Admin keeps client hints (theme used by Payload) AND gets its own
    // relaxed CSP — see buildAdminCsp().
    { key: "Content-Security-Policy", value: buildAdminCsp() },
  ],
};

const wrapped = withPayload(nextConfig);

async function buildHeaders() {
  const merged = await wrapped.headers();
  const filtered = merged.filter((rule) => !isClientHintRule(rule));
  // Order matters: Payload's own admin client-hint rule re-adds the trio on
  // /admin; our scoped rules add the security surface. Next.js coalesces
  // multiple matching rules per response, so the security headers land on
  // every route they scope.
  return [
    ADMIN_CLIENT_HINT_RULE,
    ADMIN_SECURITY_RULE,
    STOREFRONT_SECURITY_RULE,
    ...filtered,
  ];
}

export default {
  ...wrapped,
  headers: buildHeaders,
};
