#!/usr/bin/env python3
"""riwayat_exporter.py — menulis isi menu Riwayat panel AI Harness ke catatan Obsidian.

Target default:
  Isi file <APP_HOME>/harness/export-target.txt bila ada, atau ~/Riwayat_Kerja_Mas_Wawan.md.
  Bisa dioverride lewat opsi CLI --target <path>.

- Ditulis atomik (file .tmp lalu os.replace) supaya aman untuk file watcher Obsidian.
- Berisi tanggal & waktu update, ringkasan status, tabel riwayat kerja semua workspace
  (koordinator dan worker), serta tabel legenda indikator.
- Mode layanan: langsung menulis sekali, lalu memperbarui setiap 15 menit tepat pada menit
  :00, :15, :30, dan :45 menurut jam lokal.
"""

import argparse
import datetime as dt
import json
import os
import re
import signal
import sys
sys.dont_write_bytecode = True
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness  # noqa: E402
import usage_stats  # noqa: E402

def default_target_file():
    cfg = harness.APP_HOME / "harness" / "export-target.txt"
    try:
        if cfg.exists():
            s = cfg.read_text(encoding="utf-8").strip()
            if s:
                return Path(s).expanduser()
    except Exception:
        pass
    return Path.home() / "Riwayat_Kerja_Mas_Wawan.md"


TARGET_FILE = default_target_file()
TARGET_DIR = TARGET_FILE.parent
HB_FILE = harness.APP_HOME / "harness" / ".riwayat-export-heartbeat"

INTERVAL_SEC = 15 * 60  # 15 menit

STATUS_INFO = {
    "working": ("🟡 Sedang bekerja", "working"),
    "antri": ("🔵 Antri", "antri"),
    "idle": ("⚪ Idle", "idle"),
    "blocked": ("🟠 Menunggu konfirmasi", "blocked"),
    "done": ("🟢 Selesai", "done"),
    "error": ("🔴 Error", "error"),
}

HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]


def status_meta(raw):
    s = raw if raw in ("working", "antri", "idle", "blocked", "done", "error") else "idle"
    if s == "blocked":
        label, _ = STATUS_INFO["blocked"]
        return label, "blocked"
    label, _ = STATUS_INFO[s]
    return label, s


def fmt_cell(text, max_len=160):
    s = "" if text is None else str(text)
    s = s.replace("`", "'")
    s = re.sub(r"\s+", " ", s).strip()
    # Hilangkan tag <hc ...> wrapper bila terbawa dari judul yang tidak relevan
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    s = s.replace("|", "\\|")
    return s or "-"


def fmt_path_cell(path):
    if not path:
        return "-"
    p = str(path).replace("`", "'").replace("|", "\\|").replace("\n", " ")
    return f"`{p}`"


def fmt_int(n):
    return f"{int(round(float(n or 0))):,}".replace(",", ".")


def fmt_usd(x):
    x = float(x or 0)
    if x >= 100:
        return f"${x:.2f}"
    if x >= 1:
        return f"${x:.3f}"
    if x > 0:
        return f"${x:.4f}"
    return "$0.00"


def fmt_dur(ms):
    total_min = int(max(0, float(ms or 0)) // 60000)
    d = total_min // 1440
    h = (total_min % 1440) // 60
    m = total_min % 60
    return f"{d} hari {h} jam {m} menit"


def compute_usage():
    buckets = {}
    try:
        usage_stats.collect_opencode(buckets)
    except Exception:
        pass
    try:
        usage_stats.collect_antigravity(buckets)
    except Exception:
        pass
    return usage_stats.finalize_buckets(buckets)


def base_name(p):
    if not p:
        return ""
    s = p.rstrip("/")
    return s.split("/")[-1] or s or "/"


def fmt_datetime_id(now):
    hari = HARI_ID[now.weekday()]
    tgl = f"{hari}, {now.day} {BULAN_ID[now.month]} {now.year}"
    jam = now.strftime("%H:%M:%S")
    tz = now.strftime("%z") or "+0700"
    tz_fmt = f"{tz[:3]}:{tz[3:]}" if len(tz) == 5 else tz
    return tgl, jam, f"{now.strftime('%Y-%m-%d %H:%M:%S')} (UTC{tz_fmt})"


def next_boundary_ts(now_ts, interval_sec=INTERVAL_SEC):
    # Tepat pada kelipatan interval (untuk 900s: menit :00, :15, :30, :45)
    cur = int(now_ts // interval_sec)
    nxt = (cur + 1) * interval_sec
    if nxt <= now_ts:
        nxt += interval_sec
    return nxt


def build_markdown():
    now = dt.datetime.now().astimezone()
    tgl_str, jam_str, full_iso_local = fmt_datetime_id(now)

    # Ambil data live dari Herdr & hc (sama sumbernya dengan mod hPanel Riwayat)
    ls = harness.run_cmd(["herdr-app", "ls"], json_out=True)
    spaces_ls = ls.get("spaces", [])

    all_term_entries = []
    for s in spaces_ls:
        for t in s.get("tabs", []):
            for term in t.get("terminals", []):
                all_term_entries.append(term)
    addrs = [t["terminal"] for t in all_term_entries if t.get("terminal")]
    infos = harness.hc_get_many(addrs)

    # Sub-agen live per parent dari hc ls
    hc_live = harness.hc_ls()
    sub_counts = {}
    for t in hc_live:
        p = t.get("parent")
        if p and t.get("state") == "live":
            sub_counts[p] = sub_counts.get(p, 0) + 1

    # Worker antri sesuai aturan yang sama dengan menu Riwayat
    antri_set = set(usage_stats.compute_antri_workers())

    def status_of_addr(addr):
        d = infos.get(addr) or {}
        st = d.get("status")
        if isinstance(st, dict):
            return st.get("state") or "idle", st.get("title") or d.get("title") or ""
        if isinstance(st, str) and st:
            return st, d.get("title") or ""
        return "idle", d.get("title") or ""

    def effective_state(raw_st, addr):
        s = raw_st if raw_st in ("working", "blocked", "done", "idle", "error") else "idle"
        if s in ("error", "blocked", "working"):
            return s
        if addr in antri_set:
            return "antri"
        return s

    # Kelompokkan koordinator dan worker per space
    space_blocks = []
    total_counts = {"working": 0, "antri": 0, "idle": 0, "blocked": 0, "done": 0, "error": 0}
    coord_count = 0
    worker_count = 0

    for sp in spaces_ls:
        sid = sp["id"]
        coord_term = None
        workers = []
        # Kumpulkan terminal di space ini (semua tab)
        space_terms = []
        for t in sp.get("tabs", []):
            for term in t.get("terminals", []):
                space_terms.append(term)
        for term in space_terms:
            a = term.get("terminal")
            if not a:
                continue
            d = infos.get(a)
            if not d or d.get("state") != "live":
                continue
            labels = d.get("labels") or {}
            role = labels.get("harness.role")
            hspace = labels.get("harness.space") or labels.get("herdr.space")
            if hspace != sid:
                continue
            if role == "coordinator" and coord_term is None:
                coord_term = d
            elif role == "worker":
                slot_raw = labels.get("harness.slot") or "999"
                try:
                    slot_n = int(slot_raw)
                except ValueError:
                    slot_n = 999
                workers.append((slot_n, a, d, labels))
        workers.sort(key=lambda x: (x[0], x[1]))

        if not coord_term and not workers:
            continue

        # Direktori proyek (mengikuti logika menu Riwayat)
        proj_dir = ""
        if coord_term:
            proj_dir = (coord_term.get("foreground") or {}).get("cwd") or coord_term.get("cwd") or ""
        if not proj_dir and workers:
            proj_dir = (workers[0][2].get("foreground") or {}).get("cwd") or workers[0][2].get("cwd") or ""
        if not proj_dir:
            proj_dir = sp.get("folder") or ""

        pname = base_name(proj_dir) or sp.get("name") or sid[:8]
        sname = sp.get("name") or ""
        pname_disp = f"{pname} ({sname})" if sname and sname != pname else pname

        block_rows = []
        if coord_term:
            ca = coord_term.get("address")
            raw_st, ctitle = status_of_addr(ca)
            c_state = effective_state(raw_st, ca)
            lbl_c, _ = status_meta(c_state)
            total_counts[c_state] = total_counts.get(c_state, 0) + 1
            coord_count += 1
            clabels = coord_term.get("labels") or {}
            calias = clabels.get("harness.alias") or ca
            cprog = (coord_term.get("status") or {}).get("app") if isinstance(coord_term.get("status"), dict) else None
            cagent = f"{calias} ({cprog})" if cprog else str(calias)
            cdir = (coord_term.get("foreground") or {}).get("cwd") or coord_term.get("cwd") or proj_dir
            ctask = ctitle or "Mengkoordinasikan workspace"
            block_rows.append(
                f"| {fmt_cell(pname_disp, 60)} | Koordinator | {fmt_cell(cagent, 50)} | {fmt_cell(ctask, 140)} | {lbl_c} | {fmt_path_cell(cdir)} |"
            )

        for slot_n, wa, wd, wlabels in workers:
            raw_w, _ = status_of_addr(wa)
            w_state = effective_state(raw_w, wa)
            lbl_w, _ = status_meta(w_state)
            total_counts[w_state] = total_counts.get(w_state, 0) + 1
            worker_count += 1
            slot_disp = f"W{slot_n}" if slot_n != 999 else "W?"
            wtask = wlabels.get("harness.task") or wd.get("title") or "Worker"
            sc = sub_counts.get(wa, 0)
            wagent = wa + (f" ({sc} sub-agen)" if sc else "")
            wdir = (wd.get("foreground") or {}).get("cwd") or wd.get("cwd") or proj_dir
            block_rows.append(
                f"| {fmt_cell(pname_disp, 60)} | Worker {slot_disp} | {fmt_cell(wagent, 50)} | {fmt_cell(wtask, 140)} | {lbl_w} | {fmt_path_cell(wdir)} |"
            )

        space_blocks.append((pname, block_rows))

    ws_count = len(space_blocks)
    main_rows = []
    for _, brows in space_blocks:
        main_rows.extend(brows)

    nxt_ts = next_boundary_ts(time.time())
    nxt_dt = dt.datetime.fromtimestamp(nxt_ts).astimezone()
    _, nxt_jam, _ = fmt_datetime_id(nxt_dt)

    projects_u, totals_u = compute_usage()

    lines = []
    lines.append("---")
    lines.append('tags: [ai-harness, riwayat-kerja, penggunaan, otomatis]')
    lines.append(f'updated: "{now.strftime("%Y-%m-%dT%H:%M:%S%z")}"')
    lines.append('file: "Riwayat_Kerja_Mas_Wawan.md"')
    lines.append("---")
    lines.append("")
    lines.append("# Riwayat Kerja & Penggunaan — Mas Wawan")
    lines.append("")
    lines.append("> [!info] Tanggal & Waktu Update Terakhir")
    lines.append(f"> - **Tanggal update:** {tgl_str}")
    lines.append(f"> - **Waktu update:** pukul **{jam_str} WIB** (lokal mesin, zona `{now.strftime('%Z') or 'WIB'}`)")
    lines.append(f"> - **Format ISO lokal:** `{now.isoformat()}`")
    lines.append(f"> - **Jadwal update berikutnya:** ± pukul **{nxt_jam}** — diperbarui otomatis **setiap 15 menit** (menit `:00`, `:15`, `:30`, `:45`)")
    lines.append("> - **Sumber data:** Menu **Riwayat** dan Menu **Penggunaan** pada panel AI Harness Herdr")
    lines.append("")
    lines.append("## Ringkasan Status")
    lines.append("")
    lines.append("| Indikator / Metrik | Jumlah |")
    lines.append("|---|---:|")
    lines.append(f"| Workspace yang memiliki koordinator/worker | {ws_count} |")
    lines.append(f"| Koordinator aktif | {coord_count} |")
    lines.append(f"| Total worker terbuka | {worker_count} |")
    lines.append(f"| 🟡 Sedang bekerja | {total_counts.get('working', 0)} |")
    lines.append(f"| 🔵 Antri | {total_counts.get('antri', 0)} |")
    lines.append(f"| ⚪ Idle | {total_counts.get('idle', 0)} |")
    lines.append(f"| 🟠 Menunggu konfirmasi | {total_counts.get('blocked', 0)} |")
    lines.append(f"| 🟢 Selesai | {total_counts.get('done', 0)} |")
    lines.append(f"| 🔴 Error | {total_counts.get('error', 0)} |")
    lines.append("")
    lines.append("## Tabel Riwayat Kerja Semua Workspace")
    lines.append("")
    if main_rows:
        lines.append("| Proyek (Workspace) | Peran | Agent / Alias | Tugas yang Dikerjakan | Status | Direktori Kerja |")
        lines.append("|---|---|---|---|---|---|")
        lines.extend(main_rows)
    else:
        lines.append("| Proyek (Workspace) | Peran | Agent / Alias | Tugas yang Dikerjakan | Status | Direktori Kerja |")
        lines.append("|---|---|---|---|---|---|")
        lines.append("| - | - | - | Belum ada proyek dengan koordinator atau worker aktif | ⚪ Idle | - |")
    lines.append("")
    lines.append("## Tabel Legenda Indikator Status")
    lines.append("")
    lines.append("| Indikator (Warna & Teks) | Kode Sistem | Arti |")
    lines.append("|---|---|---|")
    lines.append("| 🟡 Sedang bekerja | `working` | Agent sedang aktif menjalankan giliran kerja saat ini (warna kuning). |")
    lines.append("| 🔵 Antri | `antri` | Tugas baru sudah dikirim lewat harness (≤90 detik terakhir) tetapi giliran agent belum mulai bekerja (warna biru langit). |")
    lines.append("| ⚪ Idle | `idle` | Agent tidak sedang bekerja dan siap menerima instruksi baru (warna abu-abu). |")
    lines.append("| 🟠 Menunggu konfirmasi | `blocked` | Agent berhenti menunggu persetujuan izin atau jawaban keputusan dari pengguna (warna oranye). |")
    lines.append("| 🟢 Selesai | `done` | Tugas terakhir telah selesai dikerjakan dan worker tetap terbuka siap dipakai ulang (warna hijau). |")
    lines.append("| 🔴 Error | `error` | Agent melaporkan kondisi galat/kesalahan eksekusi (warna merah). |")
    lines.append("")

    # ---------------- BAGIAN PENGUNAAN (Menu Penggunaan) ----------------
    c_nat_t = float(totals_u.get("cost_native_usd") or 0)
    c_est_t = float(totals_u.get("cost_est_usd") or 0)
    c_tot_t = float(totals_u.get("cost_usd") or 0)

    lines.append("## Penggunaan Token, Biaya, dan Waktu")
    lines.append("")
    lines.append("### Tabel Total Penggunaan Seluruh Proyek")
    lines.append("")
    lines.append("| Metrik | Nilai |")
    lines.append("|---|---:|")
    lines.append(f"| **Total Token (semua jenis bucket)** | **{fmt_int(totals_u.get('tokens_total', 0))}** |")
    lines.append(f"| Token Input (tanpa cache) | {fmt_int(totals_u.get('input', 0))} |")
    lines.append(f"| Token Cache Read | {fmt_int(totals_u.get('cache_read', 0))} |")
    lines.append(f"| Token Output | {fmt_int(totals_u.get('output', 0))} |")
    lines.append(f"| Token Reasoning | {fmt_int(totals_u.get('reasoning', 0))} |")
    lines.append(f"| Token Cache Write | {fmt_int(totals_u.get('cache_write', 0))} |")
    lines.append(f"| Biaya Native ($) dari Provider | {fmt_usd(c_nat_t)} |")
    lines.append(f"| Estimasi Referensi ($) Antigravity | {fmt_usd(c_est_t)} |")
    lines.append(f"| **Total Biaya ($)** | **{fmt_usd(c_tot_t)}** |")
    lines.append(f"| **Total Waktu Aktif (Hari/Jam/Menit)** | **{fmt_dur(totals_u.get('active_ms', 0))}** |")
    lines.append(f"| Jumlah Folder Proyek | {totals_u.get('project_count', 0)} |")
    lines.append("")

    lines.append("### Tabel Penggunaan per Proyek")
    lines.append("")
    lines.append("| Proyek | Token Total | Biaya Total ($) | Waktu Aktif (Hari/Jam/Menit) | Sumber Agent | Direktori |")
    lines.append("|---|---:|---:|---|---|---|")
    if projects_u:
        for p in projects_u:
            oc_n = int(p.get("sessions_oc") or 0)
            ag_n = int(p.get("conversations_agy") or 0)
            if oc_n and ag_n:
                src = "OpenCode + Antigravity"
            elif oc_n:
                src = "OpenCode"
            else:
                src = "Antigravity"
            lines.append(
                f"| {fmt_cell(p.get('name') or base_name(p.get('project')), 40)} "
                f"| {fmt_int(p.get('tokens_total', 0))} "
                f"| {fmt_usd(p.get('cost_usd', 0))} "
                f"| {fmt_dur(p.get('active_ms', 0))} "
                f"| {src} "
                f"| {fmt_path_cell(p.get('project'))} |"
            )
    else:
        lines.append("| - | 0 | $0.00 | 0 hari 0 jam 0 menit | - | - |")
    lines.append("")

    lines.append("### Tabel Keterangan Metrik Penggunaan")
    lines.append("")
    lines.append("| Komponen | Penjelasan |")
    lines.append("|---|---|")
    lines.append("| Token Total | Jumlah seluruh bucket token yang tercatat pada log sesi (input + output + reasoning + cache read + cache write, tanpa menghitung ganda bucket yang sama). |")
    lines.append("| Waktu Aktif | Akumulasi durasi giliran model yang benar-benar bekerja (waktu mulai hingga selesai tiap respons model). **Tidak termasuk** waktu jeda menunggu pengguna berpikir atau mengetik. |")
    lines.append("| Biaya Native ($) | Biaya dolar asli yang dilaporkan provider lewat OpenCode. Untuk model langganan (seperti OpenCode Go) nilainya memang dilaporkan `$0.00` karena tidak ditagih per token. |")
    lines.append("| Estimasi Referensi ($) | Estimasi ekuivalen harga API untuk Antigravity memakai tarif referensi `$2` input / `$0,10` cache read / `$10` output per 1 juta token, karena Antigravity menagih kuota langganan bukan per token. Ini nilai ekuivalen referensi, **bukan** tagihan kartu kredit. |")
    lines.append("")

    lines.append("---")
    lines.append("*Catatan: Berkas ini diperbarui otomatis setiap 15 menit oleh layanan `harness riwayat-export`. Perubahan manual di dalam berkas ini akan tertimpa pada siklus update berikutnya. Untuk menghentikan pembaruan otomatis jalankan `harness riwayat-export stop`, atau segarkan seketika dengan `harness riwayat-export once`.*")
    lines.append("")
    return "\n".join(lines)


def write_once():
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    content = build_markdown()
    tmp = TARGET_FILE.with_name(TARGET_FILE.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, TARGET_FILE)
    HB_FILE.parent.mkdir(parents=True, exist_ok=True)
    HB_FILE.write_text(str(time.time()))
    return str(TARGET_FILE)


def write_heartbeat():
    try:
        HB_FILE.parent.mkdir(parents=True, exist_ok=True)
        HB_FILE.write_text(str(time.time()))
    except Exception:
        pass


def main():
    global TARGET_FILE, TARGET_DIR
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Tulis sekarang lalu keluar")
    parser.add_argument("--target", default=str(default_target_file()), help="Path file Markdown tujuan")
    parser.add_argument("--interval", type=int, default=INTERVAL_SEC, help="Interval detik (default 900 / 15 menit)")
    parser.add_argument("--max-cycles", type=int, default=0, help="Batas siklus untuk pengujian (0 = tanpa batas)")
    args = parser.parse_args()
    TARGET_FILE = Path(args.target).expanduser()
    TARGET_DIR = TARGET_FILE.parent

    if args.once:
        path = write_once()
        print(json.dumps({"ok": True, "file": path, "size": os.path.getsize(path)}))
        return

    # Mode layanan terus-menerus
    running = True

    def stop_handler(signum, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    write_once()
    write_heartbeat()
    cycles = 1
    while running:
        now_ts = time.time()
        if args.interval == INTERVAL_SEC:
            target_ts = next_boundary_ts(now_ts, INTERVAL_SEC)
        else:
            target_ts = now_ts + args.interval

        while running and time.time() < target_ts:
            write_heartbeat()
            time.sleep(min(2.0, max(0.2, target_ts - time.time())))

        if not running:
            break
        try:
            write_once()
            cycles += 1
            if args.max_cycles and cycles >= args.max_cycles:
                break
        except Exception as e:
            try:
                (harness.APP_HOME / "harness" / "riwayat-export.error.log").write_text(str(e) + "\n")
            except Exception:
                pass
    write_heartbeat()


if __name__ == "__main__":
    main()
