# CI / runner security notes

- **Self-hosted runners never execute `pull_request` code.** Any workflow that
  targets `runs-on: [self-hosted, …]` must be `push`- or `workflow_dispatch`-only;
  a PR from a fork would otherwise run unreviewed code on a machine that holds
  deploy credentials and the checkout.
- Workflows default to `permissions: contents: read`. Write scopes are granted
  per job and only where a step genuinely needs them.
- Nothing that runs on our infrastructure downloads and executes an unpinned
  installer (`curl … | sh`). Vendor packages come from signed apt repositories
  with a pinned keyring; standalone binaries are pinned by version **and**
  sha256 in the Dockerfile.
- No workflow pushes to `main`. Automated content changes (e.g. graphify) open a
  pull request a human merges.
