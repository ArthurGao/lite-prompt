"""A large synthetic repository built in one `git fast-import` run (design §15 P2 timing bound).

Thousands of commits through `RepoBuilder` would mean thousands of subprocesses; fast-import
writes the whole history from one stream in well under a second.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from tests.repo_builder import AUTHOR, EPOCH

_WHO = f"{AUTHOR['GIT_AUTHOR_NAME']} <{AUTHOR['GIT_AUTHOR_EMAIL']}>"


@dataclass
class Synthetic:
    root: Path
    main_line: int  # commits on the first-parent chain, merges included
    prompts: list[str]
    tags_on_main: list[str] = field(default_factory=list)
    tags_off_main: list[str] = field(default_factory=list)


def _data(text: str) -> str:
    raw = text.encode("utf-8")
    return f"data {len(raw)}\n{text}\n"


def build_synthetic(
    root: Path,
    *,
    main_line: int = 5000,
    tags: int = 300,
    off_main: int = 50,
    prompts: int = 60,
) -> Synthetic:
    """`main_line` first-parent commits (each editing one prompt, round robin); `off_main` of them
    are `--no-ff` merges of a one-commit side branch that edits a prompt and carries a tag (the
    tag is reachable but off the main line); the other `tags - off_main` tags sit on main-line
    commits, alternately annotated and lightweight."""
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    paths = [f"prompts/p{i:03d}.md" for i in range(prompts)]
    out: list[str] = []
    mark = 0
    clock = int(EPOCH.timestamp())
    contents = {p: f"prompt {p}\n" for p in paths}
    synthetic = Synthetic(root, main_line, paths)
    merge_every = main_line // (off_main + 1)
    on_main_every = max(1, main_line // (tags - off_main + 1))
    prev: int | None = None

    def commit(ref: str, message: str, edits: dict[str, str], parents: list[int]) -> int:
        nonlocal mark, clock
        mark += 1
        clock += 60
        out.append(f"commit {ref}\nmark :{mark}\n")
        out.append(f"author {_WHO} {clock} +0000\ncommitter {_WHO} {clock} +0000\n")
        out.append(_data(message))
        if parents:
            out.append(f"from :{parents[0]}\n")
        for other in parents[1:]:
            out.append(f"merge :{other}\n")
        for path, text in edits.items():
            out.append(f"M 100644 inline {path}\n{_data(text)}")
        out.append("\n")
        return mark

    side_count = 0
    for i in range(main_line):
        path = paths[i % prompts]
        if i == 0:
            prev = commit("refs/heads/main", "init", dict(contents), [])
            continue
        assert prev is not None
        if i % merge_every == 0 and side_count < off_main:
            side_count += 1
            side_path = paths[(i * 7) % prompts]
            side = commit(
                f"refs/heads/side{side_count}",
                f"side {side_count}",
                {side_path: contents[side_path] + f"side edit {side_count}\n"},
                [prev],
            )
            name = f"v0.{side_count}.0-rc"
            out.append(f"reset refs/tags/{name}\nfrom :{side}\n\n")
            synthetic.tags_off_main.append(name)
            contents[side_path] += f"side edit {side_count}\n"
            merged = {side_path: contents[side_path]}
            prev = commit("refs/heads/main", f"merge side {side_count}", merged, [prev, side])
            continue
        contents[path] += f"edit {i}\n"
        prev = commit("refs/heads/main", f"edit {i}", {path: contents[path]}, [prev])
        on_main = len(synthetic.tags_on_main)
        if i % on_main_every == 0 and on_main < tags - off_main:
            name = f"v1.{on_main}.0"
            if on_main % 2:
                out.append(f"tag {name}\nfrom :{prev}\ntagger {_WHO} {clock} +0000\n")
                out.append(_data(f"release {name}"))
            else:
                out.append(f"reset refs/tags/{name}\nfrom :{prev}\n\n")
            synthetic.tags_on_main.append(name)
    stream = "".join(out).encode("utf-8")
    subprocess.run(["git", "fast-import", "--quiet"], cwd=root, input=stream, check=True)
    assert len(synthetic.tags_off_main) == off_main
    assert len(synthetic.tags_on_main) == tags - off_main
    return synthetic
