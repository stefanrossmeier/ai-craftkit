"""Strict model output contracts and grounded source evidence validation."""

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
    if next(validator.iter_errors(value), None) is not None:
        raise ReviewError("Output does not satisfy its versioned JSON contract")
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


def discovery_contract(maximum, ci_context=None, excerpts=None):
    contract = schema("discovery")
    contract["properties"]["candidates"]["maxItems"] = maximum
    prop = contract["properties"]["candidates"]["items"]["properties"]["ci_evidence_ids"]
    allowed = sorted(references(ci_context or {}))
    if allowed:
        prop["items"]["enum"] = allowed
    else:
        prop["maxItems"] = 0
    if excerpts:
        contract["properties"]["candidates"]["items"]["properties"]["locations"]["items"][
            "properties"
        ]["path"]["enum"] = sorted({e["path"] for e in excerpts})
    return contract


def verification_contract(excerpts, ci_context=None, *, quality=False):
    contract = schema("verification")
    properties = contract["properties"]["verdicts"]["items"]["properties"]
    if quality:
        contract["properties"]["verdicts"]["items"]["required"].extend(
            [
                "requirement_basis",
                "reachability",
                "claim_scope",
                "assumptions",
                "requirement_locations",
                "counterevidence_locations",
            ]
        )
        properties["priority"]["enum"] = ["P1", "P2", "P3", None]
    paths = sorted({e["path"] for e in excerpts})
    for field in ("locations", "requirement_locations", "counterevidence_locations"):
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
            if context.get("context_gaps") or not context.get("inventory", {}).get(
                "path_list_complete"
            ):
                problems.append("Bounded or omitted context cannot establish the claimed absence")
    verdict["quality_gate"] = {"version": 2, "passed": not problems, "failures": problems}
    if problems:
        verdict["original_verdict"] = verdict["verdict"]
        verdict["verdict"] = "UNCERTAIN"
        verdict["priority"] = None
    return verdict
