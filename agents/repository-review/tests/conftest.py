import copy
import hashlib
import itertools
import json
import time

import pytest

from repo_review.application import Application
from repo_review.config import Config
from repo_review.util import digest, now


@pytest.fixture
def config_data(tmp_path):
    return {
        "schema_version": 1,
        "state_dir": str(tmp_path / "state"),
        "storage": {"kind": "filesystem", "directory": str(tmp_path / "results")},
        "transport": {"kind": "openrouter", "credential": {"kind": "environment"}},
        "models": {
            "discovery": "nvidia/discovery:free",
            "verifier_a": "nvidia/discovery:free",
            "verifier_b": "nvidia/verifier:free",
        },
        "repositories": {
            "sample": {"repository": "example/sample", "ref": "main", "enabled": True}
        },
        "limits": {"bundles_per_category": 1, "rpm": 20},
    }


@pytest.fixture
def pinned_source():
    content = 'def deliver(sent, send):\n    send()\n    sent.add("done")\n'
    blob = hashlib.sha1(
        b"blob " + str(len(content.encode())).encode() + b"\0" + content.encode()
    ).hexdigest()
    manifest = {"src/delivery.py": {"blob_sha": blob}}
    return {
        "schema_version": 1,
        "repository": "example/sample",
        "sha": "a" * 40,
        "collected_at": now(),
        "manifest_digest": digest(manifest),
        "omitted": [],
        "manifest": manifest,
        "files": {
            "src/delivery.py": {
                "content": content,
                "blob_sha": blob,
                "content_sha256": digest(content),
            }
        },
    }


@pytest.fixture
def candidate():
    return {
        "rule_id": "correctness.delivery_retry",
        "kind": "defect",
        "root_cause": "duplicate delivery after acknowledgement retry",
        "title": "Retry resends a delivered message",
        "summary": "Delivery ignores the sent marker.",
        "trigger": "Call deliver with an existing done marker.",
        "expected": "An acknowledged message is not sent again.",
        "actual": "send() executes again.",
        "impact": "Recipients receive the message twice.",
        "recommendation": "Check the marker first.",
        "acceptance_criteria": "Calling twice only sends once.",
        "ci_evidence_ids": [],
        "locations": [
            {
                "path": "src/delivery.py",
                "start_line": 2,
                "end_line": 2,
                "symbol": "deliver",
            }
        ],
    }


class FakeTransport:
    def __init__(self, candidate):
        self.candidate = candidate
        self.calls = []
        self.state = None
        self.verdict_b = "CONFIRM"
        self.bad_output = False
        self.failure_at = None
        self.duplicate = False

    def preflight(self):
        return {"test": "offline fake; no external inference"}

    def quota(self):
        return {"used": len(self.calls), "limit": 1000, "remaining": 1000 - len(self.calls)}

    def complete(self, model, messages, contract, *, smoke=False):
        assert self.state.calls()[-1]["status"] == "dispatched"
        self.calls.append({"model": model, "messages": copy.deepcopy(messages)})
        if self.failure_at == len(self.calls):
            from repo_review.transport import ProviderFailure

            raise ProviderFailure(503, retry_after=0)
        if self.bad_output:
            text = "{"
        elif smoke:
            text = json.dumps({"ok": True})
        elif "candidates" in contract["properties"]:
            context = json.loads(messages[1]["content"])
            category = context["bundle"]["category"]
            c = copy.deepcopy(self.candidate)
            c["rule_id"] = category + ".delivery_retry"
            emit = category == "correctness" or self.duplicate and category == "reliability"
            text = json.dumps(
                {"candidates": [c] if emit else [], "coverage_notes": "Only supplied source."}
            )
        else:
            context = json.loads(messages[1]["content"])
            is_b = context["objective"].startswith("Actively")
            text = json.dumps(
                {
                    "verdicts": [
                        {
                            "candidate_id": c["id"],
                            "verdict": self.verdict_b if is_b else "CONFIRM",
                            "reason": "No sent guard before send in supplied function.",
                            "priority": "P2",
                            "requirement_basis": "observable_behavior",
                            "reachability": "ordinary_runtime",
                            "claim_scope": "present_behavior",
                            "absence_scope": "not_applicable",
                            "absence_scope_locations": [],
                            "assumptions": [],
                            "requirement_locations": [],
                            "counterevidence_locations": self.candidate["locations"],
                            "ci_evidence_ids": [],
                            "locations": self.candidate["locations"],
                        }
                        for c in context["claims"]
                    ]
                }
            )
        return {
            "text": text,
            "receipt": "fake-" + str(len(self.calls)),
            "model_resolved": model,
            "provider": "offline fake",
            "usage": {"prompt_tokens": 10, "completion_tokens": 10},
            "cost_usd": 0,
            "finish_reason": "stop",
        }


@pytest.fixture
def app(config_data, candidate, pinned_source, monkeypatch):
    from repo_review import ci, source

    transport = FakeTransport(candidate)
    result = Application(Config(config_data), transport=transport)
    transport.state = result.state
    clock = itertools.count(time.time(), 10)
    result.state.clock = lambda: next(clock)
    monkeypatch.setattr(source, "snapshot", lambda *_: copy.deepcopy(pinned_source))

    def collect(repo, sha, limits, **kwargs):
        value = {
            "repository": repo,
            "inspected_sha": sha,
            "collected_at": now(),
            "errors": [],
            "truncated": [],
            "evidence": {},
        }
        value["digest"] = digest(value)
        return value

    monkeypatch.setattr(ci, "collect", collect)
    return result


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Offline tests must not open HTTP connections")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", deny)
