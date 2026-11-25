"""Use public GitHub language metadata as evidence for skill suggestions."""

import asyncio
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from skillgap.annotation.taxonomy import TechnologyVocabulary

MAX_REPOSITORIES = 5
MAX_SOURCE_LENGTH = 1500
DISCOVERY_LIMIT = 30
CACHE_TTL_SECONDS = 300
CACHE_MAX_ENTRIES = 128

USERNAME = r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?"
REPOSITORY = re.compile(rf"{USERNAME}/[a-z0-9_.-]{{1,100}}", re.IGNORECASE | re.ASCII)
PUBLIC_API = "https://api.github.com"


class GitHubImportError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class PublicRepository(BaseModel):
    full_name: str
    url: str
    fork: bool = False
    primary_language: str | None = None
    pushed_at: datetime | None = None


class PublicProfile(BaseModel):
    username: str
    display_name: str | None
    url: str
    avatar_url: str | None
    public_repositories: int


class RepositoryLookup(BaseModel):
    repositories: list[PublicRepository]
    unavailable: list[str]
    profile: PublicProfile | None = None
    next_page: int | None = None


class SuggestedLanguage(BaseModel):
    name: str
    skill_id: str | None
    repositories: list[PublicRepository]


class GitHubSkillProposal(BaseModel):
    suggestions: list[SuggestedLanguage]
    unavailable: list[str]


def _valid_repository(value: str) -> bool:
    return bool(REPOSITORY.fullmatch(value)) and value.split("/")[1] not in {".", ".."}


def _unique_repositories(repositories: list[str]) -> list[str]:
    unique: dict[str, str] = {}
    for reference in repositories:
        if not _valid_repository(reference):
            raise GitHubImportError(422, "Use a GitHub repository name in owner/repository format.")
        unique.setdefault(reference.casefold(), reference)
    if not 1 <= len(unique) <= MAX_REPOSITORIES:
        raise GitHubImportError(
            422,
            f"Choose between 1 and {MAX_REPOSITORIES} public repositories.",
        )
    return list(unique.values())


def _parse_source(source: str) -> tuple[str | None, list[str]]:
    value = source.strip()
    if re.fullmatch(USERNAME, value.removeprefix("@"), flags=re.IGNORECASE | re.ASCII):
        return value.removeprefix("@").lower(), []

    references = []
    for item in re.split(r"[\s,]+", value):
        if item.lower().startswith("github.com/"):
            item = f"https://{item}"
        try:
            url = urlsplit(item)
        except ValueError as error:
            raise GitHubImportError(
                422,
                "Enter a GitHub username or public repository links.",
            ) from error
        if url.scheme not in {"http", "https"} or url.netloc.lower() != "github.com":
            raise GitHubImportError(422, "Enter a GitHub username or public repository links.")
        reference = url.path.removeprefix("/").removesuffix("/").removesuffix(".git")
        if not _valid_repository(reference):
            raise GitHubImportError(
                422, "Use repository links like https://github.com/owner/project."
            )
        references.append(reference)
    return None, _unique_repositories(references)


@dataclass(frozen=True)
class GitHubResponse:
    payload: object
    has_next_page: bool


_cache: OrderedDict[str, tuple[float, GitHubResponse]] = OrderedDict()


async def _get_json(client: httpx.AsyncClient, path: str) -> GitHubResponse:
    cached = _cache.get(path)
    if cached and cached[0] > time.monotonic():
        _cache.move_to_end(path)
        return cached[1]
    try:
        response = await client.get(path)
    except httpx.RequestError as error:
        raise GitHubImportError(
            502,
            "GitHub could not be reached. Try again in a moment.",
        ) from error

    if response.status_code == 429 or (
        response.status_code == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
            or "rate limit" in response.text.casefold()
        )
    ):
        raise GitHubImportError(429, "GitHub’s request limit was reached. Try again later.")
    if response.status_code in {301, 302, 403, 404, 410, 451}:
        raise GitHubImportError(404, "GitHub could not find a public profile or repository there.")
    if not response.is_success:
        raise GitHubImportError(502, "GitHub is temporarily unavailable. Try again in a moment.")
    try:
        payload: object = response.json()
    except ValueError as error:
        raise GitHubImportError(
            502,
            "GitHub returned a response that could not be read.",
        ) from error

    result = GitHubResponse(payload, "next" in response.links)
    _cache[path] = (time.monotonic() + CACHE_TTL_SECONDS, result)
    _cache.move_to_end(path)
    if len(_cache) > CACHE_MAX_ENTRIES:
        _cache.popitem(last=False)
    return result


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=PUBLIC_API,
        timeout=6.0,
        follow_redirects=False,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Temporal-Skills-Engine",
            "X-GitHub-Api-Version": "2026-03-10",
        },
    )


def _repository(payload: object) -> PublicRepository | None:
    if not isinstance(payload, dict) or payload.get("private") is not False:
        return None
    full_name = payload.get("full_name")
    if not isinstance(full_name, str) or not _valid_repository(full_name):
        return None
    language = payload.get("language")
    pushed_at = payload.get("pushed_at")
    try:
        pushed = datetime.fromisoformat(pushed_at) if isinstance(pushed_at, str) else None
    except ValueError:
        pushed = None
    return PublicRepository(
        full_name=full_name,
        url=f"https://github.com/{full_name}",
        fork=payload.get("fork") is True,
        primary_language=(
            language.strip() if isinstance(language, str) and language.strip() else None
        ),
        pushed_at=pushed,
    )


async def _lookup_profile(client: httpx.AsyncClient, username: str) -> PublicProfile:
    payload = (await _get_json(client, f"/users/{username}")).payload
    if not isinstance(payload, dict):
        raise GitHubImportError(502, "GitHub returned profile data that could not be read.")
    login = payload.get("login")
    count = payload.get("public_repos")
    if not isinstance(login, str) or login.casefold() != username or type(count) is not int:
        raise GitHubImportError(502, "GitHub returned profile data that could not be read.")
    name = payload.get("name")
    avatar = payload.get("avatar_url")
    return PublicProfile(
        username=login,
        display_name=name.strip() if isinstance(name, str) and name.strip() else None,
        url=f"https://github.com/{login}",
        avatar_url=(
            avatar if isinstance(avatar, str) and avatar.startswith(
                "https://avatars.githubusercontent.com/"
            ) else None
        ),
        public_repositories=count,
    )


async def _lookup_repository(client: httpx.AsyncClient, reference: str) -> PublicRepository:
    payload = (await _get_json(client, f"/repos/{reference.casefold()}")).payload
    repository = _repository(payload)
    if not repository or repository.full_name.casefold() != reference.casefold():
        raise GitHubImportError(404, "One or more repositories are unavailable or private.")
    return repository


async def _fetch_languages(client: httpx.AsyncClient, reference: str) -> list[str]:
    payload = (await _get_json(client, f"/repos/{reference.casefold()}/languages")).payload
    if not isinstance(payload, dict):
        raise GitHubImportError(502, "GitHub returned language data that could not be read.")
    return [
        label
        for label, size in payload.items()
        if isinstance(label, str) and label.strip() and type(size) is int and size > 0
    ]


def _partition_results[T](
    references: list[str], results: list[T | BaseException]
) -> tuple[list[tuple[str, T]], list[str]]:
    found = []
    unavailable = []
    failures = []
    for reference, result in zip(references, results, strict=True):
        if isinstance(result, GitHubImportError):
            failures.append(result)
            unavailable.append(reference)
        elif isinstance(result, BaseException):
            raise result
        else:
            found.append((reference, result))
    if not found and failures:
        # Surface an actionable upstream error if every request failed.
        raise max(failures, key=lambda error: (error.status == 429, error.status == 502))
    return found, unavailable


async def lookup_repositories(source: str, page: int = 1) -> RepositoryLookup:
    username, references = _parse_source(source)
    if not username and page != 1:
        raise GitHubImportError(422, "Only username searches have more repository pages.")
    async with _client() as client:
        if username:
            result = await _get_json(
                client,
                f"/users/{username}/repos?type=owner&sort=pushed&per_page={DISCOVERY_LIMIT}"
                f"&page={page}",
            )
            data = result.payload
            if not isinstance(data, list):
                raise GitHubImportError(502, "GitHub returned a response that could not be read.")
            repositories = [
                repo
                for item in data
                if (repo := _repository(item)) is not None
                and not repo.fork
                and repo.full_name.split("/")[0].casefold() == username
                and not item.get("is_template")
            ]
            return RepositoryLookup(
                repositories=repositories[:DISCOVERY_LIMIT],
                unavailable=[],
                profile=await _lookup_profile(client, username) if page == 1 else None,
                next_page=page + 1 if result.has_next_page else None,
            )

        results = await asyncio.gather(
            *(_lookup_repository(client, reference) for reference in references),
            return_exceptions=True,
        )
    found, unavailable = _partition_results(references, results)
    return RepositoryLookup(
        repositories=[repo for _, repo in found],
        unavailable=unavailable,
    )


async def propose_github_skills(
    repositories: list[str],
    vocabulary: TechnologyVocabulary,
) -> GitHubSkillProposal:
    references = _unique_repositories(repositories)
    async with _client() as client:
        results = await asyncio.gather(
            *(_fetch_languages(client, reference) for reference in references),
            return_exceptions=True,
        )
    found, unavailable = _partition_results(references, results)

    language_terms = sorted(
        (
            term
            for term in vocabulary.terms
            if term.kind == "language" or (term.kind is None and term.category == "Languages")
        ),
        key=lambda term: (term.id.startswith("llm-"), term.id),
    )
    labels = {
        label.casefold(): term
        for term in reversed(language_terms)
        for label in (term.name, *term.aliases)
    }
    suggestions: dict[str, SuggestedLanguage] = {}
    for reference, languages in found:
        repository = PublicRepository(full_name=reference, url=f"https://github.com/{reference}")
        for label in languages:
            term = labels.get(label.casefold())
            key = term.id if term else label.casefold()
            suggestion = suggestions.setdefault(
                key,
                SuggestedLanguage(
                    name=term.name if term else label,
                    skill_id=term.id if term else None,
                    repositories=[],
                ),
            )
            if repository not in suggestion.repositories:
                suggestion.repositories.append(repository)
    return GitHubSkillProposal(
        suggestions=sorted(
            suggestions.values(), key=lambda row: (-len(row.repositories), row.name.casefold())
        ),
        unavailable=unavailable,
    )
