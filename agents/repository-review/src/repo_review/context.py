"""Deterministic product scope and static counterevidence retrieval; no source execution."""

import ast
import re
from collections import defaultdict
from pathlib import PurePosixPath

from .util import canonical

SCAFFOLD = (
    ".specify/",
    ".claude/",
    ".codex/",
    ".agents/",
    "vendor/",
    "node_modules/",
    ".github/conrad/",
    ".github/workflows/conrad-",
)
CODE_SUFFIXES = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".sql",
    ".svelte",
    ".vue",
}
MANIFEST_NAMES = {
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "requirements.txt",
    "Dockerfile",
    "Makefile",
    "uv.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
}


def scaffold(path):
    return path.startswith(SCAFFOLD)


def runtime(path):
    p = PurePosixPath(path)
    return (
        p.suffix in CODE_SUFFIXES
        and not scaffold(path)
        and not path.startswith(("tests/", "test/", "docs/", ".github/"))
        and not p.name.startswith("test_")
    )


def _subject_score(path, category):
    """None means out of primary scope; still available as supporting evidence."""
    if scaffold(path) or PurePosixPath(path).name == "__init__.py":
        return None
    lower = path.lower()
    code = runtime(path)
    workflow = path.startswith(".github/workflows/")
    manifest = PurePosixPath(path).name in MANIFEST_NAMES
    if category == "ci_health":
        return (
            100
            if workflow
            else 90
            if path.startswith("scripts/check")
            else 60
            if manifest
            else None
        )
    if category == "dependencies_operations":
        if manifest:
            return (
                140
                if PurePosixPath(path).name == "pyproject.toml"
                else 120
                if PurePosixPath(path).name in ("package.json", "Cargo.toml", "go.mod")
                else 40
                if "lock" in lower
                else 100
            )
        return (
            80
            if workflow
            or any(x in lower for x in ("docker", "deploy", "backup", "requirements"))
            and not lower.endswith(".md")
            else None
        )
    if category == "llm_integration":
        if not any(x in lower for x in ("llm", "prompt", "gateway", "ranking")):
            return None
        if code:
            return 170 if any(x in lower for x in ("/llm/", "/gateway", "/prompts/")) else 90
        return 70 if path.startswith(("assets/prompts/", "prompts/")) else None
    if category == "architecture_spec":
        return (
            100
            if code
            else 70
            if path.startswith("docs/")
            and any(x in lower for x in ("architecture", "boundaries", "contract", "api_surface"))
            else None
        )
    if category == "security":
        if code:
            return (
                100
                if any(x in lower for x in ("retrieval", "auth", "config", "api", "network"))
                else 70
            )
        return 60 if path.startswith("scripts/") and PurePosixPath(path).suffix == ".sh" else None
    if category == "reliability":
        return (
            (
                100
                if any(x in lower for x in ("deliver", "storage", "persist", "pipeline", "retry"))
                else 70
            )
            if code
            else None
        )
    if category in ("correctness", "tests", "quality_debt"):
        return (
            (100 if any(x in lower for x in ("processing", "retrieval", "pipeline")) else 70)
            if code
            else None
        )
    return None


def subject_score(path, category):
    if PurePosixPath(path).name in ("__init__.py", "errors.py", "exceptions.py", "constants.py"):
        return None
    score = _subject_score(path, category)
    if score is None:
        return None
    if path.startswith(("src/", "app/", "lib/", "packages/", "services/")):
        score += 35
    if category == "security" and any(
        part in path for part in ("/retrieval/", "/auth/", "/network/")
    ):
        score += 45
    return score


def tokens(text):
    return set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", text))


class SourceIndex:
    def __init__(self, snapshot):
        self.source = snapshot
        self.files = snapshot["files"]
        self.trees, self.modules, self.imports = {}, {}, {}
        self.reverse = defaultdict(list)
        for path, row in self.files.items():
            if path.endswith(".py"):
                try:
                    self.trees[path] = ast.parse(row["content"])
                except (SyntaxError, ValueError, RecursionError):
                    continue
                parts = list(PurePosixPath(path).with_suffix("").parts)
                if parts[0] == "src":
                    parts = parts[1:]
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                self.modules[".".join(parts)] = path
        for path, tree in self.trees.items():
            imports = []
            module = next((m for m, p in self.modules.items() if p == path), "")
            package = module if path.endswith("__init__.py") else module.rpartition(".")[0]
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    parent = package.split(".")
                    prefix = ".".join(parent[: len(parent) - node.level + 1]) if node.level else ""
                    name = ".".join(x for x in (prefix, node.module) if x)
                    target = self.modules.get(name)
                    if target:
                        imports.append((target, {a.name for a in node.names}))
                        self.reverse[target].append(
                            (path, {a.asname or a.name for a in node.names})
                        )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        target = self.modules.get(alias.name)
                        if target:
                            imports.append((target, set()))
                            self.reverse[target].append(
                                (path, {alias.asname or alias.name.split(".")[0]})
                            )
            self.imports[path] = imports

    def excerpt(self, path, start=1, end=None, *, role="subject"):
        lines = self.files[path]["content"].splitlines()
        end = min(end or len(lines), len(lines))
        return {
            "path": path,
            "start_line": start,
            "end_line": end,
            "text": "\n".join(lines[start - 1 : end]),
            "blob_sha": self.files[path]["blob_sha"],
            "context_only": role != "subject",
            "role": role,
            "file_complete": start == 1 and end == len(lines),
        }

    def units(self, path, *, role="subject", names=None, near=None):
        text = self.files[path]["content"]
        if len(text) <= 20000:
            return [self.excerpt(path, role=role)]
        tree = self.trees.get(path)
        if tree:
            nodes = [
                n
                for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            ]
            if names:
                exact = [n for n in nodes if n.name in names]
                chosen = exact or [
                    n for n in nodes if tokens(ast.get_source_segment(text, n) or "") & names
                ]
                nodes = chosen or nodes[:2]
            if near:
                chosen = [n for n in nodes if n.lineno <= near[1] and n.end_lineno >= near[0]]
                nodes = chosen or nodes[:1]
            if nodes:
                units = []
                for node in nodes:
                    start = min(
                        [node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]
                    )
                    unit = self.excerpt(path, start, node.end_lineno, role=role)
                    if len(unit["text"]) <= 20000:
                        units.append(unit)
                    else:
                        for line in range(start, node.end_lineno + 1, 160):
                            units.append(
                                self.excerpt(
                                    path, line, min(line + 179, node.end_lineno), role=role
                                )
                            )
                return units
        lines = text.splitlines()
        return [
            self.excerpt(path, n + 1, min(n + 180, len(lines)), role=role)
            for n in range(0, len(lines), 160)
        ]

    def inventory(self, subjects, max_chars=8500):
        manifest = self.source["manifest"]
        stems = {PurePosixPath(p).stem for p in subjects}
        ordered = sorted(
            manifest,
            key=lambda p: (
                0
                if p in subjects or PurePosixPath(p).name in MANIFEST_NAMES
                else 1
                if p.startswith(("tests/", "test/")) and any(s in p for s in stems)
                else 2,
                p,
            ),
        )
        selected, used = [], 0
        for path in ordered:
            if used + len(path) + 4 > max_chars:
                continue
            selected.append(path)
            used += len(path) + 4
        return {
            "manifest_path_count": len(manifest),
            "listed_paths": selected,
            "path_list_complete": len(selected) == len(manifest),
            "content_omissions": [
                o for o in self.source.get("omitted", []) if o["path"] in selected
            ],
            "rule": "A path can exist without its content being supplied. "
            "A truncated inventory cannot prove absence.",
        }

    def direct_tests(self, subjects):
        """Tests importing the subject, or having its exact conventional test name."""
        subjects = set(subjects)
        names = {"test_" + PurePosixPath(p).stem + ".py" for p in subjects}
        return {
            path
            for path in self.files
            if path.startswith(("tests/", "test/"))
            and (
                PurePosixPath(path).name in names
                or any(target in subjects for target, _ in self.imports.get(path, []))
            )
        }

    def related(self, path, *, depth=0):
        """Bounded imports/callers, re-exported contracts, tests and literal file references."""
        related = []
        for target, names in self.imports.get(path, []):
            related.append((100, target, names, "import"))
            if target.endswith("__init__.py"):
                for exported, exported_names in self.imports.get(target, []):
                    if not names or not exported_names or names & exported_names:
                        related.append((95, exported, names & exported_names, "contract"))
        for caller, names in self.reverse.get(path, []):
            related.append(
                (
                    110
                    if caller.startswith(("src/", "app/", "lib/", "packages/", "services/"))
                    and not any(
                        part in caller.split("/")
                        for part in ("experiments", "examples", "benchmarks")
                    )
                    else 90
                    if caller.startswith("tests/")
                    else 75,
                    caller,
                    names,
                    "caller" if not caller.startswith("tests/") else "test",
                )
            )
        stem = PurePosixPath(path).stem.removeprefix("test_")
        for other in self.files:
            if other == path:
                continue
            if other.startswith(("tests/", "test/")) and stem in PurePosixPath(other).stem:
                related.append((80, other, set(), "test"))
            if other in self.files[path]["content"] and not other.endswith(".lock"):
                related.append((75, other, set(), "reference"))
            parts = PurePosixPath(other).parts
            if (
                other.startswith("assets/prompts/")
                and len(parts) > 2
                and parts[2] in self.files[path]["content"]
            ):
                related.append((72, other, set(), "prompt"))
            if len(stem) > 3 and stem != "__init__" and stem in other.lower():
                if other.startswith("config/"):
                    related.append((70, other, set(), "config"))
                elif other.startswith("docs/"):
                    related.append((50, other, set(), "specification"))
        if path.startswith(".github/workflows/"):
            for other in ("scripts/check.sh", "pyproject.toml", ".github/CONRAD_GOVERNANCE.md"):
                if other in self.files:
                    related.append((85, other, set(), "policy"))
            if "conrad" in path:
                related.extend(
                    (95, p, set(), "test" if "test_" in p else "implementation")
                    for p in self.files
                    if p.startswith(".github/conrad/")
                )
        if depth == 0:
            for _, caller, _, role in list(related):
                if role == "caller":
                    related.extend(
                        (98, p, names, "caller_dependency")
                        for _, p, names, relation in self.related(caller, depth=1)
                        if p != path
                        and runtime(p)
                        and relation in ("import", "contract", "reference")
                    )
        return sorted(related, key=lambda x: (-x[0], x[1]))

    def expand(self, primary, max_chars, category=None):
        selected, used, seen, gaps = [], 0, set(), []

        def add(unit):
            nonlocal used
            key = (unit["path"], unit["start_line"], unit["end_line"])
            if key in seen:
                return
            seen.add(key)
            numbered = {
                **unit,
                "text": "\n".join(
                    f"{unit['start_line'] + i} | {line}"
                    for i, line in enumerate(unit["text"].splitlines())
                ),
            }
            size = len(canonical(numbered))
            if used + size > max_chars:
                gaps.append({"path": unit["path"], "reason": "context_bound", "role": unit["role"]})
                return
            selected.append(unit)
            used += size

        for unit in primary:
            add(unit)
        for path in dict.fromkeys(e["path"] for e in primary):
            if path in self.trees and not any(
                e["path"] == path and e["file_complete"] for e in primary
            ):
                definitions = [
                    n.lineno
                    for n in self.trees[path].body
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                ]
                end = min(definitions, default=1) - 1
                if end:
                    add(self.excerpt(path, 1, min(end, 100), role="module_context"))
        related = []
        for path in dict.fromkeys(e["path"] for e in primary):
            related.extend(self.related(path))
        direct = self.direct_tests(e["path"] for e in primary)

        def relevance(row):
            score, path, _, role = row
            if category == "tests":
                if path in direct:
                    score = 180
                elif role in ("import", "contract") and any(
                    part in path.split("/") for part in ("contracts", "schemas", "models")
                ):
                    score = 160
            return -score, path

        for _, path, names, role in sorted(related, key=relevance):
            for unit in self.units(path, role=role, names=names):
                add(unit)
        unique_gaps = list({(g["path"], g["role"]): g for g in gaps}.values())
        return selected, unique_gaps[:20]

    def for_claims(self, candidates, max_chars):
        primary = []
        for candidate in candidates:
            for item in candidate["evidence"]:
                if item["kind"] != "source":
                    continue
                units = self.units(item["path"], near=(item["start_line"], item["end_line"]))
                # A citation spanning units must remain covered even for long functions.
                selected = [
                    u
                    for u in units
                    if u["end_line"] >= item["start_line"] and u["start_line"] <= item["end_line"]
                ]
                primary.extend(selected)
        excerpts, gaps = self.expand(primary, max_chars)
        return excerpts, {
            "contract_revision": 3,
            "inventory": self.inventory({e["path"] for e in primary}),
            "context_gaps": gaps,
            "retrieval": "static imports, callers, contracts, tests and literal references; "
            "not a complete call graph",
        }
