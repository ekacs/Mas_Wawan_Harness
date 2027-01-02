#!/usr/bin/env python3
"""usage_stats.py — agregat riwayat pemakaian token, biaya ($), dan waktu aktif per folder proyek.

Sumber data (semuanya dibaca read-only):
  1. OpenCode (~/.local/share/opencode/opencode.db)
     - Token: tokens_input, tokens_output, tokens_reasoning, tokens_cache_read, tokens_cache_write (bucket terpisah).
     - Biaya $ native: kolom `cost` yang dilaporkan OpenCode (model langganan OpenCode Go melaporkan 0.0).
     - Biaya $ referensi OpenCode: bucket token per model dari pesan assistant (dedupe per ID pesan)
       dikalikan tarif models.dev pada OC_REF_RATES; reasoning dihargai sebagai output. Sisa positif
       antara kolom ringkasan session_v2 dan jumlah pesan dihargai dengan tarif model dominan sesi.
       Nilai ini ekuivalen harga API seperti di OpenCode Console, bukan tagihan tambahan langganan.
     - Waktu aktif: jumlah durasi pesan assistant (completed - created) dalam milidetik, sehingga tidak menghitung
       jeda saat manusia sedang berpikir/mengetik antar giliran.
  2. Antigravity (~/.gemini/antigravity-cli/conversations/*.db + conversation_summaries.db)
     - Token per langkah model (step_type=15, sub-pesan field 9):
         input (uncached) = sub field 2; cache_read = sub field 5 (opsional); output = sub field 3
         (sub field 9 + sub field 10 merupakan rincian yang menjumlah ke field 3 — terverifikasi tidak dihitung ganda).
     - Waktu aktif: selisih Timestamp field 6 (selesai) dan field 1 (mulai) per langkah model.
     - Biaya $ = ESTIMASI EKUIVALEN HARGA API REFERENSI karena Antigravity menagih kuota langganan:
       tarif referensi Gemini 4 per 1 juta token: input $2.00, cache_read $0.10, output $10.00
       (angka referensi $2.00/$0.10/$10.00 dari catatan harga resmi vendor di plugin tokeneconomizer pricing.py).

Keluaran: JSON tunggal ke stdout.
"""

import json
import os
import sqlite3
import subprocess
import time
import urllib.parse
from pathlib import Path

HOME = Path.home()
APP_HOME = Path(os.environ.get("HERDR_APP_HOME") or (HOME / ".config/herdr-app"))
TASK_LEDGER = APP_HOME / "harness" / "task-ledger.json"
OC_DB = HOME / ".local" / "share" / "opencode" / "opencode.db"
AGY_DIR = HOME / ".gemini" / "antigravity-cli"
AGY_SUM_DB = AGY_DIR / "conversation_summaries.db"
AGY_CONV_DIR = AGY_DIR / "conversations"

# Tarif referensi API ekuivalen (USD per 1 juta token) untuk estimasi Antigravity
AGY_REF_IN = 2.0
AGY_REF_CR = 0.10
AGY_REF_OUT = 10.0

# Tarif referensi OpenCode (USD per 1 juta token), snapshot 2027-01-02 dari
# https://models.dev/api.json — katalog harga yang juga dipakai OpenCode untuk
# angka $ di OpenCode Console. Ini nilai pembanding harga API, BUKAN tagihan
# tambahan di luar paket langganan. Reasoning dihargai sebagai output.
# Model tanpa tarif di sini tetap dihitung tokennya dan dilaporkan lewat
# totals["oc_models_without_rate"] agar tidak pernah dihitung diam-diam sebagai $0.
OC_REF_SOURCE = "models.dev/api.json snapshot 2027-01-02"
OC_REF_RATES = {
    "opencode-go/kimi-k3.2-flash": {"input": 0.3, "output": 1.2, "cache_read": 0.006, "cache_write": 0.3},
    "opencode-go/kimi-k3": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.0},
    "opencode/crux-alpha-free": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
    "opencode/mimo-v2.6-flash-free": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
    "opencode/mimo-v2-flash-free": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
    "opencode-go/mimo-v2.6-flash": {"input": 0.14, "output": 0.28, "cache_read": 0.0028, "cache_write": 0.0},
}
# Fallback berdasarkan id model saja bila provider berbeda (mis. moonshotai/kimi-k3).
OC_MODEL_REF_RATES = {
    "kimi-k3.2-flash": OC_REF_RATES["opencode-go/kimi-k3.2-flash"],
    "kimi-k3": OC_REF_RATES["opencode-go/kimi-k3"],
    "crux-alpha-free": OC_REF_RATES["opencode/crux-alpha-free"],
    "mimo-v2.6-flash-free": OC_REF_RATES["opencode/mimo-v2.6-flash-free"],
    "mimo-v2-flash-free": OC_REF_RATES["opencode/mimo-v2-flash-free"],
    "mimo-v2.6-flash": OC_REF_RATES["opencode-go/mimo-v2.6-flash"],
}

TOKEN_BUCKETS = ("input", "output", "reasoning", "cache_read", "cache_write")

# Meta hasil collect_opencode terakhir (model tanpa tarif, sesi paling awal).
LAST_OC_META = {"unknown_models": {}, "earliest_session_ms": 0}

ANTRI_WINDOW_MS = 90_000


def norm_dir(p):
    if not p or not isinstance(p, str):
        return None
    p = p.strip()
    if not p or p == "/":
        return p or None
    return os.path.normpath(os.path.abspath(os.path.expanduser(p)))


def uri_to_path(u):
    try:
        pu = urllib.parse.urlparse(u)
        if pu.scheme == "file":
            return norm_dir(urllib.parse.unquote(pu.path))
    except Exception:
        pass
    return norm_dir(u if str(u).startswith("/") else None)


def read_varint(buf, pos):
    shift = 0
    val = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 63:
            raise ValueError("varint terlalu panjang")
    raise ValueError("varint terpotong")


def parse_fields(buf):
    out = []
    pos = 0
    n = len(buf)
    while pos < n:
        try:
            key, p2 = read_varint(buf, pos)
            fn = key >> 3
            wt = key & 7
            if fn == 0 or fn > 1000000:
                break
            if wt == 0:
                v, p3 = read_varint(buf, p2)
                out.append((fn, wt, v))
                pos = p3
            elif wt == 2:
                ln, p3 = read_varint(buf, p2)
                if ln < 0 or p3 + ln > n:
                    break
                out.append((fn, wt, buf[p3:p3 + ln]))
                pos = p3 + ln
            elif wt == 5:
                if p2 + 4 > n:
                    break
                out.append((fn, wt, buf[p2:p2 + 4]))
                pos = p2 + 4
            elif wt == 1:
                if p2 + 8 > n:
                    break
                out.append((fn, wt, buf[p2:p2 + 8]))
                pos = p2 + 8
            else:
                break
        except Exception:
            break
    return out


def ts_seconds(msg_bytes):
    sec = 0
    nsec = 0
    for fn, wt, v in parse_fields(msg_bytes):
        if fn == 1 and wt == 0:
            sec = v
        elif fn == 2 and wt == 0:
            nsec = v
    return sec * 1000 + nsec // 1_000_000


def new_source_bucket():
    """Sub-total per sumber agent (OpenCode / Antigravity) dalam satu proyek."""
    return {
        "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
        "tokens_total": 0,
        "cost_native_usd": 0.0,
        "cost_est_usd": 0.0,
        "sessions": 0,
        "conversations": 0,
    }


def new_bucket(project):
    return {
        "project": project,
        "input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0,
        "tokens_total": 0,
        "cost_native_usd": 0.0,
        "cost_est_usd": 0.0,
        "cost_est_oc_usd": 0.0,
        "cost_est_agy_usd": 0.0,
        "cost_usd": 0.0,
        "active_ms": 0,
        "sessions_oc": 0,
        "conversations_agy": 0,
        "oc": new_source_bucket(),
        "agy": new_source_bucket(),
    }


def oc_model_key(d):
    """(providerID, modelID) dari data pesan assistant (objek model atau field datar)."""
    m = d.get("model") if isinstance(d.get("model"), dict) else {}
    prov = d.get("providerID") or m.get("providerID") or ""
    mid = d.get("modelID") or m.get("id") or ""
    return (str(prov), str(mid))


def oc_ref_rate(prov, mid):
    r = OC_REF_RATES.get(f"{prov}/{mid}")
    if r is None:
        r = OC_MODEL_REF_RATES.get(mid)
    return r


def oc_ref_cost(a, rate):
    """$ referensi untuk bucket token a; reasoning dihargai sebagai output."""
    return (a["input"] * rate["input"]
            + (a["output"] + a["reasoning"]) * rate["output"]
            + a["cache_read"] * rate["cache_read"]
            + a["cache_write"] * rate["cache_write"]) / 1_000_000.0


def collect_oc_message_models(con):
    """Agregat bucket token per sesi per model dari pesan assistant.

    Dedupe per ID pesan sehingga tidak ada double-count. Mengembalikan
    {session_id: {(providerID, modelID): {bucket: int}}}.
    """
    per_session = {}
    seen = set()
    q = "SELECT id, session_id, data FROM session_message WHERE type = 'assistant'"
    for msg_id, sid, raw in con.execute(q):
        if msg_id in seen:
            continue
        seen.add(msg_id)
        try:
            d = json.loads(raw)
        except Exception:
            continue
        t = d.get("tokens")
        if not isinstance(t, dict):
            continue
        cache = t.get("cache") if isinstance(t.get("cache"), dict) else {}
        models = per_session.setdefault(sid, {})
        a = models.setdefault(oc_model_key(d), dict.fromkeys(TOKEN_BUCKETS, 0))
        a["input"] += int(t.get("input") or 0)
        a["output"] += int(t.get("output") or 0)
        a["reasoning"] += int(t.get("reasoning") or 0)
        a["cache_read"] += int(cache.get("read") or 0)
        a["cache_write"] += int(cache.get("write") or 0)
    return per_session


def oc_session_ref_costs(con, per_session=None):
    """Biaya referensi ($) per sesi OpenCode + model tanpa tarif.

    Token dihargai per model dari pesan assistant. Sisa positif antara kolom
    ringkasan session_v2 dan jumlah pesan (giliran yang masih berjalan) dihargai
    dengan tarif model dominan sesi, sehingga konsisten dengan total token yang
    tampil tanpa menghitung ganda.
    """
    if per_session is None:
        per_session = collect_oc_message_models(con)
    costs = {}
    unknown = {}
    q = """
        SELECT s.id, COALESCE(s.model, ''),
               COALESCE(s.tokens_input, 0), COALESCE(s.tokens_output, 0), COALESCE(s.tokens_reasoning, 0),
               COALESCE(s.tokens_cache_read, 0), COALESCE(s.tokens_cache_write, 0)
        FROM session_v2 s
    """
    for sid, model_raw, ti, to, tr, tcr, tcw in con.execute(q):
        summary = {"input": int(ti or 0), "output": int(to or 0), "reasoning": int(tr or 0),
                   "cache_read": int(tcr or 0), "cache_write": int(tcw or 0)}
        models = per_session.get(sid) or {}
        sums = dict.fromkeys(TOKEN_BUCKETS, 0)
        dominant = None
        dominant_total = -1
        ref = 0.0
        for key, a in models.items():
            tot = sum(a.values())
            for k in TOKEN_BUCKETS:
                sums[k] += a[k]
            if tot > dominant_total:
                dominant_total = tot
                dominant = key
            rate = oc_ref_rate(*key)
            if rate is None:
                if tot:
                    name = f"{key[0]}/{key[1]}"
                    unknown[name] = unknown.get(name, 0) + tot
                continue
            ref += oc_ref_cost(a, rate)
        if dominant is None:
            try:
                mo = json.loads(model_raw) if model_raw else {}
                if not isinstance(mo, dict):
                    mo = {}
            except Exception:
                mo = {}
            dominant = (str(mo.get("providerID") or ""), str(mo.get("id") or ""))
        rate = oc_ref_rate(*dominant)
        if rate is not None:
            residual = {k: max(0, summary[k] - sums[k]) for k in TOKEN_BUCKETS}
            ref += oc_ref_cost(residual, rate)
        elif not models:
            tot = sum(summary.values())
            if tot:
                name = f"{dominant[0]}/{dominant[1]}"
                unknown[name] = unknown.get(name, 0) + tot
        costs[sid] = ref
    return costs, unknown


def compute_all():
    """Kumpulkan OC + AGY (masing-masing toleran kegagalan), finalize, plus meta OC."""
    buckets = {}
    try:
        collect_opencode(buckets)
    except Exception:
        pass
    try:
        collect_antigravity(buckets)
    except Exception:
        pass
    projects, totals = finalize_buckets(buckets)
    totals["oc_models_without_rate"] = dict(LAST_OC_META.get("unknown_models") or {})
    totals["oc_earliest_session_ms"] = int(LAST_OC_META.get("earliest_session_ms") or 0)
    return projects, totals


def collect_opencode(buckets):
    if not OC_DB.exists():
        return
    try:
        con = sqlite3.connect(f"file:{OC_DB}?mode=ro", uri=True, timeout=2)
    except Exception:
        return
    try:
        # Durasi aktif agregat per session dari pesan assistant
        dur_by_session = {}
        q_dur = """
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
        try:
            for sid, ms in con.execute(q_dur):
                dur_by_session[sid] = int(ms or 0)
        except Exception:
            pass

        try:
            ref_costs, unknown = oc_session_ref_costs(con)
        except Exception:
            ref_costs, unknown = {}, {}
        LAST_OC_META["unknown_models"] = unknown
        try:
            row_min = con.execute("SELECT MIN(time_created) FROM session_v2").fetchone()
            LAST_OC_META["earliest_session_ms"] = int((row_min or [0])[0] or 0)
        except Exception:
            LAST_OC_META["earliest_session_ms"] = 0

        q_s = """
            SELECT s.id,
                   COALESCE(NULLIF(s.directory, ''), (SELECT p.worktree FROM project p WHERE p.id = s.project_id)) AS folder,
                   s.cost,
                   COALESCE(s.tokens_input, 0), COALESCE(s.tokens_output, 0), COALESCE(s.tokens_reasoning, 0),
                   COALESCE(s.tokens_cache_read, 0), COALESCE(s.tokens_cache_write, 0)
            FROM session_v2 s
        """
        for sid, folder, cost, ti, to, tr, tcr, tcw in con.execute(q_s):
            p = norm_dir(folder)
            if not p:
                continue
            b = buckets.setdefault(p, new_bucket(p))
            oc = b["oc"]
            oc["sessions"] += 1
            oc["input"] += int(ti or 0)
            oc["output"] += int(to or 0)
            oc["reasoning"] += int(tr or 0)
            oc["cache_read"] += int(tcr or 0)
            oc["cache_write"] += int(tcw or 0)
            oc["cost_native_usd"] += float(cost or 0.0)
            oc["cost_est_usd"] += float(ref_costs.get(sid, 0.0))
            b["active_ms"] += max(0, int(dur_by_session.get(sid, 0)))
    except Exception:
        pass
    finally:
        try:
            con.close()
        except Exception:
            pass


def collect_antigravity(buckets):
    if not AGY_CONV_DIR.is_dir():
        return
    ws_by_cid = {}
    if AGY_SUM_DB.exists():
        try:
            sc = sqlite3.connect(f"file:{AGY_SUM_DB}?mode=ro", uri=True, timeout=2)
            try:
                for cid, wuris in sc.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries"):
                    try:
                        arr = json.loads(wuris or "[]")
                        if arr and isinstance(arr[0], str):
                            p = uri_to_path(arr[0])
                            if p:
                                ws_by_cid[cid] = p
                    except Exception:
                        pass
            finally:
                sc.close()
        except Exception:
            pass

    db_files = sorted(AGY_CONV_DIR.glob("*.db"))
    for f in db_files:
        cid = f.stem
        folder = ws_by_cid.get(cid)
        try:
            con = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=1.5)
        except Exception:
            continue
        try:
            inp = cr = out = active_ms = 0
            rows = con.execute("SELECT metadata FROM steps WHERE step_type=15 AND metadata IS NOT NULL")
            for (meta,) in rows:
                if not meta:
                    continue
                fs = parse_fields(meta)
                start_ms = None
                end_ms = None
                usage = None
                for fn, wt, v in fs:
                    if wt == 2 and fn == 1 and start_ms is None:
                        start_ms = ts_seconds(v)
                    elif wt == 2 and fn == 6 and end_ms is None:
                        end_ms = ts_seconds(v)
                    elif wt == 2 and fn == 9 and usage is None:
                        u_in = u_cr = u_out = 0
                        for sfn, swt, sv in parse_fields(v):
                            if swt == 0:
                                if sfn == 2:
                                    u_in = int(sv)
                                elif sfn == 5:
                                    u_cr = int(sv)
                                elif sfn == 3:
                                    u_out = int(sv)
                        usage = (u_in, u_cr, u_out)
                if usage:
                    u_in, u_cr, u_out = usage
                    inp += u_in
                    cr += u_cr
                    out += u_out
                if start_ms is not None and end_ms is not None:
                    d = end_ms - start_ms
                    # Batas wajar satu panggilan model: maksimal 1 jam (cegah outlier timestamp)
                    if 0 <= d <= 3_600_000:
                        active_ms += d
            if (inp + cr + out) == 0 and active_ms == 0:
                continue
            folder = folder or f"(Tanpa folder) {cid[:8]}"
            b = buckets.setdefault(folder, new_bucket(folder))
            ag = b["agy"]
            ag["conversations"] += 1
            ag["input"] += inp
            ag["cache_read"] += cr
            ag["output"] += out
            est = (inp * AGY_REF_IN + cr * AGY_REF_CR + out * AGY_REF_OUT) / 1_000_000.0
            ag["cost_est_usd"] += est
            b["active_ms"] += active_ms
        except Exception:
            pass
        finally:
            try:
                con.close()
            except Exception:
                pass


def finalize_buckets(buckets):
    out_list = []
    totals = new_bucket("__all__")
    for p, b in buckets.items():
        b["name"] = os.path.basename(p.rstrip("/")) or p
        for src in ("oc", "agy"):
            s = b[src]
            s["tokens_total"] = sum(s[k] for k in TOKEN_BUCKETS)
            s["cost_native_usd"] = round(s["cost_native_usd"], 6)
            s["cost_est_usd"] = round(s["cost_est_usd"], 6)
        # Field datar lama dipertahankan = jumlah kedua sumber (kompatibel main.js).
        for k in TOKEN_BUCKETS:
            b[k] = b["oc"][k] + b["agy"][k]
        b["tokens_total"] = sum(b[k] for k in TOKEN_BUCKETS)
        b["sessions_oc"] = b["oc"]["sessions"]
        b["conversations_agy"] = b["agy"]["conversations"]
        b["cost_native_usd"] = round(b["oc"]["cost_native_usd"] + b["agy"]["cost_native_usd"], 6)
        b["cost_est_oc_usd"] = b["oc"]["cost_est_usd"]
        b["cost_est_agy_usd"] = b["agy"]["cost_est_usd"]
        # cost_est_usd kini = total estimasi referensi (OpenCode + Antigravity);
        # rumus cost_usd = native + estimasi tidak berubah.
        b["cost_est_usd"] = round(b["cost_est_oc_usd"] + b["cost_est_agy_usd"], 6)
        b["cost_usd"] = round(b["cost_native_usd"] + b["cost_est_usd"], 6)
        b["active_ms"] = int(b["active_ms"])
        if b["tokens_total"] == 0 and b["active_ms"] == 0 and b["cost_usd"] == 0:
            continue
        out_list.append(b)
    out_list.sort(key=lambda b: b["tokens_total"], reverse=True)

    for b in out_list:
        for k in TOKEN_BUCKETS + ("tokens_total",):
            totals[k] += b[k]
        for k in ("cost_native_usd", "cost_est_usd", "cost_usd", "cost_est_oc_usd", "cost_est_agy_usd"):
            totals[k] += b[k]
        totals["active_ms"] += b["active_ms"]
        totals["sessions_oc"] += b["sessions_oc"]
        totals["conversations_agy"] += b["conversations_agy"]
        for src in ("oc", "agy"):
            ts = totals[src]
            bs = b[src]
            for k in TOKEN_BUCKETS + ("tokens_total",):
                ts[k] += bs[k]
            ts["cost_native_usd"] += bs["cost_native_usd"]
            ts["cost_est_usd"] += bs["cost_est_usd"]
            ts["sessions"] += bs["sessions"]
            ts["conversations"] += bs["conversations"]
    totals["project_count"] = len(out_list)
    for k in ("cost_native_usd", "cost_est_usd", "cost_usd", "cost_est_oc_usd", "cost_est_agy_usd"):
        totals[k] = round(totals[k], 6)
    for src in ("oc", "agy"):
        totals[src]["cost_native_usd"] = round(totals[src]["cost_native_usd"], 6)
        totals[src]["cost_est_usd"] = round(totals[src]["cost_est_usd"], 6)
    return out_list, totals


def compute_antri_workers():
    antri = []
    try:
        ledger = {}
        if TASK_LEDGER.exists():
            ledger = json.loads(TASK_LEDGER.read_text(encoding="utf-8")) or {}
        p = subprocess.run(
            ["hc", "ls", "--json", "--label", "harness.role=worker"],
            capture_output=True, text=True, timeout=10,
        )
        if p.returncode != 0:
            return antri
        d = json.loads(p.stdout)
        terms = d.get("terminals", []) if isinstance(d, dict) else d
        now_ms = int(time.time() * 1000)
        for t in terms:
            if t.get("state") != "live":
                continue
            st = t.get("status")
            if st in ("working", "blocked", "error"):
                continue
            rec = ledger.get(t.get("address"))
            if rec and (now_ms - int(rec.get("sent_at_ms", 0))) <= ANTRI_WINDOW_MS:
                antri.append(t["address"])
    except Exception:
        pass
    return antri


def main():
    projects, totals = compute_all()
    print(json.dumps({
        "ok": True,
        "generated_at_ms": int(time.time() * 1000),
        "projects_usage": projects,
        "totals": totals,
        "antri_workers": compute_antri_workers(),
        "agy_ref_rates_per_m": {"input": AGY_REF_IN, "cache_read": AGY_REF_CR, "output": AGY_REF_OUT},
        "oc_ref_rates_per_m": OC_REF_RATES,
        "oc_ref_source": OC_REF_SOURCE,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
