# Driving tailnet / operator URLs from inside the Fox container

Public-safe procedure: every host value below is a placeholder. Resolve the real
values from the generated environment context (`.agent/generated-context.md`,
regenerated per host and never committed) or from `tailscale status` on the host.

`<tailnet-host>` = the node's MagicDNS name (e.g. `<host>.<tailnet>.ts.net`)
`<tailnet-ip>`   = the same node's `100.64.0.0/10` address

## Why the obvious paths fail

- Docker's embedded DNS (`127.0.0.11`) does NOT resolve MagicDNS names.
- `/etc/hosts` is root-owned and there is no sudo inside the Fox container, so
  Fox cannot add the mapping.
- Navigating straight to the raw tailscale IP (`https://<tailnet-ip>/`) fails
  with `ERR_SSL_PROTOCOL_ERROR`: it is an SNI mismatch — the sidecar serves TLS
  keyed to the tailnet hostname, not the bare address.

## CLI probes (curl)

`curl --resolve` works because the sidecar serves on the tailscale IP with SNI:

```bash
tailnet=<tailnet-host>
tsip=<tailnet-ip>
curl -sk --resolve "$tailnet:443:$tsip" -I "https://$tailnet/"          # WebUI
curl -sk --resolve "$tailnet:3000:$tsip" -I "https://$tailnet:3000/"    # storefront
curl -sk --resolve "$tailnet:8080:$tsip" -I "https://$tailnet:8080/"    # code-server
```

A 302 on the WebUI root = auth redirect (expected). A 502 on :8080 = code-server
down (the serve route exists but the loopback upstream is not listening).

## Full browser verification (login + click-through)

Launch a dedicated headless Chrome with `--host-resolver-rules` mapping the
tailnet name to the tailscale IP, then drive it over raw CDP:

```bash
CHROME=/opt/hermes/chrome-headless-shell        # = AGENT_BROWSER_EXECUTABLE_PATH
"$CHROME" --headless=new --no-sandbox --disable-gpu \
  --remote-debugging-port=9333 \
  --user-data-dir=/tmp/chrome-probe-profile \
  "--host-resolver-rules=MAP $tailnet $tsip" \
  --ignore-certificate-errors --window-size=1440,1000 about:blank
```

Drive it over raw CDP (Node 24 has a global `WebSocket`; no `ws` package needed):
`Target.createTarget` → `Page.enable` → `Page.navigate` → `Runtime.evaluate` →
`Page.captureScreenshot`.

Useful for verifying side-panel iframe targets (Storefront / Medusa Admin /
Payload Admin / Code Editor) in the same browser context the operator would use,
and for checking code-server reachability.

## How to get the values at runtime

```bash
# inside the container: the host-side context file is the only safe source
grep -oE 'https://[a-z0-9.-]+\.ts\.net[:0-9]*' /app/workspace/.agent/generated-context.md | sort -u
# on the host: authoritative node map
tailscale status --json | python3 -c 'import json,sys; d=json.load(sys.stdin); print("\n".join(f"{p[\"DNSName\"].rstrip(\".\")} {p[\"TailscaleIPs\"][0]}" for p in d["Peer"].values()))'
```

## Notes / pitfalls

- Do NOT try to add the hostname to `/etc/hosts` — no sudo, root-owned file.
- The raw-IP navigation error is TLS/SNI, NOT a cert-validation error; adding
  `--ignore-certificate-errors` alone does NOT fix it. The hostname must match
  what the sidecar serves.
- The pattern generalises whenever a MagicDNS name is only resolvable on the
  host/tailnet, not in the container: map the name to the `tailscale0` IP with
  `--host-resolver-rules`.

## Authoring rule

Never paste a real tailnet name, node IP, or public address into a committed
skill, reference, or test. Use placeholders here and synthetic fixtures in tests
(a name in the reserved `.invalid` TLD, and `192.0.2.10` — TEST-NET-1, outside the
tailnet range; do NOT use a `100.64/10` address as a fixture, the gate flags it).
The release gate rejects literal tailnet hostnames and `100.64/10` addresses in
any shipped tree, with one documented exception: `100.100.100.100` is Tailscale's
MagicDNS resolver address, not a node, and is allowlisted.
