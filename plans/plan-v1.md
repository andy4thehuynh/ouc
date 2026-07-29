# ouc — ollama use-case CLI (v1 plan)

## Overview

Lightweight CLI that wraps `ollama ls` and adds a user-maintained USECASE column via CRUD. Local-only. Bash + fzf completion for model names on the second arg. Stdlib only.

## Branch

`ollama-usecase-cli` — no `claude-` prefix, no claude references in commits.

## Folder

`/home/alh/dev/ouc`

## Commands

| Command | Action |
|---|---|
| `ouc` (no args) | enhanced listing — `ollama ls` output + USECASE column (left-joined; `-` when no tag) |
| `ouc ls` | same as no-arg (alias) |
| `ouc ls --names` | bare model names, one per line (for completion + scripting) |
| `ouc show <model>` | print that model's use case; if missing, auto-suggest from name fragments + prompt to save |
| `ouc set <model> <text...>` | upsert use case (add or overwrite) |
| `ouc rm <model>` | delete use case (no-op if absent, exit 0) |
| `ouc install-completion` | print bash+fzf snippet to stdout for piping into `.bashrc` |

## Files

- `ouc/ouc.py` (~170 lines) — argparse subcommands, subprocess for `ollama ls`, sqlite3 for tags
- `ouc/test_ouc.py` — temp-DB round-trip asserts via `assert`, no framework
- `pyproject.toml` — entry point `ouc=ouc:main`, no runtime deps, Python ≥3.10
- `README.md` — ~15 lines: install + completion setup
- `plans/plan-v1.md` — this document

## Storage

SQLite at `~/.local/share/ouc/usecases.db`. Single table:

```sql
CREATE TABLE IF NOT EXISTS usecases(model_name TEXT PRIMARY KEY, usecase TEXT NOT NULL);
```

`# ponytail: sqlite over json — CRUD is one statement each, survives crashes, no manual load/dump. Single PK table; add columns when a real field is needed.`

## Model discovery

`subprocess.run(["ollama", "ls"], capture_output=True, text=True)` → parse the fixed-width table (skip header, split on whitespace, col 0 = name). No ollama binary → print error to stderr, exit 1. `# ponytail: subprocess over HTTP client — local rig, CLI is already there. v1.1 adds --host flag + urllib /api/tags for remote.`

## Auto-suggest (for `ouc show` on untagged models)

Keyword dict mapping lowercase name fragments → use case:

```python
SUGGESTIONS = {
  "coder": "Code generation",
  "code": "Code generation",
  "instruct": "Instruction following",
  "chat": "Conversational chat",
  "vision": "Vision / multimodal",
  "embed": "Embeddings",
  "cloud": "Cloud-hosted",
  "mini": "Lightweight / fast",
  "base": "Base model — fine-tune target",
}
```

`ouc show <model>` with no stored tag: lowercase the name, find first matching fragment, print suggestion, `input("Use case [Enter to accept, or type your own]: ")`. Empty enter → save suggestion; typed → save typed. No match → prompt with no default. `# ponytail: keyword dict, O(fragments) scan. Swap for a smarter matcher (embeddings, LLM call) if suggestions miss.`

## Completion (the v2 feature)

Dual-position bash completion, fzf when available, plain compgen fallback:

```bash
_ouc_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]}"
  if [ "$COMP_CWORD" -eq 1 ]; then
    COMPREPLY=( $(compgen -W "ls show set rm install-completion" -- "$cur") )
  elif [ "$COMP_CWORD" -eq 2 ]; then
    case "${COMP_WORDS[1]}" in ls|show|set|rm)
      if type _fzf_complete &>/dev/null; then
        _fzf_complete -- "$cur" < <(ouc ls --names)
      else
        COMPREPLY=( $(compgen -W "$(ouc ls --names)" -- "$cur") )
      fi ;;
    esac
  fi
}
complete -F _ouc_complete -o nospace ouc
```

Requires `eval "$(fzf --bash)"` already in `.bashrc` (fzf's standard setup). `ouc install-completion` prints this snippet + a reminder line. `# ponytail: dual-position completion; fzf optional, plain compgen fallback. zsh is a v1.1 add — same pattern, different file.`

## Tests

`test_ouc.py` — no framework, plain `assert`, temp sqlite DB via `tempfile`. Round-trips:

1. set → show returns it
2. set again (overwrite) → show returns new value
3. rm → show reports missing
4. rm missing model → exit 0, no error
5. `ls --names` matches models from a mocked `ollama ls` output
6. enhanced `ls` merges tag into the table at the right column

Run: `python test_ouc.py` → exits 0 silently on pass, raises on fail.

## Verification (post-implementation)

1. `cd /home/alh/dev/ouc && pip install -e .`
2. `ouc ls` → enhanced table with USECASE column
3. `ouc set qwen3-coder:480b-cloud "code gen"` → `ouc ls` shows it merged
4. `ouc show qwen3-coder:480b-cloud` → prints "code gen"
5. `ouc show gemma4:31b-cloud` → auto-suggests "Cloud-hosted", prompts
6. `ouc rm qwen3-coder:480b-cloud` → gone from `ouc ls`
7. `ouc ls --names` → bare names
8. `ouc install-completion >> ~/.bashrc && exec bash` → `ouc <TAB>` shows verbs; `ouc set <TAB>` opens fzf with model names
9. `python test_ouc.py` → all asserts pass

## Skipped (add when)

- **Remote ollama host (HTTP `/api/tags`)** — v1.1. One `--host` flag + one `urllib.request` function behind `if host != localhost`. Add when: typing `ouc` on a box that isn't the rig.
- **zsh completion** — same pattern, `_ouc` function + `compdef`. Add when: you move to zsh.
- **Second-arg verb completion** — `set`/`rm`/`show` already self-complete. Add when a second-arg verb you keep mistyping appears.
- **Richer tag fields (categories, confidence, multi-tag)** — single TEXT column is enough for now. Add when the one-field constraint bites.
- **TUI/prompt_toolkit picker** — fzf already does up/down/filter in C. Add when you want the picker inside the Python process.
- **Config file** — DB path + suggestion dict are hardcoded constants. Add when a second user or a non-default path is real.

## Install

```bash
cd /home/alh/dev/ouc
pip install -e .
ouc install-completion >> ~/.bashrc
exec bash
```