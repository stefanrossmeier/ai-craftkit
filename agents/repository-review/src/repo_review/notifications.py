"""Inference-free, durable delivery of nightly review results through Hermes."""

import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from . import diagnostics
from .overview import priority, supported
from .util import ReviewError, atomic_json, atomic_text, command, digest, lock, now, read_json


class Notifications:
    def __init__(self, app, settings, *, sender=None, clock=time.time):
        allowed = {
            "schema_version",
            "enabled",
            "target",
            "hermes",
            "not_before",
            "max_attempts",
            "retry_seconds",
            "max_recovery_wakes",
        }
        if set(settings) - allowed or settings.get("schema_version") != 1:
            raise ReviewError("Unsupported notification configuration")
        if type(settings.get("enabled")) is not bool:
            raise ReviewError("Notification enabled must be explicit")
        if not re.fullmatch(r"telegram:-?[0-9]+(?::[0-9]+)?", settings.get("target", "")):
            raise ReviewError("Configure an explicitly authorized Telegram chat")
        if not Path(settings.get("hermes", "")).is_absolute():
            raise ReviewError("Hermes executable must be absolute")
        if not settings.get("not_before"):
            raise ReviewError("Notification activation timestamp is required")
        try:
            self.not_before = datetime.fromisoformat(settings["not_before"])
            if self.not_before.tzinfo is None:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ReviewError("Notification activation needs an explicit timezone") from exc
        if (
            type(settings.get("max_attempts", 3)) is not int
            or not 1 <= settings.get("max_attempts", 3) <= 3
        ):
            raise ReviewError("Notification delivery supports one to three attempts")
        if (
            type(settings.get("retry_seconds", 300)) is not int
            or settings.get("retry_seconds", 300) < 60
        ):
            raise ReviewError("Notification retry interval must be at least one minute")
        if (
            type(settings.get("max_recovery_wakes", 3)) is not int
            or not 0 <= settings.get("max_recovery_wakes", 3) <= 3
        ):
            raise ReviewError("At most three recovery wakes are supported")
        self.app, self.settings, self.clock = app, settings, clock
        self.sender = sender or self.send
        self.directory = app.config.state / "notifications"
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.directory / "outbox.sqlite"
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS notices (id TEXT PRIMARY KEY, document TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS recovery "
                "(run_id TEXT PRIMARY KEY, attempts INTEGER NOT NULL)"
            )
        self.path.chmod(0o600)

    def records(self):
        with sqlite3.connect(self.path) as db:
            return [
                json.loads(row[0]) for row in db.execute("SELECT document FROM notices ORDER BY id")
            ]

    def save(self, record):
        with sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT INTO notices VALUES (?,?) ON CONFLICT(id) "
                "DO UPDATE SET document=excluded.document",
                (record["id"], json.dumps(record)),
            )

    def text(self, run):
        with self.app.state.connection() as db:
            events = [
                self.app.state.decode(row)
                for row in db.execute(
                    "SELECT document FROM events WHERE run_id=? ORDER BY id", (run["id"],)
                )
            ]
        approved = [e for e in events if supported(e)]
        high = sorted(
            (e for e in approved if priority(e) in ("P1", "P2")),
            key=lambda e: (priority(e), e["candidate"]["title"]),
        )
        rejected = sum(e["validation_status"] == "rejected" for e in events)
        calls = self.app.state.calls(run["id"])
        lines = [
            f"Repository review: {run['profile']}",
            f"Status: {run['status']}; commit {str(run.get('source_sha') or 'unavailable')[:12]}.",
            f"Run: {run['id']}",
        ]
        if run["status"] == "completed":
            lines.append(
                "All configured review jobs completed; "
                "coverage is limited to the configured slices."
            )
        else:
            lines.append(
                "Review incomplete or paused. Consult the overview and job failures "
                "before interpreting findings."
            )
            failed_jobs = [j for j in self.app.state.jobs(run["id"]) if j["status"] == "failed"]
            for job in failed_jobs[:3]:
                if job["status"] == "failed":
                    # These identifiers are collector-owned, never raw model text or stderr.
                    labels = [str(job.get(k, "")) for k in ("category", "role", "error")]
                    if all(re.fullmatch(r"[a-z_]{1,60}", v) for v in labels):
                        detail = f"Failed check: {labels[0]}/{labels[1]}: {labels[2]}; "
                        detail += f"{int(job.get('attempts', 0))} attempt(s)."
                        if type(job.get("http_status")) is int:
                            detail += f" HTTP {job['http_status']}."
                        reference = job.get("diagnostic_id", "")
                        if re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{12}", reference):
                            detail += f" Diagnostic: {reference}."
                        lines.append(detail)
            if len(failed_jobs) > 3:
                lines.append(
                    f"{len(failed_jobs) - 3} additional failed checks are listed in the report."
                )
        if high:
            lines.append(f"{len(high)} provisionally supported P1/P2 finding(s):")
            for event in high[:5]:
                title = re.sub(r"[\x00-\x1f]", " ", event["candidate"]["title"])[:200]
                title = re.sub(r"(?i)media\s*:", "media marker ", title)
                lines.append(f"- {priority(event)}: {title}")
            lines.append(
                "Supported by two fresh source reviews; "
                "no exploit or production reproduction was run."
            )
        else:
            lines.append("No high-ranking findings (P1/P2) were verified in this run.")
        lines.append(
            f"Results: {len(approved)} supported; "
            f"{len(events) - len(approved) - rejected} unresolved; {rejected} rejected."
        )
        known = [float(c["cost_usd"]) for c in calls if c.get("cost_usd") is not None]
        lines.append(
            f"Requests: {len(calls)}; reported cost ${sum(known):.6f}; "
            f"{len(calls) - len(known)} attempt(s) with unknown cost."
        )
        accounting = self.app.state.accounting()
        used = sum(c["n"] for c in accounting["counts"] if c["day"] == accounting["utc_day"])
        lines.append(
            f"Owned UTC-day ledger: {used}/{accounting['local_daily_limit']} calls. "
            "Scheduler and notifications use no model calls."
        )
        if run.get("storage_status") in ("pushed", "persisted"):
            overview = self.app.results.overview_reference(run)
            if overview:
                lines.append("Overview: " + overview.get("url", overview["path"]))
        else:
            lines.append(
                "Results are not yet published; "
                "a completion update will follow successful synchronization."
            )
        return "\n\n".join(lines) + "\n"

    def send(self, record):
        if re.search(r"(?i)\bmedia\s*:", record["text"]):
            raise ReviewError("Notification text cannot request file attachments")
        path = self.directory / (record["id"] + ".txt")
        atomic_text(path, record["text"])
        result = json.loads(
            command(
                [
                    self.settings["hermes"],
                    "send",
                    "--to",
                    self.settings["target"],
                    "--file",
                    str(path),
                    "--json",
                ],
                timeout=45,
            )
        )
        if (
            not isinstance(result, dict)
            or result.get("success") is not True
            or result.get("skipped")
            or result.get("error")
        ):
            raise ReviewError("Hermes reported a notification delivery error")
        return result

    def recover(self, run):
        """Wake durable retries/sync only; the engine's existing dispatch limits still apply."""
        if run["status"] == "paused_retry" and any(
            j.get("retry_at", 0) > self.clock()
            for j in self.app.state.jobs(run["id"])
            if j["status"] not in ("completed", "failed")
        ):
            return False
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT attempts FROM recovery WHERE run_id=?", (run["id"],)
            ).fetchone()
            count = row[0] if row else 0
            if count >= self.settings.get("max_recovery_wakes", 3):
                return False
            db.execute(
                "INSERT INTO recovery VALUES (?,?) ON CONFLICT(run_id) "
                "DO UPDATE SET attempts=excluded.attempts",
                (run["id"], count + 1),
            )
        try:
            self.app.request({"operation": "resume", "run_id": run["id"], "start_worker": True})
            return True
        except ReviewError:
            return False

    def tick(self):
        if not self.settings["enabled"]:
            return {"enabled": False, "sent": 0}
        with lock(self.directory / "notify.lock", blocking=False):
            diagnostics.checkpoint("destination_visibility")
            self.app.results.private()
            records = {r["id"]: r for r in self.records()}
            statuses = {
                "completed",
                "incomplete",
                "failed",
                "cancelled",
                "paused_retry",
                "paused_budget",
                "storage_sync_failed",
            }
            runs = self.app.state.runs()
            current = {r["id"]: r["status"] for r in runs}
            for record in records.values():
                if record["status"] not in ("sent", "superseded") and (
                    current.get(record["run_id"]) != record["run_status"]
                    or record["target"] != self.settings["target"]
                ):
                    record.update(status="superseded", published=False)
                    self.save(record)
            for run in runs:
                if (
                    run["mode"] != "review"
                    or not run["trigger_id"].startswith("nightly:")
                    or datetime.fromisoformat(run["created_at"]) < self.not_before
                    or run["status"] not in statuses
                ):
                    continue
                if run["status"] in ("paused_retry", "storage_sync_failed") and self.recover(run):
                    continue
                if run["status"] in ("completed", "incomplete", "failed", "cancelled") and run.get(
                    "storage_status"
                ) not in ("pushed", "persisted"):
                    continue
                key = digest([run["id"], run["status"], self.settings["target"]])
                if key not in records:
                    record = {
                        "id": key,
                        "run_id": run["id"],
                        "run_status": run["status"],
                        "target": self.settings["target"],
                        "created_at": now(),
                        "text": self.text(run),
                        "status": "pending",
                        "attempts": 0,
                        "retry_at": 0,
                        "published": False,
                    }
                    self.save(record)
                    records[key] = record
            sent = 0
            for record in records.values():
                if (
                    record["status"] in ("sent", "superseded")
                    or record["attempts"] >= self.settings.get("max_attempts", 3)
                    or record["retry_at"] > self.clock()
                ):
                    continue
                record.update(
                    status="sending",
                    attempts=record["attempts"] + 1,
                    retry_at=self.clock() + self.settings.get("retry_seconds", 300),
                    published=False,
                )
                self.save(
                    record
                )  # persist before the external effect; an interrupted attempt remains counted
                try:
                    diagnostics.checkpoint(
                        "delivery", notice_id=record["id"], review_run_id=record["run_id"]
                    )
                    receipt = self.sender(record)
                    record.update(status="sent", delivered_at=now(), delivery_receipt=receipt)
                    sent += 1
                except (ReviewError, ValueError, OSError) as exc:
                    reference = diagnostics.failure(
                        "notice_delivery",
                        exception=exc,
                        notice_id=record["id"],
                        review_run_id=record["run_id"],
                    )
                    record.update(
                        status="retry_pending",
                        last_error="Delivery failed or acknowledgement unavailable",
                    )
                    if reference:
                        record["diagnostic_id"] = reference
                self.save(record)
            return {
                "enabled": True,
                "sent": sent,
                "pending_or_exhausted": sum(
                    r["status"] not in ("sent", "superseded") for r in self.records()
                ),
            }

    def publish(self):
        records = self.records()
        if not any(not r.get("published") for r in records):
            return {"status": "unchanged"}
        try:
            with lock(self.app.config.state / "worker.lock", blocking=False):
                self.app.results.prepare()
                for record in records:
                    atomic_json(
                        self.app.results.root / "notifications" / (record["id"] + ".json"), record
                    )
                receipt = self.app.results.sync()
                for record in records:
                    record["published"] = True
                    self.save(record)
                return receipt
        except ReviewError:
            return {"status": "deferred; worker active or storage unavailable"}


def main():
    import argparse

    from .application import Application

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(Path.home() / ".config/repo-review/profile.json"))
    parser.add_argument(
        "--notifications", default=str(Path.home() / ".config/repo-review/notifications.json")
    )
    args = parser.parse_args()
    app = Application(args.config)
    recorder = None
    try:
        with diagnostics.session(app.config.state / "diagnostics", "notifier") as recorder:
            notifier = Notifications(app, read_json(args.notifications))
            result = notifier.tick()
            diagnostics.checkpoint("notice_publication")
            result["publication"] = notifier.publish()
            print(json.dumps(result))
    except Exception as exc:
        # Hermes may forward this stderr into its failure alert. Never expose a
        # default Python exception chain (which can include command arguments).
        print(
            json.dumps(
                {
                    "error": "Notifier failed; inspect private evidence on the host",
                    "exception_type": type(exc).__name__,
                    "stage": recorder.stage if recorder else "unavailable",
                    "diagnostic_id": recorder.last_failure if recorder else None,
                }
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
