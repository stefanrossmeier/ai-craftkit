# Implementation decisions

## Owned bounded engine with selective criteria adaptation

Use prepared source bundles and ordinary model requests. Each request has a strict
contract, bounded output, durable reservation and receipt. No nested skill engines
or model-invoked shell/tools are exposed. Adapt only the licensed criteria listed
in the reuse manifest. This preserves all nine review categories without importing
interactive tracker, cloud, remediation or host-specific workflows.

Alibaba's scan path does not establish the required pre-dispatch ledger hook in
the inspected version. A second engine is not required for the pilot; it remains
conditional as documented in the reuse assessment. Existing project checks provide
metrics; crapper/dryer, graph indexing and mutation tools are not needed to establish
the initial source/CI workflow and are deferred until measurements show a gap.

## Direct OpenRouter for the initial transport

Inspection of the deployed gateway showed separate application-owned projects,
aliases and private state. Its public request interface exposes logical gateway
requests rather than a hook into this runner's transaction before every provider
worker dispatch. The existing application secret directories are also separately
scoped. Altering live dashboard gateway projects is unnecessary for this pilot.

The runner therefore uses a small direct adapter with one HTTP POST per reservation,
no SDK retries, no redirects, explicit free catalog checks and role aliases. It
can read an external credential reference already available to the operator.
The transport object is injected into the engine; a future gateway adapter must
prove equivalent pre-dispatch accounting and quota preflight without weakening
its capability checks. Existing dashboard deployments are not modified.

## Source-only validation

No target source is imported, built, installed, or tested. Read immutable Git blobs,
reject symlinks/secret signatures, and retain original line offsets. Source/CI
artifacts and hashes permit later inspection. The approved execution sandbox and
live reproduction integrations remain absent: blocked claims stay unresolved.
This is a deliberate execution boundary, not a claim to have run the project gate.

## Incremental coverage rather than unchanged-source skipping

Rotate under-reviewed source excerpts in each category, with priority for relevant
open-finding paths. Repeated SHA still runs discovery. Context and omissions are
reported per job; no complete-call-graph claim is made. Full baselines can span
nights. After at least five distinct completed nights (preferably seven), inspect
precision, useful findings and observed calls before enabling the other profiles.

## Deterministic evidence extraction

Live responses rewrote string delimiters in quoted Python, invented descriptive
symbol labels, and mixed job IDs with workflow-run IDs. Models now return paths
and original line ranges; owned code extracts exact quotes from verified Git blobs.
Ranges may span adjacent/overlapping supplied excerpts but never context gaps.
Unknown symbols remain explicitly unverified metadata with an empty canonical anchor.
CI evidence uses typed references constrained to collected context. Captured source
and CI digests are checked again on resume. These changes preserve evidence fidelity
without requiring a language model to transcribe source bytes.

## CI verification and model calibration

A live CI verifier used CI JSON pointers as source paths because its contract had
no CI citation field. Verification now has the same typed CI reference mechanism
as discovery, separate from an allowlisted set of supplied source paths. A failed
model output stays failed; this change does not rewrite historical votes.

The synthetic clean case exposed a shared hallucination: an exception documented
for empty input was incorrectly extended to other invalid inputs by both verifiers.
Finder expectations are now explicitly allegations. The verifier must independently
derive the actual requirement; the skeptical role specifically checks unsupported
assumptions. Model agreement remains fallible, not proof. Keep private-only output,
human triage, and the observation gate; no automated issue publication or fixing.
Unsupported P0 severity remains unassigned rather than being converted into P1.

A startup test also caught termination between durable export and push receipt.
Recovery now recognizes that checkpoint and retries only synchronization. It never
repeats completed inference to repair publication.


## Quality protocol v2 and readable run overviews

Initial independent source inspections refuted high-severity claims despite two
model confirmations. The problems included unrelated copied-tooling subjects,
missing caller/validator/test context, and assumptions being treated as contracts.
Release 0.2 therefore prioritizes product and category scope, excludes scaffold and
shared governance helpers as default primary subjects, and does not let legacy
untriaged findings drive every category. Explicit rechecks can still target those
paths. Static Python imports/callers/re-exports and literal file references retrieve
counterevidence; complete small files/definitions are preferred within true serialized
input bounds. Inventory and context gaps prevent omitted content from proving absence.

Fresh verifier contracts cite requirement and counterevidence, classify reachability
and scope, and list unresolved assumptions. Deterministic quality gates downgrade
unproven confirmations. Trusted operator edits are not an external-input vulnerability;
maintenance preferences are not defects. This still does not establish model truth.
Where the model catalog explicitly supports a reasoning token budget, verifiers can
use a bounded budget within the existing output cap. Discovery has its own configurable
budget on capable models; internal reasoning is excluded from returned content. All inference remains on the
same configured free OpenRouter roles and one-dispatch ledger boundary.

Every run now gets a deterministic detailed Markdown overview, including cancelled
queue entries without inference. Only current-quality evidence-qualified consensus
is ranked as provisional support; legacy and disputed claims remain visible separately.
Per-run observations drive the text so newer canonical edits do not rewrite what that
run observed. A stable latest overview, result index and status URL make findings
readable without reconstructing JSON. Rendering adds no model request.


### Evidence revision 3

Use direct tests as explicit test-gap anchors rather than forcing every test finding
to cite a runtime module. Prioritize actual import relationships and data contracts
over broad test-name matches. Keep invalid jobs incomplete after bounded repair.
Local absence requires the whole enclosing scope, not a whole repository inventory;
repository-wide and external absence retain conservative evidence requirements.
Decisive verdicts need cited counterevidence and no unresolved assumptions in either
direction. Packaged, attributed HTTPX facts address dependency semantics without a
nightly browsing/tool loop. Discovery reasoning is configurable independently of
verifier reasoning and remains inside the same counted free-model dispatch.


HTTP exchanges have an elapsed-time deadline as well as socket inactivity timeouts,
so provider keep-alive bytes cannot hold the worker indefinitely. Interrupted or
timed-out inference remains counted with ambiguous outcome. The transport requires
a POSIX main process and refuses to replace an existing alarm; other workflow hosts
should use the process JSON adapter. Configure `timeout_seconds` for the model's
observed latency; increasing it does not increase the request allowance. Validation
errors identify schema field paths/constraints without echoing model-supplied values.
