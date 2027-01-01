# Panduan Integrasi Telegram untuk AI Harness

**Language / Bahasa:** [English](TELEGRAM-INTEGRATION.md) · **Bahasa Indonesia**

Panduan ini dipakai dari HP maupun desktop. Pilih salah satu jalur di bawah sesuai keadaan Anda, jangan menjalankan keduanya pada satu token bot.

- **Tidak punya grup Telegram (atau tidak mau repot bikin grup)?** Pakai **Jalur A: `herdr-tg-private`**, bridge chat pribadi 1-on-1 tanpa grup. Ini jalur yang dipakai sehari-hari pada setup penulis, dan tombolnya langsung memakai nama alias koordinator serta nama worker di AI Harness (`herdr-app`).
- **Sudah punya grup Telegram bertipe Forum (Topics) dan menjalankan agen di Herdr TUI?** Pakai **Jalur B: plugin resmi `permgps.telegram-agents`** ("Telegram Agents"), dengan helper opsional `harness-tg-alias` supaya judul topik mengikuti nama alias AI Harness.

Penjelasan teknis lengkap ada di [`TELEGRAM-INTEGRATION.md`](./TELEGRAM-INTEGRATION.md) (bahasa Inggris). Untuk alur ekspor catatan ke Obsidian, lihat [`PANDUAN-RIWAYAT-OBSIDIAN.md`](./PANDUAN-RIWAYAT-OBSIDIAN.md).

## Beda dua server yang dikendalikan

Ini sering bikin bingung di awal, jadi perlu diluruskan sekali di sini:

- Agen AI Harness (Koordinator dan Workers yang muncul di layout `Mas_Wawan_Harness`) hidup di server desktop **`herdr-app`** dan dikendalikan lewat perintah `hc`. Jalur A (`herdr-tg-private`) mengendalikan agen-agen ini.
- Plugin resmi `permgps.telegram-agents` terpasang di server **Herdr TUI** (`herdr`, socket `~/.config/herdr/herdr.sock`) dan mengendalikan agen yang berjalan di tab/pane TUI tersebut. Menghidupkan plugin Jalur B tidak otomatis membuat agen di `herdr-app` bisa dikontrol lewat topik TUI, kecuali Anda menjalankan agennya di TUI atau memakai `harness-tg-alias` untuk menyamakan label tab.

Aturan paling penting: **satu token bot hanya boleh di-poll oleh satu program dalam satu waktu.** Kalau `herdr-tg-private` dan daemon plugin resmi memakai token yang sama dan dinyalakan bersamaan, Telegram akan membalas HTTP 409 (Conflict), pesan saling berebut, dan sebagian pesan hilang. Mau pakai dua jalur sekaligus? Buat dua bot berbeda lewat `@BotFather`.

---

## Memilih Jalur A atau Jalur B

| Pertimbangan | Jalur A (`herdr-tg-private`) | Jalur B (`permgps.telegram-agents` + `harness-tg-alias`) |
| --- | --- | --- |
| Bentuk chat Telegram | Chat pribadi 1-on-1 dengan bot | Grup Telegram dengan mode Topics (forum) aktif |
| Server yang dikendalikan | Desktop `herdr-app` lewat `hc` | Herdr TUI (`herdr`, socket `~/.config/herdr/herdr.sock`) |
| Agen yang dikendalikan | Koordinator dan worker AI Harness yang sedang live di `herdr-app` | Agen yang berjalan di dalam tab/pane Herdr TUI |
| Cara memilih agen | Klik tombol alias di keyboard inline atau ketik `/use <alias>` | Masuk ke topik forum yang sesuai dengan agen tersebut |
| Kelebihan utama | Paling cepat dipasang, tidak perlu grup, mengikuti rename `herdr-app` secara langsung | Memakai plugin resmi Herdr dan memisahkan tiap agen ke topik sendiri |
| Yang perlu disiapkan | Bot dari `@BotFather` dan token lewat `setup` | Bot admin grup, plugin resmi di TUI, dan helper `harness-tg-alias` bila ingin judul topik mengikuti nama `herdr-app` |

## Jalur A: Bridge chat pribadi `herdr-tg-private` (tanpa grup)

### Tiga nomor dan satu token yang perlu Anda kenali

1. **Token bot**: string rahasia dari `@BotFather`, bentuknya `ANGKA_ID_BOT:<kode-rahasia-dari-BotFather>` (contoh format: `123456789:<kode-dari-BotFather>`). Jangan pernah menempel token ini ke dalam chat Telegram, grup, atau file yang di-commit.
2. **ID numerik bot (`bot_id`)**: angka sebelum tanda titik dua pada token, atau `id` dari `getMe` (misalnya `123456789`). ID ini milik bot, bukan milik Anda.
3. **`user_id` (ID numerik akun Telegram Anda)**: angka unik akun pengguna Anda. Pada chat pribadi 1-on-1, `chat_id` bernilai sama dengan `user_id` Anda. Bridge mencatat `user_id` dan `chat_id` secara otomatis saat Anda menekan Start, jadi Anda tidak perlu menghitung atau mengetiknya manual.

### Cara memasang dan memasangkan (langkah 1–2–3)

**Langkah 1: Unduh repo dan jalankan pemasang**

Di terminal komputer yang menjalankan `herdr-app`, jalankan:

```bash
git clone https://github.com/ekacs/Mas_Wawan_Harness.git
cd Mas_Wawan_Harness/integrations/telegram-private
./install.sh
```

Script `install.sh` menyalin `bridge.py` ke `~/.local/share/herdr-tg-private/bridge.py`, membuat symlink `~/.local/bin/herdr-tg-private`, memasang unit systemd user `~/.config/systemd/user/herdr-tg-private.service` (menggunakan `%h` sesuai home Anda), lalu menjalankan `systemctl --user daemon-reload` dan `systemctl --user enable herdr-tg-private.service`.

`install.sh` tidak pernah menimpa `~/.config/herdr-tg-private/config.json` yang sudah ada dan tidak menghentikan service yang sedang berjalan. Karena unit punya `ConditionPathExists` untuk `config.json`, service belum menyala sebelum setup token selesai.

Kalau perintah `herdr-tg-private` belum ditemukan setelah itu, tambahkan `~/.local/bin` ke PATH sementara dengan `export PATH="$HOME/.local/bin:$PATH"`, atau panggil `$HOME/.local/bin/herdr-tg-private` langsung.

**Langkah 2: Jalankan setup di terminal yang terlihat**

Jalankan di terminal interaktif di komputer Anda (bukan lewat chat agen):

```bash
herdr-tg-private setup
```

Yang terjadi di layar:

1. Wizard meminta `Bot token dari @BotFather (huruf tidak terlihat): `. Ketik atau tempel token dari `@BotFather`, lalu tekan Enter. Huruf tidak muncul di layar (`getpass`), tidak masuk riwayat shell, dan tidak tampil di log. Ada 3 kali kesempatan bila token salah ketik.
2. Wizard mengecek token ke Telegram (`getMe`), lalu menampilkan `@username` bot dan ID numerik bot (`bot_id`).
3. Wizard menanyakan konfirmasi `Lanjut pairing bot ini? [Y/n] (Enter = ya): `. Periksa `@username` dan angka ID bot, lalu tekan **Enter** (atau ketik `y` lalu Enter) bila benar. Ketik `n` bila bukan bot yang Anda maksud.
   - Opsional: kalau ingin wizard memastikan nomor bot persis tertentu, jalankan `HERDR_TG_PRIVATE_EXPECTED_BOT_ID=123456789 herdr-tg-private setup` (ganti `123456789` dengan ID bot Anda). Bila ID bot yang menjawab berbeda, prompt berubah menjadi `Lanjut? [y/N]: ` dan Enter kosong tidak akan meloloskannya.
4. Wizard mencetak tautan `https://t.me/<bot_username>` dan mulai menunggu pesan pribadi dari Anda (maksimal 10 menit).

**Langkah 3: Tekan Start di Telegram**

1. Buka tautan `https://t.me/<bot_username>` yang muncul di terminal (bisa dibuka dari HP selama akun Telegram yang sama).
2. Tekan tombol **Start** di bagian bawah chat dengan bot. Mengirim `/start` atau pesan pribadi apa pun juga diterima, tapi wizard memprioritaskan `/start`.
3. Tunggu beberapa detik. Terminal akan menampilkan `Terhubung dengan operator Telegram: user_id=..., chat_id=... (private).` dan di HP/chat Telegram Anda muncul **satu pesan sambutan berisi tombol-tombol nama agen**.
4. Wizard menyimpan `config.json` dengan izin `0600` di dalam folder `0700` (`~/.config/herdr-tg-private/`), menyimpan `state.json` tanpa token (`0600`), melepaskan lock polling, lalu menyalakan `herdr-tg-private.service` dan keluar bersih.

Selesai. Anda tidak perlu menjalankan `herdr-tg-private start` lagi kalau setup berakhir dengan pesan `Service herdr-tg-private berjalan di background. Selesai!`.

### Memakai bot sehari-hari

Ada tiga cara mengirim tugas atau balasan ke agen, dari yang paling praktis:

1. **Ketuk tombol nama agen.** Tombol menampilkan nama persis dari label `herdr-app`: `harness.alias` untuk koordinator (misalnya `wawan`, atau nama lain kalau Anda sudah rename) dan `harness.name` untuk worker (misalnya `analisis`, atau fallback `W<slot>`). Indikator warnanya: `🟢` idle/selesai, `⏳` sedang bekerja, `🔴` menunggu jawaban/blocked, `⚪` status lain. Setelah mengetuk tombol (atau `/use`), agen itu menjadi *target aktif* Anda; kirim pesan biasa apa saja untuk mengirim ke target aktif tersebut.
2. **Reply pesan agen.** Tekan lama (HP) atau klik kanan -> Reply (desktop) pada pesan notifikasi atau pesan dari agen tertentu, lalu tulis balasan Anda. *Reply selalu menang atas target aktif*, jadi aman membalas pesan worker B meskipun target aktif Anda sedang worker A.
3. **Perintah teks.** Ketik perintah berikut langsung di chat pribadi dengan bot:

| Perintah | Fungsi dan contoh |
|---|---|
| `/start`, `/menu` | Menampilkan menu inline berisi tombol semua agen harness yang sedang hidup di `herdr-app` |
| `/agents` | Daftar teks alias agen, alamat terminal, status, dan ringkasan tugas |
| `/use <alias>` | Mengubah target aktif, misalnya `/use wawan` (bisa juga alamat terminal seperti `/use t3x`) |
| `/send <alias> <pesan>` | Mengirim pesan ke alias tertentu tanpa mengubah target aktif, misalnya `/send analisis cek hasil tes terakhir` |
| `/read` atau `/read <alias>` | Membaca isi layar terminal agen (target aktif bila tanpa alias); teks panjang dipecah menjadi potongan maksimal 3800 karakter UTF-16 |
| `/key <alias> <tombol...>` | Mengirim tombol keyboard lewat `hc keys`, misalnya `/key wawan enter` atau `/key wawan down enter` |
| `/force <alias> <teks>` | Mengirim teks paksa (`hc send --force`), misalnya `/force wawan y` |
| `/stop` atau `/stop <alias>` | Mengirim interrupt (`hc interrupt`, setara Ctrl+C) ke agen untuk menghentikan pekerjaan yang sedang berjalan; tanpa alias memakai target aktif |
| `/status` | Ringkasan jumlah agen menurut status |
| `/help` | Menampilkan daftar bantuan perintah |

**Notifikasi otomatis masuk ke HP Anda.** Bridge memeriksa status agen tiap sekitar 3 detik. Saat agen masuk status `blocked`, Anda menerima pesan `🔴 ... menunggu jawaban` beserta cuplikan layar (maksimal ~400 karakter, rahasia disamarkan). Saat agen selesai bekerja (`working` berubah ke `idle`/`done`), Anda menerima `✅ ... selesai bekerja` beserta cuplikan hasil (~600 karakter). Saat service baru menyala, status awal tidak dikirim sebagai notifikasi supaya HP Anda tidak dibanjiri pesan lama. Pesan-pesan ini bisa langsung Anda Reply.

**Saat agen berstatus `blocked` (`🔴`):** teks biasa dan `/send` dikirim lewat `hc send` tanpa `--force`. Kalau agen sedang berhenti di dialog konfirmasi izin (`Approve` atau pilihan keyboard), `hc` menahan atau menolak teks biasa supaya jangan sampai merusak dialog tersebut. Yang perlu Anda lakukan:

- Baca cuplikan layar di notifikasi (atau kirim `/read <alias>`).
- Kalau dialog hanya perlu tombol panah/Enter/Escape, kirim `/key <alias> enter` atau `/key <alias> down enter`.
- Kalau Anda memang sengaja ingin mengetik teks jawaban (misalnya `y`) ke dialog itu, pakai `/force <alias> y`.

**Mengganti nama agen dari herdr-app:** ganti alias koordinator atau nama worker seperti biasa lewat tombol **Rename** atau `harness rename <ref> <nama>` saat agen idle. Label `harness.alias` / `harness.name` berubah, dan tombol di Telegram ikut memakai nama baru pada tampilan menu berikutnya (tekan `/menu` bila ingin menyegarkan tombol di layar HP Anda).

Catatan istilah: `/stop` di Telegram menghentikan proses kerja agen (`hc interrupt`), sedangkan `herdr-tg-private stop` di terminal komputer menghentikan daemon bridge Telegram-nya.

### Mengelola service systemd dan cek log

```bash
# Status bridge (CLI bawaan)
herdr-tg-private status

# Start / stop / restart service user
herdr-tg-private start
herdr-tg-private stop
herdr-tg-private restart

# Setara dengan systemctl --user
systemctl --user status herdr-tg-private.service
systemctl --user restart herdr-tg-private.service

# Baca 50 baris log terakhir (unit sudah memakai PYTHONUNBUFFERED=1 jadi log langsung keluar)
journalctl --user -u herdr-tg-private.service -n 50
journalctl --user -u herdr-tg-private.service -f
```

Supaya bridge tetap hidup setelah Anda logout dari sesi desktop, pastikan `loginctl enable-linger "$USER"` sudah aktif untuk user Anda (opsional, tergantung apakah PC ini server headless atau desktop yang selalu login).

### Mengamankan dan merotasi token

- Token hanya disimpan di `~/.config/herdr-tg-private/config.json` (`0600`, folder `0700`). Jangan memindahkan token ke `state.json`, jangan menyimpannya di environment file yang ikut di-commit, dan jangan mengirimnya sebagai argumen perintah di baris shell.
- Bridge menyaring pola rahasia (token bot, kunci `sk-`, token GitHub, kunci `AKIA`, header `Bearer`, blok private key, dan assignment `API_KEY/TOKEN/SECRET/PASSWORD=`) dari cuplikan layar sebelum dikirim ke Telegram. Tetap hindari membuka file rahasia di layar agen.
- **Kalau token bocor atau ingin diganti:**
  1. Di Telegram, buka `@BotFather` -> kirim `/revoke` -> pilih bot Anda. BotFather mematikan token lama dan memberi token baru. Bila daemon lama sempat berjalan, Telegram akan menolak token lama dengan HTTP 401 dan service berhenti dengan exit code `78` tanpa di-restart terus-menerus oleh systemd (`RestartPreventExitStatus=78`).
  2. Di komputer, jalankan ulang `herdr-tg-private setup` di terminal interaktif. Bila service lama masih berjalan dan memegang lock, wizard menghentikannya dulu secara otomatis.
  3. Masukkan token baru lewat input tersembunyi, konfirmasi nama bot, lalu buka `https://t.me/<bot_username>` dan tekan **Start** lagi. (Wizard memang meminta pesan Start baru untuk memastikan pairing `operator_user_id` dan `chat_id` yang benar.)
  4. Wizard menyimpan config baru, mengirim satu pesan sambutan, lalu menyalakan kembali service. Ketik `/menu` di Telegram karena `state.json` dibuat ulang (target aktif dan riwayat reply lama direset).

### Masalah umum Jalur A dan solusinya

| Gejala | Penyebab yang paling sering | Cara memeriksa dan memperbaiki |
|---|---|---|
| Bot diam saja saat dikirim pesan | Anda belum menekan **Start** di chat pribadi bot itu | Buka `https://t.me/<bot_username>` dari config/username bot, tekan Start, lalu kirim `/menu`. |
| Bot diam saja padahal sudah Start | Pesan dikirim dari akun Telegram lain, atau dari dalam grup | Bridge hanya menerima `from.id` dan `chat.id` milik operator yang dipasangkan, dan hanya `chat.type == "private"`. Pakai akun dan chat pribadi yang sama saat setup, atau jalankan ulang `herdr-tg-private setup`. |
| Bot tidak membalas dan log penuh HTTP 409 | Ada program lain yang ikut polling token bot yang sama (bridge kedua, plugin resmi, atau skrip lain) | Matikan poller lain. Kalau satu token dipakai untuk dua jalur, pindahkan salah satu ke bot berbeda. Jalankan `herdr-tg-private stop` lalu pastikan tidak ada proses `bridge.py` lain lewat `pgrep -af bridge.py`. |
| Pesan sambutan muncul, lalu service berhenti sendiri | Token sudah di-revoke (HTTP 401) atau bot dihapus (HTTP 404), atau config belum ada | Jalankan `journalctl --user -u herdr-tg-private.service -n 50`. Bila token ditolak, buat token baru lewat `@BotFather` (`/revoke` atau `/token`) lalu jalankan `herdr-tg-private setup`. Exit code 78 memang sengaja tidak di-restart otomatis. |
| Service `inactive (dead)` dan tidak start | `config.json` belum ada (`ConditionPathExists` menahan start), atau systemd user session belum aktif | Cek `test -f ~/.config/herdr-tg-private/config.json`. Bila belum ada, selesaikan `herdr-tg-private setup`. Cek status unit dengan `systemctl --user status herdr-tg-private.service`. |
| Perintah `herdr-tg-private: command not found` | `~/.local/bin` belum ada di `PATH` | Pakai path lengkap `$HOME/.local/bin/herdr-tg-private`, atau tambahkan `export PATH="$HOME/.local/bin:$PATH"` ke `~/.bashrc`. |
| Pesan ke agen dibalas penahanan / ditolak | Agen sedang `blocked` di dialog izin | Gunakan `/read <alias>` untuk melihat layar, lalu `/key <alias> ...` atau `/force <alias> <teks>` sesuai kebutuhan. |
| Tombol masih menampilkan nama lama | Pesan menu lama belum di-refresh | Kirim `/menu` atau ketuk tombol segarkan pada pesan menu. Bridge selalu membaca label `herdr-app` terkini. |

---

## Jalur B: Grup Forum + Plugin Resmi + `harness-tg-alias`

Pilih jalur ini kalau Anda memang bekerja di **Herdr TUI** (`herdr`) dan ingin satu topik forum terpisah per agen TUI di Telegram.

### 1. Buat bot dan grup Forum Topics

1. Di `@BotFather`, buat bot baru lewat `/newbot`. Simpan token (`ANGKA_ID_BOT:<kode-dari-BotFather>`) dan gunakan bot ini **khusus** untuk plugin resmi (jangan dipakai `herdr-tg-private`).
2. Di aplikasi Telegram (HP atau desktop), buat grup baru.
3. Masuk ke **Edit Group / Info Grup -> Group Type (Jenis Grup)** dan nyalakan **Topics (Topik)**. Plugin menolak grup biasa tanpa Topics (`chat.is_forum` harus `true`).
4. Bot Telegram tidak bisa membuat grup lewat API, jadi langkah membuat grup ini memang harus dilakukan manusia di aplikasi Telegram.

### 2. Pasang plugin resmi di Herdr TUI dan tambahkan bot sebagai admin

1. Pastikan Herdr TUI (`herdr` server di `~/.config/herdr/herdr.sock`) sudah berjalan dan plugin `permgps.telegram-agents` sudah terinstal di Herdr TUI.
2. Buka pane setup plugin Telegram di Herdr TUI (misalnya lewat perintah plugin `herdr-tg setup-pane` bila tersedia di setup Anda), pilih `Choose group`, masukkan token bot lewat prompt tersembunyi, buka tautan bot dan tekan **Start**.
3. Di grup Forum Anda, tambahkan bot sebagai anggota terlebih dahulu.
4. Setelah bot masuk grup, promosikan sebagai **Administrator** atas nama Anda sendiri (jangan aktifkan "Anonymous Admin"). Berikan izin **Manage topics**, **Delete messages**, dan **Pin messages**. Promosi admin yang dilakukan sebelum bot dimasukkan ke grup tidak dihitung oleh Telegram.
5. Kembali ke pane setup plugin dan konfirmasi grupnya.
6. Cek status plugin (bisa lewat helper `harness-tg-alias` di bawah):

   ```bash
   harness-tg-alias telegram-status
   ```

   Hasil yang sehat menunjukkan `telegram=ready` dan `daemon_running=True`.

### 3. Cara plugin menamai topik dan mengikuti rename

- Plugin membuat **satu topik per agen Herdr TUI**. Judul topik berbentuk `<label workspace> · <label tab / nama agen>` dari `Agent.Label()`.
- Status agen tercermin pada ikon topik. Perubahan judul dilakukan dengan `editForumTopic` pada topik yang sama, jadi **riwayat pesan di dalam topik tidak dihapus**.
- Kalau Anda menjalankan `herdr tab rename <tab_id> <nama>` di Herdr TUI, plugin menerima event `tab_renamed` dan memperbarui judul topik dalam waktu sekitar 4 detik (debounce 3 detik). Rename `agent.name` bisa menunggu siklus snapshot berkala (~15 detik).

### 4. Menghubungkan nama AI Harness (`herdr-app`) ke topik dengan `harness-tg-alias`

`harness-tg-alias` diperlukan hanya kalau nama koordinator/worker Anda dikelola di `herdr-app` (label `harness.alias` / `harness.name`) dan Anda ingin label tab di Herdr TUI ikut berubah supaya judul topik Telegram ikut berubah. Kalau Anda hanya memakai agen murni di Herdr TUI dan rename lewat `herdr tab rename`, Anda tidak butuh helper ini.

**Pasang helper:**

```bash
cd Mas_Wawan_Harness/integrations/telegram-alias   # dari root hasil git clone repo ini
mkdir -p "$HOME/.local/share/herdr-tg-alias-sync" "$HOME/.local/bin"
cp tg_alias_sync.py "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
chmod +x "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py"
ln -sfn "$HOME/.local/share/herdr-tg-alias-sync/tg_alias_sync.py" "$HOME/.local/bin/harness-tg-alias"

# Buat config.json dan mappings.json awal bila belum ada (tidak menimpa file lama)
harness-tg-alias init
```

File konfigurasi dibaca dari `~/.config/herdr-tg-alias-sync/config.json` dan `~/.config/herdr-tg-alias-sync/mappings.json`. Contoh isi bersih tersedia di `config.example.json` dan `mappings.example.json` dalam folder [`../integrations/telegram-alias/`](../integrations/telegram-alias/) (semua contoh binding `enabled: false`).

**Hubungkan terminal AI Harness ke tab Herdr TUI yang sudah ada** (ganti `TAB_ID_TUI_1` dengan `tab_id` asli dari `herdr tab list`, dan `t3x` dengan alamat terminal koordinator Anda di `hc ls`):

```bash
# Lihat dulu alamat terminal herdr-app dan daftar tab_id TUI
herdr tab list

# Bind koordinator di herdr-app (alamat contoh: t3x) ke sebuah tab TUI yang sudah ada.
# --terminal wajib, dan pilih TEPAT SATU dari --tab, --agent-name, atau --pane.
# bind langsung menyimpan binding ke mappings.json (tidak mengubah label TUI saat itu juga).
harness-tg-alias bind --terminal t3x --tab "TAB_ID_TUI_1" --alias "wawan"

# Contoh binding worker lewat pane_id:
harness-tg-alias bind --id worker-uji --terminal t9k --pane "PANE_ID_TUI_1" --alias "analisis"

# Lihat daftar binding dan rencana perubahan label (read-only):
harness-tg-alias list

# Pratinjau rencana tanpa mengubah apa pun (ini juga default kalau dijalankan tanpa argumen):
harness-tg-alias --dry-run
```

**Terapkan sekali atau jalankan watcher latar belakang:**

```bash
# Terapkan sekali secara idempoten (menulis label TUI sesuai mapping aktif)
harness-tg-alias --once

# Jalankan watcher di latar belakang (default interval 4 detik, minimal 2 detik)
harness-tg-alias start

# Cek status watcher
harness-tg-alias status

# Hentikan watcher
harness-tg-alias stop
```

Catatan perilaku penting:

- `bind` memvalidasi bahwa `--terminal` adalah terminal harness yang hidup (`harness.role` berupa `coordinator` atau `worker`) dan target TUI yang Anda sebut benar-benar ada di `herdr tab list` / `herdr agent list`. `bind` **tidak menerima `--dry-run`** (flag itu diabaikan oleh `bind`); selalu jalankan `harness-tg-alias --dry-run` setelah `bind` untuk melihat rencana sebelum menjalankan `--once`.
- Menjalankan `bind` ulang untuk `--terminal` yang sama (atau `--id` yang sama) memperbarui entri lama, tidak menambah duplikat.
- Dalam mode default `apply_mode: "tab"` dan `clear_agent_name: true`, helper mengganti label tab TUI dan mengosongkan `agent.name` kustom (`herdr agent rename <pane> --clear`) agar plugin resmi memakai `TabLabel` yang baru. Tab yang berisi lebih dari satu agen dilewati secara default pada mode `tab` supaya label agen lain tidak tertimpa. Helper menolak pane shell biasa sebagai sumber dan tidak pernah membuat tab atau pane baru.
- Opsi tambahan pada `bind`: `--workspace-label <label>` (atau `"keep"`/`"auto"`), `--herdr-session <nama_sesi>` bila memakai sesi Herdr TUI non-default, dan `--plugin-resync` untuk memicu resync plugin resmi setelah label berubah.
- Hapus satu binding dari `mappings.json` dengan `harness-tg-alias unbind --id <binding_id>` (contoh: `harness-tg-alias unbind --id worker-uji`). Perintah ini hanya menghapus entri mapping, tidak mengembalikan judul tab yang sudah terlanjur diganti.
- **Rollback judul tab:** untuk mengembalikan label tab TUI ke nama sebelum perubahan pertama kali oleh helper (snapshot disimpan di `~/.local/state/herdr-tg-alias-sync/snapshots/latest.json`), jalankan:

  ```bash
  # Lihat dulu rollback akan mengembalikan apa tanpa mengubah apa pun
  harness-tg-alias --rollback --dry-run

  # Rollback sungguhan; otomatis menghentikan watcher dulu agar tidak langsung menimpa balik
  harness-tg-alias --rollback
  ```

Alur lengkap perubahan nama pada Jalur B:

```mermaid
flowchart LR
  A["Anda menjalankan harness rename saat agen idle"] --> B["Label harness.alias atau harness.name di herdr-app berubah"]
  B --> C["harness-tg-alias watcher membaca label lewat hc"]
  C --> D["Label tab di Herdr TUI diganti"]
  D --> E["Plugin resmi menerima event tab_renamed"]
  E --> F["Judul topik Telegram diperbarui lewat editForumTopic tanpa menghapus riwayat"]
```
