"""The portable agent interface. Hermes is one caller, not the state owner."""

import json
import math
import re
import tempfile
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import diagnostics
from .config import Config
from .contracts import schema, validate
from .engine import Engine
from .registry import Registry
from .state import State
from .storage import Results
from .transport import OpenRouter
from .util import ReviewError, atomic_json, canonical, command, digest, lock, now


class Application:
    def __init__(self, config, *, transport=None):
        self.config = config if isinstance(config, Config) else Config.load(config)
        self.state = State(self.config.state / "review.sqlite", limits=self.config.limits)
        self.results = Results(self.config, self.state)
        self.transport = transport or OpenRouter(self.config)
        self.registry = Registry(self.state)

    def submit(self, name, *, trigger_id=None, mode="review", paths=None):
        profile = self.config.repos.get(name)
        if not profile or not profile.get("enabled", False):
            raise ReviewError("Repository profile is unknown or disabled")
        run = self.state.submit(
            profile["repository"],
            name,
            trigger_id or "manual:" + uuid.uuid4().hex,
            self.config.fingerprint,
            mode,
            paths,
        )
        if run["status"] in ("paused_retry", "paused_budget", "storage_sync_failed"):
            if run["status"] == "storage_sync_failed":
                run["retry_sync"] = True
            run["status"] = "queued"
            self.state.save_run(run)
        return run

    def wake(self):
        unit = self.config.data.get("worker_service")
        if unit:
            if not re.fullmatch(r"repo-review[-a-z0-9]*\.service", unit):
                raise ReviewError("Invalid owned worker service name")
            command(["systemctl", "--user", "start", "--no-block", unit], timeout=15)
            return "worker_started_or_already_active"
        return "queued; call the worker interface from a durable process"

    def summary(self, run):
        keys = (
            "id",
            "repository",
            "profile",
            "mode",
            "status",
            "verdict",
            "source_sha",
            "created_at",
            "updated_at",
            "call_count",
            "storage_status",
            "storage_receipt",
            "findings",
            "errors",
            "active_seconds",
        )
        result = {k: run[k] for k in keys if k in run}
        result["call_count"] = len(self.state.calls(run["id"]))
        counts = {}
        for job in self.state.jobs(run["id"]):
            key = job["phase"] + ":" + job["status"]
            counts[key] = counts.get(key, 0) + 1
        result["jobs"] = counts
        overview = self.results.overview_reference(run)
        if overview:
            result["overview"] = overview
        return result

    def work(self):
        with diagnostics.session(self.config.state / "diagnostics", "worker"):
            return self._work()

    def _work(self):
        diagnostics.checkpoint("destination_prepare")
        with lock(self.config.state / "worker.lock", blocking=False):
            self.results.prepare()
            self.state.recover()
            outcomes = []
            # Snapshot once: a paused job is not re-entered repeatedly in one drain.
            pending = [
                r
                for r in reversed(self.state.runs())
                if r["status"]
                in ("queued", "running", "paused_retry", "paused_budget", "storage_sync_failed")
            ]
            for run in pending:
                if run["status"] == "storage_sync_failed" or run.get("retry_sync"):
                    try:
                        run["status"] = run.get("execution_status", "incomplete")
                        self.results.export(run)
                        receipt = self.results.sync()
                        run.update(storage_status=receipt["status"], storage_receipt=receipt)
                        run.pop("retry_sync", None)
                    except ReviewError:
                        run["status"] = "storage_sync_failed"
                        run["storage_status"] = "failed"
                        run.pop("retry_sync", None)
                    self.state.save_run(run)
                else:
                    jobs = self.state.jobs(run["id"])
                    if any(
                        j.get("retry_at", 0) > time.time()
                        for j in jobs
                        if j["status"] not in ("completed", "failed")
                    ):
                        run["status"] = "paused_retry"
                        self.state.save_run(run)
                        outcomes.append(self.summary(run))
                        continue
                    with diagnostics.session(
                        self.config.state / "diagnostics", "review", run["id"]
                    ):
                        run = Engine(self.config, self.state, self.results, self.transport).run(run)
                        diagnostics.checkpoint(
                            "review_finished",
                            review_status=run["status"],
                            storage_status=run["storage_status"],
                        )
                outcomes.append(self.summary(run))
            try:
                diagnostics.checkpoint("ledger_backup")
                backup = self.backup()
                atomic_json(self.results.root / "pilot-assessment.json", self.pilot())
                self.results.sync()
            except ReviewError as exc:
                diagnostics.failure("ledger_backup", exception=exc)
                backup = {"status": "backup_or_export_failed", "message": str(exc)}
                self.state.meta("last_maintenance_error", backup)
            return {"runs": outcomes, "accounting": self.state.accounting(), "backup": backup}

    def serve(self):
        """Idle without network/exports; pick up work submitted during another run."""
        while True:
            if any(
                r["status"] in ("queued", "running")
                or r.get("storage_status") == "exported"
                or r["status"] == "cancelled"
                and r.get("storage_status") == "pending"
                for r in self.state.runs()
            ):
                print(json.dumps(self.work()), flush=True)
            time.sleep(5)

    def backup(self):
        day = now()[:10]
        path = self.config.state / "backups" / (day + ".sqlite")
        self.state.backup(path)
        receipt = {"created_at": now(), "local_snapshot": str(path), "encrypted_export": False}
        recipient = self.config.data.get("backup_recipient_file")
        if recipient:
            self.results.private()
            with tempfile.TemporaryDirectory(dir=self.config.state) as folder:
                archive = Path(folder) / "recovery.zip"
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as output:
                    output.write(path, "review.sqlite")
                    # References only: credentials themselves stay in the existing
                    # secret store and its separately managed encrypted recovery.
                    output.writestr("profile.json", canonical(self.config.data))
                encrypted = archive.with_suffix(".zip.age")
                command(
                    [
                        "age",
                        "--encrypt",
                        "--recipients-file",
                        str(recipient),
                        "--output",
                        str(encrypted),
                        str(archive),
                    ]
                )
                destination = self.results.root / "backups" / (day + ".zip.age")
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                encrypted.replace(destination)
                receipt.update(
                    encrypted_export=True,
                    artifact="backups/" + destination.name,
                    encrypted_sha256=digest(destination.read_bytes()),
                )
        self.state.meta("last_backup", receipt)
        return receipt

    def pilot(self):
        profile = self.config.data.get("pilot_repository") or next(iter(self.config.repos))
        runs = [r for r in self.state.runs() if r["mode"] == "review" and r["profile"] == profile]
        zone = ZoneInfo(self.config.data.get("timezone", "Europe/Berlin"))
        completed = [r for r in runs if r["status"] == "completed"]
        days = {
            datetime.fromisoformat(r["created_at"]).astimezone(zone).date().isoformat()
            for r in completed
        }
        calls = sorted(len(self.state.calls(r["id"])) for r in completed)
        p95 = calls[max(0, math.ceil(len(calls) * 0.95) - 1)] if calls else None
        shas = [r.get("source_sha") for r in completed]
        observations = [f for r in completed for f in r.get("findings", [])]
        return {
            "pilot_repository": profile,
            "completed_nights": len(days),
            "minimum_nights": 5,
            "preferred_nights": 7,
            "observation_gate_met": len(days) >= 5,
            "automatic_rollout": False,
            "p95_completed_run_calls": p95,
            "three_repo_p95_request_scenario": p95 * 3 if p95 is not None else None,
            "repeated_sha_runs": len(shas) - len(set(shas)),
            "new_findings": sum(f["change"] == "new" for f in observations),
            "recurring_findings": sum(f["change"] == "recurring" for f in observations),
            "human_dispositions": {
                f["finding_id"]: f["review"]["workflow_status"]
                for f in self.state.findings()
                if f["review"]["workflow_status"] != "open"
            },
            "runs": [self.summary(r) for r in runs],
            "accounting": self.state.accounting(),
            "note": "Assess finding precision, unresolved work and other account consumers; "
            "a request scenario alone does not authorize automatic rollout",
        }

    def request(self, request):
        if not isinstance(request, dict):
            raise ReviewError("Request must be a JSON object")
        request = {"operation": "status", **request}
        validate(request, schema("request"))
        operation = request.get("operation", "status")
        fields = {
            "submit": {"repository", "trigger_id", "start_worker"},
            "smoke": {"repository", "trigger_id", "start_worker"},
            "campaign": {"trigger_id", "start_worker"},
            "resume": {"run_id", "start_worker"},
            "cancel": {"run_id", "reason"},
            "status": {"run_id"},
            "findings": {
                "repository",
                "state",
                "category",
                "query",
                "limit",
                "priority",
                "path",
                "fingerprint",
                "sha",
                "validation",
            },
            "finding": {"finding_id"},
            "disposition": {"finding_id", "state", "reason"},
            "recheck": {"finding_id", "start_worker"},
            "work": set(),
            "backup": set(),
            "sync": set(),
            "pilot": set(),
            "preflight": set(),
        }
        if operation not in fields or set(request) - fields[operation] - {"operation"}:
            raise ReviewError("Unknown operation or request fields")
        wake = None
        if operation in ("submit", "smoke"):
            run = self.submit(
                request["repository"],
                trigger_id=request.get("trigger_id"),
                mode="smoke" if operation == "smoke" else "review",
            )
            if request.get("start_worker", True):
                wake = self.wake()
            return {"run": self.summary(run), "worker": wake}
        if operation == "campaign":
            day = datetime.now(ZoneInfo(self.config.data.get("timezone", "Europe/Berlin"))).date()
            trigger = request.get("trigger_id", f"nightly:{day}")
            runs = [
                self.summary(self.submit(name, trigger_id=trigger))
                for name, repo in self.config.repos.items()
                if repo.get("enabled", False)
            ]
            if request.get("start_worker", True):
                wake = self.wake()
            return {"runs": runs, "worker": wake}
        if operation == "resume":
            run = self.state.run(request["run_id"])
            recoverable_preparation = (
                run["status"] == "failed"
                and run.get("quality_protocol") == 2
                and run.get("review_contract_revision") == 3
                and run["config_digest"] == self.config.fingerprint
                and (run.get("errors") or [{}])[-1].get("message")
                == "Candidate verification context exceeds input bound"
                and not any(
                    c["job_id"] in {j["id"] for j in self.state.jobs(run["id"], "verification")}
                    for c in self.state.calls(run["id"])
                )
                and all(j["status"] == "completed" for j in self.state.jobs(run["id"], "discovery"))
            )
            if not recoverable_preparation and run["status"] not in (
                "paused_retry",
                "paused_budget",
                "storage_sync_failed",
                "queued",
            ):
                raise ReviewError(
                    "Only paused/queued or unsynchronized runs can resume; "
                    "submit a new slice otherwise"
                )
            if recoverable_preparation:
                run.setdefault("recoveries", []).append(
                    {
                        "at": now(),
                        "reason": "verification_context_preparation_fix",
                        "preserved_calls": len(self.state.calls(run["id"])),
                    }
                )
            if run["status"] == "storage_sync_failed":
                run["retry_sync"] = True
            run["status"] = "queued"
            self.state.save_run(run)
            if request.get("start_worker", True):
                wake = self.wake()
            return {"run": self.summary(run), "worker": wake}
        if operation == "cancel":
            run = self.state.run(request["run_id"])
            if not str(request.get("reason", "")).strip():
                raise ReviewError("Cancellation requires a reason")
            if run["status"] not in ("queued", "running", "paused_budget", "paused_retry"):
                raise ReviewError("Only an active run can be cancelled")
            run.update(status="cancelled", cancellation={"at": now(), "reason": request["reason"]})
            self.state.save_run(run)
            return {
                "run": self.summary(run),
                "note": "Any in-flight dispatch remains counted; further admission stops",
            }
        if operation == "status":
            return {
                "runs": [self.summary(self.state.run(request["run_id"]))]
                if request.get("run_id")
                else [self.summary(r) for r in self.state.runs()[:30]],
                "accounting": self.state.accounting(),
                "last_backup": self.state.meta("last_backup"),
            }
        if operation == "findings":
            repo = request.get("repository")
            if repo in self.config.repos:
                repo = self.config.repos[repo]["repository"]
            findings = self.state.findings(repo)
            for key, getter in (
                (
                    "state",
                    lambda f: (
                        f["issue"]["state"]
                        if request.get("state") in ("open", "closed")
                        else f["review"]["workflow_status"]
                    ),
                ),
                ("category", lambda f: f["review"]["category"]),
                ("priority", lambda f: f["review"].get("priority")),
                ("fingerprint", lambda f: f["review"]["fingerprint"]),
                ("sha", lambda f: f["review"]["last_checked_commit"]),
                ("validation", lambda f: f["review"]["validation_status"]),
            ):
                if request.get(key):
                    findings = [f for f in findings if getter(f) == request[key]]
            if request.get("path"):
                findings = [
                    f
                    for f in findings
                    if any(request["path"] in e["path"] for e in f["review"]["evidence"])
                ]
            if request.get("query"):
                words = str(request["query"]).lower().split()
                findings = [
                    f
                    for f in findings
                    if all(
                        w
                        in (
                            f["issue"]["title"]
                            + " "
                            + f["issue"]["body"]
                            + " "
                            + f["review"]["root_cause"]
                        ).lower()
                        for w in words
                    )
                ]
            return {
                "total": len(findings),
                "findings": findings[: min(int(request.get("limit", 30)), 100)],
            }
        if operation in ("finding", "recheck"):
            finding = next(
                (f for f in self.state.findings() if f["finding_id"] == request["finding_id"]), None
            )
            if not finding:
                raise ReviewError("Unknown finding ID")
            if operation == "finding":
                return finding
            name = next(
                k for k, p in self.config.repos.items() if p["repository"] == finding["repository"]
            )
            # Recheck public affected source, never upload the private old claim.
            run = self.submit(
                name,
                paths=[e["path"] for e in finding["review"]["evidence"] if e["kind"] == "source"],
            )
            return {
                "run": self.summary(run),
                "worker": self.wake() if request.get("start_worker", True) else None,
            }
        if operation == "disposition":
            finding = self.registry.disposition(
                request["finding_id"], request["state"], request["reason"]
            )
            return {
                "finding": finding,
                "publication": "queued locally; sync exports without inference",
            }
        if operation == "work":
            return self.work()
        if operation == "sync":
            with lock(self.config.state / "worker.lock", blocking=False):
                self.results.prepare()
                self.results.export()
                return self.results.sync()
        if operation == "backup":
            with lock(self.config.state / "worker.lock", blocking=False):
                self.results.prepare()
                receipt = self.backup()
                self.results.sync()
                return receipt
        if operation == "preflight":
            return {
                "catalog": self.transport.preflight(),
                "quota": self.state.record_quota(self.transport.quota()),
            }
        if operation == "pilot":
            return self.pilot()
        raise ReviewError("Operation not implemented")
