"""Strict model output contracts and grounded source evidence validation."""

import ast
import json
from importlib.resources import files

from jsonschema import Draft202012Validator

from .ci import references
from .source import evidence
from .util import ReviewError, contains_secret


def asset(name):
    return files("repo_review").joinpath("assets", name).read_text()


def schema(name):
    return json.loads(asset("schemas/" + name + ".json"))


def validate(value, contract):
    validator = Draft202012Validator(contract)
    error = next(validator.iter_errors(value), None)
    if error is not None:
        # Report schema-owned field paths and constraint names, never echo model values.
        path = "/" + "/".join(str(p)[:80] for p in error.absolute_path)
        if contains_secret(path):
            path = "/[redacted]"
        detail = f" at {path[:300]} ({error.validator})"
        if error.validator == "required" and isinstance(error.instance, dict):
            missing = sorted(set(error.validator_value) - set(error.instance))
            detail += "; missing fields: " + ", ".join(missing)[:300]
        raise ReviewError("Output does not satisfy its versioned JSON contract" + detail)
    if contains_secret(json.dumps(value)):
        raise ReviewError("Credential signature detected; output quarantined")
    return value


def parse(text, contract):
    text = text.strip()
    if text.startswith("```json\n") and text.endswith("```"):
        text = text[8:-3].strip()
    elif text.startswith("```\n") and text.endswith("```"):
        text = text[4:-3].strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ReviewError("Model did not return valid JSON") from exc
    return validate(data, contract)


def discovery_contract(maximum, ci_context=None, excerpts=None, *, citation_paths=None):
    contract = schema("discovery")
    contract["properties"]["candidates"]["maxItems"] = maximum
    prop = contract["properties"]["candidates"]["items"]["properties"]["ci_evidence_ids"]
    allowed = sorted(references(ci_context or {}))
    if allowed:
        prop["items"]["enum"] = allowed
    else:
        prop["maxItems"] = 0
    if excerpts:
        paths = {e["path"] for e in excerpts}
        if citation_paths is not None:
            paths.intersection_update(citation_paths)
        contract["properties"]["candidates"]["items"]["properties"]["locations"]["items"][
            "properties"
        ]["path"]["enum"] = sorted(paths)
    return contract


def verification_contract(excerpts, ci_context=None, *, quality=False, candidate_ids=None):
    contract = schema("verification")
    properties = contract["properties"]["verdicts"]["items"]["properties"]
    if candidate_ids is not None:
        contract["properties"]["verdicts"].update(
            minItems=len(candidate_ids), maxItems=len(candidate_ids)
        )
        properties["candidate_id"]["enum"] = list(candidate_ids)
    if quality:
        contract["properties"]["verdicts"]["items"]["required"].extend(
            [
                "requirement_basis",
                "reachability",
                "claim_scope",
                "assumptions",
                "requirement_locations",
                "counterevidence_locations",
                "absence_scope",
                "absence_scope_locations",
            ]
        )
        properties["priority"]["enum"] = ["P1", "P2", "P3", None]
    paths = sorted({e["path"] for e in excerpts})
    for field in (
        "locations",
        "requirement_locations",
        "counterevidence_locations",
        "absence_scope_locations",
    ):
        if paths:
            properties[field]["items"]["properties"]["path"]["enum"] = paths
        else:
            properties[field]["maxItems"] = 0
    allowed = sorted(references(ci_context or {}))
    if allowed:
        properties["ci_evidence_ids"]["items"]["enum"] = allowed
    else:
        properties["ci_evidence_ids"]["maxItems"] = 0
    return contract


def ci_evidence(reference, source, ci, anchor=None):
    lookup = references(ci or {})
    if reference not in lookup:
        raise ReviewError("Finding cites uncollected CI evidence")
    kind, run = lookup[reference]
    first = anchor or {"path": "ci.json"}
    return {
        "id": f"ci-{reference}-{run.get('run_attempt')}",
        "kind": "ci_" + reference.split(":")[0],
        "label": "verified",
        "claim": "Captured CI state; defect separately adjudicated",
        "repository": source["repository"],
        "inspected_sha": source["sha"],
        "head_sha": run.get("head_sha"),
        "reference_id": reference,
        "run_id": run.get("run_id") if kind != "runs" else run.get("id"),
        "metadata": run,
        "run_attempt": run.get("run_attempt"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "event": run.get("event"),
        "path": run.get("path") or first["path"],
        "start_line": 1,
        "end_line": 1,
        "url": run.get("html_url")
        or run.get("target_url")
        or f"https://github.com/{source['repository']}/actions",
        "collected_at": ci["collected_at"],
        "content_sha256": ci["digest"],
        "artifact": "evidence/ci.json",
        "symbol": "",
    }


def grounded_candidates(data, source, bundle, ci=None):
    for candidate in data["candidates"]:
        candidate["evidence"] = [
            evidence(location, source, bundle["excerpts"]) for location in candidate["locations"]
        ]
        if bundle.get("quality_protocol") == 2:
            subjects = set(bundle["subject_paths"])
            if bundle["category"] == "tests" and candidate["kind"] == "test_gap":
                subjects.update(bundle.get("test_subject_paths", []))
            if not any(e["path"] in subjects for e in candidate["evidence"]):
                raise ReviewError(
                    "Candidate must concern a primary review subject, not context-only files"
                )
            if candidate["kind"] in ("defect", "security_vulnerability") and all(
                e["path"].endswith(".md") for e in candidate["evidence"]
            ):
                raise ReviewError(
                    "Documentation alone cannot prove a runtime defect or security exploit"
                )
        candidate["category"] = bundle["category"]
        candidate["evidence"].extend(
            ci_evidence(reference, source, ci, candidate["evidence"][0])
            for reference in candidate.get("ci_evidence_ids", [])
        )
    return data


def grounded_verdicts(data, source, excerpts, ids, ci=None, *, quality=None, kinds=None):
    got = [v["candidate_id"] for v in data["verdicts"]]
    if len(got) != len(set(got)) or set(got) != set(ids):
        raise ReviewError("Verifier must return one verdict for every supplied candidate")
    for verdict in data["verdicts"]:
        verdict["evidence"] = [
            evidence(location, source, excerpts) for location in verdict["locations"]
        ]
        verdict["evidence"].extend(
            ci_evidence(reference, source, ci) for reference in verdict.get("ci_evidence_ids", [])
        )
        if verdict["verdict"] == "CONFIRM" and not verdict["evidence"]:
            raise ReviewError("Confirmation requires collected source or CI evidence")
        if quality is not None:
            if (
                quality.get("contract_revision", 0) >= 3
                and verdict["verdict"] in ("CONFIRM", "REJECT")
                and not verdict.get("counterevidence_locations")
                and not verdict.get("ci_evidence_ids")
            ):
                raise ReviewError(
                    "A decisive verdict requires cited guard/caller/test counterevidence; "
                    "supply inspected source locations or return UNCERTAIN"
                )
            quality_verdict(
                verdict, source, excerpts, quality, (kinds or {}).get(verdict["candidate_id"])
            )
    return data


def quality_verdict(verdict, source, excerpts, context, kind):
    """Fail closed on unsupported contracts, reachability or bounded absence claims."""
    verdict["requirement_evidence"] = [
        evidence(loc, source, excerpts) for loc in verdict.get("requirement_locations", [])
    ]
    verdict["counterevidence"] = [
        evidence(loc, source, excerpts) for loc in verdict.get("counterevidence_locations", [])
    ]
    verdict["absence_scope_evidence"] = [
        evidence(loc, source, excerpts) for loc in verdict.get("absence_scope_locations", [])
    ]
    problems = []
    if verdict["verdict"] == "CONFIRM":
        basis = verdict.get("requirement_basis", "unsupported")
        if basis == "unsupported":
            problems.append("No independently established requirement or observed behavior")
        if verdict.get("assumptions"):
            problems.append("Confirmation depends on unresolved assumptions")
        if verdict.get("reachability", "not_established") == "not_established":
            problems.append("Reachable trigger is not established")
        if kind == "security_vulnerability" and verdict.get("reachability") != "untrusted_external":
            problems.append("No external untrusted-input security boundary is established")
        if kind in ("defect", "security_vulnerability") and basis == "maintenance_risk":
            problems.append("A maintenance preference is not a demonstrated behavior defect")
        if basis == "explicit_contract" and not verdict["requirement_evidence"]:
            problems.append("Claimed explicit requirement has no cited source contract")
        if basis == "ci_state" and not verdict.get("ci_evidence_ids"):
            problems.append("CI-state confirmation has no captured CI reference")
        if basis != "ci_state" and not verdict["counterevidence"]:
            problems.append("No source guard/caller/test counterevidence was checked")
        if verdict.get("claim_scope") in ("absence_of_control", "missing_test_or_policy"):
            local = verdict.get("absence_scope") == "local_source"
            if local and verdict.get("claim_scope") == "absence_of_control":
                locations = verdict.get("absence_scope_locations", [])
                claim_paths = {e["path"] for e in verdict["evidence"] if e["kind"] == "source"}
                if not locations or not all(
                    loc["path"] in claim_paths and local_scope_complete(source, loc, excerpts)
                    for loc in locations
                ):
                    problems.append("Claimed local absence lacks a completely supplied scope")
            elif local:
                problems.append(
                    "A local scope cannot establish repository-wide missing tests/policy"
                )
            elif verdict.get("absence_scope") == "external_system":
                problems.append("External-system absence is not established by local source")
            elif context.get("context_gaps") or not context.get("inventory", {}).get(
                "path_list_complete"
            ):
                problems.append("Bounded or omitted context cannot establish the claimed absence")
    if verdict["verdict"] == "REJECT" and verdict.get("assumptions"):
        problems.append("Rejection depends on unresolved assumptions")
    verdict["quality_gate"] = {"version": 2, "passed": not problems, "failures": problems}
    if problems:
        verdict["original_verdict"] = verdict["verdict"]
        verdict["verdict"] = "UNCERTAIN"
        verdict["priority"] = None
    return verdict


def local_scope_complete(source, location, excerpts):
    """Require the complete enclosing definition (or file), not arbitrary nearby lines."""
    path = location["path"]
    text = source["files"][path]["content"]
    first, last = 1, len(text.splitlines())
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
            scopes = [
                n
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and n.lineno <= location["start_line"] <= location["end_line"] <= n.end_lineno
            ]
            if scopes:
                node = min(scopes, key=lambda n: n.end_lineno - n.lineno)
                first = min([node.lineno] + [d.lineno for d in node.decorator_list])
                last = node.end_lineno
        except (SyntaxError, ValueError, RecursionError):
            pass
    covered = first
    for excerpt in sorted(
        (e for e in excerpts if e["path"] == path), key=lambda e: e["start_line"]
    ):
        if excerpt["start_line"] > covered:
            break
        covered = max(covered, excerpt["end_line"] + 1)
    return covered > last
