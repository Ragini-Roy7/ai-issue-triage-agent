import os
import time
from typing import Any

import httpx

DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_WRITE_TIMEOUT = 5.0
DEFAULT_POOL_TIMEOUT = 5.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_SECONDS = 0.5

_TRANSIENT_HTTP_STATUS_CODES = {500, 502, 503, 504}


def _error_result(
    error_type: str,
    message: str,
    *,
    status_code: int | None = None,
    retryable: bool = False,
    attempts: int = 1,
    retry_after: int | None = None,
    rate_limit_reset: int | None = None,
) -> dict[str, Any]:
    """Build a predictable, non-sensitive error dictionary for callers and tests."""
    result: dict[str, Any] = {
        "status": "error",
        "error_type": error_type,
        "error": message,
        "status_code": status_code,
        "retryable": retryable,
        "attempts": attempts,
    }
    if retry_after is not None:
        result["retry_after"] = retry_after
    if rate_limit_reset is not None:
        result["rate_limit_reset"] = rate_limit_reset
    return result


def _validate_issue_params(owner: str, repo: str, issue_number: int) -> str | None:
    """Validate GitHub issue lookup arguments before sending a network request."""
    if not isinstance(owner, str) or not owner.strip() or "/" in owner or any(c.isspace() for c in owner):
        return "Invalid repository owner: expected a non-empty GitHub username or organization."
    if not isinstance(repo, str) or not repo.strip() or "/" in repo or any(c.isspace() for c in repo):
        return "Invalid repository name: expected a non-empty GitHub repository name."
    if isinstance(issue_number, bool) or not isinstance(issue_number, int) or issue_number <= 0:
        return "Invalid issue_number: expected a positive integer."
    return None


def _build_headers() -> dict[str, str]:
    """Build GitHub REST API headers without exposing credentials outside the client."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-issue-triage-agent",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _parse_int_header(headers: httpx.Headers, header_name: str) -> int | None:
    """Parse a non-negative integer header value if present and valid."""
    raw = headers.get(header_name)
    if raw is None:
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        return None
    return value if value >= 0 else None


def _extract_api_message(response: httpx.Response) -> str:
    """Safely extract GitHub's JSON 'message' field for classification only."""
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict) and isinstance(payload.get("message"), str):
        return payload["message"]
    return ""


def _is_rate_limit_403(response: httpx.Response) -> bool:
    """Distinguish GitHub 403 rate-limit responses from permission/access errors."""
    if response.headers.get("x-ratelimit-remaining") == "0":
        return True
    if "retry-after" in response.headers:
        return True
    api_message = _extract_api_message(response).lower()
    return "rate limit" in api_message


def _classify_http_error(response: httpx.Response, attempts: int) -> dict[str, Any]:
    """Map non-200 HTTP responses to distinct, safe failure categories."""
    status = response.status_code
    retry_after = _parse_int_header(response.headers, "retry-after")
    rate_limit_reset = _parse_int_header(response.headers, "x-ratelimit-reset")

    if status == 404:
        return _error_result(
            "not_found",
            (
                "GitHub issue could not be found or accessed (HTTP 404); "
                "the repository or issue may not exist or access may be restricted."
            ),
            status_code=status,
            retryable=False,
            attempts=attempts,
        )
    if status == 401:
        return _error_result(
            "authentication_error",
            "GitHub API authentication failed (HTTP 401): credentials are missing, invalid, or rejected.",
            status_code=status,
            retryable=False,
            attempts=attempts,
        )
    if status == 403:
        if _is_rate_limit_403(response):
            return _error_result(
                "rate_limited",
                "GitHub API rate limit exceeded (HTTP 403). Wait before making additional requests.",
                status_code=status,
                retryable=False,
                attempts=attempts,
                retry_after=retry_after,
                rate_limit_reset=rate_limit_reset,
            )
        return _error_result(
            "forbidden",
            "GitHub API access forbidden (HTTP 403): insufficient permissions or restricted resource.",
            status_code=status,
            retryable=False,
            attempts=attempts,
        )
    if status == 429:
        # Do not auto-retry 429s in a tight loop, which worsens rate-limit pressure.
        return _error_result(
            "rate_limited",
            "GitHub API rate limit exceeded (HTTP 429). Wait before making additional requests.",
            status_code=status,
            retryable=False,
            attempts=attempts,
            retry_after=retry_after,
            rate_limit_reset=rate_limit_reset,
        )
    if status in _TRANSIENT_HTTP_STATUS_CODES or 500 <= status < 600:
        return _error_result(
            "server_error",
            f"GitHub API transient server error (HTTP {status}).",
            status_code=status,
            retryable=True,
            attempts=attempts,
        )

    error_type = "client_error" if 400 <= status < 500 else "http_error"
    return _error_result(
        error_type,
        f"GitHub API request failed with HTTP status {status}.",
        status_code=status,
        retryable=False,
        attempts=attempts,
    )


def _parse_issue_response(response: httpx.Response, attempts: int) -> dict[str, Any]:
    """Validate and normalize a successful GitHub issue API JSON response."""
    try:
        issue = response.json()
    except ValueError:
        return _error_result(
            "invalid_response",
            "GitHub API returned invalid JSON for the issue response.",
            status_code=response.status_code,
            retryable=False,
            attempts=attempts,
        )

    if not isinstance(issue, dict):
        return _error_result(
            "invalid_response",
            "GitHub API returned an unexpected non-object issue payload.",
            status_code=response.status_code,
            retryable=False,
            attempts=attempts,
        )

    number = issue.get("number")
    title = issue.get("title")
    state = issue.get("state")
    if (
        isinstance(number, bool)
        or not isinstance(number, int)
        or not isinstance(title, str)
        or not isinstance(state, str)
    ):
        return _error_result(
            "invalid_response",
            "GitHub API response is missing required issue fields.",
            status_code=response.status_code,
            retryable=False,
            attempts=attempts,
        )

    user = issue.get("user")
    author = user.get("login") if isinstance(user, dict) and isinstance(user.get("login"), str) else None
    comments = issue.get("comments", 0)
    if isinstance(comments, bool) or not isinstance(comments, int):
        comments = 0

    return {
        "status": "ok",
        "number": number,
        "title": title,
        "body": issue.get("body") if isinstance(issue.get("body"), str) else None,
        "state": state,
        "author": author,
        "comments": comments,
    }


def fetch_github_issue(
    owner: str,
    repo: str,
    issue_number: int,
    *,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
    read_timeout: float = DEFAULT_READ_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch a GitHub issue with explicit timeouts, transient retries, and structured error handling."""
    validation_error = _validate_issue_params(owner, repo, issue_number)
    if validation_error is not None:
        return _error_result("validation_error", validation_error, retryable=False, attempts=0)

    url = f"https://api.github.com/repos/{owner.strip()}/{repo.strip()}/issues/{issue_number}"
    timeout = httpx.Timeout(
        connect=connect_timeout,
        read=read_timeout,
        write=DEFAULT_WRITE_TIMEOUT,
        pool=DEFAULT_POOL_TIMEOUT,
    )
    headers = _build_headers()
    total_attempts = max(1, max_retries + 1)

    client_kwargs: dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for attempt in range(1, total_attempts + 1):
            try:
                response = client.get(url, headers=headers)
            except httpx.TimeoutException:
                result = _error_result(
                    "timeout",
                    "GitHub API request timed out while connecting or reading the response.",
                    retryable=True,
                    attempts=attempt,
                )
            except httpx.RequestError as exc:
                result = _error_result(
                    "network_error",
                    f"Network error while contacting GitHub API ({type(exc).__name__}).",
                    retryable=True,
                    attempts=attempt,
                )
            else:
                if response.status_code == 200:
                    return _parse_issue_response(response, attempt)
                result = _classify_http_error(response, attempt)

            if not result["retryable"] or attempt >= total_attempts:
                return result

            if backoff_seconds > 0:
                time.sleep(backoff_seconds * (2 ** (attempt - 1)))

    return _error_result("unknown_error", "GitHub API request failed unexpectedly.", attempts=total_attempts)


def get_github_issue(owner: str, repo: str, issue_number: int) -> dict[str, Any]:
    """Fetch a GitHub issue and return structured issue details or a classified error."""
    return fetch_github_issue(owner, repo, issue_number)
