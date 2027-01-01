# Mas_Wawan_Harness

**Language / Bahasa:** **English** · [Bahasa Indonesia](README.id.md)

A multi-agent **Coordinator + Workers** harness layout for [Herdr](https://herdr.dev).

![Mas_Wawan_Harness](preview.png)

## What it does

- **1 Workspace = 1 Coordinator.** The first agent CLI you open in a Herdr space (workspace) becomes its Coordinator. Its tab is named `Coordinator`, and a separate `Workers` tab holds all workers for that space.
- **Public coordinator aliases — and instant custom renaming when idle.** Coordinators get default aliases `mas_wawan`, `mas_wawan-2`, `mas_wawan-3`, … so you (and other coordinators) can refer to them easily instead of terminal IDs. You can **rename any coordinator alias or worker name at will while it is idle**: click **Rename** on the sidebar Coordinator card or worker row (or double-click the name), click **✎** or double-click the title in the pane header, use the command palette (**Rename Alias Koordinator (AI Harness)**), or run `harness rename <ref> <nama>` (`--reset` to restore default, `--force` to override the idle check). Custom names appear in pane headers, sidebar cards, `harness contacts`, and are valid targets for `harness talk` / `harness send`, and survive auto-binding and later task dispatches.
- **Real pane Workers (not sub-agents), up to 13 in parallel.** Workers have `parent = null` in `herdr-core` and get their own panes in one `Workers` tab per workspace, arranged in an automatically balanced grid where every pane has equal area. Default worker CLI follows whatever CLI the Coordinator was opened with.
- **Workers may spawn sub-agents.** A worker can delegate subtasks to background `hc run` sub-agents of its own to go faster — those stay hidden sub-agents of that worker (shown as a `{n} sub-agen` badge), while worker count stays capped at 13.
- **Menubar sidebar (one view at a time — never crowded):**
  - `SPACES` box (above the menubar pages, always visible on `Utama`, `Riwayat`, and `Penggunaan`) — shows the active space name and folder plus a clickable list of every open space with its folder and tab count. Click a row to switch spaces, **+ Space** to create one (type a name inline or pick a folder), **✎** to rename, and **×** to close with Herdr's confirmation dialog (the close button is hidden when only one space remains). Click the `SPACES` header to collapse or expand the list. `Alt+1` to `Alt+9` also jump straight to spaces 1–9.
  - `Utama` — current workspace Coordinator card, mode toggle, all-workspace coordinators switcher, and workers for this space (`+ Worker`, `Rename`, `Zoom`, `Close`). Custom-named workers display `<nama> · W<slot>` so slot numbers stay clear.
  - `Riwayat` — work history across all workspaces with folder links that open your OS file explorer and 6 color + text status badges (`Sedang bekerja`, `Antri`, `Idle`, `Menunggu konfirmasi`, `Selesai`, `Error`). Includes `Update Obsidian`.
  - `Penggunaan` — token count, cost `$`, and active time (`X hari Y jam Z menit`) per project and total across all projects, computed from local OpenCode and Antigravity logs.
- **Multiple coordinators in parallel, clear communication rules:**
  - Coordinators in different workspaces can communicate and cooperate directly (`harness talk <alias> ...`).
  - Workers can cooperate only with workers in the same workspace; cross-workspace needs go through their Coordinator. Policy is enforced inside the `harness` CLI, not just prompts.
- **Coordinator close protection:** a Coordinator pane or tab cannot be closed while any workers are still open in its workspace or while it is still working (guards pane `×`, tab `×`, `Ctrl+Shift+X`, `Ctrl+Shift+W`, and `harness retire` inside this layout).
- **Optional cumulative Obsidian export (non-deleting):** `harness riwayat-export start` writes `Riwayat_Kerja_Mas_Wawan.md` every **15 minutes** to a target path of your choice (default `~/Riwayat_Kerja_Mas_Wawan.md`, or set the path in `~/.config/herdr-app/harness/export-target.txt`). Export uses **cumulative upsert by stable session ID** (`<!--rk KEY START_MS-->` markers): past work history is **never wiped or overwritten from scratch**, sessions stay retained even if no longer scanned from the live DB, and entries are sorted chronologically from the earliest session. Automatic writes only touch content inside `<!-- HARNESS:... -->` marker pairs — **your manual notes outside those markers are preserved byte-for-byte**. Full guides: [docs/OBSIDIAN-RIWAYAT.md](./docs/OBSIDIAN-RIWAYAT.md) (English) and [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) (Bahasa Indonesia).

- **Optional Telegram integration (two paths):**
  - Path A ([`herdr-tg-private`](./integrations/telegram-private/README.en.md)) is a private-DM bridge with inline alias buttons for live `herdr-app` coordinators and workers. It needs no group or forum topics. You pass the bot token at a hidden `getpass` prompt and tap Start in Telegram.
  - Path B uses the official Herdr TUI plugin `permgps.telegram-agents` to run one forum topic per TUI agent inside a Telegram group with Topics enabled. An optional helper, [`harness-tg-alias`](./integrations/telegram-alias/README.en.md), maps AI Harness names onto TUI tab labels so topic titles follow your renames.
  - Docs: [docs/TELEGRAM-INTEGRATION.md](./docs/TELEGRAM-INTEGRATION.md) (English, technical + Mermaid flows) and [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) (Bahasa Indonesia, step by step).

- **Herdr TUI theme (`herdr-tui/`):** matching theme config for the standalone `herdr` terminal TUI (`herdr-tui/config.toml` + [`herdr-tui/README.md`](./herdr-tui/README.md)), mapping the graphite chrome, `#7aa2f7` accent, and `STATUS_META` status colors via `[theme.custom]` and `[ui]`. It also keeps workspace headers visible in the sidebar (`agent_panel_sort = "spaces"` and `[ui.sidebar.spaces]`) and binds easy workspace switching, creation, renaming, and closing keys. Optional `herdr integration install opencode` and `herdr` skill setup are covered in the guide.

> **Language note:** the interface labels and built-in agent instructions are in **Indonesian** (`Utama`, `Riwayat`, `Penggunaan`, `Sedang bekerja`, etc.) — part of the original design. See `RECIPE.md` for exact string locations if you want to localize them.

## How the pieces fit together

Renaming a coordinator or worker while idle updates `harness.alias` or `harness.name` on `herdr-app`. Those labels feed the pane headers, sidebar cards, `harness talk`, and `harness-tg-private` Telegram buttons directly; when `harness-tg-alias` is bound to a matching TUI tab, they also flow into TUI tab labels and official-plugin Telegram topic titles.

The Obsidian exporter works alongside those pieces on a separate schedule. Every 15 minutes it reads local OpenCode and Antigravity session databases read-only, merges new and updated sessions into one chronological table by session key, and leaves your own notes outside `HARNESS:` markers untouched. Telegram gives you a way to send tasks and read replies from your phone while that history builds up in your vault.

Neither Telegram path nor the Obsidian daemon starts from the layout itself. Each is opt-in, and each has its own setup step below.

## Languages / Pilihan bahasa

This repository provides documentation in **English** and **Bahasa Indonesia**. Every document has a language switcher line directly under its main heading so you can jump between the two versions on GitHub. UI labels inside the app stay in Indonesian (`Utama`, `Riwayat`, `Penggunaan`, `Sedang bekerja`), so screenshots and button names match both versions.

| Topic | English | Bahasa Indonesia |
| --- | --- | --- |
| Overview and install | [README.md](./README.md) (this page) | [README.id.md](./README.id.md) |
| Agent build and verification recipe | [RECIPE.md](./RECIPE.md) (canonical agent recipe) | [docs/PANDUAN-RECIPE-VERIFIKASI.md](./docs/PANDUAN-RECIPE-VERIFIKASI.md) |
| Telegram integration | [docs/TELEGRAM-INTEGRATION.md](./docs/TELEGRAM-INTEGRATION.md) | [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) |
| Obsidian history export | [docs/OBSIDIAN-RIWAYAT.md](./docs/OBSIDIAN-RIWAYAT.md) | [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) |
| Herdr TUI theme and space controls | [herdr-tui/README.md](./herdr-tui/README.md) | [herdr-tui/CARA-PAKAI-TUI.md](./herdr-tui/CARA-PAKAI-TUI.md) |
| Private bridge package (`herdr-tg-private`) | [integrations/telegram-private/README.en.md](./integrations/telegram-private/README.en.md) | [integrations/telegram-private/README.md](./integrations/telegram-private/README.md) |
| TUI label helper (`harness-tg-alias`) | [integrations/telegram-alias/README.en.md](./integrations/telegram-alias/README.en.md) | [integrations/telegram-alias/README.md](./integrations/telegram-alias/README.md) |

`RECIPE.md` stays in English as the canonical machine-readable file given to coding agents, with every command and string literal matching the code. Its Bahasa Indonesia companion explains the same safety rules and verification steps with the exact same shell commands.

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

### Optional: Herdr TUI theme

To also theme the standalone `herdr` terminal TUI, see [`herdr-tui/README.md`](./herdr-tui/README.md) (merge `herdr-tui/config.toml` into `~/.config/herdr/config.toml`, then run `herdr config check` and `herdr server reload-config`). The TUI config includes space headers in the sidebar and workspace shortcuts (`Alt+1`–`Alt+9`, `Ctrl+B` `w` picker, `Ctrl+B` `Shift+N` new workspace, `Ctrl+B` `Shift+D` close with confirmation); see [Spaces in TUI](./herdr-tui/README.md#spaces-in-tui) and the Bahasa Indonesia guide [`herdr-tui/CARA-PAKAI-TUI.md`](./herdr-tui/CARA-PAKAI-TUI.md).

### Optional: Telegram integration

For private-DM control of AI Harness agents without a group (Path A), from the repository root run:

```sh
cd integrations/telegram-private
./install.sh
herdr-tg-private setup   # run in a visible interactive terminal by the human user
```

`install.sh` copies `bridge.py` and the systemd user unit (using `%h` paths), links `herdr-tg-private` into `~/.local/bin`, and enables the unit without starting it (the unit has `ConditionPathExists` on `config.json`) or overwriting an existing token config. During `setup`, type the bot token from `@BotFather` at the hidden prompt (never paste it into an agent chat) and press **Start** on the bot's `t.me` link in a private Telegram chat. Check it later with `herdr-tg-private status` or `journalctl --user -u herdr-tg-private.service -n 50`.

If you prefer a forum Topics group and Herdr TUI agents (Path B), see [docs/TELEGRAM-INTEGRATION.md](./docs/TELEGRAM-INTEGRATION.md) and [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) for `permgps.telegram-agents` setup and optional `harness-tg-alias` install and `bind` steps. Never run two pollers on the same bot token at the same time.

### Optional: Obsidian history export

The exporter is opt-in. Before starting it, decide where the note should live and write that single absolute path to `~/.config/herdr-app/harness/export-target.txt` (if this file is absent or empty, the default target is `~/Riwayat_Kerja_Mas_Wawan.md`):

```sh
mkdir -p "$HOME/.config/herdr-app/harness"
printf '%s\n' "$HOME/path/to/vault/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md" \
  > "$HOME/.config/herdr-app/harness/export-target.txt"
cat "$HOME/.config/herdr-app/harness/export-target.txt"   # check for typos: one line, exact vault path

harness riwayat-export start
harness riwayat-export status
harness riwayat-export once    # optional: trigger one upsert write right now
```

The exporter creates parent folders automatically, so check `cat` output before `start` or `once` to make sure a typo does not create a stray folder outside your vault. Stop automatic writes anytime with `harness riwayat-export stop`. See [docs/OBSIDIAN-RIWAYAT.md](./docs/OBSIDIAN-RIWAYAT.md) and [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) for marker rules and safe manual-note placement.

Requirements: Python 3 (stdlib only), `hc` and `herdr-app` CLI available, a POSIX shell environment. Tested on Linux (herdr-core `0.1.23`). Optional Telegram Path A uses systemd user services (`systemctl --user`); Telegram Path B also requires the standalone Herdr TUI (`herdr`).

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
