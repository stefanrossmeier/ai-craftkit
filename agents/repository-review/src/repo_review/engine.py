"""Durable bounded review execution; no model-driven tools or nested agents."""

import time
from collections import defaultdict

from . import __version__, ci, contracts, diagnostics, prompts, source
from .context import SourceIndex
from .registry import Registry, match
from .state import BudgetExhausted, RateWait
from .transport import ProviderFailure
from .util import ReviewError, canonical, contains_secret, digest, now


class RetryPause(ReviewError):
    pass


class Engine:
    def __init__(self, config, state, results, transport):
        self.config, self.state, self.results, self.transport = config, state, results, transport
        self.registry = Registry(state)
        self.started = 0
        self.active_before = 0

    def deadline(self):
        return (
            time.monotonic() - self.started + self.active_before
            >= self.config.limits["active_seconds"]
        )

    def invoke(self, run, job, validator, *, keep=0):
        if job["status"] in ("completed", "failed"):
            return job
        attempts = [c for c in self.state.calls(run["id"]) if c["job_id"] == job["id"]]
        job["attempts"] = len(attempts)
        if attempts:
            job["last_call_id"] = attempts[-1]["id"]
        if len(attempts) >= self.config.limits["max_attempts"]:
            if attempts[-1].get("error") == "provider_failure":
                job.update(
                    status="failed",
                    error="provider_attempt_bound_reached",
                    http_status=attempts[-1].get("http_status"),
                )
                if attempts[-1].get("diagnostic_id"):
                    job["diagnostic_id"] = attempts[-1]["diagnostic_id"]
                self.state.save_job(job)
                raise ReviewError("Provider attempt limit reached; no further inference admitted")
            job.update(status="failed", error="attempt_bound_reached")
            self.state.save_job(job)
            return job
        while job["attempts"] < self.config.limits["max_attempts"]:
            if self.state.run(run["id"])["status"] == "cancelled":
                raise ReviewError("Review cancelled; no further inference admitted")
            if self.deadline():
                raise BudgetExhausted("Active-work deadline reached")
            if self.state.meta("billing_stop"):
                raise ReviewError(
                    "Billing anomaly stop is active; operator reconciliation required"
                )
            model = self.config.models[job["role"]]
            diagnostics.checkpoint("quota_read", review_run_id=run["id"], job_id=job["id"])
            quota = self.state.record_quota(self.transport.quota())
            try:
                call = self.state.reserve(run, job, model, self.config.limits, quota, keep=keep)
            except RateWait as exc:
                time.sleep(min(exc.seconds, 5))
                continue
            job["attempts"] += 1
            job["last_call_id"] = call["id"]
            job["status"] = "running"
            self.state.save_job(job)
            call.update(status="dispatched", dispatched_at=now())
            self.state.save_call(call)
            messages = list(job["messages"])
            if job.get("repair"):
                # Re-send public context and the contract, never private history
                # or an unsafe previous output.
                messages.append({"role": "user", "content": prompts.repair(job)})
            if len(canonical(messages)) > self.config.limits["input_chars"]:
                raise ReviewError("Repair context exceeds configured input bound")
            try:
                diagnostics.checkpoint(
                    "model_request",
                    review_run_id=run["id"],
                    job_id=job["id"],
                    call_id=call["id"],
                    role=job["role"],
                    category=job["category"],
                    attempt=job["attempts"],
                    model=model,
                )
                result = self.transport.complete(
                    model, messages, job["contract"], smoke=job["phase"] == "smoke"
                )
                call.update({k: v for k, v in result.items() if k != "text"})
                call.update(status="completed", completed_at=now())
                self.state.save_call(call)
                if result.get("cost_usd") is not None and float(result["cost_usd"]) > 0:
                    self.state.meta("billing_stop", {"call_id": call["id"], "at": now()})
                    raise ReviewError(
                        "Free-model response reported positive cost; inference stopped"
                    )
                if contains_secret(result["text"]):
                    job.update(status="failed", error="credential_signature_in_output")
                    self.state.save_job(job)
                    return job
                job.setdefault("outputs", []).append(
                    {
                        "call_id": call["id"],
                        "text": result["text"][:64000],
                        "complete": len(result["text"]) <= 64000,
                    }
                )
                self.state.save_job(job)
                try:
                    data = contracts.parse(result["text"], job["contract"])
                    data = validator(data)
                except ReviewError as exc:
                    reference = diagnostics.failure(
                        "model_validation",
                        exception=exc,
                        review_run_id=run["id"],
                        job_id=job["id"],
                        call_id=call["id"],
                        role=job["role"],
                        category=job["category"],
                        attempt=job["attempts"],
                    )
                    job.update(
                        repair=True, error="invalid_or_ungrounded_output", validation_error=str(exc)
                    )
                    if reference:
                        job["diagnostic_id"] = reference
                    self.state.save_job(job)
                    continue
                job.update(status="completed", result=data, completed_at=now())
                self.state.save_job(job)
                return job
            except ProviderFailure as exc:
                call.update(
                    status="unknown" if exc.ambiguous else "failed",
                    completed_at=now(),
                    error="provider_failure",
                    http_status=exc.status,
                )
                if getattr(exc, "diagnostic_id", None):
                    call["diagnostic_id"] = exc.diagnostic_id
                self.state.save_call(call)
                job["http_status"] = exc.status
                if exc.diagnostic_id:
                    job["diagnostic_id"] = exc.diagnostic_id
                if not exc.retryable or job["attempts"] >= self.config.limits["max_attempts"]:
                    job.update(
                        status="failed",
                        error=(
                            "provider_request_rejected"
                            if not exc.retryable
                            else "provider_attempt_bound_reached"
                        ),
                    )
                    self.state.save_job(job)
                    raise ReviewError(
                        f"Provider stopped {job['category']}/{job['role']}: {exc}; "
                        "no further inference admitted"
                    ) from None
                job.update(
                    status="pending",
                    error="provider_failure",
                    retry_at=time.time() + exc.retry_after,
                )
                self.state.save_job(job)
                raise RetryPause(str(exc)) from None
        job.update(status="failed", error="invalid_output_after_repair")
        self.state.save_job(job)
        return job

    def job(self, run, phase, category, role, messages, contract, extra=None):
        if len(canonical(messages)) > self.config.limits["input_chars"]:
            raise ReviewError("Prepared context exceeds configured input bound")
        key = digest([run["id"], phase, category, role, messages])
        return {
            "id": key,
            "run_id": run["id"],
            "phase": phase,
            "category": category,
            "role": role,
            "messages": messages,
            "contract": contract,
            "status": "pending",
            "prompt_digest": digest(messages),
            **(extra or {}),
        }

    def run(self, run):
        self.started = time.monotonic()
        self.active_before = run.get("active_seconds", 0)
        if run["config_digest"] != self.config.fingerprint:
            raise ReviewError(
                "Run configuration changed; preserve it or submit a new run explicitly"
            )
        run.update(status="running", runtime_version=__version__)
        self.state.save_run(run)
        try:
            if (
                run["mode"] == "review"
                and "source_sha" in run
                and run.get("quality_protocol") != 2
                and self.state.jobs(run["id"])
            ):
                raise ReviewError(
                    "Review protocol changed; preserve the old report and submit a new slice"
                )
            if (
                run["mode"] == "review"
                and self.state.jobs(run["id"])
                and run.get("review_contract_revision") != 3
            ):
                raise ReviewError("Review evidence contract changed; submit a new slice")
            diagnostics.checkpoint(
                "provider_preflight", review_run_id=run["id"], runtime_version=__version__
            )
            run["model_catalog"] = self.transport.preflight()
            self.state.record_quota(self.transport.quota())
            if run["mode"] == "smoke":
                self.smoke(run)
            else:
                diagnostics.checkpoint("review_preparation", review_run_id=run["id"])
                self.review(run)
        except ProviderFailure as exc:
            run.update(status="paused_retry" if exc.retryable else "failed", verdict="INCOMPLETE")
            run["errors"].append(
                {
                    "kind": "provider_preflight_unavailable",
                    "http_status": exc.status,
                    "diagnostic_id": exc.diagnostic_id,
                    "at": now(),
                }
            )
        except RetryPause:
            run.update(status="paused_retry", verdict="INCOMPLETE")
            run["errors"].append({"kind": "provider_retry_pending", "at": now()})
        except BudgetExhausted:
            # A paused run can resume after UTC quota reset, provided its total
            # run/deadline cap remains. Exhausted run caps are terminal slices.
            total = len(self.state.calls(run["id"]))
            status = (
                "incomplete"
                if total >= self.config.limits["run_calls"] or self.deadline()
                else "paused_budget"
            )
            run.update(status=status, verdict="INCOMPLETE")
            run["errors"].append({"kind": "budget_or_active_time_bound", "at": now()})
        except ReviewError as exc:
            diagnostics.failure("review_execution", exception=exc, review_run_id=run["id"])
            run.update(status="failed", verdict="INCOMPLETE")
            run["errors"].append({"kind": "review_error", "message": str(exc), "at": now()})
        finally:
            latest = self.state.run(run["id"])
            if latest["status"] == "cancelled":
                run.update(status="cancelled", cancellation=latest.get("cancellation"))
            run["active_seconds"] = self.active_before + time.monotonic() - self.started
            run["call_count"] = len(self.state.calls(run["id"]))
            run["storage_status"] = "exported"
            self.state.save_run(run)
            try:
                diagnostics.checkpoint("result_publication", review_run_id=run["id"])
                self.results.export(run)
                receipt = self.results.sync()
                run["storage_status"] = receipt["status"]
                run["storage_receipt"] = receipt
            except ReviewError as exc:
                diagnostics.failure("result_publication", exception=exc, review_run_id=run["id"])
                run["execution_status"] = run["status"]
                run.update(status="storage_sync_failed", storage_status="failed")
                run["errors"].append({"kind": "storage_sync_failed", "message": str(exc)})
            self.state.save_run(run)
        return run

    def smoke(self, run):
        jobs = self.state.jobs(run["id"])
        if not jobs:
            contract = {
                "type": "object",
                "properties": {"ok": {"type": "boolean"}},
                "required": ["ok"],
                "additionalProperties": False,
            }
            for role in ("discovery", "verifier_a", "verifier_b"):
                job = self.job(
                    run,
                    "smoke",
                    "compatibility",
                    role,
                    [
                        {"role": "system", "content": 'Return only JSON: {"ok":true}. No tools.'},
                        {
                            "role": "user",
                            "content": "Confirm JSON compatibility. Schema: " + canonical(contract),
                        },
                    ],
                    contract,
                )
                self.state.save_job(job)
            jobs = self.state.jobs(run["id"])
        for job in jobs:
            self.invoke(run, job, lambda data: data)
        run.update(
            status="completed"
            if all(j["status"] == "completed" for j in self.state.jobs(run["id"]))
            else "incomplete",
            verdict="COMPATIBILITY_ONLY",
        )

    def review(self, run):
        run["review_contract_revision"] = 3
        if "source_sha" not in run:
            snap = source.snapshot(self.config, run["profile"])
            captured_ci = ci.collect(
                run["repository"],
                snap["sha"],
                self.config.limits,
                ref=self.config.repos[run["profile"]].get("ref", "main"),
            )
            run.update(
                quality_protocol=2,
                source_sha=snap["sha"],
                source_manifest=snap["manifest_digest"],
                source_omissions=snap["omitted"],
                ci_errors=captured_ci["errors"],
                ci_truncated=captured_ci["truncated"],
                ci_digest=captured_ci["digest"],
                scope="bounded baseline slices; repeated unchanged SHA still reviewed",
                config_receipt=self.config.public_receipt(),
            )
            self.results.evidence(run, snap, captured_ci)
            self.state.save_run(run)
        else:
            snap, captured_ci = self.results.load_evidence(run)
            if (
                snap["sha"] != run["source_sha"]
                or snap["manifest_digest"] != run["source_manifest"]
            ):
                raise ReviewError("Pinned evidence no longer matches the run receipt")
        source.verify_snapshot(snap)
        ci.verify_capture(captured_ci)
        index = SourceIndex(snap)
        jobs = self.state.jobs(run["id"], "discovery")
        if not jobs:
            history = self.state.meta("coverage:" + run["repository"]) or {}
            preferred = list(run.get("paths", []))
            for finding in self.state.findings(run["repository"]):
                if finding["review"].get("quality_protocol") == 2 and finding["review"][
                    "workflow_status"
                ] in ("accepted", "deferred"):
                    preferred.extend(e["path"] for e in finding["review"]["evidence"])
            bundles = source.build_bundles(
                snap, self.config.limits, history, preferred, index=index
            )
            for bundle in bundles:
                ci_data = (
                    ci.model_context(
                        captured_ci, 2500 if bundle["category"] != "ci_health" else 12000
                    )
                    if bundle["category"] in ("ci_health", "tests", "dependencies_operations")
                    else None
                )
                # JSON escaping, inventory, schemas and line prefixes count toward the bound.
                while bundle["excerpts"]:
                    bundle["subject_paths"] = sorted(
                        {e["path"] for e in bundle["excerpts"] if not e.get("context_only")}
                    )
                    present = {e["path"] for e in bundle["excerpts"]}
                    bundle["test_subject_paths"] = [
                        p for p in bundle.get("test_subject_paths", []) if p in present
                    ]
                    bundle["digest"] = digest({k: v for k, v in bundle.items() if k != "digest"})
                    contract = contracts.discovery_contract(
                        int(self.config.limits["candidates_per_bundle"]),
                        ci_data,
                        bundle["excerpts"],
                        citation_paths=bundle["subject_paths"]
                        + (
                            bundle.get("test_subject_paths", [])
                            if bundle["category"] == "tests"
                            else []
                        ),
                    )
                    messages = prompts.discovery(
                        bundle, snap, ci_data, int(self.config.limits["candidates_per_bundle"])
                    )
                    messages.append(
                        {"role": "user", "content": "OUTPUT_SCHEMA: " + canonical(contract)}
                    )
                    if len(canonical(messages)) <= self.config.limits["input_chars"] - 2500:
                        break
                    removed = bundle["excerpts"].pop()
                    if len(bundle["context_gaps"]) < 20:
                        bundle["context_gaps"].append(
                            {
                                "path": removed["path"],
                                "reason": "serialized_input_bound",
                                "role": removed.get("role", "source"),
                            }
                        )
                if not bundle["excerpts"]:
                    raise ReviewError("No source excerpt fits prepared context")
                job = self.job(
                    run,
                    "discovery",
                    bundle["category"],
                    "discovery",
                    messages,
                    contract,
                    {"bundle": bundle},
                )
                self.state.save_job(job)
            jobs = self.state.jobs(run["id"], "discovery")
        if not jobs:
            raise ReviewError("No reviewable source; review incomplete")
        discovery_limited = False
        for job in jobs:
            completed = [
                j for j in self.state.jobs(run["id"], "discovery") if j["status"] == "completed"
            ]
            count = sum(len(j["result"]["candidates"]) for j in completed)
            keep = 2 * (count + int(self.config.limits["candidates_per_bundle"]))
            try:
                self.invoke(
                    run,
                    job,
                    lambda data, b=job["bundle"]: contracts.grounded_candidates(
                        data, snap, b, captured_ci
                    ),
                    keep=keep,
                )
            except BudgetExhausted:
                discovery_limited = True
                break  # Spend the held capacity validating already discovered claims.
        candidates = []
        for job in self.state.jobs(run["id"], "discovery"):
            if job["status"] == "completed":
                for index, candidate in enumerate(job["result"]["candidates"]):
                    c = dict(candidate)
                    c.update(
                        id="C-" + digest([job["id"], index])[:24],
                        discovery_call_id=job["last_call_id"],
                    )
                    candidates.append(c)
        # Group within categories and adapt batch size to actual context, not a
        # claim count alone. Each role gets separate fresh messages/invocations.
        unique = []
        for candidate in candidates:
            known = [{"finding_id": c["id"], "review": c} for c in unique]
            found, _ = match(candidate, known)
            if found:
                prior = next(c for c in unique if c["id"] == found)
                prior["evidence"] = list(
                    {e["id"]: e for e in prior["evidence"] + candidate["evidence"]}.values()
                )
                prior.setdefault("discovery_call_ids", [prior["discovery_call_id"]]).append(
                    candidate["discovery_call_id"]
                )
                prior["ci_evidence_ids"] = sorted(
                    set(prior["ci_evidence_ids"] + candidate["ci_evidence_ids"])
                )
            else:
                unique.append(candidate)
        candidates = unique
        self.prepare_verifiers(run, candidates, snap, captured_ci)
        for job in self.state.jobs(run["id"], "verification"):
            self.invoke(
                run,
                job,
                lambda data, j=job: contracts.grounded_verdicts(
                    data,
                    snap,
                    j["excerpts"],
                    j["candidate_ids"],
                    captured_ci,
                    quality=j.get("review_context"),
                    kinds={c["id"]: c["kind"] for c in candidates},
                ),
            )
        vote_map = defaultdict(list)
        for job in self.state.jobs(run["id"], "verification"):
            if job["status"] == "completed":
                for verdict in job["result"]["verdicts"]:
                    vote_map[verdict["candidate_id"]].append(
                        {**verdict, "role": job["role"], "call_id": job["last_call_id"]}
                    )
        changes = []
        for candidate in candidates:
            changes.append(
                self.registry.observe(
                    candidate,
                    run,
                    vote_map[candidate["id"]],
                    prompts.provenance(candidate["category"]),
                )
            )
        history = self.state.meta("coverage:" + run["repository"]) or {}
        coverage = {}
        for job in self.state.jobs(run["id"], "discovery"):
            category = job["category"]
            row = coverage.setdefault(
                category,
                {
                    "jobs": 0,
                    "completed": 0,
                    "reviewed_excerpts": [],
                    "notes": [],
                    "limitations": "Slice coverage, not whole-repository proof",
                },
            )
            row["jobs"] += 1
            if job["status"] == "completed":
                row["completed"] += 1
                row["notes"].append(job["result"]["coverage_notes"])
                for excerpt in job["bundle"]["excerpts"]:
                    if not excerpt.get("context_only"):
                        key = (
                            category
                            + ":"
                            + digest([excerpt["path"], excerpt["start_line"], excerpt["blob_sha"]])
                        )
                        if job.get("coverage_recorded") is not True:
                            history[key] = history.get(key, 0) + 1
                        row["reviewed_excerpts"].append(
                            {k: excerpt[k] for k in ("path", "start_line", "end_line", "blob_sha")}
                        )
                job["coverage_recorded"] = True
                self.state.save_job(job)
        self.state.meta("coverage:" + run["repository"], history)
        run.update(coverage=coverage, findings=changes)
        incomplete = (
            discovery_limited
            or any(j["status"] != "completed" for j in self.state.jobs(run["id"]))
            or any(
                {v["role"] for v in vote_map[c["id"]]} != {"verifier_a", "verifier_b"}
                for c in candidates
            )
        )
        if discovery_limited:
            run["errors"].append({"kind": "discovery_budget_limited"})
        run["status"] = "incomplete" if incomplete else "completed"
        run["verdict"] = (
            "INCOMPLETE"
            if incomplete or captured_ci["errors"]
            else "FINDINGS"
            if any(c["validation_status"] == "source_supported" for c in changes)
            else "NO_CONFIRMED_FINDINGS_IN_REVIEWED_SLICES"
        )

    def prepare_verifiers(self, run, candidates, snap, captured_ci):
        diagnostics.checkpoint("verification_preparation", review_run_id=run["id"])
        prepared = self.state.jobs(run["id"], "verification")
        existing = {j["id"] for j in prepared}
        roles = defaultdict(set)
        for job in prepared:
            for candidate_id in job["candidate_ids"]:
                roles[candidate_id].add(job["role"])
        grouped = defaultdict(list)
        for candidate in candidates:
            # A resume uses the original pinned jobs even after prompt tooling
            # changes; completed attempts must never acquire duplicate votes.
            if roles[candidate["id"]] != {"verifier_a", "verifier_b"}:
                grouped[candidate["category"]].append(candidate)
        for category, remaining in grouped.items():
            while remaining:
                count = min(len(remaining), int(self.config.limits["verification_batch"]))
                while count:
                    batch = remaining[:count]
                    excerpts, review_context = SourceIndex(snap).for_claims(
                        batch, int(self.config.limits["input_chars"]) // 2
                    )
                    ci_data = (
                        ci.model_context(
                            captured_ci,
                            6000,
                            required_ids={
                                reference for c in batch for reference in c["ci_evidence_ids"]
                            },
                        )
                        if category == "ci_health" or any(c["ci_evidence_ids"] for c in batch)
                        else None
                    )
                    # Source retrieval alone cannot budget the serialized prompt: CI,
                    # inventory, numbered text and the schema all add overhead.
                    # Trim supporting units only, rebuilding both prompts and schema.
                    while True:
                        contract = contracts.verification_contract(
                            excerpts, ci_data, quality=True, candidate_ids=[c["id"] for c in batch]
                        )
                        proposed = []
                        for role in ("verifier_a", "verifier_b"):
                            messages = prompts.verification(
                                batch, excerpts, snap, ci_data, role, review_context
                            )
                            messages.append(
                                {"role": "user", "content": "OUTPUT_SCHEMA: " + canonical(contract)}
                            )
                            if len(canonical(messages)) > self.config.limits["input_chars"] - 2500:
                                break
                            proposed.append(
                                self.job(
                                    run,
                                    "verification",
                                    category,
                                    role,
                                    messages,
                                    contract,
                                    {
                                        "candidate_ids": [c["id"] for c in batch],
                                        "excerpts": list(excerpts),
                                        "review_context": review_context,
                                    },
                                )
                            )
                        if len(proposed) == 2:
                            break
                        optional = next(
                            (
                                i
                                for i in reversed(range(len(excerpts)))
                                if excerpts[i].get("context_only")
                                and not any(
                                    e["kind"] == "source"
                                    and e["path"] == excerpts[i]["path"]
                                    and e["start_line"] <= excerpts[i]["end_line"]
                                    and e["end_line"] >= excerpts[i]["start_line"]
                                    for c in batch
                                    for e in c["evidence"]
                                )
                            ),
                            None,
                        )
                        if optional is None:
                            break  # Split the batch; never discard a claim's cited evidence.
                        omitted = excerpts.pop(optional)
                        review_context["context_gaps"].append(
                            {
                                "path": omitted["path"],
                                "role": omitted["role"],
                                "start_line": omitted["start_line"],
                                "end_line": omitted["end_line"],
                                "reason": "serialized_verification_input_bound",
                            }
                        )
                    if len(proposed) == 2:
                        for job in proposed:
                            if job["id"] not in existing:
                                self.state.save_job(job)
                        break
                    count -= 1
                if not count:
                    raise ReviewError("Candidate verification context exceeds input bound")
                remaining = remaining[count:]
