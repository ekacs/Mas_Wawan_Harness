#!/usr/bin/env python3
"""riwayat_exporter.py — riwayat kerja & penggunaan AI Harness ke catatan Obsidian.

Versi berkelanjutan (merge/upsert), bukan snapshot yang menghapus:

- Bagian riwayat sesi dibungkus penanda HTML:
    <!-- HARNESS:HISTORY:BEGIN --> ... <!-- HARNESS:HISTORY:END -->
  dan setiap blok otomatis lain juga punya penanda HARNESS:<NAMA>:BEGIN/END.
- Pada pembaruan, hanya isi di dalam penanda yang ditulis ulang. Semua teks di luar
  penanda (catatan manual pengguna, bagian lama yang tidak dikelola) dipertahankan.
- Setiap baris riwayat sesi punya kunci stabil di komentar tersembunyi sel pertama:
    <!--rk <oc:<id> | agy:<conversation_id>> <start_ms>-->
  Pembaruan melakukan upsert berdasarkan kunci tersebut. Baris yang sudah tidak muncul
  di basis data TETAP DIPERTAHANKAN (riwayat tidak pernah menyusut).
- Migrasi berkas lama (tanpa penanda) dilakukan sekali: kerangka lama yang dikenal
  dipetakan ke blok baru; section H2 asing dipertahankan sebagai catatan manual.

Kontrak CLI dipertahankan untuk harness.py:
  --once --target <path>   mencetak TEPAT SATU objek JSON ke stdout.
  --interval <detik>      default 900; heartbeat diperbarui <=2 detik pada loop daemon.
Penulisan atomik: <file>.tmp lalu os.replace.
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import signal
import sqlite3
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness  # noqa: E402
import usage_stats  # noqa: E402

# ---------------------------------------------------------------------------
# Konstanta & konfigurasi
# ---------------------------------------------------------------------------

WIB = dt.timezone(dt.timedelta(hours=7))

BLOCK_ORDER = ["INTRO", "STATUS", "LIVE", "HISTORY", "LEGEND", "USAGE", "FOOTER"]

HISTORY_BEGIN = "<!-- HARNESS:HISTORY:BEGIN -->"
HISTORY_END = "<!-- HARNESS:HISTORY:END -->"

# Komentar kunci baris: <!--rk <key> <start_ms>-->
HIST_ROW_RE = re.compile(r"<!--rk\s+(\S+?)\s+(\d{10,16})\s*-->")
BLOCK_RE_TMPL = r"<!--\s*HARNESS:{name}:BEGIN\s*-->(.*?)<!--\s*HARNESS:{name}:END\s*-->"
ANY_MARKER_RE = re.compile(r"<!--\s*HARNESS:[A-Z]+:BEGIN\s*-->")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.S)
DATE_IN_LINE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})")

KNOWN_H2_PREFIXES = (
    "Ringkasan Status",
    "Tabel Riwayat Kerja Semua Workspace",
    "Tabel Legenda",
    "Penggunaan Token",
)

HISTORY_HEADER = (
    "| Mulai (WIB) | ID Sesi | Judul / Tugas | Proyek | Folder | "
    "Agent / Model | Durasi Aktif | Token (rincian bucket) | Biaya |"
)
HISTORY_SEPARATOR = "|---|---|---|---|---|---|---|---|---|"
HISTORY_EMPTY_ROW = (
    "| - | - | Belum ada riwayat sesi yang terbaca | - | - | - | - | - | - |"
)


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


# ---------------------------------------------------------------------------
# Helper format (perilaku lama dipertahankan)
# ---------------------------------------------------------------------------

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


def fmt_dur_short(ms):
    total_min = int(max(0, float(ms or 0)) // 60000)
    if total_min <= 0:
        return "<1 mnt" if float(ms or 0) > 0 else "0 mnt"
    d = total_min // 1440
    h = (total_min % 1440) // 60
    m = total_min % 60
    if d > 0:
        return f"{d} hr {h} jam" if h else f"{d} hr"
    if h > 0:
        return f"{h} jam {m} mnt" if m else f"{h} jam"
    return f"{m} mnt"


def fmt_compact(n):
    n = float(n or 0)
    if n <= 0:
        return ""
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f} M"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} jt"
    if n >= 1_000:
        return f"{n / 1_000:.1f} rb"
    return str(int(n))


def compute_usage():
    try:
        return usage_stats.compute_all()
    except Exception:
        return [], {}


def base_name(p):
    if not p:
        return ""
    s = str(p).rstrip("/")
    return s.split("/")[-1] or s or "/"


def fmt_datetime_id(now):
    hari = HARI_ID[now.weekday()]
    tgl = f"{hari}, {now.day} {BULAN_ID[now.month]} {now.year}"
    jam = now.strftime("%H:%M:%S")
    tz = now.strftime("%z") or "+0700"
    tz_fmt = f"{tz[:3]}:{tz[3:]}" if len(tz) == 5 else tz
    return tgl, jam, f"{now.strftime('%Y-%m-%d %H:%M:%S')} (UTC{tz_fmt})"


def next_boundary_ts(now_ts, interval_sec=INTERVAL_SEC):
    cur = int(now_ts // interval_sec)
    nxt = (cur + 1) * interval_sec
    if nxt <= now_ts:
        nxt += interval_sec
    return nxt


def wib_dt(ms):
    return dt.datetime.fromtimestamp(max(0, int(ms or 0)) / 1000.0, tz=WIB)


def wib_str(ms, fmt="%Y-%m-%d %H:%M"):
    if not ms:
        return "-"
    return wib_dt(ms).strftime(fmt)


def parse_iso_ms(value):
    if not value:
        return 0
    try:
        t = str(value).strip().replace("Z", "+00:00")
        if len(t) > 10 and t[10] == " ":
            t = t[:10] + "T" + t[11:]
        t = re.sub(r"\.(\d+)", lambda mm: "." + mm.group(1)[:6], t, count=1)
        d = dt.datetime.fromisoformat(t)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return int(d.timestamp() * 1000)
    except Exception:
        return 0


def parse_model_id(model_raw):
    if not model_raw:
        return ""
    s = str(model_raw).strip()
    if s.startswith("{"):
        try:
            o = json.loads(s)
            return str(o.get("id") or s)
        except Exception:
            return s
    return s


def short_session_id(source, sid):
    s = str(sid or "")
    if source == "OpenCode":
        if s.startswith("ses_") and len(s) > 13:
            return s[:12] + "…"  # ses_ + 8 hex pertama
        return s if len(s) <= 16 else s[:15] + "…"
    return s[:8] if len(s) > 8 else s


# ---------------------------------------------------------------------------
# Pengumpulan riwayat sesi (OpenCode + Antigravity), read-only
# ---------------------------------------------------------------------------

OC_DURATION_SQL = """
    SELECT session_id,
           SUM(CASE WHEN d > 0 THEN d ELSE 0 END) AS busy_ms
    FROM (
      SELECT session_id,
             COALESCE(json_extract(data, '$.time.completed'), time_updated)
               - COALESCE(json_extract(data, '$.time.created'), time_created) AS d
      FROM session_message
      WHERE type = 'assistant'
    )
    GROUP BY session_id
"""

OC_SESSION_SQL = """
    SELECT s.id,
           COALESCE(NULLIF(s.slug, ''), ''),
           COALESCE(NULLIF(s.title, ''), ''),
           COALESCE(NULLIF(s.directory, ''),
                    (SELECT p.worktree FROM project p WHERE p.id = s.project_id)),
           COALESCE(s.agent, ''),
           COALESCE(s.model, ''),
           COALESCE(s.parent_id, ''),
           s.time_created,
           s.time_updated,
           COALESCE(s.cost, 0),
           COALESCE(s.tokens_input, 0),
           COALESCE(s.tokens_output, 0),
           COALESCE(s.tokens_reasoning, 0),
           COALESCE(s.tokens_cache_read, 0),
           COALESCE(s.tokens_cache_write, 0)
    FROM session_v2 s
"""


def collect_opencode_history():
    recs = []
    if not usage_stats.OC_DB.exists():
        return recs
    con = None
    try:
        con = sqlite3.connect(f"file:{usage_stats.OC_DB}?mode=ro", uri=True, timeout=3)
        dur = {}
        try:
            for sid, ms in con.execute(OC_DURATION_SQL):
                dur[sid] = int(ms or 0)
        except Exception:
            dur = {}

        # Biaya referensi $ per sesi OpenCode (tarif models.dev), konsisten
        # dengan total Estimasi Referensi OpenCode pada blok Penggunaan.
        try:
            ref_costs, _unknown = usage_stats.oc_session_ref_costs(con)
        except Exception:
            ref_costs = {}

        for row in con.execute(OC_SESSION_SQL):
            (sid, slug, title, folder, agent, model_raw, parent_id,
             time_created, time_updated, cost,
             ti, to, tr, tcr, tcw) = row
            folder = usage_stats.norm_dir(folder) or ""
            start_ms = int(time_created or 0)
            end_ms = int(time_updated or time_created or 0)
            model_id = parse_model_id(model_raw)
            agent_model = " · ".join([x for x in [agent or "build", model_id] if x])
            recs.append({
                "key": f"oc:{sid}",
                "sid": sid,
                "source": "OpenCode",
                "title": title or slug or "(tanpa judul)",
                "folder": folder,
                "agent_model": agent_model or "build",
                "parent_id": parent_id or "",
                "start_ms": start_ms,
                "end_ms": end_ms,
                "active_ms": max(0, int(dur.get(sid, 0))),
                "input": int(ti or 0),
                "output": int(to or 0),
                "reasoning": int(tr or 0),
                "cache_read": int(tcr or 0),
                "cache_write": int(tcw or 0),
                "cost_native": float(cost or 0.0),
                "cost_est": float(ref_costs.get(sid, 0.0)),
            })
    except Exception:
        return recs
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return recs


def agy_summary_map():
    meta_by_cid = {}
    if not usage_stats.AGY_SUM_DB.exists():
        return meta_by_cid
    con = None
    try:
        con = sqlite3.connect(f"file:{usage_stats.AGY_SUM_DB}?mode=ro", uri=True, timeout=3)
        q = (
            "SELECT conversation_id, title, workspace_uris, agent_name, "
            "last_modified_time FROM conversation_summaries"
        )
        for cid, title, wuris, agent_name, last_mod in con.execute(q):
            folder = ""
            try:
                arr = json.loads(wuris or "[]")
                if arr and isinstance(arr[0], str):
                    folder = usage_stats.uri_to_path(arr[0]) or ""
            except Exception:
                folder = ""
            meta_by_cid[cid] = {
                "title": title or "",
                "folder": folder or "",
                "agent": agent_name or "",
                "last_mod": last_mod or "",
            }
    except Exception:
        return meta_by_cid
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return meta_by_cid


def collect_antigravity_history():
    recs = []
    if not usage_stats.AGY_CONV_DIR.is_dir():
        return recs
    summaries = agy_summary_map()
    for f in sorted(usage_stats.AGY_CONV_DIR.glob("*.db")):
        cid = f.stem
        meta = summaries.get(cid, {})
        inp = cr = out = 0
        active_ms = 0
        starts = []
        ends = []
        con = None
        try:
            con = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=2)
            rows = con.execute(
                "SELECT metadata FROM steps WHERE step_type=15 AND metadata IS NOT NULL"
            )
            for (meta_bytes,) in rows:
                if not meta_bytes:
                    continue
                start_ms = None
                end_ms = None
                usage = None
                for fn, wt, v in usage_stats.parse_fields(meta_bytes):
                    if wt == 2 and fn == 1 and start_ms is None:
                        start_ms = usage_stats.ts_seconds(v)
                    elif wt == 2 and fn == 6 and end_ms is None:
                        end_ms = usage_stats.ts_seconds(v)
                    elif wt == 2 and fn == 9 and usage is None:
                        u_in = u_cr = u_out = 0
                        for sfn, swt, sv in usage_stats.parse_fields(v):
                            if swt == 0:
                                if sfn == 2:
                                    u_in = int(sv)
                                elif sfn == 5:
                                    u_cr = int(sv)
                                elif sfn == 3:
                                    u_out = int(sv)
                        usage = (u_in, u_cr, u_out)
                if start_ms is not None:
                    starts.append(start_ms)
                if end_ms is not None:
                    ends.append(end_ms)
                if usage:
                    u_in, u_cr, u_out = usage
                    inp += u_in
                    cr += u_cr
                    out += u_out
                if start_ms is not None and end_ms is not None:
                    d = end_ms - start_ms
                    if 0 <= d <= 3_600_000:
                        active_ms += d
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

        start_ms = min(starts) if starts else parse_iso_ms(meta.get("last_mod"))
        end_ms = max(ends) if ends else start_ms
        if not start_ms or start_ms <= 0:
            # Tanpa timestamp sama sekali tidak bisa diurutkan kronologis.
            continue

        est = (
            inp * usage_stats.AGY_REF_IN
            + cr * usage_stats.AGY_REF_CR
            + out * usage_stats.AGY_REF_OUT
        ) / 1_000_000.0

        agent_name = (meta.get("agent") or "").strip() or "Antigravity"
        recs.append({
            "key": f"agy:{cid}",
            "sid": cid,
            "source": "Antigravity",
            "title": meta.get("title") or f"Percakapan {cid[:8]}",
            "folder": meta.get("folder") or f"(Tanpa folder) {cid[:8]}",
            "agent_model": f"{agent_name} · model langganan",
            "parent_id": "",
            "start_ms": int(start_ms),
            "end_ms": int(end_ms or start_ms),
            "active_ms": int(active_ms),
            "input": int(inp),
            "output": int(out),
            "reasoning": 0,
            "cache_read": int(cr),
            "cache_write": 0,
            "cost_native": 0.0,
            "cost_est": float(est),
        })
    return recs


def collect_history():
    recs = []
    try:
        recs.extend(collect_opencode_history())
    except Exception:
        pass
    try:
        recs.extend(collect_antigravity_history())
    except Exception:
        pass
    return recs


# ---------------------------------------------------------------------------
# Parsing & merge blok HISTORY (upsert + retensi baris lama)
# ---------------------------------------------------------------------------

def extract_block_inner(text, name):
    if not text:
        return None
    m = re.search(BLOCK_RE_TMPL.format(name=name), text, re.S)
    return m.group(1) if m else None


def is_table_separator(line):
    s = line.strip()
    if not s or "-" not in s:
        return False
    return bool(re.fullmatch(r"\|?[\s:\-|]+\|?", s))


def parse_date_from_line(line):
    m = DATE_IN_LINE_RE.search(line or "")
    if not m:
        return 0
    try:
        y, mo, d, hh, mm = (int(x) for x in m.groups())
        return int(dt.datetime(y, mo, d, hh, mm, tzinfo=WIB).timestamp() * 1000)
    except Exception:
        return 0


def parse_history_rows(inner):
    """Kembalikan list (key, ts, raw_line) untuk baris data tabel history."""
    rows = []
    if not inner:
        return rows
    for raw in inner.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s.startswith("|"):
            continue
        if is_table_separator(s):
            continue
        if "ID Sesi" in s and "Mulai" in s:
            continue  # header
        m = HIST_ROW_RE.search(s)
        if m:
            key = m.group(1)
            ts = int(m.group(2))
        else:
            key = None
            ts = parse_date_from_line(s)
        rows.append((key, ts, line))
    return rows


def merge_history(fresh_records, existing_text):
    """Gabungkan data segar (upsert) dengan baris lama (retensi).

    Item: {"key","ts","rec"=dict|None,"line"=str|None}.
    """
    items = []
    seen = set()

    for r in fresh_records:
        key = r["key"]
        if key in seen:
            continue
        seen.add(key)
        items.append({"key": key, "ts": int(r.get("start_ms") or 0),
                      "rec": r, "line": None})

    inner = extract_block_inner(existing_text, "HISTORY")
    for key, ts, line in parse_history_rows(inner):
        if key:
            if key in seen:
                continue  # upsert: versi segar sudah dimasukkan
            seen.add(key)
            items.append({"key": key, "ts": int(ts or 0), "rec": None, "line": line})
        else:
            okey = "orphan:" + hashlib.md5(line.encode("utf-8", "replace")).hexdigest()[:12]
            if okey in seen:
                continue
            seen.add(okey)
            items.append({"key": okey, "ts": parse_date_from_line(line),
                          "rec": None, "line": line})

    items.sort(key=lambda it: ((it.get("ts") or 0), it.get("key") or ""))
    return items


def history_meta(items):
    ts_values = [it.get("ts") for it in items if it.get("ts")]
    earliest = min(ts_values) if ts_values else 0
    oc = sum(1 for it in items if (it.get("key") or "").startswith("oc:"))
    agy = sum(1 for it in items if (it.get("key") or "").startswith("agy:"))
    return {
        "count": len(items),
        "earliest_ms": earliest,
        "earliest": wib_str(earliest, "%Y-%m-%d %H:%M") if earliest else "-",
        "oc": oc,
        "agy": agy,
        "other": len(items) - oc - agy,
    }


# ---------------------------------------------------------------------------
# Render baris & tabel HISTORY
# ---------------------------------------------------------------------------

def render_token_cell(r):
    total = sum(int(r.get(k) or 0) for k in
                ("input", "output", "reasoning", "cache_read", "cache_write"))
    s = f"**{fmt_int(total)}**"
    bits = []
    for label, key in (
        ("in", "input"),
        ("out", "output"),
        ("cache-baca", "cache_read"),
        ("cache-tulis", "cache_write"),
        ("nalar", "reasoning"),
    ):
        c = fmt_compact(r.get(key))
        if c:
            bits.append(f"{label} {c}")
    if bits:
        s += "<br>" + " · ".join(bits)
    return s


def render_cost_cell(r):
    native = float(r.get("cost_native") or 0.0)
    est = float(r.get("cost_est") or 0.0)
    parts = []
    if r.get("source") == "OpenCode":
        parts.append(f"{fmt_usd(native)} native")
        if est > 0:
            parts.append(f"≈{fmt_usd(est)} estimasi")
    else:
        if native > 0:
            parts.append(f"{fmt_usd(native)} native")
        parts.append(f"≈{fmt_usd(est)} estimasi")
    return "<br>".join(parts)


def render_history_row(r):
    start = wib_str(r.get("start_ms"), "%Y-%m-%d %H:%M")
    marker = f"<!--rk {r['key']} {int(r.get('start_ms') or 0)}-->"
    first_cell = f"{marker} {start}"

    source_badge = "OC" if r.get("source") == "OpenCode" else "AGY"
    id_cell = f"`{source_badge}` `{short_session_id(r.get('source'), r.get('sid'))}`"

    title_cell = fmt_cell(r.get("title") or "(tanpa judul)", 140)

    proj = base_name(r.get("folder"))
    proj_cell = f"**{fmt_cell(proj, 40)}**" if proj else "-"
    folder_cell = fmt_path_cell(r.get("folder"))
    agent_cell = fmt_cell(r.get("agent_model") or "-", 70)
    dur_cell = fmt_dur_short(r.get("active_ms"))
    token_cell = render_token_cell(r)
    cost_cell = render_cost_cell(r)

    cells = [
        first_cell, id_cell, title_cell, proj_cell, folder_cell,
        agent_cell, dur_cell, token_cell, cost_cell,
    ]
    return "| " + " | ".join(cells) + " |"


def render_history_item(it):
    if it.get("rec") is not None:
        return render_history_row(it["rec"])
    return it.get("line") or ""


def render_history_body(items):
    lines = [
        "## Riwayat Kerja Berkelanjutan — Kronologis Sesi",
        "",
        "> [!note] Cara kerja bagian ini",
        "> Satu baris per ID sesi OpenCode dan percakapan Antigravity, diurutkan dari yang "
        "paling awal. Pembaruan berikutnya melakukan **upsert** pada ID yang sama dan "
        "**tidak pernah menghapus** baris lama, termasuk sesi yang sudah tidak muncul di "
        "pemindaian basis data aktif.",
        "",
        HISTORY_HEADER,
        HISTORY_SEPARATOR,
    ]
    if items:
        for it in items:
            lines.append(render_history_item(it))
    else:
        lines.append(HISTORY_EMPTY_ROW)
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Pengambilan data live (dipertahankan dari versi lama)
# ---------------------------------------------------------------------------

def gather_dynamic(now):
    tgl_str, jam_str, _full_iso = fmt_datetime_id(now)

    ls = harness.run_cmd(["herdr-app", "ls"], json_out=True)
    spaces_ls = ls.get("spaces", []) if isinstance(ls, dict) else []

    all_term_entries = []
    for s in spaces_ls:
        for t in s.get("tabs", []):
            for term in t.get("terminals", []):
                all_term_entries.append(term)
    addrs = [t["terminal"] for t in all_term_entries if t.get("terminal")]
    infos = harness.hc_get_many(addrs)

    hc_live = harness.hc_ls()
    sub_counts = {}
    for t in hc_live:
        p = t.get("parent")
        if p and t.get("state") == "live":
            sub_counts[p] = sub_counts.get(p, 0) + 1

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

    space_blocks = []
    total_counts = {"working": 0, "antri": 0, "idle": 0, "blocked": 0, "done": 0, "error": 0}
    coord_count = 0
    worker_count = 0

    for sp in spaces_ls:
        sid = sp["id"]
        coord_term = None
        workers = []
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
                f"| {fmt_cell(pname_disp, 60)} | Koordinator | {fmt_cell(cagent, 50)} | "
                f"{fmt_cell(ctask, 140)} | {lbl_c} | {fmt_path_cell(cdir)} |"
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
            wcustom = (wlabels.get("harness.name") or "").strip()
            wagent = (f"{wcustom} · {wa}" if wcustom else wa) + (f" ({sc} sub-agen)" if sc else "")
            wdir = (wd.get("foreground") or {}).get("cwd") or wd.get("cwd") or proj_dir
            block_rows.append(
                f"| {fmt_cell(pname_disp, 60)} | Worker {slot_disp} | {fmt_cell(wagent, 50)} | "
                f"{fmt_cell(wtask, 140)} | {lbl_w} | {fmt_path_cell(wdir)} |"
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

    return {
        "now": now,
        "tgl_str": tgl_str,
        "jam_str": jam_str,
        "nxt_jam": nxt_jam,
        "ws_count": ws_count,
        "coord_count": coord_count,
        "worker_count": worker_count,
        "total_counts": total_counts,
        "main_rows": main_rows,
        "projects_u": projects_u,
        "totals_u": totals_u,
    }


# ---------------------------------------------------------------------------
# Render blok-blok dokumen (teks lama dipertahankan + info histori)
# ---------------------------------------------------------------------------

def build_intro_body(d, meta):
    now = d["now"]
    tz_name = now.strftime("%Z") or "WIB"
    lines = [
        "# Riwayat Kerja & Penggunaan — Mas Wawan",
        "",
        "> [!info] Tanggal & Waktu Update Terakhir",
        f"> - **Tanggal update:** {d['tgl_str']}",
        f"> - **Waktu update:** pukul **{d['jam_str']} WIB** (lokal mesin, zona `{tz_name}`)",
        f"> - **Format ISO lokal:** `{now.isoformat()}`",
        f"> - **Jadwal update berikutnya:** ± pukul **{d['nxt_jam']}** — diperbarui otomatis "
        "**setiap 15 menit** (menit `:00`, `:15`, `:30`, `:45`)",
        "> - **Sumber data:** Menu **Riwayat** dan Menu **Penggunaan** pada panel AI Harness Herdr",
        f"> - **Riwayat sesi paling awal:** **{meta['earliest']} WIB** "
        "(dari basis data OpenCode & Antigravity)",
        f"> - **Total entri riwayat tersimpan:** **{meta['count']}** sesi "
        f"(OpenCode {meta['oc']} · Antigravity {meta['agy']}"
        + (f" · lainnya {meta['other']}" if meta.get("other") else "")
        + ")",
        "> - **Riwayat berkelanjutan (tidak dihapus):** setiap sesi memakai ID stabil dan "
        "di-*upsert*; entri lama tetap tersimpan walau tidak lagi muncul di pemindaian. "
        "Untuk catatan manual, tulis di **luar** blok penanda `HARNESS` agar tidak diperbarui.",
    ]
    return "\n".join(lines)


def build_status_body(d):
    tc = d["total_counts"]
    return "\n".join([
        "## Ringkasan Status",
        "",
        "| Indikator / Metrik | Jumlah |",
        "|---|---:|",
        f"| Workspace yang memiliki koordinator/worker | {d['ws_count']} |",
        f"| Koordinator aktif | {d['coord_count']} |",
        f"| Total worker terbuka | {d['worker_count']} |",
        f"| 🟡 Sedang bekerja | {tc.get('working', 0)} |",
        f"| 🔵 Antri | {tc.get('antri', 0)} |",
        f"| ⚪ Idle | {tc.get('idle', 0)} |",
        f"| 🟠 Menunggu konfirmasi | {tc.get('blocked', 0)} |",
        f"| 🟢 Selesai | {tc.get('done', 0)} |",
        f"| 🔴 Error | {tc.get('error', 0)} |",
        "",
    ])


def build_live_body(main_rows):
    lines = [
        "## Tabel Riwayat Kerja Semua Workspace",
        "",
    ]
    if main_rows:
        lines.append("| Proyek (Workspace) | Peran | Agent / Alias | Tugas yang Dikerjakan | Status | Direktori Kerja |")
        lines.append("|---|---|---|---|---|---|")
        lines.extend(main_rows)
    else:
        lines.append("| Proyek (Workspace) | Peran | Agent / Alias | Tugas yang Dikerjakan | Status | Direktori Kerja |")
        lines.append("|---|---|---|---|---|---|")
        lines.append("| - | - | - | Belum ada proyek dengan koordinator atau worker aktif | ⚪ Idle | - |")
    lines.append("")
    return "\n".join(lines)


def build_legend_body():
    return "\n".join([
        "## Tabel Legenda Indikator Status",
        "",
        "| Indikator (Warna & Teks) | Kode Sistem | Arti |",
        "|---|---|---|",
        "| 🟡 Sedang bekerja | `working` | Agent sedang aktif menjalankan giliran kerja saat ini (warna kuning). |",
        "| 🔵 Antri | `antri` | Tugas baru sudah dikirim lewat harness (≤90 detik terakhir) tetapi giliran agent belum mulai bekerja (warna biru langit). |",
        "| ⚪ Idle | `idle` | Agent tidak sedang bekerja dan siap menerima instruksi baru (warna abu-abu). |",
        "| 🟠 Menunggu konfirmasi | `blocked` | Agent berhenti menunggu persetujuan izin atau jawaban keputusan dari pengguna (warna oranye). |",
        "| 🟢 Selesai | `done` | Tugas terakhir telah selesai dikerjakan dan worker tetap terbuka siap dipakai ulang (warna hijau). |",
        "| 🔴 Error | `error` | Agent melaporkan kondisi galat/kesalahan eksekusi (warna merah). |",
        "",
    ])


def build_usage_body(projects_u, totals_u):
    c_nat_t = float(totals_u.get("cost_native_usd") or 0)
    c_est_oc = float(totals_u.get("cost_est_oc_usd") or 0)
    c_est_agy = float(totals_u.get("cost_est_agy_usd") or 0)
    c_est_t = round(c_est_oc + c_est_agy, 6)
    c_tot_t = round(c_nat_t + c_est_t, 6)

    oc = totals_u.get("oc") or {}
    agy = totals_u.get("agy") or {}
    oc_sessions = int(oc.get("sessions") or totals_u.get("sessions_oc") or 0)
    agy_convs = int(agy.get("conversations") or totals_u.get("conversations_agy") or 0)
    _e_ms = int(totals_u.get("oc_earliest_session_ms") or 0)
    if _e_ms:
        _e = wib_dt(_e_ms)
        earliest_txt = f"{_e.day} {BULAN_ID[_e.month]} {_e.year}"
    else:
        earliest_txt = "-"

    lines = [
        "## Penggunaan Token, Biaya, dan Waktu",
        "",
        "### Tabel Total Penggunaan Seluruh Proyek",
        "",
        "| Metrik | Nilai |",
        "|---|---:|",
        f"| **Total Token Gabungan (OpenCode + Antigravity)** | **{fmt_int(totals_u.get('tokens_total', 0))}** |",
        f"| Jumlah Sesi OpenCode | {oc_sessions} |",
        f"| **Total Token OpenCode** | **{fmt_int(oc.get('tokens_total', 0))}** |",
        f"| Token OpenCode — Input (tanpa cache) | {fmt_int(oc.get('input', 0))} |",
        f"| Token OpenCode — Cache Read | {fmt_int(oc.get('cache_read', 0))} |",
        f"| Token OpenCode — Output | {fmt_int(oc.get('output', 0))} |",
        f"| Token OpenCode — Reasoning | {fmt_int(oc.get('reasoning', 0))} |",
        f"| Token OpenCode — Cache Write | {fmt_int(oc.get('cache_write', 0))} |",
        f"| Jumlah Percakapan Antigravity | {agy_convs} |",
        f"| **Total Token Antigravity** | **{fmt_int(agy.get('tokens_total', 0))}** |",
        f"| Biaya Native ($) dari Provider | {fmt_usd(c_nat_t)} |",
        f"| Estimasi Referensi OpenCode ($) | {fmt_usd(c_est_oc)} |",
        f"| Estimasi Referensi Antigravity ($) | {fmt_usd(c_est_agy)} |",
        f"| **Total Estimasi Referensi ($)** | **{fmt_usd(c_est_t)}** |",
        f"| **Total Biaya ($) (Native + Estimasi Referensi)** | **{fmt_usd(c_tot_t)}** |",
        f"| **Total Waktu Aktif (Hari/Jam/Menit)** | **{fmt_dur(totals_u.get('active_ms', 0))}** |",
        f"| Jumlah Folder Proyek | {totals_u.get('project_count', 0)} |",
        "",
        "> [!info] Perbandingan dengan OpenCode Console",
        "> Estimasi Referensi OpenCode memakai tarif models.dev — katalog harga yang juga dipakai "
        "OpenCode untuk angka $ di Console — sehingga setara dengan angka Console; ini nilai "
        "pembanding harga API, bukan tagihan tambahan di luar paket langganan. "
        f"Data OpenCode lokal di perangkat ini baru dimulai {earliest_txt}, sedangkan Console "
        "mencakup periode tagihan/akun yang lebih luas dan sesi yang masih berjalan, "
        "sehingga total token di Console bisa lebih besar daripada total token lokal di atas.",
        "",
    ]
    unknown = totals_u.get("oc_models_without_rate") or {}
    if unknown:
        names = ", ".join(sorted(unknown)[:6])
        lines.extend([
            f"> [!warning] Model OpenCode tanpa tarif referensi ({names}): token tetap dihitung "
            "pada total, biaya referensinya belum dihitung. Perbarui `OC_REF_RATES` di "
            "`usage_stats.py` dari models.dev bila model ini dipakai terus.",
            "",
        ])
    lines.extend([
        "### Tabel Penggunaan per Proyek",
        "",
        "| Proyek | Token Total | Biaya Total ($) | Waktu Aktif (Hari/Jam/Menit) | Sumber Agent | Direktori |",
        "|---|---:|---:|---|---|---|",
    ])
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
    lines.extend([
        "",
        "### Tabel Keterangan Metrik Penggunaan",
        "",
        "| Komponen | Penjelasan |",
        "|---|---|",
        "| Token Gabungan (OpenCode + Antigravity) | Jumlah seluruh bucket token yang tercatat pada log sesi (input + output + reasoning + cache read + cache write, tanpa menghitung ganda bucket yang sama), digabung dari kedua sumber. |",
        "| Token OpenCode per bucket | Rincian token sesi OpenCode dari `session_v2` per bucket, jumlahnya sama dengan baris Total Token OpenCode. |",
        "| Waktu Aktif | Akumulasi durasi giliran model yang benar-benar bekerja (waktu mulai hingga selesai tiap respons model). **Tidak termasuk** waktu jeda menunggu pengguna berpikir atau mengetik. |",
        "| Biaya Native ($) | Biaya dolar asli yang dilaporkan provider lewat OpenCode. Untuk model langganan (seperti OpenCode Go) nilainya memang dilaporkan `$0.00` karena tidak ditagih per token. |",
        "| Estimasi Referensi OpenCode ($) | Ekuivalen harga API per model memakai tarif models.dev per 1 juta token (reasoning dihargai sebagai output; contoh kimi-k3.2-flash: input `$0,30` / output `$1,20` / cache read `$0,006` / cache write `$0,30`). Nilai pembanding seperti angka $ di OpenCode Console, **bukan** tagihan tambahan di luar paket langganan. |",
        "| Estimasi Referensi Antigravity ($) | Estimasi ekuivalen harga API untuk Antigravity memakai tarif referensi `$2` input / `$0,10` cache read / `$10` output per 1 juta token, karena Antigravity menagih kuota langganan bukan per token. Nilai pembanding, **bukan** tagihan kartu kredit. |",
        "| Total Estimasi Referensi ($) | Jumlah Estimasi Referensi OpenCode + Estimasi Referensi Antigravity. |",
        "| Total Biaya ($) | Biaya Native ($) + Total Estimasi Referensi ($); pada data langganan nilainya sama dengan total referensi karena native `$0,00`. |",
        "",
    ])
    return "\n".join(lines)


def build_footer_body():
    return "\n".join([
        "---",
        "*Catatan: Berkas ini diperbarui otomatis setiap 15 menit oleh layanan "
        "`harness riwayat-export`. Bagian di dalam penanda `HARNESS` diperbarui dan "
        "di-*upsert* tanpa menghapus riwayat sesi; catatan manual yang ditulis di luar "
        "penanda tersebut selalu dipertahankan. Untuk menghentikan pembaruan otomatis "
        "jalankan `harness riwayat-export stop`, atau segarkan seketika dengan "
        "`harness riwayat-export once`.*",
        "",
    ])


def wrap_block(name, body):
    return f"<!-- HARNESS:{name}:BEGIN -->\n{body.strip(chr(10))}\n<!-- HARNESS:{name}:END -->"


# ---------------------------------------------------------------------------
# Frontmatter & migrasi berkas lama
# ---------------------------------------------------------------------------

def build_frontmatter(target_name, now):
    return "\n".join([
        "---",
        "tags: [ai-harness, riwayat-kerja, penggunaan, otomatis]",
        f'updated: "{now.strftime("%Y-%m-%dT%H:%M:%S%z")}"',
        f'file: "{target_name}"',
        "---",
    ])


def upsert_frontmatter(text, target_name, now):
    m = FRONTMATTER_RE.match(text or "")
    if not m:
        return build_frontmatter(target_name, now) + "\n\n" + (text or "")
    inner = m.group(1)
    lines = inner.split("\n")
    updated_line = f'updated: "{now.strftime("%Y-%m-%dT%H:%M:%S%z")}"'
    file_line = f'file: "{target_name}"'
    has_updated = False
    has_file = False
    for i, line in enumerate(lines):
        if re.match(r"^\s*updated\s*:", line):
            lines[i] = updated_line
            has_updated = True
        elif re.match(r"^\s*file\s*:", line):
            lines[i] = file_line
            has_file = True
    if not has_updated:
        lines.insert(0, updated_line)
    if not has_file:
        lines.append(file_line)
    new_inner = "\n".join(lines)
    new_fm = m.group(0).replace(inner, new_inner, 1)
    return text[:m.start()] + new_fm + text[m.end():]


def strip_frontmatter(text):
    m = FRONTMATTER_RE.match(text or "")
    return text[m.end():] if m else (text or "")


def extract_unknown_sections(body):
    """Ambil section H2 yang bukan bagian skeleton yang dikelola (dipertahankan)."""
    if not body:
        return []
    lines = body.splitlines()
    h2_idx = []
    for i, line in enumerate(lines):
        if re.match(r"^##\s+", line):
            h2_idx.append(i)

    footer_idx = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == "---":
            footer_idx = i
            break

    unknown = []
    for pos, start in enumerate(h2_idx):
        title = re.sub(r"^##\s+", "", lines[start]).strip()
        if any(title.startswith(pref) for pref in KNOWN_H2_PREFIXES):
            continue
        end = len(lines)
        if pos + 1 < len(h2_idx):
            end = min(end, h2_idx[pos + 1])
        if footer_idx is not None and footer_idx > start:
            end = min(end, footer_idx)
        chunk = "\n".join(lines[start:end]).strip()
        if chunk:
            unknown.append(chunk)
    return unknown


def assemble_canonical(target_name, now, blocks, unknown_sections):
    parts = [build_frontmatter(target_name, now)]
    for name in BLOCK_ORDER:
        parts.append(wrap_block(name, blocks[name]))
    if unknown_sections:
        manual = (
            "## Catatan Manual / Tambahan (Dipertahankan dari Berkas Lama)\n\n"
            + "\n\n".join(unknown_sections)
        )
        parts.append(manual)
    return "\n\n".join(parts).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Penggabungan dokumen
# ---------------------------------------------------------------------------

def replace_block(text, name, body):
    pat = re.compile(BLOCK_RE_TMPL.format(name=name), re.S)
    if not pat.search(text):
        return text, False

    def _sub(m):
        return m.group(0).replace(m.group(1), "\n" + body.strip("\n") + "\n", 1)

    return pat.sub(_sub, text, count=1), True


def insert_history_block(text, body):
    wrapped = wrap_block("HISTORY", body)
    m = re.search(r"<!--\s*HARNESS:LEGEND:BEGIN\s*-->", text)
    if m:
        i = m.start()
        return text[:i] + wrapped + "\n\n" + text[i:]
    m = re.search(r"<!--\s*HARNESS:FOOTER:BEGIN\s*-->", text)
    if m:
        i = m.start()
        return text[:i] + wrapped + "\n\n" + text[i:]
    return text.rstrip() + "\n\n" + wrapped + "\n"


def render_document(existing, target_name):
    now = dt.datetime.now().astimezone()
    dyn = gather_dynamic(now)
    fresh = collect_history()
    items = merge_history(fresh, existing or "")
    meta = history_meta(items)

    blocks = {
        "INTRO": build_intro_body(dyn, meta),
        "STATUS": build_status_body(dyn),
        "LIVE": build_live_body(dyn["main_rows"]),
        "HISTORY": render_history_body(items),
        "LEGEND": build_legend_body(),
        "USAGE": build_usage_body(dyn["projects_u"], dyn["totals_u"]),
        "FOOTER": build_footer_body(),
    }

    if existing and ANY_MARKER_RE.search(existing):
        text = upsert_frontmatter(existing, target_name, now)
        for name in BLOCK_ORDER:
            text, found = replace_block(text, name, blocks[name])
            if not found and name == "HISTORY":
                text = insert_history_block(text, blocks["HISTORY"])
        return text, meta

    unknown = extract_unknown_sections(strip_frontmatter(existing)) if existing and existing.strip() else []
    return assemble_canonical(target_name, now, blocks, unknown), meta


# ---------------------------------------------------------------------------
# Penulisan atomik, heartbeat, CLI
# ---------------------------------------------------------------------------

def write_once():
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    existing = ""
    try:
        if TARGET_FILE.exists():
            existing = TARGET_FILE.read_text(encoding="utf-8")
    except Exception:
        existing = ""

    content, meta = render_document(existing, TARGET_FILE.name)

    tmp = TARGET_FILE.with_name(TARGET_FILE.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, TARGET_FILE)

    try:
        HB_FILE.parent.mkdir(parents=True, exist_ok=True)
        HB_FILE.write_text(str(time.time()))
    except Exception:
        pass

    return str(TARGET_FILE), meta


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
        path, meta = write_once()
        payload = {
            "ok": True,
            "file": path,
            "size": os.path.getsize(path),
            "history_entries": meta["count"],
            "history_earliest": meta["earliest"],
            "history_oc": meta["oc"],
            "history_agy": meta["agy"],
        }
        print(json.dumps(payload))
        return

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
