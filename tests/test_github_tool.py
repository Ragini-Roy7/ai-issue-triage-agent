import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import httpx


def _load_github_module():
    """Import my_agent.tools.github, falling back to direct file load if google-adk is absent."""
    try:
        from my_agent.tools import github as module

        return module
    except ModuleNotFoundError as exc:
        if exc.name != "google.adk":
            raise
        module_path = Path(__file__).resolve().parents[1] / "my_agent" / "tools" / "github.py"
        spec = importlib.util.spec_from_file_location("github_tool_under_test", module_path)
        module = importlib.util.module_from_spec(spec)
        assert spec is not None and spec.loader is not None
        spec.loader.exec_module(module)
        return module


github = _load_github_module()


def _make_transport(handler):
    """Create an httpx.MockTransport from a request handler."""
    return httpx.MockTransport(handler)


def test_fetch_github_issue_success():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "number": 42,
                "title": "Fix timeout handling",
                "body": "Detailed issue body",
                "state": "open",
                "user": {"login": "octocat"},
                "comments": 3,
            },
        )

    result = github.fetch_github_issue(
        "Ragini-Roy7",
        "ai-issue-triage-agent",
        42,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert result == {
        "status": "ok",
        "number": 42,
        "title": "Fix timeout handling",
        "body": "Detailed issue body",
        "state": "open",
        "author": "octocat",
        "comments": 3,
    }
    assert captured["url"] == "https://api.github.com/repos/Ragini-Roy7/ai-issue-triage-agent/issues/42"
    assert captured["headers"]["accept"] == "application/vnd.github+json"


def test_fetch_github_issue_handles_null_user():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "number": 7,
                "title": "Ghost author issue",
                "body": None,
                "state": "closed",
                "user": None,
                "comments": 0,
            },
        )

    result = github.fetch_github_issue(
        "owner",
        "repo",
        7,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert result["status"] == "ok"
    assert result["author"] is None
    assert result["body"] is None


def test_validation_errors_make_no_requests():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    for bad_args in [
        ("", "repo", 1),
        ("owner/bad", "repo", 1),
        ("owner", "", 1),
        ("owner", "repo/bad", 1),
        ("owner", "repo", 0),
        ("owner", "repo", -5),
        ("owner", "repo", True),
    ]:
        result = github.fetch_github_issue(
            *bad_args,
            backoff_seconds=0,
            transport=_make_transport(handler),
        )
        assert result["status"] == "error"
        assert result["error_type"] == "validation_error"
        assert result["attempts"] == 0
        assert result["retryable"] is False

    assert called is False


def test_404_not_found_or_inaccessible_not_retried():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, json={"message": "Not Found"})

    result = github.fetch_github_issue(
        "owner",
        "private-or-missing",
        99,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert calls == 1
    assert result["status"] == "error"
    assert result["error_type"] == "not_found"
    assert result["status_code"] == 404
    assert result["retryable"] is False
    assert "found or accessed" in result["error"].lower()


def test_401_auth_failure_does_not_expose_token(monkeypatch):
    secret_token = "ghp_secret_token_should_never_appear"
    monkeypatch.setenv("GITHUB_TOKEN", secret_token)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers.get("authorization") == f"Bearer {secret_token}"
        return httpx.Response(401, json={"message": f"Bad credentials for {secret_token}"})

    result = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    serialized = json.dumps(result)
    assert calls == 1
    assert result["status"] == "error"
    assert result["error_type"] == "authentication_error"
    assert result["status_code"] == 401
    assert result["retryable"] is False
    assert secret_token not in serialized
    assert "authorization" not in serialized.lower()
    assert "bearer" not in serialized.lower()


def test_403_distinguishes_forbidden_from_rate_limit():
    def forbidden_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"x-ratelimit-remaining": "59"},
            json={"message": "Resource not accessible by integration"},
        )

    forbidden_result = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(forbidden_handler),
    )
    assert forbidden_result["error_type"] == "forbidden"
    assert forbidden_result["status_code"] == 403
    assert forbidden_result["attempts"] == 1
    assert forbidden_result["retryable"] is False

    def rate_limit_header_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"},
            json={"message": "API rate limit exceeded"},
        )

    rate_result = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(rate_limit_header_handler),
    )
    assert rate_result["error_type"] == "rate_limited"
    assert rate_result["status_code"] == 403
    assert rate_result["rate_limit_reset"] == 1700000000
    assert rate_result["attempts"] == 1
    assert rate_result["retryable"] is False

    def secondary_rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"retry-after": "60"},
            json={"message": "You have exceeded a secondary rate limit."},
        )

    secondary_result = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(secondary_rate_limit_handler),
    )
    assert secondary_result["error_type"] == "rate_limited"
    assert secondary_result["retry_after"] == 60
    assert secondary_result["attempts"] == 1


def test_429_rate_limited_not_retried():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            429,
            headers={"retry-after": "120"},
            json={"message": "Too many requests"},
        )

    result = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert calls == 1
    assert result["status"] == "error"
    assert result["error_type"] == "rate_limited"
    assert result["status_code"] == 429
    assert result["retry_after"] == 120
    assert result["retryable"] is False


def test_retries_transient_5xx_then_succeeds():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503, json={"message": "Service Unavailable"})
        return httpx.Response(
            200,
            json={
                "number": 5,
                "title": "Recovered",
                "body": "Worked on retry",
                "state": "open",
                "user": {"login": "dev"},
                "comments": 1,
            },
        )

    result = github.fetch_github_issue(
        "owner",
        "repo",
        5,
        max_retries=2,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert calls == 3
    assert result["status"] == "ok"
    assert result["number"] == 5


def test_5xx_exhausts_retries_and_returns_server_error():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(502, json={"message": "Bad Gateway"})

    result = github.fetch_github_issue(
        "owner",
        "repo",
        5,
        max_retries=2,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert calls == 3
    assert result["status"] == "error"
    assert result["error_type"] == "server_error"
    assert result["status_code"] == 502
    assert result["retryable"] is True
    assert result["attempts"] == 3


def test_timeout_retries_and_recovers_or_fails():
    calls = 0

    def recover_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("read timed out", request=request)
        return httpx.Response(
            200,
            json={
                "number": 8,
                "title": "Recovered after timeout",
                "body": "",
                "state": "open",
                "user": {"login": "dev"},
                "comments": 0,
            },
        )

    recovered = github.fetch_github_issue(
        "owner",
        "repo",
        8,
        max_retries=2,
        backoff_seconds=0,
        transport=_make_transport(recover_handler),
    )
    assert calls == 2
    assert recovered["status"] == "ok"

    fail_calls = 0

    def always_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal fail_calls
        fail_calls += 1
        raise httpx.ConnectTimeout("connect timed out", request=request)

    failed = github.fetch_github_issue(
        "owner",
        "repo",
        8,
        max_retries=2,
        backoff_seconds=0,
        transport=_make_transport(always_timeout),
    )
    assert fail_calls == 3
    assert failed["status"] == "error"
    assert failed["error_type"] == "timeout"
    assert failed["retryable"] is True
    assert failed["attempts"] == 3


def test_network_error_does_not_leak_exception_text():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-proxy-token-xyz", request=request)

    result = github.fetch_github_issue(
        "owner",
        "repo",
        10,
        max_retries=1,
        backoff_seconds=0,
        transport=_make_transport(handler),
    )

    assert result["status"] == "error"
    assert result["error_type"] == "network_error"
    assert result["retryable"] is True
    assert result["attempts"] == 2
    assert "secret-proxy-token-xyz" not in json.dumps(result)


def test_invalid_json_and_malformed_payloads_not_retried():
    bad_json_calls = 0

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        nonlocal bad_json_calls
        bad_json_calls += 1
        return httpx.Response(200, content=b"<html>not json</html>")

    bad_json = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(bad_json_handler),
    )
    assert bad_json_calls == 1
    assert bad_json["error_type"] == "invalid_response"
    assert bad_json["retryable"] is False

    missing_fields = github.fetch_github_issue(
        "owner",
        "repo",
        1,
        backoff_seconds=0,
        transport=_make_transport(lambda req: httpx.Response(200, json={"unexpected": "shape"})),
    )
    assert missing_fields["error_type"] == "invalid_response"
    assert missing_fields["retryable"] is False


def test_get_github_issue_configures_explicit_timeouts_and_sleeps_on_retry():
    captured_timeouts = []

    class FakeClient:
        def __init__(self, *, timeout):
            captured_timeouts.append(timeout)
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url, headers=None):
            self.calls += 1
            if self.calls == 1:
                raise httpx.ReadTimeout("timed out")
            return httpx.Response(
                200,
                json={
                    "number": 12,
                    "title": "Public entrypoint works",
                    "body": "ok",
                    "state": "open",
                    "user": {"login": "alice"},
                    "comments": 2,
                },
            )

    with (
        patch.object(github.httpx, "Client", FakeClient),
        patch.object(github.time, "sleep") as sleep_mock,
    ):
        result = github.get_github_issue("owner", "repo", 12)

    assert result["status"] == "ok"
    assert result["number"] == 12
    assert len(captured_timeouts) == 1
    assert captured_timeouts[0].connect == github.DEFAULT_CONNECT_TIMEOUT
    assert captured_timeouts[0].read == github.DEFAULT_READ_TIMEOUT
    sleep_mock.assert_called_once_with(github.DEFAULT_BACKOFF_SECONDS)
