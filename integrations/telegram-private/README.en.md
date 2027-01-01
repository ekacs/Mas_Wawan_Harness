# herdr-tg-private: private-chat Telegram bridge (no group needed)

**Language / Bahasa:** **English** · [Bahasa Indonesia](README.md)

A small Python 3 standard-library bridge (`bridge.py`) for controlling AI Harness Coordinators and Workers running in `herdr-app` from a **one-on-one private Telegram chat**. It needs no group and no forum topics. Its inline buttons read `harness.alias` (coordinators) and `harness.name` (workers) live from `herdr-app` through `hc`.

Step-by-step and technical guides (token setup, pressing Start, command examples, rules for `blocked` agents, token rotation, and troubleshooting):

- [`docs/TELEGRAM-INTEGRATION.md`](../../docs/TELEGRAM-INTEGRATION.md): full English guide, architecture across the two Herdr servers, command reference, Mermaid flow diagrams, and Path B comparison.
- [`docs/PANDUAN-TELEGRAM.md`](../../docs/PANDUAN-TELEGRAM.md): Bahasa Indonesia step-by-step guide (read the Jalur A section).

## Quick install

```bash
./install.sh
herdr-tg-private setup   # run by the human user in a visible interactive terminal
```

`install.sh` copies `bridge.py` to `$HOME/.local/share/herdr-tg-private/`, creates the symlink `$HOME/.local/bin/herdr-tg-private`, installs the systemd unit template [`herdr-tg-private.service`](./herdr-tg-private.service) (using `%h` paths, so it is portable across Linux users with systemd) into `$HOME/.config/systemd/user/`, then runs `systemctl --user daemon-reload` and `systemctl --user enable herdr-tg-private.service`.

The script never overwrites your existing `~/.config/herdr-tg-private/config.json` and never stops a service that is already running. The unit uses `ConditionPathExists=%h/.config/herdr-tg-private/config.json`, so the service only starts once `herdr-tg-private setup` has saved the paired token.

Make sure `$HOME/.local/bin` is on your `PATH`.

## CLI commands

Subcommands are `setup`, `run`, `start`, `stop`, `restart`, and `status`. Examples:

```bash
herdr-tg-private status
herdr-tg-private restart
journalctl --user -u herdr-tg-private.service -n 50
```

Core safety rules:

- Poll each bot token from one program at a time. Never run this bridge alongside the official `permgps.telegram-agents` daemon or another poller on the same token (Telegram returns HTTP 409).
- Only private messages from the registered `operator_user_id` and `chat.id` (`chat.type == "private"`) are processed. Group messages and other accounts are ignored.
- The token is stored only in `config.json` (`0600` inside a `0700` directory) entered through `getpass` during `setup`. `state.json` never stores the token.
- Agent screen snippets pass through the secret filter before being sent to Telegram.

## Optional environment variables

In addition to `HERDR_TG_PRIVATE_CONFIG_DIR`, `HERDR_TG_PRIVATE_STATE_DIR`, `HERDR_TG_PRIVATE_HC_BIN`, and the HTTP path settings used in tests, this repository copy supports:

- `HERDR_TG_PRIVATE_APP_DIR`: folder containing the installed `bridge.py` written into the systemd unit during `setup` (default `~/.local/share/herdr-tg-private`).
- `HERDR_TG_PRIVATE_EXPECTED_BOT_ID`: optional pin for the bot's numeric ID at the `setup` confirmation prompt. Unset or `0` (default) uses the neutral confirmation `Lanjut pairing bot ini? [Y/n] (Enter = ya): ` for any bot.

## Running tests

Tests use a mock Telegram Bot API HTTP server on localhost, a fake `hc` binary, and a PTY to verify hidden `getpass` input. The systemd unit under test is a pid-specific transient unit in a temporary configuration directory. Tests also snapshot the production `herdr-tg-private.service` state, MainPID, and `config.json` mtime before and after to prove production files and services are unchanged.

```bash
cd integrations/telegram-private
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```
