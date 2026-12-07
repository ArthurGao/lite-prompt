"""Discovery rules (design §7): glob / extension / mode tables, and `.lite-prompt.toml` parsing."""

from pathlib import Path

import pytest

from lite_prompt.discovery import TreeEntry, glob_match, select_prompts
from lite_prompt.repo_config import DEFAULTS, RepoConfig, parse_repo_config

BLOB = "a" * 40


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/prompts/**", "prompts/a.j2", True),
        ("**/prompts/**", "src/app/prompts/a.j2", True),
        ("**/prompts/**", "src/app/prompts/sub/deep/a.j2", True),
        ("**/prompts/**", "prompts.md", False),
        ("**/prompts/**", "myprompts/a.j2", False),
        ("**/prompts/**", "src/prompts", False),  # the directory itself is no file under it
        ("**/.venv/**", "lib/.venv/x/prompts/a.md", True),
        ("src/lite_cache/verifier_prompt_*.txt", "src/lite_cache/verifier_prompt_a.txt", True),
        ("src/lite_cache/verifier_prompt_*.txt", "src/lite_cache/sub/verifier_prompt_a.txt", False),
        ("src/*.md", "src/a/b.md", False),  # * never crosses a /
        ("src/?.md", "src/a.md", True),
        ("src/?.md", "src/ab.md", False),
        ("src/[ab].md", "src/b.md", True),
        ("src/[ab].md", "src/c.md", False),
        ("docs/**/*.md", "docs/a.md", True),
        ("docs/**/*.md", "docs/x/y/a.md", True),
        ("docs/**/*.md", "other/docs/a.md", False),
        ("**", "anything/at/all.txt", True),
        ("Prompts/**", "prompts/a.md", False),  # case-sensitive, as git paths are
        ("prompts/**", "prompts/a.md", True),
    ],
)
def test_glob_table(pattern: str, path: str, expected: bool) -> None:
    assert glob_match(pattern, path) is expected


def entry(path: str, mode: str = "100644", kind: str = "blob") -> TreeEntry:
    return TreeEntry(mode=mode, type=kind, object=BLOB, path=path)


def test_selects_by_include_exclude_extension_and_mode() -> None:
    entries = [
        entry("prompts/answer.j2"),
        entry("prompts/run.sh.j2", mode="100755"),  # executable regular file: a prompt
        entry("prompts/__init__.py"),  # extension not listed
        entry("prompts/link.md", mode="120000"),  # symlink
        entry("prompts/vendor", mode="160000", kind="commit"),  # submodule
        entry("app/.venv/lib/prompts/x.md"),  # excluded
        entry("app/node_modules/pkg/prompts/y.md"),  # excluded
        entry("README.md"),  # not under prompts/
        entry("deep/prompts/nested/system.MD"),  # extension check ignores case
        entry("prompts/notes.prompt.md"),
    ]
    assert [p.path for p in select_prompts(entries, DEFAULTS)] == [
        "deep/prompts/nested/system.MD",
        "prompts/answer.j2",
        "prompts/notes.prompt.md",
        "prompts/run.sh.j2",
    ]


def test_defaults_find_dotnet_prompt_files() -> None:
    """.NET conventions (2026-12-07): `Prompts/` with a capital P, Microsoft Prompty files anywhere,
    and Semantic Kernel's `skprompt.txt` plugin prompts — found without a `.lite-prompt.toml`."""
    entries = [
        entry("src/PPMai.Service/Prompts/ppm/steps.md"),
        entry("src/PPMai.Service/Prompts/PromptTemplates.cs"),  # code: the scanner's, not a file
        entry("src/Agents/review.prompty"),
        entry("src/Plugins/Writer/Summarize/skprompt.txt"),
        entry("src/Plugins/Writer/Summarize/config.json"),  # SK's settings, not the prompt
        entry("docs/notes.txt"),
    ]
    assert [p.path for p in select_prompts(entries, DEFAULTS)] == [
        "src/Agents/review.prompty",
        "src/PPMai.Service/Prompts/ppm/steps.md",
        "src/Plugins/Writer/Summarize/skprompt.txt",
    ]


def test_select_carries_blob() -> None:
    [prompt] = select_prompts([entry("prompts/a.md")], DEFAULTS)
    assert prompt.blob == BLOB


def test_custom_rules() -> None:
    config = RepoConfig(include=["src/lite_cache/verifier_prompt_*.txt"])
    entries = [entry("src/lite_cache/verifier_prompt_a.txt"), entry("prompts/a.md")]
    assert [p.path for p in select_prompts(entries, config)] == [
        "src/lite_cache/verifier_prompt_a.txt"
    ]


def test_defaults_match_design() -> None:
    # design §7 (2026-12-07: .NET conventions added)
    assert DEFAULTS.include == ["**/prompts/**", "**/Prompts/**", "**/*.prompty", "**/skprompt.txt"]
    assert DEFAULTS.exclude == ["**/.venv/**", "**/node_modules/**", "**/__pycache__/**"]
    assert ".py" not in DEFAULTS.extensions
    assert DEFAULTS.extensions[:2] == [".j2", ".jinja"]
    assert DEFAULTS.tag_pattern == "v*"


def test_parse_repo_config_overrides_given_keys() -> None:
    config = parse_repo_config(b'include = ["agents/**"]\ntag_pattern = "release-*"\n')
    assert config.include == ["agents/**"]
    assert config.tag_pattern == "release-*"
    assert config.exclude == DEFAULTS.exclude  # keys not given keep the defaults


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (b"include = [", "TOML"),
        (b'include = "prompts/**"\n', "include"),  # a string, not a list
        (b"surprise = 1\n", "surprise"),  # unknown key
        (b"tag_pattern = 3\n", "tag_pattern"),
        (b"\xff\xfe", "UTF-8"),
    ],
)
def test_parse_repo_config_rejects(raw: bytes, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        parse_repo_config(raw)


def test_cli_overrides_win_per_key(tmp_path: Path) -> None:
    """Defaults, then the repo's .lite-prompt.toml, then the command line, key by key (§7)."""
    from lite_prompt.discovery import discover
    from lite_prompt.git import Git
    from tests.repo_builder import RepoBuilder

    b = RepoBuilder(tmp_path / "r")
    b.write(".lite-prompt.toml", 'include = ["texts/**"]\ntag_pattern = "release-*"\n')
    b.write("texts/a.txt", "a\n")
    b.write("other/b.txt", "b\n")
    b.write("prompts/c.txt", "c\n")
    sha = b.commit("first")
    git = Git(b.root)

    repo_only = discover(git, sha)
    assert ([p.path for p in repo_only.prompts], repo_only.config_source) == (
        ["texts/a.txt"],
        "repo",
    )

    cli = discover(git, sha, overrides={"tag_pattern": "v*"})
    assert [p.path for p in cli.prompts] == ["texts/a.txt"]  # include still the repo's
    assert (cli.config.tag_pattern, cli.config_source) == ("v*", "cli")

    widened = discover(git, sha, overrides={"include": ["other/**", "prompts/**"]})
    assert [p.path for p in widened.prompts] == ["other/b.txt", "prompts/c.txt"]
    assert widened.config.tag_pattern == "release-*"


def test_cli_overrides_are_validated() -> None:
    from lite_prompt.repo_config import with_overrides

    with pytest.raises(ValueError, match="include"):
        with_overrides(DEFAULTS, {"include": ["bad\x00glob"]})
