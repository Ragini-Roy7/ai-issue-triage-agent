import base64
import binascii
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import httpx


_API_URL = "https://api.github.com"
_REQUEST_TIMEOUT = 10.0
_MAX_RETRIES = 2
_MAX_RETRY_DELAY = 2.0
_MAX_PAGE_SIZE = 100
_MAX_TREE_ENTRIES = 500
_MAX_FILE_CHARACTERS = 20_000
_REPOSITORY_PART = re.compile(r"^[A-Za-z0-9_.-]+$")


class GitHubAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code

    def as_result(self) -> dict[str, Any]:
        result: dict[str, Any] = {"error": str(self)}
        if self.status_code is not None:
            result["status_code"] = self.status_code
        return result


def _validate_repository(owner: str, repo: str) -> str | None:
    if not isinstance(owner, str) or not _REPOSITORY_PART.fullmatch(owner):
        return "owner must be a valid GitHub account name."
    if owner in {".", ".."}:
        return "owner must be a valid GitHub account name."
    if not isinstance(repo, str) or not _REPOSITORY_PART.fullmatch(repo):
        return "repo must be a valid GitHub repository name."
    if repo in {".", ".."}:
        return "repo must be a valid GitHub repository name."
    return None


def _validate_pagination(page: int, per_page: int) -> str | None:
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        return "page must be a positive integer."
    if (
        not isinstance(per_page, int)
        or isinstance(per_page, bool)
        or not 1 <= per_page <= _MAX_PAGE_SIZE
    ):
        return f"per_page must be between 1 and {_MAX_PAGE_SIZE}."
    return None


def _repo_path(owner: str, repo: str, endpoint: str) -> str:
    path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
    return f"{path}/{endpoint}" if endpoint else path


def _retry_after_seconds(response: httpx.Response) -> float | None:
    retry_after = response.headers.get("Retry-After")
    if retry_after is None:
        return None

    try:
        return max(0.0, float(retry_after))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(retry_after)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def _is_rate_limited(response: httpx.Response) -> bool:
    return response.status_code == 429 or (
        response.status_code == 403
        and (
            response.headers.get("X-RateLimit-Remaining") == "0"
            or "rate limit" in response.text.lower()
        )
    )


def _retry_delay(
    response: httpx.Response, attempt: int
) -> float | None:
    if _is_rate_limited(response):
        retry_after = _retry_after_seconds(response)
        delay = retry_after if retry_after is not None else 0.1 * (2**attempt)
        if attempt < _MAX_RETRIES and delay <= _MAX_RETRY_DELAY:
            return delay
        reset_at = response.headers.get("X-RateLimit-Reset")
        message = "GitHub API rate limit exceeded."
        if reset_at:
            message += f" Rate limit reset timestamp: {reset_at}."
        raise GitHubAPIError(message, response.status_code)

    if 500 <= response.status_code <= 599:
        if attempt < _MAX_RETRIES:
            return 0.1 * (2**attempt)
        raise GitHubAPIError(
            "GitHub API returned a server error after retries.",
            response.status_code,
        )
    return None


def _raise_for_status(response: httpx.Response) -> None:
    if 200 <= response.status_code < 300:
        return
    try:
        error_payload = response.json()
    except ValueError:
        error_payload = {}
    message = (
        error_payload.get("message")
        if isinstance(error_payload, dict)
        else None
    )
    detail = f": {message}" if message else ""
    raise GitHubAPIError(
        f"GitHub API request failed with status {response.status_code}{detail}",
        response.status_code,
    )


def _request_response(
    path: str, params: dict[str, Any] | None = None
) -> httpx.Response:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-issue-triage-agent",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url = f"{_API_URL}{path}"
    for attempt in range(_MAX_RETRIES + 1):
        try:
            response = httpx.get(
                url,
                headers=headers,
                params=params,
                timeout=_REQUEST_TIMEOUT,
            )
        except httpx.RequestError as error:
            if attempt < _MAX_RETRIES:
                time.sleep(0.1 * (2**attempt))
                continue
            raise GitHubAPIError(
                "GitHub API request failed after retries due to a network error."
            ) from error

        delay = _retry_delay(response, attempt)
        if delay is not None:
            time.sleep(delay)
            continue
        _raise_for_status(response)
        return response

    raise GitHubAPIError("GitHub API request failed after retries.")


def _request_json(
    path: str, params: dict[str, Any] | None = None
) -> tuple[httpx.Response, Any]:
    response = _request_response(path, params)
    try:
        payload = response.json()
    except ValueError as error:
        raise GitHubAPIError(
            "GitHub API returned invalid JSON.", response.status_code
        ) from error
    return response, payload


def _pagination_result(
    response: httpx.Response, page: int, per_page: int
) -> dict[str, Any]:
    next_link = response.links.get("next", {}).get("url")
    next_page = None
    if next_link:
        values = parse_qs(urlparse(next_link).query).get("page")
        if values:
            try:
                next_page = int(values[0])
            except ValueError:
                next_page = page + 1
        else:
            next_page = page + 1

    return {
        "page": page,
        "per_page": per_page,
        "has_next_page": next_page is not None,
        "next_page": next_page,
    }


def _decode_file_content(encoded_content: Any) -> tuple[str | None, str | None]:
    if not isinstance(encoded_content, str):
        return None, "GitHub did not return file content; the file may exceed the Contents API size limit."
    try:
        content_bytes = base64.b64decode(
            "".join(encoded_content.split()), validate=True
        )
        return content_bytes.decode("utf-8"), None
    except (binascii.Error, UnicodeDecodeError) as error:
        return None, f"Could not decode repository file as UTF-8 text: {error}"


def _commit_summary(item: dict[str, Any]) -> dict[str, Any]:
    commit = item.get("commit") or {}
    if not isinstance(commit, dict):
        commit = {}
    commit_author = commit.get("author") or {}
    if not isinstance(commit_author, dict):
        commit_author = {}
    author = item.get("author") or {}
    name = author.get("login") if isinstance(author, dict) else None
    if not name and isinstance(commit_author, dict):
        name = commit_author.get("name")
    return {
        "sha": item.get("sha"),
        "message": commit.get("message"),
        "author": name,
        "date": commit_author.get("date"),
        "html_url": item.get("html_url"),
    }


def _repository_error(owner: str, repo: str) -> dict[str, str] | None:
    error = _validate_repository(owner, repo)
    return {"error": error} if error else None


def get_github_issue(owner: str, repo: str, issue_number: int) -> dict[str, Any]:
    """Fetch a GitHub issue's key fields for analysis."""
    error = _repository_error(owner, repo)
    if error:
        return error
    if (
        not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number < 1
    ):
        return {"error": "issue_number must be a positive integer."}

    path = _repo_path(owner, repo, f"issues/{issue_number}")
    try:
        _, issue = _request_json(path)
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(issue, dict):
        return {"error": "GitHub API returned an invalid issue response."}

    user = issue.get("user") or {}
    labels = issue.get("labels") or []
    return {
        "number": issue.get("number"),
        "title": issue.get("title"),
        "body": issue.get("body"),
        "state": issue.get("state"),
        "author": user.get("login") if isinstance(user, dict) else None,
        "comments": issue.get("comments"),
        "labels": [
            label.get("name")
            for label in labels
            if isinstance(label, dict) and label.get("name")
        ],
        "html_url": issue.get("html_url"),
    }


def get_issue_comments(
    owner: str,
    repo: str,
    issue_number: int,
    page: int = 1,
    per_page: int = 30,
) -> dict[str, Any]:
    """Fetch one bounded page of comments for a GitHub issue."""
    error = _repository_error(owner, repo)
    if error:
        return error
    if (
        not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number < 1
    ):
        return {"error": "issue_number must be a positive integer."}
    error_message = _validate_pagination(page, per_page)
    if error_message:
        return {"error": error_message}

    path = _repo_path(owner, repo, f"issues/{issue_number}/comments")
    try:
        response, comments = _request_json(
            path, {"page": page, "per_page": per_page}
        )
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(comments, list):
        return {"error": "GitHub API returned an invalid comments response."}

    result = []
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        user = comment.get("user") or {}
        result.append(
            {
                "id": comment.get("id"),
                "author": user.get("login") if isinstance(user, dict) else None,
                "body": comment.get("body"),
                "created_at": comment.get("created_at"),
                "updated_at": comment.get("updated_at"),
                "html_url": comment.get("html_url"),
            }
        )
    return {
        "comments": result,
        **_pagination_result(response, page, per_page),
    }


def get_repo_tree(
    owner: str, repo: str, ref: str | None = None
) -> dict[str, Any]:
    """Fetch a bounded list of paths from a repository tree."""
    error = _repository_error(owner, repo)
    if error:
        return error

    try:
        if ref is None:
            _, repository = _request_json(_repo_path(owner, repo, ""))
            if not isinstance(repository, dict) or not repository.get(
                "default_branch"
            ):
                return {"error": "GitHub API response did not include a default branch."}
            ref = repository["default_branch"]
        if not isinstance(ref, str) or not ref.strip():
            return {"error": "ref must not be empty."}
        path = _repo_path(owner, repo, f"git/trees/{quote(ref, safe='')}")
        _, tree = _request_json(path, {"recursive": "1"})
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        return {"error": "GitHub API returned an invalid repository tree response."}

    entries = [
        {
            "path": entry.get("path"),
            "type": entry.get("type"),
            "size": entry.get("size"),
            "sha": entry.get("sha"),
        }
        for entry in tree["tree"][:_MAX_TREE_ENTRIES]
        if isinstance(entry, dict)
    ]
    return {
        "ref": ref,
        "entries": entries,
        "truncated": bool(tree.get("truncated"))
        or len(tree["tree"]) > _MAX_TREE_ENTRIES,
    }


def get_repo_file(
    owner: str, repo: str, path: str, ref: str | None = None
) -> dict[str, Any]:
    """Fetch and decode a bounded text file from a repository."""
    error = _repository_error(owner, repo)
    if error:
        return error
    if not isinstance(path, str):
        return {"error": "path must be a repository-relative file path."}
    if ref is not None and (not isinstance(ref, str) or not ref.strip()):
        return {"error": "ref must not be empty."}
    normalized_path = path.replace("\\", "/")
    if (
        not normalized_path
        or normalized_path.startswith("/")
        or any(part in {".", ".."} for part in normalized_path.split("/"))
    ):
        return {"error": "path must be a repository-relative file path."}

    endpoint = f"contents/{quote(normalized_path, safe='/')}"
    params = {"ref": ref} if ref else None
    try:
        _, file_data = _request_json(_repo_path(owner, repo, endpoint), params)
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(file_data, dict) or file_data.get("type") != "file":
        return {"error": "The requested repository path is not a file."}
    content, decode_error = _decode_file_content(file_data.get("content"))
    if decode_error:
        return {"error": decode_error}

    truncated = len(content) > _MAX_FILE_CHARACTERS
    return {
        "path": file_data.get("path", normalized_path),
        "sha": file_data.get("sha"),
        "size": file_data.get("size"),
        "content": content[:_MAX_FILE_CHARACTERS],
        "truncated": truncated,
    }


def get_commits(
    owner: str,
    repo: str,
    path: str | None = None,
    ref: str | None = None,
    page: int = 1,
    per_page: int = 30,
) -> dict[str, Any]:
    """Fetch one bounded page of recent repository commits."""
    error = _repository_error(owner, repo)
    if error:
        return error
    error_message = _validate_pagination(page, per_page)
    if error_message:
        return {"error": error_message}

    params: dict[str, Any] = {"page": page, "per_page": per_page}
    if path:
        params["path"] = path
    if ref:
        params["sha"] = ref
    try:
        response, commits = _request_json(
            _repo_path(owner, repo, "commits"), params
        )
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(commits, list):
        return {"error": "GitHub API returned an invalid commits response."}

    result = [
        _commit_summary(item) for item in commits if isinstance(item, dict)
    ]
    return {"commits": result, **_pagination_result(response, page, per_page)}


def get_pull_requests(
    owner: str,
    repo: str,
    state: str = "open",
    page: int = 1,
    per_page: int = 30,
) -> dict[str, Any]:
    """Fetch one bounded page of repository pull requests."""
    error = _repository_error(owner, repo)
    if error:
        return error
    if not isinstance(state, str) or state not in {"open", "closed", "all"}:
        return {"error": "state must be 'open', 'closed', or 'all'."}
    error_message = _validate_pagination(page, per_page)
    if error_message:
        return {"error": error_message}

    try:
        response, pull_requests = _request_json(
            _repo_path(owner, repo, "pulls"),
            {"state": state, "page": page, "per_page": per_page},
        )
    except GitHubAPIError as error:
        return error.as_result()

    if not isinstance(pull_requests, list):
        return {"error": "GitHub API returned an invalid pull requests response."}

    result = []
    for pull_request in pull_requests:
        if not isinstance(pull_request, dict):
            continue
        user = pull_request.get("user") or {}
        head = pull_request.get("head") or {}
        base = pull_request.get("base") or {}
        result.append(
            {
                "number": pull_request.get("number"),
                "title": pull_request.get("title"),
                "state": pull_request.get("state"),
                "draft": pull_request.get("draft"),
                "author": user.get("login") if isinstance(user, dict) else None,
                "head_ref": head.get("ref") if isinstance(head, dict) else None,
                "base_ref": base.get("ref") if isinstance(base, dict) else None,
                "created_at": pull_request.get("created_at"),
                "updated_at": pull_request.get("updated_at"),
                "html_url": pull_request.get("html_url"),
            }
        )
    return {
        "pull_requests": result,
        **_pagination_result(response, page, per_page),
    }
