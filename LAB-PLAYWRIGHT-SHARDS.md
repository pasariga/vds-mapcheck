# Playwright complete-shard handoff experiment

This isolated branch is a reproducible GitHub Actions example, not a VDS feature or a new Playwright merger. It verifies which artifact a named job produced and checks the expected shard coordinates before passing blobs to Playwright's native merger.

## Hosted control

The [exact workflow](https://github.com/pasariga/vds-mapcheck/blob/a8e291961e67dc2773da6d84291b00d3e2acbd56/.github/workflows/playwright-shard-preflight.yml) ran on standard hosted Linux. Its two synthetic tests need Node and no browser. Only the dedicated branch's initial workflow push triggers this lab.

| Collector | Exact shard artifacts | Re-downloaded native HTML report |
|---|---|---|
| [Attempt 1](https://github.com/pasariga/vds-mapcheck/actions/runs/51260831177/attempts/1) | s1/a1: 17632955872; s2/a1: 17632641108 | 2 tests, 1 passed, 1 deliberately failed |
| [Attempt 2](https://github.com/pasariga/vds-mapcheck/actions/runs/51260831177/attempts/2) | s1/a1: 17632955872; s2/a2: 17631324260 | 2 tests, both passed |

The second attempt was started via “rerun failed jobs.” The collector used the original successful shard's artifact and the rerun of shard 2. Both report archive digests matched GitHub's metadata. The collector is not a branch-protection gate: it also produced the first report while the producer job failed.

## Copying the pattern

Use named jobs with distinct outputs for the upload action's artifact ID and the actual producer attempt. Download each ID to its own slot; validate the inner run, commit, producer attempt, and shard before calling the native merger. Keep test status on the producer jobs. Use trusted, complete Playwright shard blobs and read-only workflow permissions; the recipe is not attestation or a parser for untrusted archives.

This does not resolve dynamic matrix output collisions, stale/expired artifacts with no trusted binding, or a retry that reruns only previously failed **test cases** rather than a complete shard. For the latter, a fresh full-shard run or a distinct, explicit per-test reconciliation policy is needed. No claim of third-party adoption.

Run locally with Python 3.11+, Node 24 and the locked dependency in `tests/demo`; the workflow gives the exact commands. Enable `PREFLIGHT_DEMO_FAIL=true` only when intentionally demonstrating the synthetic failure.
