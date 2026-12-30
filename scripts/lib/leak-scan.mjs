// biome-ignore-all lint/suspicious/noBitwiseOperators: CIDR mask arithmetic (base & mask, <<, >>>) is inherently bitwise; there is no clearer formulation.
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const modulePath = fileURLToPath(import.meta.url);
export const defaultRootDir = path.resolve(path.dirname(modulePath), "../..");
export const LEAK_RULES_PATH = path.join("release", "leak-rules.json");

// ---------------------------------------------------------------------------
// Content leak scanner — "fail closed on CONTENT, not just on paths".
//
// The release map decides what may ship by PATH. That is necessary but not
// sufficient: the public Core tree has shipped live public IPs, a tailnet
// hostname and cloud key ids because the shipped CONTENT was never inspected.
// This module scans the bytes that would ACTUALLY ship (the exporter's
// rewritten view) and reports invariant violations.
//
// Invariants, not a host inventory: release/leak-rules.json carries only
// patterns plus RFC1918/loopback/documentation ranges, so the rules file
// itself can be published without becoming a host list.
//
// Properties that matter for a gate:
//   - deterministic (rules in file order, findings sorted by path/line/col/rule)
//   - offline (no network, no LLM, no heuristics beyond IP parsing + regex)
//   - redacted (a finding never carries the full matched value into logs or CI)
//   - strict (any finding is an error; there is no "warn" mode)
// ---------------------------------------------------------------------------

// U+2026 HORIZONTAL ELLIPSIS — deliberately not "..." so a redacted token can
// never be mistaken for a complete literal by a reader or a follow-up scan.
const ELLIPSIS = "\u2026";
const REDACTION_KEEP = 4;

/** Redact a matched value: first 4 characters + ellipsis, never the full value. */
export function redact(match) {
  const value = String(match);
  if (value.length === 0) { return ELLIPSIS; }
  // A match of 4 characters or fewer is fully covered by the prefix, so keep
  // one character less than the whole value: a redaction must never reveal.
  const keep = Math.min(REDACTION_KEEP, Math.max(1, value.length - 1));
  return `${value.slice(0, keep)}${ELLIPSIS}`;
}

const IPV4_CANDIDATE_RE = /\b\d{1,3}(?:\.\d{1,3}){3}\b/g;
// A candidate immediately followed by "/<prefix>" is a CIDR range, not a host.
const CIDR_SUFFIX_RE = /^\/\d{1,2}\b/;

/** Parse a dotted IPv4 literal the way the network stack would. */
export function parseIPv4(value) {
  if (!net.isIPv4(value)) { return null; }
  return value.split(".").reduce((acc, octet) => acc * 256 + Number(octet), 0);
}

function cidrToMask(bits) {
  return bits === 0 ? 0 : (0xFF_FF_FF_FF << (32 - bits)) >>> 0;
}

/** Compile CIDR strings into { base, mask } pairs (real parsing, not regex). */
export function compileCidrs(entries = []) {
  const ranges = [];
  for (const entry of entries) {
    const [address, bitsRaw] = String(entry).split("/");
    const bits = bitsRaw === undefined ? 32 : Number(bitsRaw);
    const base = parseIPv4(address);
    if (base === null || !Number.isInteger(bits) || bits < 0 || bits > 32) {
      throw new Error(`invalid CIDR entry: ${entry}`);
    }
    ranges.push({ base: (base & cidrToMask(bits)) >>> 0, mask: cidrToMask(bits) });
  }
  return ranges;
}

function inRanges(value, ranges) {
  return ranges.some(({ base, mask }) => ((value & mask) >>> 0) === base);
}

// The tailnet range is an invariant of the product's networking model, not
// configuration: 100.64.0.0/10 (RFC 6598 carrier-grade NAT / Tailscale).
const CGNAT_RANGES = compileCidrs(["100.64.0.0/10"]);

const RULE_KINDS = ["ipv4", "cgnat", "regex"];

/** Validate and compile one rule declaration. */
function compileRule(rule) {
  if (!rule || typeof rule.id !== "string" || typeof rule.kind !== "string") {
    throw new Error("every leak rule needs an id and a kind");
  }
  if (!RULE_KINDS.includes(rule.kind)) {
    throw new Error(`unsupported leak rule kind for ${rule.id}: ${rule.kind}`);
  }
  if (rule.kind === "regex" && typeof rule.pattern !== "string") {
    throw new Error(`regex rule ${rule.id} needs a pattern`);
  }
  const flags = rule.flags || "";
  return {
    id: rule.id,
    kind: rule.kind,
    reason: rule.reason || rule.id,
    flags,
    pattern: rule.pattern,
    // scope: "both" (default) scans file content and the path; "path" only
    // classifies the file itself (a data artifact is a file, not a value);
    // "content" only scans text.
    scope: rule.scope || "both",
    regex: rule.kind === "regex" ? new RegExp(rule.pattern, `${flags}g`) : null,
    // Per-rule allow: CIDRs exempted from THIS rule only (e.g. the MagicDNS
    // resolver inside 100.64/10). Kept separate from the document-wide allow
    // so an exemption for one rule never silences another.
    allow: compileCidrs(rule.allow || []),
  };
}

/**
 * Normalize the rules input: accepts the whole document ({ rules, allow }) or
 * a bare rules array. Compiles regexes and CIDRs once.
 */
export function normalizeRules(rules) {
  const doc = Array.isArray(rules) ? { rules } : rules || {};
  const list = Array.isArray(doc.rules) ? doc.rules : [];
  if (list.length === 0) { throw new Error("leak rules must contain at least one rule"); }
  const allow = doc.allow || {};
  return {
    rules: list.map(compileRule),
    allow: {
      ipv4: compileCidrs(allow.ipv4 || []),
      paths: Array.isArray(allow.paths) ? allow.paths : [],
      excludeExtensions: (Array.isArray(allow.excludeExtensions) ? allow.excludeExtensions : []).map((ext) =>
        String(ext).toLowerCase()
      ),
    },
  };
}

function sortFindings(findings) {
  return findings.sort(
    (a, b) =>
      String(a.path || "").localeCompare(String(b.path || "")) ||
      a.line - b.line ||
      a.col - b.col ||
      a.rule.localeCompare(b.rule)
  );
}

function isAllowedPath(allowedPaths, file) {
  return allowedPaths.some(
    (prefix) => file === prefix || file.startsWith(prefix.endsWith("/") ? prefix : `${prefix}/`)
  );
}

function isExcludedExtension(excludeExtensions, file) {
  const ext = path.extname(file).toLowerCase();
  return ext.length > 0 && excludeExtensions.includes(ext);
}

/**
 * Does this IPv4 candidate violate `rule`? (Split out of the line loop so both
 * functions stay readable.)
 */
function isIpViolation(rule, value, allow) {
  // A rule-level allow is an exemption for this rule only.
  if (inRanges(value, rule.allow)) { return false; }
  if (rule.kind === "ipv4") {
    // Real CIDR membership: 172.31.x is private, 172.32.x is public (just past the range).
    return !inRanges(value, allow.ipv4);
  }
  return inRanges(value, CGNAT_RANGES);
}

/** IPv4 findings for one line (both public-ipv4 and tailnet-cgnat rules). */
function scanLineForIps(line, lineNo, rules, allow, findings) {
  for (const rule of rules) {
    if (rule.kind !== "ipv4" && rule.kind !== "cgnat") { continue; }
    for (const match of line.matchAll(IPV4_CANDIDATE_RE)) {
      const value = parseIPv4(match[0]);
      if (value === null) { continue; }
      // `100.64.0.0/10` is a RANGE, not a host: a CIDR-suffixed candidate is
      // network documentation, not a leaked endpoint.
      const rest = line.slice((match.index ?? 0) + match[0].length);
      if (CIDR_SUFFIX_RE.test(rest)) { continue; }
      if (!isIpViolation(rule, value, allow)) { continue; }
      findings.push({ rule: rule.id, line: lineNo, col: (match.index ?? 0) + 1, match: redact(match[0]) });
    }
  }
}

/** Regex-rule findings for one line (content scope only). */
function scanLineForRegexes(line, lineNo, rules, findings) {
  for (const rule of rules) {
    if (rule.kind !== "regex" || rule.scope === "path") { continue; }
    for (const match of line.matchAll(rule.regex)) {
      if (!match[0]) { continue; }
      findings.push({ rule: rule.id, line: lineNo, col: (match.index ?? 0) + 1, match: redact(match[0]) });
    }
  }
}

function scanCompiledText(text, rules, allow) {
  const findings = [];
  const lines = String(text).split("\n");
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    if (line.length === 0) { continue; }
    scanLineForIps(line, index + 1, rules, allow, findings);
    scanLineForRegexes(line, index + 1, rules, findings);
  }
  return sortFindings(findings);
}

/**
 * Scan one text blob. Returns [{ rule, line, col, match: redacted }] with
 * 1-based line/column, ordered by line, column, then rule id.
 */
export function scanText(text, rules) {
  const { rules: compiled, allow } = normalizeRules(rules);
  return scanCompiledText(text, compiled, allow);
}

/**
 * Regex rules also apply to the PATH itself, so a runtime data artifact
 * (e.g. `apps/medusa-backend/dump.rdb`) is reported without having to parse
 * its binary content. Rules with `scope: "content"` opt out of path matching.
 */
function scanPathForRegexes(file, rules, findings) {
  for (const rule of rules) {
    if (rule.kind !== "regex" || rule.scope === "content") { continue; }
    const match = new RegExp(rule.pattern, rule.flags).exec(file);
    if (match?.[0]) {
      findings.push({ path: file, rule: rule.id, line: 0, col: 0, match: redact(match[0]) });
    }
  }
}

/** Heuristic binary detection: a NUL byte in the head of the file. */
function looksBinary(buffer) {
  return buffer.subarray(0, Math.min(buffer.length, 8192)).includes(0);
}

function listFilesRecursive(dir, base = "") {
  const out = [];
  if (!fs.existsSync(dir)) { return out; }
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const rel = base ? `${base}/${entry.name}` : entry.name;
    if (entry.isDirectory()) { out.push(...listFilesRecursive(path.join(dir, entry.name), rel)); }
    else { out.push(rel); }
  }
  return out;
}

/**
 * Scan a set of repo-relative files.
 *
 * opts.readSource(file) lets the caller supply the REWRITTEN view of a file
 * (buffer or string) — the exporter passes the exact bytes it would ship.
 */
export function scanFiles(rootDir, files, rules, opts = {}) {
  const { rules: compiled, allow } = normalizeRules(rules);
  const readSource = opts.readSource || ((file) => fs.readFileSync(path.join(rootDir, file)));
  const findings = [];

  const scanOne = (file, content) => {
    const buffer = Buffer.isBuffer(content) ? content : Buffer.from(String(content), "utf8");
    scanPathForRegexes(file, compiled, findings);
    if (isExcludedExtension(allow.excludeExtensions, file)) { return; }
    if (looksBinary(buffer)) { return; }
    for (const finding of scanCompiledText(buffer.toString("utf8"), compiled, allow)) {
      findings.push({ path: file, ...finding });
    }
  };

  for (const file of [...files].sort()) {
    if (isAllowedPath(allow.paths, file)) { continue; }
    const absolute = path.join(rootDir, file);
    let stat = null;
    try {
      stat = fs.statSync(absolute);
    } catch (err) {
      // A path in the list that is not on disk has no bytes to scan: `git
      // ls-files` still lists a file deleted from the working tree (unstaged
      // deletion), which is normal and must not abort a release. Anything else
      // (EACCES, ELOOP, EIO) means the file IS there but cannot be inspected —
      // that fails closed, because shipping unscanned bytes is the leak.
      if (err?.code === "ENOENT") { continue; }
      throw err;
    }
    if (stat.isDirectory()) {
      for (const rel of listFilesRecursive(absolute)) {
        const childFile = `${file}/${rel}`;
        if (isAllowedPath(allow.paths, childFile)) { continue; }
        scanOne(childFile, readSource(childFile));
      }
      continue;
    }
    scanOne(file, readSource(file));
  }
  return sortFindings(findings);
}

/** Load and validate release/leak-rules.json. */
export function loadLeakRules(rootDir = defaultRootDir) {
  const doc = JSON.parse(fs.readFileSync(path.join(rootDir, LEAK_RULES_PATH), "utf8"));
  normalizeRules(doc); // validate eagerly: a broken rules file must fail loudly
  return doc;
}

/**
 * Format findings for an error message: redacted, capped, one per line.
 * Never emits the full matched value.
 */
export function formatFindings(findings, limit = 20) {
  const shown = findings.slice(0, limit).map((finding) => {
    const where = finding.line > 0 ? `${finding.path}:${finding.line}:${finding.col}` : finding.path;
    return `  ${where} [${finding.rule}] ${finding.match}`;
  });
  if (findings.length > limit) {
    shown.push(`  … ${findings.length - limit} more finding(s) (redacted)`);
  }
  return shown.join("\n");
}
