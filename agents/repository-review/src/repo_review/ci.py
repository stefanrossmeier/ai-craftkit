"""Read-only bounded GitHub CI evidence; unavailable evidence never implies green."""

from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from .util import ReviewError, canonical, command, contains_secret, digest, github, now


def collect(repo, sha, limits, ref="main"):
    result = {
        "repository": repo,
        "inspected_sha": sha,
        "collected_at": now(),
        "errors": [],
        "truncated": [],
        "evidence": {},
    }
    since = (datetime.now(UTC) - timedelta(days=limits["ci_history_days"])).date().isoformat()
    endpoints = {
        "workflows": ("/actions/workflows", "workflows"),
        "runs": (f"/actions/runs?created=>={since}", "workflow_runs"),
        "checks": (f"/commits/{sha}/check-runs", "check_runs"),
        "statuses": (f"/commits/{sha}/statuses", None),
        "rules": (f"/rules/branches/{quote(ref, safe='')}", None),
    }
    for kind, (endpoint, key) in endpoints.items():
        rows = []
        try:
            for page in range(1, int(limits["ci_max_pages"]) + 1):
                suffix = endpoint + ("&" if "?" in endpoint else "?") + f"per_page=30&page={page}"
                data = github(repo, suffix)
                batch = data[key] if key else data
                if not isinstance(batch, list):
                    raise ReviewError("Unexpected CI API response")
                rows.extend(batch)
                if len(batch) < 30:
                    break
            else:
                result["truncated"].append(kind)
            result["evidence"][kind] = rows
        except ReviewError:
            result["errors"].append({"kind": kind, "status": "unavailable"})
    # Fetch limited job/step details for failed or current-head runs, not just badges.
    jobs, logs = [], []
    relevant = [
        r
        for r in result["evidence"].get("runs", [])
        if r.get("head_sha") == sha or r.get("conclusion") in ("failure", "timed_out")
    ]
    for run in relevant[:6]:
        try:
            data = github(repo, f"/actions/runs/{run['id']}/jobs?per_page=100&filter=latest")
            jobs.extend(data["jobs"])
            if data.get("total_count", 0) > len(data["jobs"]):
                result["truncated"].append(f"jobs:{run['id']}")
            if run.get("conclusion") in ("failure", "timed_out"):
                try:
                    text = command(
                        ["gh", "run", "view", str(run["id"]), "--repo", repo, "--log-failed"],
                        timeout=45,
                    )
                    if not contains_secret(text):
                        logs.append(
                            {
                                "run_id": run["id"],
                                "head_sha": run.get("head_sha"),
                                "run_attempt": run.get("run_attempt"),
                                "text": text[:16000],
                                "complete": len(text) <= 16000,
                                "full_sha256": digest(text),
                            }
                        )
                    else:
                        result["errors"].append({"kind": "logs", "status": "credential_signature"})
                except ReviewError:
                    result["errors"].append({"kind": "logs", "status": "unavailable"})
        except ReviewError:
            result["errors"].append({"kind": "jobs", "status": "unavailable"})
    if len(relevant) > 6:
        result["truncated"].append("job_detail_runs")
    result["evidence"]["jobs"] = jobs
    result["evidence"]["failed_log_excerpts"] = logs
    # Do not forward arbitrary API fields (user profile data, etc.) to inference.
    fields = {
        "workflows": ("id", "name", "path", "state"),
        "runs": (
            "id",
            "name",
            "head_sha",
            "status",
            "conclusion",
            "event",
            "run_attempt",
            "created_at",
            "updated_at",
            "html_url",
            "path",
        ),
        "checks": (
            "id",
            "name",
            "head_sha",
            "status",
            "conclusion",
            "started_at",
            "completed_at",
            "html_url",
        ),
        "statuses": ("id", "state", "context", "description", "target_url", "created_at"),
        "jobs": (
            "id",
            "run_id",
            "name",
            "head_sha",
            "status",
            "conclusion",
            "started_at",
            "completed_at",
            "html_url",
            "steps",
            "run_attempt",
        ),
    }
    for kind, keys in fields.items():
        result["evidence"][kind] = [
            {k: row.get(k) for k in keys} for row in result["evidence"].get(kind, [])
        ]
    result["observations"] = assess(result, limits)
    result["digest"] = digest(result)
    return result


def model_context(ci, max_chars=12000, *, required_ids=()):
    protected = set(required_ids)
    value = {
        "inspected_sha": ci["inspected_sha"],
        "collected_at": ci["collected_at"],
        "errors": ci["errors"],
        "truncated": ci["truncated"],
        "evidence": {
            k: [dict(row) for i, row in enumerate(v) if i < 8 or reference_id(k, row) in protected]
            for k, v in ci["evidence"].items()
        },
        "observations": ci.get("observations", [])[:20],
    }
    value["truncated"] = list(value["truncated"])
    for kind, rows in ci["evidence"].items():
        if len(value["evidence"][kind]) < len(rows) and kind not in value["truncated"]:
            value["truncated"].append(kind)
    # Keep cited records even when their full data exceeds the nominal CI slice;
    # complete serialized verifier prompts are budgeted separately by the engine.
    while len(canonical(value)) > max_chars:
        removable = [
            (len(canonical(row)), kind, i)
            for kind, rows in value["evidence"].items()
            for i, row in enumerate(rows)
            if reference_id(kind, row) not in protected
        ]
        if not removable:
            break
        _, kind, index = max(removable)
        value["evidence"][kind].pop(index)
        if kind not in value["truncated"]:
            value["truncated"].append(kind)
    for kind, rows in value["evidence"].items():
        for row in rows:
            reference = reference_id(kind, row)
            if reference:
                row["reference_id"] = reference
    return value


def reference_id(kind, row):
    prefix = {
        "runs": "run",
        "jobs": "job",
        "checks": "check",
        "statuses": "status",
        "workflows": "workflow",
        "failed_log_excerpts": "log",
    }.get(kind)
    identity = row.get("run_id") if prefix == "log" else row.get("id")
    return f"{prefix}:{identity}" if prefix and identity is not None else None


def references(ci):
    return {
        reference_id(kind, row): (kind, row)
        for kind, rows in ci.get("evidence", {}).items()
        for row in rows
        if reference_id(kind, row)
    }


def verify_capture(ci):
    if digest({k: v for k, v in ci.items() if k != "digest"}) != ci.get("digest"):
        raise ReviewError("Pinned CI evidence no longer matches its digest")


def assess(ci, limits):
    """Deterministic facts, not inferred vulnerabilities or automatic CI edits."""
    observations = []
    stamp = datetime.fromisoformat(ci["collected_at"])
    for kind in ("runs", "checks"):
        for row in ci["evidence"].get(kind, []):
            current = row.get("head_sha") == ci["inspected_sha"]
            if row.get("conclusion") in ("failure", "timed_out", "action_required"):
                observations.append(
                    {
                        "kind": "failed_check",
                        "current_sha": current,
                        "source": kind,
                        "id": row.get("id"),
                        "head_sha": row.get("head_sha"),
                        "name": row.get("name"),
                        "conclusion": row["conclusion"],
                        "url": row.get("html_url"),
                    }
                )
            started = row.get("started_at") or row.get("created_at")
            if row.get("status") in ("queued", "in_progress", "waiting", "pending") and started:
                try:
                    hours = (
                        stamp - datetime.fromisoformat(started.replace("Z", "+00:00"))
                    ).total_seconds() / 3600
                except (ValueError, TypeError):
                    continue
                if hours > limits["ci_stale_hours"]:
                    observations.append(
                        {
                            "kind": "stale_unfinished_check",
                            "current_sha": current,
                            "source": kind,
                            "id": row.get("id"),
                            "age_hours": hours,
                            "status": row["status"],
                            "url": row.get("html_url"),
                        }
                    )
    for row in ci["evidence"].get("workflows", []):
        if row.get("state") != "active":
            observations.append(
                {
                    "kind": "inactive_workflow",
                    "id": row.get("id"),
                    "path": row.get("path"),
                    "state": row.get("state"),
                }
            )
    unavailable = {r["kind"] for r in ci["errors"]} | set(ci["truncated"])
    if not {"rules", "checks", "statuses"} & unavailable:
        observed = {r.get("name") for r in ci["evidence"].get("checks", [])}
        observed |= {r.get("context") for r in ci["evidence"].get("statuses", [])}
        for rule in ci["evidence"].get("rules", []):
            if rule.get("type") == "required_status_checks":
                for required in rule.get("parameters", {}).get("required_status_checks", []):
                    context = required.get("context")
                    if context and context not in observed:
                        observations.append(
                            {
                                "kind": "required_check_not_observed",
                                "name": context,
                                "inspected_sha": ci["inspected_sha"],
                                "note": "Check event applicability; absence is not a failed result",
                            }
                        )
    return observations
