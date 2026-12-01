# Agent interface

Python callers use `Application(private_config_path).request(request_object)`.
A process adapter accepts one JSON object on stdin and prints
`{"ok": true, "result": ...}` or `{"ok": false, "error": ...}`. Run it as:

```sh
printf '%s\n' '{"operation":"status"}' | python -m repo_review --config /private/profile.json
```

A deployed `~/.local/bin/repo-review` wrapper can supply the external profile.
Keep arbitrary request text in JSON, never interpolated into shell code.
No request can specify executable commands, provider credentials, model overrides,
source remotes, or destination paths. Configure those outside the agent request.

| Operation | Request fields | Behavior |
|---|---|---|
| submit | repository profile name; optional trigger_id, start_worker | Queue one review; return existing active/idempotent run when appropriate. |
| campaign | optional trigger_id, start_worker | Queue each enabled repository; default trigger is its Berlin calendar date. |
| smoke | repository; optional trigger_id, start_worker | Three counted JSON compatibility calls, not a code audit/pilot night. |
| status | optional run_id | Run summaries, call outcomes, local allowance, last provider observation and backup. |
| findings | optional repository, state, category, query, limit, priority, path, fingerprint, sha, validation | Search open/closed private registry records; output at most 100. |
| finding | finding_id | Return issue-shaped finding, evidence, verification and rule provenance. |
| disposition | finding_id, state, reason | Record open/accepted/deferred/dismissed/resolved with a reason; preserves history. |
| recheck | finding_id; optional start_worker | Prioritize affected public source in a new review; never send the private old report. |
| resume | run_id; optional start_worker | Continue queued/paused work or retry result synchronization. |
| cancel | run_id, reason | Stop later admission; an in-flight call remains counted and may complete. |
| sync | none | Publish pending registry exports without inference. |
| backup | none | Consistent local ledger snapshot and optional encrypted Git export. |
| preflight | none | Read quota/catalog metadata; no inference. |
| pilot | none | Empirical calls, distinct completed nights, repeated SHA runs, new/recurring findings and human dispositions. |
| work | none | Drain durable work; intended for a background service, not a long agent tool call. |

`python -m repo_review --config ... --worker` drains once; `--serve` stays available
for later queued submissions. Neither is a product CLI.
Without a configured `worker_service`, submission only queues: the workflow host
must run the worker in its own durable process. With it, submission starts the owned
user service using `systemctl --no-block`; an existing active service is not duplicated.

A complete slice is not a clean whole-repository verdict. Inspect `coverage`,
`source_omissions`, CI collection errors, job results, and candidate validation.
`source_supported` means two separate evidence-grounded verifiers confirmed the claim;
it does not mean a test or exploit was run. `needs_validation` does not count as a
confirmed defect. No automatic resolution from absence. Rejected and disputed
candidates remain auditable; human disposition is independent of model validity.

A finding contains a stable `RR-<uuid>` ID, GitHub-compatible issue fields, null
GitHub-assigned identifiers, inspected full commit SHA, evidence with exact quotes
and content hashes, typed captured CI evidence, call receipts and upstream rule provenance. Source line numbers
are not identity. Conservative root matching uses mechanism plus path/symbol or
matching blob; ambiguous matches remain separate with possible-duplicate links.
See packaged `assets/schemas/` for machine contracts.

Result files are under the configured prefix: `repositories/<profile>/findings/`,
`observations/`, and `runs/<id>/` with source/CI evidence, jobs and call receipts.
Reports serialize local export status before pushing; `status.storage_receipt`
is the authoritative push receipt. Raw jobs include only supplied public source
and current candidates; they remain private artifacts. The API never posts issues.

Source locations are checked against supplied excerpt ranges, and the runner extracts
quotations from the pinned blobs. An unrecognized model symbol is retained as
`declared_symbol` with `symbol_match: unverified`, not treated as a verified anchor.
CI citations use typed `reference_id` values (run/job/check/status/workflow/log),
preserving the distinction between a check ID and its workflow run.

Verifiers cite code through `locations` and CI records through `ci_evidence_ids`;
a CI-only observation may be confirmed without inventing a source-file location.
Model consensus can still be wrong. Human triage and the pilot precision gate remain
necessary; unsupported P0 severity is left unassigned. A crash after export is
recovered as a synchronization-only task, without repeating completed model work.


## Quality-v2 results and Markdown overviews

New review runs have `quality_protocol: 2`. Product subjects are separated from
supporting evidence and copied development tooling. Reviewers receive bounded
static import/caller/contract/test context, a repository inventory distinguishing
omitted content from absence, and explicit context gaps. Confirmations must cite
requirement/counterevidence, establish reachability, and have no unresolved
assumptions. A maintenance preference cannot justify a defect; trusted operator
configuration alone cannot justify an external-input security vulnerability.
Unproven confirmations become UNCERTAIN with retained quality-gate reasons.

Each run exports `overview.md` beside `report.json`, `jobs.json`, `calls.json` and
`report.md` (a compatible copy of the overview). The profile's `overview.md` is a
stable latest view. The result prefix's `index.md` links the configured profiles.
Status/submit/resume summaries include `overview.path` and, for Git storage,
`overview.url` after local generation. A failed push can leave that URL unavailable;
consult `storage_status` and `storage_receipt`.

Ranking uses this run's immutable observations, not a newer canonical finding body.
It separates provisional support, unresolved/legacy candidates and rejected claims,
and includes source/CI links, both verdict explanations, gaps and request counts.
Canonical finding dispositions remain separate and history is preserved. Generating
or synchronizing the overview makes no inference call. Old model-consensus records
without quality-v2 evidence are retained but are not ranked as newly supported.

A queued cancellation is exported by the worker without inference. Older unfinished
runs with prepared pre-v2 jobs fail closed on protocol migration; preserve the old
report and submit a new slice instead of mixing incompatible reviewer contracts.

The free-model catalog controls reasoning capabilities. Discovery and verification
use separate `limits.discovery_reasoning_tokens` and `limits.verifier_reasoning_tokens`
budgets (each defaults to 1,500, at most one third of the combined output allowance),
only when explicit token-budget support is advertised. Zero disables a role budget;
smoke never enables reasoning. Internal reasoning is excluded
from returned/stored content, and the same one-dispatch accounting boundary applies.


## Evidence contract revision 3

Version 0.3 retains quality protocol 2 and adds `review_contract_revision: 3`.
Prepared older inference jobs fail closed on upgrade; publication-only recovery
remains possible. Submit a new slice instead of mixing contracts in an old run.

Tests reviews keep runtime subject paths and explicitly list `test_subject_paths`
that import the subject or have its exact test filename. Only `test_gap` candidates
can anchor on these supplied tests. Related contracts and direct tests are selected
before broad filename matches; unrelated supporting files cannot become subjects.
Repair prompts restate eligible scope and permit an honestly limited empty result.
A failed job remains incomplete; invalid output is never silently counted as clean.

Verifiers return `absence_scope` and `absence_scope_locations`. A strictly local
absence-of-control claim needs a complete supplied enclosing definition/file. It is
not blocked by unrelated omissions. Whole-repository missing-test/policy claims
still require complete inventory/context; external-system assumptions cannot be
proved by local source. Missing decisive counterevidence citations trigger one
bounded repair, and unresolved premises prevent both confirmation and rejection.

Relevant HTTPX excerpts receive a small attributed, dated official-documentation
reference distinguishing phase/chunk timeouts from total elapsed-time deadlines.
It is packaged context, not runtime reproduction or a live browsing tool.


HTTP exchanges have an elapsed-time deadline as well as socket inactivity timeouts,
so provider keep-alive bytes cannot hold the worker indefinitely. Interrupted or
timed-out inference remains counted with ambiguous outcome. The transport requires
a POSIX main process and refuses to replace an existing alarm; other workflow hosts
should use the process JSON adapter. Configure `timeout_seconds` for the model's
observed latency; increasing it does not increase the request allowance. Validation
errors identify schema field paths/constraints without echoing model-supplied values.

### Recovery after verification-context preparation failure

After installing the context-budget fix, `resume` also accepts a failed revision-3
review whose last error is `Candidate verification context exceeds input bound`,
with unchanged configuration, completed discovery and no verification dispatches.
It preserves pinned source/CI, completed jobs, attempts, all ledger entries and
prior errors, and records a recovery entry. Other failed runs need a new slice.
Verification budgets the complete serialized prompts for both roles, reserves
2,500 characters for repair, and removes only uncited supporting excerpts while
recording explicit context gaps and rebuilding the output schema. Cited source is
never removed to make a prompt fit. Oversized claim batches are split.
