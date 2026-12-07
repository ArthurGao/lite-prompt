"""P4 acceptance across tracks (design §15): a GitHub source's prompts, versions and content come
through the history API, with blobs fetched on demand through the clone's own git settings, and no
working-copy row (a cache clone has no checkout, design §8.4)."""

from pathlib import Path

from lite_prompt.sources import Repos
from tests.api import Api
from tests.remotes import advance, settings_for
from tests.repo_builder import RepoBuilder


def test_github_source_through_the_history_api(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    builder, bare = remote
    _, first = built
    second = advance(builder, bare, "Hi {{ name }}\n")
    repos = Repos(github=settings_for(tmp_path))
    detail = repos.open_github("owner/lite-rag")
    api = Api(repos, detail.repo_id)
    at = detail.sha
    assert at == second

    prompts = api.get("prompts", at=at)
    assert [(p["path"], p["versions"], p["modified"]) for p in prompts["prompts"]] == [
        ("prompts/a.j2", 2, False)
    ]
    versions = api.get("versions", at=at, path="prompts/a.j2")
    assert [(v["rev"], v["kind"], v["number"]) for v in versions["versions"]] == [
        (second, "commit", 2),
        (first, "commit", 1),
    ]
    old = api.get("content", at=at, path="prompts/a.j2", rev=first)  # asserts 200, shows the body
    assert old["text"] == "Hello {{ name }}\n"
