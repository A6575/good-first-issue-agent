# good-first-issue-agent

[![CI](https://github.com/A6575/good-first-issue-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/A6575/good-first-issue-agent/actions/workflows/ci.yml)
[![Secret Scan](https://github.com/A6575/good-first-issue-agent/actions/workflows/secrets.yml/badge.svg)](https://github.com/A6575/good-first-issue-agent/actions/workflows/secrets.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-7ee787.svg)](LICENSE)
[![Live Demo](https://img.shields.io/badge/demo-GitHub%20Pages-blue)](https://a6575.github.io/good-first-issue-agent/)

An agent that finds real GitHub **good first issues** for people who want to
start contributing, with a **$0/month** budget and no credit card.

- **Site:** <https://a6575.github.io/good-first-issue-agent/> (Astro, GitHub Pages, Spanish and English)
- **API:** <https://good-first-issue-agent.vercel.app/api/health> (FastAPI on Vercel Hobby)

---

## Architecture

```mermaid
flowchart LR
    U["Visitor Browser"] --> P["Astro Static Site (GitHub Pages)"]
    P --> S["snapshot.json (Nightly Build)"]
    P -->|"POST /api/recommend"| A["FastAPI Serverless (Vercel Hobby)"]

    A --> B["Budget & Rate Guards"]
    A --> C["Neon Postgres (IssueCache, RepoCache, RankingCache, ETags)"]
    A --> G["GitHub REST API (PAT + ETag/304)"]
    A --> L["Strands Agent (Gemini Flash-Lite)"]
    L -.->|"Fallback on error"| O["OpenRouter (:free)"]
    L -.->|"Fallback on quota/parse"| R["Deterministic Rules"]

    J["GitHub Actions (04:00 UTC)"] --> C
    J --> S

    M["MCP Server (stdio)"] --> C
```

## Engineering decisions & trade-offs

- **Zero-cost architecture ($0/month):** Static Astro frontend on GitHub Pages, single FastAPI serverless function on Vercel Hobby, Neon Postgres free tier, Gemini Flash-Lite free tier, and optional OpenRouter `:free` fallback.
- **No blank screen on cold start:** A nightly GitHub Actions job publishes `snapshot.json` (balanced round-robin across 6 languages). The UI renders it immediately while checking `/api/health`.
- **Real GitHub signals only:** Filters rely strictly on API facts (`assignee is None`, no pull request attached, `comments_count <= 10`, repo pushed in the last 90 days, optional `min_stars`/`max_stars` and `sort`). No invented "estimated hours".
- **Structured output, not regex:** The Strands agent uses Gemini Flash-Lite with a Pydantic schema (`structured_output_model`): it picks and ranks the best candidates out of up to 8 and writes one reason per pick. The code drops unknown or repeated ids and fills gaps with deterministic rule-based reasons.
- **Resilient fallback & budget safety:** Budget is checked *before* calling the LLM and refunded on provider errors (`LLMError`). If Gemini fails, OpenRouter is tried; if both fail or quota is gone, deterministic rules generate the explanation instead of returning a 500.
- **Serverless-friendly caching:** `IssueCache`, `RepoCache`, `RankingCache` (keyed by normalized sorted skills + locale + limit + candidate pool), and `HttpETag` all live in Neon so warm/cold instances avoid wasting GitHub rate limits and repeat queries keep the same order.
- **Measured ranking:** `backend/evals/` holds an offline mini-eval (12 fixed cases with hand-graded candidates) that compares the LLM ranking against the deterministic order (NDCG@k, gaps, valid ids, grounded reasons, tokens, latency).
- **Security & privacy:** Untrusted issue text is stripped of control characters, `<datos>` tags are defused, and bodies are truncated to 600 chars before reaching the prompt. Visitor IPs are stored only as salted SHA-256 hashes.
- **Lightweight observability:** Each live response includes a `meta` block (`provider`, `latency_ms`, `repos_checked`, `cache_hits`) rendered in a collapsible `trace` panel in the UI.
- **Client-side power features:** Shareable search URLs (`?skills=...&plang=...&topics=...&stars=...&sort=...`), request cancellation (`AbortController`), and local favorites (`localStorage`).

---

## 1. What it is

You write what you know (`python, docs, tests`) and pick a language. The API
returns up to five open issues with the label `good first issue`, no assignee,
10 comments or fewer, and a repository pushed in the last 90 days. Each issue
comes with a short reason.

| Part | Runs on | Cost |
| --- | --- | --- |
| `frontend/` static site | GitHub Pages | 0 |
| `backend/` JSON API | Vercel Hobby (Python function) | 0 |
| Agent | Strands Agents + Gemini Flash-Lite | 0 (free tier) |
| Data | GitHub REST API + Neon Postgres cache | 0 |

The page shows the nightly `snapshot.json` first, so a slow API never leaves a
blank screen. If the LLM is down or out of quota, a rule writes the reason. The
endpoint never returns a 500 for an LLM or GitHub problem.

---

## 2. Configuration

### 2.1 Backend (Vercel → Settings → Environment Variables)

Set these for **Production**. Variables added after a deploy need a new deploy.

| Name | Required | Value |
| --- | --- | --- |
| `DATABASE_URL` | yes | Neon **pooled** string, `postgresql://...?sslmode=require` |
| `GITHUB_TOKEN` | yes | fine-grained PAT, read-only on public repositories |
| `GEMINI_API_KEY` | yes | key from Google AI Studio |
| `IP_HASH_SALT` | yes | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ALLOWED_ORIGINS` | yes | `https://a6575.github.io` (lowercase, no trailing slash) |
| `DAILY_LLM_BUDGET` | no | `30` |
| `IP_DAILY_LIMIT` | no | `5` |
| `SNAPSHOT_LLM_BUDGET` | no | `30` |
| `OPENROUTER_API_KEY` | no | fallback provider, `:free` models only |
| `SQLITE_FALLBACK_PATH` | no | `dev.db` (local only; Vercel has no writable disk) |

Without `DATABASE_URL` the app falls back to SQLite, which fails on Vercel.
Without `GEMINI_API_KEY` every reason comes from the rules.

### 2.2 Runtime and dependencies

- `backend/.python-version` sets the Python version: `3.13`.
- Dependencies live in `backend/pyproject.toml` under `[project]`.
  Vercel installs with `uv` and prefers `pyproject.toml` over
  `requirements.txt` when both exist, so keep the two lists in sync.
- `backend/requirements.txt` is the pip path; `requirements-dev.txt` adds test
  tools.

### 2.3 GitHub Actions (Settings → Secrets and variables → Actions)

| Kind | Name | Value |
| --- | --- | --- |
| Secret | `DATABASE_URL` | same Neon string |
| Secret | `GEMINI_API_KEY` | same key |
| Secret | `IP_HASH_SALT` | same salt |
| Variable | `PUBLIC_API_URL` | `https://good-first-issue-agent.vercel.app` (no trailing slash) |

`GITHUB_TOKEN` comes from Actions; do not create it.

---

## 3. Deploy

1. **Neon:** create a free project and copy the pooled connection string.
   Tables are created on the first start.
2. **Vercel:** import the repository. Root Directory `backend`, framework
   preset FastAPI, no build or start command. Add the variables from 2.1 and
   deploy. `GET /api/health` must answer `{"status":"ok",...}`.
3. **GitHub Pages:** Settings → Pages → Source: **GitHub Actions**. Add the
   secrets and the variable from 2.3. Run the **pages** workflow once. The site
   appears at `https://<user>.github.io/good-first-issue-agent/`.
4. **Nightly snapshot:** the **refresh snapshot** workflow runs at 04:00 UTC,
   writes `snapshot.json` as an artifact and republishes the site.
5. **Protect `main`:** Settings → Rules → new branch ruleset. Require a pull
   request and the checks **`build`** and **`gitleaks`**. Block force pushes and
   deletions. A required check is a job name, not a workflow name.

---

## 4. Local development

```bash
# API
cd backend
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements-dev.txt
cp .env.example .env          # fill GITHUB_TOKEN, GEMINI_API_KEY, IP_HASH_SALT
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

# Site
cd frontend
pnpm install
pnpm dev                      # http://localhost:4321/good-first-issue-agent/
```

Use `http://localhost:4321`, not `127.0.0.1:4321`: that is the origin the
default CORS list allows.

### Checks

```bash
# backend
cd backend
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest

# frontend
cd frontend
pnpm run lint && pnpm run check && pnpm test && pnpm run build
```

Tests never touch the network: GitHub answers come from `backend/tests/fixtures/`,
the LLM is a null client and the database is a temporary SQLite file. CI runs
the same commands on every pull request.

### Nightly job, locally

```bash
cd backend
.venv/Scripts/python -m app.jobs.refresh_issues --no-llm
```

It writes `frontend/public/snapshot.json` (ignored by git). Without `--no-llm`
it spends `SNAPSHOT_LLM_BUDGET`, not the visitors' budget.

### Mini-eval offline (`evals/`)

```bash
cd backend
.venv/Scripts/python -m evals.run_eval --no-llm   # deterministic baseline only
.venv/Scripts/python -m evals.run_eval            # LLM ranking (needs GEMINI_API_KEY)
```

The cases live in `backend/evals/cases.json`: fixed queries with 6 candidates
graded 0–3 by hand. The script prints NDCG@k for the baseline order and for
the LLM ranking, plus gaps (rule-filled reasons), valid ids, grounded reasons,
latency and tokens. It uses no database and no GitHub calls.

---

## 5. API

`POST /api/recommend`

```json
{
  "skills": "python, docs, tests",
  "language": "Python",
  "keywords": ["docs"],
  "min_stars": 500,
  "max_stars": 5000,
  "sort": "fewest_comments",
  "limit": 3,
  "locale": "en"
}
```

```json
{
  "recommendations": [
    {
      "issue_id": 123456,
      "title": "Add a usage example",
      "url": "https://github.com/owner/repo/issues/123456",
      "repo_full_name": "owner/repo",
      "language": "Python",
      "comments_count": 2,
      "stargazers_count": 1420,
      "updated_at": "2026-12-18T12:00:00+00:00",
      "labels": ["good first issue", "docs"],
      "why": "Matches docs. It has no assignee...",
      "from_cache": false
    }
  ],
  "source": "agent",
  "stale": false,
  "budget_left": 27,
  "ip_budget_left": 4,
  "meta": {
    "latency_ms": 842,
    "repos_checked": 6,
    "cache_hits": 0,
    "provider": "gemini"
  }
}
```

### MCP server (local stdio)

The backend ships an official `mcp>=2` (`MCPServer`) wrapper reusing `RepoCache`, `IssueCache`, and deterministic heuristics:

```json
{
  "mcpServers": {
    "good-first-issue-cache": {
      "command": "python",
      "args": ["-m", "app.services.mcp_server"],
      "cwd": "/absolute/path/to/good-first-issue-agent/backend",
      "env": {
        "GITHUB_TOKEN": "your_readonly_pat",
        "DATABASE_URL": "postgresql://..."
      }
    }
  }
}
```

Demo: run the server with the config above (any MCP client), or with the MCP
Inspector: `npx @modelcontextprotocol/inspector python -m app.services.mcp_server`
from `backend/`. Call `tools/list` to see `search_cached_issues` and
`get_repo_activity`, then `tools/call` with
`{"name": "search_cached_issues", "arguments": {"language": "python", "keywords": "docs", "limit": 3}}`.
The answer has the shape `{"issues": [...], "from_cache": false}` and reuses
the Neon cache (6 h TTL) and the deterministic heuristics.

`locale` is `es` (default) or `en`; it sets the language of `why`.
Errors: `422` bad payload, `429` with `Retry-After` (per-IP window or daily
quota), `503` with `Retry-After` when GitHub fails.

`GET /api/health` returns the remaining budgets.

---

## 6. Limits and privacy

- Up to 5 searches per IP and day (`IP_DAILY_LIMIT`), 5 requests per minute, and a
  global cap of 30 LLM calls per day (`DAILY_LLM_BUDGET`).
- IPs are stored only as salted SHA-256 hashes.
- Issue text is treated as data: control characters removed, `<datos>` tags
  defused, cut to 600 characters, and placed inside one `<datos>` block.
- CORS is an exact origin list, lowercase, no trailing slash.
- `.env` files are ignored; `gitleaks` scans the full history on every push.

## Contributing templates

All issues must use the forms in `.github/ISSUE_TEMPLATE/` (Bug report,
Feature request or Question). Blank issues are disabled, so GitHub asks for
the required fields before it accepts the issue.

Pull requests must follow `.github/pull_request_template.md`: the sections
`What changes`, `Why` and `How to test`, plus the full checklist. The
`pr-check` workflow validates this structure on every pull request. It runs
next to the existing CI jobs (`build` and `gitleaks`) and does not replace them.

## Stack

FastAPI · SQLModel · Strands Agents · Gemini Flash-Lite · MCP · Neon Postgres ·
Astro · GitHub Actions · GitHub Pages · Vercel Hobby.

## License

MIT. See `LICENSE`.
