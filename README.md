# ouc

ollama use-case CLI — wraps `ollama ls` and adds a user-maintained USECASE column via CRUD. Local-only, stdlib only.

## Install

```bash
cd /home/alh/dev/ouc
pip install -e .
```

## Usage

| Command | Action |
|---|---|
| `ouc` | enhanced `ollama ls` + USECASE column |
| `ouc ls` | same as above |
| `ouc ls --models` | bare model names (for completion/scripts) |
| `ouc ls --usecases` | bare catalog of 40 common use cases |
| `ouc show <model>` | print use case; auto-suggests if missing |
| `ouc set <model> <text...>` | set/overwrite use case |
| `ouc rm <model>` | remove use case (idempotent) |
| `ouc install-completion` | print bash+fzf completion snippet |

## Shell completion (model names via fzf)

Requires fzf's own setup already in `.bashrc`:

```bash
eval "$(fzf --bash)"
```

Then install ouc's completion:

```bash
ouc install-completion >> ~/.bashrc
exec bash
```

Now `ouc <TAB>` shows verbs, and `ouc set <TAB>` (or `rm`/`show`/`ls`) opens fzf with model names — up/down to select, type to filter. After the model name, `ouc set <model> <TAB>` opens a second fzf picker over a 40-item use-case catalog.

## Storage

SQLite at `~/.local/share/ouc/usecases.db`. Override with `OUC_DB=/path/to.db`.

## Tests

```bash
python -m ouc.test_ouc
```