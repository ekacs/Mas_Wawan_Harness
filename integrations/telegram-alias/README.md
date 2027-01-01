# harness-tg-alias: Penyelaras label AI Harness ke Herdr TUI (Jalur B)

**Language / Bahasa:** [English](README.en.md) · **Bahasa Indonesia**

Helper opsional untuk **Jalur B (plugin resmi `permgps.telegram-agents` di Herdr TUI)**. Plugin resmi membuat satu topik forum Telegram per agen di **Herdr TUI** (`herdr.sock`) dengan judul `<label workspace> · <label tab / agen>`. Helper ini membaca nama koordinator/worker dari label `harness.alias` / `harness.name` di **`herdr-app`** (desktop AI Harness) lewat `hc`, lalu menerapkannya ke label tab TUI sehingga judul topik Telegram ikut memakai nama tersebut.

Kalau Anda hanya memakai chat pribadi tanpa grup, pakai [`../telegram-private/`](../telegram-private/) (`herdr-tg-private`) dan abaikan folder ini.

Panduan lengkap (cara membuat grup Forum Topics, izin admin bot, urutan langkah `bind` sampai `--rollback`, dan beda server `herdr-app` vs `herdr` TUI) ada di:

- **[`docs/PANDUAN-TELEGRAM.md`](../../docs/PANDUAN-TELEGRAM.md)** — bagian "Jalur B: Grup Forum + Plugin Resmi + `harness-tg-alias`".
- [`docs/TELEGRAM-INTEGRATION.md`](../../docs/TELEGRAM-INTEGRATION.md) — penjelasan teknis Bahasa Inggris dan diagram alur kedua jalur.

## Isi folder

- [`tg_alias_sync.py`](./tg_alias_sync.py) — skrip Python 3 stdlib (`harness-tg-alias`), path memakai `Path.home()` sehingga bisa dipakai user mana pun.
- [`config.example.json`](./config.example.json) — contoh isi `config.json` (persis `DEFAULT_CONFIG`).
- [`mappings.example.json`](./mappings.example.json) — contoh isi `mappings.json` dengan format skema `source`/`target` yang benar dan `enabled: false` pada contoh binding.
- `tests/test_alias_sync.py` — 21 unit test terisolasi dengan binary `herdr`, `hc`, dan `herdr-app` palsu di folder sementara (aman dijalankan kapan pun, tidak menyentuh sesi TUI atau agen live Anda).
- `tests/verify_live_isolated.py` — skrip verifikasi E2E opsional. **Jangan dijalankan sembarangan**: skrip ini membuat sesi Herdr TUI uji terpisah (`tg-alias-e2e-<pid>`), menyalakan agen CLI `opencode` sungguhan di dalamnya, lalu membersihkan hanya sesi uji tersebut.

## Instalasi manual

```bash
mkdir -p "$HOME/.local/share/herdr-tg-alias-sync" "$HOME/.local/bin"
cp tg_alias_sync.py "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
chmod +x "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
ln -sfn "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py" "$HOME/.local/bin/harness-tg-alias"

harness-tg-alias init
```

`init` membuat `~/.config/herdr-tg-alias-sync/config.json` dan `mappings.json` bila belum ada (`init --force` menimpa). Pastikan `$HOME/.local/bin` ada di `PATH`.

## Perintah yang benar (sesuai CLI `tg_alias_sync.py`)

Perhatikan mana yang berupa **subperintah positional** dan mana yang berupa **flag**:

- Subperintah positional: `init`, `bind`, `unbind`, `list` (atau `mapping`), `start`, `stop`, `status`, `watch`, `telegram-status`.
- Flag mode: `--dry-run` (juga default bila dijalankan tanpa argumen), `--once`, `--rollback`, `--json`, `--interval DETIK` (default `4.0`, minimal `2.0`), `--herdr-session NAMA`, `--plugin-resync`.

Contoh alur kerja:

```bash
# Bind terminal herdr-app ke target TUI yang sudah ada.
# Wajib --terminal plus TEPAT SATU dari: --tab <tab_id> | --agent-name <nama> | --pane <pane_id>.
# bind langsung menulis mappings.json; perubahan label TUI baru diterapkan oleh --once atau watcher start.
harness-tg-alias bind --terminal t3x --tab "TAB_ID_TUI_1" --alias "wawan"
harness-tg-alias bind --id worker-uji --terminal t9k --pane "PANE_ID_TUI_1" --alias "analisis"

# Pratinjau dan terapkan
harness-tg-alias list
harness-tg-alias --dry-run
harness-tg-alias --once

# Watcher latar belakang
harness-tg-alias start
harness-tg-alias status
harness-tg-alias stop

# Hapus binding dari mappings.json (tidak mengembalikan label yang sudah diganti)
harness-tg-alias unbind --id worker-uji

# Kembalikan label TUI ke snapshot sebelum perubahan pertama (snapshot ada di state/snapshots/latest.json).
# Rollback sungguhan menghentikan watcher dulu; tambahkan --dry-run untuk pratinjau saja.
harness-tg-alias --rollback --dry-run
harness-tg-alias --rollback

# Cek kesehatan plugin resmi (harapkan telegram=ready dan daemon_running=True)
harness-tg-alias telegram-status
```

Aturan penerapan label:

- `bind` mengabaikan flag `--dry-run` (ia selalu menulis `mappings.json` setelah validasi). Gunakan `harness-tg-alias --dry-run` atau `--once` terpisah untuk melihat rencana penerapan.
- Binding lama dengan `id` atau `source.terminal` yang sama diperbarui di tempat, tidak diduplikasi.
- Sumber harus ber-label `harness.role` = `coordinator` atau `worker` dan hidup; pane shell biasa ditolak. Target tab/pane/agents di Herdr TUI harus sudah ada (helper tidak pernah membuat tab/pane).
- Pada mode default `apply_mode: "tab"` dan `clear_agent_name: true`, label tab diubah dan `agent.name` kustom dikosongkan supaya plugin resmi memakai `TabLabel`. Tab multi-agen dilewati di mode `tab` secara default. Daftar tab yang tidak boleh disentuh bisa diisi di `forbid_tab_ids` pada `config.json`.
- Direktori state (`~/.local/state/herdr-tg-alias-sync/`) menyimpan lock singleton (`watcher.lock`, `apply.lock`), `watcher.pid`, `watcher.log`, `last_run.json`, dan snapshot rollback di `snapshots/latest.json`.

## Menjalankan unit test

Jalankan dari direktori `integrations/telegram-alias` agar modul yang diimpor adalah `tg_alias_sync.py` milik folder ini:

```bash
cd integrations/telegram-alias
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```
