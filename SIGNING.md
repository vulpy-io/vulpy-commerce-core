# Verifying a Vulpy Commerce release

Every release tree ships three signed artifacts next to each other:

- `checksums.sha256` — SHA-256 of every shipped file
- `release-manifest.json` — file list, edition, keyId, and the public key
- `release-manifest.sig` — Ed25519 detached signature (64 bytes) over the
  canonical manifest bytes: `JSON.stringify(manifest, null, 2) + "\n"`

## Release key

- **keyId:** `62b507bbd6ee53bb` (first 16 hex characters of SHA-256 over the
  signing key file)
- **public key:**

```
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEA3wN9CcVyDKquDnCb2x5/O8RWsFDjKZwLjtnuQ8JVvmk=
-----END PUBLIC KEY-----
```

Pinning: a future release may use a different keyId. If the keyId in
`release-manifest.json` differs from the one published here, stop and check
the newer announcement before trusting the tree.

## Verify the signature

Node (no dependencies beyond Node 18+):

```js
const fs = require("node:fs");
const crypto = require("node:crypto");
const m = JSON.parse(fs.readFileSync("release-manifest.json", "utf8"));
const bytes = Buffer.from(JSON.stringify(m, null, 2) + "\n");
console.log(crypto.verify(null, bytes, crypto.createPublicKey(m.publicKey), fs.readFileSync("release-manifest.sig")));
```

OpenSSL:

```bash
node -e 'const fs=require("fs");const m=JSON.parse(fs.readFileSync("release-manifest.json","utf8"));fs.writeFileSync("/tmp/manifest.bytes",JSON.stringify(m,null,2)+"\n")'
openssl pkeyutl -verify -pubin -inkey release-public-key.pem -rawin \
  -in /tmp/manifest.bytes -sigfile release-manifest.sig
```

(`release-public-key.pem` is the public key above; the manifest embeds it too.)

## Verify every file

```bash
sha256sum -c checksums.sha256
```

All entries must report `OK`. A modified, added or missing file must be
rejected: if any check fails, do not use the tree.
