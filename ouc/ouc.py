"""ouc — ollama use-case CLI.

Wraps `ollama ls` and adds a user-maintained USECASE column via CRUD.
Local-only. Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import signal
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

DB_PATH = Path(os.environ.get("OUC_DB", Path.home() / ".local/share/ouc/usecases.db"))

# ponytail: minimal ANSI, auto-gated by TTY + NO_COLOR. No deps, no config.
# Pipes/redirects get plain text automatically. Honors https://no-color.org.
_ANSI = {
  "dim": "\033[2m",
  "bold": "\033[1m",
  "cyan": "\033[36m",
  "reset": "\033[0m",
}


def _color_on() -> bool:
  return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def _c(name: str, text: str) -> str:
  """Wrap text in an ANSI code if colors are enabled, else pass through."""
  if not _color_on():
    return text
  return f"{_ANSI[name]}{text}{_ANSI['reset']}"

# ponytail: keyword dict, O(fragments) scan. Swap for a smarter matcher
# (embeddings, LLM call) if suggestions miss.
SUGGESTIONS: dict[str, str] = {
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

# ponytail: fixed 40-item catalog, alphabetized for fzf browsing. Per-model
# use-case lists (filtering by model category) is a v2 add — would need a
# model→category mapping or a model_usecases table. This covers the 90% case.
USE_CASES: list[str] = [
  "API design",
  "Brainstorming",
  "Bug fixing",
  "Code completion",
  "Code explanation",
  "Code generation",
  "Code refactoring",
  "Code review",
  "Content generation",
  "Conversational chat",
  "Creative writing",
  "Data analysis",
  "Data extraction",
  "Documentation generation",
  "Editing / rewriting",
  "Email drafting",
  "Embeddings / retrieval",
  "Fine-tuning / training base",
  "Function calling / tool use",
  "Grammar correction",
  "Instruction following",
  "Math / arithmetic",
  "Named entity recognition",
  "OCR / document parsing",
  "Paraphrasing",
  "Planning / task breakdown",
  "Proofreading",
  "Question answering",
  "Reasoning / chain-of-thought",
  "Regex generation",
  "Report generation",
  "Roleplay / persona",
  "SQL generation",
  "Sentiment analysis",
  "Shell commands",
  "Text classification",
  "Text summarization",
  "Text translation",
  "Unit test generation",
  "Vision / image understanding",
]

COMPLETION_SNIPPET = r'''# ouc completion — fzf picker when available, plain compgen fallback.
# ponytail: call `fzf` directly instead of `_fzf_complete`, which only
# fires on the `**` trigger. Direct fzf opens the picker on bare <TAB>.
#
# Three fixes that make fzf-inside-completion actually work:
#   1. COMP_WORDBREAKS strips ':' at SOURCE TIME (not in the function —
#      bash tokenizes COMP_WORDS before calling us, so a local inside
#      the function is too late). Model names like gemma4:31b-cloud stay
#      whole; COMP_CWORD advances 2->3 correctly so the use-case branch
#      fires. Global change to the shell session; safe in practice.
#   2. bind '\e[0n' -> redraw-current-line once at source time, then
#      printf '\e[5n' after each fzf pick. fzf trashes the prompt on
#      exit; \e[5n asks the terminal for a status response (\e[0n),
#      which readline catches and redraws. Replicates what fzf's own
#      completion file does.
#   3. No </dev/tty redirect — fzf opens /dev/tty itself for key input;
#      redirecting stdin clobbers the piped list and fzf falls back to
#      $FZF_DEFAULT_COMMAND (fd), which fails.
COMP_WORDBREAKS=${COMP_WORDBREAKS//:}
_ouc_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]}"
  if [ "$COMP_CWORD" -eq 1 ]; then
    COMPREPLY=( $(compgen -W "ls show set rm install-completion" -- "$cur") )
  elif [ "$COMP_CWORD" -eq 2 ]; then
    case "${COMP_WORDS[1]}" in ls|show|set|rm)
      local models
      models=$(ouc ls --models 2>/dev/null)
      if [ -n "$models" ] && type fzf &>/dev/null; then
        local picked
        picked=$(printf '%s\n' "$models" | fzf --height=40% --reverse --query="$cur" --prompt="ouc ${COMP_WORDS[1]}> ")
        [ -n "$picked" ] && COMPREPLY=("$picked")
        printf '\e[5n'
      else
        COMPREPLY=( $(compgen -W "$models" -- "$cur") )
      fi ;;
    esac
  elif [ "$COMP_CWORD" -eq 3 ] && [ "${COMP_WORDS[1]}" = "set" ]; then
    local usecases
    usecases=$(ouc ls --usecases 2>/dev/null)
    if [ -n "$usecases" ] && type fzf &>/dev/null; then
      local picked
      picked=$(printf '%s\n' "$usecases" | fzf --height=40% --reverse --query="$cur" --prompt="ouc set ${COMP_WORDS[2]}> ")
      [ -n "$picked" ] && COMPREPLY=("$picked")
      printf '\e[5n'
    else
      COMPREPLY=( $(compgen -W "$usecases" -- "$cur") )
    fi
  fi
}
bind '"\e[0n": redraw-current-line' 2>/dev/null
complete -F _ouc_complete ouc
# Requires: fzf on PATH (sourced via key-bindings.bash or `fzf --bash` on >=0.48).
'''


def db_connect() -> sqlite3.Connection:
  DB_PATH.parent.mkdir(parents=True, exist_ok=True)
  conn = sqlite3.connect(DB_PATH)
  conn.execute(
    "CREATE TABLE IF NOT EXISTS usecases("
    "model_name TEXT PRIMARY KEY, usecase TEXT NOT NULL)"
  )
  conn.commit()
  return conn


def ollama_ls_raw() -> str:
  """Return raw `ollama ls` stdout. Exit 1 if ollama is missing/fails."""
  try:
    r = subprocess.run(
      ["ollama", "ls"], capture_output=True, text=True, check=True
    )
    return r.stdout
  except FileNotFoundError:
    print("ouc: ollama binary not found on PATH", file=sys.stderr)
    sys.exit(1)
  except subprocess.CalledProcessError as e:
    print(f"ouc: ollama ls failed: {e.stderr.strip()}", file=sys.stderr)
    sys.exit(1)


def parse_models(raw: str) -> list[str]:
  """Parse `ollama ls` table → list of model names (col 0, skip header)."""
  lines = [ln for ln in raw.splitlines() if ln.strip()]
  if not lines:
    return []
  # First line is the header (NAME ID SIZE MODIFIED).
  names: list[str] = []
  for ln in lines[1:]:
    parts = ln.split()
    if parts:
      names.append(parts[0])
  return names


def list_models(names_only: bool = False) -> None:
  raw = ollama_ls_raw()
  names = parse_models(raw)
  if names_only:
    for n in names:
      print(n)
    return
  # Enhanced table: NAME + USECASE only. Drop ID/SIZE/MODIFIED — ponytail:
  # user wants models + use cases, the rest is noise from `ollama ls`.
  USECASE_WRAP = 60  # ponytail: hard wrap; bump if terminal width demands it.
  conn = db_connect()
  tags = dict(conn.execute("SELECT model_name, usecase FROM usecases").fetchall())
  conn.close()
  if not names:
    return
  name_w = max(len(n) for n in names + ["NAME"])
  header = f"{'NAME':<{name_w}}  USECASE"
  print(_c("dim", header))
  for name in names:
    tag = tags.get(name, "-")
    is_tagged = tag != "-"
    wrapped = textwrap.wrap(tag, USECASE_WRAP) or ["-"]
    for i, line in enumerate(wrapped):
      prefix = name if i == 0 else ""
      styled_prefix = _c("bold", f"{prefix:<{name_w}}")
      styled_line = _c("cyan", line) if is_tagged else _c("dim", line)
      print(f"{styled_prefix}  {styled_line}")


def show_usecase(model: str) -> None:
  conn = db_connect()
  row = conn.execute(
    "SELECT usecase FROM usecases WHERE model_name=?", (model,)
  ).fetchone()
  conn.close()
  if row:
    print(row[0])
    return
  # No stored tag — auto-suggest from name fragments and prompt.
  suggestion = suggest(model)
  if suggestion:
    prompt = f"Use case [Enter to accept '{suggestion}', or type your own]: "
  else:
    prompt = "Use case (type one, or blank to skip): "
  try:
    typed = input(prompt).strip()
  except EOFError:
    return
  if typed:
    save_usecase(model, typed)
    print(f"saved: {model} -> {typed}")
  elif suggestion:
    save_usecase(model, suggestion)
    print(f"saved: {model} -> {suggestion}")
  else:
    print("no use case saved")


def suggest(model: str) -> str | None:
  low = model.lower()
  for frag, label in SUGGESTIONS.items():
    if frag in low:
      return label
  return None


def save_usecase(model: str, text: str) -> None:
  conn = db_connect()
  conn.execute(
    "INSERT INTO usecases(model_name, usecase) VALUES(?, ?) "
    "ON CONFLICT(model_name) DO UPDATE SET usecase=excluded.usecase",
    (model, text),
  )
  conn.commit()
  conn.close()


def rm_usecase(model: str) -> None:
  conn = db_connect()
  conn.execute("DELETE FROM usecases WHERE model_name=?", (model,))
  conn.commit()
  conn.close()
  # ponytail: silent no-op on missing — rm idempotency beats error noise.


def install_completion() -> None:
  print(COMPLETION_SNIPPET)


def build_parser() -> argparse.ArgumentParser:
  p = argparse.ArgumentParser(
    prog="ouc",
    description="ollama use-case CLI — `ollama ls` + user-maintained use cases.",
  )
  sub = p.add_subparsers(dest="cmd")

  p_ls = sub.add_parser("ls", help="list models with use cases (--models or --usecases for bare lists)")
  p_ls.add_argument("--models", action="store_true", help="print model names only, one per line")
  p_ls.add_argument("--usecases", action="store_true", help="print common use cases only, one per line")

  sub.add_parser("show", help="show a model's use case; auto-suggests if missing").add_argument(
    "model", nargs="?", default=None
  )

  p_set = sub.add_parser("set", help="set a model's use case (upsert)")
  p_set.add_argument("model")
  p_set.add_argument("text", nargs="+", help="use-case text (joined with spaces)")

  p_rm = sub.add_parser("rm", help="remove a model's use case (idempotent)")
  p_rm.add_argument("model")

  sub.add_parser("install-completion", help="print bash+fzf completion snippet")
  return p


def main(argv: list[str] | None = None) -> int:
  # ponytail: restore default SIGPIPE so `ouc ls --models | head` dies quietly
  # like C tools do, instead of a Python BrokenPipeError traceback. Recipe
  # straight from CPython docs. Covers all subcommands — completion under
  # fzf closes pipes early and without this ouc leaks a traceback.
  signal.signal(signal.SIGPIPE, signal.SIG_DFL)
  try:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.cmd

    if cmd is None:
      # No-arg form = enhanced listing (alias of `ouc ls`).
      list_models(names_only=False)
      return 0

    if cmd == "ls":
      if args.usecases:
        for uc in USE_CASES:
          print(uc)
        return 0
      list_models(names_only=args.models)
      return 0

    if cmd == "show":
      if not args.model:
        parser.error("show requires a model name")
      show_usecase(args.model)
      return 0

    if cmd == "set":
      save_usecase(args.model, " ".join(args.text))
      print(f"saved: {args.model} -> {' '.join(args.text)}")
      return 0

    if cmd == "rm":
      rm_usecase(args.model)
      return 0

    if cmd == "install-completion":
      install_completion()
      return 0

    parser.print_help()
    return 0
  except BrokenPipeError:
    # Python flushes stdio on exit; redirect remaining output to devnull
    # to avoid another BrokenPipeError at shutdown.
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    return 0


if __name__ == "__main__":
  sys.exit(main())