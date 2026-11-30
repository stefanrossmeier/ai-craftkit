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
        "version": 2,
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
    system = (
        asset("prompts/review-principles.md")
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
