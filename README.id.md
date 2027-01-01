# Mas_Wawan_Harness

**Language / Bahasa:** [English](README.md) · **Bahasa Indonesia**

Layout harness multi-agen **Koordinator + Workers** untuk [Herdr](https://herdr.dev).

![Mas_Wawan_Harness](./preview.png)

## Fungsi utama

- **1 Workspace (space) = 1 Koordinator.** CLI agen pertama yang Anda buka di sebuah space Herdr otomatis menjadi Koordinator space itu. Tab-nya bernama `Coordinator`, dan tab `Workers` terpisah menampung semua worker untuk space tersebut.
- **Alias publik Koordinator dan ganti nama instan saat idle.** Koordinator mendapat alias default `mas_wawan`, `mas_wawan-2`, `mas_wawan-3`, dan seterusnya supaya mudah dipanggil tanpa menghafal ID terminal. Anda bisa **mengganti alias koordinator atau nama worker kapan saja selama statusnya idle**: klik **Rename** pada kartu Koordinator atau baris worker di sidebar (atau klik dua kali namanya), klik **✎** atau klik dua kali judul di header pane, lewat command palette (**Rename Alias Koordinator (AI Harness)**), atau jalankan `harness rename <ref> <nama>` (pakai `--reset` untuk kembali ke default, `--force` untuk melewati cek status idle). Nama kustom muncul di header pane, kartu sidebar, dan `harness contacts`, bisa langsung dipakai sebagai target `harness talk` / `harness send`, serta tetap bertahan saat auto-binding dan pengiriman tugas berikutnya.
- **Worker berupa pane sungguhan, sampai 13 paralel.** Worker memiliki `parent = null` di `herdr-core` dan punya pane sendiri di satu tab `Workers` per workspace, tersusun dalam grid seimbang otomatis di mana setiap pane mendapat area yang sama besar. CLI default worker mengikuti CLI yang dipakai saat Koordinator dibuka.
- **Worker boleh membuat sub-agen.** Worker dapat mendelegasikan subtugas ke sub-agen `hc run` latar belakang miliknya sendiri agar lebih cepat selesai. Sub-agen itu tetap menjadi sub-agen tersembunyi milik worker tersebut (ditampilkan sebagai badge `{n} sub-agen`), sedangkan jumlah worker tetap dibatasi maksimal 13.
- **Sidebar dengan menu bar (satu tampilan dalam satu waktu supaya tidak padat):**
  - Kotak `SPACES` (di atas halaman menu, selalu tampil di `Utama`, `Riwayat`, maupun `Penggunaan`): menampilkan nama dan folder space aktif, ditambah daftar semua space yang terbuka lengkap dengan folder dan jumlah tab. Klik baris space untuk pindah, klik **+ Space** untuk membuat space baru (ketik nama langsung atau pilih folder), **✎** untuk mengganti nama, dan **×** untuk menutup lewat dialog konfirmasi bawaan Herdr (tombol tutup disembunyikan saat hanya tersisa satu space). Klik judul `SPACES` untuk melipat atau membuka daftar. Tombol `Alt+1` sampai `Alt+9` juga bisa langsung melompat ke space 1 sampai 9.
  - `Utama`: kartu Koordinator untuk workspace saat ini, tombol mode delegasi, pemilih koordinator dari semua workspace, dan daftar worker di space ini (`+ Worker`, `Rename`, `Zoom`, `Close`). Worker yang sudah diganti namanya tampil sebagai `<nama> · W<slot>` supaya nomor slot tetap jelas.
  - `Riwayat`: riwayat pekerjaan di semua workspace dengan tautan folder yang membuka file explorer OS dan 6 badge status warna + teks (`Sedang bekerja`, `Antri`, `Idle`, `Menunggu konfirmasi`, `Selesai`, `Error`). Termasuk tombol `Update Obsidian`.
  - `Penggunaan`: jumlah token, biaya `$`, dan waktu aktif (`X hari Y jam Z menit`) per proyek serta total seluruh proyek, dihitung dari log lokal OpenCode dan Antigravity.
- **Banyak koordinator paralel dengan aturan komunikasi yang jelas:**
  - Koordinator di workspace berbeda boleh berkomunikasi dan bekerja sama langsung (`harness talk <alias> ...`).
  - Worker hanya boleh bekerja sama dengan worker di workspace yang sama; kebutuhan lintas workspace disalurkan lewat Koordinator masing-masing. Kebijakan ini ditegakkan di dalam CLI `harness`, jadi tidak bergantung pada prompt saja.
- **Perlindungan penutupan Koordinator:** pane atau tab Koordinator tidak bisa ditutup selama masih ada worker yang terbuka di workspace-nya atau selama Koordinator masih bekerja (berlaku untuk `×` pane, `×` tab, `Ctrl+Shift+X`, `Ctrl+Shift+W`, dan `harness retire` di dalam layout ini).
- **Ekspor riwayat Obsidian kumulatif opsional (tanpa menghapus):** `harness riwayat-export start` menulis `Riwayat_Kerja_Mas_Wawan.md` tiap **15 menit** ke path target pilihan Anda (default `~/Riwayat_Kerja_Mas_Wawan.md`, atau isi path di `~/.config/herdr-app/harness/export-target.txt`). Ekspor memakai **upsert kumulatif berdasarkan ID sesi tetap** (penanda `<!--rk KEY START_MS-->`): riwayat kerja lama **tidak pernah dihapus atau ditimpa dari awal**, sesi tetap disimpan walau sudah tidak muncul di pemindaian DB live, dan entri diurutkan kronologis dari sesi paling awal. Penulisan otomatis hanya mengubah isi di antara pasangan penanda `<!-- HARNESS:... -->`; **catatan manual Anda di luar penanda itu dipertahankan persis**. Panduan lengkap: [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) (Bahasa Indonesia) dan [docs/OBSIDIAN-RIWAYAT.md](./docs/OBSIDIAN-RIWAYAT.md) (English, teknis).
- **Integrasi Telegram opsional (dua jalur):**
  - Jalur A ([`herdr-tg-private`](./integrations/telegram-private/)) adalah bridge chat pribadi dengan tombol inline berisi alias koordinator dan worker `herdr-app` yang sedang live. Tidak butuh grup maupun topik forum. Token bot diketik lewat prompt `getpass` tersembunyi, lalu Anda menekan Start di Telegram.
  - Jalur B memakai plugin resmi Herdr TUI `permgps.telegram-agents` untuk membuat satu topik forum per agen TUI di dalam grup Telegram dengan Topics aktif. Helper opsional [`harness-tg-alias`](./integrations/telegram-alias/) menyamakan label tab TUI dengan nama AI Harness supaya judul topik ikut nama yang Anda atur.
  - Panduan: [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) (Bahasa Indonesia, langkah demi langkah) dan [docs/TELEGRAM-INTEGRATION.md](./docs/TELEGRAM-INTEGRATION.md) (English, teknis dengan diagram Mermaid).

- **Tema Herdr TUI (`herdr-tui/`):** konfigurasi tema yang serasi untuk TUI terminal `herdr` (`herdr-tui/config.toml` + [`herdr-tui/CARA-PAKAI-TUI.md`](./herdr-tui/CARA-PAKAI-TUI.md)), memetakan chrome graphite, aksen `#7aa2f7`, dan warna status `STATUS_META` lewat `[theme.custom]` dan `[ui]`. Konfigurasi ini juga menampilkan judul workspace di sidebar (`agent_panel_sort = "spaces"` dan `[ui.sidebar.spaces]`) dan memasang pintasan pilih, tambah, ganti nama, serta tutup workspace. Panduan pengaturan opsional `herdr integration install opencode` dan skill `herdr` juga tersedia di dokumen tersebut (versi English: [`herdr-tui/README.md`](./herdr-tui/README.md)).

> **Catatan bahasa label UI:** label antarmuka dan instruksi bawaan agen memakai **Bahasa Indonesia** (`Utama`, `Riwayat`, `Penggunaan`, `Sedang bekerja`, dan lain-lain) sesuai desain awal. Lokasi persis string-nya tercantum di `RECIPE.md` bila Anda ingin melokalkannya ke bahasa lain.

## Cara bagian-bagiannya bekerja sama

Mengganti nama koordinator atau worker saat idle akan memperbarui label `harness.alias` atau `harness.name` di `herdr-app`. Label itu langsung dipakai oleh header pane, kartu sidebar, `harness talk`, dan tombol Telegram `herdr-tg-private`. Bila `harness-tg-alias` di-bind ke tab TUI yang sesuai, nama tersebut juga mengalir ke label tab TUI dan judul topik Telegram plugin resmi.

Exporter Obsidian berjalan di jadwalnya sendiri di samping komponen-komponen itu. Tiap 15 menit exporter membaca database sesi lokal OpenCode dan Antigravity dalam mode read-only, menggabungkan sesi baru dan sesi yang berubah ke satu tabel kronologis berdasarkan kunci sesi, dan membiarkan catatan Anda di luar penanda `HARNESS:` tetap utuh. Telegram menjadi saluran untuk mengirim tugas dan membaca balasan dari HP sementara riwayat terkumpul di vault Anda.

Baik integrasi Telegram maupun daemon Obsidian tidak menyala otomatis dari layout. Keduanya opsional dan masing-masing punya langkah pemasangan di bawah.

## Pilihan bahasa (Languages)

Repositori ini menyediakan dokumentasi dalam **Bahasa Indonesia** dan **English**. Setiap dokumen memiliki baris pemilih bahasa tepat di bawah judul utama supaya Anda bisa berpindah versi langsung dari halaman GitHub. Label tombol di dalam aplikasi tetap berbahasa Indonesia (`Utama`, `Riwayat`, `Penggunaan`, `Sedang bekerja`), sehingga nama tombol yang Anda klik sama di kedua versi panduan.

| Topik | Bahasa Indonesia | English |
| --- | --- | --- |
| Ringkasan dan instalasi | [README.id.md](./README.id.md) (halaman ini) | [README.md](./README.md) |
| Resep build dan verifikasi agen | [docs/PANDUAN-RECIPE-VERIFIKASI.md](./docs/PANDUAN-RECIPE-VERIFIKASI.md) | [RECIPE.md](./RECIPE.md) (sumber utama agen) |
| Integrasi Telegram | [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) | [docs/TELEGRAM-INTEGRATION.md](./docs/TELEGRAM-INTEGRATION.md) |
| Ekspor riwayat ke Obsidian | [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) | [docs/OBSIDIAN-RIWAYAT.md](./docs/OBSIDIAN-RIWAYAT.md) |
| Tema dan pengaturan space Herdr TUI | [herdr-tui/CARA-PAKAI-TUI.md](./herdr-tui/CARA-PAKAI-TUI.md) | [herdr-tui/README.md](./herdr-tui/README.md) |
| Paket bridge pribadi (`herdr-tg-private`) | [integrations/telegram-private/README.md](./integrations/telegram-private/README.md) | [integrations/telegram-private/README.en.md](./integrations/telegram-private/README.en.md) |
| Helper label TUI (`harness-tg-alias`) | [integrations/telegram-alias/README.md](./integrations/telegram-alias/README.md) | [integrations/telegram-alias/README.en.md](./integrations/telegram-alias/README.en.md) |

`RECIPE.md` tetap berbahasa Inggris sebagai berkas kanonis yang diberikan ke agen pembuat kode, dengan perintah dan string literal persis seperti kode. Panduan Bahasa Indonesia `docs/PANDUAN-RECIPE-VERIFIKASI.md` menjelaskan aturan keamanan dan langkah verifikasi yang sama memakai perintah shell yang identik.

## Instalasi

### Lewat agen yang mengenal Herdr (disarankan)

Beri agen Herdr Anda URL repositori `https://github.com/ekacs/Mas_Wawan_Harness` (atau `herdr.dev/layouts/ekacs/Mas_Wawan_Harness` setelah terindeks di herdr.dev), lalu minta agen memasang layout bersama ini mengikuti aturan pemasangan layout Herdr (`~/.config/herdr-app/AGENTS.md`):

- Salin `layouts/Mas_Wawan_Harness.json` ke `~/.config/herdr-app/layouts/`
- Salin ketiga folder mod ke `~/.config/herdr-app/mods/`
- Gabungkan `keys.json` ke `~/.config/herdr-app/keys.json` (pertahankan tombol yang sudah Anda pakai)
- Jalankan `herdr-app check` pada ketiga folder mod, lalu ganti layout ke `Mas_Wawan_Harness`

### Salin manual

```sh
HERDR_HOME="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
cp layouts/Mas_Wawan_Harness.json "$HERDR_HOME/layouts/"

for m in harness-panel harness-pane harness-tabs; do
  cp -r "mods/$m" "$HERDR_HOME/mods/"
done
```

Lalu gabungkan `keys.json` (`"layout:Mas_Wawan_Harness"`) ke `$HERDR_HOME/keys.json` (jangan menimpa bagian tombol yang sudah ada), dan jalankan:

```sh
herdr-app check "$HERDR_HOME/mods/harness-panel"
herdr-app check "$HERDR_HOME/mods/harness-pane"
herdr-app check "$HERDR_HOME/mods/harness-tabs"
herdr-app do layout.switch '{"name":"Mas_Wawan_Harness"}'
```

### Opsional: tema Herdr TUI

Untuk ikut memberi tema pada TUI terminal `herdr`, baca [`herdr-tui/CARA-PAKAI-TUI.md`](./herdr-tui/CARA-PAKAI-TUI.md) (gabungkan `herdr-tui/config.toml` ke `~/.config/herdr/config.toml`, lalu jalankan `herdr config check` dan `herdr server reload-config`). Konfigurasi TUI mencakup baris judul space di sidebar dan pintasan workspace (`Alt+1`–`Alt+9`, pemilih space `Ctrl+B` lalu `w`, space baru `Ctrl+B` lalu `Shift+N`, tutup space dengan konfirmasi `Ctrl+B` lalu `Shift+D`). Bagian khusus ada di [Mengelola space (workspace) di TUI](./herdr-tui/CARA-PAKAI-TUI.md).

### Opsional: integrasi Telegram

Untuk kendali chat pribadi atas agen AI Harness tanpa grup (Jalur A), dari folder utama repositori jalankan:

```sh
cd integrations/telegram-private
./install.sh
herdr-tg-private setup   # jalankan sendiri oleh manusia di terminal interaktif yang terlihat
```

`install.sh` menyalin `bridge.py` dan unit systemd user (memakai path `%h`), membuat tautan `herdr-tg-private` ke `~/.local/bin`, lalu mengaktifkan unit tanpa langsung menyalakannya (unit punya `ConditionPathExists` pada `config.json`) dan tanpa menimpa konfigurasi token yang sudah ada. Saat `setup`, ketik token bot dari `@BotFather` di prompt tersembunyi (jangan pernah menempelkan token ke chat agen) lalu tekan **Start** pada tautan `t.me` bot di chat pribadi Telegram. Periksa kemudian dengan `herdr-tg-private status` atau `journalctl --user -u herdr-tg-private.service -n 50`.

Jika Anda lebih memilih grup Forum Topics dan agen Herdr TUI (Jalur B), lihat [docs/PANDUAN-TELEGRAM.md](./docs/PANDUAN-TELEGRAM.md) untuk pemasangan `permgps.telegram-agents` serta langkah pasang dan `bind` `harness-tg-alias`. Jangan pernah menjalankan dua poller pada satu token bot yang sama dalam waktu bersamaan.

### Opsional: ekspor riwayat ke Obsidian

Exporter bersifat opsional. Sebelum menyalakannya, tentukan tempat catatan akan disimpan dan tulis satu baris path absolut itu ke `~/.config/herdr-app/harness/export-target.txt` (jika file ini tidak ada atau kosong, target default-nya adalah `~/Riwayat_Kerja_Mas_Wawan.md`):

```sh
mkdir -p "$HOME/.config/herdr-app/harness"
printf '%s\n' "$HOME/path/to/vault/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md" \
  > "$HOME/.config/herdr-app/harness/export-target.txt"
cat "$HOME/.config/herdr-app/harness/export-target.txt"   # cek salah ketik: satu baris, path vault persis

harness riwayat-export start
harness riwayat-export status
harness riwayat-export once    # opsional: jalankan satu kali upsert tulis sekarang juga
```

Exporter membuat folder induk secara otomatis, jadi periksa keluaran `cat` sebelum `start` atau `once` supaya salah ketik tidak membuat folder nyasar di luar vault. Hentikan penulisan otomatis kapan saja dengan `harness riwayat-export stop`. Lihat [docs/PANDUAN-RIWAYAT-OBSIDIAN.md](./docs/PANDUAN-RIWAYAT-OBSIDIAN.md) untuk aturan penanda dan cara menaruh catatan manual dengan aman.

Kebutuhan sistem: Python 3 (hanya pustaka standar), CLI `hc` dan `herdr-app` tersedia, dan lingkungan shell POSIX. Diuji di Linux (herdr-core `0.1.23`). Telegram Jalur A opsional memakai layanan systemd user (`systemctl --user`); Telegram Jalur B juga membutuhkan Herdr TUI mandiri (`herdr`).

## Catatan penting keamanan dan izin

Paket ini menjalankan program dan proses latar belakang di komputer Anda:

- **Skrip (`exec` / `subprocess`):** menjalankan skrip `python3` yang ada di `mods/harness-panel/scripts/`, perintah `hc` dan `herdr-app`, serta membuka folder di file explorer (`xdg-open`, `open`, atau `explorer.exe`).
- **Membaca di luar folder mod:** untuk menghitung statistik token dan durasi, skrip **membaca** database lokal OpenCode (`~/.local/share/opencode/opencode.db`) dan Antigravity (`~/.gemini/antigravity-cli/...`) dalam mode **read-only**. Tidak ada data yang diunggah oleh skrip ini.
- **Menulis di luar folder mod:** state runtime, log, dan heartbeat di `~/.config/herdr-app/harness/`, template `hc` sementara di `~/.config/herdr-core/templates/`, serta (bila belum terisi) symlink `~/.local/bin/harness`. Hanya saat Anda menyalakannya secara eksplisit (`harness riwayat-export start`) skrip menulis file ekspor Markdown (`Riwayat_Kerja_Mas_Wawan.md` secara default).
- **Daemon latar belakang:**
  - `harness-approver` menyala otomatis bersama `bind`/`spawn` untuk menyetujui prompt izin bash milik `hc` (worker) dan `harness` (koordinator) yang **cakupannya sesi percakapan** di Antigravity, tanpa menyimpannya ke `settings.json`. Aktivitas dicatat ke `~/.config/herdr-app/harness/approvals.log`. Hentikan dengan `harness approver stop` (`HARNESS_NO_APPROVER=1` menonaktifkan nyala otomatis).
  - `harness-riwayat-export` hanya berjalan bila Anda menyalakannya dengan `harness riwayat-export start`. Hentikan dengan `harness riwayat-export stop`.

Untuk detail arsitektur lengkap, ukuran dan warna persis, batas fitur (termasuk cara biaya `$` dihitung), serta langkah verifikasi, baca [`RECIPE.md`](./RECIPE.md) (English) atau panduan verifikasi Bahasa Indonesia [`docs/PANDUAN-RECIPE-VERIFIKASI.md`](./docs/PANDUAN-RECIPE-VERIFIKASI.md).

## Lisensi / Berbagi

Dirilis di bawah [Lisensi MIT](./LICENSE) dan dibagikan ke komunitas Herdr dengan topik `herdr-layout`.
