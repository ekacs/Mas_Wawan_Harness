# AI Harness Theme for Herdr TUI (`herdr`)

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
- **UI layout options (`[ui]`):** `status_indicators = "symbols"`, `sidebar_width = 30`, `agent_panel_sort = "priority"` (blocked → done → working → idle), 2-row agent cards in `[ui.sidebar.agents]`, `show_agent_labels_on_pane_borders = true`, `tab_bar_position = "top"`, `window_title = "{workspace} — AI Harness"`.
- **Extra keybindings (`[keys]`, unbound by default):** `prefix+a` → next agent, `prefix+shift+a` → previous agent.

## Install

1. **Back up your current TUI config:**
   ```sh
   cp ~/.config/herdr/config.toml ~/.config/herdr/config.toml.bak.$(date +%s)
   ```
2. **Merge or copy** the `[theme]`, `[theme.custom]`, `[ui]`, `[ui.sidebar.agents]`, and `[keys]` sections from `herdr-tui/config.toml` into `~/.config/herdr/config.toml`.
   - If your existing config already has `[theme]` or `[ui]` sections, merge their keys instead of creating duplicate TOML tables (TOML rejects duplicate table headers).
   - Keep any existing `[plugins]` or server settings you already use.
3. **Validate, hot-reload, and verify** (never requires stopping the server):
   ```sh
   herdr config check          # must print: config: ok
   herdr server reload-config  # hot reload on the running server
   herdr status                # confirm server running
   ```
4. Open a terminal and run `herdr` (or `herdr session attach default`).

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

## Honest limits

- **Separate servers:** Herdr TUI (`~/.config/herdr/herdr.sock`) and desktop `herdr-app` (`herdr-core`) run separate servers. Panes/workers opened in desktop `herdr-app` do **not** appear inside Herdr TUI automatically.
- **Theme, not gpui widgets:** TUI `config.toml` cannot port the desktop gpui `harness-panel` click-buttons, command palette overlays, or `harness-tabs` guards. What carries over is the palette, accent, status colors/symbols, priority-sorted 2-row agent sidebar, border labels, and keybindings. Desktop coordinator close-protection guards live in `harness-panel`/`harness-pane`/`harness-tabs` and do not apply to `herdr` TUI close keys.

Lihat versi Bahasa Indonesia: [`CARA-PAKAI-TUI.md`](./CARA-PAKAI-TUI.md).
