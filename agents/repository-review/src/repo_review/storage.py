"""Private result export and Git synchronization, independent of inference."""

import json

from .contracts import schema, validate
from .util import ReviewError, atomic_json, canonical, command, git, github, read_json


class Results:
    def __init__(self, config, state):
        self.config, self.state = config, state
        self.path = config.results
        self.root = self.path / config.prefix

    def private(self):
        if self.config.storage["kind"] == "git":
            repo = self.config.storage["repository"]
            if github(repo).get("private") is not True:
                raise ReviewError("Result destination is not verified private; publication refused")
            if self.path.exists():
                remote = git(self.path, "remote", "get-url", "origin")
                allowed = {
                    f"https://github.com/{repo}.git",
                    f"git@github.com:{repo}.git",
                    f"https://github.com/{repo}",
                    f"git@github.com:{repo}",
                }
                if remote not in allowed:
                    raise ReviewError(
                        "Result checkout remote differs from configured private repository"
                    )

    def prepare(self):
        self.private()
        if self.config.storage["kind"] == "git":
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                command(
                    [
                        "gh",
                        "repo",
                        "clone",
                        self.config.storage["repository"],
                        str(self.path),
                        "--",
                        "--branch",
                        self.config.storage.get("branch", "main"),
                    ]
                )
                self.private()
            if git(self.path, "branch", "--show-current") != self.config.storage.get(
                "branch", "main"
            ):
                raise ReviewError("Result checkout is on an unexpected branch")
            # Pending owned changes are published by sync(), not overwritten by pull.
            if not git(self.path, "status", "--porcelain"):
                git(
                    self.path,
                    "pull",
                    "--ff-only",
                    "origin",
                    self.config.storage.get("branch", "main"),
                )
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.import_findings()

    def import_findings(self):
        for path in self.root.glob("repositories/*/findings/RR-*.json"):
            if path.is_symlink():
                raise ReviewError("Symlink in finding storage")
            finding = validate(read_json(path), schema("finding"))
            if path.stem != finding["finding_id"]:
                raise ReviewError("Finding filename/identity mismatch")
            with self.state.transaction() as db:
                row = db.execute(
                    "SELECT * FROM findings WHERE id=?", (finding["finding_id"],)
                ).fetchone()
                existing = self.state.decode(row)
                if existing and existing["repository"] != finding["repository"]:
                    raise ReviewError("Finding repository identity changed")
                if not existing or finding["issue"]["updated_at"] > existing["issue"]["updated_at"]:
                    db.execute(
                        "INSERT INTO findings VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET "
                        "document=excluded.document",
                        (finding["finding_id"], finding["repository"], canonical(finding)),
                    )

    def export(self, run=None):
        self.private()
        names = {v["repository"]: k for k, v in self.config.repos.items()}
        for finding in self.state.findings():
            validate(finding, schema("finding"))
            name = names.get(finding["repository"])
            if not name:
                continue
            atomic_json(
                self.root / "repositories" / name / "findings" / (finding["finding_id"] + ".json"),
                finding,
            )
        atomic_json(self.root / "accounting" / "summary.json", self.state.accounting())
        calls_by_day = {}
        for call in self.state.calls():
            day = call["created_at"][:10]
            calls_by_day.setdefault(day, []).append(call)
        for day, calls in calls_by_day.items():
            atomic_json(self.root / "accounting" / "daily" / (day + ".json"), calls)
        if run:
            folder = self.root / "repositories" / run["profile"]
            run_root = folder / "runs" / run["id"]
            validate(run, schema("run"))
            validate(run.get("coverage", {}), schema("coverage"))
            for call in self.state.calls(run["id"]):
                validate(call, schema("call"))
            atomic_json(run_root / "report.json", run)
            atomic_json(run_root / "calls.json", self.state.calls(run["id"]))
            atomic_json(run_root / "jobs.json", self.state.jobs(run["id"]))
            with self.state.connection() as db:
                events = [
                    self.state.decode(row)
                    for row in db.execute(
                        "SELECT document FROM events WHERE run_id=? ORDER BY id", (run["id"],)
                    )
                ]
            atomic_json(folder / "observations" / (run["id"] + ".json"), events)
            for event in events:
                validate(event, schema("observation"))
            atomic_json(
                folder / "coverage" / "latest.json",
                self.state.meta("coverage:" + run["repository"]) or {},
            )
            summary = [
                f"# Review {run['id']}",
                "",
                f"Repository: {run['repository']}",
                f"Inspected commit: `{run.get('source_sha', 'unresolved')}`",
                f"Status: {run['status']}; result synchronization: {run['storage_status']}",
                f"Inference attempts: {len(self.state.calls(run['id']))}",
                "",
                "Source analysis only. No target code, tests, or live reproduction executed.",
                "",
                "## Findings",
                "",
            ]
            for event in events:
                summary.append(
                    f"- [{event['finding_id']}](../../findings/{event['finding_id']}.json): "
                    f"{event['change']}; "
                    f"{event['validation_status']} — {event['candidate']['title']}"
                )
            if not events:
                summary.append(
                    "No registered candidates; assess coverage and errors before interpreting this."
                )
            summary.extend(
                [
                    "",
                    "## Coverage",
                    "",
                    "```json",
                    json.dumps(run.get("coverage", {}), indent=2),
                    "```",
                    "",
                    "## Limitations and errors",
                    "",
                    "```json",
                    json.dumps(run.get("errors", []), indent=2),
                    "```",
                    "",
                ]
            )
            run_root.mkdir(parents=True, exist_ok=True, mode=0o700)
            (run_root / "report.md").write_text("\n".join(summary))
            atomic_json(
                folder / "latest.json",
                {"run_id": run["id"], "status": run["status"], "source_sha": run.get("source_sha")},
            )

    def evidence(self, run, source, ci):
        path = self.root / "repositories" / run["profile"] / "runs" / run["id"] / "evidence"
        atomic_json(path / "source.json", source)
        atomic_json(path / "ci.json", ci)

    def load_evidence(self, run):
        path = self.root / "repositories" / run["profile"] / "runs" / run["id"] / "evidence"
        return read_json(path / "source.json"), read_json(path / "ci.json")

    def sync(self):
        if self.config.storage["kind"] == "filesystem":
            return {"kind": "filesystem", "status": "persisted"}
        self.private()
        staged = git(self.path, "diff", "--cached", "--name-only").splitlines()
        prefix = self.config.prefix.as_posix() + "/"
        if any(not p.startswith(prefix) for p in staged):
            raise ReviewError("Unrelated staged changes in result checkout")
        git(self.path, "add", "--", self.config.prefix.as_posix())
        if git(self.path, "diff", "--cached", "--name-only"):
            settings = self.config.storage
            git(
                self.path,
                "-c",
                "user.name=" + settings["author_name"],
                "-c",
                "user.email=" + settings["author_email"],
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-m",
                "review: persist findings, provenance and call receipts",
            )
        branch = self.config.storage.get("branch", "main")
        git(self.path, "fetch", "origin", branch)
        # Rebase only our private result commits; preserve conflicts for the operator.
        git(self.path, "rebase", "origin/" + branch)
        self.private()
        git(self.path, "push", "origin", "HEAD:" + branch)
        return {"kind": "git", "status": "pushed", "commit": git(self.path, "rev-parse", "HEAD")}
