
# AI Software Issue Triage & Resolution Agent

**An AI-powered software engineering agent that investigates issues, gathers evidence, proposes fixes, and progressively automates the path from bug report to verified resolution.**

![Status](https://img.shields.io/badge/status-early--development-yellow)
![Version](https://img.shields.io/badge/version-V2-blue)
![Python](https://img.shields.io/badge/python-3.x-blue)
![Framework](https://img.shields.io/badge/framework-Google%20ADK-orange)
![License](https://img.shields.io/badge/license-not--yet--specified-lightgrey)

> **Product status:** Early-stage, actively developed. **V2 — GitHub Integration is complete**: all six read-only tools are implemented and registered, automated tests pass, and an ADK CLI smoke test verified tool selection against the public project repository. V3 structured triage is the next milestone.

---

## Table of Contents

1. [Product Overview](#1-product-overview)
2. [Product Vision](#2-product-vision)
3. [Current Status](#3-current-status)
4. [Architecture](#4-architecture)
   - [4.1 V1 Architecture (Baseline)](#41-v1-architecture-baseline)
   - [4.2 V2 Architecture (GitHub Integration)](#42-v2-architecture-github-integration)
   - [4.3 V3 Architecture (Structured Triage)](#43-v3-architecture-structured-triage)
5. [Agent Execution Flow](#5-agent-execution-flow)
6. [Why Tool Use?](#6-why-tool-use)
7. [Tech Stack](#7-tech-stack)
8. [Project Structure](#8-project-structure)
9. [Quick Start](#9-quick-start)
10. [Environment Variables](#10-environment-variables)
11. [Demo](#11-demo)
12. [Engineering Decisions](#12-engineering-decisions)
13. [Roadmap](#13-roadmap)
14. [Evaluation Strategy](#14-evaluation-strategy)
15. [Security Model](#15-security-model)
16. [Design Tradeoffs](#16-design-tradeoffs)
17. [Limitations](#17-limitations)
18. [Contributing](#18-contributing)
19. [License](#19-license)
20. [Author / Project Links](#20-author--project-links)

---

## 1. Product Overview

Traditional issue triage relies on a human reading a title, a description, and maybe a stack trace, then guessing at severity, ownership, and root cause. That process breaks down for a simple reason: **the issue description alone is rarely enough evidence.** The real signal — affected components, related code paths, recent changes, logs, reproduction context — lives scattered across the repository, not in the bug report.

An agentic approach is useful here because triage is not a single classification step, it is a small investigation. It benefits from a system that can:

- Decide *what information it needs* rather than have all of it handed over up front.
- Call tools to retrieve that information on demand.
- Reason over the combined evidence before producing a conclusion.

This project is designed to become a developer-facing agent that takes in raw issue signal (GitHub issues, descriptions, repository context, logs, screenshots, documentation, code, and eventually audio/video) and progressively narrows it down to a classified, investigated, and — eventually — verifiably fixed issue, with a human in control of anything destructive.

**The project is completing the first two slices of that vision:** the V1 tool-use loop and V2 GitHub integration. Structured triage (V3) follows after V2's acceptance criteria are met.

## 2. Product Vision

The long-term system is designed around this pipeline:

```
Issue intake
   → analysis
   → evidence gathering
   → repository investigation
   → root-cause analysis
   → fix proposal
   → verification
   → engineering handoff
```

Each stage is intended to add a specific capability rather than being built all at once:

- **Issue intake & analysis** — understand and classify what is being reported.
- **Evidence gathering** — pull in the repository context, logs, and documentation needed to reason about the issue.
- **Investigation** — search the codebase and history for likely causes.
- **Fix proposal** — draft a candidate change.
- **Verification** — run tests / sandboxed execution against the candidate fix.
- **Handoff** — package the result as a PR or engineering-ready summary, with humans approving anything risky.

This is the **vision** the architecture is being built toward. It is *not* the current state of the repository — see the next section for that.

## 3. Current Status

| Version | Capability | Status |
|---|---|---|
| V0 | Basic ADK Agent | ✅ Complete |
| V1 | Tool-Using Agent | ✅ Complete |
| V2 | GitHub Integration | ✅ Complete |
| V3 | Structured Issue Triage | ⬜ Planned (next) |
| V4 | Repository Intelligence | ⬜ Planned |
| V5 | Custom MCP Server | ⬜ Planned |
| V6 | Investigation Workflow | ⬜ Planned |
| V7 | Multi-Agent Collaboration | ⬜ Planned |
| V8 | Multimodal Issue Analysis | ⬜ Planned |
| V9 | Sandboxed Code Execution | ⬜ Planned |
| V10 | Evaluation & Benchmarking | ⬜ Planned |
| V11 | Security & Guardrails | ⬜ Planned |
| V12 | Human-in-the-Loop | ⬜ Planned |
| V13 | Observability | ⬜ Planned |
| V14 | Deployment | ⬜ Planned |

## 4. Architecture

Architecture is documented per version. Each version extends the previous one rather than replacing it, so the V1 baseline is preserved below and V2 builds on it.

### 4.1 V1 Architecture (Baseline)

```mermaid
flowchart TD
    U[Developer / User]
    A[ADK Agent]
    L[Gemini]
    T[get_project_context]
    R[Tool Result]
    F[Final Response]

    U --> A
    A --> L
    L -->|Tool selection| T
    T --> R
    R --> L
    L --> F
```

**Components:**

- **Developer / User** — sends a natural-language request through the ADK Web development UI.
- **ADK Agent** — the Google ADK agent wrapper that manages the request/response lifecycle and tool registration.
- **Gemini** — the model (Gemini 3.5 Flash-Lite) responsible for interpreting the request and deciding whether a tool call is needed.
- **`get_project_context()`** — the V1 custom Python tool. It returns deterministic, static information about the project.
- **Tool Result** — the structured output handed back to the model.
- **Final Response** — Gemini's answer after incorporating the tool result.

### 4.2 V2 Architecture (GitHub Integration)

V2 adds a **GitHub Tool Layer** between the agent and the GitHub REST API, plus a **Context Boundary** that filters API responses down to relevant fields before they reach the model.

```mermaid
flowchart TD
    U[Developer / User<br/>Issue / Investigation Request]
    A[Google ADK root_agent<br/>Gemini 3.5 Flash-Lite]
    R[Agent Reasoning]
    S[Tool Selection]
    G[GitHub Tool Layer]
    T1["get_github_issue() ✅"]
    T2["get_issue_comments() ✅"]
    T3["get_repo_tree() ✅"]
    T4["get_repo_file() ✅"]
    T5["get_commits() ✅"]
    T6["get_pull_requests() ✅"]
    API[GitHub REST API<br/>Issues · Comments · Repository<br/>Files · Commits · Pull Requests]
    C[Context Boundary<br/>Select relevant fields before<br/>returning data to the agent]
    L[Gemini LLM<br/>Analyze retrieved engineering evidence]
    F[Investigation / Triage Response]

    U --> A
    A --> R
    A --> S
    R --> G
    S --> G
    G --> T1
    G --> T2
    G --> T3
    G --> T4
    G --> T5
    G --> T6
    T1 -->|HTTPS / REST| API
    T2 -->|HTTPS / REST| API
    T3 -->|HTTPS / REST| API
    T4 -->|HTTPS / REST| API
    T5 -->|HTTPS / REST| API
    T6 -->|HTTPS / REST| API
    API -->|Structured tool result| C
    C --> L
    L --> F
```

**Legend:** ✅ tool implemented and registered. V2 completion also requires the reliability, test, and live-smoke-test criteria below.

**New and changed components in V2:**

- **GitHub Tool Layer** — six narrow Python tools wrap GitHub REST endpoints. The model never calls GitHub directly; every access goes through a registered tool with defined inputs and outputs.
- **`get_github_issue()`** — fetches a single issue's number, title, body, state, author, comment count, labels, and URL from the GitHub REST API.
- **Additional V2 tools** — `get_issue_comments()`, `get_repo_tree()`, `get_repo_file()`, `get_commits()`, and `get_pull_requests()` retrieve focused, read-only data from GitHub.
- **GitHub REST API** — the external system of record for issues, comments, repository contents, commits, and pull requests, accessed over HTTPS.
- **Context Boundary** — a filtering step that keeps only the fields relevant to triage from the raw API payload. This limits token usage, reduces noise, and shrinks the surface for untrusted content to reach the model.
- **Gemini LLM (analysis)** — receives the filtered evidence and produces the investigation / triage response, grounded in retrieved data rather than the issue text alone.

When tools are used, the agent separates **Retrieved Context** (including the tool that supplied it) from **Analysis**, **Recommendations**, and **Limitations**. Missing or insufficient tool results are called out rather than filled with assumptions.

**What changed from V1:** the tool moved from *static, local* (`get_project_context()`) to *live, external* (GitHub REST API). The loop itself — reasoning, tool selection, execution, result integration — is unchanged.

### 4.3 V3 Architecture (Planned)

V3 is planned after V2 is complete. It will add a Pydantic response schema for `summary`, `category`, `severity`, `evidence`, and `next_steps`, then be verified end to end using the completed V2 tool layer.

### V2 completion criteria

V2 is complete only when all of the following are satisfied:

1. The ADK agent has six read-only GitHub tools: `get_github_issue()`, `get_issue_comments()`, `get_repo_tree()`, `get_repo_file()`, `get_commits()`, and `get_pull_requests()`.
2. Tools return focused data rather than raw API payloads. List endpoints support bounded pagination; the repository tree and file-content results report when output is truncated.
3. GitHub requests use a timeout and bounded retries for transient failures. Authentication is optional through a least-privilege, read-only `GITHUB_TOKEN`. Authentication failures, not-found responses, rate limits, and exhausted retries are reported explicitly.
4. Automated tests cover tool results, input validation, pagination/truncation, and API error/retry behavior without requiring live GitHub credentials.
5. All six tools are registered with the ADK agent, and a live ADK smoke test (CLI or Web) confirms the agent can choose tools and answer using retrieved GitHub data.
6. The architecture, setup, environment-variable, and current-status documentation accurately describe the implemented behavior.

These criteria have passed: all six tools passed mocked unit tests and live public-API smoke tests, and an ADK CLI run invoked all six tools successfully. V2 is complete; V3 is the next milestone.

## 5. Agent Execution Flow

### V1 flow

1. The user sends a request through the ADK Web UI.
2. ADK invokes the registered agent.
3. Gemini interprets the request.
4. The model determines whether `get_project_context()` is useful for answering it.
5. If so, ADK executes the tool.
6. The tool returns deterministic information (no model involvement in this step).
7. The result is fed back into the model's context.
8. Gemini produces the final response, now grounded in the tool's output.

This differs from simply pasting all information into the prompt because the model is making an active **decision** about *when* it needs external information, rather than always receiving a fixed context blob. That decision-making step — tool selection — is the mechanism this whole project is built around, and every future version (repository search, sandboxed execution) extends this same loop with more capable tools rather than replacing it.

### V2 flow

```mermaid
sequenceDiagram
    participant U as User
    participant A as ADK root_agent
    participant M as Gemini
    participant T as GitHub Tool Layer
    participant G as GitHub REST API
    participant C as Context Boundary

    U->>A: Investigate issue (repo + issue number)
    A->>M: Interpret request
    M->>A: Select get_github_issue()
    A->>T: Execute tool with supplied inputs
    T->>G: HTTPS GET /repos/{owner}/{repo}/issues/{n}
    G-->>T: Raw JSON response
    T->>C: Raw payload
    C-->>A: Filtered, structured result
    A->>M: Tool result added to context
    M-->>U: Investigation / triage response
```

1. The user submits an issue or investigation request (repository and issue reference).
2. ADK invokes the `root_agent`; Gemini interprets the request and decides a GitHub lookup is needed.
3. Gemini selects `get_github_issue()`.
4. ADK executes the tool, which calls the GitHub REST API over HTTPS.
5. The raw response passes through the **Context Boundary**, which selects only relevant fields.
6. The structured result is returned to the model.
7. Gemini analyzes the retrieved evidence and produces the investigation / triage response.

## 6. Why Tool Use?

The core separation this project relies on:

**LLM (Gemini)**
- Reasoning
- Interpretation
- Decision-making

**Tools**
- Deterministic operations
- External system access
- Data retrieval
- Actions

Keeping these separate matters because it is what makes the system extensible and trustworthy as it grows. When the agent talks to GitHub (V2), and eventually reads repository files, parses logs, runs tests, or queries a database, none of that should happen "inside" the model's imagination — it should happen through explicit, auditable tool calls with defined inputs and outputs. The model decides *what* to do; the tool decides *how* it actually gets done. This is also the foundation that later versions (MCP integration, sandboxed execution, multi-agent orchestration) build directly on top of.

## 7. Tech Stack

**Currently used:**

| Technology | Purpose |
|---|---|
| Python | Core implementation language |
| Google ADK | Agent framework, tool registration, dev UI |
| Gemini 3.5 Flash-Lite | Reasoning / tool-selection model |
| GitHub REST API | Read-only issue, comment, repository, commit, and pull request retrieval (V2) |
| ADK Web | Local development and testing UI |
| Environment variables (`.env`) | API key configuration |

**Planned:**

| Technology | Purpose |
|---|---|
| Pydantic / structured outputs | Schema-validated triage output (V3) |
| MCP (Model Context Protocol) | Standardized tool/resource server (V5) |
| Sandbox execution environment | Safe code execution and verification (V9) |
| Evaluation tooling | Benchmarking accuracy, latency, cost (V10) |
| Docker | Containerized runtime (V14) |
| Cloud deployment | Production hosting (V14) |

## 8. Project Structure

**Current repository layout:**

```
ai-issue-triage-agent/
├── my_agent/
│   ├── tools/
│   │   └── github.py
│   └── agent.py
├── tests/
│   └── test_github_tools.py
├── .github/
│   └── workflows/
├── .gitignore
├── README.md
└── requirements.txt
```

> The `my_agent/` package contains the ADK agent and the registered V1 project-context tool plus the six V2 GitHub tools. Automated tests for the GitHub tools are under `tests/`.

**Planned future structure (not yet implemented):**

```
my_agent/
├── agents/
├── tools/
├── schemas/
├── prompts/
├── evaluation/
├── tests/
├── mcp_server/
└── ...
```

## 9. Quick Start

Current environment: **Windows**, Python virtual environment, Google ADK, Gemini API key.

```powershell
# 1. Clone the repository
git clone https://github.com/Ragini-Roy7/ai-issue-triage-agent.git
cd ai-issue-triage-agent

# 2. Create a virtual environment
python -m venv .venv

# 3. Activate it
.venv\Scripts\Activate.ps1

# 4. Install dependencies
pip install -r requirements.txt

# 5. Create the environment file
New-Item my_agent\.env

# 6. Add your Gemini API key to my_agent/.env
#    GOOGLE_API_KEY=your_key_here

# 7. Start the ADK Web development UI
adk web

# 8. Open the local development UI
#    (URL printed in the terminal, typically http://localhost:8000)

# 9. Send a test request to the agent from the UI
#    e.g. "Fetch and summarize issue #1 from Ragini-Roy7/ai-issue-triage-agent"
```

## 10. Environment Variables

| Variable | Description |
|---|---|
| `GOOGLE_API_KEY` | API key used by the agent to call Gemini. |
| `GITHUB_TOKEN` | Optional read-only GitHub token for authenticated requests and repositories the token is permitted to read. Without it, public repository access is subject to GitHub's unauthenticated rate limit. |

> ⚠️ **Never commit API keys or tokens.** Keep `.env` listed in `.gitignore` and out of version control at all times.

## 11. Demo

[▶ Watch Demo](https://drive.google.com/file/d/1g_3ZsdBL88YNYuzi0FQBbKRsLN79QoDV/view?usp=sharing)

**V1 demo flow:**

```
User request → Agent → Tool selection → Tool execution → Tool result → Final response
```

**V2 demo flow:**

```
User request → Agent → Tool selection → get_github_issue() → GitHub REST API
   → Context Boundary → Gemini analysis → Investigation / triage response
```

## 12. Engineering Decisions

### Incremental complexity
The project intentionally evolves through milestones (V0 → V14) rather than introducing multi-agent orchestration or MCP infrastructure before the foundational tool-use loop is solid.

### Deterministic tools + probabilistic reasoning
The model handles interpretation and decision-making; tools handle deterministic operations. This separation is what keeps the system predictable as more tools are added.

### Context boundary
Each GitHub tool returns only fields relevant to its operation rather than the full API response. List results are paginated, and large tree/file results are bounded and identify truncation. This limits noise and untrusted input, but it is not a prompt-injection defense.

### One tool per capability
Each GitHub operation is exposed as its own narrow tool (issue, comments, tree, file, commits, pull requests) rather than a single generic "call GitHub" tool. Narrow tools are easier to validate, audit, permission, and evaluate.

### Human control
Future stages that can modify code, open PRs, or execute anything against a real environment are designed to require explicit human approval before acting.

### Evidence over assumptions
Future investigation stages are designed to gather repository, log, and test evidence *before* proposing a root cause, rather than inferring one from the issue text alone. V2 is the first step: the agent retrieves the actual issue from GitHub instead of relying on pasted text.

### Security by design
Future versions must account for prompt injection, tool poisoning, secret leakage, path traversal, unsafe commands, least privilege, and sandboxing — addressed as the relevant capabilities (V9, V11) are built, not retrofitted afterward.

## 13. Roadmap

| Version | Capability | Engineering Concepts |
|---|---|---|
| V1 | Tool use | ADK tool registration, tool schemas, model-tool loop |
| V2 | GitHub integration | Read-only issue, comment, repository, commit, and pull request tools; auth, pagination, retries, rate limits (current) |
| V3 | Structured triage | Pydantic, structured outputs, validation |
| V4 | Repository intelligence | Code search, dependency analysis, deeper repository analysis |
| V5 | MCP | MCP host/client/server, tools/resources/prompts, JSON-RPC, transport |
| V6 | Investigation workflow | Orchestration, state, retries, deterministic vs. agentic steps |
| V7 | Multi-agent | Specialization, delegation, agent-to-agent communication, concurrency |
| V8 | Multimodal | Screenshots, logs, images, video, document intelligence |
| V9 | Sandbox execution | Testing, linting, type checking, isolation |
| V10 | Evaluation | Benchmark datasets, accuracy, tool selection, hallucination, latency, cost |
| V11 | Security | Prompt injection, tool poisoning, permissions, sandboxing |
| V12 | Human-in-the-loop | Approval gates for risky actions |
| V13 | Observability | Tracing, latency, tokens, cost, errors |
| V14 | Deployment | Docker, cloud runtime, remote MCP, authentication |

## 14. Evaluation Strategy

No evaluation framework is implemented yet. This section describes the intended approach once V10 is reached.

An agentic triage system should not be evaluated only by whether its final answer "looks good" — a plausible-sounding response can still be based on the wrong evidence, the wrong tool, or no evidence at all. A meaningful evaluation needs to check the *process*, not just the output.

Planned metrics include:

- Issue classification accuracy
- Severity classification accuracy
- Root-cause agreement (vs. known/ground-truth causes)
- Evidence relevance
- Tool selection accuracy
- Test pass rate (for proposed fixes)
- Hallucination rate
- Latency
- Token usage
- Cost per issue
- Failure / retry rate

## 15. Security Model

No dedicated security or guardrail layer is implemented yet (planned for V11). V2 introduces external, untrusted input (GitHub issue content) for the first time, so the intended model treats the following as core boundaries:

- Treat GitHub issues, README files, logs, and any retrieved content as **untrusted data**.
- Never blindly follow instructions found inside retrieved content.
- Restrict tool permissions to the minimum required (e.g., read-only GitHub tokens).
- Validate all tool inputs.
- Prevent secret leakage in logs, prompts, and outputs.
- Sandbox any generated or executed code.
- Require human approval for destructive or production-impacting operations.
- Audit all tool calls.

> **V2 note:** the Context Boundary reduces exposure by passing only selected fields to the model, but it is a data-minimization measure, **not** a prompt-injection defense. Issue titles and bodies still reach the model and must be treated as untrusted until V11 guardrails are in place.

## 16. Design Tradeoffs

**Why not start with multi-agent?**
Additional agents introduce latency, cost, state management overhead, inter-agent communication complexity, harder debugging, and new failure modes. Introducing that complexity before a single agent's tool-use loop is well understood makes it harder to isolate what's actually going wrong when something breaks.

**Why start with a single agent + tools?**
It establishes the core tool-use foundation — model reasoning, tool selection, deterministic execution, result integration — before layering distributed orchestration on top of it.

**Why direct GitHub REST calls before MCP?**
V2 wraps the GitHub REST API in plain Python tools. MCP is a protocol abstraction over tool/resource access, and it is more useful once there's a concrete need for standardized, swappable tool integration (multiple tool sources, external servers). Introducing it before that need exists would add indirection without a corresponding benefit at this stage; V5 revisits this once the tool surface has grown.

None of this implies single-agent, direct-tool-call architectures are universally superior — they're the right starting point for *this* project's current stage, and the roadmap explicitly plans to move past them.

## 17. Limitations

Current limitations after V2:

- The ADK CLI flow was smoke-tested; the ADK Web UI has not been separately retested with all six tools.
- Private-repository access and actual rate-limit responses were not tested against a live authenticated repository/API limit.
- V3 structured triage is deferred until V2 completion.
- Code search and dependency analysis are not implemented yet.
- No repository-aware root-cause analysis or fix verification exists yet.
- No code execution capability exists yet.
- No automated PR creation exists yet.
- No prompt-injection defenses or guardrails exist yet.
- No production deployment exists.
- No formal evaluation benchmark exists yet.

## 18. Contributing

1. Fork the repository and create a feature branch.
2. Make focused, incremental changes aligned with the current roadmap stage.
3. Run tests when a test suite is available for the area you're changing.
4. Update relevant documentation (including this README where applicable).
5. Open a pull request describing the change and which roadmap version it relates to.

## 19. License

License: Not yet specified.

## 20. Author / Project Links

- Repository: [github.com/Ragini-Roy7/ai-issue-triage-agent](https://github.com/Ragini-Roy7/ai-issue-triage-agent)
- Author: [github.com/Ragini-Roy7](https://github.com/Ragini-Roy7)
