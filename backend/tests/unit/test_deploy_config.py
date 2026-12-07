import re
from pathlib import Path

import pytest

from lite_prompt.deploy_config import (
    AssistConfig,
    DeployConfig,
    load_codes,
    load_config,
    parse_codes,
    secret_env_names,
)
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


GATEWAY_REVIEW = """
[[repos]]
source = "o/r"

[review]
max_calls_per_day = 50
[review.models]
backend = "gateway"
model = "claude-sub"
[review.models.backends.gateway]
type = "gateway"
api_key_env = "LITE_PROMPT_GATEWAY_TOKEN"
"""


def test_review_is_optional(tmp_path: Path) -> None:
    assert load_config(write(tmp_path, '[[repos]]\nsource = "o/r"\n')).review is None


def test_review_with_the_gateway(tmp_path: Path) -> None:
    review = load_config(write(tmp_path, GATEWAY_REVIEW)).review
    assert review is not None
    assert review.max_calls_per_day == 50
    assert review.models == {
        "backend": "gateway",
        "model": "claude-sub",
        "backends": {"gateway": {"type": "gateway", "api_key_env": "LITE_PROMPT_GATEWAY_TOKEN"}},
    }


def test_review_budget_defaults_to_200(tmp_path: Path) -> None:
    text = '[[repos]]\nsource = "o/r"\n[review.models]\nbackend = "ollama"\nmodel = "m"\n'
    review = load_config(write(tmp_path, text)).review
    assert review is not None
    assert review.max_calls_per_day == 200


def example_review_blocks() -> list[str]:
    """The shipped example's commented `[review]` blocks, uncommented: the gateway one as is,
    and the API one in place of the gateway's `[review.models]`."""
    example = Path(__file__).resolve().parents[3] / "deploy" / "lite-prompt.toml.example"
    lines = example.read_text().split("\n")
    start = lines.index("# [review]")
    end = next(i for i, line in enumerate(lines) if line.startswith("# Model assistant"))
    block = [line.removeprefix("# ") for line in lines[start:end] if line.startswith("# ")]
    toml = [line.split("  #")[0] for line in block if re.match(r"\[[\w.]+\]$|\w+ = ", line)]
    api = toml.index("[review.models]", toml.index("[review.models]") + 1)
    head = ['[[repos]]\nsource = "o/r"']
    return [
        "\n".join(head + toml[:api]),
        "\n".join(head + toml[:2] + toml[api:]),
    ]


def test_the_examples_review_blocks_parse(tmp_path: Path) -> None:
    gateway, api = example_review_blocks()
    got = load_config(write(tmp_path, gateway)).review
    assert got is not None
    assert got.models["backends"]["gateway"] == {
        "type": "gateway",
        "api_key_env": "LITE_PROMPT_GATEWAY_TOKEN",
    }
    assert "base_url" not in got.models["backends"]["gateway"]  # the profile's default address
    got = load_config(write(tmp_path, api)).review
    assert got is not None
    assert (got.models["backend"], got.models["max_output_tokens"]) == ("anthropic", 400)


@pytest.mark.parametrize(
    ("models", "where"),
    [
        (
            'backend = "gateway"\nmodel = "m"\n[review.models.backends.gateway]\ntype = "gatewy"',
            "type",
        ),
        ('backend = "gateway"', "model"),
        ('backend = "ollama"\nmodel = "m"\ntemperature = 9', "temperature"),
        ('backend = "ollama"\nmodel = "m"\napi_key = "sk-FAKEsecretFAKE"', "api_key"),
    ],
)
def test_a_bad_review_model_config_is_refused_without_echoing_values(
    tmp_path: Path, models: str, where: str
) -> None:
    text = f'[[repos]]\nsource = "o/r"\n[review.models]\n{models}\n'
    with pytest.raises(SourceError, match=r"review\.models") as info:
        load_config(write(tmp_path, text))
    message = str(info.value)
    assert where in message
    assert "sk-FAKEsecretFAKE" not in message
    assert "gatewy" not in message


def test_a_negative_review_budget_is_refused(tmp_path: Path) -> None:
    text = GATEWAY_REVIEW.replace("max_calls_per_day = 50", "max_calls_per_day = -1")
    with pytest.raises(SourceError, match="max_calls_per_day"):
        load_config(write(tmp_path, text))


def test_review_needs_models(tmp_path: Path) -> None:
    text = '[[repos]]\nsource = "o/r"\n[review]\nmax_calls_per_day = 5\n'
    with pytest.raises(SourceError, match=r"review\.models"):
        load_config(write(tmp_path, text))


ASSIST = """
[[repos]]
source = "o/r"

[assist]
calls_per_code_per_day = 7
[assist.models]
backend = "gateway"
model = "claude-sub"
[assist.models.backends.gateway]
type = "gateway"
api_key_env = "LITE_PROMPT_GATEWAY_TOKEN"
"""
A20 = "a" * 20
B20 = "b" * 20


def test_assist_is_optional(tmp_path: Path) -> None:
    assert load_config(write(tmp_path, '[[repos]]\nsource = "o/r"\n')).assist is None


def test_assist_defaults_and_models(tmp_path: Path) -> None:
    assist = load_config(write(tmp_path, ASSIST)).assist
    assert assist is not None
    assert assist.codes_env == "LITE_PROMPT_ASSIST_CODES"
    assert assist.calls_per_code_per_day == 7
    assert assist.calls_per_day == 100
    assert assist.calls_per_ip_per_minute == 5
    assert assist.bad_codes_per_ip_per_hour == 10
    assert assist.models == {
        "backend": "gateway",
        "model": "claude-sub",
        "backends": {"gateway": {"type": "gateway", "api_key_env": "LITE_PROMPT_GATEWAY_TOKEN"}},
    }


def test_assist_needs_models(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match=r"assist\.models"):
        load_config(write(tmp_path, '[[repos]]\nsource = "o/r"\n[assist]\n'))


def test_a_bad_assist_model_config_is_refused_without_echoing_values(tmp_path: Path) -> None:
    text = (
        '[[repos]]\nsource = "o/r"\n[assist.models]\n'
        'backend = "ollama"\nmodel = "m"\napi_key = "sk-FAKEsecretFAKE"\n'
    )
    with pytest.raises(SourceError, match=r"assist\.models") as info:
        load_config(write(tmp_path, text))
    assert "api_key" in str(info.value)
    assert "sk-FAKEsecretFAKE" not in str(info.value)


def test_parse_codes_trims_spaces() -> None:
    assert parse_codes(f"owner:{A20}, hm-1 : {B20} ") == {"owner": A20, "hm-1": B20}


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        f"Owner:{A20}",
        f"{'n' * 33}:{A20}",
        f":{A20}",
        "owner:" + "a" * 19,
        f"owner:{A20},owner:{B20}",
        f"one:{A20},two:{A20}",
        f"owner{A20}",
        "owner:" + "a" * 10 + ":" + "a" * 10,
        "owner:" + "a" * 10 + " " + "a" * 10,
        f"owner:{A20},,hm:{B20}",
    ],
)
def test_parse_codes_refuses_bad_input_naming_the_variable_not_a_code(raw: str) -> None:
    with pytest.raises(SourceError) as info:
        parse_codes(raw)
    message = str(info.value)
    assert "LITE_PROMPT_ASSIST_CODES" in message
    assert A20 not in message
    assert B20 not in message
    assert "aaaaaaaaaa" not in message


def test_load_codes_reads_the_variable_named_by_the_config() -> None:
    config = AssistConfig(models={"backend": "ollama", "model": "m"}, codes_env="LITE_PROMPT_MY")
    assert load_codes(config, {"LITE_PROMPT_MY": f"owner:{A20}"}) == {"owner": A20}


@pytest.mark.parametrize(
    "environ", [{}, {"LITE_PROMPT_ASSIST_CODES": ""}, {"LITE_PROMPT_ASSIST_CODES": "  "}]
)
def test_load_codes_refuses_an_unset_or_empty_variable(environ: dict[str, str]) -> None:
    config = AssistConfig(models={"backend": "ollama", "model": "m"})
    with pytest.raises(SourceError, match="LITE_PROMPT_ASSIST_CODES"):
        load_codes(config, environ)


def test_load_codes_error_never_contains_a_code() -> None:
    config = AssistConfig(models={"backend": "ollama", "model": "m"})
    with pytest.raises(SourceError) as info:
        load_codes(config, {"LITE_PROMPT_ASSIST_CODES": f"Owner:{A20}"})
    assert "LITE_PROMPT_ASSIST_CODES" in str(info.value)
    assert A20 not in str(info.value)


def test_the_examples_assist_block_parses(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[3] / "deploy" / "lite-prompt.toml.example"
    lines = example.read_text().split("\n")
    start = lines.index("# [assist]")
    block = [line.removeprefix("# ") for line in lines[start:] if line.startswith("# ")]
    toml = [line.split("  #")[0] for line in block]
    text = "\n".join(['[[repos]]\nsource = "o/r"', *toml])
    assist = load_config(write(tmp_path, text)).assist
    assert assist is not None
    assert assist.calls_per_code_per_day == 30
    assert assist.models["backends"]["gateway"]["type"] == "gateway"


@pytest.mark.parametrize(
    "codes_env",
    ["owner:owner-code-0123456789abcdef", "MY_CODES", "LITE_PROMPT_", "lite_prompt_codes", "X"],
)
def test_codes_env_must_be_a_lite_prompt_variable(tmp_path: Path, codes_env: str) -> None:
    """Every LITE_PROMPT_ variable is kept from git (design §20.3), so the codes live under that
    prefix; a refusal names the field, never what was written there (it may be a code)."""
    text = (
        f'[[repos]]\nsource = "o/r"\n[assist]\ncodes_env = "{codes_env}"\n'
        '[assist.models]\nbackend = "ollama"\nmodel = "m"\n'
    )
    with pytest.raises(SourceError, match=r"assist\.codes_env") as info:
        load_config(write(tmp_path, text))
    assert repr(codes_env) not in str(info.value)  # the pattern is named, the value never
    assert "owner-code" not in str(info.value)


def test_codes_env_takes_any_lite_prompt_name() -> None:
    config = AssistConfig(models={"backend": "ollama", "model": "m"}, codes_env="LITE_PROMPT_HM_2")
    assert config.codes_env == "LITE_PROMPT_HM_2"


def test_secret_env_names_are_every_model_key_the_config_reads(tmp_path: Path) -> None:
    """What git must never see beyond LITE_PROMPT_*: each backend's `api_key_env` in `[review]`
    and `[assist]`, and the key a role reads by its backend type's default."""
    text = (
        '[[repos]]\nsource = "o/r"\n'
        '[review.models]\nbackend = "anthropic"\nmodel = "claude"\n'
        '[assist.models]\nbackend = "gw"\nmodel = "m"\n'
        '[assist.models.backends.gw]\ntype = "gateway"\napi_key_env = "MY_GATEWAY_TOKEN"\n'
        '[assist.models.backends.spare]\ntype = "openai"\napi_key_env = "MY_SPARE_KEY"\n'
    )
    names = secret_env_names(load_config(write(tmp_path, text)))
    assert names == {"ANTHROPIC_API_KEY", "MY_GATEWAY_TOKEN", "MY_SPARE_KEY"}
    assert secret_env_names(load_config(write(tmp_path, '[[repos]]\nsource = "o/r"\n'))) == set()


def test_parse_codes_takes_a_32_character_name() -> None:
    assert parse_codes(f"{'n' * 32}:{A20}") == {"n" * 32: A20}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("calls_per_code_per_day", -1),
        ("calls_per_day", -1),
        ("calls_per_ip_per_minute", 0),
        ("calls_per_ip_per_minute", -1),
        ("bad_codes_per_ip_per_hour", 0),
        ("bad_codes_per_ip_per_hour", -1),
    ],
)
def test_assist_limits_below_their_floor_are_refused(
    tmp_path: Path, field: str, value: int
) -> None:
    text = (
        f'[[repos]]\nsource = "o/r"\n[assist]\n{field} = {value}\n'
        '[assist.models]\nbackend = "ollama"\nmodel = "m"\n'
    )
    with pytest.raises(SourceError, match=rf"assist\.{field}"):
        load_config(write(tmp_path, text))


def test_assist_daily_budgets_may_be_zero(tmp_path: Path) -> None:
    """0 turns the assistant's calls off without removing `[assist]`; the per-address limits
    stay at least 1."""
    text = (
        '[[repos]]\nsource = "o/r"\n[assist]\ncalls_per_code_per_day = 0\ncalls_per_day = 0\n'
        '[assist.models]\nbackend = "ollama"\nmodel = "m"\n'
    )
    assist = load_config(write(tmp_path, text)).assist
    assert assist is not None
    assert (assist.calls_per_code_per_day, assist.calls_per_day) == (0, 0)


def compose_environment(name: str) -> set[str]:
    """The variable names a deploy compose file gives its services (`environment:` maps)."""
    deploy = Path(__file__).resolve().parents[3] / "deploy"
    names: set[str] = set()
    inside: int | None = None  # the indent of the `environment:` key being read
    for line in (deploy / name).read_text().split("\n"):
        indent = len(line) - len(line.lstrip())
        if line.strip() == "environment:":
            inside = indent
        elif inside is not None and line.strip() and not line.lstrip().startswith("#"):
            if indent <= inside:
                inside = None
            elif m := re.match(r"\s+([A-Z][A-Z0-9_]*):", line):
                names.add(m.group(1))
    return names


def test_every_variable_the_example_names_reaches_the_app(tmp_path: Path) -> None:
    """Final review C1: the app's container gets only the variables compose lists, so every
    secret the example's `[review]` / `[assist]` read (the codes, the gateway's token) is in
    compose.yaml or the gateway overlay; else a served start with `[assist]` is refused."""
    example = Path(__file__).resolve().parents[3] / "deploy" / "lite-prompt.toml.example"
    lines = example.read_text().split("\n")
    start = lines.index("# [assist]")
    block = [line.removeprefix("# ") for line in lines[start:] if line.startswith("# ")]
    assist = [line.split("  #")[0] for line in block]
    gateway, _ = example_review_blocks()
    config = load_config(write(tmp_path, "\n".join([gateway, *assist])))
    assert config.assist is not None and config.review is not None
    needed = secret_env_names(config) | {config.assist.codes_env}
    assert needed == {"LITE_PROMPT_GATEWAY_TOKEN", "LITE_PROMPT_ASSIST_CODES"}
    given = compose_environment("compose.yaml") | compose_environment("compose.gateway.yaml")
    assert needed - given == set()
