"""Owned process and filesystem boundaries. Target code is never executed."""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import diagnostics


class ReviewError(Exception):
    """A bounded error safe to surface to an agent."""


def now():
    return datetime.now(UTC).isoformat()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value):
    if not isinstance(value, bytes):
        value = (value if isinstance(value, str) else canonical(value)).encode()
    return hashlib.sha256(value).hexdigest()


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (ValueError, OSError) as exc:
        raise ReviewError(f"Cannot read valid JSON: {Path(path).name}") from exc


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def atomic_text(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextlib.contextmanager
def lock(path, blocking=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise ReviewError("A review worker is already active") from exc
        yield


def command(args, *, cwd=None, timeout=90, binary=False):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
    # Never inherit arbitrary Git redirection into source reads or results writes.
    for name in [n for n in env if n.startswith("GIT_") and n != "GIT_TERMINAL_PROMPT"]:
        env.pop(name)
    try:
        out = diagnostics.run(
            args, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        reference = getattr(exc, "diagnostic_id", None)
        suffix = f"; diagnostic={reference}" if reference else ""
        raise ReviewError(f"{Path(args[0]).name} unavailable or timed out" + suffix) from exc
    if out.returncode:
        # Do not echo command output, credentials, URLs, or target-controlled text.
        reference = getattr(out, "diagnostic_id", None)
        suffix = f"; diagnostic={reference}" if reference else ""
        raise ReviewError(f"{Path(args[0]).name} failed (exit {out.returncode})" + suffix)
    if len(out.stdout) > 20_000_000:
        raise ReviewError("Process output exceeded collection bound")
    return out.stdout if binary else out.stdout.decode("utf-8", errors="replace").strip()


def git(path, *args, **kwargs):
    return command(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(path),
            *args,
        ],
        **kwargs,
    )


def github(repo, suffix="", **kwargs):
    validate_repo(repo)
    return json.loads(command(["gh", "api", f"repos/{repo}{suffix}"], **kwargs))


def validate_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo:
        raise ReviewError("Invalid GitHub repository identity")


def safe_relative(path):
    p = Path(path)
    if not path or p.is_absolute() or any(x in (".", "..") for x in path.split("/")):
        raise ReviewError("Invalid relative path")
    return p


SECRET = re.compile(
    r"sk-(?:or-v1-|proj-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"
    r"|\bAKIA[0-9A-Z]{16}\b"
)


def contains_secret(text):
    return bool(SECRET.search(text))
