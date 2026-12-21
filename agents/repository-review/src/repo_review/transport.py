"""One observable HTTP dispatch per admitted call. No SDK retries or redirects."""

import json
import os
import signal
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import __version__, diagnostics
from .util import ReviewError


class ProviderFailure(ReviewError):
    def __init__(self, status=None, *, ambiguous=False, retry_after=30, diagnostic_id=None):
        self.status = status
        self.ambiguous = ambiguous
        self.retry_after = retry_after
        self.diagnostic_id = diagnostic_id
        self.retryable = not (
            isinstance(status, int) and 400 <= status < 500 and status not in (408, 409, 429)
        )
        suffix = f"; diagnostic={diagnostic_id}" if diagnostic_id else ""
        super().__init__(
            "Provider request failed" + (f" (HTTP {status})" if status else "") + suffix
        )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@contextmanager
def request_deadline(seconds):
    """Bound the entire HTTP exchange, including trickling keep-alive bytes."""
    if (
        not hasattr(signal, "setitimer")
        or threading.current_thread() is not threading.main_thread()
    ):
        raise ReviewError(
            "Bounded HTTP transport requires a POSIX main process; use the JSON adapter"
        )
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise ReviewError("An existing alarm owns this process; run the JSON adapter separately")
    previous = signal.getsignal(signal.SIGALRM)

    def expired(*_):
        raise TimeoutError("HTTP elapsed-time deadline exceeded")

    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def credential(reference):
    kind = reference["kind"]
    var = reference.get("variable", "OPENROUTER_API_KEY")
    if kind == "environment":
        value = os.environ.get(var, "")
    elif kind == "file":
        value = Path(reference["path"]).expanduser().read_text().strip()
    else:
        values = {}
        for line in Path(reference["path"]).expanduser().read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, val = line.removeprefix("export ").split("=", 1)
                values[key.strip()] = val.strip().strip("\"'")
        value = values.get(var, "")
    if not value.startswith("sk-or-") or any(c.isspace() for c in value):
        raise ReviewError("OpenRouter credential reference unavailable or invalid")
    return value


class OpenRouter:
    def __init__(self, config):
        self.config = config
        self.opener = urllib.request.build_opener(NoRedirect)
        self.catalog = {}

    def _request(self, path, body=None, *, timeout=30):
        headers = {
            "Authorization": "Bearer " + credential(self.config.transport["credential"]),
            "Content-Type": "application/json",
            "User-Agent": "ai-craftkit-review/" + __version__,
        }
        request = urllib.request.Request(
            "https://openrouter.ai/api/v1" + path,
            data=None if body is None else json.dumps(body).encode(),
            headers=headers,
        )
        try:
            with request_deadline(timeout), self.opener.open(request, timeout=timeout) as response:
                raw = response.read(8_000_001)
                if len(raw) > 8_000_000:
                    raise ProviderFailure(ambiguous=True)
                data = json.loads(raw)
                if "error" in data:
                    reference = diagnostics.failure(
                        "provider_error_response", stderr=raw, endpoint=path
                    )
                    raise ProviderFailure(
                        data["error"].get("code"), ambiguous=True, diagnostic_id=reference
                    )
                return data
        except urllib.error.HTTPError as exc:
            retry = exc.headers.get("Retry-After", "30")
            error_body = None
            # Consume only this failed response, never dispatch another diagnostic HTTP call.
            try:
                with request_deadline(min(timeout, 5)):
                    error_body = exc.read(diagnostics.RAW_LIMIT)
            except Exception:
                pass
            reference = diagnostics.failure(
                "provider_http",
                stderr=error_body,
                http_status=exc.code,
                endpoint=path,
                retry_after=retry[:30],
                response_request_id=exc.headers.get("X-Request-ID", "")[:200],
            )
            raise ProviderFailure(
                exc.code,
                retry_after=min(int(retry) if retry.isdigit() else 30, 3600),
                diagnostic_id=reference,
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            reference = diagnostics.failure("provider_transport", exception=exc, endpoint=path)
            raise ProviderFailure(ambiguous=body is not None, diagnostic_id=reference) from None

    def quota(self):
        data = self._request("/key").get("data", {})
        if isinstance(data.get("limit_remaining"), (int, float)) and data["limit_remaining"] < 0:
            raise ReviewError("Provider account balance below zero")
        return data.get("free_model_daily_requests", {})

    def preflight(self):
        data = self._request("/models")
        self.catalog = {m["id"]: m for m in data["data"]}
        for model in set(self.config.models.values()):
            entry = self.catalog.get(model)
            if not entry or not model.endswith(":free"):
                raise ReviewError("Configured free model is absent from live catalog")
            try:
                pricing = entry["pricing"]
                if any(Decimal(str(pricing.get(k, "NaN"))) != 0 for k in ("prompt", "completion")):
                    raise ReviewError("Configured model no longer has zero token pricing")
                if any(
                    Decimal(str(v)) > 0
                    for k, v in pricing.items()
                    if k not in ("prompt", "completion")
                ):
                    raise ReviewError("Model lists additional fees")
            except (InvalidOperation, KeyError):
                raise ReviewError("Model pricing cannot be verified") from None
        return {
            m: {
                k: self.catalog[m].get(k)
                for k in ("id", "pricing", "context_length", "supported_parameters", "reasoning")
            }
            for m in set(self.config.models.values())
        }

    def complete(self, model, messages, contract, *, smoke=False):
        if model not in self.catalog:
            raise ReviewError("Model was not preflighted")
        supported = self.catalog[model].get("supported_parameters", [])
        body = {
            "model": model,
            "messages": messages,
            "max_tokens": 256 if smoke else int(self.config.limits["output_tokens"]),
            "temperature": 0.1,
            "provider": {"allow_fallbacks": False, "require_parameters": True},
        }
        if "reasoning" in supported:
            body["reasoning"] = {"enabled": False}
            properties = contract.get("properties", {})
            budget = int(
                self.config.limits[
                    "verifier_reasoning_tokens"
                    if "verdicts" in properties
                    else "discovery_reasoning_tokens"
                ]
            )
            if (
                not smoke
                and ("verdicts" in properties or "candidates" in properties)
                and budget
                and self.catalog[model].get("reasoning", {}).get("supports_max_tokens") is True
            ):
                body["reasoning"] = {
                    "enabled": True,
                    "max_tokens": min(
                        budget, max(1, int(self.config.limits["output_tokens"]) // 3)
                    ),
                    "exclude": True,
                }
        if "response_format" in supported and "structured_outputs" in supported:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "repository_review",
                    "strict": True,
                    "schema": contract,
                },
            }
        elif "response_format" in supported:
            # JSON mode does not imply provider-enforced JSON Schema support.
            # The engine still validates the full contract and source evidence.
            body["response_format"] = {"type": "json_object"}
        result = self._request(
            "/chat/completions", body, timeout=self.config.limits["timeout_seconds"]
        )
        try:
            choice = result["choices"][0]
            text = choice["message"]["content"]
            if not isinstance(text, str) or choice.get("finish_reason") not in ("stop", "end_turn"):
                raise ValueError
            usage = result.get("usage", {})
            return {
                "text": text,
                "receipt": result.get("id"),
                "model_resolved": result.get("model"),
                "provider": result.get("provider"),
                "usage": usage,
                "cost_usd": usage.get("cost"),
                "finish_reason": choice.get("finish_reason"),
                "inference_parameters": {
                    "max_tokens": body["max_tokens"],
                    "reasoning": body.get("reasoning"),
                    "structured_output": body.get("response_format", {}).get("type")
                    == "json_schema",
                    "response_format": body.get("response_format", {}).get("type"),
                },
            }
        except (IndexError, KeyError, TypeError, ValueError):
            raise ProviderFailure(ambiguous=True) from None
