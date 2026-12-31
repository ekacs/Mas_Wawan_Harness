# Mas_Wawan_Harness

A multi-agent **Coordinator + Workers** harness layout for [Herdr](https://herdr.dev).

![Mas_Wawan_Harness](preview.png)

## What it does

- **1 Workspace = 1 Coordinator.** The first agent CLI you open in a Herdr space (workspace) becomes its Coordinator. Its tab is named `Coordinator`, and a separate `Workers` tab holds all workers for that space.
- **Public coordinator aliases.** Coordinators are automatically named `mas_wawan`, `mas_wawan-2`, `mas_wawan-3`, … so you (and other coordinators) can refer to them easily instead of terminal IDs. Aliases appear in pane headers, the sidebar, and `harness contacts` / `harness talk`.
- **Real pane Workers (not sub-agents), up to 13 in parallel.** Workers have `parent = null` in `herdr-core` and get their own panes in one `Workers` tab per workspace, arranged in an automatically balanced grid where every pane has equal area. Default worker CLI follows whatever CLI the Coordinator was opened with.
- **Workers may spawn sub-agents.** A worker can delegate subtasks to background `hc run` sub-agents of its own to go faster — those stay hidden sub-agents of that worker (shown as a `{n} sub-agen` badge), while worker count stays capped at 13.
- **Menubar sidebar (one view at a time — never crowded):**
  - `Utama` — current workspace Coordinator card, mode toggle, all-workspace coordinators switcher, and workers for this space (`+ Worker`, `Zoom`, `Close`).
  - `Riwayat` — work history across all workspaces with folder links that open your OS file explorer and 6 color + text status badges (`Sedang bekerja`, `Antri`, `Idle`, `Menunggu konfirmasi`, `Selesai`, `Error`). Includes `Update Obsidian`.
  - `Penggunaan` — token count, cost `$`, and active time (`X hari Y jam Z menit`) per project and total across all projects, computed from local OpenCode and Antigravity logs.
- **Multiple coordinators in parallel, clear communication rules:**
  - Coordinators in different workspaces can communicate and cooperate directly (`harness talk <alias> ...`).
  - Workers can cooperate only with workers in the same workspace; cross-workspace needs go through their Coordinator. Policy is enforced inside the `harness` CLI, not just prompts.
- **Coordinator close protection:** a Coordinator pane or tab cannot be closed while any workers are still open in its workspace or while it is still working (guards pane `×`, tab `×`, `Ctrl+Shift+X`, `Ctrl+Shift+W`, and `harness retire` inside this layout).
- **Optional Obsidian export:** `harness riwayat-export start` writes `Riwayat_Kerja_Mas_Wawan.md` (date/time of update + Markdown tables for Riwayat and Penggunaan) every **15 minutes** to a target folder of your choice (default `~/Riwayat_Kerja_Mas_Wawan.md`, or set the path in `~/.config/herdr-app/harness/export-target.txt`).

> **Language note:** the interface labels and built-in agent instructions are in **Indonesian** (`Utama`, `Riwayat`, `Penggunaan`, `Sedang bekerja`, etc.) — part of the original design. See `RECIPE.md` for exact string locations if you want to localize them.

## Install

### Via a Herdr-aware agent (recommended)

Give your Herdr agent the repository URL `https://github.com/ekacs/Mas_Wawan_Harness` (or `herdr.dev/layouts/ekacs/Mas_Wawan_Harness` once indexed on herdr.dev) and ask it to add the shared layout per Herdr's layout-install rules (`~/.config/herdr-app/AGENTS.md`):

- Copy `layouts/Mas_Wawan_Harness.json` into `~/.config/herdr-app/layouts/`
- Copy the three mod folders into `~/.config/herdr-app/mods/`
- Merge `keys.json` into `~/.config/herdr-app/keys.json` (keep any keys you already use)
- Run `herdr-app check` on all three mod folders, then switch layout to `Mas_Wawan_Harness`

### Manual copy

```sh
HERDR_HOME="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
cp layouts/Mas_Wawan_Harness.json "$HERDR_HOME/layouts/"

for m in harness-panel harness-pane harness-tabs; do
  cp -r "mods/$m" "$HERDR_HOME/mods/"
done
```

Then merge `keys.json` (`"layout:Mas_Wawan_Harness"`) into `$HERDR_HOME/keys.json` (do not overwrite your existing key sections), and run:

```sh
herdr-app check "$HERDR_HOME/mods/harness-panel"
herdr-app check "$HERDR_HOME/mods/harness-pane"
herdr-app check "$HERDR_HOME/mods/harness-tabs"
herdr-app do layout.switch '{"name":"Mas_Wawan_Harness"}'
```

Requirements: Python 3 (stdlib only), `hc` and `herdr-app` CLI available, a POSIX shell environment. Tested on Linux (herdr-core `0.1.23`).

## Important safety & permissions notice

This package runs programs and background processes on your machine:

- **Scripts (`exec` / `subprocess`):** runs `python3` scripts bundled in `mods/harness-panel/scripts/`, `hc`, and `herdr-app` commands, and opens folders in your file explorer (`xdg-open`, `open`, or `explorer.exe`).
- **Reads outside mod folder:** to compute token and duration statistics it **reads** local OpenCode (`~/.local/share/opencode/opencode.db`) and Antigravity (`~/.gemini/antigravity-cli/...`) databases **read-only**. Nothing is uploaded by the scripts.
- **Writes outside mod folder:** runtime state, logs, and heartbeats in `~/.config/herdr-app/harness/`, temporary `hc` templates in `~/.config/herdr-core/templates/`, and (if free) a symlink `~/.local/bin/harness`. Only when explicitly started (`harness riwayat-export start`) does it write a Markdown export file (`Riwayat_Kerja_Mas_Wawan.md` by default).
- **Background daemons:**
  - `harness-approver` auto-starts with `bind`/`spawn` to approve **conversation-scoped** `hc` (workers) and `harness` (coordinators) bash permission prompts on Antigravity without persisting to `settings.json` — logged to `~/.config/herdr-app/harness/approvals.log`. Stop with `harness approver stop` (`HARNESS_NO_APPROVER=1` disables auto-start).
  - `harness-riwayat-export` only runs if you start it with `harness riwayat-export start`. Stop with `harness riwayat-export stop`.

For full architecture details, exact sizes/colors, limitations (including how `$` cost is computed), and verification steps, read [`RECIPE.md`](./RECIPE.md).

## License / Sharing

Released under the [MIT License](./LICENSE) and shared with the Herdr community under the `herdr-layout` topic.
