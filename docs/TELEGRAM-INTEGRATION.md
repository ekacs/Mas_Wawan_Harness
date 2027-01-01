# Telegram Integration

**Language / Bahasa:** **English** · [Bahasa Indonesia](PANDUAN-TELEGRAM.md)

This repository supports two ways to reach your agents from Telegram. They talk to different Herdr servers, require different Telegram chat types, and cannot poll the same bot token at the same time.

- **Path A: `herdr-tg-private`** (in [`../integrations/telegram-private/`](../integrations/telegram-private/)). A standalone Python bridge for a 1-to-1 private DM with your bot. No group, no forum topics. Inline buttons carry your live AI Harness coordinator and worker names, and taps or replies go straight to `herdr-app` agents through `hc`. This is the path the author runs day to day.
- **Path B: official `permgps.telegram-agents` plugin** ("Telegram Agents" v0.18.1), with the optional [`harness-tg-alias`](../integrations/telegram-alias/) helper. A Herdr TUI plugin that maps one forum topic per Herdr TUI agent inside a Telegram supergroup with Topics enabled. `harness-tg-alias` copies names from `herdr-app` labels into TUI tab labels so topic titles follow your AI Harness renames.

For a step-by-step Indonesian guide, read [`PANDUAN-TELEGRAM.md`](./PANDUAN-TELEGRAM.md).

## Two servers, two control planes

Keep this distinction in mind when picking a path:

| Piece | Server | Socket / transport | Agents it controls | Labels it reads |
|---|---|---|---|---|
| AI Harness layout (`herdr-app` desktop) | `herdr-app` desktop app | `hc` CLI (herdr-core) | Coordinator and Workers running inside `herdr-app` | `harness.role`, `harness.alias`, `harness.name` |
| Herdr TUI (`herdr`) | `herdr` terminal server | `~/.config/herdr/herdr.sock` and `herdr` CLI | Agents running inside Herdr TUI tabs/panes | TUI tab label, `agent.name`, workspace label |

`herdr-tg-private` calls `hc`, so it controls agents on the `herdr-app` desktop server. The official `permgps.telegram-agents` plugin connects to `herdr.sock`, so it controls agents on the Herdr TUI server. Renaming a coordinator or worker in `herdr-app` does not by itself rename a TUI tab; `harness-tg-alias` exists to bridge that gap.

## Choosing between Path A and Path B

| Aspect | Path A: `herdr-tg-private` | Path B: `permgps.telegram-agents` + optional `harness-tg-alias` |
|---|---|---|
| Telegram chat type | Private DM (`chat.type == "private"`) | Supergroup with Topics enabled (forum) |
| Group required | No | Yes; the bot API cannot create groups |
| Bot admin rights | None | Admin with `Manage topics`, `Delete messages`, `Pin messages` |
| Unit of conversation | One agent selected by button, `/use`, or reply | One forum topic per Herdr TUI agent |
| Target server | `herdr-app` desktop (`hc`) | Herdr TUI (`herdr.sock` / `herdr` CLI) |
| Names shown | `harness.alias` (coordinator) and `harness.name` (worker) | `<workspace label> · <agent label>` on topic title |
| Topic/title history | Edits the inline keyboard message in place | `editForumTopic` on the same topic; messages stay intact |
| When to pick | You want DM control of AI Harness agents with zero group setup | You already use a Topics group and TUI tabs, or want per-topic threads |
| Token rule | One poller per bot token | One poller per bot token; never share with Path A at the same time |

## Path A flow

```mermaid
flowchart LR
  U["User in Telegram private DM"] -->|"taps button or sends reply"| TG["Telegram Bot API"]
  TG -->|"getUpdates long poll"| B["herdr-tg-private bridge.py"]
  B -->|"hc send without force, hc keys, hc interrupt, hc read"| HC["hc CLI on herdr-app desktop server"]
  HC --> C["Coordinator agent harness.role"]
  HC --> W["Worker agents harness.name"]
  C -->|"status and screen text"| B
  W -->|"status and screen text"| B
  B -->|"sendMessage notifications and answerCallbackQuery"| TG
  TG -->|"private DM messages and keyboard"| U
```

### How `herdr-tg-private` works

`bridge.py` uses only the Python 3 standard library. It long-polls `getUpdates` on a single bot token and accepts updates only when all three checks pass:

1. `from.id == operator_user_id`
2. `chat.id == chat_id`
3. `chat.type == "private"`

Anything from another user, another chat, or a group is ignored without a reply.

**Buttons and labels.** Button labels come from live `herdr-app` labels: `harness.alias` for a coordinator (falling back to `harness.name` or `koordinator`) and `harness.name` for a worker (falling back to `W<slot>`). Duplicate names get a `-2` suffix. Status icons are `🟢` for idle/done, `⏳` for working, `🔴` for blocked, and `⚪` for anything else. Keyboards use at most 2 buttons per row, keep `callback_data` within Telegram's 64-byte limit, and call `answerCallbackQuery` plus `editMessageText` so the menu updates in place.

**Reply routing and active target.** Plain text goes to `active_target` (chosen with `/use` or by tapping a button). Replying to a specific bot message overrides `active_target`: `state.json` keeps a `messages` map (up to 500 entries) from `message_id` to agent address. Push notifications are also recorded in that map, so you can reply directly to a worker's completion message.

**Plain text vs `blocked` agents.** Plain messages and `/send` run `hc send` without `--force`. If the agent is `blocked` on a permission or confirmation dialog, `hc` refuses or holds plain text instead of typing into the dialog. The bridge tells you to use `/key` (to send keys such as `Enter` or `Escape`) or `/force` when you deliberately want raw text sent. `/key` rejects key names starting with `-` so options cannot be smuggled into `hc keys`.

**Push notifications.** Every ~3 seconds the daemon checks agent status. It takes a silent snapshot at startup so you do not get a burst of old alerts. It then sends a `🔴 ... menunggu jawaban` message (with a ~400-character masked screen excerpt) when an agent enters `blocked`, and a `✅ ... selesai bekerja` message (~600-character excerpt) on `working -> idle/done` transitions.

**Secret masking.** Before any terminal text is sent to Telegram, the bridge strips ANSI escape codes and box-drawing characters and masks bot tokens, OpenAI-style `sk-` keys, GitHub tokens, AWS `AKIA` access keys, `Bearer` headers, PEM private-key blocks, and `API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` assignments. Masking reduces accidental leakage from screen scrapes; still avoid opening secret files in agent panes.

### Storage, permissions, and process safety

- `~/.config/herdr-tg-private/` is created with mode `0700`. `config.json` is written atomically with mode `0600` and holds the bot token, `bot_id`, `bot_username`, `operator_user_id`, and `chat_id`.
- `state.json` in `~/.local/state/herdr-tg-private/` has mode `0600` and never contains the token. It stores `offset`, `active_target`, and the reply map.
- A `fcntl.flock` singleton on `bridge.lock` prevents two local bridge processes from polling at once. A second instance exits with code `75` (`EX_TEMPFAIL`); a missing `config.json` exits with `78` (`EX_CONFIG`).
- The systemd user unit [`herdr-tg-private.service`](../integrations/telegram-private/herdr-tg-private.service) uses `ConditionPathExists=%h/.config/herdr-tg-private/config.json`, `Restart=on-failure`, `RestartSec=3`, `RestartPreventExitStatus=78`, `Environment=PYTHONUNBUFFERED=1`, and `NoNewPrivileges=true`. Because of `RestartPreventExitStatus=78`, systemd does not restart-loop when the token is revoked (HTTP 401) or not found (HTTP 404) or when config is missing.
- Telegram API errors are handled explicitly: HTTP 409 backs off 5 seconds, HTTP 429 honors `retry_after`, and network failures back off 1, 2, 4, … up to 30 seconds.

### Install from this repo

```bash
git clone https://github.com/ekacs/Mas_Wawan_Harness.git
cd Mas_Wawan_Harness/integrations/telegram-private
./install.sh
```

[`install.sh`](../integrations/telegram-private/install.sh) copies `bridge.py` to `$HOME/.local/share/herdr-tg-private/bridge.py` (executable), links `$HOME/.local/bin/herdr-tg-private` to it, copies the systemd template (which uses `%h`, so your home directory is filled in by systemd) to `$HOME/.config/systemd/user/herdr-tg-private.service`, and runs `systemctl --user daemon-reload` plus `systemctl --user enable herdr-tg-private.service`. It never overwrites an existing `config.json` and never stops or restarts a running service. Because of `ConditionPathExists`, enabling the unit before setup does not start a broken daemon.

Manual install, if you prefer:

```bash
mkdir -p "$HOME/.local/share/herdr-tg-private" "$HOME/.local/bin" "$HOME/.config/systemd/user"
cp bridge.py "$HOME/.local/share/herdr-tg-private/bridge.py"
chmod +x "$HOME/.local/share/herdr-tg-private/bridge.py"
ln -sfn "$HOME/.local/share/herdr-tg-private/bridge.py" "$HOME/.local/bin/herdr-tg-private"
cp herdr-tg-private.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable herdr-tg-private.service
```

Make sure `$HOME/.local/bin` is on your `PATH`.

### Interactive setup (`herdr-tg-private setup`)

Run this in a visible terminal on your computer, with a phone or browser handy for Telegram:

1. Type `herdr-tg-private setup` and press Enter.
2. When prompted `Bot token dari @BotFather (huruf tidak terlihat): `, paste or type the token from `@BotFather` and press Enter. Input uses `getpass`, so characters are not echoed and nothing lands in shell history. You get up to 3 attempts; each token is verified against Telegram `getMe`.
3. The wizard prints the bot's `@username` and numeric bot ID (`bot_id`) and asks for confirmation:
   - By default in this repo (`EXPECTED_BOT_ID == 0`), it asks `Lanjut pairing bot ini? [Y/n] (Enter = ya): ` and accepts Enter, `y`, `ya`, or `yes`.
   - If you set `HERDR_TG_PRIVATE_EXPECTED_BOT_ID` to a positive integer, a matching ID shows `(sesuai!)` with `[Y/n]` (Enter counts as yes), while a different ID shows a mismatch warning with `Lanjut? [y/N]: ` (only explicit `y`/`ya`/`yes` continues).
4. The wizard prints a clickable link `https://t.me/<bot_username>` and starts polling for a private message from you for up to 10 minutes. Open that link in Telegram and press **Start** (sending `/start` or any private message also works). The wizard ignores group messages and bot senders, and prefers `/start` if several private messages arrive in one poll. It first drains older pending updates so stale messages cannot pair someone else.
5. Once paired, it writes `config.json` (`0600` in `0700`), writes a fresh `state.json` (`0600`, no token, offset past pairing updates), and sends one welcome message with the current alias keyboard.
6. It stops polling and closes `bridge.lock` before starting `herdr-tg-private.service` via `systemctl --user` (writing/refreshing the unit first). It then exits cleanly with code `0`. Re-running `setup` while the service is running first stops the service so it can take the lock, and pairing re-captures `operator_user_id` and `chat_id` from your new `/start`.

Note the three different numbers people mix up: your personal `user_id`, the bot's numeric `bot_id`, and `chat_id` (for a private DM with you, `chat_id` equals your `user_id`). The bot token looks like `123456789:<kode-dari-BotFather>`; you never type the token into Telegram chat.

### Managing the service

All of these are valid subcommands of `herdr-tg-private`:

```bash
herdr-tg-private status
herdr-tg-private start
herdr-tg-private stop
herdr-tg-private restart
herdr-tg-private run     # foreground process, used by systemd
```

Equivalent systemd and journal commands:

```bash
systemctl --user status herdr-tg-private.service
journalctl --user -u herdr-tg-private.service -n 50 --no-pager
```

`PYTHONUNBUFFERED=1` is already set in the unit, so Python `print` output reaches the journal immediately.

Environment overrides supported by `bridge.py` (all optional):

| Variable | Default | Purpose |
|---|---|---|
| `HERDR_TG_PRIVATE_CONFIG_DIR` | `~/.config/herdr-tg-private` | Where `config.json` lives |
| `HERDR_TG_PRIVATE_STATE_DIR` | `~/.local/state/herdr-tg-private` | Where `state.json` and `bridge.lock` live |
| `HERDR_TG_PRIVATE_APP_DIR` | `~/.local/share/herdr-tg-private` | Install directory used when generating the unit |
| `HERDR_TG_PRIVATE_EXPECTED_BOT_ID` | `0` (no pin) | Pin numeric bot ID during `setup` confirmation |
| `HERDR_TG_PRIVATE_HC_BIN` | `hc` | Path to `hc` binary |

The remaining overrides (`HERDR_TG_PRIVATE_API_BASE`, `HERDR_TG_PRIVATE_SYSTEMD_USER_DIR`, `HERDR_TG_PRIVATE_SYSTEMCTL_BIN`, `HERDR_TG_PRIVATE_SKIP_SYSTEMCTL`, `HERDR_TG_PRIVATE_POLL_TIMEOUT`, `HERDR_TG_PRIVATE_STATUS_INTERVAL`) mainly exist for the test suite.

### Token security and rotation

- Keep the token in `config.json` (`0600` inside `0700`). Never paste it into Telegram groups, commit it, or pass it as a command-line argument (command lines show up in `ps` and shell history).
- To rotate a leaked or old token:
  1. In Telegram, open `@BotFather` and send `/revoke`, then pick the bot. BotFather issues a new token and invalidates the old one. If the bridge was running on the old token, Telegram returns HTTP 401 and the bridge exits with `78`; systemd does not restart-loop it.
  2. Run `herdr-tg-private setup` again in a visible terminal. If the old daemon still holds `bridge.lock`, `setup` stops the systemd unit to claim the lock.
  3. Enter the new token via `getpass`, confirm the bot identity, and open `https://t.me/<bot_username>` to press **Start** again. Setup pairs `operator_user_id`/`chat_id` from that new message and writes a fresh `state.json` (so old reply-routing mappings reset; use `/menu` or `/use` afterward).
  4. `setup` releases the lock and starts `herdr-tg-private.service` itself. Verify with `herdr-tg-private status` and `journalctl --user -u herdr-tg-private.service -n 50`.

### One token, one poller

Telegram's `getUpdates` allows only one active poller per bot token. Running `herdr-tg-private` and the `permgps.telegram-agents` daemon (or a second copy of either bridge, or a webhook on that bot) on the same token causes HTTP 409 conflicts, dropped updates, and unpredictable replies.

- Pick one token for Path A and a different bot token for Path B. Creating a second bot via `@BotFather` (`/newbot`) is free and takes a minute.
- To move an existing bot from Path A to Path B, stop Path A first (`herdr-tg-private stop`, or `systemctl --user disable --now herdr-tg-private.service` to keep it off after reboot), then set up the plugin. Reverse those steps to go back.

## Path B: official Telegram Agents plugin and `harness-tg-alias`

```mermaid
flowchart LR
  U["User in Telegram forum group"] -->|"message inside a topic"| TG["Telegram Bot API"]
  TG -->|"topic updates"| P["Official plugin permgps.telegram-agents daemon"]
  P -->|"Herdr TUI socket herdr.sock"| TUI["Herdr TUI server herdr"]
  TUI --> TA["TUI agent in tab 1"]
  TUI --> TB["TUI agent in tab 2"]
  P -->|"editForumTopic on existing topic"| TG
  TG -->|"topic messages and topic icon"| U
  S["harness-tg-alias optional bridge"] -->|"reads labels via hc"| HC["herdr-app desktop labels harness.alias and harness.name"]
  S -->|"renames TUI tab label"| TUI
```

### What the official plugin expects

`permgps.telegram-agents` v0.18.1 runs against the **Herdr TUI** server (`~/.config/herdr/herdr.sock`). Its domain model is "one Telegram forum group" and one topic per Herdr TUI agent (`internal/domain/config.go`). Setup rejects any group without Topics (`!chat.IsForum` -> `"has Topics disabled"` in `internal/adapters/telegram/discovery.go`).

To connect it:

1. Create a dedicated bot with `@BotFather` (use a different bot from Path A).
2. In the Telegram app (phone or desktop), create a group, enable **Topics** in group settings (making it a forum supergroup). Bots cannot create groups through the Bot API.
3. Open the plugin's setup pane in Herdr TUI (or run `herdr-tg setup-pane`) and follow its prompts: `Choose group`, paste the bot token into the hidden prompt, open the bot's `t.me` link, and press **Start**.
4. Add the bot to your forum group as a member first, then promote it to administrator on your own behalf (do not use anonymous admin). Grant `Manage topics`, `Delete messages`, and `Pin messages`. Promote the bot after adding it to the group; an admin promotion that predates adding the bot to that group does not count.
5. Confirm the group in the plugin setup pane. Check health with `harness-tg-alias telegram-status` (or the plugin's status action); a healthy setup reports `telegram=ready` and `daemon_running=True`.

### How topics, titles, and renames behave

- **Titles come from `Agent.Label()`** (`internal/domain/agent.go`): `<workspace label> · <agent.name or TabLabel or agent kind>`. There is no user-configurable title template in the plugin config.
- **Topic updates do not wipe history.** Status changes update the topic icon, and title changes call `editForumTopic` on the existing topic ID (`internal/adapters/telegram/gateway_topics.go`). Messages inside the topic stay where they are.
- **Rename timing:** running `herdr tab rename` in TUI emits `tab_renamed`; the plugin picks it up on its ~0.5 s snapshot cycle plus a 3 s debounce (`internal/app/consts.go`, `internal/app/registry.go`), so topic titles usually update within ~4 seconds. Renames that change `agent.name` directly may wait for the ~15 s periodic snapshot.
- **Bridge plugin latency:** when AI Harness renames a coordinator or worker (`harness rename`, pane `✎`, or sidebar Rename) while idle, `harness.alias` or `harness.name` changes on `herdr-app`. That does not touch Herdr TUI. `harness-tg-alias` watches `herdr-app` labels via `hc` and renames the mapped TUI tab (default `apply_mode: "tab"`), after which the plugin's normal `tab_renamed` path updates the topic title. End-to-end latency is roughly `harness-tg-alias` interval (default 4 s) plus the plugin's ~4 s rename handling.

### Installing and using `harness-tg-alias`

Source is in [`../integrations/telegram-alias/`](../integrations/telegram-alias/). It is Python 3 stdlib only and never creates tabs or panes.

```bash
cd integrations/telegram-alias
mkdir -p "$HOME/.local/share/herdr-tg-alias-sync" "$HOME/.local/bin"
cp tg_alias_sync.py "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
chmod +x "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
ln -sfn "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py" "$HOME/.local/bin/harness-tg-alias"

# Create default config.json and empty mappings.json if absent (never overwrites without --force)
harness-tg-alias init
```

Bind a live AI Harness terminal (`harness.role` must be `coordinator` or `worker`) to an existing Herdr TUI target. Give `--terminal` plus exactly one of `--tab` (`tab_id`), `--agent-name`, or `--pane` (`pane_id`):

```bash
# Plan only (default with no command is also dry-run)
harness-tg-alias --dry-run

# Add a binding to mappings.json (bind validates live labels and existing TUI targets, then saves; it does not apply yet)
harness-tg-alias bind --terminal t3x --tab "GANTI_TAB_ID_TUI" --alias "wawan"
harness-tg-alias bind --id worker-uji --terminal t9k --pane "GANTI_PANE_ID_TUI" --alias "analisis"

# Inspect bindings, computed labels, and current TUI state (read-only)
harness-tg-alias list

# Preview what apply would change (dry-run), then apply once or start the background watcher
harness-tg-alias --dry-run
harness-tg-alias --once
harness-tg-alias start
harness-tg-alias status
```

`bind` itself always writes `mappings.json` (it ignores `--dry-run`). To preview changes without touching TUI labels, run `harness-tg-alias --dry-run` before `--once`. Re-running `bind` for the same `--terminal` (or the same `--id`) updates the existing binding in place instead of adding a duplicate.

Other useful flags and subcommands:

- `--interval SEC` sets the watcher poll interval (default `4.0`, minimum `2.0`). `watch` runs in the foreground; `start` spawns `watch` as a detached background process (logging to `~/.local/state/herdr-tg-alias-sync/watcher.log` with singleton `watcher.lock` and `watcher.pid`); `stop` stops it after verifying `/proc/<pid>/cmdline`.
- `unbind --id <binding_id>` removes a binding from `mappings.json`. It does not itself revert a label already applied; use `--rollback` for that.
- `--rollback` restores labels from the first snapshot in `~/.local/state/herdr-tg-alias-sync/snapshots/latest.json` (snapshots record pre-change names and are not overwritten by later runs). On a real rollback (without `--dry-run`), it stops the watcher first so the watcher does not immediately re-apply the aliases.
- `--plugin-resync` optionally calls the official plugin's resync action after labels change.
- `--herdr-session <name>` targets a non-default Herdr TUI session. `--herdr-bin`, `--hc-bin`, and `--herdr-app-bin` override binary paths (also `HERDR_BIN`, `HC_BIN`, `HERDR_APP_BIN` env vars).

Safety checks in `tg_alias_sync.py`:

- Rejects any source terminal without `harness.role` of `coordinator` or `worker`, and skips ordinary shell panes as sources.
- Verifies the target tab/pane/agent exists in Herdr TUI before applying; never creates tabs or panes.
- One TUI target can be claimed by only one binding. In default `apply_mode: "tab"` with `clear_agent_name: true`, the bridge renames the TUI tab and also clears a custom `agent.name` (`herdr agent rename <pane> --clear`) so the official plugin's `Agent.Label()` uses `TabLabel` rather than an old agent name. A tab containing multiple agents is skipped by default in `tab` mode, and IDs listed in `forbid_tab_ids` are never touched.
- Default config files are `~/.config/herdr-tg-alias-sync/config.json` and `~/.config/herdr-tg-alias-sync/mappings.json`. Example files are provided in [`../integrations/telegram-alias/config.example.json`](../integrations/telegram-alias/config.example.json) and [`../integrations/telegram-alias/mappings.example.json`](../integrations/telegram-alias/mappings.example.json), with every example binding disabled.

## Relationship to AI Harness features

- **Rename when idle:** `harness rename <ref> <name>` updates `harness.alias` (coordinators) or `harness.name` (workers) while the agent is idle. Path A picks this up on its next keyboard render (`/menu`, a button tap, or the status refresh) with no extra configuration. Path B picks it up when `harness-tg-alias` has a binding for that terminal.
- **Guards unchanged:** Telegram `/stop` calls `hc interrupt` (the same as pressing Ctrl+C for that agent), and plain `/force` bypass is explicit. Sending messages through Telegram does not disable AI Harness's coordinator close protection.
