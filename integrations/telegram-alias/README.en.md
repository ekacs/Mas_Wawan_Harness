# harness-tg-alias: AI Harness to Herdr TUI label sync (Path B)

**Language / Bahasa:** **English** · [Bahasa Indonesia](README.md)

An optional helper for **Path B (the official `permgps.telegram-agents` plugin in Herdr TUI)**. The official plugin creates one Telegram forum topic per agent in **Herdr TUI** (`herdr.sock`), titled `<workspace label> · <tab / agent label>`. This helper reads coordinator and worker names from `harness.alias` and `harness.name` labels in **`herdr-app`** (the desktop AI Harness) through `hc`, then applies them to TUI tab labels so Telegram topic titles follow those names.

If you only use private chat without a group, use [`../telegram-private/README.en.md`](../telegram-private/README.en.md) (`herdr-tg-private`) and skip this folder.

Full guides (how to create a Forum Topics group, bot admin permissions, the step order from `bind` to `--rollback`, and the difference between the `herdr-app` and `herdr` TUI servers):

- [`docs/TELEGRAM-INTEGRATION.md`](../../docs/TELEGRAM-INTEGRATION.md): full English technical guide and flow diagrams for both paths (see the Path B section).
- [`docs/PANDUAN-TELEGRAM.md`](../../docs/PANDUAN-TELEGRAM.md): Bahasa Indonesia step-by-step guide (Jalur B section).

## Files in this folder

- [`tg_alias_sync.py`](./tg_alias_sync.py): Python 3 stdlib script (`harness-tg-alias`) using `Path.home()` paths so it works for any user.
- [`config.example.json`](./config.example.json): sample `config.json` contents (identical to `DEFAULT_CONFIG`).
- [`mappings.example.json`](./mappings.example.json): sample `mappings.json` contents with the real nested `source`/`target` schema and `enabled: false` on the example binding.
- `tests/test_alias_sync.py`: 21 isolated unit tests using fake `herdr`, `hc`, and `herdr-app` binaries in temporary directories (safe to run anytime; they never touch your live TUI session or agents).
- `tests/verify_live_isolated.py`: optional end-to-end verification script. **Do not run this in normal verification**: it creates a separate test Herdr TUI session (`tg-alias-e2e-<pid>`), starts a real `opencode` CLI agent inside it, then cleans up only that test session.

## Manual install

```bash
mkdir -p "$HOME/.local/share/herdr-tg-alias-sync" "$HOME/.local/bin"
cp tg_alias_sync.py "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
chmod +x "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
ln -sfn "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py" "$HOME/.local/bin/harness-tg-alias"

harness-tg-alias init
```

`init` creates `~/.config/herdr-tg-alias-sync/config.json` and `mappings.json` if they do not exist yet (`init --force` overwrites them). Make sure `$HOME/.local/bin` is on your `PATH`.

## Commands (matching the `tg_alias_sync.py` CLI)

Distinguish **positional subcommands** from **flags**:

- Positional subcommands: `init`, `bind`, `unbind`, `list` (or `mapping`), `start`, `stop`, `status`, `watch`, `telegram-status`.
- Mode flags: `--dry-run` (also the default when run with no arguments), `--once`, `--rollback`, `--json`, `--interval SECONDS` (default `4.0`, minimum `2.0`), `--herdr-session NAME`, and `--plugin-resync`.

Example workflow:

```bash
# Bind a herdr-app terminal to an existing TUI target.
# Requires --terminal plus EXACTLY ONE of: --tab <tab_id> | --agent-name <name> | --pane <pane_id>.
# bind writes mappings.json immediately; TUI label changes apply only on --once or watcher start.
harness-tg-alias bind --terminal t3x --tab "TAB_ID_TUI_1" --alias "wawan"
harness-tg-alias bind --id worker-uji --terminal t9k --pane "PANE_ID_TUI_1" --alias "analisis"

# Preview and apply
harness-tg-alias list
harness-tg-alias --dry-run
harness-tg-alias --once

# Background watcher
harness-tg-alias start
harness-tg-alias status
harness-tg-alias stop

# Remove a binding from mappings.json (does not restore labels already changed)
harness-tg-alias unbind --id worker-uji

# Restore TUI labels from the snapshot taken before the first change (state/snapshots/latest.json).
# A real rollback stops the watcher first; add --dry-run to preview only.
harness-tg-alias --rollback --dry-run
harness-tg-alias --rollback

# Check official plugin health (expect telegram=ready and daemon_running=True)
harness-tg-alias telegram-status
```

Label application rules:

- `bind` ignores the `--dry-run` flag (it always writes `mappings.json` after validation). Use `harness-tg-alias --dry-run` or `--once` separately to see the apply plan.
- An existing binding with the same `id` or `source.terminal` is updated in place rather than duplicated.
- The source terminal must be live with `harness.role` set to `coordinator` or `worker`; plain shell panes are rejected. The target tab, pane, or agent in Herdr TUI must already exist (the helper never creates tabs or panes).
- With the default `apply_mode: "tab"` and `clear_agent_name: true`, the TUI tab is renamed and any custom `agent.name` is cleared so the official plugin uses `TabLabel`. Multi-agent tabs are skipped in `tab` mode by default. Tabs that must never be touched can be listed in `forbid_tab_ids` in `config.json`.
- The state directory (`~/.local/state/herdr-tg-alias-sync/`) holds singleton locks (`watcher.lock`, `apply.lock`), `watcher.pid`, `watcher.log`, `last_run.json`, and the rollback snapshot at `snapshots/latest.json`.

## Running unit tests

Run from `integrations/telegram-alias` so the tests import this folder's `tg_alias_sync.py`:

```bash
cd integrations/telegram-alias
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```
