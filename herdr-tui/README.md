# AI Harness Theme for Herdr TUI (`herdr`)

**Language / Bahasa:** **English** · [Bahasa Indonesia](CARA-PAKAI-TUI.md)

Applies the `Mas_Wawan_Harness` visual theme (graphite chrome + Tokyo Night `#7aa2f7` accent and `STATUS_META` agent status colors) to the standalone **Herdr TUI** binary (`herdr` in your terminal, tested on `0.9.5`), which is separate from the desktop `herdr-app` window.

## What is mapped

- **Base theme:** `tokyo-night` (`auto_switch = false`) + 19 `[theme.custom]` hex overrides:
  - Accent `#7aa2f7` (active tab background, matching `layouts/Mas_Wawan_Harness.json` `colors.accent`)
  - Graphite surfaces: `panel_bg = "#141414"`, `sidebar_bg = "#101114"`, `active_row_bg = "#202020"`, `surface0 = "#17191d"`, `surface_dim = "#2c2e31"`
  - Text hierarchy: `text = "#eeeeef"`, `subtext0 = "#a9adb3"`, `overlay1 = "#b8bcc2"`, `overlay0 = "#8b8f95"`
- **Agent status colors** mapped to TUI `status_color()` palette tokens to mirror `STATUS_META`:
  - working `◐` → `yellow = "#eab308"`
  - blocked `×` → `red = "#f97316"`
  - done `✓` → `teal = "#22c55e"`
  - idle `○` → `green = "#94a3b8"` (note: TUI v0.9.5 also uses palette `green` for minor positive non-agent hints like git-ahead, so those become gray too)
- **UI layout options (`[ui]`):** `status_indicators = "symbols"`, `sidebar_width = 30`, `sidebar_max_width = 40`, `agent_panel_sort = "spaces"` (groups the sidebar by workspace so space headers stay visible), `confirm_close = true` (asks before closing a workspace), `prompt_new_workspace_name = true` (asks for a name before creating a workspace), 2-row agent cards in `[ui.sidebar.agents]`, space header rows in `[ui.sidebar.spaces]`, `show_agent_labels_on_pane_borders = true`, `tab_bar_position = "top"`, `window_title = "{workspace} — AI Harness"`.
- **Keybindings (`[keys]`):** `prefix+a` → next agent and `prefix+shift+a` → previous agent, plus workspace switching, creation, rename, and close shortcuts listed in [Spaces in TUI](#spaces-in-tui).

## Install

1. **Back up your current TUI config:**
   ```sh
   cp ~/.config/herdr/config.toml ~/.config/herdr/config.toml.bak.$(date +%s)
   ```
2. **Merge or copy** the `[theme]`, `[theme.custom]`, `[ui]`, `[ui.sidebar.agents]`, `[ui.sidebar.spaces]`, and `[keys]` sections from `herdr-tui/config.toml` into `~/.config/herdr/config.toml`.
   - If your existing config already has `[theme]` or `[ui]` sections, merge their keys instead of creating duplicate TOML tables (TOML rejects duplicate table headers).
   - Keep any existing `[plugins]` or server settings you already use.
3. **Validate, hot-reload, and verify** (never requires stopping the server):
   ```sh
   herdr config check          # must print: config: ok
   herdr server reload-config  # hot reload on the running server
   herdr status                # confirm server running
   ```
4. Open a terminal and run `herdr` (or `herdr session attach default`).

## Spaces in TUI

Herdr TUI calls spaces **workspaces**. Two settings decide whether you can see and switch them easily:

- `agent_panel_sort = "spaces"` groups sidebar entries under workspace headers. With `"priority"`, the sidebar becomes one flat agent queue sorted by urgency, so space headers disappear. In `"spaces"` mode, `[ui.sidebar.spaces]` draws each space row with a status icon and the space name in `#7aa2f7`, followed by status text and branch.
- `window_title = "{workspace} — AI Harness"` puts the current space name in your outer terminal title even when the sidebar is collapsed.

With a mouse (`mouse_capture = true` by default), click a space header in the sidebar to switch to it, click `+ new workspace` at the bottom of the sidebar to create one, or right-click a space row for the context menu (`rename workspace`, `close workspace`, and more). Closing a workspace always asks `Close workspace?` first because `confirm_close = true`.

With the keyboard (`prefix` is `Ctrl+B`; press and release `Ctrl+B`, then press the key):

| Action | Keys | Config field |
| --- | --- | --- |
| Open the workspace picker to choose by name | `Ctrl+B` then `w` | `workspace_picker` |
| Create a new workspace (prompts for its name) | `Ctrl+B` then `Shift+N` | `new_workspace` |
| Close the current workspace (asks confirmation) | `Ctrl+B` then `Shift+D` | `close_workspace` |
| Rename the current workspace | `Ctrl+B` then `Shift+W` | `rename_workspace` |
| Jump directly to workspace 1–9 | `Alt+1` to `Alt+9` | `switch_workspace` (`"alt+1..9"`) |
| Previous / next workspace | `Ctrl+B` then `[` / `]` | `previous_workspace` / `next_workspace` |
| Show or hide the sidebar | `Ctrl+B` then `b` | `toggle_sidebar` |

`Alt+1`–`Alt+9` depends on your terminal forwarding Alt chords to the TUI. If your terminal intercepts `Alt+number`, use `Ctrl+B` `w` or `[` / `]` instead. Workspace switching never collides with tab switching, which stays on `Ctrl+B` `1..9` and `Ctrl+B` `n`/`p`. Agents are cycled with `Ctrl+B` `a` and `Ctrl+B` `Shift+A`.

After editing `config.toml`, run `herdr config check` and then `herdr server reload-config` from a regular terminal, or press `Ctrl+B` then `Shift+R` inside a TUI pane. Neither step stops the TUI server.

## Optional: OpenCode skills and agent integration inside Herdr TUI

Agents opened inside Herdr TUI panes are independent processes. To make them first-class citizens of Herdr TUI:

1. **Built-in agent integration (reports `working`/`idle`/`blocked`/`done` state to the Herdr TUI server):**
   ```sh
   herdr integration install opencode
   herdr integration status    # expect: opencode: current (...)
   ```
   For `opencode` this installs `herdr-agent-state.js` (auto-loaded plugin), `herdr-tui-session.js`, and `tui.jsonc` under `~/.config/opencode/`. It takes effect for **new** `opencode` processes started after installation (existing running processes are not restarted).
2. **Official `herdr` TUI skill (so agents can control the TUI panes they live in):**
   ```sh
   mkdir -p ~/.config/opencode/skills/herdr
   herdr --skill > ~/.config/opencode/skills/herdr/SKILL.md
   ```
   Note the distinction: skill `herdr` controls the **Herdr TUI** multiplexer (requires `HERDR_ENV=1`, which is set inside Herdr TUI panes), whereas skill `herdr-app` controls the **desktop `herdr-app`** window.
3. **AI Harness skills/plugins for workers opened in TUI:** OpenCode also discovers skills in `~/.config/opencode/skills/` and configured plugins in `~/.config/opencode/opencode.json` (e.g. `harness`, `obsidian-markdown`/`obsidian-cli`, `tokeneconomizer`). Skills and plugins are loaded by the OpenCode runtime, not by the TUI theme itself.

## Optional local TUI status sync to Obsidian

Separately from the theme TOML, you can show live Herdr TUI pane status inside your Obsidian history note without interfering with the 15-minute AI Harness exporter.

On the author's machine this uses a small local script (`tui_riwayat_status.py`) run by a systemd user timer (`herdr-tui-riwayat.timer`) every 60 seconds. The script reads pane status from Herdr TUI with read-only CLI calls and rewrites only its own standalone block between `<!-- HERDR_TUI:STATUS:BEGIN -->` and `<!-- HERDR_TUI:STATUS:END -->` (under the heading `## Status Live Herdr TUI`). It never edits any `HARNESS:*` block owned by `riwayat_exporter.py`, so the two writers share one note safely.

OpenCode sessions started inside Herdr TUI panes are also counted in the normal 15-minute history and token tables, because those `opencode` processes write to the same local OpenCode SQLite database (`session_v2`). The 60-second block adds a separate live view of TUI panes right now.

> **Availability note:** `tui_riwayat_status.py` and its systemd units are a local companion setup on the author's machine. They are not included in `herdr-tui/` and are not installed by copying `config.toml`. Only enable the timer on a machine where you have installed and configured that helper script and pointed it at your own note path.

When the helper is installed, its supported options are `--socket <path>` (env `HERDR_TUI_SOCKET`), `--target <file.md>` (env `HERDR_TUI_RIWAYAT_TARGET`), and `--dry-run` (prints the Markdown block without writing any file). On a machine that has the timer installed, turn automatic updates off with `systemctl --user disable --now herdr-tui-riwayat.timer` (already-written note content stays in place). Background and manual-note rules for the main exporter are in [`../docs/OBSIDIAN-RIWAYAT.md`](../docs/OBSIDIAN-RIWAYAT.md).

## Honest limits

- **Separate servers:** Herdr TUI (`~/.config/herdr/herdr.sock`) and desktop `herdr-app` (`herdr-core`) run separate servers. Panes/workers opened in desktop `herdr-app` do **not** appear inside Herdr TUI automatically.
- **Theme, not gpui widgets:** TUI `config.toml` cannot port the desktop gpui `harness-panel` click-buttons, command palette overlays, or `harness-tabs` guards. What carries over is the palette, accent, status colors/symbols, space-grouped sidebar with 2-row agent cards, border labels, and keybindings. Desktop coordinator close-protection guards live in `harness-panel`/`harness-pane`/`harness-tabs` and do not apply to `herdr` TUI close keys.

Lihat versi Bahasa Indonesia: [`CARA-PAKAI-TUI.md`](./CARA-PAKAI-TUI.md).
