import base64
import unittest
from unittest.mock import patch

import httpx

from my_agent.agent import root_agent
from my_agent.tools import github


def api_response(status_code, payload, headers=None):
    return httpx.Response(
        status_code,
        json=payload,
        headers=headers,
        request=httpx.Request("GET", "https://api.github.com"),
    )


class GitHubToolTests(unittest.TestCase):
    def setUp(self):
        self.get_patcher = patch("my_agent.tools.github.httpx.get")
        self.mock_get = self.get_patcher.start()
        self.addCleanup(self.get_patcher.stop)

    def test_all_v2_github_tools_are_registered_with_adk(self):
        tool_names = {tool.__name__ for tool in root_agent.tools}

        self.assertTrue(
            {
                "get_github_issue",
                "get_issue_comments",
                "get_repo_tree",
                "get_repo_file",
                "get_commits",
                "get_pull_requests",
            }.issubset(tool_names)
        )

    def test_tool_responses_require_traceable_context_sections(self):
        instruction = " ".join(root_agent.instruction.split())

        for section in (
            "Retrieved Context:",
            "Analysis:",
            "Recommendations:",
            "Limitations:",
        ):
            with self.subTest(section=section):
                self.assertIn(section, instruction)

        self.assertIn(
            "Attribute each fact to the tool that supplied it.",
            instruction,
        )
        self.assertIn(
            "summarize only information returned by the tools",
            instruction,
        )
        self.assertIn("not verified tool output", instruction)
        self.assertIn(
            "Never present guesses as verified project facts.",
            instruction,
        )
        self.assertIn(
            "identify missing, failed, or insufficient tool results",
            instruction,
        )
        self.assertIn("say so", instruction)
        self.assertIn(
            "Do not force this format for unrelated",
            instruction,
        )

    def test_get_github_issue_returns_selected_fields(self):
        self.mock_get.return_value = api_response(
            200,
            {
                "number": 7,
                "title": "Crash on startup",
                "body": "The app exits during startup.",
                "state": "open",
                "user": {"login": "contributor"},
                "comments": 2,
                "labels": [{"name": "bug"}],
                "html_url": "https://github.com/example/project/issues/7",
            },
        )

        result = github.get_github_issue("example", "project", 7)

        self.assertEqual(result["number"], 7)
        self.assertEqual(result["author"], "contributor")
        self.assertEqual(result["labels"], ["bug"])
        self.assertNotIn("user", result)

    def test_comments_include_pagination_and_compact_fields(self):
        self.mock_get.return_value = api_response(
            200,
            [
                {
                    "id": 3,
                    "user": {"login": "contributor"},
                    "body": "I can reproduce this.",
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "html_url": "https://github.com/example/project/issues/7#issuecomment-3",
                }
            ],
            {
                "Link": (
                    '<https://api.github.com/repos/example/project/issues/7/comments'
                    '?page=2&per_page=1>; rel="next"'
                )
            },
        )

        result = github.get_issue_comments("example", "project", 7, per_page=1)

        self.assertEqual(result["comments"][0]["author"], "contributor")
        self.assertTrue(result["has_next_page"])
        self.assertEqual(result["next_page"], 2)

    def test_repo_tree_uses_default_branch_and_caps_entries(self):
        self.mock_get.side_effect = [
            api_response(200, {"default_branch": "main"}),
            api_response(
                200,
                {
                    "tree": [
                        {"path": "file-{0}.py".format(index), "type": "blob"}
                        for index in range(github._MAX_TREE_ENTRIES + 1)
                    ],
                    "truncated": False,
                },
            ),
        ]

        result = github.get_repo_tree("example", "project")

        self.assertEqual(result["ref"], "main")
        self.assertEqual(len(result["entries"]), github._MAX_TREE_ENTRIES)
        self.assertTrue(result["truncated"])

    def test_repo_file_decodes_and_truncates_text(self):
        content = "x" * (github._MAX_FILE_CHARACTERS + 10)
        self.mock_get.return_value = api_response(
            200,
            {
                "type": "file",
                "path": "src/example.py",
                "sha": "abc",
                "size": len(content),
                "content": base64.b64encode(content.encode()).decode(),
            },
        )

        result = github.get_repo_file("example", "project", "src/example.py")

        self.assertEqual(len(result["content"]), github._MAX_FILE_CHARACTERS)
        self.assertTrue(result["truncated"])

    def test_commits_and_pull_requests_return_compact_data(self):
        self.mock_get.side_effect = [
            api_response(
                200,
                [
                    {
                        "sha": "abc",
                        "commit": {
                            "message": "Fix startup",
                            "author": {
                                "name": "Contributor",
                                "date": "2026-01-01T00:00:00Z",
                            },
                        },
                        "html_url": "https://github.com/example/project/commit/abc",
                    }
                ],
            ),
            api_response(
                200,
                [
                    {
                        "number": 9,
                        "title": "Fix startup",
                        "state": "open",
                        "draft": False,
                        "user": {"login": "contributor"},
                        "head": {"ref": "fix-startup"},
                        "base": {"ref": "main"},
                    }
                ],
            ),
        ]

        commits = github.get_commits("example", "project", path="src/app.py")
        pull_requests = github.get_pull_requests("example", "project")

        self.assertEqual(commits["commits"][0]["message"], "Fix startup")
        self.assertEqual(pull_requests["pull_requests"][0]["head_ref"], "fix-startup")

    def test_optional_token_is_sent_as_bearer_auth(self):
        self.mock_get.return_value = api_response(200, [])

        with patch.dict("os.environ", {"GITHUB_TOKEN": "test-token"}):
            github.get_pull_requests("example", "project")

        self.assertEqual(
            self.mock_get.call_args.kwargs["headers"]["Authorization"],
            "Bearer test-token",
        )

    def test_retries_server_errors_then_succeeds(self):
        self.mock_get.side_effect = [
            api_response(503, {"message": "Unavailable"}),
            api_response(200, {"number": 1}),
        ]

        with patch("my_agent.tools.github.time.sleep"):
            result = github.get_github_issue("example", "project", 1)

        self.assertEqual(result["number"], 1)
        self.assertEqual(self.mock_get.call_count, 2)

    def test_rate_limit_is_reported_with_status(self):
        self.mock_get.return_value = api_response(
            403,
            {"message": "API rate limit exceeded"},
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "12345"},
        )

        result = github.get_github_issue("example", "project", 1)

        self.assertEqual(result["status_code"], 403)
        self.assertIn("rate limit", result["error"].lower())

    def test_short_rate_limit_retries_then_succeeds(self):
        self.mock_get.side_effect = [
            api_response(
                429,
                {"message": "Secondary rate limit"},
                {"Retry-After": "0"},
            ),
            api_response(200, {"number": 2}),
        ]

        with patch("my_agent.tools.github.time.sleep"):
            result = github.get_github_issue("example", "project", 2)

        self.assertEqual(result["number"], 2)
        self.assertEqual(self.mock_get.call_count, 2)

    def test_authentication_and_not_found_errors_are_explicit(self):
        self.mock_get.side_effect = [
            api_response(401, {"message": "Bad credentials"}),
            api_response(404, {"message": "Not Found"}),
        ]

        unauthorized = github.get_github_issue("example", "project", 1)
        missing = github.get_repo_file("example", "project", "missing.txt")

        self.assertEqual(unauthorized["status_code"], 401)
        self.assertIn("Bad credentials", unauthorized["error"])
        self.assertEqual(missing["status_code"], 404)

    def test_network_errors_are_retried_and_then_reported(self):
        request = httpx.Request("GET", "https://api.github.com")
        self.mock_get.side_effect = httpx.ConnectError("offline", request=request)

        with patch("my_agent.tools.github.time.sleep"):
            result = github.get_github_issue("example", "project", 1)

        self.assertIn("network error", result["error"])
        self.assertEqual(self.mock_get.call_count, github._MAX_RETRIES + 1)

    def test_invalid_inputs_do_not_make_requests(self):
        invalid_file = github.get_repo_file("example", "project", "../secret.txt")
        invalid_page = github.get_issue_comments(
            "example", "project", 1, per_page=101
        )

        self.assertIn("error", invalid_file)
        self.assertIn("error", invalid_page)
        self.mock_get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
