# lite-prompt

A read-only viewer for the AI prompts kept in a git repository. Open a GitHub repo or a local clone and it lists the
prompt files, shows each prompt's versions (one per change that reached the main line, with release tags), and
compares any two versions with word-level highlights (Chinese-aware), template-variable changes and a token
estimate.

It never writes to your repository and never calls a model.

```
liteprompt view ArthurGao/lite-rag   # http://127.0.0.1:8780 (cloned into ~/.cache/lite-prompt)
liteprompt view ../lite-rag          # a local clone, uncommitted edits included
liteprompt view                      # home page: open box + recent repos
```

Status: design only — see [`docs/lite-prompt-design.md`](docs/lite-prompt-design.md) (§15 stage plan).
