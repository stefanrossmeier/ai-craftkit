"""Stable finding identity and history, without line-number fingerprints."""

import json
import re
import uuid
from difflib import SequenceMatcher

from .contracts import schema, validate
from .util import ReviewError, canonical, digest, now


def terms(text):
    aliases = {
        "twice": "duplicate",
        "duplicated": "duplicate",
        "repeated": "duplicate",
        "repeating": "duplicate",
        "resends": "duplicate",
        "resend": "duplicate",
        "retries": "retry",
        "acknowledged": "ack",
        "acknowledgement": "ack",
    }
    stop = {"the", "a", "an", "in", "of", "to", "and", "on", "is", "can", "when", "for"}
    return {aliases.get(w, w) for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in stop}


def match(candidate, findings):
    causes = terms(candidate["root_cause"])
    anchors = {(e["path"], e.get("symbol", "")) for e in candidate["evidence"]}
    possible = []
    for finding in findings:
        review = finding["review"]
        prior = terms(review["root_cause"])
        overlap = len(causes & prior) / max(1, len(causes | prior))
        previous_anchors = {(e["path"], e.get("symbol", "")) for e in review["evidence"]}
        same = bool(anchors & previous_anchors)
        if not same:
            # Exact source blobs permit a moved-file match, without conflating
            # different mechanisms in the same function.
            same = bool(
                {e.get("blob_sha") for e in candidate["evidence"]}
                & {e.get("blob_sha") for e in review["evidence"]} - {None}
            )
        if same and overlap >= 0.8:
            return finding["finding_id"], possible
        if same and (
            overlap >= 0.45
            or SequenceMatcher(
                None, candidate["root_cause"].lower(), review["root_cause"].lower()
            ).ratio()
            > 0.72
        ):
            possible.append(finding["finding_id"])
    return None, possible


def issue_body(candidate, run, priority, validation):
    evidence = "\n".join(
        f"- [{e['path']}:{e['start_line']}]({e['url']})" for e in candidate["evidence"]
    )
    return (
        f"{candidate['summary']}\n\n"
        f"**Impact:** {candidate['impact']}\n\n"
        f"**Trigger:** {candidate['trigger']}\n\n"
        f"**Expected:** {candidate['expected']}\n\n"
        f"**Actual:** {candidate['actual']}\n\n"
        f"**Suggested improvement:** {candidate['recommendation']}\n\n"
        f"**Acceptance check:** {candidate['acceptance_criteria']}\n\n"
        f"**Inspected commit:** `{run['source_sha']}`\n\n{evidence}\n\n"
        f"Validation: {validation}; priority: {priority or 'unassigned'}. "
        "Source analysis only; no target tests or reproducer were executed."
    )


class Registry:
    def __init__(self, state):
        self.state = state

    def observe(self, candidate, run, votes, rule_provenance):
        calls = {c["id"]: c for c in self.state.calls(run["id"])}
        if len({v.get("call_id") for v in votes}) != len(votes) or len(
            {v.get("role") for v in votes}
        ) != len(votes):
            raise ReviewError("Verification requires distinct role invocations")
        for vote in votes:
            call = calls.get(vote.get("call_id"))
            if (
                not call
                or call["status"] != "completed"
                or call.get("role") != vote.get("role")
                or vote.get("role") not in ("verifier_a", "verifier_b")
            ):
                raise ReviewError("Verification receipt is absent from the run ledger")
        confirmations = [
            v
            for v in votes
            if v["verdict"] == "CONFIRM"
            and (
                run.get("quality_protocol") != 2 or v.get("quality_gate", {}).get("passed") is True
            )
        ]
        rejected = any(v["verdict"] == "REJECT" for v in votes)
        validation = (
            "source_supported"
            if len(confirmations) == 2
            else "rejected"
            if rejected
            else "needs_validation"
        )
        priorities = [v.get("priority") for v in confirmations]
        priority = max(priorities) if len(priorities) == 2 and all(priorities) else None
        # Read-only source review never establishes an active P0 incident.
        if priority == "P0":
            priority = None
        if candidate["kind"] not in ("defect", "security_vulnerability"):
            priority = "P3" if validation == "source_supported" else None
        stamp = now()
        with self.state.transaction() as db:
            previous = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT document FROM findings WHERE repository=?", (run["repository"],)
                )
            ]
            found_id, possible = match(candidate, previous)
            current = next((f for f in previous if f["finding_id"] == found_id), None)
            finding_id = found_id or "RR-" + uuid.uuid4().hex
            event_id = digest([run["id"], finding_id])
            exists = db.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone()
            change = "recurring" if current else "new"
            if not current:
                current = {
                    "schema_version": 1,
                    "finding_id": finding_id,
                    "repository": run["repository"],
                    "issue": {
                        "title": candidate["title"],
                        "body": issue_body(candidate, run, priority, validation),
                        "labels": ["review:" + candidate["category"], "kind:" + candidate["kind"]],
                        "assignees": [],
                        "milestone": None,
                        "state": "open",
                        "state_reason": None,
                        "created_at": stamp,
                        "updated_at": stamp,
                        "closed_at": None,
                    },
                    "review": {
                        "category": candidate["category"],
                        "kind": candidate["kind"],
                        "root_cause": candidate["root_cause"],
                        "rule_id": candidate["rule_id"],
                        "fingerprint": digest(
                            [
                                run["repository"],
                                sorted(terms(candidate["root_cause"])),
                                sorted(e.get("symbol") or e["path"] for e in candidate["evidence"]),
                            ]
                        ),
                        "first_seen_at": stamp,
                        "occurrences": 0,
                        "workflow_status": "open",
                        "possible_duplicates": possible,
                        "related_finding_ids": [],
                        "superseded_finding_ids": [],
                        "evidence": [],
                        "verification": [],
                        "rule_provenance": rule_provenance,
                        "introduced": "unknown",
                    },
                    "github": {"id": None, "number": None, "html_url": None},
                }
            review = current["review"]
            if review["workflow_status"] == "resolved" and validation == "source_supported":
                review["workflow_status"] = "open"
                current["issue"].update(state="open", state_reason="reopened", closed_at=None)
                change = "reopened"
            if exists:
                change = "same_run_observation"
            else:
                review["occurrences"] += 1
            # Read current disposition in this transaction: stale model work cannot
            # overwrite a human acceptance, deferral, or dismissal.
            review.update(
                last_seen_at=stamp,
                last_checked_commit=run["source_sha"],
                last_run_id=run["id"],
                quality_protocol=run.get("quality_protocol", 1),
                validation_status=validation,
                priority=priority,
                confidence="High" if len(confirmations) == 2 else "Low",
            )
            by_id = {e["id"]: e for e in review["evidence"] + candidate["evidence"]}
            review["evidence"] = list(by_id.values())
            # Full historical votes are retained in immutable per-run observations.
            review["verification"] = votes
            current["issue"]["title"] = candidate["title"]
            current["issue"]["body"] = issue_body(candidate, run, priority, validation)
            current["issue"]["updated_at"] = stamp
            validate(current, schema("finding"))
            event = {
                "schema_version": 1,
                "id": event_id,
                "run_id": run["id"],
                "finding_id": finding_id,
                "candidate_id": candidate["id"],
                "inspected_sha": run["source_sha"],
                "observed_at": stamp,
                "change": change,
                "validation_status": validation,
                "candidate": candidate,
                "verification": votes,
                "rule_provenance": rule_provenance,
            }
            db.execute(
                "INSERT INTO findings VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "document=excluded.document",
                (finding_id, run["repository"], canonical(current)),
            )
            if not exists:
                db.execute(
                    "INSERT INTO events VALUES (?,?,?,?)",
                    (event_id, run["id"], finding_id, canonical(event)),
                )
            return {"finding_id": finding_id, "change": change, "validation_status": validation}

    def disposition(self, finding_id, status, reason):
        if (
            status not in ("open", "accepted", "deferred", "dismissed", "resolved")
            or not reason.strip()
        ):
            raise ReviewError("A supported disposition and nonempty reason are required")
        with self.state.transaction() as db:
            row = db.execute("SELECT * FROM findings WHERE id=?", (finding_id,)).fetchone()
            if not row:
                raise ReviewError("Unknown finding ID")
            finding = self.state.decode(row)
            finding["review"]["workflow_status"] = status
            finding["review"].setdefault("dispositions", []).append(
                {"at": now(), "state": status, "reason": reason}
            )
            closed = status in ("dismissed", "resolved")
            finding["issue"].update(
                state="closed" if closed else "open",
                updated_at=now(),
                state_reason="completed"
                if status == "resolved"
                else "not_planned"
                if closed
                else None,
                closed_at=now() if closed else None,
            )
            validate(finding, schema("finding"))
            db.execute(
                "UPDATE findings SET document=? WHERE id=?", (canonical(finding), finding_id)
            )
            return finding
