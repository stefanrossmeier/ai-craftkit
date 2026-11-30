# Repository review

A bounded review runner for Hermes and other agentic workflows. It reviews pinned
public Git source and captured GitHub CI state, stores issue-shaped findings in a
separate private sink, and records every owned inference dispatch before sending.
It is separate from the existing review-board agents.

Start with [how the workflow and inference work](docs/WORKFLOW.md),
[operations](docs/OPERATIONS.md), the [JSON agent interface](docs/API.md),
and the [implementation plan](IMPLEMENTATION-PLAN.md). The
[reuse assessment](REUSE-ASSESSMENT.md) records source/license decisions. Adapted
criteria retain their [notices](THIRD_PARTY_NOTICES.md) and exact provenance.

The nine packs cover correctness, reliability, security/privacy, quality/debt,
tests, architecture/specifications, dependencies/operations, LLM integration,
and CI health. Reviews are bounded slices, not a claim that all code was deeply
reviewed. Findings distinguish source reasoning, disputes, rejected claims and
unresolved evidence. No target code is executed by this release.

## Development

Requires Python 3.12+ and uv. From this directory:

```sh
uv sync --frozen --all-groups --python 3.12
uv run ruff check src tests
uv run ruff format --check src tests
uv run pytest -q
uv build --wheel
```

Tests are offline; injected model responses exercise orchestration and evidence
contracts. They do not establish real model precision. Real acceptance receipts and
pilot findings belong in the private results sink, not this source repository.

## Current boundary

The runner uses direct OpenRouter transport, strict free-model catalog checks, no
provider fallback, no tool loops, at most one repair/retry, and transactional
reservations. It supports local filesystem or private GitHub result storage.
No issue writer, automatic fixer, target test execution, cloud credentials,
marketplace installer, or unchanged-SHA skip is provided.

Samson's skill submits durable jobs and reads results. A small JSON process adapter
supports service managers and other agents; there is no human CLI product surface.
The installed worker executes sequentially, within the configured maximum of two
in-flight requests. Other applications and interactive Samson turns remain external
account usage; provider counters are observed separately and can lag local receipts.

## Read each run without opening JSON

Every finished, incomplete, failed or cancelled run exports a detailed `overview.md`
under `repositories/<profile>/runs/<run-id>/`. It includes ranked provisional
findings, claim/impact/action/acceptance checks, pinned evidence, both reviewers'
reasoning, unresolved and rejected candidates, coverage and call accounting.
`report.md` retains a compatible copy. `repositories/<profile>/overview.md` is the
latest view, and `index.md` at the configured result prefix links all repositories.
The status operation returns an overview reference once it exists.

Release 0.2 uses product-focused subject selection and static caller/import/test
retrieval. Verifiers must cite requirements and counterevidence, establish
reachability, and expose assumptions. Unsupported premises or bounded absence
claims are downgraded rather than ranked. The two reviews still use the configured
free NVIDIA/OpenRouter roles; rendering an overview makes no model calls. Legacy
consensus remains auditable and is not promoted into the new overview ranking.


Version 0.3 adds directly related test anchors, relationship-based test/contract
selection, scoped absence checks and explicit repair guidance. Discovery and
verification can each use a configurable bounded reasoning budget on capable free
models. See [the workflow](docs/WORKFLOW.md#evidence-contract-revision-3).

Optional inference-free completion notifications and per-repository nightly triggers
are described in [operations](docs/OPERATIONS.md#staggered-repository-schedules-and-completion-notifications).
Native Hermes schedules can stagger enabled profiles while preserving one worker,
one call ledger and the configured private results sink.
