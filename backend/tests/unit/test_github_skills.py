"""Public GitHub imports propose batch skills without modifying the profile."""

from collections import OrderedDict
from collections.abc import Callable

import httpx
import pytest

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.api.main import app
from skillgap.api.routes import market
from skillgap.database.session import get_session
from skillgap.services import github_skills


@pytest.fixture
def mock_github(monkeypatch):
    calls: list[httpx.Request] = []

    def use(handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
        def respond(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "api.github.com"
            assert "authorization" not in request.headers
            calls.append(request)
            return handler(request)

        monkeypatch.setattr(github_skills, "_cache", OrderedDict())
        monkeypatch.setattr(
            github_skills,
            "_client",
            lambda: httpx.AsyncClient(
                base_url="https://api.github.com",
                transport=httpx.MockTransport(respond),
            ),
        )
        return calls

    return use


def _repo(name, **fields):
    return {"full_name": name, "private": False, "fork": False, **fields}


@pytest.mark.parametrize(
    "source",
    [
        "",
        "https://example.org/synthetic/project",
        "https://github.com/synthetic/project/issues",
        "https://github.com:443/synthetic/project",
        "https://github.com/synthetic/..",
        "\n".join(f"https://github.com/synthetic/project-{i}" for i in range(6)),
    ],
)
async def test_invalid_lookup_inputs_do_not_reach_github(mock_github, source):
    calls = mock_github(lambda _: pytest.fail("Invalid input must not reach GitHub"))
    with pytest.raises(github_skills.GitHubImportError) as exc:
        await github_skills.lookup_repositories(source)
    assert exc.value.status == 422
    assert calls == []


async def test_username_discovery_lists_only_public_owned_nonfork_projects(mock_github):
    calls = mock_github(
        lambda _: httpx.Response(
            200,
            json=[
                _repo("Synthetic/first-project"),
                _repo("Synthetic/a-fork", fork=True),
                _repo("Synthetic/a-template", is_template=True),
                _repo("Synthetic/private-repo", private=True),
                _repo("Another/another-project"),
            ],
        )
    )
    result = await github_skills.lookup_repositories(" @Synthetic ")
    again = await github_skills.lookup_repositories("synthetic")
    assert result == again
    assert [repo.full_name for repo in result.repositories] == ["Synthetic/first-project"]
    assert result.unavailable == []
    assert len(calls) == 1
    assert calls[0].url.path == "/users/synthetic/repos"
    assert calls[0].url.params["type"] == "owner"


async def test_pasted_repositories_deduplicate_and_report_unavailable_links(mock_github):
    def response(request):
        if request.url.path == "/repos/synthetic/team":
            return httpx.Response(200, json=_repo("Synthetic/Team", fork=True))
        return httpx.Response(404)

    calls = mock_github(response)
    result = await github_skills.lookup_repositories(
        "https://github.com/Synthetic/Team.git\ngithub.com/synthetic/team?tab=readme\n"
        "https://github.com/Synthetic/missing"
    )
    assert len(calls) == 2
    assert [(repo.full_name, repo.fork) for repo in result.repositories] == [
        ("Synthetic/Team", True),
    ]
    assert result.unavailable == ["Synthetic/missing"]


async def test_rate_limit_is_actionable_and_failed_responses_are_retried(mock_github):
    calls = mock_github(lambda _: httpx.Response(403, headers={"X-RateLimit-Remaining": "0"}))
    for _ in range(2):
        with pytest.raises(github_skills.GitHubImportError, match="request limit") as exc:
            await github_skills.lookup_repositories("synthetic")
        assert exc.value.status == 429
    assert len(calls) == 2


def test_authenticated_scan_links_each_candidate_to_its_repositories(
    client,
    monkeypatch,
    mock_github,
):
    terms = [
        ("skill:python", "Python", "language", []),
        ("llm-python", "Python", "language", []),
        ("skill:html", "HTML", "language", ["HTML5"]),
        ("skill:react", "React", "framework", []),
    ]
    vocabulary = TechnologyVocabulary.model_validate(
        {
            "version": "synthetic/v1",
            "terms": [
                {
                    "id": identifier,
                    "name": name,
                    "kind": kind,
                    "category": "Test",
                    "aliases": aliases,
                }
                for identifier, name, kind, aliases in terms
            ],
        }
    )

    class Session:
        async def rollback(self):
            pass

    async def session():
        yield Session()

    async def batch_vocab(_session, batch):
        assert batch == "test-batch"
        return vocabulary

    monkeypatch.setattr(market, "batch_vocabulary", batch_vocab)
    app.dependency_overrides[get_session] = session

    def response(request):
        data = {
            "/repos/synthetic/alpha/languages": {
                "Python": 110,
                "Jupyter Notebook": 100,
                "HTML5": 10,
                "HTML": 35,
                "React": 5,
            },
            "/repos/synthetic/beta/languages": {"Python": 65, "TypeScript": 0},
        }.get(request.url.path)
        return httpx.Response(200, json=data) if data else httpx.Response(404)

    calls = mock_github(response)
    try:
        result = client.post(
            "/api/v1/market/batches/test-batch/github-skills",
            json={
                "repositories": [
                    "synthetic/alpha",
                    "Synthetic/alpha",
                    "synthetic/beta",
                    "synthetic/private",
                ],
            },
        )
        assert result.status_code == 200
        assert result.headers["cache-control"] == "private, no-store"
        assert len(calls) == 3
        body = result.json()
        rows = {row["name"]: row for row in body["suggestions"]}
        assert list(rows) == ["HTML", "Jupyter Notebook", "Python", "React"]
        assert rows["HTML"]["skill_id"] == "skill:html"
        assert len(rows["HTML"]["repositories"]) == 1
        assert rows["Python"]["skill_id"] == "skill:python"
        assert [repo["url"] for repo in rows["Python"]["repositories"]] == [
            "https://github.com/synthetic/alpha",
            "https://github.com/synthetic/beta",
        ]
        assert rows["Jupyter Notebook"]["skill_id"] is None
        assert rows["React"]["skill_id"] is None
        assert body["unavailable"] == ["synthetic/private"]
    finally:
        app.dependency_overrides.pop(get_session, None)
