"""Read pinned Git blobs, never checkout or execute target-controlled code."""

import fnmatch
import hashlib
import json
import re
from pathlib import Path

from .config import CATEGORIES
from .context import CODE_SUFFIXES, SourceIndex, runtime, subject_score
from .util import ReviewError, contains_secret, digest, git, github, now

EXCLUDED = (
    ".env",
    ".env.*",
    "*.key",
    "*.pem",
    "*.p12",
    "*.crt",
    "*credentials*",
    "*secrets*",
    "id_rsa*",
    "id_ed25519*",
    "*.sqlite*",
    "*.db",
    "*.zip",
    "*.age",
    "*.lock",
)
SUFFIXES = CODE_SUFFIXES | {".md", ".json", ".yaml", ".yml", ".toml", ".sh", ".ini", ".txt", ".cfg"}


def snapshot(config, name):
    profile = config.repos[name]
    repo = profile["repository"]
    if github(repo).get("private") is not False:
        raise ReviewError("Free-model review requires a verified public source repository")
    bare = config.state / "sources" / (repo.replace("/", "--") + ".git")
    if not bare.exists():
        bare.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        git(
            bare.parent,
            "clone",
            "--bare",
            "--no-local",
            f"https://github.com/{repo}.git",
            str(bare),
        )
    expected = f"https://github.com/{repo}.git"
    if git(bare, "remote", "get-url", "origin") != expected:
        raise ReviewError("Source cache remote changed")
    git(bare, "fetch", "--no-tags", "origin", profile.get("ref", "main"))
    sha = git(bare, "rev-parse", "FETCH_HEAD^{commit}")
    return snapshot_local(bare, sha, repo, config.limits)


def snapshot_local(path, sha, repo, limits):
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ReviewError("Full immutable Git SHA required")
    entries = git(path, "ls-tree", "-rz", sha, binary=True).split(b"\0")
    result = {
        "schema_version": 1,
        "repository": repo,
        "sha": sha,
        "collected_at": now(),
        "files": {},
        "omitted": [],
        "manifest": {},
    }
    size = 0
    for entry in entries:
        if not entry:
            continue
        header, rawpath = entry.split(b"\t", 1)
        mode, kind, blob = header.decode().split()
        name = rawpath.decode("utf-8", errors="replace")
        result["manifest"][name] = {"mode": mode, "kind": kind, "blob_sha": blob}
        reason = None
        if any(ord(c) < 32 for c in name) or ".." in Path(name).parts:
            reason = "unsafe_path"
        elif mode not in ("100644", "100755") or kind != "blob":
            reason = "symlink_or_nonregular"
        elif any(fnmatch.fnmatch(Path(name).name.lower(), p) for p in EXCLUDED):
            reason = "sensitive_or_generated_filename"
        elif any(p in Path(name).parts for p in ("node_modules", "vendor", ".venv", "data")):
            reason = "excluded_directory"
        elif Path(name).suffix.lower() not in SUFFIXES and Path(name).name not in (
            "Dockerfile",
            "Makefile",
        ):
            reason = "unsupported_format"
        elif len(result["files"]) >= limits["max_files"]:
            reason = "file_count_bound"
        if reason:
            result["omitted"].append({"path": name, "reason": reason})
            continue
        blob_size = int(git(path, "cat-file", "-s", blob))
        if blob_size > limits["max_file_bytes"] or size + blob_size > limits["max_source_bytes"]:
            result["omitted"].append({"path": name, "reason": "byte_bound"})
            continue
        content = git(path, "cat-file", "blob", blob, binary=True)
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text or contains_secret(text):
            result["omitted"].append({"path": name, "reason": "binary_or_credential_signature"})
            continue
        size += blob_size
        result["files"][name] = {
            "content": text,
            "content_sha256": digest(content),
            "blob_sha": blob,
        }
    result["manifest_digest"] = digest(result["manifest"])
    return result


def verify_snapshot(snapshot):
    if digest(snapshot["manifest"]) != snapshot["manifest_digest"]:
        raise ReviewError("Source manifest integrity check failed")
    for path, record in snapshot["files"].items():
        content = record["content"].encode()
        blob = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        if (
            digest(content) != record["content_sha256"]
            or blob != record["blob_sha"]
            or snapshot["manifest"].get(path, {}).get("blob_sha") != blob
        ):
            raise ReviewError("Pinned source content integrity check failed")


def chunks(source):
    result = []
    for path, record in source["files"].items():
        lines = record["content"].splitlines()
        for start in range(0, len(lines), 180):
            part = lines[start : start + 200]
            result.append(
                {
                    "path": path,
                    "start_line": start + 1,
                    "end_line": start + len(part),
                    "text": "\n".join(part),
                    "blob_sha": record["blob_sha"],
                }
            )
    return result


def build_bundles(source, limits, history=None, preferred=None, index=None):
    """Review product subjects first; attach actual callers/contracts/tests as context."""
    history = history or {}
    preferred = set(preferred or [])
    index = index or SourceIndex(source)
    bundles = []
    context_max = int(limits["input_chars"]) * 58 // 100
    if context_max < 10000:
        raise ReviewError("Context limit too small for grounded review")
    for category in CATEGORIES:
        eligible = {p: subject_score(p, category) for p in source["files"]}
        eligible = {
            p: score for p, score in eligible.items() if score is not None or p in preferred
        }
        if not eligible:
            eligible = {p: 0 for p in source["files"] if runtime(p)}
        units = [u for path in eligible for u in index.units(path)]

        def rank(unit, category=category, eligible=eligible):
            path = unit["path"]
            key = category + ":" + digest([path, unit["start_line"], unit["blob_sha"]])
            return (
                0 if path in preferred else 1,
                -(eligible[path] or 0),
                history.get(key, 0),
                path,
                unit["start_line"],
            )

        ordered = sorted(units, key=rank)
        selected = set()
        for bundle_index in range(int(limits["bundles_per_category"])):
            primary, used = [], 0
            for unit in ordered:
                key = (unit["path"], unit["start_line"])
                if key in selected or used + len(unit["text"]) > context_max * (
                    0.75 if not primary else 0.45
                ):
                    continue
                primary.append(unit)
                selected.add(key)
                used += len(unit["text"]) + 150
                if len({e["path"] for e in primary}) >= 2 or used > context_max * 0.35:
                    break
            if not primary:
                break
            excerpts, gaps = index.expand(primary, context_max, category=category)
            bundle = {
                "category": category,
                "index": bundle_index,
                "excerpts": excerpts,
                "subject_paths": sorted({e["path"] for e in primary}),
                "test_subject_paths": sorted(
                    index.direct_tests(e["path"] for e in primary) & {e["path"] for e in excerpts}
                )
                if category == "tests"
                else [],
                "inventory": index.inventory({e["path"] for e in primary}),
                "context_gaps": gaps,
                "quality_protocol": 2,
            }
            bundle["digest"] = digest(bundle)
            bundles.append(bundle)
    return bundles


def evidence(location, source, excerpts):
    path = location["path"]
    if path not in source["files"]:
        raise ReviewError("Finding cites unavailable source")
    start, end = location["start_line"], location["end_line"]
    if start < 1 or end < start or end - start > 1000:
        raise ReviewError("Finding source range invalid")
    covered = start
    for excerpt in sorted(
        (e for e in excerpts if e["path"] == path), key=lambda e: e["start_line"]
    ):
        if excerpt["start_line"] > covered:
            break
        covered = max(covered, excerpt["end_line"] + 1)
    if covered <= end:
        raise ReviewError("Finding cites evidence outside supplied context")
    text = "\n".join(source["files"][path]["content"].splitlines()[start - 1 : end])
    # The model locates evidence. Owned code extracts the actual quotation from
    # pinned blobs; do not depend on a model preserving Python string delimiters.
    quote = location.get("quote", text)
    if not quote.strip() or quote not in text or len(quote) > 16000:
        raise ReviewError("Finding source quotation does not match pinned evidence")
    symbol = location.get("symbol", "")
    terminal = symbol.rsplit(".", 1)[-1]
    symbol_match = (
        "exact"
        if symbol and symbol in source["files"][path]["content"]
        else "terminal_only"
        if symbol and terminal in source["files"][path]["content"]
        else "unverified"
    )
    declared_symbol = symbol
    if symbol_match == "unverified":
        symbol = ""
    return {
        "id": digest([source["sha"], path, start, end, quote])[:24],
        "kind": "source",
        "label": "verified",
        "claim": "Quoted source exists; defect is separately adjudicated",
        "repository": source["repository"],
        "inspected_sha": source["sha"],
        "path": path,
        "start_line": start,
        "end_line": end,
        "quote": quote,
        "symbol": symbol,
        "symbol_match": symbol_match,
        "declared_symbol": declared_symbol,
        "blob_sha": source["files"][path]["blob_sha"],
        "content_sha256": source["files"][path]["content_sha256"],
        "collected_at": source["collected_at"],
        "url": f"https://github.com/{source['repository']}/blob/{source['sha']}/{path}#L{start}-L{end}",
    }


def bundle_text(bundle):
    return json.dumps(bundle, ensure_ascii=False)
