"""The P1 history scenario (design §15 P1 acceptance) as one scripted repository."""

from dataclasses import dataclass, field
from pathlib import Path

from tests.repo_builder import RepoBuilder

BODY = "".join(f"Rule {i}: answer from the sources only.\n" for i in range(1, 9))


@dataclass
class Scenario:
    builder: RepoBuilder
    shas: dict[str, str] = field(default_factory=dict)

    @property
    def root(self) -> Path:
        return self.builder.root


def build_scenario(root: Path) -> Scenario:
    """prompts/answer.j2: create (as qa.j2) → three edits → rename with edit → mode-only commit →
    feature branch of 3 commits merged with --no-ff → `merge -s ours` of a branch that changed it
    → evil merge. prompts/gone.md: created, edited, deleted, re-added. prompts/moved.md: renamed
    without an edit. Plus files discovery must skip."""
    b = RepoBuilder(root)
    s = Scenario(b)
    b.write("prompts/qa.j2", "Hello {{ name }}\n" + BODY)
    b.write("prompts/gone.md", "old gone\n")
    b.write("prompts/stay.md", "stay\n")
    b.write("prompts/__init__.py", "# not a prompt\n")
    b.write("README.md", "# repo\n")
    s.shas["create"] = b.commit("feat: qa prompt")
    for i in (1, 2, 3):
        b.write("prompts/qa.j2", b.read("prompts/qa.j2") + f"Edit {i}.\n")
        s.shas[f"edit{i}"] = b.commit(f"edit {i}")
    b.rename("prompts/qa.j2", "prompts/answer.j2")
    b.write("prompts/answer.j2", b.read("prompts/answer.j2").replace("Hello", "Hi"))
    b.rename("prompts/stay.md", "prompts/moved.md")
    s.shas["rename"] = b.commit("refactor: qa -> answer")
    b.chmod_x("prompts/answer.j2")
    s.shas["mode"] = b.commit("chore: make it executable")
    b.branch("feature")
    for i in (1, 2, 3):
        b.write("prompts/answer.j2", b.read("prompts/answer.j2") + f"Feature {i}.\n")
        s.shas[f"feature{i}"] = b.commit(f"feature {i}")
    b.switch("main")
    s.shas["merge"] = b.merge("feature", message="Merge feature")
    b.branch("discarded")
    b.write("prompts/answer.j2", b.read("prompts/answer.j2") + "Discarded.\n")
    b.commit("discarded change")
    b.switch("main")
    s.shas["ours"] = b.merge("discarded", message="Merge discarded (ours)", strategy="ours")
    b.branch("side")
    b.write("notes.txt", "side work\n")
    b.commit("side work")
    b.switch("main")
    evil = b.read("prompts/answer.j2") + "Evil.\n"
    s.shas["evil"] = b.merge("side", message="Merge side", edit={"prompts/answer.j2": evil})
    b.write("prompts/gone.md", "old gone, edited\n")
    s.shas["gone_edit"] = b.commit("edit gone")
    b.rm("prompts/gone.md")
    s.shas["gone_delete"] = b.commit("delete gone")
    b.write("prompts/gone.md", "new gone\n")
    s.shas["gone_readd"] = b.commit("re-add gone")
    return s
