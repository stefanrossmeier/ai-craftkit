"""Private bounded incident evidence. Never record argv, request headers or environment values."""

import contextvars
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

RAW_LIMIT = 65536
LOG_LIMIT = 1024 * 1024
KEEP_RUNS = 50
KEEP_INCIDENTS = 100
IDENTITY = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[a-f0-9]{12}$")
CURRENT = contextvars.ContextVar("private_diagnostics", default=None)


def now():
    return datetime.now(UTC).isoformat()


def identity():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12]


def write(path, data):
    fd, pending = tempfile.mkstemp(dir=path.parent, prefix=".diagnostic-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=True)
            stream.write("\n")
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def resources():
    result = {}
    for path in (str(Path.home()), "/dev/shm"):
        try:
            fs = os.statvfs(path)
            result[path] = {
                "available_bytes": fs.f_bavail * fs.f_frsize,
                "available_inodes": fs.f_favail,
            }
        except OSError:
            pass
    try:
        result["load_average"] = os.getloadavg()
        result["memory"] = {
            line.split(":")[0]: line.split(":")[1].strip()
            for line in Path("/proc/meminfo").read_text().splitlines()
            if line.split(":")[0] in ("MemAvailable", "SwapFree")
        }
    except OSError:
        pass
    try:
        group = next(
            line.split("::", 1)[1]
            for line in Path("/proc/self/cgroup").read_text().splitlines()
            if line.startswith("0::")
        )
        base = Path("/sys/fs/cgroup") / group.lstrip("/")
        result["cgroup_memory"] = {
            name: (base / name).read_text()[:1024].strip()
            for name in ("memory.current", "memory.max", "memory.events")
        }
    except (OSError, StopIteration):
        pass
    return result


def private_trace(exception):
    # Default subprocess exception strings contain argv. Source-code lines can
    # contain literal credentials too, so retain file/line/function frames only.
    parts, seen = [], set()
    current = exception
    while current is not None and id(current) not in seen and len(seen) < 8:
        seen.add(id(current))
        for frame in traceback.extract_tb(current.__traceback__):
            parts.append(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}\n')
        if isinstance(current, subprocess.CalledProcessError):
            detail = f"returncode={current.returncode}; argv omitted"
        elif isinstance(current, subprocess.TimeoutExpired):
            detail = f"timeout_seconds={current.timeout}; argv omitted"
        elif isinstance(current, OSError):
            detail = f"errno={current.errno}; filename={current.filename}"
        else:
            detail = str(current)
        parts.append(type(current).__name__ + ": " + detail + "\n")
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return "".join(parts)


class Recorder:
    def __init__(self, root, kind, correlation=None):
        if not re.fullmatch(r"[a-z_]{1,30}", kind):
            raise ValueError("Invalid diagnostic kind")
        self.root, self.kind, self.id = Path(root), kind, identity()
        self.stage, self.last_failure = "start", None
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        for name in ("runs", "incidents"):
            (self.root / name).mkdir(exist_ok=True, mode=0o700)
            (self.root / name).chmod(0o700)
        self.log = self.root / "runs" / (kind + "-" + self.id + ".jsonl")
        self.context = {
            "schema_version": 1,
            "kind": kind,
            "run_id": self.id,
            "correlation": correlation,
            "hostname": os.uname().nodename,
            "pid": os.getpid(),
            "uid": os.getuid(),
            "cwd": os.getcwd(),
            "python": sys.version,
            "python_executable": sys.executable,
            "kernel": os.uname().release,
            "executables": {
                name: shutil.which(name) for name in ("hermes", "gh", "git", "age", "python3")
            },
        }
        self.event("started", context=self.context, resources=resources())
        # Delete only this collector's recognized, completed evidence, never arbitrary state.
        logs = sorted(
            (self.root / "runs").glob(kind + "-*.jsonl"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        for old in logs[KEEP_RUNS:]:
            if IDENTITY.fullmatch(old.stem[len(kind) + 1 :]) and not old.is_symlink():
                old.unlink()
        self.prune_incidents()

    def prune_incidents(self):
        incidents = []
        for old in (self.root / "incidents").iterdir():
            if IDENTITY.fullmatch(old.name) and not old.is_symlink():
                try:
                    data = json.loads((old / "incident.json").read_text())
                    if data.get("schema_version") == 1 and data.get("incident_id") == old.name:
                        incidents.append(old)
                except (OSError, ValueError):
                    pass
        for old in sorted(incidents, key=lambda p: p.stat().st_mtime_ns, reverse=True)[
            KEEP_INCIDENTS:
        ]:
            shutil.rmtree(old)

    def event(self, event, **fields):
        if self.log.exists() and self.log.stat().st_size >= LOG_LIMIT:
            return
        with self.log.open("a", encoding="utf-8") as stream:
            self.log.chmod(0o600)
            stream.write(
                json.dumps(
                    {"at": now(), "event": event, "run_id": self.id, "stage": self.stage, **fields}
                )
                + "\n"
            )
        if event in ("started", "checkpoint", "finished"):
            write(
                self.root / ("active-" + self.kind + ".json"),
                {
                    "at": now(),
                    "kind": self.kind,
                    "run_id": self.id,
                    "pid": os.getpid(),
                    "stage": self.stage,
                    "event": event,
                    "status": fields.get("status"),
                },
            )

    def failure(self, label, *, stdout=None, stderr=None, exception=None, **fields):
        incident = identity()
        directory = self.root / "incidents" / incident
        directory.mkdir(mode=0o700)
        blobs = {"stdout": stdout, "stderr": stderr}
        if exception is not None:
            blobs["exception"] = private_trace(exception)
        retained = {}
        for name, value in blobs.items():
            if value is not None:
                value = value.encode(errors="replace") if isinstance(value, str) else value
                if isinstance(value, bytes):
                    path = directory / (name + ".log")
                    path.write_bytes(value[-RAW_LIMIT:])
                    path.chmod(0o600)
                    retained[name] = {
                        "file": path.name,
                        "bytes": len(value),
                        "tail_truncated": len(value) > RAW_LIMIT,
                    }
        status = fields.get("http_status")
        if status is None and isinstance(stderr, (str, bytes)):
            text = stderr.decode(errors="replace") if isinstance(stderr, bytes) else stderr
            match = re.search(r"\bHTTP[ /](?:[12](?:\.[01])?\s+)?([45][0-9]{2})\b", text)
            if match:
                status = int(match[1])
        data = {
            **self.context,
            "at": now(),
            "incident_id": incident,
            "stage": self.stage,
            "cause_incident_id": self.last_failure,
            "label": label,
            "http_status": status,
            "exception_type": type(exception).__name__ if exception else None,
            "errno": getattr(exception, "errno", None),
            "resources": resources(),
            "evidence": retained,
            **fields,
        }
        write(directory / "incident.json", data)
        # A small safe pointer is suitable for the backup monitor; raw evidence stays private.
        pointer = {
            k: data.get(k)
            for k in (
                "at",
                "run_id",
                "incident_id",
                "kind",
                "stage",
                "label",
                "http_status",
                "exception_type",
                "errno",
            )
        }
        write(self.root / "last-failure.json", pointer)
        self.last_failure = incident
        self.event("failure", incident_id=incident, label=label, http_status=status)
        self.prune_incidents()
        return incident


def safely(callback, default=None):
    try:
        return callback()
    except Exception:
        # Diagnostic failure must not change the original operation or expose its text.
        print(
            "Private diagnostics unavailable; original operation outcome preserved", file=sys.stderr
        )
        return default


@contextmanager
def session(root, kind, correlation=None):
    recorder = safely(lambda: Recorder(root, kind, correlation))
    token = CURRENT.set(recorder)
    started = time.monotonic()
    status = "success"
    try:
        yield recorder
    except BaseException as exc:
        status = "failed"
        failure("unhandled_exception", exception=exc)
        raise
    finally:
        if recorder:
            safely(
                lambda: recorder.event(
                    "finished", status=status, duration_seconds=time.monotonic() - started
                )
            )
        CURRENT.reset(token)


def checkpoint(stage, **fields):
    recorder = CURRENT.get()
    if recorder:
        recorder.stage = stage
        safely(lambda: recorder.event("checkpoint", **fields))


def failure(label, **fields):
    recorder = CURRENT.get()
    return safely(lambda: recorder.failure(label, **fields)) if recorder else None


def run(args, **kwargs):
    started = time.monotonic()
    recorder = CURRENT.get()
    program = Path(str(args[0])).name
    if recorder:
        safely(lambda: recorder.event("command_started", program=program))
    try:
        result = subprocess.run(args, **kwargs)
    except (OSError, subprocess.SubprocessError) as exc:
        reference = failure(
            "command",
            exception=exc,
            program=program,
            stdout=getattr(exc, "stdout", None),
            stderr=getattr(exc, "stderr", None),
            returncode=getattr(exc, "returncode", None),
            duration_seconds=time.monotonic() - started,
        )
        exc.diagnostic_id = reference
        raise
    if result.returncode:
        result.diagnostic_id = failure(
            "command",
            program=program,
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            duration_seconds=time.monotonic() - started,
        )
    if recorder:
        safely(
            lambda: recorder.event(
                "command_finished",
                program=program,
                returncode=result.returncode,
                duration_seconds=time.monotonic() - started,
            )
        )
    return result
