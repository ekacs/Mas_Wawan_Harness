# herdr-tg-private: Bridge Telegram chat pribadi (tanpa grup)

**Language / Bahasa:** [English](README.en.md) · **Bahasa Indonesia**

Bridge kecil berbasis Python 3 standar (`bridge.py`) untuk mengendalikan Koordinator dan Workers AI Harness yang berjalan di `herdr-app` lewat **chat pribadi 1-on-1 di Telegram**. Tidak butuh grup, tidak memakai forum topics, dan tombolnya membaca langsung label `harness.alias` (koordinator) serta `harness.name` (worker) dari `herdr-app` lewat `hc`.

Panduan langkah demi langkah (setup token, tekan Start, contoh perintah, aturan saat agen `blocked`, rotasi token, dan solusi masalah umum) ada di:

- **[`docs/PANDUAN-TELEGRAM.md`](../../docs/PANDUAN-TELEGRAM.md)**: panduan praktis Bahasa Indonesia (baca bagian Jalur A).
- [`docs/TELEGRAM-INTEGRATION.md`](../../docs/TELEGRAM-INTEGRATION.md): penjelasan teknis Bahasa Inggris, arsitektur dua server, dan perbandingan dengan plugin resmi.

## Ringkas instalasi

```bash
./install.sh
herdr-tg-private setup
```

`install.sh` menyalin `bridge.py` ke `$HOME/.local/share/herdr-tg-private/`, membuat symlink `$HOME/.local/bin/herdr-tg-private`, memasang template unit [`herdr-tg-private.service`](./herdr-tg-private.service) (memakai `%h`, jadi portabel untuk semua user Linux dengan systemd) ke `$HOME/.config/systemd/user/`, lalu menjalankan `systemctl --user daemon-reload` dan `systemctl --user enable herdr-tg-private.service`.

Script ini tidak menimpa `~/.config/herdr-tg-private/config.json` milik Anda dan tidak menghentikan service yang sedang berjalan. Unit memakai `ConditionPathExists=%h/.config/herdr-tg-private/config.json`, sehingga service baru menyala setelah `herdr-tg-private setup` selesai memasangkan token.

Pastikan `$HOME/.local/bin` ada di `PATH` Anda.

## Perintah CLI

Subperintah yang tersedia: `setup`, `run`, `start`, `stop`, `restart`, `status`. Contoh:

```bash
herdr-tg-private status
herdr-tg-private restart
journalctl --user -u herdr-tg-private.service -n 50
```

Aturan keamanan utama:

- Satu token bot hanya boleh di-poll satu program. Jangan menyalakan bridge ini bersamaan dengan daemon plugin resmi `permgps.telegram-agents` atau poller lain pada token yang sama (akan terkena HTTP 409).
- Hanya pesan private dari `operator_user_id` dan `chat.id` yang terdaftar (`chat.type == "private"`) yang diproses. Pesan dari grup atau akun lain diabaikan.
- Token disimpan hanya di `config.json` (`0600` di folder `0700`) melalui input `getpass` saat `setup`. File `state.json` tidak menyimpan token.
- Cuplikan layar agen disaring dulu oleh penyaring rahasia sebelum dikirim ke Telegram.

## Variabel lingkungan opsional

Selain `HERDR_TG_PRIVATE_CONFIG_DIR`, `HERDR_TG_PRIVATE_STATE_DIR`, `HERDR_TG_PRIVATE_HC_BIN`, dan pengaturan path HTTP untuk pengujian, salinan di repo ini juga mendukung:

- `HERDR_TG_PRIVATE_APP_DIR` — folder instalasi `bridge.py` yang ditulis ke unit systemd saat `setup` (default `~/.local/share/herdr-tg-private`).
- `HERDR_TG_PRIVATE_EXPECTED_BOT_ID` — pin opsional untuk ID numerik bot saat konfirmasi `setup`. Kosong/default `0` memakai konfirmasi netral `Lanjut pairing bot ini? [Y/n] (Enter = ya): ` untuk semua bot.

## Menjalankan tes

Tes memakai Mock Telegram Bot API HTTP lokal, fake `hc`, dan PTY untuk memeriksa input `getpass`. Unit systemd yang diuji adalah unit transien ber-`pid` sendiri di direktori konfigurasi sementara; tes juga memeriksa bahwa unit produksi `herdr-tg-private.service` dan file `config.json` pengguna tidak berubah keadaan/PID/mtime-nya sebelum dan sesudah tes.

```bash
cd integrations/telegram-private
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```
