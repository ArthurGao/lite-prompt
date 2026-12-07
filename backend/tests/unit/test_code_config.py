"""`[code]` in `.lite-prompt.toml` (design §18.1, §18.2): which source files are scanned, and the
repo's own confirm / ignore lists."""

import pytest

from lite_prompt.code import Language
from lite_prompt.discovery import TreeEntry, select_code_files
from lite_prompt.repo_config import DEFAULTS, CodeConfig, parse_repo_config, with_overrides

BLOB = "b" * 40
EXTENSIONS: dict[str, Language] = {
    ".cs": "csharp",
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".mjs": "javascript",
}


def language_of(path: str) -> Language | None:
    return next((lang for ext, lang in EXTENSIONS.items() if path.endswith(ext)), None)


def entry(path: str, mode: str = "100644", kind: str = "blob") -> TreeEntry:
    return TreeEntry(mode=mode, type=kind, object=BLOB, path=path)


def test_code_defaults() -> None:
    code = DEFAULTS.code
    assert code.enabled is True
    assert code.languages == ["csharp", "python", "typescript", "javascript"]
    assert code.include == ["**"]
    assert (code.confirm, code.ignore) == ([], [])


@pytest.mark.parametrize(
    ("path", "selected"),
    [
        ("src/Acme.Service/DraftService.cs", True),
        ("app/rag/prompts.py", True),
        ("web/src/chat.tsx", True),
        ("scripts/build.mjs", True),
        ("README.md", False),  # no scanner language
        ("tests/test_rag.py", False),
        ("app/tests/conftest.py", False),
        ("src/Acme.Service.Tests/DraftServiceTests.cs", False),
        ("web/src/chat.test.ts", False),
        ("web/src/chat.spec.tsx", False),
        ("web/src/__tests__/chat.ts", False),
        ("app/test_utils.py", False),
        ("app/rag_test.py", False),
        ("src/Acme.Service/Resources.Designer.cs", False),
        ("src/Acme.Service/Model.g.cs", False),
        ("src/Acme.Service/obj/Debug/AssemblyInfo.cs", False),
        ("src/Acme.Service/bin/Release/x.cs", False),
        ("web/node_modules/openai/index.js", False),
        ("web/dist/app.js", False),
        ("web/build/app.js", False),
        ("vendor/lib/x.py", False),
        ("web/public/jquery.min.js", False),
        ("db/migrations/0001_init.py", False),
        ("src/Acme.Data/Migrations/20260101_Init.cs", False),
        ("app/.venv/lib/site.py", False),
    ],
)
def test_default_selection(path: str, selected: bool) -> None:
    got = [f.path for f in select_code_files([entry(path)], DEFAULTS.code, language_of)]
    assert got == ([path] if selected else [])


def test_selection_carries_blob_and_language_and_skips_non_regular_files() -> None:
    entries = [
        entry("b.py"),
        entry("a.cs"),
        entry("link.py", mode="120000"),
        entry("sub", mode="160000", kind="commit"),
    ]
    files = select_code_files(entries, DEFAULTS.code, language_of)
    assert [(f.path, f.blob, f.language) for f in files] == [
        ("a.cs", BLOB, "csharp"),
        ("b.py", BLOB, "python"),
    ]


def test_languages_include_exclude_and_disabled() -> None:
    entries = [entry("src/a.cs"), entry("src/b.py"), entry("tools/c.py"), entry("src/gen/d.py")]
    code = CodeConfig(languages=["python"], include=["src/**"], exclude=["**/gen/**"])
    assert [f.path for f in select_code_files(entries, code, language_of)] == ["src/b.py"]
    assert select_code_files(entries, CodeConfig(enabled=False), language_of) == []


def test_parse_code_table() -> None:
    config = parse_repo_config(
        b'include = ["agents/**"]\n'
        b"[code]\n"
        b'languages = ["csharp"]\n'
        b'exclude = ["legacy/**"]\n'
        b'confirm = ["src/Draft.cs#Acme.Draft.Build.text"]\n'
        b'ignore = ["src/Draft.cs#Acme.Draft.Log.message@2"]\n'
    )
    assert config.include == ["agents/**"]
    assert config.code.languages == ["csharp"]
    assert config.code.include == ["**"]  # not given: the default
    assert config.code.exclude == ["legacy/**"]
    assert config.code.confirm == ["src/Draft.cs#Acme.Draft.Build.text"]
    assert config.code.ignore == ["src/Draft.cs#Acme.Draft.Log.message@2"]


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (b'[code]\nlanguages = ["rust"]\n', "code.languages"),
        (b"[code]\nenabled = 3\n", "code.enabled"),
        (b"[code]\nsurprise = 1\n", "code.surprise"),
        (b'[code]\nconfirm = "a.py#x"\n', "code.confirm"),
        (b'[code]\nconfirm = [""]\n', "code.confirm"),
        (b'[code]\nignore = ["a.py#x\\ny"]\n', "code.ignore"),
        (b'[code]\nconfirm = ["a.py#x"]\nignore = ["a.py#x"]\n', "both confirm and ignore"),
        (b"code = 1\n", "code"),
    ],
)
def test_parse_code_table_rejects(raw: bytes, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        parse_repo_config(raw)


def test_command_line_overrides_keep_the_repos_code_table() -> None:
    config = parse_repo_config(b'[code]\nconfirm = ["a.py#x"]\n')
    merged = with_overrides(config, {"include": ["other/**"]})
    assert merged.include == ["other/**"]
    assert merged.code.confirm == ["a.py#x"]
