# Operations

For the execution flow, direct OpenRouter inference path and role-based model
selection, see [how repository reviews run](WORKFLOW.md).

## Install the pinned artifact

Build and test the project using its lockfile. Export locked runtime requirements:

```sh
uv export --frozen --no-dev --no-emit-project --format requirements-txt > runtime-requirements.txt
uv build --wheel
```

Create a dedicated Python 3.12+ environment on the host, install the exported
requirements with hash verification, then install the wheel with `--no-deps`.
Record the wheel SHA-256 and installed versions outside public source. The wheel
contains prompts, contracts, reuse provenance and the original MIT license texts.
Use an immutable environment per artifact hash; stop an active worker before
changing its wrapper. Preserve state/results and the old environment for rollback.

Copy `profiles/examples/pilot.json` into private instance configuration and replace
its illustrative paths, sink and author. Store credentials by reference (`file`,
`env_file` plus variable name, or `environment`). Never put key values in a profile.
Use mode 0700 directories and a 0077 service umask. The state directory must be
outside the results checkout. Keep one authoritative worker for that ledger/sink.

The private Git sink must already have its branch and be writable through gh/Git.
The runner verifies privacy before publishing, adds only its configured prefix,
never force-pushes, and preserves conflicts for the operator. The GitHub visibility read has three attempts, each limited to 20 seconds, with 1 and 2 second delays; a confirmed public destination still fails immediately. An existing dirty
checkout is not overwritten. No result publication to public repositories is allowed.

Initial limits are 150 calls/day and/run, 10 dispatches/minute, 3 hours of active
work, and two bundles/category. The current worker is sequential. Quota is shared
across all runs/roles/keys using this ledger. It additionally retains 20% of the
provider's initially reported remaining daily allowance. Failed, reserved and
ambiguous attempts remain counted. A durable initial-quota baseline also subtracts
completed owned calls if the account metadata lags, so unchanged counters cannot
replenish admission. No paid fallback or fee-bearing tool exists.

## Worker and Hermes

Root-cause evidence lives outside the results checkout at
`STATE/diagnostics/`. `runs/KIND-RUN_ID.jsonl` records checkpoints and command
durations, while `incidents/INCIDENT_ID/incident.json` identifies the stage,
logical review ID, job/call/attempt, HTTP status, errno, tool/interpreter paths,
host PID and disk/memory context. Failed command output, bounded provider error
bodies and exception traces are separate private `.log` files. Model response
and schema details remain in the existing job/call report, correlated by IDs.

Command failures expose only a diagnostic ID in their safe error string.
Incomplete-review notices name at most three failed checks and their diagnostic
IDs. They never include raw stderr, provider bodies, request payloads or auth
headers. Inspect raw evidence locally; it may contain credentials. It is not
exported into the results repository. No diagnostic HTTP/model requests are made.

Directories are mode 0700 and files 0600. Keep 50 run logs per kind (1 MiB cap per
log) and 100 incident folders (64 KiB per raw-output tail). Pruning recognizes only
collector-owned names and markers. Observation failures preserve the original
operation outcome. A checkpoint is written before work starts; correlate its UTC
timestamp and PID with service/kernel journals if a process dies without a finish
event. A SIGKILL or power loss cannot itself write a final diagnostic.

Use one owned user service, e.g. `repo-review-worker.service`, with an absolute
installed wrapper and `--serve`. Use Type=simple, UMask=0077, NoNewPrivileges,
Restart=on-failure with a bounded delay, and private logs. The daemon polls its
local queue without network or exports while idle. One-shot hosts may use `--worker`
to drain once; they must arrange a subsequent drain for submissions arriving later. Submission
uses `systemctl --user start --no-block`; service lifetime is independent of chat.
All callers submit to this worker; its process lock prevents duplicate execution.
A paused provider/quota job resumes on a later submission. Retry count stays bounded.

Install `skills/repo-review/` in Samson's actual skill directory and register its
creation provenance with the host backup registry if present. The skill reads the
JSON interface; it does not replace the model, edit SOUL, or become a global policy.
Verify launch, status, existing-finding search, budget and resume through Samson.

For the initial single-repository pilot, create one native Hermes
**script-only/no-agent** nightly job, initially
01:30 Europe/Berlin. Its script calls `campaign` through the wrapper and returns
quickly. Keep delivery local during the pilot; findings/results live in the private
sink and are available through Samson. No extra model is used by the trigger.
The worker's status is separate from the trigger's successful queue submission.
For Hermes versions exposing the verified native interface, after copying the
skill's nightly script under `~/.hermes/scripts/`:

```sh
hermes cron create '30 1 * * *' --name 'Nightly repository review pilot' \
  --script ~/.hermes/scripts/repo-review-nightly.py --no-agent \
  --interpreter /usr/bin/python3 --deliver local --paused
hermes cron resume <returned-job-id>
hermes cron run <returned-job-id>
```

The inspected version requires resume before run-now. Verify its reported next
run includes the intended timezone. Read-only skill acceptance should use the
actual profile with an explicit free model and bounded turns; this gateway rejects
`--run-budget`, and bypass launches cannot preload skills. Neither limitation
requires changing Samson's global settings.

Do not install a duplicate host cron/timer. Exercise the native job's run-now path
and inspect both its receipt and the resulting worker run before declaring it live.

Only daily-dash is enabled for the pilot. The deployed observation profile starts
with one bundle and at most one candidate per category to preserve headroom after
counted startup diagnostics. The reusable defaults/example show two each; changing
depth is an explicit private-profile decision, with coverage reported either way. llm-gateway and ai-dash have generic
profiles but remain disabled until the observed-night/quality/allowance gate is
assessed. `pilot` records this limitation and never silently enables them.
After assessment, update the private profile intentionally; the normal campaign
will cover all enabled repositories. Cancel obsolete paused runs before changing
their immutable configuration, then submit a new slice. No accounting is erased.

## Interpretation and failures

- Metadata quota requests are not inference calls. Catalog prices/capabilities are
  checked each run; provider quota observations may lag completed local receipts.
- Every model POST is reserved before dispatch. Unknown calls retain uncertainty;
  backing off or restarting does not refund them. Other applications and interactive
  Samson turns are external usage; account counters and local receipts are separate.
- An invalid model response gets at most one repair. Unsupported citations fail
  validation. A provider failure pauses work; no automatic unlimited retry exists.
- A complete bounded slice may have unresolved candidates, omitted source, or missing
  CI permissions/logs. No finding is resolved merely because it was not rediscovered.
- If results push fails, inspect `storage_sync_failed`. Retry synchronization before
  inference; completed model jobs are reused. Resolve Git conflicts deliberately.
- Missing/corrupt initialized ledger state disables admission. Do not delete state,
  change keys, or create another state directory to regain budget.
- On reported positive cost from a supposedly free response, a durable billing stop
  blocks further calls. Reconcile the receipt/account before an operator clears it.
- Compare nightly `report.json`, job coverage, source omissions and provider counters.
  The `pilot-assessment.json` request scenario is a measurement, not a quality guarantee.

## Backup and recovery

After each drain, create a consistent SQLite backup outside Git. With
`backup_recipient_file` configured, age-encrypt a ZIP containing that snapshot and
its reference-only private profile into the private result sink. The recipient can
be the existing host backup recipient; its decryption identity stays offline.
Credentials themselves are not copied into this archive. They must remain in the
operator's separately backed-up credential store. Keep the archive hash receipt.

A `backup` request repeats maintenance without model inference. During the pilot,
retain snapshots and evidence; automatic destructive retention is disabled. Review
size/history growth before adopting a retention policy. Local snapshots alone do
not protect against host loss; verify the encrypted remote export.

To restore: fence the old worker/schedule, decrypt the new archive on an isolated
host, verify the snapshot with SQLite integrity_check, restore review.sqlite and
private profile into private directories, clone the private results branch, then
rebuild the finding index from its validated records. Keep the restored call ledger;
do not restore only findings into an empty operational state. Recreate source caches
from public Git, install the exact artifact/locked environment, restore credential
references from their own backup, and verify read-only status/accounting first.
Re-enable one worker and one schedule only after the old instance is fenced.


## Upgrade to quality protocol v2

Release 0.2 improves product scope and static counterevidence retrieval, and records
structured requirement/reachability/assumption checks. Keep the existing state and
private result checkout. Do not delete the ledger or reinitialize accounting. Finish
or cancel old queued/paused inference work before changing its configuration;
prepared pre-v2 inference jobs are not mixed into new-v2 jobs. Publication-only
recovery remains inference-free. Retain the previous immutable release for rollback,
and fence unfinished new-protocol work before rolling back to old execution code.

Read `index.md` under the configured results prefix, or the profile's `overview.md`.
Each run has its own overview with evidence and both reviewers' reasons, including
when results are empty, unverified, rejected, interrupted or incomplete. `status`
returns an overview link after local generation. Existing canonical records and
historical reports are not automatically dismissed or reclassified by the upgrade.

## Staggered repository schedules and completion notifications

After the owner explicitly enables additional repository profiles, create one native
Hermes **no-agent** trigger per repository. Use the skill's `scripts/nightly.py` with `--repository <profile>` and
`--timezone <zone>` through a small instance-owned wrapper
under `~/.hermes/scripts/`. The wrapper submits `nightly:YYYY-MM-DD`; repeated
invocations are idempotent for that repository/date. Replace the old campaign job
rather than leaving both schedules active. Leave trigger delivery local so queue
acknowledgements do not appear as completed reviews in chat.

Choose spacing from observed durations, with headroom. The authoritative worker
remains sequential: when a review exceeds its slot, later submissions wait in its
queue. A schedule is a start request, not a promise of completion by the next slot.
For three profiles with one bundle/category and one candidate/bundle, nine discovery
and eighteen verifier jobs use at most 54 attempts per profile at the two-attempt
bound. A shared daily cap of 200 covers the 162-attempt scenario while preserving
provider-reserve admission. Different depth or category counts require recalculation.
Never reset the ledger to enable rollout or bypass provider exhaustion.

Install the skill's `scripts/notify.py` under the Hermes scripts directory and run
it every five minutes with `--no-agent --deliver local` and the **installed review
venv's Python interpreter**. The script invokes `repo_review.notifications`; it
reads a separate private `~/.config/repo-review/notifications.json`:

```json
{
  "schema_version": 1,
  "enabled": true,
  "target": "telegram:123456789",
  "hermes": "/absolute/path/to/hermes",
  "not_before": "2027-01-01T00:00:00+00:00",
  "max_attempts": 3,
  "retry_seconds": 300,
  "max_recovery_wakes": 3
}
```

The chat ID and activation timestamp are illustrative; set the explicitly authorized
private destination and first intended night. This prevents delivery of historical
acceptance/pilot runs. Only nightly review runs are eligible. Complete results are
sent after their private Git push (or filesystem persistence), with P1/P2 candidates
only when both fresh quality-gated votes support them. Otherwise the message says
that no high-ranking findings were verified. Counts, request allowance, unknown
costs and the per-run overview link remain visible. Incomplete/paused/sync failures
are distinct; absence of high-ranking findings never clears omitted source.

The monitor can wake a due provider retry or publication recovery at most three
times per run, respecting captured retry deadlines. Engine attempt limits, immutable
configuration and call admission remain authoritative. Budget pauses are reported
rather than bypassed. Triggers and notification/recovery control use no model calls.

Delivery uses `hermes send` with a file and an explicit destination. A successful,
non-skipped acknowledgement is required. A separate durable outbox records attempts
before sending, deduplicates unchanged run states and supersedes stale pending
alerts. Failed/ambiguous delivery gets at most three attempts; a crash between send
and acknowledgement can cause a duplicate, since Telegram has no client idempotency
key. Delivery failures remain in the private outbox/Hermes history. Preserve the
notification database during upgrades; published notification JSON provides recovery
records, not permission to resend acknowledged messages blindly. Model text cannot
request file attachments. Receipt publication shares the worker lock and defers
while inference/export is active. Exported receipts live under `notifications/`
in the configured private result prefix.

Keep all instance wrappers, chat IDs, cron IDs and deployment receipts outside the
public repository. Verify the three future fire times, the notification interpreter,
privacy of the sink and an authorized delivery acknowledgement before declaring the
schedule active. Test submission wrappers with a fake adapter so verification does
not start a review before the intended first slot.
