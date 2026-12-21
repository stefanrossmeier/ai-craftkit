import pytest

from repo_review.config import Config
from repo_review.notifications import Notifications
from repo_review.transport import OpenRouter, ProviderFailure


@pytest.mark.parametrize(
    ("supported", "mode"),
    [
        ([], None),
        (["response_format"], "json_object"),
        (["response_format", "structured_outputs"], "json_schema"),
    ],
)
def test_json_mode_does_not_claim_json_schema_support(config_data, monkeypatch, supported, mode):
    transport = OpenRouter(Config(config_data))
    model = config_data["models"]["verifier_b"]
    transport.catalog = {model: {"supported_parameters": supported}}
    bodies = []

    def request(path, body, **kwargs):
        bodies.append(body)
        return {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}

    monkeypatch.setattr(transport, "_request", request)
    result = transport.complete(model, [], {"type": "object"})
    assert len(bodies) == 1
    assert bodies[0].get("response_format", {}).get("type") == mode
    assert result["inference_parameters"]["structured_output"] == (mode == "json_schema")
    assert result["inference_parameters"]["response_format"] == mode
    if mode == "json_object":
        assert bodies[0]["response_format"] == {"type": "json_object"}
    if mode == "json_schema":
        assert bodies[0]["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_rejected_request_stops_run_and_preserves_provider_evidence(app, status):
    def fail(*args, **kwargs):
        raise ProviderFailure(status, diagnostic_id="20261221T080000Z-0123456789ab")

    app.transport.complete = fail
    run = app.submit("sample")
    app.work()
    assert app.state.run(run["id"])["status"] == "failed"
    calls = app.state.calls(run["id"])
    assert len(calls) == 1 and calls[0]["http_status"] == status
    failed = [j for j in app.state.jobs(run["id"]) if j["status"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["error"] == "provider_request_rejected"
    assert failed[0]["diagnostic_id"] == calls[0]["diagnostic_id"]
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
    text = notifier.text(app.state.run(run["id"]))
    assert f"HTTP {status}" in text
    assert calls[0]["diagnostic_id"] in text
    assert not app.work()["runs"]


@pytest.mark.parametrize("status", [408, 409, 429, 503, None])
def test_transient_outage_retries_one_job_then_stops_without_consuming_other_jobs(app, status):
    def fail(*args, **kwargs):
        raise ProviderFailure(status, retry_after=0, ambiguous=status is None)

    app.transport.complete = fail
    run = app.submit("sample")
    app.work()
    assert app.state.run(run["id"])["status"] == "paused_retry"
    app.work()
    assert app.state.run(run["id"])["status"] == "failed"
    calls = app.state.calls(run["id"])
    assert len(calls) == 2
    assert len({c["job_id"] for c in calls}) == 1
    job = next(j for j in app.state.jobs(run["id"]) if j["id"] == calls[-1]["job_id"])
    assert job["error"] == "provider_attempt_bound_reached"
    assert job["attempts"] == 2
    assert not app.work()["runs"]

    # Recover the state left by an older worker after its final provider failure.
    job["status"] = "pending"
    app.state.save_job(job)
    paused = app.state.run(run["id"])
    paused["status"] = "paused_retry"
    app.state.save_run(paused)
    app.work()
    assert app.state.run(run["id"])["status"] == "failed"
    assert len(app.state.calls(run["id"])) == 2
    assert not app.work()["runs"]


def test_rejected_preflight_does_not_create_retry_loop_or_inference_calls(app):
    def fail():
        raise ProviderFailure(401, diagnostic_id="20261221T080000Z-0123456789ab")

    app.transport.preflight = fail
    run = app.submit("sample")
    app.work()
    result = app.state.run(run["id"])
    assert result["status"] == "failed"
    assert result["errors"][-1]["http_status"] == 401
    assert result["errors"][-1]["diagnostic_id"]
    assert not app.state.calls(run["id"])
    assert not app.work()["runs"]
