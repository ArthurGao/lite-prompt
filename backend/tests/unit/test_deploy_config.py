from pathlib import Path

import pytest

from lite_prompt.deploy_config import DeployConfig, load_config
from lite_prompt.errors import SourceError

EXAMPLE = """
mode = "served"
public_origin = "https://Prompts.Example.org/"
refresh_minutes = 5

[[repos]]
source = "ArthurGao/lite-rag"
ref = "main"

[[repos]]
source = "ArthurGao/lite-mem"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "lite-prompt.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, EXAMPLE))
    assert config.mode == "served"
    assert config.public_origin == "https://prompts.example.org"
    assert config.refresh_minutes == 5
    assert [(r.source, r.ref) for r in config.repos] == [
        ("ArthurGao/lite-rag", "main"),
        ("ArthurGao/lite-mem", None),
    ]


def test_defaults(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, '[[repos]]\nsource = "o/r"\n'))
    assert (config.mode, config.public_origin, config.refresh_minutes) == ("local", None, 10)


def test_shipped_example_parses() -> None:
    example = Path(__file__).resolve().parents[3] / "deploy" / "lite-prompt.toml.example"
    config = load_config(example)
    assert config.mode == "served"
    assert config.public_origin is not None
    assert len(config.repos) >= 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('public_origin = "http://prompts.example.org"\n[[repos]]\nsource="o/r"', "https"),
        ('public_origin = "https://prompts.example.org/x"\n[[repos]]\nsource="o/r"', "origin"),
        ('public_origin = "https://u:p@prompts.example.org"\n[[repos]]\nsource="o/r"', "origin"),
        ('public_origin = "https://"\n[[repos]]\nsource="o/r"', "origin"),
        ('public_origin = "https://a.org?x=1"\n[[repos]]\nsource="o/r"', "origin"),
        ('mode = "public"\n[[repos]]\nsource="o/r"', "mode"),
        ("refresh_minutes = 0\n[[repos]]\nsource='o/r'", "refresh_minutes"),
        ("mode = 'served'", "repos"),
        ("repos = []", "repos"),
        ('[[repos]]\nsource = "o/r"\nbranch = "x"', "branch"),
        ('[[repos]]\nsource = ""', "source"),
        ("[[repos]\n", "line"),
        ('mode = "served"\n[[repos]]\nsource = "o/r"', "needs public_origin"),
        (
            'mode = "served"\npublic_origin = "https://a.org"\n[[repos]]\nsource = "/srv/x"',
            "GitHub sources only",
        ),
    ],
)
def test_invalid(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(SourceError, match=message):
        load_config(write(tmp_path, text))


def test_a_secret_in_the_file_is_refused_without_echoing_it(tmp_path: Path) -> None:
    """Secrets live in the environment only (§17.2); the error never repeats the value."""
    text = 'github_token = "ghp_FAKEsecretFAKE"\n[[repos]]\nsource = "o/r"\n'
    with pytest.raises(SourceError) as info:
        load_config(write(tmp_path, text))
    assert "github_token" in str(info.value)
    assert "ghp_FAKEsecretFAKE" not in str(info.value)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="cannot read"):
        load_config(tmp_path / "nope.toml")


def test_model_is_frozen() -> None:
    config = DeployConfig.model_validate({"repos": [{"source": "o/r"}]})
    with pytest.raises(ValueError, match="frozen"):
        config.mode = "served"  # type: ignore[misc]


def test_cors_origin_is_an_https_origin(tmp_path: Path) -> None:
    from lite_prompt.deploy_config import load_config

    good = tmp_path / "good.toml"
    good.write_text(
        'mode = "served"\npublic_origin = "https://api.example.org"\n'
        'cors_origin = "https://Lite-Prompt.vercel.app/"\n[[repos]]\nsource = "o/r"\n'
    )
    assert load_config(good).cors_origin == "https://lite-prompt.vercel.app"
    bad = tmp_path / "bad.toml"
    bad.write_text(
        'mode = "served"\npublic_origin = "https://api.example.org"\n'
        'cors_origin = "http://lite-prompt.vercel.app"\n[[repos]]\nsource = "o/r"\n'
    )
    with pytest.raises(SourceError, match="cors_origin"):
        load_config(bad)
