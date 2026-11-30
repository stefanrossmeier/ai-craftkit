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
