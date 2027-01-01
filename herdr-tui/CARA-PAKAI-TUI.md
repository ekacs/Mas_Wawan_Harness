# Cara Pakai Herdr TUI (Tema, Skill & Plugin AI Harness)

**Language / Bahasa:** [English](README.md) · **Bahasa Indonesia**

## 1. Membuka / me-refresh Herdr TUI
- Buka terminal lalu jalankan `herdr` atau `herdr session attach default` (attach ke sesi `default` di `~/.config/herdr/herdr.sock`; cek nama sesi dengan `herdr session list`).
- Tema sudah dipasang di `~/.config/herdr/config.toml` dan diterapkan tanpa mematikan server via `herdr server reload-config` (hasil: `status: "applied"`, `diagnostics: []`) setelah `herdr config check` lolos (`config: ok`).
- Client TUI yang sudah terbuka disinkronkan ulang dari disk oleh server setelah `reload-config`; client baru langsung memakai tema. Tidak perlu `herdr server stop` atau me-restart sesi.
- Untuk refresh setelah edit `config.toml` manual: jalankan `herdr config check` lalu `herdr server reload-config` (atau `Ctrl+B` lepas lalu `Shift+R`).

## 2. Tema & keybinding
- Dasar `tokyo-night` (`auto_switch = false`) + 19 token `[theme.custom]` meniru chrome graphite `Mas_Wawan_Harness` (`herdr-app`) dengan aksen `#7aa2f7`.
- Warna chrome: tab bar/panel `#141414`, sidebar `#101114`, baris aktif `#202020`, tab tak aktif `#17191d`, separator `#2c2e31`, teks `#eeeeef`/`#a9adb3`/`#b8bcc2`, tab aktif berlatar aksen `#7aa2f7` dengan teks `#141414`.
- Warna status agen (`status_indicators = "symbols"`): `working` `◐` `#eab308`, `blocked` `×` `#f97316`, `done` `✓` `#22c55e`, `idle` `○` `#94a3b8`, `unknown` `·` `#8b8f95` cocok dengan `STATUS_META` AI Harness.
- `agent_panel_sort = "spaces"` mengelompokkan sidebar per ruang (space), dengan baris judul tiap space berisi ikon status dan nama space warna aksen `#7aa2f7` lalu teks status dan branch (`[ui.sidebar.spaces]`). Sebelumnya mode `"priority"` mengubah sidebar menjadi antrean agen datar tanpa judul space, sehingga space sulit terlihat. Baris agen tetap 2 baris; lebar sidebar 30 dengan batas maksimum 40.
- Tab bar selalu tampil di atas (`tab_bar_position = "top"`), judul window `{workspace} — AI Harness`, border pane dengan label agen (`show_agent_labels_on_pane_borders = true`).
- Keybinding agen: `prefix` (`Ctrl+B`, lepas) lalu `a` = `next_agent`; `prefix` lalu `Shift+A` = `previous_agent`.
- Tombol bawaan berguna: `prefix` lalu `?` (bantuan), `Shift+R` (reload config), `c` (tab baru), `n`/`p` (next/prev tab), `q` (detach tanpa mematikan server).

### Mengelola space (workspace) di TUI

Herdr TUI menyebut space sebagai **workspace**. Nama space aktif muncul di judul terminal (`window_title` = `{workspace} — AI Harness`) dan sebagai baris judul di sidebar.

Dengan mouse:
- Klik baris judul space di sidebar untuk pindah ke space tersebut.
- Klik tombol `+ new workspace` di bagian bawah sidebar untuk membuat space baru. Karena `prompt_new_workspace_name = true`, Herdr meminta nama space terlebih dahulu.
- Klik kanan pada baris space untuk membuka menu konteks (antaranya `rename workspace` dan `close workspace`).
- Setiap penutupan space meminta konfirmasi (`Close workspace?`) karena `confirm_close = true`.

Dengan keyboard (`prefix` adalah `Ctrl+B`; tekan lalu lepas `Ctrl+B`, baru tekan tombol berikutnya):

| Aksi | Tombol | Kunci config |
| --- | --- | --- |
| Buka pemilih space (pilih lewat daftar/nama) | `Ctrl+B` lalu `w` | `workspace_picker` |
| Buat space baru (ditanya nama) | `Ctrl+B` lalu `Shift+N` | `new_workspace` |
| Tutup space aktif (dengan konfirmasi) | `Ctrl+B` lalu `Shift+D` | `close_workspace` |
| Ganti nama space aktif | `Ctrl+B` lalu `Shift+W` | `rename_workspace` |
| Lompat langsung ke space ke-1 sampai 9 | `Alt+1` sampai `Alt+9` | `switch_workspace` (`"alt+1..9"`) |
| Space sebelumnya / berikutnya | `Ctrl+B` lalu `[` / `]` | `previous_workspace` / `next_workspace` |
| Tampilkan / sembunyikan sidebar | `Ctrl+B` lalu `b` | `toggle_sidebar` |

`Alt+1`–`Alt+9` bergantung pada terminal yang meneruskan kombinasi Alt ke TUI. Kalau terminal Anda menahan `Alt+angka`, gunakan `Ctrl+B` lalu `w` atau `[` / `]`. Pindah tab tidak bentrok karena tetap memakai `Ctrl+B` lalu `1..9` atau `n`/`p`.

Setelah mengubah `config.toml`, jalankan `herdr config check` lalu `herdr server reload-config` dari terminal biasa, atau tekan `Ctrl+B` lalu `Shift+R` di dalam pane TUI. Server TUI tidak berhenti.

## 3. Skill & plugin untuk OpenCode di Herdr TUI
- Semua berlaku untuk proses `opencode` BARU yang dijalankan di pane Herdr TUI. Proses `opencode` lama yang sudah berjalan tidak otomatis memuat plugin/config baru (skill `herdr` sudah terdeteksi live oleh OpenCode yang berjalan).
- Skill `herdr` (BARU: `~/.config/opencode/skills/herdr/SKILL.md`, isi resmi `herdr --skill`): agen mengontrol pane/tab/workspace Herdr TUI lewat CLI `herdr` (mis. `herdr pane list`, `herdr pane split`).
  Syarat resmi: hanya dipakai bila agen berjalan di pane Herdr (`HERDR_ENV=1`). Untuk mengontrol Herdr TUI dari agen di dalam TUI, pakai skill `herdr` ini (BUKAN `herdr-app`).
- Skill `herdr-app` (SUDAH ADA: `~/.config/opencode/skills/herdr-app/SKILL.md`): mengontrol jendela desktop `herdr-app` via `herdr-app`/`hc` — beda target dengan Herdr TUI.
- Skill `harness` (SUDAH ADA: `~/.config/opencode/skills/harness/SKILL.md`): orkestrasi AI Harness (Koordinator/Worker, `hc send`/`hc read`).
- Skill `obsidian-markdown` & `obsidian-cli` (kini juga eksplisit di `~/.config/opencode/skills/`, symlink ke `~/.agents/skills/...`): penulisan Markdown Obsidian dan perintah vault. `obsidian-cli` butuh CLI `obsidian` serta aplikasi Obsidian yang berjalan.
- Integrasi OpenCode resmi Herdr (BARU, `herdr integration install opencode` → `herdr integration status` menunjukkan `opencode: current (v13)`):
  • `~/.config/opencode/plugins/herdr-agent-state.js` (auto-load plugin OpenCode): melaporkan state agen (working/idle/blocked/done & session ID) ke server Herdr pemilik pane, jadi label & warna status di sidebar TUI terisi otomatis.
  • `~/.config/opencode/herdr-tui-session.js` + `~/.config/opencode/tui.jsonc`: plugin TUI resmi untuk integrasi session/sidebar TUI OpenCode dengan Herdr.
- Plugin `tokeneconomizer` (SUDAH AKTIF sebelumnya: symlink `~/.config/opencode/plugins/tokeneconomizer.ts` → target ada) dan semua entri `plugins`/`providers` di `opencode.json` tidak diubah.

## 4. Batas fitur (penjelasan jujur)
- Mod gpui desktop `harness-panel` (sidebar kustom berbasis gpui, tombol klik aksi, badge panel kustom), `harness-tabs`, dan `harness-pane` adalah kode UI desktop dan tidak dapat dipindahkan 1:1 lewat TOML ke terminal TUI.
- Yang tercapai di TUI: palet warna chrome graphite + aksen `#7aa2f7`, warna & simbol status `STATUS_META`, sidebar terkelompok per space, kartu agen 2 baris, label agen di border pane, dan tab bar bergaya aksen — sudah dibuktikan render PTY terisolasi (`#7aa2f7` terdeteksi sebagai bg tab aktif & fg aksen).
- Herdr TUI server (`~/.config/herdr/herdr.sock`, sesi `default`) adalah instance server BERBEDA dari `herdr-core` yang dipakai `herdr-app` desktop.
  Akibatnya, panel Koordinator/Worker yang sedang live di `herdr-app` (`t3x`, `t3z`, `t40`) TIDAK muncul sebagai pane di Herdr TUI kecuali agen tersebut dijalankan di dalam pane server TUI.
- Batas kecil v0.9.5: `palette.green` (dipakai untuk status `idle` TUI) juga dipakai beberapa indikator positif minor (mis. git ahead/toast sukses), sehingga memakai `#94a3b8` membuat indikator positif minor itu abu-abu, bukan hijau.

## 5. Sinkronisasi ke catatan Obsidian Riwayat Kerja

Selain tema TOML, status live pane Herdr TUI bisa ikut tampil di catatan Obsidian Riwayat Kerja tanpa mengganggu exporter utama AI Harness yang berjalan tiap 15 menit.

Di komputer penulis, ini dijalankan oleh skrip lokal kecil (`tui_riwayat_status.py`) yang dipanggil timer systemd user (`herdr-tui-riwayat.timer`) setiap 60 detik. Skrip ini membaca status pane dari server Herdr TUI lewat CLI read-only, lalu hanya menulis ulang blok khususnya sendiri di antara `<!-- HERDR_TUI:STATUS:BEGIN -->` dan `<!-- HERDR_TUI:STATUS:END -->` (di bawah judul `## Status Live Herdr TUI`). Skrip ini tidak pernah menyentuh blok `HARNESS:*` milik `riwayat_exporter.py`, sehingga kedua penulis dapat berbagi satu file catatan dengan aman.

Sesi `opencode` yang dijalankan di dalam pane Herdr TUI juga otomatis ikut terhitung di tabel riwayat dan token 15 menit, karena proses `opencode` tersebut menulis ke database SQLite OpenCode yang sama (`session_v2`). Blok 60 detik di atas menambahkan tampilan live pane TUI saat ini secara terpisah.

> **Catatan ketersediaan:** `tui_riwayat_status.py` beserta unit systemd-nya adalah tambahan lokal di komputer penulis. Skrip dan unit ini tidak disertakan di folder `herdr-tui/` dan tidak ikut terpasang saat Anda menyalin `config.toml`. Hanya aktifkan timer di komputer tempat Anda sudah memasang dan mengarahkan skrip itu ke path catatan Anda sendiri.

Bila helper ini sudah terpasang, opsi CLI yang didukung adalah `--socket <path>` (environment `HERDR_TUI_SOCKET`), `--target <file.md>` (environment `HERDR_TUI_RIWAYAT_TARGET`), dan `--dry-run` (mencetak blok Markdown tanpa menulis file). Pada komputer yang sudah memasang timer ini, hentikan pembaruan otomatis dengan `systemctl --user disable --now herdr-tui-riwayat.timer` (isi catatan yang sudah tertulis tetap ada). Aturan penulisan ekspor utama ada di [`../docs/PANDUAN-RIWAYAT-OBSIDIAN.md`](../docs/PANDUAN-RIWAYAT-OBSIDIAN.md).
