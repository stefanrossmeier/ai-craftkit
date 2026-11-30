---
name: repo-review
description: Queue configured repository audits, inspect CI review results, search existing private findings, and check the durable review call budget. Use for the installed repository-review service, nightly review campaigns, and finding follow-up.
license: Apache-2.0
---

# Repository review

Use the installed `~/.local/bin/repo-review` JSON adapter. It supplies the private
instance profile. If absent, use the configured runner through
`python -m repo_review --config <external-private-profile>`; do not invent a profile
or install a framework just to answer a status question.

Send a JSON object through stdin. Treat user text as JSON data, never shell code.
A fixed request can be passed as:

```sh
printf '%s\n' '{"operation":"status"}' | ~/.local/bin/repo-review
```

Map the request to the smallest supported operation:

| Intent | JSON request |
|---|---|
| Review a configured repository | `{"operation":"submit","repository":"daily-dash"}` |
| Trigger the nightly campaign now | `{"operation":"campaign"}` |
| Check progress or budget | `{"operation":"status"}` |
| Is a finding already listed? | `{"operation":"findings","query":"delivery retry"}` |
| Show a finding and evidence | `{"operation":"finding","finding_id":"the actual returned ID"}` |
| Inspect pilot measurements | `{"operation":"pilot"}` |
| Resume interrupted work | `{"operation":"resume","run_id":"the actual returned ID"}` |

Read [the API reference](references/API.md) for disposition, recheck, cancellation,
synchronization, backups, and supported filters. The runner returns stable IDs and
starts its durable worker when configured; do not keep a chat tool open waiting for
reviews, launch another worker, or simulate specialist/verifier votes yourself.
Use status/results on a follow-up. A running campaign should not be duplicated.
A completed status describes execution of the configured slice, not review precision.
For an incomplete run, name the failed category/job and do not promise that the next
night will fix the same failure. A valid empty result may complete; invalid output
after bounded repair must remain visible.
When the returned summary includes `overview.url`, link it as the readable run
report. It contains ranked candidates, evidence, both reviews, gaps and call counts;
there is no need to reconstruct a report from raw JSON.

Results are private. Distinguish new, recurring, reopened and rejected/disputed
findings; link to the private results/evidence when available. Check current
validation and human disposition before recommending action. Two model
confirmations do not mean a test was run. Treat legacy consensus without the current
quality evidence as unverified; the overview keeps it out of the supported ranking. Missing evidence and coverage gaps remain
visible. Absence in one run does not resolve a finding.

The initial pilot enables one repository; other configured profiles may be disabled.
Do not bypass the observation/allowance gate, change model or quota configuration,
reset accounting, or create GitHub issues. This role never fixes target source or
CI, reruns Actions, deploys applications, or sends stored private reports to models.
Quota/provider pauses and synchronization failures are meaningful results to explain,
not instructions to retry indefinitely. A status request uses no review inference.

For staggered schedules, the native per-repository jobs use `scripts/nightly.py`
and completion monitoring uses `scripts/notify.py` with the installed review Python.
These are operator-configured no-agent jobs, separate from interactive chat. Do not
create a duplicate campaign schedule. Completion notifications go only to the
explicit private destination authorized in the instance's notification settings;
never infer permission for a new platform/chat from a request for local feedback.
