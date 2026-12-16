import io
import json
import subprocess
import sys
import urllib.error

import pytest

from repo_review import diagnostics
from repo_review.config import Config
from repo_review.notifications import Notifications
from repo_review.transport import OpenRouter, ProviderFailure
from repo_review.util import ReviewError, command


def test_notifier_cron_failure_never_forwards_raw_exception_chains(app, monkeypatch, capsys):
    from repo_review import notifications

    monkeypatch.setattr("repo_review.application.Application", lambda _: app)
    monkeypatch.setattr(sys, "argv", ["notifier"])
    monkeypatch.setattr(
        notifications,
        "read_json",
        lambda _: {
            "schema_version": 1,
            "enabled": True,
            "target": "telegram:123",
            "hermes": "/usr/bin/hermes",
            "not_before": "2020-01-01T00:00:00Z",
        },
    )

    def fail():
        try:
            raise subprocess.TimeoutExpired(["gh", "api", "SECRET_ARGV_VALUE"], 20)
        except subprocess.TimeoutExpired as exc:
            raise ReviewError("SECRET_EXCEPTION_MESSAGE") from exc

    monkeypatch.setattr(app.results, "private", fail)
    with pytest.raises(SystemExit) as caught:
        notifications.main()
    assert caught.value.code == 1
    output = capsys.readouterr()
    assert "SECRET_" not in output.out + output.err
    summary = json.loads(output.err)
    assert summary["stage"] == "destination_visibility"
    assert summary["diagnostic_id"]


def test_command_error_references_private_stderr_without_leaking_it(tmp_path):
    with diagnostics.session(tmp_path, "notifier"):
        diagnostics.checkpoint("destination_visibility")
        with pytest.raises(ReviewError) as caught:
            command(
                [
                    sys.executable,
                    "-c",
                    "import sys; sys.stderr.write('HTTP 403 SECRET_OUTPUT'); sys.exit(9)",
                ]
            )
    assert "SECRET_OUTPUT" not in str(caught.value)
    reference = str(caught.value).split("diagnostic=")[1]
    data = json.loads((tmp_path / "incidents" / reference / "incident.json").read_text())
    assert data["http_status"] == 403
    assert data["stage"] == "destination_visibility"
    assert "SECRET_OUTPUT" in (tmp_path / "incidents" / reference / "stderr.log").read_text()


def test_provider_error_body_is_private_and_no_extra_request_is_dispatched(
    config_data, tmp_path, monkeypatch
):
    transport = OpenRouter(Config(config_data))
    monkeypatch.setattr("repo_review.transport.credential", lambda _: "sk-or-SECRET_AUTHORIZATION")
    requests = []

    def fail(request, timeout):
        requests.append(request)
        raise urllib.error.HTTPError(
            request.full_url,
            429,
            "rate limit",
            {"Retry-After": "17", "X-Request-ID": "request-123"},
            io.BytesIO(b'{"error":"provider-specific SECRET_RESPONSE detail"}'),
        )

    monkeypatch.setattr(transport.opener, "open", fail)
    with diagnostics.session(tmp_path, "review"):
        with pytest.raises(ProviderFailure) as caught:
            transport._request("/key")
    error = caught.value
    assert error.status == 429 and error.retry_after == 17
    assert len(requests) == 1
    assert "SECRET_RESPONSE" not in str(error)
    folder = tmp_path / "incidents" / error.diagnostic_id
    assert "SECRET_RESPONSE" in (folder / "stderr.log").read_text()
    data = json.loads((folder / "incident.json").read_text())
    assert data["response_request_id"] == "request-123"
    assert data["endpoint"] == "/key"
    assert all(
        "SECRET_AUTHORIZATION" not in p.read_text() for p in tmp_path.rglob("*") if p.is_file()
    )


def test_model_failures_keep_per_attempt_validation_evidence_and_existing_limits(app):
    app.transport.bad_output = True
    run = app.submit("sample", trigger_id="observability-test")
    app.work()
    assert app.state.run(run["id"])["status"] == "incomplete"
    assert len(app.state.calls(run["id"])) == 18
    root = app.config.state / "diagnostics/incidents"
    evidence = [json.loads(p.read_text()) for p in root.glob("*/incident.json")]
    validations = [e for e in evidence if e["label"] == "model_validation"]
    assert len(validations) == 18
    assert {e["attempt"] for e in validations} == {1, 2}
    assert all(e["call_id"] and e["job_id"] and e["correlation"] == run["id"] for e in validations)
    assert not list(app.config.results.rglob("*.log"))


def test_incomplete_notice_reports_bounded_checks_and_references_not_raw_errors(app):
    run = app.submit("sample", trigger_id="nightly:observability")
    app.work()
    run = app.state.run(run["id"])
    run["status"] = "incomplete"
    app.state.save_run(run)
    for job in app.state.jobs(run["id"]):
        job.update(
            status="failed",
            error="invalid_output_after_repair",
            attempts=2,
            validation_error="SECRET_MODEL_TEXT",
            diagnostic_id="20261216T200000Z-0123456789ab",
        )
        app.state.save_job(job)
    notifier = Notifications(
        app,
        {
            "schema_version": 1,
            "enabled": True,
            "target": "telegram:123",
            "hermes": "/usr/bin/hermes",
            "not_before": "2020-01-01T00:00:00Z",
        },
    )
    text = notifier.text(run)
    assert text.count("Failed check:") == 3
    assert "additional failed checks" in text
    assert "20261216T200000Z-0123456789ab" in text
    assert "SECRET_MODEL_TEXT" not in text
    assert len(text) < 4096
