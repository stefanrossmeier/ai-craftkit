# How repository reviews run

This document describes the implemented runner, its inference path, model selection,
and the boundary between automated reviews and later independent inspection.
For installation and scheduling commands, see [operations](OPERATIONS.md); for
request fields, see the [agent API](API.md).

## The three kinds of model use

| Activity | What runs | How its model is selected | Accounting |
|---|---|---|---|
| Nightly repository review | The Python review runner calls OpenRouter directly | The private instance profile's `models` object | Every attempted model dispatch is reserved in the review ledger |
| Interactive Samson conversation | Hermes reads the skill and calls the runner's JSON interface | Hermes session/profile settings; independent of review models | External to the runner ledger; separately observable in Hermes/account usage |
| Later independent source inspection | For example, Codex workers inspecting stored findings against source | The host agent's configuration | Not an automatic nightly stage and not an OpenRouter review call |

The native nightly trigger is **script-only / no-agent** and needs no controller
inference. Inside the runner, a reviewer role means a prepared model invocation,
not an autonomous Hermes/Codex worker with whole-repository tools. Samson does not
personally conduct nine reviews inside a chat session.
Changing Samson's chat model does not change the review models. The independent
Codex inspections used to assess the first pilot were additional inspections, not
the NVIDIA verifier calls, and did not consume OpenRouter inference allowance.

## From trigger to private findings

```mermaid
flowchart TD
    N["Hermes nightly job: no agent"] --> S["Skill's nightly.py: campaign JSON"]
    H["Samson conversation + repo-review skill"] --> J["JSON adapter / Application.request"]
    O["Another agentic workflow"] --> J
    S --> J
    J --> Q["SQLite: durable run queue"]
    J --> W["Wake independent worker"]
    Q --> W
    W --> E["Engine: pinned source + CI evidence"]
    E --> D["Category discovery calls"]
    D --> G["Ground citations and group duplicate claims"]
    G --> V["Fresh verifier A and verifier B calls"]
    V --> R["Registry: identity, votes and dispositions"]
    R --> P["Private result export + Git sync"]
    P --> B["Consistent backup and pilot measurements"]
```

1. **Submit.** The nightly script sends `{"operation":"campaign"}` through the
   installed wrapper. A campaign queues only enabled repository profiles. Its
   default trigger ID contains the calendar date in the configured timezone.
   Repository plus trigger ID makes repeated submissions idempotent; existing
   active/paused work can be returned instead of creating another run.
2. **Detach from the conversation.** Submission returns a run ID. With a configured
   `worker_service`, the application uses `systemctl --user start --no-block`.
   A dedicated worker holds a process lock and drains queued work sequentially.
   `--serve` keeps polling the local queue; `--worker` drains it once. Without a
   service, the workflow host must arrange durable worker execution itself.
   A successful trigger means work was queued, not that the review succeeded.
3. **Recover safely.** Interrupted dispatches become `unknown` and remain counted.
   Completed jobs are reused. A crash after result export is recovered as a
   synchronization task rather than a reason to repeat inference. Provider/quota
   pauses require a later submission or explicit resume; idle polling does not
   retry them indefinitely.
4. **Pin evidence.** The runner verifies that the target is public, fetches its
   configured ref into a bare Git cache, and records the full commit SHA. It reads
   Git blobs without checking out, importing, installing or executing target code.
   Source size/file limits, symlinks, binary/generated files and known credential
   signatures can cause omissions, which are recorded. Captured hashes are checked
   again when resuming.
5. **Collect CI.** Read-only GitHub calls collect workflows, recent runs, checks,
   commit statuses, branch rules and bounded job/failure-log detail. Evidence keeps
   collection time and relevant head SHA/run attempt. Older failures, pending or
   skipped checks, unavailable permissions and truncated history are distinct
   states; an empty collection is not evidence that everything passed.
6. **Build category jobs.** The nine packs cover correctness, reliability,
   security/privacy, quality/debt, tests, architecture/specifications,
   dependencies/operations, LLM integration and CI health. Source selection prioritizes category-relevant product modules and actual CI
   gates. Copied scaffolding/governance helpers are not default subjects, and
   legacy noisy findings do not steer every category. Less-reviewed applicable
   units rotate within that scope. Python AST/import indexing and literal references
   add actual callers, re-exported contracts/validators, related tests and config.
   Complete small files or enclosing definitions replace arbitrary local windows
   where bounds permit. Inventories identify existing-but-omitted files; bounded
   context gaps remain visible. This is static retrieval, not complete call-graph traversal.
7. **Discover candidates.** Each category bundle is a normal model request with
   public source, relevant captured CI where applicable, the category criteria,
   candidate limit and a JSON contract. There is no model tool loop, shell,
   recursive delegation, automatic fixing or issue publication. Zero candidates
   is valid. Candidate paths/ranges must refer to supplied evidence; owned code
   extracts exact quotations from pinned blobs. CI uses typed references such as
   `run:123` and `job:456`, not invented source filenames.
8. **Verify independently.** Conservative root-cause/anchor matching groups obvious
   duplicate claims. Candidates are batched by category, splitting batches when
   their actual context is too large. Each batch gets fresh A and B requests,
   executed sequentially. A checks control/data flow and reachable triggers; B
   tries to disprove assumptions and requirements. They see source, claims and
   relevant CI, but not the finder's confidence/priority or each other's votes.
   Alleged expected behavior is explicitly not a specification. Evidence around
   cited source is bounded; verifiers have no retrieval tools to inspect omitted
   callers automatically.
9. **Store the result.** The registry preserves stable finding IDs, issue-shaped
   fields, exact source/CI provenance, verification receipts and per-run history.
   Root-cause/anchor matching is conservative; ambiguous duplicates can remain
   separate. Human acceptance/deferral/dismissal is separate from model validity.
   Absence in one slice never automatically resolves a finding.
10. **Publish and back up.** Local state is durable before publication. A Git sink
    must be verified private and match the configured remote/branch. The runner
    stages only its configured prefix, never force-pushes, and preserves conflicts.
    Consistent SQLite snapshots and an optional age-encrypted export support
    recovery. Credentials remain external; backups include configuration references,
    not the credential values read through those references.

The pilot is scheduled for **01:30 Europe/Berlin**, with only daily-dash enabled.
The native scheduler's timezone must agree with the intended schedule. The
application's timezone determines campaign dates; quota windows are UTC. The
installed pilot uses one bundle and at most one candidate per category; the
reusable defaults/example use two each. This deployment choice is private
configuration, not a hardcoded restriction on repositories.

## How an inference request reaches OpenRouter

```mermaid
sequenceDiagram
    participant E as Engine.invoke
    participant L as SQLite ledger
    participant T as OpenRouter transport
    participant C as External credential source
    participant O as OpenRouter API
    E->>T: Read quota metadata
    T->>C: Resolve credential reference in memory
    T->>O: GET /api/v1/key
    O-->>T: Account counters
    T-->>E: Quota metadata
    E->>L: Atomically reserve call and check limits
    E->>L: Persist dispatched status
    E->>T: complete(model, messages, contract)
    T->>C: Resolve credential reference in memory
    T->>O: POST /api/v1/chat/completions
    O-->>T: Response ID, resolved model, usage, content
    T-->>E: Bounded response and receipt
    E->>L: Persist outcome, usage and cost
    E->>E: Validate JSON and source/CI citations
```

The concrete code path is:

```text
Application.work
  -> Engine.run / Engine.review
  -> Engine.invoke
  -> State.reserve, then State.save_call(dispatched)
  -> OpenRouter.complete
  -> OpenRouter._request("/chat/completions", body)
  -> urllib opener over HTTPS to https://openrouter.ai/api/v1/chat/completions
```

Production `Application` constructs the `OpenRouter` transport. Tests can inject an
offline fake instead. The current production transport does **not** use the
llm-gateway application, a local model, an OpenAI SDK, or Hermes's provider router.
Supporting a gateway later requires preserving the pre-dispatch accounting boundary;
see the [transport decision](DECISIONS.md#direct-openrouter-for-the-initial-transport).

At run start, `GET /api/v1/models` checks each configured model's availability,
zero prompt/completion pricing and additional fees. Quota is read at preflight and
before each dispatch. These metadata GETs are not inference calls. Every model POST,
including a formatting repair or provider retry, needs its own durable reservation.
One transport invocation makes one POST: there are no SDK retries or redirects.
Provider-internal work is not observable by this ledger.

The request includes the explicit model ID, messages, bounded `max_tokens`,
`temperature: 0.1`, and `provider.allow_fallbacks: false` with
`provider.require_parameters: true`. No tools or alternative model list are sent.
Smoke reasoning is disabled. Discovery and quality-v2 verifiers can request separate
bounded reasoning budgets only when the catalog explicitly
advertises `reasoning.supports_max_tokens`. The default is 1,500 tokens, capped to
one third of the combined output allowance, with `exclude: true` so internal
reasoning is not returned or stored. Set `limits.discovery_reasoning_tokens` or `limits.verifier_reasoning_tokens` to zero
to disable that role budget. Models lacking that capability keep reasoning disabled. This follows
[OpenRouter's reasoning interface](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens);
reasoning consumes part of the same output allowance and does not create a second
request. Where supported,
the JSON contract is also sent as strict `response_format`; otherwise the prompt
contains the contract and local parsing still enforces it. The receipt records the
requested and resolved model, provider where returned, response ID, usage and cost.

## How models are selected and changed

There is no automatic "best model" selector, per-category model routing or fallback
chain. All discovery categories use `models.discovery`; A uses `models.verifier_a`;
B uses `models.verifier_b`. All three entries are required in the **external private
instance profile**. The supplied [example profile](../profiles/examples/pilot.json)
and the initial deployment select:

```json
{
  "models": {
    "discovery": "nvidia/nemotron-3.5-super-vl:free",
    "verifier_a": "nvidia/nemotron-3.5-super-vl:free",
    "verifier_b": "nvidia/nemotron-3-ultra-550b-a55b:free"
  }
}
```

The initial pre-v2 calibration on 2026-11-30 recorded 106 Super VL dispatches and 38 Ultra
dispatches, with 144 distinct receipts, matching resolved model IDs and recorded
zero cost. These include startup diagnostics and acceptance tests, not just one
review. Lightning was a catalog-checked candidate, but was **not** used in these
144 runner calls. This historical observation is not a guarantee of future model
availability or pricing.

The runtime currently accepts only explicitly selected `:free` models whose live
catalog pricing passes validation. It does not restrict configuration to NVIDIA;
other compatible free models can be selected. A paid ID is rejected rather than
silently charged. An unavailable model, incompatible request or exhausted quota
never triggers a paid replacement. Reported positive cost activates a durable
billing stop for further calls.

Provider-enforced JSON Schema is requested only when the catalog advertises both
`response_format` and `structured_outputs`. A model advertising only JSON mode
receives `json_object`; other models receive the contract in the prompt. Every
response still passes the same local JSON Schema and evidence checks. Receipts
record the requested format separately from provider-enforced schema support.

HTTP client errors other than 408, 409 and 429 stop the run immediately. Transient
provider failures pause for a bounded retry; exhausting that job's attempt limit
stops the run instead of spending attempts on other categories against the same
unavailable endpoint. Failed jobs retain the HTTP status and private diagnostic
reference, which are also included in completion notices. A stopped provider run
is incomplete evidence and requires a new run after correcting the configuration
or restoring the provider. Historical calls remain counted.

To change the selection:

1. Edit the private profile's three role IDs, not the public example or Samson's
   chat settings. The JSON request interface does not allow model overrides.
2. Preserve or cancel older paused runs before changing their configuration.
   A saved run's configuration digest must match on execution/resume; changing the
   profile does not rewrite an existing run or its receipts.
3. Use `preflight` to inspect catalog/quota metadata without inference. Use the
   three-call `smoke` operation for a counted compatibility test; its requests
   count even though the models themselves are free.
4. Submit a new review and verify its requested/resolved model receipts. Keep the
   same authoritative ledger; changing a model/key must not reset accounting.

A and B may use the same model ID, but they are still separate calls/prompts. Two
model names or two fresh calls do not guarantee independent errors or correctness.

Discovery citation paths are restricted in the output schema to the assigned
primary subjects (and directly related test subjects for the tests category).
Supporting files remain available as context; both verifiers can cite them for
requirements and counterevidence. The existing grounding checks still reject
out-of-scope claims. A context-only defect belongs in that file's own review slice.

## Credentials, payloads and private data

The profile stores a reference, for example:

```json
{
  "transport": {
    "kind": "openrouter",
    "credential": {
      "kind": "environment",
      "variable": "OPENROUTER_API_KEY"
    }
  }
}
```

Supported sources are an environment variable, an external key file, or an
external env file plus variable name. The latter is parsed as data, not sourced
as a shell script. The credential-reference object supports `kind`, `path` and
`variable`; inline key values are not supported there. Keep actual values outside
both the public source repository and the profile.

`transport.credential()` reads the value at request time. `_request()` puts it in
an `Authorization: Bearer ...` header to the fixed OpenRouter HTTPS endpoint.
It is not inserted into model messages. The runner does not serialize request
headers; transport errors surface bounded status information rather than raw
provider error bodies. Public configuration receipts omit the credential source.
GitHub evidence/storage operations use the host's separate `gh`/Git authentication.

Inference payloads contain selected public source, captured CI context and current
claims. The runner does not upload the private finding registry, human dispositions,
full past reports, private instance profile or credential files as review context.
Known secret signatures are screened in source/log/output processing; this does
not establish a guarantee against every possible secret encoding.

The check of the actual implementation check-in is recorded in the
[2026-11-30 secret audit](SECRET-AUDIT-2026-11-30.md).

## Accounting and interpreting outcomes

The shared SQLite ledger enforces daily/run counts, rolling-minute dispatch rate,
concurrency and active-work limits before a POST. Discovery retains headroom for
verification, so a slice can stop discovery early. Provider reserve floors and a
local quota baseline prevent lagging account metadata from replenishing completed
owned calls. Unknown, failed and invalid-output attempts remain counted. The initial
policy is 150 runner calls/day and 10/minute; other clients and interactive Samson
turns consume separate account usage outside this admission boundary.

Invalid model output gets at most one repair. Provider failure can pause a job for
a bounded later retry. A response being counted as completed means an HTTP result
was received; it does not mean the JSON, evidence or claim is valid. An evidence or
format failure can leave a run incomplete. Publishing a report is also separate
from the worker completing its analysis; `storage_receipt` records synchronization.

| Stored validation | Meaning |
|---|---|
| `source_supported` | Two separately recorded verifier calls confirmed a grounded claim; their reasoning can still be wrong |
| `needs_validation` | Evidence/votes are insufficient, missing or uncertain |
| `rejected` | At least one verifier rejected the claim without two confirmations |

Neither `source_supported` nor a completed category certifies the entire repository.
The first pilot's later source inspections found false positives despite model
agreement. Independent inspection/human triage and the five-to-seven-night rollout
gate remain necessary. There is no automatic issue writer or fixer.

For deeper inspection, follow these implementation entry points:

| Code | Responsibility |
|---|---|
| [nightly.py](../../../skills/repo-review/scripts/nightly.py) | Hermes no-agent submission |
| [application.py](../src/repo_review/application.py) | JSON operations, queue/worker lifecycle, maintenance |
| [config.py](../src/repo_review/config.py) | Private settings, role IDs and validation |
| [source.py](../src/repo_review/source.py), [ci.py](../src/repo_review/ci.py) | Pinned evidence and bounded collection |
| [engine.py](../src/repo_review/engine.py), [prompts.py](../src/repo_review/prompts.py) | Discovery, verification, prompts and job lifecycle |
| [state.py](../src/repo_review/state.py) | Durable reservations, receipts and recovery |
| [transport.py](../src/repo_review/transport.py) | Credential resolution and exact HTTP path |
| [contracts.py](../src/repo_review/contracts.py), [registry.py](../src/repo_review/registry.py) | Evidence checks, verdicts, identity/history |
| [storage.py](../src/repo_review/storage.py) | Private publication and synchronization |


## Readable overview for every run

The runner deterministically writes `repositories/<profile>/runs/<id>/overview.md`
and a compatible `report.md`, plus a latest profile `overview.md` and prefix-level
`index.md`. No model summarizes or invents additional findings. Each overview
uses the run's own observations and includes ranked provisional support, unresolved
and rejected claims, evidence and reviewer reasoning, primary scope/context gaps,
current-head CI observations, and run/day/account request accounting. Status returns
its path and a private GitHub URL where applicable. Publication can fail separately
from rendering; check the storage receipt. Queued cancellations also get an overview.
Only current-protocol evidence-qualified consensus enters the supported ranking;
legacy findings and human dispositions are retained without automatic rewriting.


## Evidence contract revision 3

The v0.3 contract corrects the tests-review scope: directly related supplied tests
are eligible anchors for test gaps, while runtime subjects remain explicit. Direct
import relationships and contracts outrank broad filename matches. Bounded CI
metadata for tests/dependency packs leaves room for the actual assertions and types.

Confirmation and rejection need counterevidence citations. Missing citation metadata
can receive one counted repair; an ungrounded output after both attempts still makes
the run incomplete. A valid empty candidate list is completion of a slice, not
proof that omitted code is correct. Low request use or a complete status alone is
not a review-quality benchmark.

Absence is classified by scope. Local absence-of-control citations must lie within
a completely supplied enclosing definition/file. Repository-wide absence still
needs complete inventory/context, and external-service assumptions remain explicit.
The scope and supporting quotes appear in the overview. A small attributed HTTPX
reference prevents treating phase/chunk timeouts as absolute deadlines; source
review still cannot establish a production timeout incident.

Both discovery and verification support bounded reasoning on capable free models.
The private instance chooses model IDs per role; using a reasoning-capable discovery
model does not require changing Samson's conversational model. Model names, actual
request parameters, output validation and all repairs remain in each run's receipts.


HTTP exchanges have an elapsed-time deadline as well as socket inactivity timeouts,
so provider keep-alive bytes cannot hold the worker indefinitely. Interrupted or
timed-out inference remains counted with ambiguous outcome. The transport requires
a POSIX main process and refuses to replace an existing alarm; other workflow hosts
should use the process JSON adapter. Configure `timeout_seconds` for the model's
observed latency; increasing it does not increase the request allowance. Validation
errors identify schema field paths/constraints without echoing model-supplied values.

## Scheduled multi-repository operation

The single-repository pilot above is the initial configuration, not a fixed limit.
An explicit owner rollout can enable multiple profiles and stagger their native
Hermes no-agent submission jobs. Each uses the same durable worker and shared
ledger; a long review delays the queued next review instead of overlapping it.
The optional five-minute completion monitor posts private result summaries through
Hermes only to an explicitly configured/authorized Telegram destination. It remains
quiet for ordinary queued/running work and unchanged results, reports failures and
missing evidence, and makes no controller inference request. See the
[deployment and recovery details](OPERATIONS.md#staggered-repository-schedules-and-completion-notifications).

### Verification context and repair safeguards

Verification budgets the complete serialized prompts for both roles, including
numbered source, CI, inventory and schema, and reserves 2,500 characters for repair.
Uncited supporting units can be omitted with explicit context gaps; cited source
is retained. Cited CI records are protected even when older than the recent-eight
CI slice; uncited records can be omitted and the omission is declared. The schema
limits verdict count to the supplied claims and permits only their candidate IDs
and the actually supplied CI IDs. Semantic grounding still rejects duplicate IDs,
unavailable references, unsupported requirements and missing counterevidence.
Repairs restate exact IDs and may honestly return UNCERTAIN. Existing paired
verifier jobs are reused on resume; prompt updates do not reset attempts or create
new votes for an already prepared pair. Exhausted invalid replies stay incomplete.
