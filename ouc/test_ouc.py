"""ouc self-checks — no framework, plain assert, temp DB.

Run: python -m ouc.test_ouc  (or python ouc/test_ouc.py)
Exits 0 silently on pass, raises on fail.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

# Ensure we import from the package, not a sibling file when run as a script.
sys.path.insert(0, str(Path(__file__).parent.parent))

from ouc import ouc

SAMPLE_OLLAMA_LS = """\
NAME                      ID              SIZE    MODIFIED
gemma4:31b-cloud          ef09f235533c    -       7 minutes ago
glm-5.2:cloud             7e916d58b325    -       8 minutes ago
qwen3-coder:480b-cloud    e30e45586389    -       2 weeks ago
"""


def with_temp_db(tmpdir: str) -> None:
  db = Path(tmpdir) / "usecases.db"
  ouc.DB_PATH = db  # redirect module-level DB path


def run_with_db(fn) -> None:
  with tempfile.TemporaryDirectory() as tmp:
    with_db = lambda: fn(tmp)
    with_db()


def make_conn(tmpdir: str) -> sqlite3.Connection:
  db = Path(tmpdir) / "usecases.db"
  ouc.DB_PATH = db
  ouc.db_connect().close()  # initialise schema
  return sqlite3.connect(db)


def test_parse_models() -> None:
  names = ouc.parse_models(SAMPLE_OLLAMA_LS)
  assert names == [
    "gemma4:31b-cloud",
    "glm-5.2:cloud",
    "qwen3-coder:480b-cloud",
  ], f"parse_models: {names}"
  assert ouc.parse_models("") == []
  # header-only edge case
  assert ouc.parse_models("NAME ID SIZE MODIFIED\n") == []


def test_suggest() -> None:
  assert ouc.suggest("qwen3-coder:480b-cloud") == "Code generation"
  assert ouc.suggest("gemma4:31b-cloud") == "Cloud-hosted"
  assert ouc.suggest("llama3.2:1b") is None  # no fragment matches
  # fragment precedence: first match in dict order wins
  assert ouc.suggest("instruct-vision") == "Instruction following"


def test_set_show_rm() -> None:
  with tempfile.TemporaryDirectory() as tmp:
    conn = make_conn(tmp)
    conn.close()

    ouc.save_usecase("qwen3-coder:480b-cloud", "code gen")
    conn = sqlite3.connect(ouc.DB_PATH)
    row = conn.execute(
      "SELECT usecase FROM usecases WHERE model_name=?", ("qwen3-coder:480b-cloud",)
    ).fetchone()
    conn.close()
    assert row and row[0] == "code gen", f"after set: {row}"

    # overwrite (upsert) — should not raise PK conflict
    ouc.save_usecase("qwen3-coder:480b-cloud", "code generation")
    conn = sqlite3.connect(ouc.DB_PATH)
    row = conn.execute(
      "SELECT usecase FROM usecases WHERE model_name=?", ("qwen3-coder:480b-cloud",)
    ).fetchone()
    conn.close()
    assert row and row[0] == "code generation", f"after overwrite: {row}"

    # rm is idempotent
    ouc.rm_usecase("qwen3-coder:480b-cloud")
    ouc.rm_usecase("qwen3-coder:480b-cloud")  # second rm: no error
    conn = sqlite3.connect(ouc.DB_PATH)
    row = conn.execute(
      "SELECT usecase FROM usecases WHERE model_name=?", ("qwen3-coder:480b-cloud",)
    ).fetchone()
    conn.close()
    assert row is None, f"after rm: {row}"


def test_ls_names(capsys=None) -> None:
  # monkeypatch ollama_ls_raw to avoid needing the binary in CI
  orig = ouc.ollama_ls_raw
  ouc.ollama_ls_raw = lambda: SAMPLE_OLLAMA_LS
  try:
    import io
    buf = io.StringIO()
    saved = sys.stdout
    sys.stdout = buf
    try:
      ouc.list_models(names_only=True)
    finally:
      sys.stdout = saved
    out = buf.getvalue()
    assert out == (
      "gemma4:31b-cloud\n"
      "glm-5.2:cloud\n"
      "qwen3-coder:480b-cloud\n"
    ), f"ls --models output: {out!r}"
  finally:
    ouc.ollama_ls_raw = orig


def test_ls_enhanced_merge() -> None:
  orig = ouc.ollama_ls_raw
  ouc.ollama_ls_raw = lambda: SAMPLE_OLLAMA_LS
  with tempfile.TemporaryDirectory() as tmp:
    make_conn(tmp)
    ouc.save_usecase("qwen3-coder:480b-cloud", "code gen")
    try:
      import io
      buf = io.StringIO()
      saved = sys.stdout
      sys.stdout = buf
      try:
        ouc.list_models(names_only=False)
      finally:
        sys.stdout = saved
      out = buf.getvalue()
      lines = out.splitlines()
      # Header is NAME + USECASE only — no ID/SIZE/MODIFIED.
      assert lines[0] == f"{'NAME':<{len('qwen3-coder:480b-cloud')}}  USECASE", f"header: {lines[0]!r}"
      assert "ID" not in lines[0] and "SIZE" not in lines[0] and "MODIFIED" not in lines[0]
      # Tagged model shows its tag
      qwen_line = next(ln for ln in lines if ln.startswith("qwen3-coder:480b-cloud"))
      assert qwen_line.rstrip().endswith("code gen"), f"tag not merged: {qwen_line!r}"
      # Untagged model shows '-'
      gemma_line = next(ln for ln in lines if ln.startswith("gemma4:31b-cloud"))
      assert gemma_line.rstrip().endswith("-"), f"untagged should show '-': {gemma_line!r}"
    finally:
      ouc.ollama_ls_raw = orig


def test_ls_wraps_long_usecase_at_60() -> None:
  orig = ouc.ollama_ls_raw
  long_text = (
    "Google's newest architecture tier. While lighter parameter-wise, "
    "it punches far above its weight class for direct, inline "
    "instruction-following and system-prompt adherence."
  )
  ouc.ollama_ls_raw = lambda: SAMPLE_OLLAMA_LS
  with tempfile.TemporaryDirectory() as tmp:
    make_conn(tmp)
    ouc.save_usecase("gemma4:31b-cloud", long_text)
    try:
      import io
      buf = io.StringIO()
      saved = sys.stdout
      sys.stdout = buf
      try:
        ouc.list_models(names_only=False)
      finally:
        sys.stdout = saved
      out = buf.getvalue()
      lines = out.splitlines()
      gemma_lines = [ln for ln in lines if "gemma4:31b-cloud" in ln or (
        ln.startswith(" " * len("gemma4:31b-cloud")) and ln.strip()
      )]
      # First line carries the name, subsequent lines are continuation (blank name col)
      assert any(ln.startswith("gemma4:31b-cloud") for ln in gemma_lines), "no name-prefixed line"
      # Every wrapped usecase line must be <= 60 chars (excluding the name column padding)
      name_w = len("qwen3-coder:480b-cloud")
      for ln in gemma_lines:
        use_part = ln[name_w + 2:]
        assert len(use_part) <= 60, f"line exceeds 60-char wrap: {use_part!r} (len={len(use_part)})"
      # The concatenated usecase text contains all original word roots
      # (textwrap may split on hyphens, so compare on alnum tokens)
      reconstructed = " ".join(ln[name_w + 2:] for ln in gemma_lines)
      import re
      orig_tokens = [t for t in re.findall(r"[A-Za-z0-9']+", long_text)]
      got_tokens = [t for t in re.findall(r"[A-Za-z0-9']+", reconstructed)]
      assert orig_tokens == got_tokens, f"wrap lost text: {reconstructed!r}"
    finally:
      ouc.ollama_ls_raw = orig


def test_cli_argparse() -> None:
  p = ouc.build_parser()
  a = p.parse_args(["ls", "--models"])
  assert a.cmd == "ls" and a.models is True
  a = p.parse_args(["ls", "--usecases"])
  assert a.cmd == "ls" and a.usecases is True
  a = p.parse_args(["set", "m1", "some", "use", "case"])
  assert a.cmd == "set" and a.model == "m1" and a.text == ["some", "use", "case"]
  a = p.parse_args(["rm", "m1"])
  assert a.cmd == "rm" and a.model == "m1"
  a = p.parse_args(["show", "m1"])
  assert a.cmd == "show" and a.model == "m1"
  a = p.parse_args(["install-completion"])
  assert a.cmd == "install-completion"
  a = p.parse_args([])
  assert a.cmd is None  # no-arg form


def test_install_completion_outputs_snippet() -> None:
  import io
  buf = io.StringIO()
  saved = sys.stdout
  sys.stdout = buf
  try:
    ouc.install_completion()
  finally:
    sys.stdout = saved
  out = buf.getvalue()
  assert "_ouc_complete" in out
  assert "complete -F _ouc_complete" in out
  assert "ouc ls --models" in out
  assert "ouc ls --usecases" in out
  assert 'COMP_CWORD" -eq 3' in out


def test_use_cases_constant_is_40_and_sorted() -> None:
  assert len(ouc.USE_CASES) == 40, f"USE_CASES has {len(ouc.USE_CASES)} entries, expected 40"
  assert ouc.USE_CASES == sorted(ouc.USE_CASES), "USE_CASES must be alphabetized for fzf browsing"
  assert all(isinstance(u, str) and u.strip() for u in ouc.USE_CASES), "no empty/blank entries"


def test_ls_names_survives_broken_pipe() -> None:
  """`ouc ls --models | head -0` (closes pipe early) must not leak a traceback."""
  import subprocess
  r = subprocess.run(
    "python -m ouc.ouc ls --models | head -0",
    shell=True, capture_output=True, text=True, check=False,
    cwd=str(Path(__file__).parent.parent),
  )
  assert "BrokenPipeError" not in r.stderr, f"traceback leaked: {r.stderr}"
  assert "Traceback" not in r.stderr, f"traceback leaked: {r.stderr}"


def test_main_ls_usecases_prints_catalog() -> None:
  """`ouc ls --usecases` prints USE_CASES one per line, nothing else."""
  import io
  buf = io.StringIO()
  saved = sys.stdout
  sys.stdout = buf
  try:
    rc = ouc.main(["ls", "--usecases"])
  finally:
    sys.stdout = saved
  out = buf.getvalue()
  assert rc == 0
  assert out == "".join(f"{u}\n" for u in ouc.USE_CASES), f"output mismatch: {out!r}"


def main() -> int:
  tests = [
    test_parse_models,
    test_suggest,
    test_set_show_rm,
    test_ls_names,
    test_ls_enhanced_merge,
    test_ls_wraps_long_usecase_at_60,
    test_ls_names_survives_broken_pipe,
    test_use_cases_constant_is_40_and_sorted,
    test_main_ls_usecases_prints_catalog,
    test_cli_argparse,
    test_install_completion_outputs_snippet,
  ]
  for t in tests:
    t()
    print(f"ok  {t.__name__}")
  print(f"\n{len(tests)} checks passed")
  return 0


if __name__ == "__main__":
  sys.exit(main())