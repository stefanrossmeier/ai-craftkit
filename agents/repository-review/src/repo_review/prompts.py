"""Packaged, attributed criteria; no upstream orchestrators are invoked."""

import json
from importlib.resources import files
from pathlib import Path

from .contracts import asset
from .util import canonical, digest


def provenance(category):
    packaged = files("repo_review").joinpath("assets/third_party/reuse-manifest.json")
    text = (
        packaged.read_text()
        if packaged.is_file()
        else (Path(__file__).resolve().parents[2] / "third_party/reuse-manifest.json").read_text()
    )
    manifest = json.loads(text)
    return {
        "rule_pack": category,
        "version": 3,
        "library_reference_sha256": digest(asset("reference-facts/httpx-timeouts.json")),
        "principles_sha256": digest(asset("prompts/review-principles.md")),
        "rule_pack_sha256": digest(asset("prompts/" + category + ".md")),
        "verification_pack_sha256": digest(asset("prompts/verification.md")),
        "manifest_digest": digest(manifest),
        "origins": [
            {k: row[k] for k in ("id", "repository", "sha", "license", "files")}
            for row in manifest["entries"]
        ],
    }


def discovery(bundle, source, ci_context, maximum):
    scope = ""
    if bundle.get("quality_protocol") == 2:
        scope = (
            "PRIMARY REVIEW SUBJECTS: " + canonical(bundle["subject_paths"]) + ".\n"
            "Every candidate must identify a defect in these subjects and cite at least one "
            "of them. Supporting files are evidence, not additional review subjects. "
            "Do not add an unrelated subject citation to make a supporting-file claim pass. "
        )
        if bundle["category"] == "tests":
            scope += (
                "A test_gap may instead cite one of these test subjects: "
                + canonical(bundle.get("test_subject_paths", []))
                + ". "
            )
        scope += (
            "If no supported in-scope finding exists, return candidates: [] and explain "
            "the reviewed scope in coverage_notes. This is a successful review.\n\n"
        )
    system = (
        scope
        + asset("prompts/review-principles.md")
        + "\n\n"
        + asset("prompts/" + bundle["category"] + ".md")
    )
    data = {
        "scope": {
            "repository": source["repository"],
            "inspected_sha": source["sha"],
            "mode": "bounded baseline; introduction provenance unknown",
        },
        "bundle": {**bundle, "excerpts": numbered(bundle["excerpts"])},
        "max_candidates": maximum,
        "ci": ci_context,
        "library_context": library_context(bundle["excerpts"]),
        "limits": "Only supplied excerpts were inspected; no tests executed.",
    }
    return [{"role": "system", "content": system}, {"role": "user", "content": canonical(data)}]


def verification(candidates, excerpts, source, ci_context, role, review_context=None):
    brief = (
        "Validate actual control/data flow and reachable triggers."
        if role == "verifier_a"
        else "Actively disprove the claim: first derive the actual requirement from source/docs, "
        "then identify invented assumptions, counterexamples, caller invariants and defenses."
    )
    # Never expose finder priority/confidence, private past reports or other votes.
    claims = [
        {
            k: c[k]
            for k in (
                "id",
                "kind",
                "title",
                "root_cause",
                "trigger",
                "expected",
                "actual",
                "ci_evidence_ids",
                "locations",
            )
        }
        for c in candidates
    ]
    for claim in claims:
        claim["alleged_expected"] = claim.pop("expected")
        claim["alleged_actual"] = claim.pop("actual")
    data = {
        "repository": source["repository"],
        "inspected_sha": source["sha"],
        "objective": brief,
        "requirement_rule": "Finder expectations are allegations, not specifications. "
        "Derive the required behavior independently from supplied source/docs. "
        "Reject a defect claim when its asserted requirement has no support.",
        "claims": claims,
        "excerpts": numbered(excerpts),
        "ci": ci_context,
        "review_context": review_context or {},
        "library_context": library_context(excerpts),
        "supplied_files": [
            {
                "path": e["path"],
                "role": e.get("role", "source"),
                "file_complete": e.get("file_complete", False),
            }
            for e in excerpts
        ],
    }
    return [
        {"role": "system", "content": asset("prompts/verification.md")},
        {"role": "user", "content": canonical(data)},
    ]


def library_context(excerpts):
    if not any("httpx" in e["text"] for e in excerpts):
        return []
    return [json.loads(asset("reference-facts/httpx-timeouts.json"))]


def repair(job):
    message = (
        "The previous response failed validation: "
        + job.get("validation_error", "invalid output")[:400]
        + ". Return the complete original JSON schema using supplied original line numbers. "
        "Put CI reference_ids only in ci_evidence_ids. Do not invent fields, statuses, "
        "requirements or code not in the supplied definitions. "
    )
    if job["phase"] == "discovery":
        bundle = job["bundle"]
        message += (
            "Anchor each candidate in subject_paths; a test_gap in category tests may instead "
            "cite a supplied test_subject_paths entry. Other supporting files alone are not "
            "subjects. The full allowed paths are in the original bundle. "
            "If you cannot support an in-scope finding, return candidates: [] with honest "
            "coverage_notes. Missing context is not evidence of a missing implementation/test. "
        )
        paths = bundle["subject_paths"] + bundle.get("test_subject_paths", [])
        selected = []
        for path in paths:
            if len(canonical(selected + [path])) <= 1000:
                selected.append(path)
        message += "Allowed anchor examples: " + canonical(selected)
    elif job["phase"] == "verification":
        ids = job["candidate_ids"]
        allowed_ci = job["contract"]["properties"]["verdicts"]["items"]["properties"][
            "ci_evidence_ids"
        ]["items"].get("enum", [])
        message += (
            "Return EXACTLY ONE verdict for each candidate ID, with no duplicates: "
            + canonical(ids)
            + ". Allowed CI reference IDs (finder allegations are not authority): "
            + canonical(allowed_ci)
            + ". "
            "CONFIRM and REJECT need actual supporting citations, including inspected "
            "counterevidence. An explicit local absence claim needs absence_scope=local_source "
            "and absence_scope_locations covering the supplied function/file; broader claims "
            "need complete relevant evidence. If evidence is insufficient return UNCERTAIN, "
            "null priority and explain the unresolved fact. Do not force a decisive verdict."
        )
    return message


def numbered(excerpts):
    return [
        {
            **e,
            "text": "\n".join(
                f"{e['start_line'] + i} | {line}" for i, line in enumerate(e["text"].splitlines())
            ),
        }
        for e in excerpts
    ]
