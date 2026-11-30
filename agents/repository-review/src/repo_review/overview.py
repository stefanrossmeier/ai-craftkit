"""Readable per-run findings, evidence and budgets; deterministic and inference-free."""

import html
from collections import Counter


def cell(value):
    return (
        html.escape(str(value if value is not None else "—"), quote=False)
        .replace("|", "\\|")
        .replace("\n", " ")
    )


def priority(event):
    if event["candidate"]["kind"] not in ("defect", "security_vulnerability"):
        return "P3"
    priorities = [v.get("priority") for v in event["verification"] if v["verdict"] == "CONFIRM"]
    return (
        max(priorities)
        if len(priorities) == 2 and all(p in ("P1", "P2", "P3") for p in priorities)
        else None
    )


def supported(event):
    votes = event["verification"]
    return (
        event["validation_status"] == "source_supported"
        and {v.get("role") for v in votes} == {"verifier_a", "verifier_b"}
        and all(
            v["verdict"] == "CONFIRM" and v.get("quality_gate", {}).get("passed") for v in votes
        )
    )


def evidence_links(items):
    links = []
    for item in items[:6]:
        label = item.get("reference_id") or item["path"] + ":" + str(item.get("start_line", 1))
        links.append(f"[{cell(label)}]({item['url']})")
    return ", ".join(links) or "No supporting citation"


def render(run, events, calls, jobs, accounting, ci=None, *, latest=False):
    supported_events = sorted(
        (e for e in events if supported(e)),
        key=lambda e: (priority(e) or "P9", e["candidate"]["title"], e["finding_id"]),
    )
    rejected = [e for e in events if e["validation_status"] == "rejected"]
    unresolved = [e for e in events if e not in supported_events and e not in rejected]
    raw = "runs/" + run["id"] + "/" if latest else ""
    records = "findings/" if latest else "../../findings/"
    measured = [c["cost_usd"] for c in calls if c.get("cost_usd") is not None]
    cost = f"${sum(float(c) for c in measured):.6f}" if measured else "not reported"
    if len(measured) != len(calls):
        cost += f" ({len(measured)}/{len(calls)} attempts reported cost)"
    daily_used = sum(
        c["n"] for c in accounting.get("counts", []) if c["day"] == accounting["utc_day"]
    )
    lines = [
        f"# Review overview: {cell(run['profile'])}",
        "",
        f"Repository: **{cell(run['repository'])}**  ",
        f"Inspected commit: `{cell(run.get('source_sha', 'not collected'))}`  ",
        f"Run: `{run['id']}` · {cell(run.get('created_at'))}  ",
        f"Status: **{cell(run['status'])}** · Verdict: **{cell(run.get('verdict', 'pending'))}**",
        "",
        f"**{len(supported_events)} provisionally supported · "
        f"{len(unresolved)} unresolved/legacy · "
        f"{len(rejected)} rejected candidates.**",
        "",
        "Support means two fresh evidence-grounded model reviews passed the quality gates. "
        "It is not independent reproduction or a guarantee of correctness. No target code "
        "or tests were executed.",
        "",
    ]
    if run.get("operator_budget_notice"):
        lines.extend(["Budget note: " + cell(run["operator_budget_notice"]), ""])
    if run["status"] != "completed":
        lines.extend(
            [
                "**This run is incomplete or interrupted. Read its coverage and failures "
                "before using the ranking.**",
                "",
            ]
        )
    lines.extend(["## Ranked findings for triage", ""])
    if supported_events:
        lines.extend(
            [
                "| Rank | Priority | Finding | Category / type | Observation |",
                "|---:|---|---|---|---|",
            ]
        )
        for number, event in enumerate(supported_events, 1):
            c = event["candidate"]
            lines.append(
                f"| {number} | {priority(event) or 'Unassigned'} | "
                f"[{cell(c['title'])}](#{event['finding_id'].lower()}) | "
                f"{cell(c['category'])} / {cell(c['kind'])} | {cell(event['change'])} |"
            )
    else:
        lines.append(
            "No candidate earned provisional support in this run. This is not a clean bill "
            "of health for omitted code."
        )
    lines.append("")
    for title, group in [
        ("Supported finding details", supported_events),
        ("Unresolved or legacy candidates — not ranked as defects", unresolved),
        ("Rejected candidates", rejected),
    ]:
        if not group:
            continue
        lines.extend(["## " + title, ""])
        for event in group:
            c = event["candidate"]
            lines.extend(
                [
                    f"### {event['finding_id']}",
                    "",
                    f"**{cell(c['title'])}**",
                    "",
                    f"Category/type: {cell(c['category'])} / {cell(c['kind'])}. "
                    f"Observation: {cell(event['change'])}. "
                    f"Stored validation: {cell(event['validation_status'])}.",
                    "",
                    "Claim: " + cell(c["summary"]),
                    "",
                    "Trigger: " + cell(c["trigger"]),
                    "",
                    "Impact: " + cell(c["impact"]),
                    "",
                    "Expected / actual: " + cell(c["expected"]) + " / " + cell(c["actual"]),
                    "",
                    "Suggested action: " + cell(c["recommendation"]),
                    "",
                    "Acceptance check: " + cell(c["acceptance_criteria"]),
                    "",
                    "Pinned evidence: " + evidence_links(c["evidence"]),
                    "",
                ]
            )
            for vote in event["verification"]:
                lines.extend(
                    [
                        f"- **{cell(vote.get('role'))}: {cell(vote['verdict'])}** "
                        f"— {cell(vote['reason'])}"
                    ]
                )
                if vote.get("requirement_basis"):
                    lines.append(
                        f"  Requirement: {cell(vote['requirement_basis'])}; "
                        f"reachability: {cell(vote.get('reachability'))}."
                    )
                if vote.get("requirement_evidence"):
                    lines.append(
                        "  Requirement evidence: " + evidence_links(vote["requirement_evidence"])
                    )
                if vote.get("counterevidence"):
                    lines.append(
                        "  Guard/caller/test inspected: " + evidence_links(vote["counterevidence"])
                    )
                if vote.get("absence_scope") not in (None, "not_applicable"):
                    lines.append("  Absence scope: " + cell(vote["absence_scope"]) + ".")
                if vote.get("absence_scope_evidence"):
                    lines.append(
                        "  Inspected absence scope: "
                        + evidence_links(vote["absence_scope_evidence"])
                    )
                failures = vote.get("quality_gate", {}).get("failures", []) + vote.get(
                    "assumptions", []
                )
                if failures:
                    lines.append("  Unresolved: " + "; ".join(cell(f) for f in failures))
            if len(event["verification"]) < 2:
                lines.append(
                    "- A verifier result is missing; no two-review support was established."
                )
            if event["validation_status"] == "source_supported" and not supported(event):
                lines.append(
                    "- Stored consensus lacks the current quality proof; it is retained as "
                    "legacy/unresolved."
                )
            lines.extend(
                [
                    "",
                    f"[Canonical issue-shaped record]({records}{event['finding_id']}.json) · "
                    "This overview uses this run's observations; later dispositions are in "
                    "the canonical record.",
                    "",
                ]
            )
    lines.extend(
        [
            "## Inference and allowance",
            "",
            f"This run: **{len(calls)} attempted model calls**, including "
            f"**{sum(c.get('attempt_kind') != 'initial' for c in calls)} retries/repairs**. "
            f"Reported cost: **{cost}**.",
            "",
            f"Owned ledger on {accounting.get('utc_day')}: **{daily_used} / "
            f"{accounting.get('local_daily_limit')}** daily calls; "
            f"**{accounting.get('local_remaining')}** local calls remaining.",
            "",
            "| Role | Requested model | Attempts |",
            "|---|---|---:|",
        ]
    )
    for (role, model), count in sorted(
        Counter((c["role"], c["model_requested"]) for c in calls).items()
    ):
        lines.append(f"| {cell(role)} | {cell(model)} | {count} |")
    quota = accounting.get("provider_last_observation")
    if quota:
        lines.extend(
            [
                "",
                f"Last account observation: {quota['used']} used / {quota['limit']}; "
                f"{quota['remaining']} remaining. This includes external account consumers "
                "and may lag; it is not interchangeable with owned dispatch counts.",
            ]
        )
    lines.extend(
        [
            "",
            "Unknown/failed/invalid-output attempts remain counted. Scheduled controller "
            "inference is zero; "
            "interactive Samson and other applications are outside the runner's "
            "reservation ledger.",
            "",
            "## Coverage and limitations",
            "",
            "| Category | Discovery jobs completed | Primary files | Recorded context gaps |",
            "|---|---:|---|---:|",
        ]
    )
    for category, coverage in sorted(run.get("coverage", {}).items()):
        category_jobs = [j for j in jobs if j["phase"] == "discovery" and j["category"] == category]
        paths = sorted(
            {p for j in category_jobs for p in j.get("bundle", {}).get("subject_paths", [])}
        )
        gaps = sum(len(j.get("bundle", {}).get("context_gaps", [])) for j in category_jobs)
        lines.append(
            f"| {cell(category)} | {coverage['completed']}/{coverage['jobs']} | "
            f"{cell(', '.join(paths) or 'legacy slice')} | {gaps} |"
        )
    omitted = Counter(o["reason"] for o in run.get("source_omissions", []))
    if omitted:
        lines.extend(
            [
                "",
                "Omitted source: "
                + ", ".join(f"{cell(k)}: {v}" for k, v in sorted(omitted.items()))
                + ".",
            ]
        )
    incomplete = [j for j in jobs if j["status"] != "completed"]
    for job in incomplete:
        lines.append(
            f"- {cell(job['category'])} / {cell(job['phase'])} / {cell(job.get('role'))}: "
            f"{cell(job['status'])}; "
            f"{cell(job.get('validation_error') or job.get('error') or 'not executed')}."
        )
    for error in run.get("errors", []):
        lines.append(
            "- Run limitation: " + cell(error.get("kind")) + ": " + cell(error.get("message", ""))
        )
    if ci:
        current = [
            r
            for kind in ("runs", "checks")
            for r in ci.get("evidence", {}).get(kind, [])
            if r.get("head_sha") == run.get("source_sha")
        ]
        lines.extend(["", "### Captured CI", ""])
        if current:
            for row in current[:12]:
                lines.append(
                    f"- {cell(row.get('name'))}: {cell(row.get('status'))} / "
                    f"{cell(row.get('conclusion'))} at the inspected SHA."
                )
        else:
            lines.append(
                "No current-head run/check state was captured; this does not establish "
                "success or missing CI."
            )
        if ci.get("errors") or ci.get("truncated"):
            lines.append(
                "- Some CI evidence is unavailable or bounded: "
                + cell(
                    ", ".join(e["kind"] for e in ci.get("errors", []))
                    + "; "
                    + ", ".join(ci.get("truncated", []))
                )
            )
    lines.extend(
        [
            "",
            "Supplied context is a bounded source slice and static relationship search, "
            "not a complete call graph. "
            "Missing context cannot prove missing controls. Absence in this run does not "
            "resolve older findings.",
            "",
            f"[Run JSON]({raw}report.json) · [Model receipts]({raw}calls.json) · "
            f"[Jobs and supplied context]({raw}jobs.json)",
            "",
            "The report is generated before the push. Consult runner "
            "status/storage_receipt for authoritative synchronization state.",
            "",
        ]
    )
    return "\n".join(lines)
