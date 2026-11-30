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
