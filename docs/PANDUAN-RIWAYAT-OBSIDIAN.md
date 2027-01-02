# Panduan Riwayat Kerja ke Obsidian

**Language / Bahasa:** [English](OBSIDIAN-RIWAYAT.md) · **Bahasa Indonesia**

Fitur ini menulis catatan Markdown berisi riwayat sesi kerja Anda ke vault **Obsidian** secara otomatis tiap 15 menit. Riwayat disimpan secara berkelanjutan: entri lama tidak dihapus dan tidak ditimpa dari nol, sementara catatan pribadi Anda di luar blok bertanda tetap utuh.

Penjelasan teknis lengkap (skema tabel, merge, format biaya dan token, batas fitur) ada di [`OBSIDIAN-RIWAYAT.md`](./OBSIDIAN-RIWAYAT.md) (bahasa Inggris).

## Apa yang Anda lihat saat membuka catatan di Obsidian

Saat file target dibuka di Obsidian (mode Reading atau Live Preview), susunan dari atas ke bawah adalah:

1. **Frontmatter YAML** di paling atas (`tags`, `updated` dengan jam update terakhir, `file` nama berkas, dan key tambahan milik Anda kalau ada).
2. **Judul utama dan kotak info (`INTRO`)**: judul `# Riwayat Kerja & Penggunaan — Mas Wawan` diikuti kotak `> [!info] Tanggal & Waktu Update Terakhir`. Di dalamnya tertulis jam update terakhir WIB, jadwal update berikutnya, sesi paling awal yang tersimpan, serta jumlah entri tersimpan dari OpenCode dan Antigravity.
3. **`Ringkasan Status` (`STATUS`)**: tabel jumlah agen yang sedang hidup saat ini menurut status (`working`, `antri`, `idle`, `blocked`, `done`, `error`).
4. **`Tabel Riwayat Kerja Semua Workspace` (`LIVE`)**: daftar agen yang sedang aktif sekarang di `herdr-app` (workspace, peran, alias/nama, tugas yang dikerjakan, status, folder kerja). Bagian ini berubah mengikuti agen yang sedang hidup.
5. **`Riwayat Kerja Berkelanjutan — Kronologis Sesi` (`HISTORY`)**: tabel utama berisi riwayat sesi dari waktu paling awal di baris atas sampai yang terbaru di bawah. Ada satu kotak `> [!note] Cara kerja bagian ini` yang menjelaskan bahwa baris digabung berdasarkan ID sesi dan tidak dihapus walau sesinya sudah tidak ada di database aktif.
6. **`Tabel Legenda Indikator Status` (`LEGEND`)**: arti warna status (`🟡` bekerja, `🔵` antri, `⚪` idle, `🟠` menunggu konfirmasi/blocked, `🟢` selesai, `🔴` error).
7. **`Penggunaan Token, Biaya, dan Waktu` (`USAGE`)**: berisi tiga sub-tabel: total seluruh proyek, penggunaan per proyek, dan tabel keterangan metrik. Tabel ini dipisah dari tabel riwayat supaya rekap token dan biaya tidak mengubah urutan baris sesi.
8. **Penutup (`FOOTER`)**: garis mendatar dan catatan kecil bahwa file diperbarui otomatis tiap 15 menit.

### Sembilan kolom pada tabel riwayat utama

`Mulai (WIB)` · `ID Sesi` · `Judul / Tugas` · `Proyek` · `Folder` · `Agent / Model` · `Durasi Aktif` · `Token (rincian bucket)` · `Biaya`

Beberapa hal yang berguna saat membacanya:

- Di sel pertama terdapat komentar tersembunyi `<!--rk ...-->`. Di Reading View komentar ini tidak terlihat, tetapi exporter memakainya untuk mengenali sesi mana baris itu. **Jangan dihapus.**
- **Durasi Aktif** menghitung lama giliran kerja model (respon asisten), tidak menghitung waktu ketika Anda meninggalkan keyboard atau lama berpikir sebelum menjawab.
- Kolom **Token** menampilkan total exact di baris pertama dan rincian singkat bucket (`in`, `out`, `cache-baca`, `cache-tulis`, `nalar`) di baris kedua. Angka nol tidak ditampilkan pada rincian.
- Kolom **Biaya** untuk OpenCode berlabel `native` (diambil dari biaya yang dilaporkan provider di database OpenCode; model langganan seperti OpenCode Go tercatat `$0.00 native` walau token terpakai). Untuk Antigravity, angka `$` berlabel `≈... estimasi`: itu perbandingan tarif API referensi (`$2` per 1 juta token input, `$0.10` cache read, `$10` output per 1 juta), bukan tagihan kartu kredit, karena Antigravity memakai kuota langganan.

## Cara update tiap 15 menit dan perintah kontrol manual

Daemon bernama `harness-riwayat-export` berjalan di latar belakang lewat terminal terkelola Herdr berlabel `harness.riwayat_export=1`. Setelah dinyalakan, ia menulis sekali langsung saat start, lalu menulis pada pergantian kuartal jam: **`:00`, `:15`, `:30`, dan `:45`**.

Empat perintah yang valid untuk `harness riwayat-export` adalah `start`, `stop`, `once`, dan `status` (pastikan `~/.local/bin` ada di PATH Anda bila menjalankan dari shell yang baru dibuka):

```bash
# 1. Cek apakah daemon sedang berjalan, di alamat terminal apa, dan umur heartbeat-nya
harness riwayat-export status

# 2. Paksa tulis sekarang ke file target tanpa menghapus entri lama (aman dijalankan kapan saja)
harness riwayat-export once

# 3. Menyalakan daemon (atau me-restart resmi bila Anda baru mengedit script exporter / mengganti path target)
harness riwayat-export start

# 4. Menghentikan daemon latar belakang (catatan Markdown di vault TIDAK dihapus)
harness riwayat-export stop
```

**Cara membaca hasil `status` dan `once`:** keduanya mencetak satu baris JSON.

- Pada `status`, perhatikan `"running": true`. Status dianggap berjalan hanya kalau terminal berlabel `harness.riwayat_export=1` masih hidup **dan** umur file heartbeat (`~/.config/herdr-app/harness/.riwayat-export-heartbeat`, diperbarui tiap sekitar 2 detik) **kurang dari 40 detik** (`heartbeat_age_sec`). Periksa juga `"target_file"` — itulah path tempat file akan ditulis.
- Pada `once`, perhatikan `"ok": true`, `"file"` (path yang ditulis), `"history_entries"` (jumlah baris riwayat tersimpan setelah merge), `"history_earliest"`, `"history_oc"`, dan `"history_agy"`.

Menjalankan `harness riwayat-export once` aman terhadap riwayat lama dan aman terhadap catatan manual Anda di luar blok marker, tetapi `once` memang menulis ke file target (bukan dry-run). Untuk mencoba ke file lain di luar vault tanpa mengubah konfigurasi target, jalankan script Python-nya langsung dengan `--target`:

```bash
python3 ~/.config/herdr-app/mods/harness-panel/scripts/riwayat_exporter.py \
  --once \
  --target /tmp/uji-riwayat.md
```

Perintah `harness riwayat-export once` sendiri tidak punya opsi `--target`; ia selalu memakai path dari `export_target_path()`.

## Menulis catatan sendiri dengan aman

Aturannya sederhana: **tulis catatan Anda di luar pasangan penanda `HARNESS`**, atau di bagian `## Catatan Manual` yang Anda buat sendiri di bagian bawah catatan (setelah blok `FOOTER`). Anda juga boleh menaruh paragraf atau bagian `## ...` milik sendiri di antara blok-blok yang berbeda, asalkan tidak berada di antara satu pasang `BEGIN` dan `END` yang sama.

Tujuh pasang penanda yang dikelola exporter:

| Nama blok | Penanda awal | Penanda akhir |
|---|---|---|
| `INTRO` | `<!-- HARNESS:INTRO:BEGIN -->` | `<!-- HARNESS:INTRO:END -->` |
| `STATUS` | `<!-- HARNESS:STATUS:BEGIN -->` | `<!-- HARNESS:STATUS:END -->` |
| `LIVE` | `<!-- HARNESS:LIVE:BEGIN -->` | `<!-- HARNESS:LIVE:END -->` |
| `HISTORY` | `<!-- HARNESS:HISTORY:BEGIN -->` | `<!-- HARNESS:HISTORY:END -->` |
| `LEGEND` | `<!-- HARNESS:LEGEND:BEGIN -->` | `<!-- HARNESS:LEGEND:END -->` |
| `USAGE` | `<!-- HARNESS:USAGE:BEGIN -->` | `<!-- HARNESS:USAGE:END -->` |
| `FOOTER` | `<!-- HARNESS:FOOTER:BEGIN -->` | `<!-- HARNESS:FOOTER:END -->` |

Contoh penempatan catatan pribadi yang aman (blok `HARNESS` hanya diilustrasikan dengan penandanya, tanpa isi tabel):

```markdown
<!-- HARNESS:FOOTER:BEGIN -->
...isi otomatis footer...
<!-- HARNESS:FOOTER:END -->

## Catatan Saya Minggu Ini

- Jumat: demo ke klien, lanjutkan perbaikan integrasi pembayaran.
- Catatan hasil refaktor modul X ada di [[Catatan Refaktor X]].
```

Lima kesalahan yang bisa membuat data ganda atau tertimpa di Obsidian:

1. **Jangan menghapus atau mengedit komentar `<!-- HARNESS:...:BEGIN -->` / `END -->`** di tempatnya. Bila penanda `HISTORY` hilang, exporter memang memasukkan blok `HISTORY` baru (sehingga tulisan yang tadinya menempel tanpa penanda bisa terpisah). Penanda blok lain yang sengaja Anda hapus tidak dibuat ulang, jadi hapus penanda hanya bila Anda paham akibatnya.
2. **Jangan menghapus `<!--rk ...-->`** di awal sel pertama baris tabel riwayat. Tanpa kunci itu, baris tersebut diperlakukan sebagai baris yatim tanpa kunci sesi (tetap disimpan defensif, tetapi tidak lagi diperbarui otomatis dari database dan tidak ikut terkena deduplikasi kunci sesi).
3. **Jangan menempelkan kembali baris `<!-- HARNESS:...:BEGIN/END -->` di catatan pribadi Anda.** Pencarian blok menggunakan pola non-greedy dari `BEGIN` pertama ke `END` berikutnya; meniru penanda di tempat lain dapat membuat teks di luar blok ikut tertimpa. Gunakan judul `## Catatan Saya` biasa tanpa komentar `HARNESS`.
4. **Menghapus baris tabel secara manual memang diperbolehkan, dengan konsekuensi jelas:** bila sesi itu masih ada di database lokal OpenCode/Antigravity, barisnya akan muncul lagi pada tulis berikutnya karena masih terpindai segar. Baris yang dihapus manual dan sesinya sudah tidak ada di database tidak akan muncul lagi. Sebaliknya, sesi yang masih Anda simpan di tabel tetapi sudah dihapus dari database akan terus dipertahankan (tidak dihapus otomatis oleh exporter).
5. **Frontmatter YAML:** key `updated` dan `file` diperbarui di tempat. Anda boleh mengubah `tags` atau menambah key lain (misalnya `cssclasses` atau `alias`); key milik Anda tidak dihapus. Kalau file Anda belum punya frontmatter sama sekali, frontmatter standar akan disisipkan di bagian paling atas.

### Bagaimana dengan file lama tanpa penanda?

Bila Anda mengarahkan exporter ke file `.md` lama yang belum punya penanda `HARNESS:` sama sekali, pada tulis pertama exporter melakukan **migrasi satu kali**:

- File ditulis ulang menjadi frontmatter standar plus ketujuh blok `HARNESS` lengkap.
- Bagian `## ...` milik Anda yang bukan bagian bawaan lama (`Ringkasan Status`, `Tabel Riwayat Kerja Semua Workspace`, `Tabel Legenda`, `Penggunaan Token`) dipindahkan utuh ke bagian `## Catatan Manual / Tambahan (Dipertahankan dari Berkas Lama)` di bagian bawah, di luar semua penanda.
- **Catatan penting soal tabel lama:** baris-baris tabel pada file lama tanpa penanda tidak disalin satu per satu ke dalam `HISTORY` baru. `HISTORY` dibangun dari hasil pindaian database terkini. Jadi bila file lama Anda berisi tabel penting yang belum tercatat di database, salin dulu file tersebut sebagai cadangan atau letakkan isinya di bagian catatan manual sebelum membiarkan exporter menulis ke sana.

## Mengarahkan ekspor ke file atau vault Obsidian lain

File konfigurasi tujuan dibaca dari:

```text
~/.config/herdr-app/harness/export-target.txt
```

**Format isi yang persis:** satu baris berisi path lengkap (absolut) ke file `.md` tujuan, tanpa label, tanpa tanda kutip pembungkus, dan tanpa baris kedua. Kode di `harness.py` membaca `read_text().strip()` lalu `Path(...).expanduser()`. Bila Anda menulis dua baris, baris kedua akan ikut menjadi bagian dari nama file yang tidak valid. Bila file tidak ada atau kosong, default-nya adalah `~/Riwayat_Kerja_Mas_Wawan.md` (`~/` mengacu ke home user Anda).

Contoh isi `export-target.txt` yang benar (ganti dengan path vault Anda):

```text
/home/user/VaultKerja/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md
```

**Urutan aman memindahkan target ke vault lain:**

1. Pastikan folder vault tujuan sudah ada dan Anda sudah membukanya di Obsidian. Cek dari terminal dengan `ls` pada folder induknya.
2. Hentikan daemon lama supaya tidak sempat menulis ke path lama di tengah pemindahan:

   ```bash
   harness riwayat-export stop
   ```

3. Tulis path baru ke `export-target.txt`:

   ```bash
   mkdir -p "$HOME/.config/herdr-app/harness"
   printf '%s\n' "$HOME/VaultKerja/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md" \
     > "$HOME/.config/herdr-app/harness/export-target.txt"
   cat "$HOME/.config/herdr-app/harness/export-target.txt"
   ```

4. Periksa ulang hasil `cat` di atas (pastikan persis satu baris path yang Anda inginkan, tanpa salah ketik nama folder). Lalu jalankan tulis uji sekali dan cocokkan field `"file"` serta `"history_entries"` pada output JSON:

   ```bash
   harness riwayat-export once
   ```

5. Setelah yakin file tujuan benar dan isinya sesuai, nyalakan kembali daemon (ingat: daemon yang sedang berjalan tidak membaca ulang `export-target.txt` di tengah jalan; restart lewat `start` memang diperlukan agar `--target` barunya dipakai):

   ```bash
   harness riwayat-export start
   harness riwayat-export status
   ```

**Risiko bila path salah ketik:** exporter membuat folder induk otomatis (`mkdir(parents=True, exist_ok=True)`) dan langsung membuat file baru di sana. Jadi salah ketik satu huruf nama folder vault tidak akan memunculkan error — justru membuat folder baru di luar vault dan note Anda di vault lama berhenti diperbarui. Itulah alasan langkah 3 (`cat`) dan langkah 4 (mencocokkan `"file"` pada `once`) jangan dilewati. File lama di path sebelumnya tidak dihapus oleh perpindahan ini; silakan hapus manual nanti kalau sudah tidak diperlukan.

Kalau Anda ingin meneruskan riwayat yang sudah terkumpul di file lama ke file baru (termasuk baris retensi yang sumber datanya sudah hilang dari DB), salin file lama itu ke lokasi baru sebelum menjalankan `once` pada langkah 4:

```bash
cp /path/lama/Riwayat_Kerja_Mas_Wawan.md "$HOME/VaultKerja/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md"
```

### Membuka catatan lewat tautan Obsidian (`obsidian://`)

Format tautan Obsidian memakai **nama vault** dan **path relatif di dalam vault** tanpa ekstensi `.md`, dengan karakter URL di-encode (`/` menjadi `%2F`):

```text
obsidian://open?vault=<nama-vault>&file=0-RIWAYAT_AI_HARNESS%2FRiwayat_Kerja_Mas_Wawan
```

Contoh konkret dari setup penulis: nama vault `obsidian-ekacs` dan file `0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md` di dalam vault tersebut, sehingga URI-nya:

```text
obsidian://open?vault=obsidian-ekacs&file=0-RIWAYAT_AI_HARNESS%2FRiwayat_Kerja_Mas_Wawan
```

Agar tidak salah meng-encode spasi atau karakter lain pada nama folder vault Anda, buat URI-nya dengan Python ini lalu salin hasilnya ke browser atau buka dengan `xdg-open`:

```bash
python3 - <<'PY'
from pathlib import Path
from urllib.parse import quote

vault_dir = Path.home() / "VaultKerja"  # ganti dengan path folder vault Obsidian Anda
note_file = vault_dir / "0-RIWAYAT_AI_HARNESS" / "Riwayat_Kerja_Mas_Wawan.md"
rel = str(note_file.relative_to(vault_dir).with_suffix(""))
print(f"obsidian://open?vault={quote(vault_dir.name)}&file={quote(rel)}")
PY
```

## Penanda blok dan tarif referensi teknis

File yang dikelola exporter memakai tujuh pasangan penanda HTML (`<!-- HARNESS:NAMA:BEGIN -->` ... `<!-- HARNESS:NAMA:END -->`) sesuai urutan baku:

| Nama penanda | Isi bagian |
| --- | --- |
| `HARNESS:INTRO` | Judul utama catatan dan callout `> [!info]` waktu update terakhir |
| `HARNESS:STATUS` | Ringkasan jumlah agen per status (`## Ringkasan Status`) |
| `HARNESS:LIVE` | Tabel kerja semua workspace yang sedang berjalan (`## Tabel Riwayat Kerja Semua Workspace`) |
| `HARNESS:HISTORY` | Tabel riwayat sesi kumulatif 9 kolom (`## Riwayat Kerja Berkelanjutan — Kronologis Sesi`), dengan kunci `<!--rk KEY START_MS-->` di kolom pertama |
| `HARNESS:LEGEND` | Legenda warna dan arti status (`## Tabel Legenda Indikator Status`) |
| `HARNESS:USAGE` | Rekap token, biaya, dan waktu aktif per proyek dan keseluruhan (`## Penggunaan Token, Biaya, dan Waktu`) |
| `HARNESS:FOOTER` | Penutup catatan dan penjelasan sumber data |

Aturan perhitungan angka yang dipakai tabel `USAGE`:

- Biaya OpenCode (`$ ... native`) diambil dari kolom `session_v2.cost` yang dilaporkan provider. Model dengan kuota langganan (seperti OpenCode Go) bisa bernilai `$0.00`.
- Estimasi Referensi OpenCode (baris `Estimasi Referensi OpenCode ($)` dan sel `≈$ estimasi` pada riwayat sesi OC) dihitung per model dari tabel `OC_REF_RATES` di `usage_stats.py`, snapshot 2027-01-02 dari `https://models.dev/api.json` — katalog harga yang juga dipakai OpenCode untuk angka $ di OpenCode Console. Contoh `opencode-go/kimi-k3.2-flash`: input `$0.30` / output `$1.20` / cache read `$0.006` / cache write `$0.30` per 1 juta token, dengan reasoning dihargai sebagai output; model gratis seperti `opencode/crux-alpha-free` tarifnya nol. Model yang belum ada di tabel tetap dihitung tokennya dan muncul sebagai callout peringatan, bukan dihitung diam-diam nol dolar.
- Estimasi Antigravity (`≈$ ... estimasi`) memakai tarif referensi per 1 juta token: `$2.00` untuk input (`AGY_REF_IN=2.0`), `$0.10` untuk cache read (`AGY_REF_CR=0.10`), dan `$10.00` untuk output (`AGY_REF_OUT=10.0`). Angka ini adalah pembanding tarif API untuk kuota langganan, bukan tagihan kartu kredit.
- Baris token `USAGE` terpisah per sumber: `Total Token Gabungan (OpenCode + Antigravity)` = `Total Token OpenCode` + `Total Token Antigravity`, dengan rincian bucket OpenCode di bawah judulnya sendiri. Baris biaya ikut terpisah: `Total Estimasi Referensi ($)` = OC + AGY, dan `Total Biaya ($) (Native + Estimasi Referensi)` = native + total referensi.
- Kolom Token Total menjumlahkan input + output + reasoning (nalar) + cache read + cache write, jadi token reasoning tidak dihitung dua kali.

### Perbandingan dengan OpenCode Console

Angka $ referensi di blok `USAGE` memakai tarif models.dev yang sama dengan OpenCode Console, jadi nilainya setara dengan angka $ di Console: ketika Console menampilkan `$4.73` untuk akun, biaya referensi lokal dari tarif yang sama keluar selisihnya dalam hitungan sen. Angka itu pembanding harga API, bukan tagihan tambahan di luar paket langganan; biaya native tetap `$0.00` pada model langganan seperti OpenCode Go.

Total token lokal bisa lebih kecil daripada angka Console (misalnya 178.2 juta token). Data OpenCode lokal di mesin ini baru dimulai dari sesi tersimpan pertama, 31 Desember 2026, sedangkan Console mencakup periode tagihan akun, perangkat lain di akun yang sama, dan permintaan sisi server yang masih berjalan. Selisih token itu hampir seluruhnya cache read yang tarifnya `$0.006` per juta, sehingga total dolar tetap cocok meski total token berbeda. Callout `> [!info]` di bawah tabel total menyebut ringkasan hal ini.

## Blok dari alat lain pada catatan yang sama

Exporter hanya mengganti isi di dalam pasangan penanda `HARNESS:*` miliknya sendiri. Teks dan blok lain di luar pasangan itu dibiarkan utuh.

Contohnya, skrip lokal status Herdr TUI dapat menulis blok sendiri `<!-- HERDR_TUI:STATUS:BEGIN -->` ... `<!-- HERDR_TUI:STATUS:END -->` (bagian `## Status Live Herdr TUI`) pada file catatan yang sama. Karena blok itu berada di luar penanda `HARNESS:*`, `riwayat_exporter.py` tidak pernah mengubah atau menghapusnya. Di mesin ini blok itu ditulis oleh timer systemd user `herdr-tui-riwayat.timer` (tiap 60 detik, menjalankan `tui_riwayat_status.py`); dua penulis hanya menyentuh pasangan penandanya masing-masing, jadi satu putaran tidak pernah menghapus blok yang lain. Taruh blok tambahan atau catatan manual di atas `<!-- HARNESS:INTRO:BEGIN -->` atau di bawah `<!-- HARNESS:FOOTER:END -->`, dan jangan menyisipkan penanda dari alat lain ke dalam salah satu pasangan `HARNESS:*`.

## Batas fitur dan bacaan angka biaya

- Sumber riwayat hanya **OpenCode** (`~/.local/share/opencode/opencode.db`, tabel `session_v2` dan `session_message`) dan **Antigravity** (`~/.gemini/antigravity-cli/conversations/*.db` dengan `step_type=15` dan `conversation_summaries.db`), dibaca **read-only** (`mode=ro`). Percakapan Claude Code tidak ikut terbaca oleh exporter ini.
- Yang dicatat adalah metadata sesi (waktu mulai, judul, proyek/folder, agen/model, durasi aktif, jumlah token, dan biaya), bukan salinan seluruh isi percakapan prompt-jawaban. Untuk membaca ulang isi diskusi lengkap, buka sesi tersebut di aplikasi/CLI masing-masing.
- Baris lama yang sumber DB-nya sudah dihapus atau dibersihkan akan **terus disimpan** di tabel. Ini disengaja sebagai jurnal kerja, dengan konsekuensi entri yang ternyata tidak ingin Anda simpan juga harus dihapus manual barisnya (lihat aturan di atas bahwa baris yang DB-nya sudah hilang tidak akan muncul ulang setelah Anda hapus).
- Angka biaya perlu dibaca sesuai labelnya: `$ native` dari kolom `cost` provider OpenCode (bisa `$0.00` pada model langganan), estimasi referensi OpenCode dari tarif models.dev per model, dan estimasi referensi Antigravity dari tarif `$2 / $0,10 / $10` per juta token — ketiganya pembanding harga API, bukan tagihan kartu kredit. Tabel `USAGE` memisahkan `Biaya Native ($)`, `Total Estimasi Referensi ($)`, dan `Total Biaya ($) (Native + Estimasi Referensi)`.
- Selisih pembulatan kecil bisa muncul bila Anda menjumlahkan angka tampilan di tabel secara manual: mata uang memakai 4 angka desimal di bawah `$1`, 3 angka desimal di bawah `$100`, dan 2 angka desimal di atasnya; rincian token memakai singkatan satuan pendek; durasi baris dibulatkan ke menit sementara rekap total memakai format hari/jam/menit. Gunakan angka pada tabel total untuk keperluan rekap, bukan menjumlahkan teks sel yang sudah dibulatkan.
