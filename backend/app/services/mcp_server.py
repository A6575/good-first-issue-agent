"""Servidor MCP propio con el SDK oficial (`mcp>=2`, clase `MCPServer`).

Herramientas: `search_cached_issues` y `get_repo_activity`.
Reutiliza la caché de Neon (`IssueCache`) y las heurísticas deterministas.
Arranque independiente: `python -m app.services.mcp_server`.
"""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer
from sqlmodel import Session

from app.db.engine import get_engine, init_db
from app.services.github_client import make_github_source
from app.services.heuristics import body_snippet, passes_heuristics
from app.services.issue_store import CachedIssueSource


def _session_factory() -> Session:
    return Session(get_engine())


def _split_keywords(keywords: str | list[str]) -> list[str]:
    if isinstance(keywords, str):
        return [part.strip() for part in keywords.split(",") if part.strip()]
    return [part for part in keywords if part]


def build_server(source=None) -> MCPServer:
    init_db()
    github = source or CachedIssueSource(make_github_source(), _session_factory)

    server = MCPServer(
        name="good-first-issue-cache",
        version="0.1.0",
        instructions=(
            "Devuelve issues reales de GitHub con la etiqueta 'good first issue', "
            "sin responsable, con pocos comentarios y en repositorios activos."
        ),
    )

    @server.tool()
    async def search_cached_issues(
        language: str = "", keywords: str = "", limit: int = 3
    ) -> dict[str, Any]:
        """Busca issues aptos para principiantes. Usa la caché de Neon (TTL 6 h)."""
        result = await github.search_issues(
            language=language or None,
            keywords=_split_keywords(keywords),
            limit=max(1, min(limit, 10)),
        )
        issues: list[dict[str, Any]] = []
        repos_checked: dict[str, Any] = {}
        for item in result.items:
            if len(issues) >= limit:
                break
            repo = repos_checked.get(item.repo_full_name)
            if repo is None and item.repo_full_name:
                repo = await github.get_repo(item.repo_full_name)
                repos_checked[item.repo_full_name] = repo
            if not passes_heuristics(item, repo):
                continue
            issues.append(
                {
                    "issue_id": item.issue_id,
                    "repo_full_name": item.repo_full_name,
                    "title": item.title,
                    "url": item.url,
                    "language": item.language,
                    "comments_count": item.comments_count,
                    "body": body_snippet(item.body),
                }
            )
        return {"issues": issues, "from_cache": result.from_cache}

    @server.tool()
    async def get_repo_activity(repo_full_name: str) -> dict[str, Any]:
        """Dice si el repositorio está archivado y cuándo tuvo el último push."""
        repo = await github.get_repo(repo_full_name)
        if repo is None:
            return {"repo_full_name": repo_full_name, "found": False}
        return {
            "repo_full_name": repo.full_name,
            "found": True,
            "archived": repo.archived,
            "pushed_at": repo.pushed_at.isoformat() if repo.pushed_at else None,
            "stargazers_count": repo.stargazers_count,
        }

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
