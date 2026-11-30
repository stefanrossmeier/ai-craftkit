"""Private instance configuration; no deployment paths in published profiles."""

import re
from pathlib import Path
from urllib.parse import urlparse

from .util import ReviewError, digest, read_json, safe_relative, validate_repo

CATEGORIES = (
    "correctness",
    "reliability",
    "security",
    "quality_debt",
    "tests",
    "architecture_spec",
    "dependencies_operations",
    "llm_integration",
    "ci_health",
)

DEFAULT_LIMITS = {
    "daily_calls": 150,
    "run_calls": 150,
    "rpm": 10,
    "concurrency": 2,
    "bundles_per_category": 2,
    "candidates_per_bundle": 2,
    "verification_batch": 4,
    "input_chars": 64000,
    "output_tokens": 6000,
    "verifier_reasoning_tokens": 1500,
    "discovery_reasoning_tokens": 1500,
    "timeout_seconds": 180,
    "active_seconds": 10800,
    "max_attempts": 2,
    "provider_reserve_fraction": 0.2,
    "max_files": 1500,
    "max_source_bytes": 5_000_000,
    "max_file_bytes": 120_000,
    "ci_history_days": 14,
    "ci_max_pages": 3,
    "ci_stale_hours": 2,
}


class Config:
    def __init__(self, data):
        self.data = data
        allowed = {
            "schema_version",
            "state_dir",
            "storage",
            "repositories",
            "limits",
            "models",
            "transport",
            "timezone",
            "worker_service",
            "backup_recipient_file",
            "pilot_repository",
        }
        if set(data) - allowed:
            raise ReviewError("Unknown instance configuration fields")
        if data.get("schema_version") != 1:
            raise ReviewError("Unsupported configuration schema_version")
        self.state = Path(data["state_dir"]).expanduser().resolve()
        self.storage = data["storage"]
        self.results = Path(self.storage["directory"]).expanduser().resolve()
        if self.storage.get("kind") not in ("filesystem", "git"):
            raise ReviewError("Only filesystem and private Git result storage are supported")
        if self.storage.get("kind") == "git":
            validate_repo(self.storage["repository"])
            if not self.storage.get("author_name") or not self.storage.get("author_email"):
                raise ReviewError("Explicit result-commit author configuration required")
        self.prefix = safe_relative(self.storage.get("prefix", "reviews"))
        if self.state == self.results or self.state.is_relative_to(self.results):
            raise ReviewError("Operational state must be outside the results checkout")
        self.repos = data["repositories"]
        if not self.repos:
            raise ReviewError("At least one repository must be configured")
        for name, repo in self.repos.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise ReviewError("Invalid repository profile name")
            validate_repo(repo["repository"])
            if set(repo) - {"repository", "ref", "enabled"}:
                raise ReviewError("Unknown repository profile fields")
            if type(repo.get("enabled", False)) is not bool:
                raise ReviewError("Repository enabled flag must be boolean")
            ref = repo.get("ref", "main")
            if ref.startswith("-") or not re.fullmatch(r"[A-Za-z0-9_./-]+", ref) or ".." in ref:
                raise ReviewError("Invalid source ref")
        self.limits = {**DEFAULT_LIMITS, **data.get("limits", {})}
        if set(self.limits) - set(DEFAULT_LIMITS):
            raise ReviewError("Unknown limit configuration")
        for key, val in self.limits.items():
            if (
                isinstance(val, bool)
                or not isinstance(val, (int, float))
                or val < 0
                or val == 0
                and key not in ("verifier_reasoning_tokens", "discovery_reasoning_tokens")
            ):
                raise ReviewError(f"Invalid limit: {key}")
            if key != "provider_reserve_fraction" and not isinstance(val, int):
                raise ReviewError(f"Limit must be an integer: {key}")
        if self.limits["rpm"] > 20 or self.limits["verification_batch"] > 6:
            raise ReviewError("Rate/batch size exceeds supported free-tier bounds")
        if self.limits["max_attempts"] > 2 or self.limits["concurrency"] > 2:
            raise ReviewError(
                "Initial runtime supports at most two attempts and two in-flight calls"
            )
        if not 0 < self.limits["provider_reserve_fraction"] < 1:
            raise ReviewError("Provider reserve fraction must be between zero and one")
        self.models = data["models"]
        for role in ("discovery", "verifier_a", "verifier_b"):
            if role not in self.models or not self.models[role].endswith(":free"):
                raise ReviewError("Every role must select an explicit free model")
        self.transport = data["transport"]
        if self.transport.get("kind") != "openrouter":
            raise ReviewError("This release supports direct OpenRouter transport only")
        if (
            self.transport.get("base_url", "https://openrouter.ai/api/v1")
            != "https://openrouter.ai/api/v1"
        ):
            raise ReviewError("OpenRouter transport destination is fixed")
        source = self.transport.get("credential", {})
        if source.get("kind") not in ("file", "env_file", "environment"):
            raise ReviewError("Credential must be a file or environment reference")
        # Configuration may reference secrets, but must never contain inline values.
        if set(source) - {"kind", "path", "variable"}:
            raise ReviewError("Unknown credential fields; inline credentials are forbidden")
        if any(urlparse(str(v)).username for v in [self.transport.get("base_url", "")]):
            raise ReviewError("Credentials in URLs are forbidden")
        self.fingerprint = digest(data)

    @classmethod
    def load(cls, path):
        return cls(read_json(path))

    def public_receipt(self):
        return {
            "digest": self.fingerprint,
            "models": self.models,
            "limits": self.limits,
            "repositories": {
                k: {"repository": r["repository"], "ref": r.get("ref", "main")}
                for k, r in self.repos.items()
            },
            "transport": "openrouter",
            "credential": "external reference; omitted",
        }
