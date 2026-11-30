import copy
import importlib.util
import json
from pathlib import Path

import pytest

from repo_review.notifications import Notifications
from repo_review.util import ReviewError


def settings():
    return {
        "schema_version": 1,
        "enabled": True,
        "target": "telegram:123456789",
        "hermes": "/usr/bin/hermes",
        "not_before": "2020-01-01T00:00:00Z",
    }


def nightly(app):
    run = app.submit("sample", trigger_id="nightly:2026-12-01")
    app.work()
    return app.state.run(run["id"])


def test_notification_is_per_run_deduplicated_and_inference_free(app):
    run = nightly(app)
    calls = len(app.state.calls())
    sent = []
    n = Notifications(
        app, settings(), sender=lambda r: sent.append(copy.deepcopy(r)) or {"success": True}
    )
    assert n.tick()["sent"] == 1
    assert n.tick()["sent"] == 0
    assert len(sent) == 1 and "P2: Retry resends" in sent[0]["text"]
    assert run["id"] in sent[0]["text"] and "11" in sent[0]["text"]
    assert len(app.state.calls()) == calls


def test_no_high_message_does_not_promote_legacy_consensus(app):
    nightly(app)
    with app.state.transaction() as db:
        row = db.execute("SELECT id,document FROM events").fetchone()
        event = json.loads(row[1])
        for vote in event["verification"]:
            vote.pop("quality_gate", None)
        db.execute("UPDATE events SET document=? WHERE id=?", (json.dumps(event), row[0]))
    sent = []
    Notifications(
        app, settings(), sender=lambda r: sent.append(r["text"]) or {"success": True}
    ).tick()
    assert "No high-ranking findings (P1/P2) were verified" in sent[0]


def test_notifies_only_activated_nightly_runs_after_publication(app):
    run = nightly(app)
    sent = []
    n = Notifications(app, settings(), sender=lambda r: sent.append(r) or {"success": True})
    run["storage_status"] = "exported"
    app.state.save_run(run)
    assert n.tick()["sent"] == 0
    run["storage_status"] = "persisted"
    run["trigger_id"] = "manual:acceptance"
    app.state.save_run(run)
    assert n.tick()["sent"] == 0
    run["trigger_id"] = "nightly:2026-12-01"
    app.state.save_run(run)
    late = {**settings(), "not_before": "2099-01-01T00:00:00+00:00"}
    assert (
        Notifications(app, late, sender=lambda _: pytest.fail("Old runs must not send")).tick()[
            "sent"
        ]
        == 0
    )
    assert n.tick()["sent"] == 1


def test_delivery_retry_is_durable_delayed_and_bounded(app):
    nightly(app)
    attempts = []
    clock = [1000]

    def fail(record):
        attempts.append(record["id"])
        raise ReviewError("No acknowledgement")

    n = Notifications(app, settings(), sender=fail, clock=lambda: clock[0])
    assert n.tick()["sent"] == 0
    n.tick()
    assert len(attempts) == 1
    for _ in range(5):
        clock[0] += 300
        n = Notifications(app, settings(), sender=fail, clock=lambda: clock[0])
        n.tick()
    assert len(attempts) == 3 and len(set(attempts)) == 1
    assert n.records()[0]["attempts"] == 3


def test_incomplete_review_notification_is_explicit(app):
    run = nightly(app)
    run["status"] = "incomplete"
    app.state.save_run(run)
    sent = []
    Notifications(
        app, settings(), sender=lambda r: sent.append(r["text"]) or {"success": True}
    ).tick()
    assert "Review incomplete or paused" in sent[0]


def test_recovery_wakes_are_bounded_and_do_not_create_dispatches(app):
    run = nightly(app)
    baseline = len(app.state.calls())
    n = Notifications(app, settings(), sender=lambda _: {"success": True})
    for _ in range(3):
        run["status"] = "paused_retry"
        app.state.save_run(run)
        assert n.tick()["sent"] == 0
        assert app.state.run(run["id"])["status"] == "queued"
    run["status"] = "paused_retry"
    app.state.save_run(run)
    assert n.tick()["sent"] == 1
    assert app.state.run(run["id"])["status"] == "paused_retry"
    assert len(app.state.calls()) == baseline


def test_unknown_or_skipped_delivery_ack_is_not_success(app, monkeypatch):
    nightly(app)
    n = Notifications(app, settings())
    record = {"id": "fixture", "text": "Notification test"}
    for response in [{}, {"success": True, "skipped": True}, {"error": "failed"}]:
        monkeypatch.setattr(
            "repo_review.notifications.command",
            lambda *a, response=response, **k: json.dumps(response),
        )
        with pytest.raises(ReviewError):
            n.send(record)


def test_notification_settings_require_explicit_private_destination(app):
    for change in [{"target": "telegram"}, {"not_before": "2026-12-01"}, {"max_attempts": 20}]:
        with pytest.raises(ReviewError):
            Notifications(app, {**settings(), **change})


def test_nightly_script_submits_one_profile_with_calendar_id(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[3] / "skills/repo-review/scripts/nightly.py"
    spec = importlib.util.spec_from_file_location("nightly_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    requests = []

    class Result:
        returncode = 0
        stdout = '{"ok":true,"result":{}}'

    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *a, **k: requests.append(json.loads(k["input"])) or Result(),
    )
    monkeypatch.setattr("sys.argv", [str(path), "--repository", "sample"])
    assert module.main() == 0
    request = requests[0]
    assert request["operation"] == "submit" and request["repository"] == "sample"
    assert request["trigger_id"].startswith("nightly:")


def test_budget_pauses_notify_without_bypassing_allowance(app):
    run = nightly(app)
    run["status"] = "paused_budget"
    app.state.save_run(run)
    n = Notifications(app, settings(), sender=lambda _: {"success": True})
    assert n.tick()["sent"] == 1
    assert n.tick()["sent"] == 0
    assert app.state.run(run["id"])["status"] == "paused_budget"


def test_obsolete_pending_notice_is_superseded_by_completion(app):
    run = nightly(app)
    run["status"] = "paused_budget"
    app.state.save_run(run)
    sent = []

    def sender(record):
        if record["run_status"] == "paused_budget":
            raise ReviewError("Temporary delivery outage")
        sent.append(record["run_status"])
        return {"success": True}

    n = Notifications(app, settings(), sender=sender)
    n.tick()
    run["status"] = "completed"
    app.state.save_run(run)
    assert n.tick()["sent"] == 1 and sent == ["completed"]
    assert {r["status"] for r in n.records()} == {"sent", "superseded"}


def test_notification_never_interprets_model_text_as_a_file_attachment(app, monkeypatch):
    nightly(app)
    n = Notifications(app, settings())
    monkeypatch.setattr(
        "repo_review.notifications.command", lambda *a, **k: pytest.fail("Must not invoke Hermes")
    )
    with pytest.raises(ReviewError, match="attachments"):
        n.send({"id": "fixture", "text": "MEDIA:/private/credential.txt"})


def test_receipt_publication_waits_for_worker_lock(app):
    from repo_review.util import lock

    nightly(app)
    n = Notifications(app, settings(), sender=lambda _: {"success": True})
    n.tick()
    with lock(app.config.state / "worker.lock"):
        assert n.publish()["status"].startswith("deferred")
    assert n.publish()["status"] == "persisted"
    assert n.publish()["status"] == "unchanged"
