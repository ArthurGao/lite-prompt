"""The e2e backend for Playwright (frontend/playwright.config.ts): a scripted git repository under
--root, its identity in --root/fixture.json (written before the server listens, so a healthy server
implies the file exists), served with the built frontend on --port. A second repository, not opened
by the server, is there for the home page's open box (its path: `open_path` in fixture.json)."""

import argparse
import json
import os
import shutil
from pathlib import Path

from lite_prompt import tokens
from lite_prompt.server.run import serve
from lite_prompt.sources import Repos
from lite_prompt.tokens import FakeCounter
from tests.repo_builder import RepoBuilder

CS = """namespace Fixture.Drafting;

public class DraftService
{{
    private const string SystemPrompt = "You are a drafting assistant. {rule} Never invent.";

    public string Log(string id) => $"Draft {{id}} queued for the fixture tenant, retrying later";
}}
"""


def build(root: Path) -> Path:
    if root.exists():
        shutil.rmtree(root)
    builder = RepoBuilder(root / "fixture-prompts")
    builder.write("prompts/answer.j2", "You answer from the sources below.\n")
    builder.write("prompts/route.txt", "Pick a route.\n")
    builder.write("src/DraftService.cs", CS.format(rule="Answer from the sources."))
    builder.commit("feat: answer prompt")
    builder.write("prompts/answer.j2", "You answer only from the sources below.\n")
    builder.write("src/DraftService.cs", CS.format(rule="Answer only from the sources."))
    builder.commit("fix: say only")
    builder.tag("v0.1.0")
    builder.write(
        "prompts/answer.j2", "You answer only from the sources below, {{ title }}.\n语气：简洁。\n"
    )
    sha = builder.commit("feat: address the reader")
    other = RepoBuilder(root / "other-prompts")
    other.write("prompts/greet.txt", "Greet the reader by name.\n")
    other.commit("feat: greet prompt")
    (root / "fixture.json").write_text(
        json.dumps({"name": builder.root.name, "sha": sha, "open_path": str(other.root)})
    )
    return builder.root


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--static", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    # outside pytest: keep the owner's git config (signing, hooks, default branch) out, as
    # tests/conftest.py does
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    # and no tokenizer download: estimates come from FakeCounter (words), as in tests/conftest.py
    tokens.default_counter = FakeCounter
    repo = build(args.root)
    repos = Repos()
    repo_id = repos.open_local(repo).repo_id
    fixture = json.loads((args.root / "fixture.json").read_text())
    (args.root / "fixture.json").write_text(json.dumps(fixture | {"repo_id": repo_id}))
    serve(repos, "127.0.0.1", args.port, args.static)


if __name__ == "__main__":
    main()
