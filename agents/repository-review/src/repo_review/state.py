"""Transactional queue, index, and fail-closed quota admission."""

import contextlib
import math
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .util import ReviewError, atomic_json, canonical, now


class BudgetExhausted(ReviewError):
    pass


class RateWait(ReviewError):
    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__("Inference rate or concurrency capacity unavailable")


class State:
    def __init__(self, path, clock=time.time, limits=None):
        self.path = Path(path)
        self.limits = limits or {}
        identity = self.path.with_suffix(".identity.json")
        if identity.exists() and not self.path.exists():
            raise ReviewError("Ledger missing from an initialized instance; restore its backup")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.clock = clock
        with self.connection() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1) or identity.exists() and version != 1:
                raise ReviewError("Unsupported state schema")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ReviewError("State integrity check failed; inference disabled")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, repository TEXT NOT NULL, profile TEXT NOT NULL,
                    trigger_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, document TEXT NOT NULL,
                    UNIQUE(repository, trigger_id));
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    phase TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL,
                    document TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS jobs_run ON jobs(run_id);
                CREATE TABLE IF NOT EXISTS calls (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    repository TEXT NOT NULL, category TEXT NOT NULL, day TEXT NOT NULL,
                    created REAL NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
                    document TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS calls_day ON calls(day);
                CREATE TABLE IF NOT EXISTS quota_days (
                    day TEXT PRIMARY KEY, reserve_floor INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS quota_observations (
                    id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS findings (
                    id TEXT PRIMARY KEY, repository TEXT NOT NULL, document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, finding_id TEXT NOT NULL,
                    document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, document TEXT NOT NULL);
                PRAGMA user_version=1;
            """)
        self.path.chmod(0o600)
        if not identity.exists():
            atomic_json(identity, {"schema_version": 1, "instance_id": uuid.uuid4().hex})

    @contextlib.contextmanager
    def connection(self):
        try:
            db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            try:
                yield db
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise ReviewError("State database unavailable; inference disabled") from exc

    @contextlib.contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def decode(row):
        import json

        return json.loads(row["document"]) if row else None

    def submit(self, repository, profile, trigger_id, config_digest, mode="review", paths=None):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM runs WHERE repository=? AND (trigger_id=? OR status IN "
                "('queued','running','paused_budget','paused_retry','storage_sync_failed')) "
                "ORDER BY created_at LIMIT 1",
                (repository, trigger_id),
            ).fetchone()
            if row:
                return self.decode(row)
            run = {
                "schema_version": 1,
                "id": uuid.uuid4().hex,
                "repository": repository,
                "profile": profile,
                "trigger_id": trigger_id,
                "mode": mode,
                "paths": paths or [],
                "status": "queued",
                "created_at": now(),
                "updated_at": now(),
                "config_digest": config_digest,
                "active_seconds": 0,
                "coverage": {},
                "errors": [],
                "storage_status": "pending",
            }
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",
                (
                    run["id"],
                    repository,
                    profile,
                    trigger_id,
                    run["status"],
                    run["created_at"],
                    run["updated_at"],
                    canonical(run),
                ),
            )
            return run

    def run(self, run_id):
        with self.connection() as db:
            value = self.decode(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
        if not value:
            raise ReviewError("Unknown run ID")
        return value

    def runs(self):
        with self.connection() as db:
            return [
                self.decode(r) for r in db.execute("SELECT * FROM runs ORDER BY created_at DESC")
            ]

    def save_run(self, run):
        run["updated_at"] = now()
        with self.transaction() as db:
            db.execute(
                "UPDATE runs SET status=?,updated_at=?,document=? WHERE id=?",
                (
                    run["status"],
                    run["updated_at"],
                    canonical(run),
                    run["id"],
                ),
            )

    def jobs(self, run_id, phase=None):
        with self.connection() as db:
            sql = "SELECT * FROM jobs WHERE run_id=?"
            args = [run_id]
            if phase:
                sql += " AND phase=?"
                args.append(phase)
            return [self.decode(r) for r in db.execute(sql + " ORDER BY id", args)]

    def save_job(self, job):
        with self.transaction() as db:
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "status=excluded.status,document=excluded.document",
                (
                    job["id"],
                    job["run_id"],
                    job["phase"],
                    job["category"],
                    job["status"],
                    canonical(job),
                ),
            )

    def meta(self, key, value=None):
        with self.transaction() as db:
            if value is not None:
                db.execute(
                    "INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET "
                    "document=excluded.document",
                    (key, canonical(value)),
                )
            return self.decode(
                db.execute("SELECT document FROM meta WHERE key=?", (key,)).fetchone()
            )

    def record_quota(self, quota):
        required = ("used", "limit", "remaining")
        if any(type(quota.get(k)) is not int or quota[k] < 0 for k in required):
            raise ReviewError("Provider quota counter missing; inference disabled")
        quota = {k: quota[k] for k in required}
        with self.transaction() as db:
            db.execute(
                "INSERT INTO quota_observations(observed_at,document) VALUES (?,?)",
                (now(), canonical(quota)),
            )
        return quota

    def reserve(self, run, job, model, limits, quota, keep=0):
        stamp = self.clock()
        day = datetime.fromtimestamp(stamp, UTC).date().isoformat()
        with self.transaction() as db:
            # Reserve a fixed fraction of initial daily remaining allowance, not
            # a shrinking fraction that would eventually spend the whole account.
            db.execute(
                "INSERT OR IGNORE INTO quota_days VALUES (?,?)",
                (
                    day,
                    math.ceil(quota["remaining"] * limits["provider_reserve_fraction"]),
                ),
            )
            floor = db.execute(
                "SELECT reserve_floor FROM quota_days WHERE day=?", (day,)
            ).fetchone()[0]
            used = db.execute("SELECT count(*) FROM calls WHERE day=?", (day,)).fetchone()[0]
            run_used = db.execute(
                "SELECT count(*) FROM calls WHERE run_id=?", (run["id"],)
            ).fetchone()[0]
            outstanding = db.execute(
                "SELECT count(*) FROM calls WHERE day=? "
                "AND status IN ('reserved','dispatched','unknown')",
                (day,),
            ).fetchone()[0]
            baseline_key = "quota_baseline:" + day
            baseline_row = db.execute(
                "SELECT document FROM meta WHERE key=?", (baseline_key,)
            ).fetchone()
            baseline = self.decode(baseline_row)
            if baseline is None:
                baseline = {"remaining": quota["remaining"], "local_used": used}
                db.execute("INSERT INTO meta VALUES (?,?)", (baseline_key, canonical(baseline)))
            # The account endpoint may lag. Never let stale unchanged metadata
            # replenish completed local dispatches within the same UTC window.
            safe_remaining = min(
                quota["remaining"] - outstanding,
                baseline["remaining"] - (used - baseline["local_used"]),
            )
            if (
                used + 1 + keep > limits["daily_calls"]
                or run_used + 1 + keep > limits["run_calls"]
                or safe_remaining - 1 - keep < floor
            ):
                raise BudgetExhausted("Local or provider request allowance reserved/exhausted")
            recent = db.execute(
                "SELECT created FROM calls WHERE created>? ORDER BY created",
                (stamp - 60,),
            ).fetchall()
            if len(recent) >= limits["rpm"]:
                raise RateWait(max(0.1, recent[0][0] + 60 - stamp))
            active = db.execute(
                "SELECT count(*) FROM calls WHERE status IN ('reserved','dispatched','unknown') "
                "AND created>?",
                (stamp - limits["timeout_seconds"] * 2,),
            ).fetchone()[0]
            if active >= limits["concurrency"]:
                raise RateWait(5)
            call = {
                "schema_version": 1,
                "id": uuid.uuid4().hex,
                "run_id": run["id"],
                "job_id": job["id"],
                "repository": run["repository"],
                "category": job["category"],
                "role": job.get("role", "discovery"),
                "model_requested": model,
                "model_resolved": None,
                "provider": None,
                "created_at": datetime.fromtimestamp(stamp, UTC).isoformat(),
                "status": "reserved",
                "receipt": None,
                "usage": None,
                "cost_usd": None,
                "prompt_digest": job.get("prompt_digest"),
                "parent_attempt": job.get("last_call_id"),
                "attempt_kind": "initial" if not job.get("attempts") else "retry_or_repair",
            }
            db.execute(
                "INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    call["id"],
                    run["id"],
                    job["id"],
                    run["repository"],
                    job["category"],
                    day,
                    stamp,
                    model,
                    "reserved",
                    canonical(call),
                ),
            )
            return call

    def save_call(self, call):
        with self.transaction() as db:
            db.execute(
                "UPDATE calls SET status=?,document=? WHERE id=?",
                (call["status"], canonical(call), call["id"]),
            )

    def calls(self, run_id=None):
        with self.connection() as db:
            sql, args = "SELECT * FROM calls", []
            if run_id:
                sql += " WHERE run_id=?"
                args.append(run_id)
            return [self.decode(r) for r in db.execute(sql + " ORDER BY created", args)]

    def recover(self):
        with self.transaction() as db:
            rows = db.execute(
                "SELECT * FROM calls WHERE status IN ('reserved','dispatched')"
            ).fetchall()
            for row in rows:
                call = self.decode(row)
                call.update(status="unknown", error="worker_interrupted", completed_at=now())
                db.execute(
                    "UPDATE calls SET status='unknown',document=? WHERE id=?",
                    (canonical(call), call["id"]),
                )
            for row in db.execute("SELECT * FROM runs").fetchall():
                run = self.decode(row)
                if (
                    run.get("storage_status") == "exported"
                    or run["status"] == "cancelled"
                    and run.get("storage_status") == "pending"
                ) and run["status"] in ("completed", "incomplete", "failed", "cancelled"):
                    run["execution_status"] = run["status"]
                    run["status"] = "storage_sync_failed"
                    db.execute(
                        "UPDATE runs SET status=?,document=? WHERE id=?",
                        (run["status"], canonical(run), run["id"]),
                    )

    def accounting(self):
        with self.connection() as db:
            rows = db.execute(
                "SELECT day,status,count(*) AS n FROM calls GROUP BY day,status"
            ).fetchall()
            quota = self.decode(
                db.execute(
                    "SELECT document FROM quota_observations ORDER BY id DESC LIMIT 1"
                ).fetchone()
            )
        counts = [dict(r) for r in rows]
        today = datetime.fromtimestamp(self.clock(), UTC).date().isoformat()
        used = sum(r["n"] for r in counts if r["day"] == today)
        return {
            "utc_day": today,
            "counts": counts,
            "local_daily_limit": self.limits.get("daily_calls"),
            "local_remaining": max(0, self.limits["daily_calls"] - used) if self.limits else None,
            "provider_last_observation": quota,
            "scope": "owned HTTP dispatches; provider-internal attempts unobservable",
            "scheduled_controller_calls": 0,
            "interactive_controller_calls": None,
            "controller_note": "Script-only schedule; interactive Samson turns are external usage",
        }

    def findings(self, repository=None):
        with self.connection() as db:
            sql, args = "SELECT * FROM findings", []
            if repository:
                sql += " WHERE repository=?"
                args.append(repository)
            return [self.decode(r) for r in db.execute(sql + " ORDER BY id", args)]

    def backup(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connection() as db, contextlib.closing(sqlite3.connect(destination)) as target:
            db.backup(target)
        destination.chmod(0o600)
        return str(destination)
