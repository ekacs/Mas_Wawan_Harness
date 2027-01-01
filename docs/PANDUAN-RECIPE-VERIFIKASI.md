# Panduan Verifikasi Mas_Wawan_Harness (Bahasa Indonesia)

**Language / Bahasa:** [English (RECIPE.md)](../RECIPE.md) · **Bahasa Indonesia**

Halaman ini adalah pendamping berbahasa Indonesia untuk berkas resep agen [`RECIPE.md`](../RECIPE.md). `RECIPE.md` tetap menjadi sumber utama berbahasa Inggris yang diberikan kepada agen pembuat kode supaya setiap perintah, path, dan string literal cocok persis dengan kode sumber. Semua blok perintah di halaman ini disalin persis (verbatim) dari bagian integrasi opsional di `RECIPE.md`, sehingga perintahnya sama di kedua bahasa.

Catatan struktur berkas: `RECIPE.md` saat ini memuat dua salinan blok dasar yang nyaris sama (`## What you see` sampai `## Done when`), dengan daftar `Done when` lengkap bernomor 1 sampai 11 berada di salinan kedua di bagian akhir. Panduan ini menjelaskan cara memeriksa pemasangan dengan aman tanpa mengulang struktur ganda tersebut. Untuk gambaran umum fitur, baca [`README.id.md`](../README.id.md).

## Aturan keamanan sebelum menjalankan apa pun

1. **Token bot hanya diketik oleh manusia.** Agen AI tidak boleh meminta token ditempel ke chat, tidak boleh mengarang token, tidak boleh menuliskannya ke `~/.config/herdr-tg-private/config.json`, dan tidak boleh menyalurkannya lewat pipe ke `setup` atau `run`. Agen juga tidak boleh membaca, menyalin, atau menampilkan isi `config.json` (`herdr-tg-private status` dan `stat` sudah cukup untuk memeriksa izin file tanpa membocorkan token).
2. **Jangan mengganggu layanan yang sedang berjalan milik pengguna.** Jangan menjalankan `herdr-tg-private stop`, `restart`, atau `setup` pada bot produksi yang sudah terpasang. Jangan menjalankan `harness riwayat-export start`, `stop`, atau `once` ke file vault asli pengguna kecuali pengguna meminta tindakan itu secara eksplisit saat itu juga.
3. **Penulisan di luar folder kerja butuh izin pengguna.** `install.sh` menulis ke `$HOME/.local/share/...`, `$HOME/.local/bin/...`, dan `$HOME/.config/systemd/user/...`. Pengaturan Obsidian menulis `export-target.txt` di `~/.config/herdr-app/harness/` dan menulis catatan di dalam vault pengguna. Sebutkan path persis yang akan ditulis dan minta persetujuan terlebih dahulu.
4. **Satu token bot, satu poller.** Jangan pernah menjalankan `herdr-tg-private` bersama daemon plugin resmi `permgps.telegram-agents` (atau poller kedua mana pun) pada token yang sama. Pakai dua bot berbeda untuk Jalur A dan Jalur B.
5. **Cek 1 sampai 9 tetap berlaku.** Bagian ini bersifat tambahan dan tidak menggantikan atau melonggarkan pemeriksaan dasar pada `RECIPE.md`. Tidak ada daemon integrasi yang menyala otomatis dari layout.

## 1. Cek lokal tanpa efek samping pada salinan repositori

Jalankan dari folder utama hasil clone repositori. Blok ini hanya memakai folder sementara dan tidak mengubah konfigurasi, layanan, atau catatan vault milik pengguna:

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

## 2. Uji `install.sh` dengan `HOME` palsu

Blok berikut membuktikan `install.sh` bersifat idempoten (aman dijalankan berulang) dan tidak menimpa `config.json` yang sudah ada. Semua file ditulis ke `HOME` sementara di `/tmp` dengan `systemctl` tiruan:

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

## 3. Pemasangan Jalur A Telegram dan setup token oleh manusia

Setelah Anda memberi tahu isi `install.sh` kepada pengguna dan mendapat izinnya, jalankan dari folder `integrations/telegram-private`:

```bash
cd integrations/telegram-private
./install.sh
```

Selanjutnya, **serahkan proses ke manusia di terminal interaktif yang terlihat**. Agen tidak menjalankan `setup` atas nama pengguna dan tidak mengetik token. Instruksi untuk manusia:

1. Buka terminal biasa di komputer lalu jalankan `herdr-tg-private setup` (bila belum ada di `PATH`, jalankan `$HOME/.local/bin/herdr-tg-private setup`).
2. Ketik token bot dari `@BotFather` pada prompt tersembunyi `Bot token dari @BotFather (huruf tidak terlihat): ` lalu tekan Enter. Huruf token tidak tampil di layar karena memakai `getpass`.
3. Periksa `@username` dan ID numerik bot yang ditampilkan, lalu tekan Enter pada prompt `Lanjut pairing bot ini? [Y/n] (Enter = ya): ` (atau ketik `n` bila ternyata salah bot).
4. Buka tautan `https://t.me/<bot_username>` yang dicetak (di HP maupun desktop), lalu tekan **Start** pada chat pribadi bot dalam waktu 10 menit.
5. Pastikan satu pesan sambutan berisi tombol alias agen masuk ke Telegram dan terminal mencetak `Service herdr-tg-private berjalan di background. Selesai!`.

Sesudah manusia menyelesaikan langkah itu, agen boleh menjalankan verifikasi read-only berikut (jangan pernah menampilkan isi `config.json`):

```bash
herdr-tg-private status
stat -c '%a %n' "$HOME/.config/herdr-tg-private" \
  "$HOME/.config/herdr-tg-private/config.json" \
  "$HOME/.local/state/herdr-tg-private/state.json"
systemctl --user is-enabled herdr-tg-private.service
systemctl --user is-active herdr-tg-private.service
journalctl --user -u herdr-tg-private.service -n 20 --no-pager
```

Hasil yang diharapkan:

- `herdr-tg-private status` keluar dengan kode `0` dan mencetak `config.json: ADA (... permission 0600)`, `token: <tersimpan>` (placeholder teks, bukan token asli), `systemctl is-enabled: enabled`, `systemctl is-active:  active`, serta `state.json: ada (permission 0600, tanpa token)`.
- `stat` menunjukkan izin `700` untuk folder `~/.config/herdr-tg-private` dan `600` untuk `config.json` serta `state.json`.
- Unit di `~/.config/systemd/user/herdr-tg-private.service` memakai `%h/.local/share/herdr-tg-private/bridge.py` pada `ExecStart` dan tetap memiliki `ConditionPathExists=%h/.config/herdr-tg-private/config.json`.
- Bila status menunjukkan layanan gagal dengan kode keluar `78` dan log memuat HTTP 401/404, token sudah dicabut atau tidak berlaku. Manusia perlu merotasi token lewat `@BotFather` (`/revoke` atau `/token`) lalu menjalankan ulang `herdr-tg-private setup` sendiri. Systemd memang sengaja tidak me-restart otomatis kode keluar `78` (`RestartPreventExitStatus=78`).

Untuk **Jalur B** (`permgps.telegram-agents` di Herdr TUI dan opsional `harness-tg-alias`), ikuti [`docs/PANDUAN-TELEGRAM.md`](./PANDUAN-TELEGRAM.md) (penjelasan teknis English ada di [`docs/TELEGRAM-INTEGRATION.md`](./TELEGRAM-INTEGRATION.md)). Agen tidak boleh menjalankan `harness-tg-alias bind`, `--once`, `start`, atau `--rollback` pada tab TUI live milik pengguna tanpa instruksi eksplisit yang menyebut terminal sumber dan `tab_id`/`pane_id` target.

## 4. Verifikasi ekspor riwayat kumulatif ke Obsidian

Selalu mulai dengan pre-check **read-only** untuk mengetahui file target yang akan dipakai, sebelum menulis apa pun:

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

Setelah path terlihat, pilih salah satu dari dua jalur verifikasi berikut.

### Jalur C1: sandbox `/tmp` yang aman (pilihan default untuk agen)

Blok berikut membersihkan dirinya sendiri setelah selesai. Ia hanya menulis file sementara di `/tmp`, menjalankan dua kali penulisan berurutan (pembuatan awal lalu upsert kumulatif), memeriksa ketujuh pasangan penanda `HARNESS`, memeriksa `history_entries` beserta keunikan dan superset kunci, dan memastikan catatan manual di luar semua penanda tetap utuh:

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

Catatan tambahan yang perlu diketahui: saat dijalankan, `riwayat_exporter.py --once` juga memperbarui waktu pada file heartbeat exporter (`~/.config/herdr-app/harness/.riwayat-export-heartbeat`), yang memang sudah ditulis ulang terus-menerus oleh daemon live. File vault asli, isi `export-target.txt`, dan keadaan daemon pengguna tidak berubah karena target yang dipakai sandbox adalah file `/tmp`.

### Jalur C2: menulis ke vault Obsidian asli pengguna (hanya dengan konfirmasi eksplisit)

Konfirmasikan dulu kepada pengguna folder vault dan nama file target persisnya (di luar folder repositori atau folder kerja). Baru kemudian:

1. Periksa apakah daemon sedang berjalan (`harness riwayat-export status` bersifat read-only). Bila daemon milik pengaturan pengguna sudah berjalan, beri tahu pengguna sebelum me-restart-nya.
2. Setelah dikonfirmasi, tulis satu baris path absolut ke `~/.config/herdr-app/harness/export-target.txt` (contoh perintahnya ada di [`README.id.md`](../README.id.md) bagian *Opsional: ekspor riwayat ke Obsidian*), lalu jalankan `cat` untuk memastikan isinya tepat satu baris tanpa salah ketik.
3. Jalankan `harness riwayat-export once` satu kali. Pastikan keluaran JSON berisi `ok` bernilai `true`, `file` sesuai path yang dikonfirmasi, dan `history_entries >= 1` (dengan asumsi ada minimal satu sesi OpenCode atau Antigravity di database lokal pengguna).
4. Pastikan ketujuh pasangan penanda `HARNESS` masing-masing muncul tepat satu kali di file itu. Minta pengguna menambahkan catatan manual di luar penanda lewat Obsidian (atau tambahkan hanya dengan izin), lalu jalankan `harness riwayat-export start` diikuti `harness riwayat-export status` untuk memastikan `"running": true` pada siklus 15 menit berikutnya.
5. Jangan pernah menghapus file ekspor lama milik pengguna atas inisiatif sendiri ketika memindahkan target. Biarkan file lama tetap ada dan serahkan keputusan menghapusnya kepada pengguna.

Panduan konsep dan aturan penanda selengkapnya tersedia di [`docs/PANDUAN-RIWAYAT-OBSIDIAN.md`](./PANDUAN-RIWAYAT-OBSIDIAN.md) (Bahasa Indonesia) dan [`docs/OBSIDIAN-RIWAYAT.md`](./OBSIDIAN-RIWAYAT.md) (English teknis).
