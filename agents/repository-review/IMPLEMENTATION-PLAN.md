# Repository review system implementation plan

Status: approved direction; implementation pending. Updated: 2026-11-30.

This document consolidates the requested system, pilot, operational rollout, and
acceptance criteria. The accompanying [reuse assessment](REUSE-ASSESSMENT.md) pins
inspected licenses, source files, fit decisions, and runtime adoption gates.
The current change adds planning documents only. Implementation is complete only
after the runner and skill are installed, exercised through Samson,
and the agreed nightly schedule has been activated and verified.

## 1. Objective and scope

Build a new, reusable repository-review system in `ai-craftkit`, under
`agents/repository-review/`, with an accompanying `skills/repo-review/` skill.
Do not modify `agents/review-board/`. Its discovery and fresh-verifier protocol is
an inspiration, not the implementation surface for this project.

Primary use is Hermes Samson on agenter. Future agentic workflows must be able to
invoke the same implementation. A human-facing CLI is optional: add a small script
entry point if it simplifies Hermes integration, unattended execution, or testing;
do not build a command framework or large option surface as a product requirement.

Initial targets, in rollout order:

1. `stefanrossmeier/daily-dash`: single-repository pilot.
2. `stefanrossmeier/llm-gateway`.
3. `stefanrossmeier/ai-dash`.

The eventual schedule is one nightly review of each repository. All nine review
categories are required. Start with one repository to measure quality and allowance
before enabling the other two. Reviews produce findings and improvement proposals;
they do not modify target source, fix CI, deploy applications, publish issues, or
merge changes in the reviewed repositories.

Initial findings storage is the operator-created private `review-results`
repository, verified private on 2026-11-30. Store the actual remote, credentials,
branch, runtime paths, and schedule in an external private instance profile.
Storage must remain configurable. GitHub Issues is a future destination; do not
implement an issue publisher in this release.

## 2. Agent interface and architecture

Expose a small Python application interface with structured requests/results:

- Submit a review for a configured repository or nightly campaign.
- Inspect run status, coverage, storage synchronization, and call consumption.
- List/search findings and retrieve a finding with its provenance and history.
- Resume interrupted work and recheck selected findings.

Use the same interface from the Samson skill, any minimal process entry point,
and future workflow adapters. A request identifies a profile and repository; it
must not accept arbitrary shell text from a model. Return stable run IDs and
machine-readable status, with a concise human summary.

Keep responsibilities explicit:

- Core: review jobs, evidence, finding lifecycle, coverage, and budget admission.
- Adapters: Git/source snapshots, GitHub read-only CI inspection, model transport,
  private result storage, and approved sandbox checks.
- Skill: translate agent requests into application operations and explain stored
  results; do not reimplement state management in conversational prompts.
- Worker: execute durable queued jobs independently of the initiating chat.

A single-host durable worker with locks and checkpoints is sufficient initially.
Do not introduce a distributed queue, web dashboard, or general agent framework.

```mermaid
flowchart TD
    A[Samson or another agent] --> B[Submit structured review request]
    B --> C[Pin source and collect CI evidence]
    C --> D[Build category review bundles]
    D --> E[Independent discovery]
    E --> F[Match existing findings and verify claims]
    F --> G[Persist private records and coverage]
    G --> H[Report new and recurring findings]
    L[Durable request ledger] -. admission and receipts .-> E
    L -. admission and receipts .-> F
```

## 3. Required review categories

| Category | Questions and evidence |
|---|---|
| Correctness | Logic, calculations, contracts, timestamps, edge cases, invalid assumptions. |
| Reliability | Retries, interruption, partial failure, concurrent execution, idempotency, duplicate delivery. |
| Security and privacy | Authorization, credentials, untrusted input/output, network/filesystem boundaries, data exposure. |
| Code quality and technical debt | Complexity, duplication, coupling, obsolete code, maintenance cost, smallest useful improvement. |
| Tests | Missing scenarios, weak assertions, excessive mocks, test behavior that could pass despite a real defect. |
| Architecture and specifications | Documented invariants, dependency direction, ownership boundaries, requirement/implementation gaps. |
| Dependencies and operations | Dependency exposure, reproducibility, deployment assumptions, backup/restore, operational checks. |
| LLM integration | Output validation, prompt injection, model capabilities, bounded requests, accounting, recovery. |
| CI health and effectiveness | Failing, incomplete, missing, stale, flaky, or insufficient checks and concrete improvements. |

Each category has a versioned prompt/checklist, applicability rules, evidence
requirements, relevant deterministic inputs, and examples of valid findings and
unsupported speculation. Adapt the selected Matt Pocock, Cloudflare, and Alireza
Rezvani criteria identified in Section 11; do not install their full workflows.
Fold standards/specification criteria into existing bundles rather than adding
unmetered reviewer calls. All categories are represented in the pilot. Record
not-applicable categories with a reason; budget omissions are incomplete coverage.
Cloud/IAM/Kubernetes, browser, native-binary, and tenant-isolation rules require
actual target features; a vendor name is neither a requirement nor an exclusion.

Keep behavioral defects, security vulnerabilities, hardening suggestions, CI
improvements, test gaps, and debt proposals distinct. Debt needs a maintenance
cost and benefit/effort explanation. A missing defense is not a demonstrated
vulnerability when another boundary already prevents the attack. Style preferences
alone are not actionable defects.

Repository-specific priorities:

| Repository | Initial emphasis |
|---|---|
| daily-dash | Retrieval intervals/DST, data transformations, persistence before delivery, retry duplication, source failures, architecture contracts. |
| llm-gateway | Authorization, credential isolation, egress, accounting precision, concurrent admission, request recovery, capability enforcement. |
| ai-dash | Evidence provenance, ranking/consolidation, malformed source content, retrieval windows, delivery recovery, private backing storage. |

Use documented project invariants and approved checks. Do not impose imaginary
multi-tenant requirements on documented single-operator applications.

### CI inspection

Collect workflow YAML and invoked check scripts, test/lint/type/build configuration,
and accessible required-check/ruleset configuration. Read recent GitHub workflow
runs, jobs, steps, check runs, and legacy commit statuses. Paginate bounded queries
and report incomplete collection. Begin with the default branch and the pinned
reviewed commit; PR-specific review is an explicitly selected scope.

Look for:

- Failing checks on the reviewed commit and recurrent failures in a configurable
  recent history window.
- Checks still queued/running beyond configured thresholds; cancellation,
  skipped/neutral results, and missing runs require separate interpretation.
- Disabled workflows, event/path filters that omit relevant changes, broken job
  dependencies/matrix aggregation, and changes to required check names.
- Failure suppression through `continue-on-error`, shell handling, or jobs that
  do not execute their stated checks.
- Gaps between documented local gates and actual CI, missing meaningful security,
  test, typing, packaging, or coverage checks, and reproducibility weaknesses.
- Repeated reruns consistent with flaky behavior; distinguish infrastructure
  failures, configuration defects, code failures, and improvement proposals.

Bind each CI observation to the actual run/job IDs, attempt, event, head SHA,
status/conclusion, collection timestamp, and relevant sanitized log evidence.
A successful older SHA does not establish success for the reviewed SHA. A pending
run is not a failed check. Unavailable logs/permissions are missing evidence.
Proposals should explain the risk, concrete change, and an acceptance check.
Never rerun workflows or mutate Actions, rulesets, or required checks in this role.

## 4. Review protocol and repeated runs

1. Resolve the configured ref to a full immutable Git commit SHA. Review a clean
   dedicated snapshot. Default to refusing dirty working trees; local dirty-tree
   support can be added later with explicit content hashes and a distinct scope.
2. Record the source manifest, parent/base SHA when comparing changes, configuration
   digest, prompt/schema versions, tool versions, and model identities.
3. Load the finding registry and prior observations. Existing private findings
   inform local matching; do not automatically include them in free-model inputs.
4. Collect fresh CI state and available approved deterministic evidence.
5. Build bounded bundles from source plus necessary callers, contracts, tests,
   and documented requirements. File selection is code, not a model promise.
6. Run category discovery in isolated contexts. Do not show discovery workers one
   another's answers. No credible finding is an acceptable result.
7. Check paths, ranges, quoted source, and root-cause duplicates mechanically.
   Preserve per-run candidates/observations even when matched to an existing ID.
8. For substantive defects, run two separate fresh verifiers against the same
   claim and underlying evidence. Hide discoverer confidence/severity and the
   other verifier's verdict. Store actual invocation IDs; never simulate votes.
9. Distinguish supported source reasoning, observed reproduction, disputed claims,
   rejected claims, and unresolved evidence. Two agreeing models are not proof.
10. Persist records, coverage, accounting references, and immutable run reports
    before synchronization and notification. Resume without repeating completed jobs.

Baseline reviews can report pre-existing defects. Incremental comparisons record
introduced/pre-existing/unknown provenance instead of dismissing existing bugs.
Tests are only claimed as executed when a captured execution receipt exists.
Debt and improvement proposals use evidence validation and benefit/effort review;
they do not need to masquerade as two-verifier bug confirmations.

### Unchanged source policy: deliberately defer skipping

An unchanged Git SHA does not guarantee no new findings. Later runs can explore
new surfaces, use different evidence, improve analysis, or observe changed CI and
dependency advisory data. A previously missed defect is still new to the registry.

For the pilot, do not skip model review merely because the source SHA is unchanged.
Run at least five nightly reviews, preferably seven, including several on an
unchanged SHA. Record reviewed bundles, sampling choices, and model/prompt settings.
Measure newly accepted findings, stronger evidence, duplicate rate, and marginal
requests per useful finding for those repeats.

Only after those measurements, propose a separate optimization decision. Possible
future reuse keys include source and context hashes, configuration, prompts,
models, check results, and freshness of external evidence. CI inspection stays
fresh, and periodic deeper review remains possible. This plan does not authorize
implementing an unchanged-SHA skip rule during the initial pilot.

## 5. Issue-compatible findings and provenance

Use a versioned JSON envelope containing an issue-shaped projection and separate
review metadata. Supported issue fields include `title`, Markdown `body`,
`labels`, `assignees`, nullable `milestone`, `state`, `state_reason`, and
created/updated/closed timestamps. Title/body/labels/assignees/milestone map to
issue creation; lifecycle fields map to later updates. Null optional fields and
unsupported repository-specific fields must have documented handling.

GitHub-assigned `id`, `number`, and `html_url` remain null until publication exists.
Use stable internal UUIDs and readable finding IDs; never invent a GitHub issue
number. Observations/comments can be retained as internal events. The versioned
schema and mapping prepare for a future exporter, but no issue writer ships now.

Required review metadata:

- Repository identity, stable finding ID, category, finding kind, rule/check ID,
  root-cause fingerprint, and related/superseded finding IDs.
- Priority and impact rationale where supported, confidence, validation status,
  workflow status, and introduced/pre-existing/unknown classification.
- First seen, last seen, last checked, occurrence count, inspected full commit
  SHA, optional base SHA, affected paths/symbols, and observation/run IDs.
- Discovery and verifier call IDs, prompt/configuration digests, model/provider
  identities as reported, and unresolved assumptions.
- Explicit evidence records and per-observation history. A finding-level latest
  SHA is a convenience; preserve all historical observation SHAs.

Evidence must provide provenance, not just a prose assertion. Each record has an
ID, kind, evidence label (`verified`, `inferred`, `uncertain`, or `missing`),
claim it supports, source locator, collection timestamp, and integrity hash where
applicable. Use SHA-pinned source permalinks, repository-relative paths, symbols,
line ranges, blob/content hashes, and short sanitized excerpts. For tests/checks,
include the approved invocation, tool version, exit result, artifact pointer/hash,
and execution environment identity. For CI, include actual run/job/attempt/head
SHA and API/log artifact pointers. External advisory evidence needs a source URL,
retrieval date, affected version, and retained sanitized evidence where permitted.

Record rule provenance separately from target evidence: local rule ID/version,
prompt digest, and, for adapted rules, the reuse-manifest entry identifying the
upstream repository, SHA, file, license, and local modifications. Do not conflate
the upstream rule SHA with the inspected target SHA.

Do not use mutable branch links as the only evidence. Validate paths/ranges and
excerpts against the recorded snapshot. Evidence pointers must remain usable
without a temporary working directory. Missing evidence is explicit. Avoid secret
values, full sensitive logs, and unverifiable assertions attributed to tools.

The issue body is readable Markdown: problem, impact, affected revision, trigger,
expected/actual behavior, evidence, suggested improvement, regression test or
acceptance criteria, and unresolved assumptions. Render it from canonical records.

### Registry and finding lifecycle

Search open and closed findings before creating a record. Combine repository,
rule/category, subsystem or symbol, normalized root cause, and evidence. Wording,
line numbers, model choice, or source SHA alone must not create new identities.

| Match | Registry action |
|---|---|
| Same unresolved root cause | Append observation to the existing finding. |
| Same cause with stronger evidence | Preserve ID; update evidence/verification history. |
| Resolved issue recurs | Reopen with a regression observation. |
| Similar symptom, different cause | Create a linked finding. |
| Ambiguous match | Keep separate candidates and mark possible duplication. |

Separate validation (`candidate`, `source_supported`, `reproduced`, `rejected`,
`needs_validation`) from workflow (`open`, `accepted`, `deferred`, `dismissed`,
`resolved`). No longer observed does not mean resolved. Recheck before resolution;
otherwise mark evidence stale or coverage incomplete. Preserve dismissal rationale
and avoid rediscovering unchanged dismissed proposals without new evidence.

Agents must be able to list/search by repository, state, category, priority, text,
location, fingerprint, and last-seen SHA. Reports separate new, recurring,
reopened, materially changed, resolved, rejected, and disputed records.

## 6. Private configurable storage

Implement filesystem/private-Git storage behind a small interface. Keep canonical
finding records and append-only observations, immutable run reports, coverage
records, and sanitized daily accounting exports. A local SQLite index is
rebuildable from canonical records; operational accounting remains transactional.

Suggested result tree:

```text
repositories/<repo>/findings/<finding-id>.json
repositories/<repo>/observations/<run-id>.json
repositories/<repo>/runs/<run-id>/report.json
repositories/<repo>/runs/<run-id>/report.md
repositories/<repo>/runs/<run-id>/evidence/
repositories/<repo>/coverage/
accounting/daily/
```

Configure remote, branch, path prefix, local checkout, and retention externally.
Verify destination privacy before publishing and refuse public destinations in
the initial profile. Keep write credentials scoped to the results sink; target
repository inspection uses read access. Serialize result writes and pushes, handle
non-fast-forward changes without force, and stop on unresolved conflicts.

Persist locally atomically before push. Failed push leaves a recoverable pending
export and visible synchronization failure; do not repeat inference to republish.
Validate imported remote schema/state before allowing concurrent/manual runs to
change findings. Multiple active writers require explicit coordination; the first
release supports one authoritative worker and clients submitting to it.

Changing sinks preserves stable IDs/history and never resets request consumption.
Back up the operational ledger separately from generated reports, using consistent
database snapshots. Do not commit a live database or rely on Hermes backup to cover
application state automatically. Define retention for raw outputs/logs separately
from long-lived findings and evidence; provide a tested restore procedure.

## 7. Models, privacy, and transport

Verified catalog choices on 2026-11-30:

| OpenRouter ID | Initial use | Capability note |
|---|---|---|
| `nvidia/nemotron-3.5-super-vl:free` | Discovery and one verifier | Schema-constrained output is listed. |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | Independent skeptical verifier | Free endpoint does not enforce `response_format`. |
| `nvidia/nemotron-3.5-lightning:free` | Evaluate for small tasks | Free endpoint does not enforce `response_format`. |

These are provisional role assignments, not measured quality rankings. All three
currently list approximately 1M-token context; use much smaller relevant bundles.
Check availability, price declarations, context/output limits, and capabilities at
implementation and run preflight. Validate responses locally; at most one bounded
repair request per job, charged to the same allowance. Invalid output cannot yield
a passing or complete review.

Use configurable role aliases and a small transport interface. Prefer the existing
LLM Gateway for its per-project configuration, receipts, and recovery if capability
smoke tests pass. Configure a separate review project with private state; when
reviewing gateway source, use a pinned deployed release. Free-only gateway aliases
may require runner-controlled explicit alternate aliases instead of gateway
fallbacks. Do not bypass strict capability checks to make a route appear supported.

A direct OpenRouter adapter is an alternative only if needed for compatibility or
portability; avoid building two production transports before evidence requires it.
No silent paid fallback, arbitrary automatic model router, or fee-bearing tools.
Record requested/resolved model and pricing/capability snapshot; unknown cost stays
unknown even when the catalog declares zero token pricing.

NVIDIA free endpoints state that inputs must not contain confidential information
or personal data and that session data is logged. Public committed source can be
reviewed under the selected policy; exclude credentials, private deployment data,
and private finding history from those inputs. Private Git storage prevents public
publication, not provider access: the provider sees generated findings too. If
provider confidentiality is required, choose a permitted private/local inference
route for the whole sensitive review. Redaction alone is not a confidentiality
guarantee. Keep Samson's conversational model separate from the review aliases;
configure and account for its control calls if they must also remain free.

## 8. Mandatory call ledger and allowance estimate

### Verified policy and account preflight

OpenRouter currently publishes 20 requests/minute for free variants, with 50/day
below its credit-purchase threshold and 1,000/day after at least $10 in lifetime
credit purchases. Failed attempts count. Documentation notes the higher tier begins
at $9 to absorb top-up fees. The user's actual account tier is not yet verified.
Read `GET /api/v1/key` and its `free_model_daily_requests` counters at preflight and
periodically during work. Do not equate a non-free account flag with the higher
request tier. Quota windows are UTC; the nightly schedule uses Europe/Berlin.
Additional API keys are not independent free allowances.

### Estimate assumptions

Model analysis is bounded: deterministic code prepares context; each discovery
bundle normally uses one inference request. Initial bundle targets are roughly
12k-24k input tokens, adjusted to actual code/context size. A category may require
multiple bundles. The examples assume all nine categories apply, two optional
context/planning calls, and at most six self-contained candidate claims per
verification batch. Each batch gets two fresh verifier calls. Count any retrieval
follow-up, formatting repair, retry, or extra tool-loop continuation separately.

For planning, reserve 25% on top of the base requests:

`base = 2 + 9 * bundles_per_category + 2 * ceil(unique_candidates / 6)`

`planned = base + ceil(0.25 * base)`

| Scenario, one repository | Bundles/category | Unique candidates | Base requests | Planned incl. reserve |
|---|---:|---:|---:|---:|
| Compact | 2 | 12 | 24 | 30 |
| Typical | 4 | 30 | 48 | 60 |
| Large | 8 | 60 | 94 | 118 |
| Stress | 16 | 120 | 186 | 233 |

These are explicit workload assumptions, not measured review performance. A batch
must fit the context and preserve sufficient independent verification; split it
when necessary and charge additional calls. A 25% reserve is not permission for an
unbounded agent loop. Reused prompts are criteria within these jobs, not permission
to run nested skill orchestrators. Optional engine adapters must expose and admit
every inference dispatch/retry; otherwise the estimates and ledger are invalid.
Source size, follow-ups, and model failures can exceed the reserve. Keep adapted
prompts compact, deduplicate overlapping criteria, and measure prompt overhead.

Decision: a verified 1,000/day tier is plausibly sufficient for three bounded
nightly reviews. Typical load is 180/day; large load is 354/day, before separately
measured Samson overhead and other applications. Stress load is 699/day and would
exceed the proposed review budget. Complete baseline audits may span multiple
nights. Do not promise full-repository deep coverage for a fixed call count.

At the 50/day tier, a compact 30-call pilot is plausible, while typical 60-call
reviews and three-repository rollout are not. Reduce work and carry it forward,
or establish the higher tier; never compensate with undisclosed paid requests.

### Admission and accounting

| Control | Starting policy |
|---|---|
| Single-repository pilot ceiling | 150 requests/day, further limited by actual available quota |
| Three-repository system ceiling | 600 requests/day |
| Nightly per-repository ceiling | 150, including retries/verification |
| System reserve after three allocations | 150 for control calls/recovery/manual use; not assumed unused |
| Rate/concurrency | 10 request dispatches/minute; at most 2 inference requests in flight |

For the pilot, additionally leave 20% of provider-reported remaining daily quota
unused by this system. Thus a fresh 50-call tier can admit at most 40, and the
compact profile targets 30. At higher tiers the 150 pilot cap usually dominates.
All limits are external configuration, enforced together; external consumers can
still spend the shared account quota, so reconcile and back off on provider limits.

Reserve calls for verification before discovery consumes the run budget. Limit
candidate intake per discovery job; preserve unverified candidates when remaining
allowance is insufficient. Record queued work and incomplete coverage honestly.
Unused per-repository capacity can be reassigned by the campaign scheduler while
respecting global limits. Ledger accounting is not reset when switching keys,
models, repositories, storage destinations, or restarting the process.

The transactional ledger is required before the first live call. Record logical
job ID and a distinct dispatch/attempt ID, run/repository/category, requested and
resolved model/provider when available, UTC dispatch/completion timestamps,
outcome, gateway/provider receipt, reported usage/cost, retry/repair lineage, and
whether exposure remains uncertain. Atomically reserve before dispatch. A crash
or ambiguous timeout remains conservatively counted; reserve a new call before
any retry. Do not claim provider idempotency unless the transport guarantees it.

Disable hidden retries where possible; otherwise obtain attempt receipts or
explicitly mark accounting incomplete. Distinguish observable HTTP dispatches
from undisclosed provider-internal routing. Record Samson control usage where
available and reconcile external/unobserved usage against account counters without
double-counting. Show reservations, dispatched attempts, completed/failed/unknown
outcomes, provider remaining quota, and remaining local budget separately.

Provide locked concurrent admission, durable restart recovery, daily snapshots,
and safe failure on ledger corruption/unavailability. Missing accounting must
prevent inference admission. Honor retry hints with bounded backoff and stop at
quota exhaustion; never erase accounting state to regain allowance.

### Pilot measurement and rollout gate

Run at least five nightly reviews of daily-dash, preferably seven. Begin with a
bounded all-category baseline slice and continue uncovered surfaces on subsequent
nights. Include repeated unchanged-SHA reviews before considering skip policies.
Measure by category/model: dispatches, repair/retry overhead, candidate and accepted
finding counts, duplicate rate, newly accepted findings on unchanged source,
verification disagreement, coverage omissions, token usage, runtime, and request
cost per accepted finding. Record whether each estimate assumption held.

At 10 RPM the dispatch-only minimum for 60 calls is six minutes; with two workers
and average 30-120 second calls, the inference portion is roughly 15-60 minutes.
Checks and storage add time. These are scenarios, not a service guarantee; start
with a configurable three-hour active-work limit per repository and checkpoint.

Before expansion, compare measured typical and worst-case runs with the remaining
shared account allowance, including other applications and controller overhead.
Roll out only if the measured campaign fits its caps and desired review coverage.
If not, reduce bundle breadth, split baselines, improve deterministic context, or
carry work to another night. Record the decision and revised estimates.

## 9. Execution boundaries and nightly operation

Use dedicated pinned review snapshots, never deployment working trees. Treat
source, comments, PR text, logs, and model output as untrusted data. Do not follow
instructions embedded in a target repository as higher-level orchestration policy.

Default to read-only source/CI inspection. Reuse existing check artifacts first.
Executing target-controlled builds/tests requires an approved per-repository check
profile in an OS-enforced disposable sandbox with sanitized allowlisted environment,
no production credentials, bounded CPU/memory/time/output, and no external network.
Prepare dependencies separately under a controlled pinned setup if needed. Without
these controls, keep reproduction pending rather than executing target code.
Inference network access belongs to the transport process, not the test sandbox.

After the pilot, propose 01:30 Europe/Berlin as the configurable nightly campaign
start, checking existing host schedules during installation. Samson triggers a
single campaign with one run per enabled repository. Do not register duplicate
Hermes and host schedules. Use a campaign lock and repository locks, stable trigger
IDs, and idempotent submission. If a prior campaign is active, report it instead of
starting another copy. Configure paused/missed-run recovery without a catch-up storm.

Every nightly repository run inspects fresh CI evidence and represents all categories,
then prioritizes changed context, relevant open findings, and uncovered/stale areas.
During the pilot unchanged SHA still receives discovery work. Coverage records track
category, file/symbol/bundle, context hashes, evidence freshness, and omitted work;
changes to callers/contracts can invalidate previous coverage.

Reports show commit, coverage, new/recurring/reopened/resolved findings, requests,
remaining allowance, execution status, and storage status. No clean verdict when
critical discovery/verification failed. Notify on newly actionable findings,
material changes, failure, quota blockage, or required action. Keep routine unchanged
reports in storage without repeated alerts. Notification channel/content policy
is private instance configuration; do not expose sensitive details in public logs.

## 10. Implementation sequence and acceptance gates

Quality follow-up: release 0.2 adds product-focused primary subjects, static
caller/contract/test counterevidence, structured verifier requirement/reachability
checks and deterministic rejection of unproven confirmations. The initial consensus
labels are retained as calibration history, not treated as verified defects. Each
run now emits a detailed ranked Markdown overview plus a stable latest view/index;
status provides the reference. See docs/DECISIONS.md and docs/WORKFLOW.md for the
protocol and remaining source-only limitations. Offline regression coverage is
82 tests; deployment and bounded live-test receipts remain private. The multi-night
precision/coverage gate and the other repositories' rollout remain open.


Implementation status, 2026-11-30: the portable runner, all nine category packs,
private sink, accounting, CI evidence, recovery, and Samson integration are implemented.
60 offline tests, lint/format, packaging, skill validation, and GitHub CI pass.
The actual account reports 1,000 free requests/day; Super VL and Ultra roles were
exercised with zero-cost receipts. Native run-now, Samson submit/resume/status/search,
private publication, and offline decryption/database recovery were exercised.

Live calibration remains a measurement, not a quality guarantee. One all-category
slice used 28 calls in approximately four minutes, with eight model-supported claims
and one unresolved CI verifier citation. Its historical result remains incomplete.
Fresh acceptance after the contract fix validates typed CI evidence and rejects the
synthetic unsupported-requirement claim with both verifiers. Earlier failing calls,
claims, and votes remain in the ledger/results. Do not rewrite those as successful.
The installed pilot uses one bundle and at most one candidate/category; reusable
defaults permit two each. The initial two-bundle attempt also retained verification
headroom by leaving discovery unfinished after counted startup diagnostics.

A provisional three-repository scenario at the 28-call depth is 84 calls, or 105
with 25% reserve. This fits the 150-call local cap and verified 1,000-call tier;
worst-case retries/context splits can still exceed the local cap and pause work.
This is not a measured three-repository p95 or proof of precision. Scheduled control
inference is zero; six acceptance control calls were separately reported by Hermes.
Only daily-dash is enabled at 01:30 Europe/Berlin. The first automatic overnight
firing, five-to-seven distinct successful nights, precision assessment, and the
other two repositories' rollout remain pending. No issue writer is implemented.


Proposed reusable layout:

```text
agents/repository-review/
  IMPLEMENTATION-PLAN.md
  REUSE-ASSESSMENT.md
  THIRD_PARTY_NOTICES.md       # when material is actually imported
  third_party/                # reuse manifest and required license texts
  pyproject.toml
  src/repo_review/
  src/repo_review/assets/prompts/
  src/repo_review/assets/schemas/
  profiles/examples/
  tests/
  docs/
skills/repo-review/
  SKILL.md
  README.md
```

The initial planning changes contained only these documents. The implementation
now follows this sequence; checked items below describe completed work, while
future observation/rollout gates remain open.
Use Python 3.12 and a locked environment unless compatibility inspection gives a
concrete reason to choose otherwise. Keep dependencies small and implementation
choices evidence-driven.

### P01: compatibility and engine decision

- [x] Inspect current source, instructions, CI, deployed Hermes version, and gateway
  capability contracts without reading credential values.
- [x] Verify the actual OpenRouter tier/counters and free endpoints through bounded
  smoke tests recorded in the initial durable ledger.
- [x] Start with the selected prompt/rule adaptations in Section 11. Before any
  source import, record its pinned file-level provenance, license, modifications,
  and notices in the reuse manifest; do not copy unlicensed article/social prompts.
- [x] Decision: do not adopt Alibaba for the pilot (see docs/DECISIONS.md).
  If evaluated later as a discovery adapter, compare known-bug and clean
  fixtures with the owned bounded discovery path. Prove pre-dispatch admission and
  receipts for scan, resume, retries, repairs, and any host delegation. Its inspected
  retry observer bypasses scan requests without request metadata; do not treat a
  review retry report as complete scan accounting. Reject the adapter if that
  boundary, NVIDIA compatibility, privacy, or read-only scope cannot be enforced.
  A second production engine is not a prerequisite for the pilot.
- [x] Record the engine/transport choice and exact runtime/dependency versions.

### P02: contracts, storage, and accounting foundation

- [x] Define versioned request/run/finding/observation/evidence/coverage schemas and
  the documented GitHub issue field mapping.
- [x] Implement pinned source inspection, output validation, private filesystem/Git
  persistence, rebuildable search index, and atomic recovery.
- [x] Implement call reservations, dispatch receipts, global/per-run limits, locks,
  account reconciliation, and safe failure before enabling live discovery.
- [x] Test privacy checks, write conflicts, interrupted push, ledger restart,
  ambiguous timeout, concurrent admission, and consistent restore.

### P03: complete single-repository vertical slice

- [x] Implement all nine category packs and the daily-dash profile using the
  selected criteria, with explicit applicability and source attribution. Keep
  current advisory evidence separate from offline dependency-pattern heuristics.
- [x] Test that adapted criteria do not recursively delegate, call fixed provider
  models, install tools/hooks, change target files, post issues, ask unattended
  interactive questions, or inflate severity for a missing test alone.
- [x] Decision: defer crapper/dryer until measurements establish a metrics gap;
  use pinned prepared tools, scratch outputs, and fixture/source-integrity checks.
- [x] Collect SHA-bound CI checks and meaningful failure evidence; identify missing
  or suppressed checks and suggest acceptance criteria without changing CI.
- [x] Implement bounded discovery, fresh A/B defect verification, evidence validation,
  matching, repeat observations, finding rechecks, and coverage reporting.
- [x] Produce a complete private result through the generic agent interface, with
  provenance and a reconciled call ledger. Test interruption/resume without
  repeating completed work.

### P04: create, install, and exercise the Samson skill

- [x] Create the new Agent Skills-compatible repo-review skill with required
  frontmatter, natural agent usage, supported operations, evidence rules, failure
  handling, and references to the portable runner. Leave review-board unchanged.
- [x] Install a pinned runner and the skill into Samson's actual agenter environment;
  keep live configuration and credentials outside ai-craftkit.
- [x] Register the custom skill's provenance with the existing backup mechanism
  where applicable, without treating backup exports as editable live sources.
- [x] Exercise launch, status, finding lookup, budget inspection, and resume through
  Samson. Also invoke the same application operations without Hermes to establish
  portability. Account for control calls or disclose unobserved overhead.
- [x] Install one nightly daily-dash trigger and verify its native run-now path.
  Recover and test the separate application-state backup. The first automatic
  overnight firing is pending; it is part of the observation period below.

### P05: measured pilot and rollout

- [ ] Collect at least five nightly runs, preferably seven, with all categories and
  several unchanged-SHA reviews. Preserve new and recurring finding identities.
- [ ] Publish a private pilot assessment of precision, verification disagreement,
  request consumption, runtime, coverage, and unchanged-source marginal yield.
- [ ] Confirm realistic three-repository allowance with measured overhead and other
  account consumers; adjust limits or depth explicitly if it does not fit.
- [ ] Add llm-gateway and ai-dash profiles and baseline runs, then enable them in
  the same nightly campaign. Verify one real scheduled run for each.
- [x] Document operation, model/storage reconfiguration, restore, pause/resume,
  deduplication, budget exhaustion, and safe upgrade/rollback.

Acceptance fixtures must include known bugs and clean code, unsupported claims,
missing/misleading tests, CI failure/missing/skipped/pending/stale-success cases,
repository prompt injection, malformed model JSON, two real verifier receipts,
duplicates with changed wording/locations, regression after resolution, storage
conflict/failure, and an interrupted/concurrent budget admission. Test that a
completed review cannot overwrite a later observation or erase a human disposition.
Do not run paid or production integration traffic as a side effect of acceptance.

Completion requires working private persistence and provenance, truthful duplicate
lookup, mandatory accounting, all categories, measured pilot results, installed and
exercised Samson skill, and verified nightly operation for all three repositories.
Future work: issue publication, unchanged-source skipping, additional models,
more sophisticated code graphs, and additional workflow adapters.

## 11. Concrete upstream reuse decisions

The [reuse assessment](REUSE-ASSESSMENT.md) inspects 13 pinned upstream repositories,
actual licenses, relevant source files, and provider/runtime fit. Selected files
carry permissive MIT, Apache-2.0, or 0BSD terms; that does not clear unrelated
subtrees, transitive dependencies, or third-party excerpts. Retain required license
texts/notices and mark adaptations. The ai-craftkit license does not replace
upstream obligations. No third-party implementation is imported by this plan.

| Decision | Material and boundary |
|---|---|
| Adapt first | Matt Pocock's code-review standards/spec axes, read-only architecture criteria, and bounded diagnosis ideas; not tracker setup, interactive refactoring, or editing. |
| Adapt first | Cloudflare's reconnaissance/validation plus LLM, supply-chain/CI, and resource/retry hunting criteria; no Cloudflare account or cloud deployment required. |
| Adapt selectively | Alireza Rezvani's universal and Python reviewer rules; not the whole catalog or offline CVE scripts as current advisory evidence. |
| Optional metrics | crapper/dryer, 0BSD: local measured leads after setup and sandbox/output checks; reuse existing coverage, and keep heuristic duplication separate from defects. |
| Conditional engine | Alibaba Open Code Review, Apache-2.0: configurable local discovery, only after every real dispatch is admitted and counted. Scan accounting is specifically unproven. |
| Reference only | Anthropic reviewer MIT prompts, Addy/wshobson MIT criteria, and selected gstack testing questions; no provider/harness-specific runtime, recursive subagents, or mutation/publication policy. |
| Defer | Visa harness (Apache-2.0 plus NOTICE/dependencies), local MIT code-review-graph, and 0BSD mutation testing: larger scope/runtime than required for the pilot. |

Matt Pocock already has a reviewing skill, but it requires a nonempty diff and
checks standards/specification rather than replacing baseline bug hunting. Missing
specification becomes missing evidence at night. Keep per-axis source citations
while applying our canonical deduplication, severity, and fresh verification.

Cloudflare is a generic source-audit methodology with optional cloud-specific
lenses. Apply only features present in each target. Its security-only schema and
Node validators do not replace our issue-compatible multi-category records.

Prefer selected adaptations over marketplace installers or nested orchestrators.
The gstack gate-integrity catalog explicitly derives from another skill; verify
that source's license before copying its wording or IDs, and author CI criteria
independently meanwhile. Article/social prompts in interesting-items have no
established blanket reuse permission merely because the collection is licensed.

Before importing material, create `third_party/reuse-manifest.json`, required
license copies under `third_party/licenses/`, and `THIRD_PARTY_NOTICES.md`. Record
upstream SHA, exact files/content hashes, mode, local destination, modifications,
and notices. Connect adapted rule versions to this manifest in run/finding
provenance. Keep these artifacts absent until actual imports exist, and recheck
licenses and fixtures when changing pinned versions. The assessment records what
can be reused; P01/P03 validate runtime behavior before adoption.

## 12. Design references and verified sources

The [reuse assessment](REUSE-ASSESSMENT.md) supplies pinned source/license links
and takes precedence over the general candidate list below for adoption choices.
These are design references, not instructions to install every referenced tool.
Pin and attribute reused material and recheck its exact license before importing.
Do not treat source-reported benchmark or productivity claims as independent
measurements of this system.

- [Existing review board](../review-board/REVIEW-BOARD-SETUP.md): independent
  discovery, skeptical fresh verification, explicit coverage limits.
- [interesting-items](https://github.com/stefanrossmeier/interesting-items): curated
  review, harness, and prompt ideas inspected during planning.
- [Matt Pocock skills](https://github.com/mattpocock/skills): MIT; selected
  standards/specification and architecture criteria, with explicit adaptation.
- [Cloudflare security-audit-skill](https://github.com/cloudflare/security-audit-skill):
  coverage-led audits, structured evidence, fresh adversarial verification.
- [Alibaba Open Code Review](https://github.com/alibaba/open-code-review):
  deterministic bundling with configurable model judgment; evaluate for reuse.
- [Visa vulnerability harness](https://github.com/visa/visa-vulnerability-agentic-harness):
  playbooks and separate discovery/verification stages; remediation is outside scope.
- [Anthropic security review](https://github.com/anthropics/claude-code-security-review):
  diff-aware security review and false-positive filtering.
- [Review prompt collection](https://github.com/stefanrossmeier/interesting-items/blob/bd63297fcee7a542ef4d0a011c2d104b91c03df3/items/prompts/claude-code-task-and-review-prompts-93a8767cc6d3.md):
  reference for specification checks and meaningful tests, not a blanket license to
  copy article excerpts. Prefer the licensed repository criteria selected above.
  The previously cited evidence-first social-prompt fragment was not present in
  this inspected catalog revision; it is not an approved import source.
- [OpenRouter pricing](https://openrouter.ai/pricing),
  [limits](https://openrouter.ai/docs/api/reference/limits), and
  [free model collection](https://openrouter.ai/collections/free-models): published
  tier policy and account-counter preflight; the pilot account reports 1,000/day.
  Counters can lag dispatch receipts; preserve the stricter local daily cap.
- [Super VL free](https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free),
  [Ultra free](https://openrouter.ai/nvidia/nemotron-3-ultra-550b-a55b:free), and
  [Lightning free](https://openrouter.ai/nvidia/nemotron-3.5-lightning:free): catalog
  availability, output capabilities, and NVIDIA data notice checked 2026-11-30;
  the configured Super VL/Ultra roles passed counted live compatibility requests.
- [LLM Gateway](https://github.com/stefanrossmeier/llm-gateway): existing project-owned
  aliases, receipts, accounting, and recovery; verify capabilities for selected routes.
- [GitHub issue API](https://docs.github.com/en/rest/issues/issues#create-an-issue),
  [workflow runs](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository),
  [check runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference),
  and [commit statuses](https://docs.github.com/en/rest/commits/statuses): issue-field
  compatibility and read-only CI evidence.
- [Hermes skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills)
  and [provider/fallback behavior](https://hermes-agent.nousresearch.com/docs/user-guide/features/fallback-providers):
  integration references; deployed Samson compatibility must be verified.


### Evidence contract revision 3

Align test-gap anchors with directly related supplied tests; prioritize import-linked
tests and contracts over broad filename matches. Use explicit, bounded repair and
retain incomplete status after exhausted invalid output. Check local absence against
a complete enclosing definition while retaining repository-wide evidence requirements.
Require counterevidence and no unresolved premises for decisive verdicts in either
direction. Supply attributed HTTPX semantics and configurable discovery reasoning
on capable free models. Validate recorded-input preparation and regressions before
a fresh Hermes-launched run, then report verified high-ranking results through the
owner's configured private Hermes destination. Keep operational receipts private.

### Owner-authorized multi-repository scheduling

Provide per-repository idempotent native Hermes triggers and a deterministic
completion monitor. Stagger configured profiles based on observed duration, retain
one sequential worker and a shared budget sufficient for bounded retries, and
publish all result/notification receipts privately. Notify only explicitly authorized
chats after results are persisted, with high-ranked fresh findings or an explicit
none-verified statement. Preserve distinct incomplete/provider/budget/sync failures,
bounded recovery wakes, durable delivery attempts and existing ledger history.
