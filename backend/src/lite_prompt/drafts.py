"""The unified patch of a draft (design §21). Pure: no git, no I/O. A draft's label and size
are checked by the request models (`contracts.DraftLabel`, `contracts.DraftText`).

The patch is built from texts the browser holds, so line endings are kept exactly as given
(`\\r\\n` stays in the line) and the end-of-file marker is written here, not left to difflib.
"""

from difflib import unified_diff
from itertools import islice

from lite_prompt.diff import split_lines

_NO_EOL = "\\ No newline at end of file\n"


def make_patch(path: str, base: str | None, text: str) -> str:
    """The `git apply` patch turning `base` into `text` at `path`. `base` None means a new file.
    Both sides name `path`: the patch is applied in a checkout where the file sits at its current
    path. No change gives the headers alone."""
    out = [f"diff --git a/{path} b/{path}\n"]
    if base is None:
        out += ["new file mode 100644\n", "--- /dev/null\n"]
    else:
        out.append(f"--- a/{path}\n")
    out.append(f"+++ b/{path}\n")
    old = split_lines(base) if base is not None else []
    diff = unified_diff(old, split_lines(text), lineterm="")
    for line in islice(diff, 2, None):  # difflib's own ---/+++ lines
        if line.startswith("@@"):
            out.append(line + "\n")
        elif line.endswith("\n"):
            out.append(line)
        else:  # a body line without a terminator is the file's last line
            out += [line + "\n", _NO_EOL]
    return "".join(out)
