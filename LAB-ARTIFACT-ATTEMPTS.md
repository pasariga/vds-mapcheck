# Artifact attempt lab

This is an isolated GitHub Actions experiment on a non-release branch. It does not change VDS Mapcheck, its main branch, or its releases. The workflow deliberately fails producer B on the first attempt, then calls for a single **Re-run failed jobs**. The files are synthetic JSON receipts; no project data is uploaded. Artifact retention is one day.

## Hosted result

[Run 51258089320, attempt 2](https://github.com/pasariga/vds-mapcheck/actions/runs/51258089320/attempts/2), commit `8efad4cd395f743d3f03c8e9a8424a5785ff3f76`. The run used the pinned official upload-artifact v7.0.2 and download-artifact v8.0.2. The collector observed:

| Download | Receipts for producer A | Receipts for producer B |
| --- | --- | --- |
| Default, by name pattern | Attempt 1 | Two from attempt 1 and two from attempt 2 |
| Explicit same run with actions token, by name pattern | Attempt 1 | Same mixture |
| Exact artifact IDs from producer job outputs | Attempt 1 (17631382499) | Attempt 2 (17630882479) |

One B receipt from attempt 1 had no replacement. One constant-name B receipt was overwritten and acquired a new ID. Name-pattern downloads succeeded even though their result was not one receipt per producer. The jobs listing assigned A a new ID marked attempt 2, but both A job IDs returned identical logs with the original upload. No A2 receipt was observed. Do not treat an attempt number or a job ID as evidence of a fresh upload.

## Use in a workflow

Give each producer upload an attempt-specific name. Export the returned artifact ID as a job output and consume the IDs from the expected producer slots rather than a run-wide glob. Before merging, check that each expected slot is present exactly once and that its receipt belongs to that run, commit and producer. Allow a retained prior attempt only when expected; an artifact absent or of unknown origin is not a passing result. Check the downloaded set even when the download step succeeds.

This experiment verifies the described workflow and versions on one hosted run. It does not establish retention behavior for every workflow, action version, or GitHub installation.
