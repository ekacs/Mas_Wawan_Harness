# Mas_Wawan_Harness

**Language / Bahasa:** **English** (canonical agent recipe) · [Panduan verifikasi Bahasa Indonesia](./docs/PANDUAN-RECIPE-VERIFIKASI.md)

Mas_Wawan_Harness turns Herdr into a multi-workspace coordinator-and-worker AI harness: every workspace (space) gets at most one Coordinator (the first agent CLI opened in it), plus a separate `Workers` tab where up to 13 independent worker agents run side by side in their own panes in an automatically balanced grid, orchestrated from a single menubar sidebar (`Utama`, `Riwayat`, `Penggunaan`).

![Mas_Wawan_Harness](preview.png)

## What you see

The window is a horizontal row on the built-in `graphite` theme with accent `#7aa2f7`, UI font `Geist`, terminal font size `13` px, terminal padding `[8, 8]`, and a 1 px `border` divider.

**Left sidebar (`sidebar`):** a `column` sized `336` px (min `260`, max `480`, user-resizable), containing one full-height block (`harness`) that runs the `harness-panel` mod (no props). From top to bottom:

1. **Panel header (`gap: 8`):** `AI Harness` title (`13` px semibold) next to a pill showing the active space's worker count like `3/13` (`10.5` px on `raised`), and buttons `Grid` (re-balance current workspace's worker panes) and `+ Worker` (opens an inline task input).
2. **Menubar:** a `32` px-high row (`raised` background, `6` px rounded buttons) with three equal-width (`flex_1`) menu items — `Utama`, `Riwayat`, and `Penggunaan`. Only the selected menu is rendered below it. The active menu has `background` fill, `accent` border and text; inactive menus show muted text on `raised`. When any worker is `working`, the `Riwayat` menu button shows a small yellow dot `#eab308`.
3. **Menu content area** (fills all remaining sidebar height, `flex_1`, scrollable with its own scroll position per menu):
   - **`Utama` menu:**
     - Current space line: label `Space:`, space name, folder basename.
     - `SEMUA KOORDINATOR (N workspace)` card (shown when ≥2 coordinators exist): one `30` px row per coordinator workspace showing a live status dot, alias (e.g. `mas_wawan-2`), `spaceName · projectDirBasename` subline, worker count `k/13`, and a `W` button (switch to that workspace's `Workers` tab). Clicking a row switches to that space's `Coordinator` tab and focuses its pane.
     - Coordinator card (`surface` background, `accent` border, `9` px padding): alias (bold `12` px, e.g. `mas_wawan` — inline `Input` shown when renaming) with program name (`Antigravity`, `OpenCode`, etc.), terminal address (`t...`), live status sentence, `Rename` button (double-click on alias also opens inline rename), `Buka chat` button, `Ganti koordinator` button (opens a picker of other agent terminals in the space), `Mode: Delegasi` / `Mode: Auto` toggle button, and `Folder proyek:` line.
     - Workers header: `WORKERS RUANG INI (k/13)` and `Buka tab Workers` button.
     - Worker cards (`surface`, `8` px radius): custom name (when set) + `W{slot}` chip (or `W{slot}` bold when unnamed) + task label, second row showing status word, address, optional `{n} sub-agen` pill when the worker has live sub-agents, and buttons `Rename` (double-click row also starts inline rename), `Zoom` and `Close`. Clicking the card jumps to that worker's pane in the `Workers` tab (the `Rename` button stops mouse/click propagation so it does not focus-steal from the rename input).
     - If the space has no agent yet: a card `Belum ada Koordinator di space ini` explaining the first-agent rule, with `+ OpenCode` and `+ Claude` quick-launch buttons (or `Jadikan Koordinator sekarang` when an agent is already open).
   - **`Riwayat` menu (Riwayat Kerja across all workspaces):**
     - Top legend card showing the instructions `Klik baris = lompat ke pane · Klik link folder biru / Buka folder ↗ = File Explorer` and six colored dots with short labels (`Bekerja`, `Antri`, `Idle`, `Konfirmasi`, `Selesai`, `Error`), plus an `Update Obsidian` button above it (writes the Obsidian export once on demand).
     - One card per workspace that has a coordinator or workers: project folder basename in `12` px semibold with space name suffix when different, directory subline, `Buka folder ↗` link button (opens OS file explorer), a `Koordinator <alias>` row with a status badge, and one row per worker showing `W{slot}`, task text (truncated), a status badge, and a blue `↗ <path>` link to open that worker's directory in File Explorer.
     - Status badges (`20` px high pill with a `6` px colored dot and `10` px semibold text, tinted background at alpha `22` hex) use exact text + color:
       - `Sedang bekerja` — `#eab308` (yellow, status `working`)
       - `Antri` — `#38bdf8` (sky blue, task dispatched in the last ≤90 seconds whose turn has not started working yet)
       - `Idle` — `#94a3b8` (grey, status `idle`)
       - `Menunggu konfirmasi` — `#f97316` (orange, status `blocked`)
       - `Selesai` — `#22c55e` (green, status `done`)
       - `Error` — `#ef4444` (red, status `error`)
   - **`Penggunaan` menu (token, cost `$`, and active time from local agent logs):**
     - Top line `Diperbarui otomatis tiap 15 detik` and `↻ Segarkan` button.
     - `TOTAL SELURUH PROYEK` card (`raised` background, `accent` border): folder project count, `Token total` (compact Indonesian format like `73,21 jt` plus tooltip with full integer `73.210.000`), `Biaya total ($)` (with `native $X.XX + est $Y.YY` subtext), and `Waktu total` formatted `X hari Y jam Z menit` (e.g. `0 hari 1 jam 31 menit`).
     - `PER PROYEK (semua riwayat sesi)` rows sorted by token count descending: project basename, dollar cost (`$`), token count, active duration `X hari Y jam Z menit`, and a blue `↗ <path>` link opening the folder in File Explorer (`est $...` note when estimate is nonzero).
     - Footer note explaining data sources and definitions (in Indonesian).
4. **Footer area inside sidebar (below the active menu):** transient busy indicator (`●` pulsing via native `.loop` animation, never timer redraws), error banner (`blocked` color), or dismissible success notice, followed by a small hint line `Ctrl+1/2 tab · Alt+Z zoom · Ctrl+Shift+G grid`.

**Tab bar (`tabs`):** a `36` px block (`chrome` background, `window_drag: true`) running `harness-tabs` (no props). Shows the active space's tabs (`29` px pills, `12.8` px text) with program icon, name (named tabs keep their name; program-named tabs follow agent title like shipped `tabs`), status spinner/dot, and on the active tab a `×` close icon. Ends with `+` (opens Herdr's `new-menu` popup) and platform window buttons (`minimize`, `maximize`, close) when `window().buttons` is true.

**Main pane area (`main`):** a `block` showing `{"tab": "active"}` with `padding: 6` on `chrome` background. Pane frames: `gap: 6` (adjustable via layout option `pane_gaps` choices `0`, `4`, `6`, `10` — default `6`), `radius: 8`, `background`, `border` `1` px `border`, `focus` `1` px `accent`, `lone: true`, `focus_lone: false`. Pane header is `28` px at `top` running `harness-pane` (no props): program icon, pane name (for coordinators this is renamed to their alias such as `mas_wawan`), a small `Koordinator` pill on `raised` when the pane belongs to a Coordinator, live folder path shortened with `~`, status spinner for `working`, `Needs you` pill for `blocked`, green dot for `done`, and hover buttons `split-right`, `split-down`, `zoom`/`unzoom`, and `close` (reusing SVG assets from the shipped `mods/pane/` and `mods/workspace-chrome/` folders).

## How it behaves

### Workspace binding and Coordinator aliases
- Rule **1 workspace (space) = 1 Coordinator**. While `Mas_Wawan_Harness` is the shown layout and the window is visible, the panel checks the active space every `2.5` s. If the space has no Coordinator and has a visible pane agent (`program.agent` in Herdr's `agents()` with a pane, not a sub-agent, not labelled worker/coordinator), it auto-binds the earliest-opened agent (`created_ms` smallest, tie-broken by address).
- Binding (`harness bind`) labels the coordinator terminal (`harness.role=coordinator`, `harness.space=<spaceId>`, `harness.workersTab`, `harness.argv_b64` containing the clean worker launch argv like `["agy"]` or `["opencode"]`, `harness.agent`, `harness.policy` default `delegate`, `harness.alias`), renames its tab to `Coordinator` and moves it to position `1`, and creates (or reuses) a separate tab named `Workers` at position `2` (`focus: false` on tab creation so focus is never yanked). A placeholder shell is created in an empty `Workers` tab and automatically closed once the first worker pane arrives.
- `harness.alias` naming: unassigned live coordinators get the smallest unused default `mas_wawan` / `mas_wawan-N` (assigned inside a `flock` lock). Existing live aliases — including **custom aliases** — are never renumbered or reset by `ensure_aliases` (deduplicated case-insensitively). The coordinator pane is renamed to its alias.
- **Custom rename (idle-only, instant metadata change — does not prompt or wake the agent):** command `harness rename <ref> [name] [--reset] [--space ID] [--force]`. Allowed refs: coordinator address, alias, `coord`/`koordinator`/`my-coord`, worker address, slot (`1`/`W1`), or custom worker name. Validation: max 32 chars, non-empty, no `"`, `<`, `>`, not reserved comm words (`coord`, `koordinator`, `my-coord`, `all`, `semua`), not terminal-address-like (`t...`), and worker names may not look like a slot (`1`, `W2`). Coordinator aliases must be unique across live coordinators (case-insensitive). By default renaming is refused unless the target is `idle`/`done` (and a worker is outside the Antri recent-dispatch window); `working`/`blocked`/`antri`/`error` are refused with an error toast/message (`--force` overrides). Stores `harness.alias` on coordinators and `harness.name` on workers; worker pane titles become `<nama> · W<slot>` and later `harness send` dispatches preserve `harness.name` instead of overwriting it with the task label. `resolve_alias_addr` and `resolve_worker_ref` resolve custom names case-insensitively. In the UI: inline `Input` box (Enter saves via `harness rename`, Esc cancels) in the sidebar and in `harness-pane` header (`✎` button or double-click; header shows `harness.alias` / `harness.name` when set), plus palette command `harness-panel.rename-coord` ("Rename Alias Koordinator (AI Harness)").
- Folder of the project for a workspace defaults to the coordinator's live foreground working directory (`foreground.cwd`), falling back to the space's folder.

### Workers are real pane agents, not sub-agents (and can spawn sub-agents)
- Workers are launched via `hc run --bg --no-parent --keep` with labels `herdr.space=<spaceId>`, `herdr.tab=<workersTabId>` (Herdr adopts them as full panes in the `Workers` tab), plus `harness.role=worker`, `harness.space`, `harness.slot` (1..13), and `harness.task`. Because `parent` is null, they are not listed as sub-agents and do not die with a coordinator.
- Default worker program is the Coordinator's own CLI (`opencode`, `claude`, `agy`, `copilot`, `pi`, `codex --no-daemon`, etc.), stripped of session-resume flags (`--conversation` etc.). `--agent` can override per spawn (for example `--agent claude`).
- Hard cap: **at most 13 live workers per workspace's `Workers` tab**. Slot reservation (`count + slot pick + hc run`) runs inside a short `flock`; `spawn` runs several workers in parallel.
- Launching uses a temporary `hc` template (`~/.config/herdr-core/templates/hw-s<slot>-<hex>.md` with `command` and Indonesian `WORKER_RULES` body) so `hc` waits for agent readiness and pastes the worker instructions + task as the first message. `harness spawn` returns once the pane is adopted and placed in the balanced grid and first-message delivery has completed (or has been recovered).
- Workers may create **their own background sub-agents** with plain `hc run --bg` (no `--no-parent`, no `herdr.*` labels) so those sub-agents stay `parent`-linked to that worker (hidden without panes, counted in the worker's `{n} sub-agen` pill) and report via `hc send`.

### Balanced grid layout (up to 13 equal-area panes in one tab)
- After workers are added or removed (`retire`, user pane close, auto-balance toggle on pane-count change every `2.5` s), `balance` rebuilds the `Workers` tab's `root` node in the core `herdr-app` document using a binary `row`/`column` tree via `hc connect` JSON-RPC `doc.get` / `doc.set` (with version-conflict retries up to 8 times).
- Every internal `row`/`column` node has a unique `id` (`"s" + 32 hex chars`) and exactly two children with `size.weight` summing to `1.0` (`k/n` and `(n-k)/n`); every leaf block reuses its original pane `id` and `content.terminal`. Recursive contiguous-interval DP chooses split orientations minimizing squared log aspect deviation from target `1.45`. Every leaf ends up with equal area (`1/N` of the tab). Balancing never calls `space.select` or `tab.select`, so it never steals focus from your Coordinator chat.
- Because Herdr closes a tab when its last pane is closed, scripts never leave `Workers` with 0 panes: retiring the final pane spawns a fresh placeholder shell pane first, and `harness bind` / `spawn` recreates `Workers` if the user closed the tab.

### Agent statuses and colors
- Herdr's own agent statuses (`working`, `blocked`, `done`, `idle`) come from agent OSC 7501 reports and drive Herdr's tab/pane indicators plus the Coordinator card's text and dot (`theme()` colors `t.working`, `t.blocked`, `t.done`, `t.idle`).
- In `Riwayat`, the six status badges above (`working`/`antri`/`idle`/`blocked`/`done`/`error`) map to fixed hex colors with Indonesian labels. `error` shows when agent status is `error`; `Menunggu konfirmasi` (`blocked`) means the agent is stopped at a permission or confirmation prompt; `Antri` only applies to non-working, non-blocked workers within 90 s of a `harness` dispatch.

### Menubar, clicks, hovers, and keys
- Clicking `Utama` / `Riwayat` / `Penggunaan` switches the single visible view, saves `harness.activeMenu` to `localStorage` (`"utama"`, `"riwayat"`, or `"usage"`, default `"utama"`), and refreshes usage data in the background. Each menu keeps its own `ScrollHandle` scroll position.
- Menubar view specifics:
  - `+ Worker` opens an inline `Input` form in `Utama` (auto-switches to `Utama` if another menu was open); `Enter` spawns a worker with `harness spawn --task <text>`, `Esc` cancels. `Grid` runs `harness balance --clean-placeholder`.
  - Rename input in `Utama` and in `harness-pane` uses an `InputState` (`renameInput` in panel, `input` in pane header) with `change`/`submit`/`focus`/`blur` events; `Esc` cancels an active rename before closing other open forms. Palette command `"rename-coord"` (from `mod.json` `palette` → `nextCommand()`) starts renaming the active space's coordinator.
- In `Utama` worker cards: card click jumps to pane, `Zoom` focuses the pane in `Workers` tab and runs `pane.zoom`, `Close` calls `harness retire <addr> --space <spaceId>` (single click, no confirm). Workers are never auto-retired by coordinators.
  - Pane header (`harness-pane`) shows custom name (`harness.alias` for coordinators, `harness.name` for workers) when set, with a `✎` rename icon button and double-click-to-rename for coordinator/worker terminals (inline `Input` + `✓`/`✕` buttons), plus split-left/right/down, zoom/unzoom, and close icon buttons; non-hover state shows name/program name, `Koordinator` badge when applicable, folder, and live status.
- Layout-only keys (in `keys.json` under `"layout:Mas_Wawan_Harness"`, active only while this layout is shown):
  - `alt-z` → `pane.zoom`
  - `ctrl-shift-g` → `harness-panel.balance` (delivered through `nextCommand()`)
  - `ctrl-alt-n` → `harness-panel.add`
  - `ctrl-shift-x` → `harness-panel.close-focused-pane` (guarded)
  - `ctrl-shift-w` → `harness-panel.close-focused-tab` (guarded)
  - Existing Herdr defaults `ctrl-1`/`ctrl-2` (`tab.select`) and `ctrl-shift-z` (`pane.zoom`) continue to work.

### Coordinator close protection
- A Coordinator's pane or tab **cannot** be closed while its workspace still has any live workers (regardless of worker status) **or** while the Coordinator's status is `working`.
- Enforced identically across the pane header `×` (`harness-pane`), the tab bar `×` (`harness-tabs`), `ctrl-shift-x` and `ctrl-shift-w` routed through `harness-panel`, and `harness retire` (which refuses targets labelled `harness.role=coordinator`). Blocked attempts show a Herdr toast notification (`level: "warning"`, 7 s timeout) explaining how many workers are still open or that the Coordinator is working. Worker panes and non-coordinator tabs can still be closed by the user at any time.

### Communication & cooperation rules (enforced in CLI)
- Cross-workspace **Coordinator ⇄ Coordinator** communication is allowed and encouraged (`harness talk <alias-or-address> "<text>"`); workers belonging to each coordinator stay managed by their own coordinator.
- **Worker ⇄ Worker** communication (`harness talk` / `harness contacts`) is allowed **only within the same workspace** (plus worker ↔ its own coordinator). Workers and coordinators cannot directly message workers in other workspaces.
- Enforcement: `harness talk` and `harness send` check `check_comm_policy` using the calling terminal from `HC_TERMINAL_ID` (or `--from`) and refuse violations with a clear error and exit code 1. Cross-coordinator messages are wrapped in `<pesan-dari-koordinator-workspace-lain>` tags and worker-peer messages in `<pesan-dari-worker-teman>` tags so they are read as peer messages rather than user instructions. Instructions prohibit ack-only message loops.
- Aliases (`mas_wawan`, `mas_wawan-2`, or any custom coordinator alias) resolve directly as targets (`harness talk <alias> "..."`, case-insensitive). Custom worker names (`harness.name`) also resolve in `resolve_worker_ref` and `resolve_comm_target` (within the caller's workspace for workers).

### Coordinator policies and Antigravity (`agy`) handling
- Policy default for new coordinators is `delegate` (Delegasi Aktif: delegate tasks including multi-aspect open-source research to 2–5 parallel workers). `harness policy delegate|auto` updates the label and sends a `<harness-policy>` notice to a running coordinator when changed. The panel's `Mode:` button toggles it.
- For Antigravity workers, `harness spawn` auto-approves the folder trust prompt (`Do you trust the contents of this project?`) only when the cursor `>` is on `> Yes, I trust this folder` and the folder is inside the workspace project directory, then resends the full first message (`hc` confirms `first_message.sent == false`). Disable with `--no-auto-trust` or coordinator label `harness.auto_trust=0`. Manual recovery for any resolved prompt is `harness retry-first <ref>` (full messages stored under `~/.config/herdr-app/harness/launches/`).

## Built from

### Layout node tree (`layouts/Mas_Wawan_Harness.json`)
- Root `row` `id: "root"` (`theme: "graphite"`, `colors: {"accent": "#7aa2f7"}`, `font_size: 13`, `ui_font: "Geist"`, `terminal_padding: [8, 8]`, `background: "chrome"`, `divider: {width: 1, color: "border"}`, `preview: "mods/harness-panel/preview.svg"`, `title: "Mas_Wawan_Harness"`), with root `options`:
  - `auto_balance` (`switch`, label `Susun grid otomatis`, default `true` — read by the mod via `layoutOptions().auto_balance`)
  - `pane_gaps` (`choice`, values `"0"`, `"4"`, `"6"`, `"10"`, default `"6"` — `set` patches node `"main"` `content.pane.gap` to `0`, `4`, `6`, or `10`)
- Children of `root`:
  - `column` `id: "sidebar"` (`size: {px: 336}`, `min: 260`, `max: 480`, `divider: {width: 1, color: "border"}`), child:
    - `block` `id: "harness"` (`size: {weight: 1}`, `min: 0`) → `content: {mod: "harness-panel"}` (no `props`)
  - `column` `id: "work"` (`size: {weight: 1}`), children:
    - `block` `id: "tabs"` (`size: {px: 36}`, `window_drag: true`, `background: "chrome"`) → `content: {mod: "harness-tabs"}` (no `props`)
    - `block` `id: "main"` (`background: "chrome"`, `padding: 6`) → `content: {tab: "active", pane: {gap: 6, radius: 8, background: "background", border: {width: 1, color: "border"}, focus: {width: 1, color: "accent"}, focus_lone: false, lone: true, header: {content: {mod: "harness-pane"}, height: 28, position: "top"}}}`

### Mods (each has `mod.json` with `"place": "none"` so none auto-docks outside this layout)
1. `mods/harness-panel/` — `main.js` (default-exports `View` subclass `HarnessPanel`), `guard.js` (local copy of close-guard helpers; Herdr blocks imports outside a mod's own folder), `preview.svg` (preview art referenced by layout `preview`), and `scripts/` containing the complete Python 3 standard-library backend:
   - `harness.py` (orchestration CLI and core logic; subcommands `bind`, `spawn`, `status`, `get`, `send`, `contacts`, `talk`, `read`, `wait`, `interrupt`, `retire`, `balance`, `policy`, `rename`, `retry-first`, `approver`, `riwayat-export`)
   - `approver.py` (background Antigravity permission helper for `hc`/`harness` conversation-scoped prefixes)
   - `usage_stats.py` (reads OpenCode and Antigravity local databases and returns token/cost/duration JSON)
   - `riwayat_exporter.py` (writes the combined Riwayat + Penggunaan Markdown tables to an Obsidian-compatible `.md` file every 15 min when enabled, using **cumulative non-deleting upsert** rather than snapshot overwrite)
   - `props` role: none. State kept on `this` in `init`/`handlers`; `localStorage` keys used: `harness.activeMenu`. Three `ScrollHandle.new()` instances (`this.scrollUtama`, `this.scrollRiwayat`, `this.scrollUsage`) created in `init`. Background timers (`cx.timer.every`) created only when `!checking()`. `nextCommand()` loop runs inside `cx.spawn` and dispatches `"balance"`, `"add"`, `"close-focused-pane"`, `"close-focused-tab"`, `"rename-coord"`. `close()` releases `this.input` and `this.renameInput` (`InputState`).
2. `mods/harness-pane/` — `main.js` (`HarnessPaneHeader` view, hover state and inline rename `Input` state, no `props` except layout-supplied `props().pane` and `props().terminal`), `guard.js`, `mod.json`. Reuses SVG icons from `mods/pane/{split-right,split-down,zoom,unzoom,close}.svg` and spinner `mods/workspace-chrome/spinner.svg` (all shipped with Herdr).
3. `mods/harness-tabs/` — `main.js` (`HarnessTabs` view with `ScrollHandle`, swipe/wheel tab switching, drag-reorder `tab.move`, double-click `tab.rename`, `new-menu` overlay for `+`, guarded tab `×`), `guard.js`, `mod.json`. Uses `mods/pane/close.svg`, `mods/workspace-chrome/spinner.svg`, and on Windows `mods/tabs/win-min.svg`, `win-restore.svg`, `win-max.svg`, `win-close.svg` (shipped icons). Calls `openOverlay({mod: "new-menu", kind: "popup", width: 250, height: 512})` (shipped `new-menu`).

### `herdr` module functions and commands used
- Functions imported from `"herdr"`: `spaces`, `panes`, `agents`, `terminals`, `theme`, `run`, `notify`, `exec`, `checking`, `window` (`platform`, `visible`), `layoutOptions`, `appHome`, `home`, `nextCommand`, and in `harness-pane`/`harness-tabs` also `props`, `layout` (`harness-tabs` also `openOverlay`, `settings`).
- App commands via `run(...)` / `herdr-app do` (from Python): `space.select`, `tab.select`, `tab.new`, `tab.move`, `tab.rename`, `tab.close`, `pane.focus`, `pane.zoom`, `pane.split`, `pane.close`, `pane.rename`, `layout.toggle` (via keys), and layout switching via `layout.switch {name: "Mas_Wawan_Harness"}`. `layout.toggle {id: "sidebar"}` etc. are standard Herdr keys.
- External programs run by scripts (`harness.py` and `approver.py` via Python `subprocess`):
  - `hc` (`run`, `ls`, `get`, `label`, `send`, `wait`, `read`, `keys`, `kill`, `rm`, `interrupt`, `connect` JSON-RPC `doc.get`/`doc.set`)
  - `herdr-app` (`ls`, `do <command>` for `tab.*`, `pane.*` — all with explicit required arguments so no dialog is opened)
  - `python3` (invoked by the mod via `exec("python3", [...])` to run `harness.py` and `usage_stats.py`)
  - File explorer opener on row/button click via `exec`: `xdg-open <dir>` on Linux, `open <dir>` on macOS, `explorer.exe <dir>` on Windows.
  - Agent CLIs spawned as workers (interactive only): same CLI argv detected from Coordinator (e.g. `opencode`, `agy`, `claude`, `copilot`, `pi`, `codex --no-daemon`), launched in `sh -c` by `hc` templates. Workers use their own model network APIs; `harness.py`/`approver.py` themselves make no external HTTP requests.

### Art
- `mods/harness-panel/preview.svg`: simple schematic SVG used for Herdr Settings layout preview.
- `preview.png`: real screenshot of the layout running.

## Watch out

**Network, `exec`, external file access, and background daemons (read before installing):**
- This is a powerful orchestration harness, not a passive display widget. Mods and Python scripts run local commands with your user privileges and mutate Herdr spaces, tabs, panes, and terminal labels. Before adding it to someone else's setup, tell them:
  1. It runs `python3` scripts, `hc`, and `herdr-app` commands via `exec` and `subprocess`, and opens folders in the OS file explorer when folder links are clicked (`xdg-open`/`open`/`explorer.exe`).
  2. For `Penggunaan`, `usage_stats.py` **reads outside the mod folder**: OpenCode's SQLite database `~/.local/share/opencode/opencode.db` and Antigravity's databases `~/.gemini/antigravity-cli/conversation_summaries.db` and `~/.gemini/antigravity-cli/conversations/*.db` — **read-only** (`file:...?mode=ro`), and nothing is uploaded by these scripts.
  3. It **writes runtime files outside the mod folder**: state, locks, heartbeat files, launch records, and `approvals.log` under `~/.config/herdr-app/harness/`; temporary `hw-*.md` launch templates under `~/.config/herdr-core/templates/` (deleted once older than 1 hour); and, if absent, a non-destructive symlink `~/.local/bin/harness` pointing to `mods/harness-panel/scripts/harness.py` (never overwrites a non-symlink file or a symlink not pointing to a `harness.py`).
  4. It starts a background `hc` daemon **`harness-approver`** (`--no-parent --keep`, label `harness.approver=1`) automatically on `bind` and `spawn` (unless `HARNESS_NO_APPROVER=1` is set). On Antigravity (`agy`) permission modals (`Approve Bash:`), `approver.py` auto-selects the **conversation-scoped** allow option (option 2, `start with 'hc'` and `'harness'` on workers; `harness` only on coordinators), after verifying cursor position by re-reading the screen. It never picks the persist-to-`settings.json` option, skips `hc send` to other workspaces on workers, and appends every action to `~/.config/herdr-app/harness/approvals.log`. Stop it anytime with `harness approver stop` (and `hc label` / label kill prevents auto-restart until next `bind`/`spawn`).
  5. The 15-minute Obsidian/Markdown export daemon **`harness-riwayat-export`** (`harness.riwayat_export=1`) is **opt-in** — it does NOT start automatically from the layout. It runs only after `harness riwayat-export start` and writes `Riwayat_Kerja_Mas_Wawan.md` every 15 minutes to the path in `~/.config/herdr-app/harness/export-target.txt` (default `~/Riwayat_Kerja_Mas_Wawan.md`). Stop it with `harness riwayat-export stop`. Since the cumulative-update change, each write is an **upsert merge** keyed by `<!--rk <oc:sessionId|agy:convId> START_MS-->` in cell 1: new sessions are inserted chronologically, existing rows are updated, previously stored history rows absent from current DB scans are **retained**, and text outside `<!-- HARNESS:<SECTION> -->` … `<!-- HARNESS:<SECTION> END -->` marker pairs (7 pairs: `INTRO`, `STATUS`, `LIVE`, `HISTORY`, `LEGEND`, `USAGE`, `FOOTER`) is preserved byte-for-byte. Legacy files without markers are migrated once (existing foreign `H2` sections moved to a `Catatan Manual` area outside all markers). Reads of SQLite DBs remain read-only (`mode=ro`), and file replacement is atomic (`tmp` + `os.replace`). CLI `--once --target <path>` prints one JSON object (including `history_entries`, `history_earliest`, `history_oc`, `history_agy`).

**Gotchas a fresh build can easily trip on:**
- **Mod import boundary:** Herdr's module sandbox rejects imports outside the mod's own folder (`../harness-pane/guard.js` fails `herdr-app check` with `module ... resolves outside the application directory`). Each mod that needs `guard.js` carries its own identical copy (`mods/harness-panel/guard.js`, `mods/harness-pane/guard.js`, `mods/harness-tabs/guard.js`), imported as `"./guard.js"`.
- **Backend script location:** keep the four Python scripts together in `mods/harness-panel/scripts/`. `harness-panel/main.js` resolves them via `appHome() + "/mods/harness-panel/scripts/..."` and `harness.py` resolves `approver.py` / `riwayat_exporter.py` relative to `Path(__file__).resolve().parent`. If you rename the `harness-panel` mod folder during installation, update `this.script` and `this.usageScript` in `mods/harness-panel/main.js` accordingly (and the CLI symlink). Python bytecode cache (`__pycache__`) is suppressed via `sys.dont_write_bytecode = True` in the importing scripts so Python does not write into the hot-reloaded mod folder.
- **Layout name and `keys.json` section must match:** `keys.json` uses `"layout:Mas_Wawan_Harness"`. If the layout file is renamed during install to avoid a name clash, rename that key section too. Merge `keys.json` into the person's existing keys — never overwrite their existing bindings.
- **Tab `root` tree format is NOT a free flexbox tree:** in Herdr's core `herdr-app` document (`doc.get`/`doc.set`), every `row`/`column` node needs an `id` (or Herdr flattens/ignores it) and should have exactly 2 children (`pane.split` always creates 2-child splits; a container with 1 child renders that child at half size in our tests). Always preserve each leaf's existing block `id` (`content: {terminal: "..."}`) so pane identity is kept. Use optimistic version retries on `doc.set`.
- **Closing the last pane closes the tab:** Herdr closes a tab when its last pane closes. Always keep at least one placeholder shell pane before closing a worker that would leave `Workers` with 0 panes, and never call `pane.close` on the last pane of `Workers`.
- **`parent` and sidebar grouping:** in Herdr's sidebar, any terminal with `parent` set is nested as a "helper" under its parent. That is why workers MUST be spawned with `--no-parent` (and why worker sub-agents use normal `hc run` without `--no-parent`).
- **CLI-specific quirks handled by the code:** OpenCode V2 rejects positional prompts (`opencode "<task>"` treats prompt as a directory and exits 1 — `hc` templates and `hc send` avoid this). Antigravity (`agy`) shows folder trust and `Approve Bash` modals that cause `hc` template `first_message` to fail with `sent: false`; auto-trust (inside project dir) and `approver.py` handle them, and `harness retry-first` recovers manually approved modals. Always check `harness spawn` JSON `first_message_ok` and `warning` fields.
- **No automatic worker killing by coordinators:** workers are only closed when the user clicks `Close` / `×` or explicitly tells the coordinator to close them (policy enforced in `COORD_BRIEFING` and `retire` guards). `WORKER_RULES` and `COORD_BRIEFING` text and the UI labels are in **Indonesian** by design; translate `STATUS_META`, strings in `main.js`, and the prompt constants in `scripts/harness.py` if you want an English UI/prompt experience.

**Limits and setup assumptions:**
- Maximum **13** live workers per `Workers` tab (enforced in `spawn`, not by Herdr). Coordinator count is bounded only by number of spaces.
- `Penggunaan` aggregates **OpenCode and Antigravity** local logs only. **Claude Code usage is not included** (Claude Code stores usage in `~/.claude/projects/**/*.jsonl`, which is not read here). Cost `$` mixes native OpenCode `cost` (`$0.00` on OpenCode Go subscriptions) and reference API-equivalent estimates for Antigravity (`$2.00` input / `$0.10` cache read / `$10.00` output per 1M tokens — labeled `est` / `estimasi`, not actual subscription charges). Active time excludes user idle gaps and sums model turn durations (per-message `completed - created` in OpenCode; step `meta.6 - meta.1` timestamps on `step_type=15` in Antigravity).
- Coordinator close protection applies to UI buttons and `keys.json` bindings in `Mas_Wawan_Harness` plus `harness retire`; a script calling `herdr-app do pane.close` directly bypasses UI guards (briefing forbids coordinators from doing so themselves).
- Designed and tested on **Linux** (Python 3 standard library, `bash`, `hc` with `--no-parent` and `hc connect`, KDE `dolphin` via `xdg-open`). macOS and Windows file-open fallbacks (`open`, `explorer.exe`) are wired in but untested; Windows without POSIX `sh`/`bash`/`python3` is not supported. Requires a running Herdr app (`herdr-app ls`/`do`) for adoption, pane renaming, and `app_do`, and Herdr `core` versions supporting `doc.get`/`doc.set` and `--no-parent` (tested with herdr-core `0.1.23` and Herdr app current December 2026 build).

## Done when

1. `herdr-app check` exits 0 for all three mods: `herdr-app check ~/.config/herdr-app/mods/harness-panel`, `.../mods/harness-pane`, and `.../mods/harness-tabs`.
2. Running `herdr-app do layout.switch '{"name":"Mas_Wawan_Harness"}'` makes `herdr-app status` report `"layout": "Mas_Wawan_Harness"` and `"errors": []`.
3. Open a new local space and start one interactive agent CLI (e.g. `opencode` or `claude`) in it while `Mas_Wawan_Harness` is shown. Within ~4–6 s, `hc get <terminal>` shows `labels["harness.role"] == "coordinator"`, a `harness.alias` matching `^mas_wawan(-[0-9]+)?# Mas_Wawan_Harness

Mas_Wawan_Harness turns Herdr into a multi-workspace coordinator-and-worker AI harness: every workspace (space) gets at most one Coordinator (the first agent CLI opened in it), plus a separate `Workers` tab where up to 13 independent worker agents run side by side in their own panes in an automatically balanced grid, orchestrated from a single menubar sidebar (`Utama`, `Riwayat`, `Penggunaan`).

![Mas_Wawan_Harness](preview.png)

## What you see

The window is a horizontal row on the built-in `graphite` theme with accent `#7aa2f7`, UI font `Geist`, terminal font size `13` px, terminal padding `[8, 8]`, and a 1 px `border` divider.

**Left sidebar (`sidebar`):** a `column` sized `336` px (min `260`, max `480`, user-resizable), containing one full-height block (`harness`) that runs the `harness-panel` mod (no props). From top to bottom:

1. **Panel header (`gap: 8`):** `AI Harness` title (`13` px semibold) next to a pill showing the active space's worker count like `3/13` (`10.5` px on `raised`), and buttons `Grid` (re-balance current workspace's worker panes) and `+ Worker` (opens an inline task input).
2. **Menubar:** a `32` px-high row (`raised` background, `6` px rounded buttons) with three equal-width (`flex_1`) menu items — `Utama`, `Riwayat`, and `Penggunaan`. Only the selected menu is rendered below it. The active menu has `background` fill, `accent` border and text; inactive menus show muted text on `raised`. When any worker is `working`, the `Riwayat` menu button shows a small yellow dot `#eab308`.
3. **Menu content area** (fills all remaining sidebar height, `flex_1`, scrollable with its own scroll position per menu):
   - **`Utama` menu:**
     - Current space line: label `Space:`, space name, folder basename.
     - `SEMUA KOORDINATOR (N workspace)` card (shown when ≥2 coordinators exist): one `30` px row per coordinator workspace showing a live status dot, alias (e.g. `mas_wawan-2`), `spaceName · projectDirBasename` subline, worker count `k/13`, and a `W` button (switch to that workspace's `Workers` tab). Clicking a row switches to that space's `Coordinator` tab and focuses its pane.
     - Coordinator card (`surface` background, `accent` border, `9` px padding): alias (bold `12` px, e.g. `mas_wawan` — inline `Input` shown when renaming) with program name (`Antigravity`, `OpenCode`, etc.), terminal address (`t...`), live status sentence, `Rename` button (double-click on alias also opens inline rename), `Buka chat` button, `Ganti koordinator` button (opens a picker of other agent terminals in the space), `Mode: Delegasi` / `Mode: Auto` toggle button, and `Folder proyek:` line.
     - Workers header: `WORKERS RUANG INI (k/13)` and `Buka tab Workers` button.
     - Worker cards (`surface`, `8` px radius): custom name (when set) + `W{slot}` chip (or `W{slot}` bold when unnamed) + task label, second row showing status word, address, optional `{n} sub-agen` pill when the worker has live sub-agents, and buttons `Rename` (double-click row also starts inline rename), `Zoom` and `Close`. Clicking the card jumps to that worker's pane in the `Workers` tab (the `Rename` button stops mouse/click propagation so it does not focus-steal from the rename input).
     - If the space has no agent yet: a card `Belum ada Koordinator di space ini` explaining the first-agent rule, with `+ OpenCode` and `+ Claude` quick-launch buttons (or `Jadikan Koordinator sekarang` when an agent is already open).
   - **`Riwayat` menu (Riwayat Kerja across all workspaces):**
     - Top legend card showing the instructions `Klik baris = lompat ke pane · Klik link folder biru / Buka folder ↗ = File Explorer` and six colored dots with short labels (`Bekerja`, `Antri`, `Idle`, `Konfirmasi`, `Selesai`, `Error`), plus an `Update Obsidian` button above it (writes the Obsidian export once on demand).
     - One card per workspace that has a coordinator or workers: project folder basename in `12` px semibold with space name suffix when different, directory subline, `Buka folder ↗` link button (opens OS file explorer), a `Koordinator <alias>` row with a status badge, and one row per worker showing `W{slot}`, task text (truncated), a status badge, and a blue `↗ <path>` link to open that worker's directory in File Explorer.
     - Status badges (`20` px high pill with a `6` px colored dot and `10` px semibold text, tinted background at alpha `22` hex) use exact text + color:
       - `Sedang bekerja` — `#eab308` (yellow, status `working`)
       - `Antri` — `#38bdf8` (sky blue, task dispatched in the last ≤90 seconds whose turn has not started working yet)
       - `Idle` — `#94a3b8` (grey, status `idle`)
       - `Menunggu konfirmasi` — `#f97316` (orange, status `blocked`)
       - `Selesai` — `#22c55e` (green, status `done`)
       - `Error` — `#ef4444` (red, status `error`)
   - **`Penggunaan` menu (token, cost `$`, and active time from local agent logs):**
     - Top line `Diperbarui otomatis tiap 15 detik` and `↻ Segarkan` button.
     - `TOTAL SELURUH PROYEK` card (`raised` background, `accent` border): folder project count, `Token total` (compact Indonesian format like `73,21 jt` plus tooltip with full integer `73.210.000`), `Biaya total ($)` (with `native $X.XX + est $Y.YY` subtext), and `Waktu total` formatted `X hari Y jam Z menit` (e.g. `0 hari 1 jam 31 menit`).
     - `PER PROYEK (semua riwayat sesi)` rows sorted by token count descending: project basename, dollar cost (`$`), token count, active duration `X hari Y jam Z menit`, and a blue `↗ <path>` link opening the folder in File Explorer (`est $...` note when estimate is nonzero).
     - Footer note explaining data sources and definitions (in Indonesian).
4. **Footer area inside sidebar (below the active menu):** transient busy indicator (`●` pulsing via native `.loop` animation, never timer redraws), error banner (`blocked` color), or dismissible success notice, followed by a small hint line `Ctrl+1/2 tab · Alt+Z zoom · Ctrl+Shift+G grid`.

**Tab bar (`tabs`):** a `36` px block (`chrome` background, `window_drag: true`) running `harness-tabs` (no props). Shows the active space's tabs (`29` px pills, `12.8` px text) with program icon, name (named tabs keep their name; program-named tabs follow agent title like shipped `tabs`), status spinner/dot, and on the active tab a `×` close icon. Ends with `+` (opens Herdr's `new-menu` popup) and platform window buttons (`minimize`, `maximize`, close) when `window().buttons` is true.

**Main pane area (`main`):** a `block` showing `{"tab": "active"}` with `padding: 6` on `chrome` background. Pane frames: `gap: 6` (adjustable via layout option `pane_gaps` choices `0`, `4`, `6`, `10` — default `6`), `radius: 8`, `background`, `border` `1` px `border`, `focus` `1` px `accent`, `lone: true`, `focus_lone: false`. Pane header is `28` px at `top` running `harness-pane` (no props): program icon, pane name (for coordinators this is renamed to their alias such as `mas_wawan`), a small `Koordinator` pill on `raised` when the pane belongs to a Coordinator, live folder path shortened with `~`, status spinner for `working`, `Needs you` pill for `blocked`, green dot for `done`, and hover buttons `split-right`, `split-down`, `zoom`/`unzoom`, and `close` (reusing SVG assets from the shipped `mods/pane/` and `mods/workspace-chrome/` folders).

## How it behaves

### Workspace binding and Coordinator aliases
- Rule **1 workspace (space) = 1 Coordinator**. While `Mas_Wawan_Harness` is the shown layout and the window is visible, the panel checks the active space every `2.5` s. If the space has no Coordinator and has a visible pane agent (`program.agent` in Herdr's `agents()` with a pane, not a sub-agent, not labelled worker/coordinator), it auto-binds the earliest-opened agent (`created_ms` smallest, tie-broken by address).
- Binding (`harness bind`) labels the coordinator terminal (`harness.role=coordinator`, `harness.space=<spaceId>`, `harness.workersTab`, `harness.argv_b64` containing the clean worker launch argv like `["agy"]` or `["opencode"]`, `harness.agent`, `harness.policy` default `delegate`, `harness.alias`), renames its tab to `Coordinator` and moves it to position `1`, and creates (or reuses) a separate tab named `Workers` at position `2` (`focus: false` on tab creation so focus is never yanked). A placeholder shell is created in an empty `Workers` tab and automatically closed once the first worker pane arrives.
- `harness.alias` naming: unassigned live coordinators get the smallest unused default `mas_wawan` / `mas_wawan-N` (assigned inside a `flock` lock). Existing live aliases — including **custom aliases** — are never renumbered or reset by `ensure_aliases` (deduplicated case-insensitively). The coordinator pane is renamed to its alias.
- **Custom rename (idle-only, instant metadata change — does not prompt or wake the agent):** command `harness rename <ref> [name] [--reset] [--space ID] [--force]`. Allowed refs: coordinator address, alias, `coord`/`koordinator`/`my-coord`, worker address, slot (`1`/`W1`), or custom worker name. Validation: max 32 chars, non-empty, no `"`, `<`, `>`, not reserved comm words (`coord`, `koordinator`, `my-coord`, `all`, `semua`), not terminal-address-like (`t...`), and worker names may not look like a slot (`1`, `W2`). Coordinator aliases must be unique across live coordinators (case-insensitive). By default renaming is refused unless the target is `idle`/`done` (and a worker is outside the Antri recent-dispatch window); `working`/`blocked`/`antri`/`error` are refused with an error toast/message (`--force` overrides). Stores `harness.alias` on coordinators and `harness.name` on workers; worker pane titles become `<nama> · W<slot>` and later `harness send` dispatches preserve `harness.name` instead of overwriting it with the task label. `resolve_alias_addr` and `resolve_worker_ref` resolve custom names case-insensitively. In the UI: inline `Input` box (Enter saves via `harness rename`, Esc cancels) in the sidebar and in `harness-pane` header (`✎` button or double-click; header shows `harness.alias` / `harness.name` when set), plus palette command `harness-panel.rename-coord` ("Rename Alias Koordinator (AI Harness)").
- Folder of the project for a workspace defaults to the coordinator's live foreground working directory (`foreground.cwd`), falling back to the space's folder.

### Workers are real pane agents, not sub-agents (and can spawn sub-agents)
- Workers are launched via `hc run --bg --no-parent --keep` with labels `herdr.space=<spaceId>`, `herdr.tab=<workersTabId>` (Herdr adopts them as full panes in the `Workers` tab), plus `harness.role=worker`, `harness.space`, `harness.slot` (1..13), and `harness.task`. Because `parent` is null, they are not listed as sub-agents and do not die with a coordinator.
- Default worker program is the Coordinator's own CLI (`opencode`, `claude`, `agy`, `copilot`, `pi`, `codex --no-daemon`, etc.), stripped of session-resume flags (`--conversation` etc.). `--agent` can override per spawn (for example `--agent claude`).
- Hard cap: **at most 13 live workers per workspace's `Workers` tab**. Slot reservation (`count + slot pick + hc run`) runs inside a short `flock`; `spawn` runs several workers in parallel.
- Launching uses a temporary `hc` template (`~/.config/herdr-core/templates/hw-s<slot>-<hex>.md` with `command` and Indonesian `WORKER_RULES` body) so `hc` waits for agent readiness and pastes the worker instructions + task as the first message. `harness spawn` returns once the pane is adopted and placed in the balanced grid and first-message delivery has completed (or has been recovered).
- Workers may create **their own background sub-agents** with plain `hc run --bg` (no `--no-parent`, no `herdr.*` labels) so those sub-agents stay `parent`-linked to that worker (hidden without panes, counted in the worker's `{n} sub-agen` pill) and report via `hc send`.

### Balanced grid layout (up to 13 equal-area panes in one tab)
- After workers are added or removed (`retire`, user pane close, auto-balance toggle on pane-count change every `2.5` s), `balance` rebuilds the `Workers` tab's `root` node in the core `herdr-app` document using a binary `row`/`column` tree via `hc connect` JSON-RPC `doc.get` / `doc.set` (with version-conflict retries up to 8 times).
- Every internal `row`/`column` node has a unique `id` (`"s" + 32 hex chars`) and exactly two children with `size.weight` summing to `1.0` (`k/n` and `(n-k)/n`); every leaf block reuses its original pane `id` and `content.terminal`. Recursive contiguous-interval DP chooses split orientations minimizing squared log aspect deviation from target `1.45`. Every leaf ends up with equal area (`1/N` of the tab). Balancing never calls `space.select` or `tab.select`, so it never steals focus from your Coordinator chat.
- Because Herdr closes a tab when its last pane is closed, scripts never leave `Workers` with 0 panes: retiring the final pane spawns a fresh placeholder shell pane first, and `harness bind` / `spawn` recreates `Workers` if the user closed the tab.

### Agent statuses and colors
- Herdr's own agent statuses (`working`, `blocked`, `done`, `idle`) come from agent OSC 7501 reports and drive Herdr's tab/pane indicators plus the Coordinator card's text and dot (`theme()` colors `t.working`, `t.blocked`, `t.done`, `t.idle`).
- In `Riwayat`, the six status badges above (`working`/`antri`/`idle`/`blocked`/`done`/`error`) map to fixed hex colors with Indonesian labels. `error` shows when agent status is `error`; `Menunggu konfirmasi` (`blocked`) means the agent is stopped at a permission or confirmation prompt; `Antri` only applies to non-working, non-blocked workers within 90 s of a `harness` dispatch.

### Menubar, clicks, hovers, and keys
- Clicking `Utama` / `Riwayat` / `Penggunaan` switches the single visible view, saves `harness.activeMenu` to `localStorage` (`"utama"`, `"riwayat"`, or `"usage"`, default `"utama"`), and refreshes usage data in the background. Each menu keeps its own `ScrollHandle` scroll position.
- Menubar view specifics:
  - `+ Worker` opens an inline `Input` form in `Utama` (auto-switches to `Utama` if another menu was open); `Enter` spawns a worker with `harness spawn --task <text>`, `Esc` cancels. `Grid` runs `harness balance --clean-placeholder`.
  - Rename input in `Utama` and in `harness-pane` uses an `InputState` (`renameInput` in panel, `input` in pane header) with `change`/`submit`/`focus`/`blur` events; `Esc` cancels an active rename before closing other open forms. Palette command `"rename-coord"` (from `mod.json` `palette` → `nextCommand()`) starts renaming the active space's coordinator.
- In `Utama` worker cards: card click jumps to pane, `Zoom` focuses the pane in `Workers` tab and runs `pane.zoom`, `Close` calls `harness retire <addr> --space <spaceId>` (single click, no confirm). Workers are never auto-retired by coordinators.
  - Pane header (`harness-pane`) shows custom name (`harness.alias` for coordinators, `harness.name` for workers) when set, with a `✎` rename icon button and double-click-to-rename for coordinator/worker terminals (inline `Input` + `✓`/`✕` buttons), plus split-left/right/down, zoom/unzoom, and close icon buttons; non-hover state shows name/program name, `Koordinator` badge when applicable, folder, and live status.
- Layout-only keys (in `keys.json` under `"layout:Mas_Wawan_Harness"`, active only while this layout is shown):
  - `alt-z` → `pane.zoom`
  - `ctrl-shift-g` → `harness-panel.balance` (delivered through `nextCommand()`)
  - `ctrl-alt-n` → `harness-panel.add`
  - `ctrl-shift-x` → `harness-panel.close-focused-pane` (guarded)
  - `ctrl-shift-w` → `harness-panel.close-focused-tab` (guarded)
  - Existing Herdr defaults `ctrl-1`/`ctrl-2` (`tab.select`) and `ctrl-shift-z` (`pane.zoom`) continue to work.

### Coordinator close protection
- A Coordinator's pane or tab **cannot** be closed while its workspace still has any live workers (regardless of worker status) **or** while the Coordinator's status is `working`.
- Enforced identically across the pane header `×` (`harness-pane`), the tab bar `×` (`harness-tabs`), `ctrl-shift-x` and `ctrl-shift-w` routed through `harness-panel`, and `harness retire` (which refuses targets labelled `harness.role=coordinator`). Blocked attempts show a Herdr toast notification (`level: "warning"`, 7 s timeout) explaining how many workers are still open or that the Coordinator is working. Worker panes and non-coordinator tabs can still be closed by the user at any time.

### Communication & cooperation rules (enforced in CLI)
- Cross-workspace **Coordinator ⇄ Coordinator** communication is allowed and encouraged (`harness talk <alias-or-address> "<text>"`); workers belonging to each coordinator stay managed by their own coordinator.
- **Worker ⇄ Worker** communication (`harness talk` / `harness contacts`) is allowed **only within the same workspace** (plus worker ↔ its own coordinator). Workers and coordinators cannot directly message workers in other workspaces.
- Enforcement: `harness talk` and `harness send` check `check_comm_policy` using the calling terminal from `HC_TERMINAL_ID` (or `--from`) and refuse violations with a clear error and exit code 1. Cross-coordinator messages are wrapped in `<pesan-dari-koordinator-workspace-lain>` tags and worker-peer messages in `<pesan-dari-worker-teman>` tags so they are read as peer messages rather than user instructions. Instructions prohibit ack-only message loops.
- Aliases (`mas_wawan`, `mas_wawan-2`, or any custom coordinator alias) resolve directly as targets (`harness talk <alias> "..."`, case-insensitive). Custom worker names (`harness.name`) also resolve in `resolve_worker_ref` and `resolve_comm_target` (within the caller's workspace for workers).

### Coordinator policies and Antigravity (`agy`) handling
- Policy default for new coordinators is `delegate` (Delegasi Aktif: delegate tasks including multi-aspect open-source research to 2–5 parallel workers). `harness policy delegate|auto` updates the label and sends a `<harness-policy>` notice to a running coordinator when changed. The panel's `Mode:` button toggles it.
- For Antigravity workers, `harness spawn` auto-approves the folder trust prompt (`Do you trust the contents of this project?`) only when the cursor `>` is on `> Yes, I trust this folder` and the folder is inside the workspace project directory, then resends the full first message (`hc` confirms `first_message.sent == false`). Disable with `--no-auto-trust` or coordinator label `harness.auto_trust=0`. Manual recovery for any resolved prompt is `harness retry-first <ref>` (full messages stored under `~/.config/herdr-app/harness/launches/`).

## Built from

### Layout node tree (`layouts/Mas_Wawan_Harness.json`)
- Root `row` `id: "root"` (`theme: "graphite"`, `colors: {"accent": "#7aa2f7"}`, `font_size: 13`, `ui_font: "Geist"`, `terminal_padding: [8, 8]`, `background: "chrome"`, `divider: {width: 1, color: "border"}`, `preview: "mods/harness-panel/preview.svg"`, `title: "Mas_Wawan_Harness"`), with root `options`:
  - `auto_balance` (`switch`, label `Susun grid otomatis`, default `true` — read by the mod via `layoutOptions().auto_balance`)
  - `pane_gaps` (`choice`, values `"0"`, `"4"`, `"6"`, `"10"`, default `"6"` — `set` patches node `"main"` `content.pane.gap` to `0`, `4`, `6`, or `10`)
- Children of `root`:
  - `column` `id: "sidebar"` (`size: {px: 336}`, `min: 260`, `max: 480`, `divider: {width: 1, color: "border"}`), child:
    - `block` `id: "harness"` (`size: {weight: 1}`, `min: 0`) → `content: {mod: "harness-panel"}` (no `props`)
  - `column` `id: "work"` (`size: {weight: 1}`), children:
    - `block` `id: "tabs"` (`size: {px: 36}`, `window_drag: true`, `background: "chrome"`) → `content: {mod: "harness-tabs"}` (no `props`)
    - `block` `id: "main"` (`background: "chrome"`, `padding: 6`) → `content: {tab: "active", pane: {gap: 6, radius: 8, background: "background", border: {width: 1, color: "border"}, focus: {width: 1, color: "accent"}, focus_lone: false, lone: true, header: {content: {mod: "harness-pane"}, height: 28, position: "top"}}}`

### Mods (each has `mod.json` with `"place": "none"` so none auto-docks outside this layout)
1. `mods/harness-panel/` — `main.js` (default-exports `View` subclass `HarnessPanel`), `guard.js` (local copy of close-guard helpers; Herdr blocks imports outside a mod's own folder), `preview.svg` (preview art referenced by layout `preview`), and `scripts/` containing the complete Python 3 standard-library backend:
   - `harness.py` (orchestration CLI and core logic; subcommands `bind`, `spawn`, `status`, `get`, `send`, `contacts`, `talk`, `read`, `wait`, `interrupt`, `retire`, `balance`, `policy`, `rename`, `retry-first`, `approver`, `riwayat-export`)
   - `approver.py` (background Antigravity permission helper for `hc`/`harness` conversation-scoped prefixes)
   - `usage_stats.py` (reads OpenCode and Antigravity local databases and returns token/cost/duration JSON)
   - `riwayat_exporter.py` (writes the combined Riwayat + Penggunaan Markdown tables to an Obsidian-compatible `.md` file every 15 min when enabled, using **cumulative non-deleting upsert** rather than snapshot overwrite)
   - `props` role: none. State kept on `this` in `init`/`handlers`; `localStorage` keys used: `harness.activeMenu`. Three `ScrollHandle.new()` instances (`this.scrollUtama`, `this.scrollRiwayat`, `this.scrollUsage`) created in `init`. Background timers (`cx.timer.every`) created only when `!checking()`. `nextCommand()` loop runs inside `cx.spawn` and dispatches `"balance"`, `"add"`, `"close-focused-pane"`, `"close-focused-tab"`, `"rename-coord"`. `close()` releases `this.input` and `this.renameInput` (`InputState`).
2. `mods/harness-pane/` — `main.js` (`HarnessPaneHeader` view, hover state and inline rename `Input` state, no `props` except layout-supplied `props().pane` and `props().terminal`), `guard.js`, `mod.json`. Reuses SVG icons from `mods/pane/{split-right,split-down,zoom,unzoom,close}.svg` and spinner `mods/workspace-chrome/spinner.svg` (all shipped with Herdr).
3. `mods/harness-tabs/` — `main.js` (`HarnessTabs` view with `ScrollHandle`, swipe/wheel tab switching, drag-reorder `tab.move`, double-click `tab.rename`, `new-menu` overlay for `+`, guarded tab `×`), `guard.js`, `mod.json`. Uses `mods/pane/close.svg`, `mods/workspace-chrome/spinner.svg`, and on Windows `mods/tabs/win-min.svg`, `win-restore.svg`, `win-max.svg`, `win-close.svg` (shipped icons). Calls `openOverlay({mod: "new-menu", kind: "popup", width: 250, height: 512})` (shipped `new-menu`).

### `herdr` module functions and commands used
- Functions imported from `"herdr"`: `spaces`, `panes`, `agents`, `terminals`, `theme`, `run`, `notify`, `exec`, `checking`, `window` (`platform`, `visible`), `layoutOptions`, `appHome`, `home`, `nextCommand`, and in `harness-pane`/`harness-tabs` also `props`, `layout` (`harness-tabs` also `openOverlay`, `settings`).
- App commands via `run(...)` / `herdr-app do` (from Python): `space.select`, `tab.select`, `tab.new`, `tab.move`, `tab.rename`, `tab.close`, `pane.focus`, `pane.zoom`, `pane.split`, `pane.close`, `pane.rename`, `layout.toggle` (via keys), and layout switching via `layout.switch {name: "Mas_Wawan_Harness"}`. `layout.toggle {id: "sidebar"}` etc. are standard Herdr keys.
- External programs run by scripts (`harness.py` and `approver.py` via Python `subprocess`):
  - `hc` (`run`, `ls`, `get`, `label`, `send`, `wait`, `read`, `keys`, `kill`, `rm`, `interrupt`, `connect` JSON-RPC `doc.get`/`doc.set`)
  - `herdr-app` (`ls`, `do <command>` for `tab.*`, `pane.*` — all with explicit required arguments so no dialog is opened)
  - `python3` (invoked by the mod via `exec("python3", [...])` to run `harness.py` and `usage_stats.py`)
  - File explorer opener on row/button click via `exec`: `xdg-open <dir>` on Linux, `open <dir>` on macOS, `explorer.exe <dir>` on Windows.
  - Agent CLIs spawned as workers (interactive only): same CLI argv detected from Coordinator (e.g. `opencode`, `agy`, `claude`, `copilot`, `pi`, `codex --no-daemon`), launched in `sh -c` by `hc` templates. Workers use their own model network APIs; `harness.py`/`approver.py` themselves make no external HTTP requests.

### Art
- `mods/harness-panel/preview.svg`: simple schematic SVG used for Herdr Settings layout preview.
- `preview.png`: real screenshot of the layout running.

## Watch out

**Network, `exec`, external file access, and background daemons (read before installing):**
- This is a powerful orchestration harness, not a passive display widget. Mods and Python scripts run local commands with your user privileges and mutate Herdr spaces, tabs, panes, and terminal labels. Before adding it to someone else's setup, tell them:
  1. It runs `python3` scripts, `hc`, and `herdr-app` commands via `exec` and `subprocess`, and opens folders in the OS file explorer when folder links are clicked (`xdg-open`/`open`/`explorer.exe`).
  2. For `Penggunaan`, `usage_stats.py` **reads outside the mod folder**: OpenCode's SQLite database `~/.local/share/opencode/opencode.db` and Antigravity's databases `~/.gemini/antigravity-cli/conversation_summaries.db` and `~/.gemini/antigravity-cli/conversations/*.db` — **read-only** (`file:...?mode=ro`), and nothing is uploaded by these scripts.
  3. It **writes runtime files outside the mod folder**: state, locks, heartbeat files, launch records, and `approvals.log` under `~/.config/herdr-app/harness/`; temporary `hw-*.md` launch templates under `~/.config/herdr-core/templates/` (deleted once older than 1 hour); and, if absent, a non-destructive symlink `~/.local/bin/harness` pointing to `mods/harness-panel/scripts/harness.py` (never overwrites a non-symlink file or a symlink not pointing to a `harness.py`).
  4. It starts a background `hc` daemon **`harness-approver`** (`--no-parent --keep`, label `harness.approver=1`) automatically on `bind` and `spawn` (unless `HARNESS_NO_APPROVER=1` is set). On Antigravity (`agy`) permission modals (`Approve Bash:`), `approver.py` auto-selects the **conversation-scoped** allow option (option 2, `start with 'hc'` and `'harness'` on workers; `harness` only on coordinators), after verifying cursor position by re-reading the screen. It never picks the persist-to-`settings.json` option, skips `hc send` to other workspaces on workers, and appends every action to `~/.config/herdr-app/harness/approvals.log`. Stop it anytime with `harness approver stop` (and `hc label` / label kill prevents auto-restart until next `bind`/`spawn`).
  5. The 15-minute Obsidian/Markdown export daemon **`harness-riwayat-export`** (`harness.riwayat_export=1`) is **opt-in** — it does NOT start automatically from the layout. It runs only after `harness riwayat-export start` and writes `Riwayat_Kerja_Mas_Wawan.md` every 15 minutes to the path in `~/.config/herdr-app/harness/export-target.txt` (default `~/Riwayat_Kerja_Mas_Wawan.md`). Stop it with `harness riwayat-export stop`. Since the cumulative-update change, each write is an **upsert merge** keyed by `<!--rk <oc:sessionId|agy:convId> START_MS-->` in cell 1: new sessions are inserted chronologically, existing rows are updated, previously stored history rows absent from current DB scans are **retained**, and text outside `<!-- HARNESS:<SECTION> -->` … `<!-- HARNESS:<SECTION> END -->` marker pairs (7 pairs: `INTRO`, `STATUS`, `LIVE`, `HISTORY`, `LEGEND`, `USAGE`, `FOOTER`) is preserved byte-for-byte. Legacy files without markers are migrated once (existing foreign `H2` sections moved to a `Catatan Manual` area outside all markers). Reads of SQLite DBs remain read-only (`mode=ro`), and file replacement is atomic (`tmp` + `os.replace`). CLI `--once --target <path>` prints one JSON object (including `history_entries`, `history_earliest`, `history_oc`, `history_agy`).

**Gotchas a fresh build can easily trip on:**
- **Mod import boundary:** Herdr's module sandbox rejects imports outside the mod's own folder (`../harness-pane/guard.js` fails `herdr-app check` with `module ... resolves outside the application directory`). Each mod that needs `guard.js` carries its own identical copy (`mods/harness-panel/guard.js`, `mods/harness-pane/guard.js`, `mods/harness-tabs/guard.js`), imported as `"./guard.js"`.
- **Backend script location:** keep the four Python scripts together in `mods/harness-panel/scripts/`. `harness-panel/main.js` resolves them via `appHome() + "/mods/harness-panel/scripts/..."` and `harness.py` resolves `approver.py` / `riwayat_exporter.py` relative to `Path(__file__).resolve().parent`. If you rename the `harness-panel` mod folder during installation, update `this.script` and `this.usageScript` in `mods/harness-panel/main.js` accordingly (and the CLI symlink). Python bytecode cache (`__pycache__`) is suppressed via `sys.dont_write_bytecode = True` in the importing scripts so Python does not write into the hot-reloaded mod folder.
- **Layout name and `keys.json` section must match:** `keys.json` uses `"layout:Mas_Wawan_Harness"`. If the layout file is renamed during install to avoid a name clash, rename that key section too. Merge `keys.json` into the person's existing keys — never overwrite their existing bindings.
- **Tab `root` tree format is NOT a free flexbox tree:** in Herdr's core `herdr-app` document (`doc.get`/`doc.set`), every `row`/`column` node needs an `id` (or Herdr flattens/ignores it) and should have exactly 2 children (`pane.split` always creates 2-child splits; a container with 1 child renders that child at half size in our tests). Always preserve each leaf's existing block `id` (`content: {terminal: "..."}`) so pane identity is kept. Use optimistic version retries on `doc.set`.
- **Closing the last pane closes the tab:** Herdr closes a tab when its last pane closes. Always keep at least one placeholder shell pane before closing a worker that would leave `Workers` with 0 panes, and never call `pane.close` on the last pane of `Workers`.
- **`parent` and sidebar grouping:** in Herdr's sidebar, any terminal with `parent` set is nested as a "helper" under its parent. That is why workers MUST be spawned with `--no-parent` (and why worker sub-agents use normal `hc run` without `--no-parent`).
- **CLI-specific quirks handled by the code:** OpenCode V2 rejects positional prompts (`opencode "<task>"` treats prompt as a directory and exits 1 — `hc` templates and `hc send` avoid this). Antigravity (`agy`) shows folder trust and `Approve Bash` modals that cause `hc` template `first_message` to fail with `sent: false`; auto-trust (inside project dir) and `approver.py` handle them, and `harness retry-first` recovers manually approved modals. Always check `harness spawn` JSON `first_message_ok` and `warning` fields.
- **No automatic worker killing by coordinators:** workers are only closed when the user clicks `Close` / `×` or explicitly tells the coordinator to close them (policy enforced in `COORD_BRIEFING` and `retire` guards). `WORKER_RULES` and `COORD_BRIEFING` text and the UI labels are in **Indonesian** by design; translate `STATUS_META`, strings in `main.js`, and the prompt constants in `scripts/harness.py` if you want an English UI/prompt experience.

**Limits and setup assumptions:**
- Maximum **13** live workers per `Workers` tab (enforced in `spawn`, not by Herdr). Coordinator count is bounded only by number of spaces.
- `Penggunaan` aggregates **OpenCode and Antigravity** local logs only. **Claude Code usage is not included** (Claude Code stores usage in `~/.claude/projects/**/*.jsonl`, which is not read here). Cost `$` mixes native OpenCode `cost` (`$0.00` on OpenCode Go subscriptions) and reference API-equivalent estimates for Antigravity (`$2.00` input / `$0.10` cache read / `$10.00` output per 1M tokens — labeled `est` / `estimasi`, not actual subscription charges). Active time excludes user idle gaps and sums model turn durations (per-message `completed - created` in OpenCode; step `meta.6 - meta.1` timestamps on `step_type=15` in Antigravity).
- Coordinator close protection applies to UI buttons and `keys.json` bindings in `Mas_Wawan_Harness` plus `harness retire`; a script calling `herdr-app do pane.close` directly bypasses UI guards (briefing forbids coordinators from doing so themselves).
- Designed and tested on **Linux** (Python 3 standard library, `bash`, `hc` with `--no-parent` and `hc connect`, KDE `dolphin` via `xdg-open`). macOS and Windows file-open fallbacks (`open`, `explorer.exe`) are wired in but untested; Windows without POSIX `sh`/`bash`/`python3` is not supported. Requires a running Herdr app (`herdr-app ls`/`do`) for adoption, pane renaming, and `app_do`, and Herdr `core` versions supporting `doc.get`/`doc.set` and `--no-parent` (tested with herdr-core `0.1.23` and Herdr app current December 2026 build).

## Done when

1. `herdr-app check` exits 0 for all three mods: `herdr-app check ~/.config/herdr-app/mods/harness-panel`, `.../mods/harness-pane`, and `.../mods/harness-tabs`.
2. Running `herdr-app do layout.switch '{"name":"Mas_Wawan_Harness"}'` makes `herdr-app status` report `"layout": "Mas_Wawan_Harness"` and `"errors": []`.
3. Open a new local space and start one interactive agent CLI (e.g. `opencode` or `claude`) in it while `Mas_Wawan_Harness` is shown. Within ~4–6 s, `hc get <terminal>` shows `labels["harness.role"] == "coordinator"`, a  (default before any custom rename), and `harness.workersTab`; `herdr-app ls` shows a tab named `Coordinator` (position 1) and a tab named `Workers` (position 2) in that space. Opening a second space with a different agent CLI gives it a distinct alias (`mas_wawan-2` etc.).
4. Clicking the three menubar buttons switches only the sidebar content: `Utama` shows the Coordinator card and `WORKERS RUANG INI`, `Riwayat` shows the 6-color legend and workspace cards with `Buka folder ↗`, and `Penggunaan` shows `TOTAL SELURUH PROYEK` with `Token total`, `Biaya total ($)`, and `Waktu total` (`... hari ... jam ... menit`).
5. Running `python3 ~/.config/herdr-app/mods/harness-panel/scripts/harness.py spawn --space <spaceId> --task "Buat file /tmp/harness-test-1.txt berisi OK1 lalu lapor ke koordinator"` (and a second spawn for another file) creates two live workers with `parent: null` in `hc get <addr>` (so they are not sub-agents), gives them two separate panes inside the `Workers` tab with equal area in a side-by-side balanced grid (and removes the initial placeholder shell), and both write their files and deliver `<hc from="...">STATUS: selesai ...` reports back to the Coordinator.
6. With workers still open, clicking `×` on the Coordinator pane header, clicking `×` on the `Coordinator` tab, or pressing `ctrl-shift-x` while the Coordinator pane is focused does NOT close the pane/tab and raises a warning toast; clicking `Close` on each worker card removes those workers and leaves the `Workers` tab alive (with placeholder shell when count reaches 0), after which the Coordinator pane can be closed normally.
7. Communication checks from inside a Coordinator's shell (with `HC_TERMINAL_ID` set): `harness talk <another-coordinator-alias> "<test>"` returns `{"ok": true, ...}` and delivers text to that coordinator; from a worker's shell, `harness talk <worker-in-other-space> "..."` exits non-zero with `"denied": true`, while `harness talk <peer-worker-same-space> "..."` succeeds.

8. With the coordinator idle, click **Rename** on its sidebar card, type `bos_uji`, and press Enter (or run `harness rename <coordAddr> bos_uji`): `labels["harness.alias"]` becomes `bos_uji` and the pane header, sidebar, and `harness contacts` show `bos_uji`. Running `harness rename <coordAddr> nama_lain` while the coordinator is `working` (without `--force`) is rejected without changing the alias. After an idle period, auto-bind / automatic alias checks do not overwrite `bos_uji` back to `mas_wawan` (and do not hand `bos_uji` to another coordinator). Renaming a worker to `analisis` sets `harness.name=analisis` and pane title `analisis · W<slot>`, which survives a later `harness send`. `harness rename <addr> --reset` restores the default.
9. With `harness-riwayat-export` started and a legacy or empty target file, run `harness riwayat-export once` twice: both runs keep all session IDs from the first run (key set after is a superset of before, never smaller, zero duplicates), and a manual note appended outside all `HARNESS:` markers survives subsequent automatic daemon writes.
10. **(Optional Telegram Path A check — token entry is done by a human only.)** With the user's consent, `integrations/telegram-private/install.sh` installs `bridge.py`, the `%h` systemd unit, and the `herdr-tg-private` symlink without touching an existing `config.json`. After a human runs `herdr-tg-private setup` in their own interactive terminal (never with a token typed or piped by an AI agent) and presses Start in a private chat with the bot, `herdr-tg-private status` exits 0 and reports `permission 0600` for `config.json`, `systemctl is-enabled: enabled`, and `systemctl is-active: active`, and `~/.config/herdr-tg-private` has mode `700` while `config.json` and `state.json` have mode `600`. An agent may verify `install.sh` beforehand using a temporary fake `HOME` and a stubbed `systemctl`, never the user's real `$HOME` service.
11. **(Optional Obsidian vault export check — only after the user confirms the exact target path outside the working directory.)** Read-only pre-check resolves `target_file` from `~/.config/herdr-app/harness/export-target.txt` (one absolute path line, or `~/Riwayat_Kerja_Mas_Wawan.md` when missing/empty) and the user confirms that path is the intended vault file. Only then, `harness riwayat-export once` writes it without deleting retained rows (`history_entries` is at least 1 when local OpenCode/Antigravity databases contain sessions), all 7 `HARNESS` marker pairs (`INTRO`, `STATUS`, `LIVE`, `HISTORY`, `LEGEND`, `USAGE`, `FOOTER`) appear exactly once, and a manual note placed outside the markers survives both `harness riwayat-export once` and subsequent scheduled writes. Agents can verify the same upsert/marker invariants on a `/tmp` target without touching the user's vault or daemon.

## Optional integrations: Telegram and Obsidian vault setup

This section is additive. It does not replace or relax checks 1–9 above, and none of its daemons start automatically from the layout.

### Rules for an installing AI agent (read before running anything here)

- **A human enters bot tokens; an agent never does.** Never ask a user to paste a Telegram bot token into chat, never write a token into `~/.config/herdr-tg-private/config.json` yourself, never pipe a token into `herdr-tg-private setup` or `run`, and never invent a fake production token. Never `cat`, read, or copy `~/.config/herdr-tg-private/config.json` (not even to "inspect" it); `herdr-tg-private status` and `stat` already report permissions without revealing the token.
- **Do not disturb daemons or services the user already has running.** Do not run `herdr-tg-private stop`, `restart`, or `setup` on a configured production bot, and do not run `harness riwayat-export start`, `stop`, or `once` against the user's real vault file, unless the user has explicitly asked for that action right now.
- **Writes outside the working directory need consent.** `install.sh` writes to `$HOME/.local/share/...`, `$HOME/.local/bin/...`, and `$HOME/.config/systemd/user/...`. Obsidian setup writes `export-target.txt` under `~/.config/herdr-app/harness/` and writes the note inside the user's vault. Ask the user first and state the exact paths you will write.
- **One bot token, one poller.** Never run `herdr-tg-private` and the official `permgps.telegram-agents` daemon (or any second poller) on the same bot token. Use separate bots for Path A and Path B.
- For full background and diagrams, read [`docs/TELEGRAM-INTEGRATION.md`](./docs/TELEGRAM-INTEGRATION.md), [`docs/PANDUAN-TELEGRAM.md`](./docs/PANDUAN-TELEGRAM.md), [`docs/OBSIDIAN-RIWAYAT.md`](./docs/OBSIDIAN-RIWAYAT.md), and [`docs/PANDUAN-RIWAYAT-OBSIDIAN.md`](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md).

### A. Reproducible, no-side-effect checks on the cloned repo

Run these from the cloned repository root. They touch only temporary directories and do not modify real user configs, services, or vault files:

```bash
set -euo pipefail

# 1. Syntax checks (no bytecode written into the repo)
bash -n integrations/telegram-private/install.sh
PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import ast
from pathlib import Path
for p in sorted(Path("integrations").rglob("*.py")):
    ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
print("Python AST parse OK for all files under integrations/")
PY

# 2. Unit + isolated E2E tests against the repo copies of bridge.py and tg_alias_sync.py
(cd integrations/telegram-private && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests)
(cd integrations/telegram-alias && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests)
```

`install.sh` can also be tested end-to-end against a fake `HOME` and a stub `systemctl` (this proves idempotence and that `config.json` is not overwritten):

```bash
set -euo pipefail
FAKE="$(mktemp -d /tmp/harness-tg-install-test-XXXXXX)"
trap 'rm -rf "$FAKE"' EXIT
mkdir -p "$FAKE/home/.config/herdr-tg-private" "$FAKE/bin"

cat > "$FAKE/bin/systemctl" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_SYSTEMCTL_LOG"
if [[ "$*" == *"is-active"* ]]; then printf 'inactive\n'; fi
exit 0
SH
chmod +x "$FAKE/bin/systemctl"

printf '{"sentinel": true}\n' > "$FAKE/home/.config/herdr-tg-private/config.json"
BEFORE_SUM="$(sha256sum "$FAKE/home/.config/herdr-tg-private/config.json")"

# Note: export FAKE_SYSTEMCTL_LOG before running install.sh
export FAKE_SYSTEMCTL_LOG="$FAKE/systemctl.log"
for run in 1 2; do
  HOME="$FAKE/home" PATH="$FAKE/bin:$PATH" bash integrations/telegram-private/install.sh
done

[[ "$BEFORE_SUM" == "$(sha256sum "$FAKE/home/.config/herdr-tg-private/config.json")" ]]
[[ -x "$FAKE/home/.local/share/herdr-tg-private/bridge.py" ]]
[[ "$(readlink -f "$FAKE/home/.local/bin/herdr-tg-private")" == "$FAKE/home/.local/share/herdr-tg-private/bridge.py" ]]
grep -q '%h/.local/share/herdr-tg-private/bridge.py' "$FAKE/home/.config/systemd/user/herdr-tg-private.service"
! grep -q ' stop ' "$FAKE/systemctl.log"
! grep -q ' restart ' "$FAKE/systemctl.log"
echo "install.sh fake-HOME check OK: config.json untouched, unit and symlink correct, no stop/restart issued"
```

### B. Optional Telegram Path A installation and human token setup

1. Tell the user what `install.sh` writes, get consent, then run it from `integrations/telegram-private`:

   ```bash
   cd integrations/telegram-private
   ./install.sh
   ```

2. **Hand over to the human user in a visible interactive terminal.** Instruct them verbatim (do not run `setup` yourself on their behalf):
   - Open a normal terminal on the computer and run `herdr-tg-private setup` (if `herdr-tg-private` is not on `PATH` yet, use `$HOME/.local/bin/herdr-tg-private setup`).
   - Paste the bot token from `@BotFather` at the hidden prompt `Bot token dari @BotFather (huruf tidak terlihat): ` and press Enter. Input is hidden via `getpass` and never echoed.
   - Check the printed `@username` and numeric bot ID and press Enter at `Lanjut pairing bot ini? [Y/n] (Enter = ya): ` to confirm (or type `n` if it is the wrong bot).
   - Open the printed `https://t.me/<bot_username>` link in Telegram (phone or desktop) and press **Start** in the private chat within 10 minutes.
   - Confirm that exactly one welcome message with agent alias buttons arrives in Telegram, and that the terminal prints `Service herdr-tg-private berjalan di background. Selesai!`.

3. **Post-setup read-only verification an agent may run** (never print `config.json`):

   ```bash
   herdr-tg-private status
   stat -c '%a %n' "$HOME/.config/herdr-tg-private" \
     "$HOME/.config/herdr-tg-private/config.json" \
     "$HOME/.local/state/herdr-tg-private/state.json"
   systemctl --user is-enabled herdr-tg-private.service
   systemctl --user is-active herdr-tg-private.service
   journalctl --user -u herdr-tg-private.service -n 20 --no-pager
   ```

   Expected results:
   - `herdr-tg-private status` exits `0` and prints `config.json: ADA (... permission 0600)`, `token: <tersimpan>` (literal placeholder, never the token), `systemctl is-enabled: enabled`, `systemctl is-active:  active`, and `state.json: ada (permission 0600, tanpa token)`.
   - `stat` modes are `700` for the `~/.config/herdr-tg-private` directory and `600` for `config.json` and `state.json`.
   - The unit file in `~/.config/systemd/user/herdr-tg-private.service` uses `%h/.local/share/herdr-tg-private/bridge.py` for `ExecStart` (portable home) and keeps `ConditionPathExists=%h/.config/herdr-tg-private/config.json`.
   - If `status` shows `ActiveState` failing with exit status `78` and logs show HTTP 401/404, the token was revoked or is invalid: ask the human to rotate via `@BotFather` `/revoke` (or `/token`) and re-run `herdr-tg-private setup` themselves. Systemd deliberately does not restart-loop exit status 78 (`RestartPreventExitStatus=78`).

For **Path B** (`permgps.telegram-agents` on Herdr TUI plus optional `harness-tg-alias`), follow [`docs/PANDUAN-TELEGRAM.md`](./docs/PANDUAN-TELEGRAM.md). Agents must not run `harness-tg-alias bind`, `--once`, `start`, or `--rollback` against a user's live TUI tabs without an explicit instruction naming the source terminal and target `tab_id`/`pane_id`.

### C. Optional Obsidian cumulative export verification

Pre-check the resolved target path **read-only** before writing anything:

```bash
python3 - <<'PY'
from pathlib import Path
cfg = Path.home() / ".config/herdr-app/harness/export-target.txt"
raw = cfg.read_text(encoding="utf-8").strip() if cfg.exists() else ""
target = Path(raw).expanduser() if raw else Path.home() / "Riwayat_Kerja_Mas_Wawan.md"
print("export-target.txt exists:", cfg.exists())
print("resolved target path:", target)
print("parent directory exists:", target.parent.is_dir(), target.parent)
PY
```

Now branch on what the user wants.

**Path C1: safe sandbox verification without touching the user's vault or live daemon (recommended default for agents).** Run the self-cleaning block below. It writes only a temporary file under `/tmp`, exercises two consecutive writes (initial canonical build and cumulative upsert), checks all 7 marker pairs, checks `history_entries` and key uniqueness/superset, and verifies that a manual note outside all markers survives unchanged: Note: `riwayat_exporter.py --once` also refreshes the exporter heartbeat file (`~/.config/herdr-app/harness/.riwayat-export-heartbeat`), which a live daemon rewrites on every cycle anyway; the sandbox run does not change `export-target.txt`, vault notes, or daemon state.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import json, os, re, subprocess, sys
from pathlib import Path

herdr_home = Path(os.environ.get("HERDR_APP_HOME", str(Path.home() / ".config/herdr-app")))
script = herdr_home / "mods/harness-panel/scripts/riwayat_exporter.py"
if not script.is_file():
    script = Path.cwd() / "mods/harness-panel/scripts/riwayat_exporter.py"
assert script.is_file(), f"riwayat_exporter.py not found at {script}"

target = Path(f"/tmp/riwayat-recipe-test-{os.getpid()}.md")
names = ["INTRO", "STATUS", "LIVE", "HISTORY", "LEGEND", "USAGE", "FOOTER"]

def run_once():
    res = subprocess.run(
        [sys.executable, "-B", str(script), "--once", "--target", str(target)],
        capture_output=True, text=True, check=True,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    return json.loads(res.stdout.strip())

def key_set(text):
    keys = re.findall(r"<!--rk (\S+) \d+-->", text)
    assert len(keys) == len(set(keys)), f"duplicate <!--rk keys found: {len(keys) - len(set(keys))}"
    return set(keys)

try:
    d1 = run_once()
    assert d1["ok"] is True, d1
    has_oc = (Path.home() / ".local/share/opencode/opencode.db").is_file()
    has_agy = (Path.home() / ".gemini/antigravity-cli/conversations").is_dir()
    if has_oc or has_agy:
        assert d1["history_entries"] >= 1, f"expected >=1 history entries from local DBs, got {d1}"
    text1 = target.read_text(encoding="utf-8")
    for name in names:
        assert text1.count(f"<!-- HARNESS:{name}:BEGIN -->") == 1, f"missing/dup BEGIN {name}"
        assert text1.count(f"<!-- HARNESS:{name}:END -->") == 1, f"missing/dup END {name}"
    keys1 = key_set(text1)

    sentinel = "\n\n## Catatan Manual Uji Resep\n\nTetap utuh setelah export kedua.\n"
    target.write_text(text1 + sentinel, encoding="utf-8")

    d2 = run_once()
    assert d2["ok"] is True, d2
    assert d2["history_entries"] >= d1["history_entries"], (d1, d2)
    text2 = target.read_text(encoding="utf-8")
    assert sentinel.strip() in text2, "manual note outside HARNESS markers was not preserved"
    keys2 = key_set(text2)
    assert keys1.issubset(keys2), f"keys lost on second write: {sorted(keys1 - keys2)[:5]}"
    print(json.dumps({
        "sandbox_check": "OK",
        "target": str(target),
        "history_entries_first": d1["history_entries"],
        "history_entries_second": d2["history_entries"],
        "tracked_keys": len(keys2),
        "marker_pairs_verified": len(names),
    }))
finally:
    target.unlink(missing_ok=True)
PY
```

**Path C2: writing into the user's actual Obsidian vault — only after explicit user confirmation.** Confirm with the user the exact vault folder and target filename (outside the repository/working directory). Then:

1. Check whether the daemon is already running (`harness riwayat-export status` is read-only). If it is running and belongs to the user's existing setup, tell the user before restarting it.
2. After confirmation, write the single absolute path line to `~/.config/herdr-app/harness/export-target.txt` (as shown in [`README.md`](./README.md) under Optional: Obsidian history export), then `cat` it back to verify there is exactly one line and no typo.
3. Run `harness riwayat-export once` once. Check that `ok` is `true`, `file` matches the confirmed path, and `history_entries >= 1` (assuming the user has at least one OpenCode or Antigravity session in local databases).
4. Verify the 7 marker pairs exist once each in that file, ask the user to add a manual note outside the markers in Obsidian (or append one only with permission), and run `harness riwayat-export start` followed by `harness riwayat-export status` to confirm `"running": true` on subsequent quarter-hour writes.
5. Never delete the user's previous export file on your own initiative when moving targets; leave it in place and let the user remove it.
