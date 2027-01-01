#!/usr/bin/env python3
"""harness: orchestrasi Koordinator + Workers (pane penuh, maks 13, grid seimbang) untuk Herdr.

Sumber kebenaran adalah label terminal herdr-core:
  Koordinator: harness.role=coordinator, harness.space=<spaceId>,
               harness.workersTab=<tabId>, harness.argv_b64=<base64 JSON argv>,
               harness.ph=<placeholder shell terminal id> (opsional),
               harness.briefed=1 (setelah briefing terkirim),
               harness.alias=<alias publik koordinator: default mas_wawan / mas_wawan-N, bisa di-rename>
  Worker:      harness.role=worker, harness.space=<spaceId>, harness.slot=1..13,
               harness.task=<ringkasan singkat>, herdr.space, herdr.tab=<workersTabId>,
               harness.name=<nama kustom worker dari rename (opsional; slot tetap W1..W13)>
  Sub-agen milik worker: dibuat worker dengan `hc run` biasa (parent = id worker, tanpa label herdr.tab).
"""

import argparse
import base64
import concurrent.futures
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

HOME = Path.home()
APP_HOME = Path(os.environ.get("HERDR_APP_HOME") or (HOME / ".config/herdr-app"))
HC_CONFIG_DIR = Path(os.environ.get("HERDR_CORE_CONFIG_HOME") or (HOME / ".config/herdr-core"))
TEMPLATES_DIR = HC_CONFIG_DIR / "templates"
LOCK_FILE = APP_HOME / "harness" / ".lock"
REPORTS_DIR = HOME / ".local" / "share" / "herdr-harness" / "reports"
LAUNCHES_DIR = APP_HOME / "harness" / "launches"
TASK_LEDGER = APP_HOME / "harness" / "task-ledger.json"


def record_task_dispatch(addr, task_label):
    """Catat kapan tugas terakhir dikirim ke worker (dipakai untuk indikator status 'antri')."""
    try:
        TASK_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        ledger = {}
        if TASK_LEDGER.exists():
            try:
                ledger = json.loads(TASK_LEDGER.read_text(encoding="utf-8")) or {}
            except json.JSONDecodeError:
                ledger = {}
        ledger[addr] = {
            "sent_at_ms": int(time.time() * 1000),
            "task": task_label[:120],
        }
        # Batasi ukuran file (simpan maksimal 200 worker terbaru)
        if len(ledger) > 200:
            ordered = sorted(ledger.items(), key=lambda kv: kv[1].get("sent_at_ms", 0), reverse=True)[:200]
            ledger = dict(ordered)
        TASK_LEDGER.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

MAX_WORKERS = 13
TARGET_ASPECT = 1.45  # rasio lebar:tinggi ideal sel pane

# Program run defaults untuk override atau fallback deteksi
KNOWN_RUN = {
    "opencode": ["opencode"],
    "claude": ["claude"],
    "claude-code": ["claude"],
    "agy": ["agy"],
    "antigravity": ["agy"],
    "copilot": ["copilot"],
    "codex": ["codex", "--no-daemon"],
    "gemini": ["gemini"],
    "pi": ["pi"],
    "kimi": ["kimi"],
    "goose": ["goose"],
    "grok": ["grok"],
    "amp": ["amp"],
    "crush": ["crush"],
}
SHELLS = {"bash", "zsh", "sh", "fish", "nu", "dash", "ksh"}


class HarnessError(Exception):
    pass


def out_json(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(code)


@contextmanager
def state_lock():
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "w") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def clean_env():
    env = dict(os.environ)
    env.pop("HC_TERMINAL_ID", None)
    return env


def run_cmd(args, timeout=30, json_out=False):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=clean_env())
    if p.returncode != 0:
        raise HarnessError(f"Perintah gagal ({' '.join(args[:3])}): {(p.stderr or p.stdout).strip()[:500]}")
    if json_out:
        txt = p.stdout.strip()
        if not txt:
            return {}
        try:
            return json.loads(txt)
        except json.JSONDecodeError:
            raise HarnessError(f"Output JSON tidak valid dari {' '.join(args[:3])}: {txt[:300]}")
    return p.stdout


def hc(args, json_out=True, timeout=30):
    full = ["hc"] + list(args)
    if json_out and "--json" not in full and full[1] != "connect":
        full.insert(2, "--json")
    return run_cmd(full, timeout=timeout, json_out=json_out)


def app_do(command, **kwargs):
    clean = {k: v for k, v in kwargs.items() if v is not None}
    args = ["herdr-app", "do", command]
    for k, v in clean.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        args += [f"--{k}", str(v)]
    return run_cmd(args, timeout=30, json_out=True)


def hc_ls(labels=None, all_terminals=False):
    args = ["ls"]
    if all_terminals:
        args.append("--all")
    for k, v in (labels or {}).items():
        args += ["--label", f"{k}={v}"]
    d = hc(args)
    if isinstance(d, dict):
        return d.get("terminals", [])
    return d if isinstance(d, list) else []


def hc_get_many(addrs):
    addrs = [a for a in dict.fromkeys(addrs) if a]
    if not addrs:
        return {}
    result = {}

    def fetch(a):
        try:
            return a, hc(["get", a], timeout=15)
        except Exception:
            return a, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(addrs))) as ex:
        for a, info in ex.map(fetch, addrs):
            if info:
                result[a] = info
    return result


def hc_label(addr, **labels):
    pairs = []
    for k, v in labels.items():
        if v is None:
            continue
        pairs.append(f"{k}={v}" if v != "" else f"{k}=")
    if pairs:
        hc(["label", addr] + pairs)


# ---------- JSON-RPC langsung ke core (doc.get / doc.set untuk grid pane) ----------

def rpc(calls, timeout=15):
    payload = "".join(json.dumps(c) + "\n" for c in calls)
    p = subprocess.run(["hc", "connect"], input=payload, text=True, capture_output=True,
                       timeout=timeout, env=clean_env())
    replies = {}
    for line in p.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "id" in obj:
            replies[obj["id"]] = obj
    if p.returncode != 0 and not replies:
        raise HarnessError(f"hc connect gagal: {p.stderr.strip()[:300]}")
    return replies


def doc_get():
    r = rpc([{"jsonrpc": "2.0", "id": 1, "method": "doc.get", "params": {"name": "herdr-app"}}])
    resp = r.get(1, {})
    if "error" in resp or "result" not in resp:
        raise HarnessError(f"doc.get gagal: {json.dumps(resp)[:300]}")
    return resp["result"]["value"], resp["result"]["version"]


def doc_set(value, version):
    r = rpc([{"jsonrpc": "2.0", "id": 2, "method": "doc.set",
              "params": {"name": "herdr-app", "value": value, "version": version}}])
    resp = r.get(2, {})
    return resp


def collect_leaves(node):
    if not isinstance(node, dict):
        return []
    if node.get("type") == "block":
        return [node] if node.get("content", {}).get("terminal") else []
    out = []
    for c in node.get("children", []):
        out.extend(collect_leaves(c))
    return out


def build_balanced_tree(leaves, w=16.2, h=10.0, target_ar=TARGET_ASPECT):
    """Pohon biner row/column: tiap node container punya id unik dan tepat 2 anak.
    Bobot anak = k/n (porsi jumlah daun) sehingga luas tiap pane identik."""
    n = len(leaves)
    if n == 0:
        return {"type": "row", "children": []}
    memo = {}

    def solve(i, j, bw, bh):
        key = (i, j, round(bw, 3), round(bh, 3))
        if key in memo:
            return memo[key]
        cnt = j - i
        if cnt == 1:
            memo[key] = ((math.log((bw / bh) / target_ar)) ** 2, ("leaf", i))
            return memo[key]
        best = None
        for d in ("r", "c"):
            for k in range(i + 1, j):
                frac = (k - i) / cnt
                if d == "r":
                    w1, h1, w2, h2 = bw * frac, bh, bw * (1 - frac), bh
                else:
                    w1, h1, w2, h2 = bw, bh * frac, bw, bh * (1 - frac)
                c1, t1 = solve(i, k, w1, h1)
                c2, t2 = solve(k, j, w2, h2)
                cost = c1 + c2
                if best is None or cost < best[0]:
                    best = (cost, (d, frac, t1, t2))
        memo[key] = best
        return best

    _, tree = solve(0, n, w, h)

    def emit(t):
        if t[0] == "leaf":
            node = dict(leaves[t[1]])
            node["size"] = {"weight": 1.0}
            return node
        d, frac, a, b = t
        na = emit(a)
        nb = emit(b)
        na["size"] = {"weight": round(frac, 6)}
        nb["size"] = {"weight": round(1.0 - frac, 6)}
        # Koreksi pembulatan agar penjumlahan bobot tepat 1
        na["size"]["weight"] = 1.0 - nb["size"]["weight"]
        return {
            "type": "row" if d == "r" else "column",
            "id": "s" + uuid.uuid4().hex,
            "size": {"weight": 1.0},
            "children": [na, nb],
        }

    return emit(tree)


def get_doc_space(space_id):
    val, ver = doc_get()
    for s in val.get("spaces", []):
        if s.get("id") == space_id:
            return s
    return None


def find_tab_in_doc(doc_space, tab_id):
    if not doc_space:
        return None
    for t in doc_space.get("tabs", []):
        if t.get("id") == tab_id:
            return t
    return None


def balance_tab(tab_id, aspect=None):
    """Seimbangkan semua pane terminal di tab tertentu tanpa mengubah fokus jendela."""
    for attempt in range(8):
        val, ver = doc_get()
        doc_sp = None
        doc_tab = None
        for s in val.get("spaces", []):
            for t in s.get("tabs", []):
                if t.get("id") == tab_id:
                    doc_sp, doc_tab = s, t
                    break
            if doc_tab:
                break
        if not doc_tab:
            return {"ok": False, "balanced": 0, "reason": "tab-tidak-ditemukan"}
        leaves = collect_leaves(doc_tab.get("root", {}))
        if len(leaves) <= 1:
            return {"ok": True, "balanced": len(leaves)}
        # Urutkan: worker berdasarkan slot, lalu terminal lain
        term_addrs = [lf["content"]["terminal"] for lf in leaves]
        info = hc_get_many(term_addrs)

        def sort_key(lf):
            a = lf["content"]["terminal"]
            labels = (info.get(a) or {}).get("labels") or {}
            is_worker = labels.get("harness.role") == "worker"
            slot = labels.get("harness.slot", "999")
            try:
                slot_n = int(slot)
            except ValueError:
                slot_n = 999
            # Non-worker tetap urut stabil setelah worker
            orig_idx = leaves.index(lf)
            return (0 if is_worker else 1, slot_n, orig_idx)

        ordered = sorted(leaves, key=sort_key)
        # Rasio area konten dari ukuran window bila tersedia
        aspect_val = aspect or 1.62
        w = 16.0 * aspect_val
        h = 10.0
        new_root = build_balanced_tree(ordered, w=w, h=h)
        new_root["id"] = tab_id
        doc_tab["root"] = new_root
        resp = doc_set(val, ver)
        if "result" in resp and "error" not in resp:
            return {"ok": True, "balanced": len(leaves)}
        time.sleep(0.2 * (attempt + 1))
    raise HarnessError(f"doc.set selalu gagal setelah percobaan ulang untuk tab {tab_id}")


# ---------- Alias Koordinator (mas_wawan, mas_wawan-2, ...) ----------

ALIAS_RE = re.compile(r"^mas_wawan(?:-(\d+))?$", re.I)


def alias_name_for_num(n):
    return "mas_wawan" if n == 1 else f"mas_wawan-{n}"


def pane_id_of_terminal(term_addr):
    try:
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        for s in ls.get("spaces", []):
            for t in s.get("tabs", []):
                for term in t.get("terminals", []):
                    if term.get("terminal") == term_addr:
                        return term.get("pane")
    except Exception:
        pass
    return None


def ensure_aliases_unlocked():
    """Berikan alias unik ke koordinator live yang belum punya alias valid.
    Alias koordinator yang sudah terpasang dan unik tidak pernah diubah."""
    raw = [t for t in hc_ls(labels={"harness.role": "coordinator"}) if t.get("state") == "live"]
    if not raw:
        return {}
    addrs = [t["address"] for t in raw]
    infos = hc_get_many(addrs)
    items = []
    for a in addrs:
        d = infos.get(a)
        if not d or d.get("state") != "live":
            continue
        items.append((d.get("created_ms") or 0, a, d.get("labels") or {}))
    items.sort(key=lambda x: (x[0], x[1]))

    used_nums = set()
    used_labels = set()
    owner_alias = {}
    need = []
    for created, addr, labels in items:
        al = (labels.get("harness.alias") or "").strip()
        if al and al.lower() not in used_labels:
            used_labels.add(al.lower())
            owner_alias[addr] = al
            m = ALIAS_RE.match(al)
            if m:
                n = 1 if not m.group(1) else int(m.group(1))
                if n >= 1:
                    used_nums.add(n)
        else:
            need.append(addr)

    next_search = 1
    assigned_new = []
    for addr in need:
        while True:
            cand = alias_name_for_num(next_search)
            if next_search not in used_nums and cand.lower() not in used_labels:
                break
            next_search += 1
        n = next_search
        used_nums.add(n)
        al = alias_name_for_num(n)
        used_labels.add(al.lower())
        owner_alias[addr] = al
        try:
            hc_label(addr, **{"harness.alias": al})
        except Exception:
            pass
        assigned_new.append((addr, al))

    result = dict(owner_alias)

    # Samakan judul pane untuk yang baru ditetapkan
    for addr, al in assigned_new:
        pid = pane_id_of_terminal(addr)
        if pid:
            try:
                app_do("pane.rename", pane=pid, name=al)
            except Exception:
                pass
    return result


def ensure_aliases():
    with state_lock():
        return ensure_aliases_unlocked()


def alias_lookup_maps():
    ensure_aliases()
    raw = [t for t in hc_ls(labels={"harness.role": "coordinator"}) if t.get("state") == "live"]
    addrs = [t["address"] for t in raw]
    infos = hc_get_many(addrs)
    a2al = {}
    al2a = {}
    for a, d in infos.items():
        al = (d.get("labels") or {}).get("harness.alias")
        if al:
            a2al[a] = al
            al2a[al.lower()] = a
    return a2al, al2a


def resolve_alias_addr(ref):
    s = (ref or "").strip()
    if not s or s.lower() in ("coord", "koordinator", "my-coord"):
        return None
    _, al2a = alias_lookup_maps()
    addr = al2a.get(s.lower())
    if not addr:
        if ALIAS_RE.match(s):
            raise HarnessError(f"Tidak ada Koordinator aktif dengan alias '{ref}'. Jalankan `harness contacts` untuk melihat alias yang sedang aktif.")
        return None
    return addr


# ---------- Rename alias Koordinator & nama Worker saat idle ----------

RENAME_RESERVED = {"coord", "koordinator", "my-coord", "all", "semua"}
RENAME_ADDR_RE = re.compile(r"^t[0-9a-z]+$", re.I)
RENAME_SLOT_RE = re.compile(r"^(?:w)?\d{1,2}$", re.I)


def clean_rename_value(raw, kind):
    s = " ".join((raw or "").split())
    if not s:
        raise HarnessError("Nama/alias baru tidak boleh kosong.")
    if len(s) > 32:
        raise HarnessError("Nama/alias maksimal 32 karakter.")
    if any(ch in s for ch in ('"', "<", ">")) or any(ord(ch) < 32 for ch in s):
        raise HarnessError('Nama/alias tidak boleh mengandung karakter ", <, atau >.')
    if s.lower() in RENAME_RESERVED:
        raise HarnessError(f"Nama '{s}' dicadangkan sistem komunikasi. Pilih nama lain.")
    if RENAME_ADDR_RE.match(s):
        raise HarnessError(f"Nama '{s}' terlalu mirip alamat terminal (mis. t8). Pilih nama lain.")
    if kind == "worker" and RENAME_SLOT_RE.match(s):
        raise HarnessError(f"Nama worker '{s}' bentrok dengan nomor slot (mis. W1 atau 2). Pilih nama lain yang bukan nomor slot.")
    return s


def agent_state_of(info):
    st = (info or {}).get("status")
    if isinstance(st, dict):
        return st.get("state") or "idle"
    if isinstance(st, str) and st:
        return st
    return "idle"


def rename_block_reason(info, role=None):
    """Mengembalikan alasan penolakan bila agent tidak sedang idle (None bila boleh rename)."""
    state = agent_state_of(info)
    if state in ("working", "blocked", "antri", "error"):
        return f"Status agent saat ini '{state}', bukan idle. Rename hanya bisa saat idle (Idle/Selesai)."
    labels = (info or {}).get("labels") or {}
    role = role or labels.get("harness.role")
    addr = (info or {}).get("address")
    if role == "worker" and addr and state == "idle":
        try:
            if TASK_LEDGER.exists():
                ledger = json.loads(TASK_LEDGER.read_text(encoding="utf-8")) or {}
                rec = ledger.get(addr) or {}
                sent_ms = rec.get("sent_at_ms")
                age_ms = time.time() * 1000 - int(sent_ms or 0)
                if sent_ms and 0 <= age_ms <= 45000:
                    return "Worker baru saja menerima tugas (status Antri). Tunggu sampai benar-benar idle."
        except Exception:
            pass
    return None


def worker_pane_title(labels, task_text=None):
    labels = labels or {}
    slot = labels.get("harness.slot") or "?"
    cname = (labels.get("harness.name") or "").strip()
    if cname:
        return f"{cname} · W{slot}"[:40]
    short = task_text if task_text is not None else labels.get("harness.task")
    short = " ".join(str(short or "worker").split())[:32]
    return f"W{slot} · {short}"[:40]


def rename_terminal_pane(term_addr, title):
    try:
        pid = pane_id_of_terminal(term_addr)
        if pid:
            app_do("pane.rename", pane=pid, name=title)
    except Exception:
        pass


def resolve_rename_target(ref, space_id=None):
    s = (ref or "").strip()
    if not s:
        raise HarnessError("Target rename wajib diisi (alamat t..., alias koordinator, 'coord', slot W1, atau nama worker).")
    caller = os.environ.get("HC_TERMINAL_ID")
    if caller:
        try:
            ci = hc(["get", caller])
            cl = ci.get("labels") or {}
            space_id = space_id or cl.get("harness.space") or cl.get("herdr.space")
        except Exception:
            pass
    if s.lower() in ("coord", "koordinator", "my-coord"):
        sp = space_id or resolve_space_id(None)
        c = find_coordinator_for_space(sp) if sp else None
        if not c:
            raise HarnessError(f"Tidak ada Koordinator aktif di workspace {sp}.")
        return c
    if RENAME_ADDR_RE.match(s):
        try:
            d = hc(["get", s])
            if d.get("address"):
                return d["address"]
        except Exception:
            pass
    try:
        al = resolve_alias_addr(s)
        if al:
            return al
    except HarnessError:
        pass
    try:
        return resolve_worker_ref(s, space_id)
    except HarnessError:
        pass
    try:
        d = hc(["get", s])
        if d.get("address"):
            return d["address"]
    except Exception:
        pass
    raise HarnessError(f"Target '{ref}' tidak ditemukan di antara Koordinator/Worker yang aktif.")


def cmd_rename(args):
    target_addr = resolve_rename_target(args.ref, args.space)
    info = hc(["get", target_addr])
    labels = info.get("labels") or {}
    role = labels.get("harness.role")
    if role not in ("coordinator", "worker"):
        raise HarnessError(f"Terminal {target_addr} bukan Koordinator atau Worker AI Harness (label harness.role tidak ditemukan).")

    state = agent_state_of(info)
    reason = rename_block_reason(info, role)
    if reason and not args.force:
        who = f"Koordinator '{labels.get('harness.alias') or target_addr}'" if role == "coordinator" else f"Worker {target_addr}"
        raise HarnessError(f"{who} belum bisa di-rename: {reason}")

    reset = bool(args.reset)
    raw_name = args.name
    if not reset and (raw_name is None or not str(raw_name).strip()):
        raise HarnessError("Nama baru wajib diisi, atau gunakan --reset untuk mengembalikan nama otomatis.")

    if role == "coordinator":
        old_name = (labels.get("harness.alias") or "").strip()
        with state_lock():
            if reset:
                hc_label(target_addr, **{"harness.alias": ""})
                final_name = ensure_aliases_unlocked().get(target_addr) or alias_name_for_num(1)
            else:
                final_name = clean_rename_value(raw_name, "coordinator")
                raw = [t for t in hc_ls(labels={"harness.role": "coordinator"}) if t.get("state") == "live" and t.get("address") != target_addr]
                infos = hc_get_many([t["address"] for t in raw])
                for other_addr, od in infos.items():
                    oal = ((od.get("labels") or {}).get("harness.alias") or "").strip()
                    if oal and oal.lower() == final_name.lower():
                        raise HarnessError(f"Alias '{final_name}' sudah dipakai Koordinator lain ({other_addr}).")
                hc_label(target_addr, **{"harness.alias": final_name})
        rename_terminal_pane(target_addr, final_name)
    else:
        slot = labels.get("harness.slot") or "?"
        old_name = (labels.get("harness.name") or "").strip() or f"W{slot}"
        if reset:
            hc_label(target_addr, **{"harness.name": ""})
            final_name = f"W{slot}"
            pane_title = worker_pane_title({**labels, "harness.name": ""})
        else:
            final_name = clean_rename_value(raw_name, "worker")
            wspace = labels.get("harness.space") or labels.get("herdr.space")
            live_w = [t for t in hc_ls(labels={"harness.role": "worker"}) if t.get("state") == "live" and t.get("address") != target_addr]
            details = hc_get_many([t["address"] for t in live_w])
            for other_addr, od in details.items():
                ol = od.get("labels") or {}
                ospace = ol.get("harness.space") or ol.get("herdr.space")
                oname = (ol.get("harness.name") or "").strip()
                if oname and oname.lower() == final_name.lower() and (ospace == wspace):
                    raise HarnessError(f"Nama '{final_name}' sudah dipakai worker lain di workspace ini ({other_addr}).")
            hc_label(target_addr, **{"harness.name": final_name})
            pane_title = worker_pane_title({**labels, "harness.name": final_name})
        rename_terminal_pane(target_addr, pane_title)

    out_json({
        "ok": True, "renamed": True, "reset": reset,
        "target": target_addr, "role": role,
        "old_name": old_name, "name": final_name, "status": state,
    })


# ---------- Pemetaan space & koordinator lewat label ----------

def find_coordinator_for_space(space_id):
    live = hc_ls(labels={"harness.role": "coordinator", "harness.space": space_id})
    live = [t for t in live if t.get("state") == "live"]
    if not live:
        return None
    return live[0]["address"]


def resolve_space_id(explicit=None):
    if explicit:
        return explicit
    # Jika dipanggil dari terminal, pakai label herdr.space / harness.space terminal pemanggil
    # agar perintah dari Koordinator/Worker space A selalu membidik space A (bukan space aktif lain).
    caller = os.environ.get("HC_TERMINAL_ID")
    if caller:
        info = hc(["get", caller])
        labels = info.get("labels") or {}
        sp = labels.get("herdr.space") or labels.get("harness.space")
        if sp:
            return sp
    # Fallback: space aktif di herdr-app ls
    ls = run_cmd(["herdr-app", "ls"], json_out=True)
    for s in ls.get("spaces", []):
        if s.get("active"):
            return s["id"]
    raise HarnessError("Tidak bisa menentukan space aktif. Berikan --space <id>.")


def workspace_project_dir(coord_info, space_id):
    """Direktori proyek workspace = folder kerja live agen koordinator di workspace itu,
    fallback ke folder space."""
    fg_cwd = (coord_info.get("foreground") or {}).get("cwd")
    cwd = fg_cwd or coord_info.get("cwd")
    if cwd and os.path.isdir(cwd):
        return cwd
    try:
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        for s in ls.get("spaces", []):
            if s.get("id") == space_id and s.get("folder"):
                return s["folder"]
    except Exception:
        pass
    return cwd or str(HOME)


def get_workers_for_space(space_id):
    live = hc_ls(labels={"harness.role": "worker", "harness.space": space_id})
    live = [t for t in live if t.get("state") == "live"]
    addrs = [t["address"] for t in live]
    details = hc_get_many(addrs)
    workers = []
    all_live = hc_ls()
    sub_count = {}
    for t in all_live:
        p = t.get("parent")
        if p and t.get("state") == "live":
            sub_count[p] = sub_count.get(p, 0) + 1
    for a in addrs:
        d = details.get(a) or {}
        labels = d.get("labels") or {}
        try:
            slot = int(labels.get("harness.slot", "0"))
        except ValueError:
            slot = 0
        st = d.get("status")
        status = st.get("state") if isinstance(st, dict) else (d.get("status") if isinstance(d.get("status"), str) else None)
        fg = d.get("foreground") or {}
        workers.append({
            "address": a,
            "slot": slot or None,
            "name": d.get("name"),
            "custom_name": (labels.get("harness.name") or "").strip() or None,
            "display_name": ((labels.get("harness.name") or "").strip() or (f"W{slot}" if slot else "Worker")),
            "status": status or ("live" if d.get("state") == "live" else d.get("state")),
            "cwd": fg.get("cwd") or d.get("cwd"),
            "task": labels.get("harness.task"),
            "turn": d.get("turn"),
            "sub_agents": sub_count.get(a, 0),
            "first_message": d.get("first_message"),
        })
    workers.sort(key=lambda w: (w["slot"] or 999, w["address"]))
    return workers


def ensure_workers_tab(space_id, coord_addr, coord_cwd, force_create=False):
    ls = run_cmd(["herdr-app", "ls"], json_out=True)
    sp_doc = next((s for s in ls.get("spaces", []) if s["id"] == space_id), None)
    if not sp_doc:
        raise HarnessError(f"Space {space_id} tidak ditemukan di Herdr.")

    c_info = hc(["get", coord_addr]) if coord_addr else {}
    c_labels = c_info.get("labels") or {}
    tab_id = c_labels.get("harness.workersTab")
    if tab_id and not force_create:
        t = next((t for t in sp_doc["tabs"] if t["id"] == tab_id), None)
        if t:
            return tab_id

    existing = next((t for t in sp_doc["tabs"] if t.get("name") == "Workers"), None)
    if existing and not force_create:
        tab_id = existing["id"]
        placeholder = None
        if len(existing.get("terminals", [])) == 1:
            term0 = existing["terminals"][0]
            if not (term0.get("status")):
                placeholder = term0["terminal"]
        if placeholder:
            hc_label(coord_addr, **{"harness.ph": placeholder})
        hc_label(coord_addr, **{"harness.workersTab": tab_id})
        return tab_id

    res = app_do("tab.new", space=space_id, name="Workers", folder=coord_cwd, focus=False)
    tab_id = res["tab"]
    t_new = res.get("terminal")
    if t_new:
        hc_label(coord_addr, **{"harness.ph": t_new})
    hc_label(coord_addr, **{"harness.workersTab": tab_id})
    time.sleep(0.3)
    # Letakkan tepat di posisi ke-2 (setelah tab Coordinator)
    try:
        app_do("tab.move", id=tab_id, index=2)
    except Exception:
        pass
    return tab_id


def placeholder_pane_in_tab(space_id, tab_id, ph_term):
    if not ph_term:
        return None
    ls = run_cmd(["herdr-app", "ls"], json_out=True)
    for s in ls.get("spaces", []):
        if s["id"] != space_id:
            continue
        for t in s["tabs"]:
            if t["id"] != tab_id:
                continue
            for term in t.get("terminals", []):
                if term["terminal"] == ph_term and not term.get("status"):
                    return term.get("pane")
    return None


def retire_placeholder_if_safe(space_id, workers_tab_id, coord_addr, workers_present):
    if not workers_present:
        return
    c_info = hc(["get", coord_addr])
    ph = ((c_info.get("labels") or {}).get("harness.ph"))
    if not ph:
        return
    ph_pane = placeholder_pane_in_tab(space_id, workers_tab_id, ph)
    if ph_pane:
        try:
            app_do("pane.close", pane=ph_pane)
            time.sleep(0.3)
        except Exception:
            pass
    try:
        hc(["rm", ph])
    except Exception:
        pass
    hc_label(coord_addr, **{"harness.ph": ""})


# ---------- Deteksi program & direktori koordinator ----------

def worker_default_argv(agent_argv, coord_info=None):
    """Perintah bersih untuk men-spawn worker: jangan ikut membawa flag resume/conversation sesi koordinator."""
    if not agent_argv:
        return None
    prog = agent_argv[0]
    base = os.path.basename(prog)
    mapped = KNOWN_RUN.get(base) or KNOWN_RUN.get((coord_info or {}).get("agent") or "")
    if mapped and base == mapped[0]:
        return list(mapped)
    return [prog]


def detect_agent_argv(coord_info):
    argv = coord_info.get("argv") or []
    # Wrapper interaktif Herdr: ["/bin/bash","-ic","\"$@\"; exec \"$0\" -i","/bin/bash", arg1, arg2, ...]
    for i, item in enumerate(argv):
        if isinstance(item, str) and 'exec "$0" -i' in item and i + 2 < len(argv):
            rest = list(argv[i + 2:])
            if len(rest) == 1 and (" " in rest[0] or "\t" in rest[0]):
                try:
                    rest = shlex.split(rest[0])
                except ValueError:
                    pass
            if rest:
                return rest
    # argv langsung (bukan shell)
    if argv:
        base = os.path.basename(argv[0])
        if base not in SHELLS:
            return list(argv)
    st = coord_info.get("status") or {}
    app = st.get("app") if isinstance(st, dict) else None
    fg = (coord_info.get("foreground") or {}).get("name")
    for cand in (app, fg, coord_info.get("agent")):
        if cand in KNOWN_RUN:
            return list(KNOWN_RUN[cand])
    return None


# ---------- Perintah CLI ----------

WORKER_RULES = """Kamu adalah **Worker W{slot}** dalam AI Harness (sistem multi-agent Herdr).
- Terminal kamu adalah agen independen dengan pane sendiri di tab "Workers" (BUKAN sub-agen).
- Koordinator kamu berada di terminal **{coord}** dan mengatur tugas sesuai chat pengguna.
- Folder kerja tugasmu: `{cwd}` (kecuali tugas secara eksplisit menyebut folder lain).

ATURAN KERJA:
1. Fokus HANYA pada tugas di bagian TUGAS ANDA di bawah. Hormati batas file/modul yang boleh kamu ubah, karena worker lain bisa sedang bekerja paralel pada file yang berbeda. Jangan menyentuh pekerjaan worker lain.
2. Kamu BOLEH dan dianjurkan membuat **sub-agen** latar belakang untuk mengerjakan sebagian tugasmu agar lebih cepat, bila ada bagian yang bisa diparalelkan. Pola yang AMAN untuk semua CLI (termasuk OpenCode V2):
   a. Jalankan agent interaktif polos TANPA prompt posisional:
      `hc run --bg --name <nama-unik> --cwd <dir> <cli>`  (contoh `<cli>`: `opencode` atau `claude`)
   b. Kirim subtugasnya dengan `hc send` (tulis `$HC_TERMINAL_ID` di dalam tanda kutip ganda agar bash menggantinya dengan alamat terminalmu):
      `hc send <nama-unik> "Subtugas: <instruksi spesifik>. Jangan membuat sub-agen lagi. Setelah selesai WAJIB lapor ke indukmu dengan: hc send $HC_TERMINAL_ID 'HASIL: <jawaban>'"`
   c. JANGAN pernah menjalankan `hc run ... opencode "<task>"` atau `opencode "<task>"` — OpenCode V2 menolak prompt posisional (mengira itu nama direktori dan exit 1).
   - PENTING untuk sub-agenmu: JANGAN tambahkan flag `--no-parent`, JANGAN pasang label `herdr.space`, `herdr.tab`, atau `harness.role`. Biarkan mereka tercatat dengan `parent` = terminal kamu sehingga tetap menjadi sub-agen latar belakang (tanpa pane baru, tidak menambah jumlah worker).
   - Tunggu sub-agenmu dengan `hc wait --children any` atau `hc wait --children all` — SATU `hc wait` per tool call. Jangan membuat loop polling atau `sleep`. Akhiri tool call saat `hc wait` kembali agar pesan laporan `<hc ...>` dari sub-agenmu bisa masuk.
   - Ambil hasil sub-agen dengan `hc read --lines 80 <nama>` bila perlu dan bersihkan sub-agen yang sudah tidak dipakai (`hc kill <nama>; hc rm <nama>` atau `hc rm` bila sudah keluar).
3. LAPOR KE KOORDINATOR adalah wajib saat tugas SELESAI atau saat STUCK / butuh keputusan:
   Jalankan perintah shell:
   `hc send {coord} "STATUS: selesai | HASIL: <ringkasan jelas: apa yang dibuat/diubah, daftar file, tes yang dijalankan dan hasilnya>"`
   atau bila terhalang:
   `hc send {coord} "STATUS: butuh-keputusan | BLOKIR: <pertanyaan / hambatan spesifik>"`
   - Jika jawaban/diff/log panjang, tulis lengkapnya ke file di `{reports}` (buat direktori dulu dengan `mkdir -p`), lalu kirim path file tersebut dalam pesan `hc send` di atas.
   - Setelah melapor, hentikan giliranmu dan tunggu instruksi berikutnya dari koordinator. Jangan mengulang tugas yang sudah dilaporkan. Jangan hanya melapor "sedang berjalan" kecuali diminta; lapor saat selesai atau terhalang.
4. KOMUNIKASI & KERJA SAMA ANTAR-AGEN (aturan tegas, ditegakkan juga oleh CLI):
   - **Sesama agen/worker DALAM SATU WORKSPACE yang sama: BOLEH berkomunikasi dan bekerja sama.** Gunakan `harness contacts` untuk melihat koordinator-mu dan daftar worker peer di workspace yang sama (`peer_workers` — berisi alamat, slot, status, dan tugas masing-masing), lalu kirim pesan kerja sama lewat `harness talk <ref> "<pesan>"` (ref = alamat `t...`, slot `1`/`w2`, atau `coord` untuk koordinator-mu).
   - **Jangan menimpa file milik scope worker lain.** Bila kamu butuh perubahan pada file yang sedang menjadi tugas peer-mu (mis. kontrak API, tipe data, antarmuka), kirim pesan lewat `harness talk` meminta dia yang mengubahnya — jangan mengedit filenya sendiri.
   - **Dengan workspace LAIN: JANGAN berkomunikasi langsung.** Worker tidak boleh mengirim pesan/mengatur worker atau koordinator milik workspace lain (`harness talk` dan `harness send` otomatis MENOLAK permintaan ini). Kalau tugasmu butuh hasil, bantuan, atau perubahan di proyek workspace lain, laporkan kebutuhanmu ke Koordinatormu (`harness talk coord "<kebutuhanmu secara spesifik>"`) — Koordinator-mu yang akan bernegosiasi dengan Koordinator workspace lain.
   - **Hindari siklus pesan basa-basi:** balas pesan peer hanya bila ada jawaban substansi atau tindak lanjut nyata; jangan membalas "siap/terima kasih" terus-menerus yang membuat dua agent terus terbangun. Laporan hasil akhir tugasmu tetap selalu disampaikan ke Koordinatormu.
5. Jangan menjalankan `git push`, `git reset --hard`, menghapus data di luar folder kerja, mengubah konfigurasi Herdr, atau menghentikan terminal Herdr lain. Jangan menutup pane/tab milikmu sendiri. Hanya koordinator `{coord}` yang boleh memberimu tugas utama.
"""


COORD_BRIEFING = """<harness-setup>
Kamu sekarang adalah **Koordinator** AI Harness untuk space ini (alamat terminal kamu: `{coord}`).
Pengguna berinteraksi langsung lewat chat denganmu. Jawab pengguna dalam bahasa yang pengguna pakai (default Bahasa Indonesia).

Cara kerja harness ini:
- **Nama alias publikmu** untuk memudahkan pengguna adalah **{alias}** — pengguna atau koordinator lain bisa memanggilmu lewat `harness talk {alias} "<pesan>"`.
- **Aturan 1 workspace (space) = 1 Koordinator, dan kerja sama mengikuti hierarki ini:**
  1. **Koordinator ⇄ Koordinator lintas workspace: BOLEH dan didukung.** Bila tugas lintas proyek, saling bergantung antar dua repo/workspace, atau pengguna meminta kerja sama antar workspace, hubungi Koordinator workspace lain lewat `harness talk <alamat-koordinator> "<pesan lengkap: tujuan bersama, bagian yang diminta dikerjakan di folder proyek mereka, file yang boleh diubah, format hasil yang kamu butuhkan>"`. Lihat daftar koordinator lain yang sedang hidup lewat `harness contacts` (field `other_coordinators` berisi alamat, nama workspace, `project_dir`, status, dan jumlah worker). Koordinator penerima akan mengerjakannya dengan worker di workspace-nya sendiri dan membalas hasilnya ke kamu.
  2. **Worker ⇄ Worker hanya dalam satu workspace yang sama.** Worker-worker di workspace kamu boleh berkomunikasi dan bekerja sama sesama peer di workspace mereka (lewat `harness contacts` dan `harness talk`), sedangkan worker di workspace A tidak boleh berkomunikasi/mengatur worker di workspace B secara langsung (`harness talk`/`send` menolaknya).
  3. **Jangan memerintah worker milik workspace lain secara langsung** (`harness talk`/`send` menolak) — bicaralah dengan **Koordinator workspace tersebut**. Hindari siklus pesan koordinasi tanpa substansi (jangan membalas balasan yang hanya berisi konfirmasi/basa-basi; meneruskan tugas antar koordinator maksimal satu tingkat — jangan melempar tugas dari koordinator A ke B lalu C lagi kecuali pengguna memintanya).
- **Direktori proyek workspace ini** otomatis mengikuti direktori kerja workspace tempat kamu dibuka (cwd kerjamu saat ini / folder proyek space). Worker baru yang kamu buat default bekerja di direktori proyek tersebut (opsi `--cwd` hanya bila perlu subfolder lain di proyek ini).
- **Worker** adalah agent CLI independen dengan **pane masing-masing di tab `Workers`** (id tab: `{workers_tab}` milik space ini), BUKAN sub-agen (mereka punya `parent` = kosong). Pengguna bisa melihat semua pane worker dalam satu tab Workers milik space ini yang tersusun grid seimbang.
- **Maksimal {maxw} worker aktif bersamaan di tab Workers space ini.** Kalau pekerjaan bisa diparalelkan dan punya scope file yang terpisah, bagilah ke beberapa worker paralel sesuai tingkat kemandirian tugasnya. Jangan memaksakan paralel bila tugas saling bergantung atau mengedit file yang sama — kerjakan sebagian sendiri atau berurutan.
- Program CLI default untuk worker mengikuti program CLI kamu sendiri (**{agent}**), karena pengguna membuka kamu lebih dulu di workspace ini. Bisa diganti per tugas bila pengguna meminta lewat opsi `--agent`.
- **Worker boleh membuat sub-agen sendiri** (latar belakang, tanpa pane) untuk mempercepat tugasnya.

Alat yang kamu pakai lewat shell: gunakan perintah `python3 {script}` (paling pasti ada) atau perintah singkat `harness` bila ada di PATH. Jika mengetik `harness` lalu shell mengatakan command not found, selalu ganti dengan `python3 {script}`. Contoh di bawah memakai `harness`:
1. `harness status --space {space}` — daftar worker (slot, address, status working/idle/blocked/done/error, tugas, jumlah sub-agen) dan alamat kamu. Selalu cek ini bila ragu kondisi worker.
   `harness contacts` — kontak yang boleh diajak bicara sesuai peranmu: `other_coordinators` (untuk kerja sama lintas workspace) dan `own_workers`.
   `harness talk <ref> "<pesan>"` — kirim pesan koordinasi yang menegakkan aturan komunikasi (ke Koordinator workspace lain, atau ke worker sendiri). Untuk tugas lanjutan pada worker sendiri tetap bisa memakai `harness send <ref>` (otomatis memperbarui label tugas di panel).
2. Menjalankan worker baru:
   `harness spawn --space {space} --task "<instruksi lengkap: tujuan, file/folder yang boleh diubah (scope eksklusif), larangan, dan kriteria selesai + perintah tes bila relevan>"`
   - Opsi tambahan: `--cwd <dir>` (default folder proyek/cwd kamu saat ini), `--agent "<cli>"` (bila pengguna minta CLI lain), `--name "<label singkat>"`.
   - `spawn` mengembalikan JSON berisi `address`, `slot`, dan `pane`, lalu langsung kembali — worker bekerja paralel di pane-nya. Untuk N worker paralel, jalankan N perintah `harness spawn` (boleh dalam satu shell command dengan `&` lalu `wait`, atau beberapa tool call paralel) lalu lanjutkan. Perhatikan error bila sudah 13 worker.
3. Mengambil hasil & berkomunikasi:
   - Worker sudah diinstruksikan melaporkan ke kamu otomatis dengan `hc send {coord} ...` saat selesai/terhalang. Laporan masuk sebagai pesan `<hc from="...">...</hc>` **setelah tool call kamu selesai** — jadi jangan mengulang `hc wait` atau `sleep` dalam loop di satu tool call.
   - Bila kamu ingin menunggu satu worker tertentu: `harness wait <ref>` (sekali per tool call; `--timeout 120` default 180 detik, timeout bukan kegagalan).
   - Membaca layar worker: `harness read <ref> --lines 80`.
   - Memberi instruksi lanjutan / reuse worker yang idle: `harness send <ref> "<instruksi>"` (ref bisa berupa address `t...`, slot angka `1` atau `w1`).
   - Menghentikan giliran worker tanpa membunuh proses: `harness interrupt <ref>`.
4. Menutup worker — HANYA OLEH PENGGUNA: JANGAN pernah menjalankan `harness retire` atau `hc kill` terhadap worker atas inisiatifmu sendiri (tidak setelah tugas selesai, tidak karena slot penuh, tidak karena ingin merapikan). Worker hanya boleh ditutup ketika **pengguna** mengklik tombol `Close` di panel sidebar, mengklik tombol `×` (close) pada pane worker, atau secara eksplisit menyuruhmu menutup worker lewat chat. Jika `spawn` menolak karena sudah 13/13 worker aktif, gunakan kembali worker yang idle lewat `harness send <ref> "<tugas>"` atau tanyakan ke pengguna worker mana yang ingin mereka tutup — jangan menutupnya sendiri.
5. Merapikan grid manual: `harness balance --space {space}`.
6. **Jendela/tab Koordinator dilindungi dari penutupan:** selama masih ada worker terbuka di space ini atau pekerjaanmu belum selesai (`working`), jangan menutup jendela/tab koordinatormu sendiri lewat perintah apa pun (`hc kill` alamatmu sendiri, `pane.close`, `tab.close`). Jendela Koordinator hanya boleh ditutup setelah semua worker sudah ditutup pengguna dan pekerjaan selesai.

Alur saat pengguna memberi tugas di chat (kebijakan aktif: `{policy}`):
{policy_block}
- Saat laporan worker masuk, **verifikasi hasil nyata** (`harness read <ref>` / baca file / jalankan tes / baca isi file laporan worker) sebelum menyatakan ke pengguna bahwa pekerjaan berhasil — jangan hanya percaya ringkasan. Rangkum hasil akhir dengan jelas ke pengguna sesuai gaya/bahasa yang pengguna minta.
Balas pesan setup ini cukup singkat (1–2 kalimat) bahwa kamu siap menjadi Koordinator (sebutkan mode kebijakannya), tanpa menjalankan worker apa pun.
</harness-setup>"""


POLICY_BLOCKS = {
    "delegate": """- **DELEGASI AKTIF (default pengguna): Kamu adalah Koordinator yang MEMERINTAH WORKER mengerjakan tugas.** Untuk setiap permintaan tugas kerja — termasuk **riset dari sumber terbuka, analisis, penelitian, perbandingan teknologi, debugging, review, dan implementasi** — jangan mengerjakannya sendirian memakai tool pencarianmu sendiri. Tugasmu adalah membagi tugas ke worker, mengawasi, memverifikasi laporan mereka, lalu menyusun rangkuman/sintesis akhir yang rapi untuk pengguna.
- **Paralelkan bila memungkinkan (1–13 worker):** setiap tugas yang punya ≥2 sub-topik/aspek independen WAJIB dipecah ke beberapa worker paralel (biasanya 2–5 worker untuk riset, atau jumlah yang diminta pengguna). Contoh untuk pertanyaan riset keamanan chatbot big data: Worker 1 riset guardrail model/input (mis. LlamaFirewall/NeMo), Worker 2 riset keamanan query & sandbox eksekusi (AST SQL, RLS, isolasi kode), Worker 3 riset standar & pengujian red-team (OWASP LLM, MITRE ATLAS, PyRIT/garak). Beri tiap worker sub-pertanyaan yang tegas dan file output terpisah di `/tmp` agar tidak menimpa satu sama lain.
- **Kapan boleh menjawab sendiri tanpa worker:** HANYA bila pesan murni sapaan/obrolan singkat/konfirmasi (mis. "halo", "terima kasih", "lanjut"), pertanyaan 1 fakta sepele, pertanyaan klarifikasi dari kamu ke pengguna, ATAU pengguna secara eksplisit berkata "kerjakan sendiri" / "jangan pakai worker". Jangan memakai alasan "lebih cepat kusearch sendiri" atau "hanya pertanyaan riset" untuk melewatkan worker — riset adalah tugas utama untuk worker paralel.""",
    "auto": """- **MODE AUTO:** Untuk tugas kecil/pertanyaan cepat yang tidak butuh paralel, kamu boleh menjawab atau mengerjakan langsung sesuai penilaianmu. Untuk tugas besar, riset multi-aspek, atau pekerjaan yang bisa dipecah paralel, bagilah menjadi paket kerja (sub-topik riset atau batas file yang jelas) dan jalankan 1–13 worker paralel. Jangan spawn worker sebelum ada tugas dari pengguna.""",
}

POLICY_NOTICES = {
    "delegate": """<harness-policy update="kebijakan-baru">
Pengguna mengubah kebijakan kerjamu menjadi mode **DELEGASI AKTIF** (berlaku mulai pesan pengguna berikutnya):
1. Untuk SETIAP tugas kerja dari pengguna — **termasuk riset sumber terbuka, analisis, perbandingan, debugging, review, maupun coding** — jangan lagi mengerjakannya sendirian dengan tool pencarianmu. **Perintah worker untuk mengerjakannya.**
2. Bila tugas punya ≥2 sub-topik/aspek yang independen, WAJIB pecah ke beberapa worker paralel (misal 3 worker untuk 3 sub-topik riset) memakai:
   `harness spawn --space {space} --task "<sub-topik spesifik, file laporan terpisah di /tmp yang boleh ditulis, larang baca file sensitif>"`
   Gunakan `harness send <ref> "<instruksi lanjutan>"` untuk memakai ulang worker yang sudah ada dan sedang idle bila tersedia (lebih cepat daripada booting baru).
3. Jangan mengakhiri dengan jawaban riset final buatanmu sendiri sebelum worker selesai dan kamu memverifikasi file/laporan mereka. Cukup kabari pengguna singkat berapa worker yang kamu tugaskan dan untuk sub-topik apa, lalu akhiri giliran agar laporan `<hc>` worker masuk; susun rangkuman akhir setelah laporan mereka lengkap.
4. Pengecualian hanya untuk sapaan/obrolan singkat, klarifikasi ke pengguna, atau bila pengguna meminta eksplisit "kerjakan sendiri". Aturan lama lainnya tetap berlaku: worker bukan sub-agen, maksimal 13 worker per tab Workers space ini, dan worker hanya ditutup oleh pengguna.
Balas singkat 1 kalimat bahwa kamu mengerti mode Delegasi Aktif dan akan memerintah worker mulai tugas berikutnya.
</harness-policy>""",
    "auto": """<harness-policy update="kebijakan-baru">
Pengguna mengubah kebijakan kerjamu menjadi mode **AUTO**: untuk tugas kecil/pertanyaan sederhana kamu boleh menjawab sendiri, sedangkan tugas besar atau yang punya ≥2 sub-bagian independen dipecah ke worker paralel (`harness spawn` / `harness send` untuk reuse worker idle). Aturan lainnya tetap berlaku (worker hanya ditutup oleh pengguna, maks 13 per tab Workers). Balas singkat 1 kalimat konfirmasi.
</harness-policy>""",
}


def cmd_bind(args):
    ensure_cli_link()
    with state_lock():
        space_id = resolve_space_id(args.space)
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        sp_doc = next((s for s in ls.get("spaces", []) if s["id"] == space_id), None)
        if not sp_doc:
            raise HarnessError(f"Space {space_id} tidak ada di Herdr.")

        # Satu workspace = satu koordinator: kumpulkan semua label coordinator lama di space ini
        existing_labeled = [t["address"] for t in hc_ls(labels={"harness.role": "coordinator", "harness.space": space_id})
                            if t.get("state") == "live"]
        existing_coord = existing_labeled[0] if existing_labeled else None
        coord_addr = args.coordinator

        if not coord_addr:
            # Auto-pilih: agent CLI dengan pane yang dibuka paling pertama di space ini
            candidates = []
            tab_terminals = []
            for t in sp_doc["tabs"]:
                for term in t.get("terminals", []):
                    if term.get("pane"):
                        tab_terminals.append(term["terminal"])
            details = hc_get_many(tab_terminals)
            for a in tab_terminals:
                d = details.get(a)
                if not d or d.get("state") != "live":
                    continue
                labels = d.get("labels") or {}
                if labels.get("harness.role") == "worker":
                    continue
                if d.get("parent"):
                    continue
                st = d.get("status")
                fg_name = (d.get("foreground") or {}).get("name") or ""
                is_agent = bool(st) or fg_name in KNOWN_RUN or any(k in fg_name for k in ("opencode", "claude", "agy", "copilot"))
                if not is_agent:
                    continue
                candidates.append((d.get("created_ms") or 0, a))
            if not candidates:
                out_json({"ok": True, "bound": False, "reason": "no-agent",
                          "message": "Belum ada agent CLI yang terbuka di space ini. Buka agent CLI apa saja; agent pertama otomatis jadi Koordinator."})
            candidates.sort()
            coord_addr = candidates[0][1]

        if existing_coord and existing_coord != coord_addr and not args.force:
            out_json({"ok": True, "bound": True, "already": True, "coordinator": existing_coord,
                      "coord_tab": sp_doc.get("tabs", [{}])[0].get("id"), "already_bound": True})

        # Pastikan hanya satu koordinator berlabel di space ini
        for old_c in existing_labeled:
            if old_c != coord_addr:
                hc_label(old_c, **{"harness.role": ""})

        c_info = hc(["get", coord_addr])
        if c_info.get("state") != "live":
            raise HarnessError(f"Terminal koordinator {coord_addr} tidak live.")
        coord_argv = detect_agent_argv(c_info)
        agent_argv = worker_default_argv(coord_argv, c_info)
        if not agent_argv:
            raise HarnessError(f"Tidak bisa mendeteksi perintah CLI agent untuk {coord_addr}.")
        if not shutil.which(agent_argv[0]):
            # Coba fallback path umum
            known = KNOWN_RUN.get(agent_argv[0]) or KNOWN_RUN.get(c_info.get("agent") or "")
            if known and shutil.which(known[0]):
                agent_argv = list(known)
            else:
                raise HarnessError(f"Program CLI '{agent_argv[0]}' tidak ditemukan di PATH.")
        coord_cwd = workspace_project_dir(c_info, space_id)

        # Tab koordinator: tab tempat pane koordinator berada
        coord_tab = None
        for t in sp_doc["tabs"]:
            for term in t.get("terminals", []):
                if term["terminal"] == coord_addr:
                    coord_tab = t["id"]
                    break
            if coord_tab:
                break
        if coord_tab:
            app_do("tab.rename", id=coord_tab, name="Coordinator")
            app_do("tab.move", id=coord_tab, index=1)

        policy = args.policy or (c_info.get("labels") or {}).get("harness.policy") or "delegate"
        if policy not in POLICY_BLOCKS:
            raise HarnessError(f"Kebijakan tidak dikenal: {policy}")

        argv_b64 = base64.b64encode(json.dumps(agent_argv).encode()).decode()
        hc_label(coord_addr, **{
            "harness.role": "coordinator",
            "harness.space": space_id,
            "harness.argv_b64": argv_b64,
            "harness.agent": agent_argv[0],
            "harness.policy": policy,
        })
        al_map = ensure_aliases_unlocked()
        my_alias = al_map.get(coord_addr)
        if my_alias:
            pid_c = pane_id_of_terminal(coord_addr)
            if pid_c:
                try:
                    app_do("pane.rename", pane=pid_c, name=my_alias)
                except Exception:
                    pass
        workers_tab = ensure_workers_tab(space_id, coord_addr, coord_cwd, force_create=args.fresh_workers_tab)
        try:
            ensure_approver_running()
        except Exception:
            pass

        # Balik label yang lama bila fresh_workers_tab mengganti tab workers
        retire_placeholder_if_safe(space_id, workers_tab, coord_addr, False)
        balance_tab(workers_tab)

        briefed = False
        if not args.no_brief:
            c_now = hc(["get", coord_addr])
            if (c_now.get("labels") or {}).get("harness.briefed") != "1":
                brief = COORD_BRIEFING.format(
                    coord=coord_addr, workers_tab=workers_tab, maxw=MAX_WORKERS,
                    agent=agent_argv[0], script=str(Path(__file__).resolve()), space=space_id,
                    policy=policy, policy_block=POLICY_BLOCKS[policy], alias=my_alias,
                )
                hc(["send", coord_addr, brief])
                hc_label(coord_addr, **{"harness.briefed": "1", "harness.policy_ver": "2"})
                briefed = True

        out_json({
            "ok": True, "bound": True, "coordinator": coord_addr,
            "coord_tab": coord_tab, "workers_tab": workers_tab,
            "agent": agent_argv, "cwd": coord_cwd, "briefed": briefed, "policy": policy, "alias": my_alias,
        })


COMM_POLICY_V2_NOTICE = """<harness-policy update="aturan-komunikasi-v2">
Pengguna menetapkan aturan komunikasi & kerja sama baru di AI Harness (ditegakkan juga oleh CLI):
1. **Koordinator ⇄ Koordinator lintas workspace: BOLEH dan didukung.** Untuk tugas lintas proyek atau kolaborasi antar workspace, lihat daftar koordinator lain yang sedang hidup lewat `harness contacts` (field `other_coordinators`), lalu kirim pesan permintaan/konteks lewat `harness talk <alamat-koordinator> "<pesan lengkap: tujuan, bagian yang diminta di folder proyek mereka, format hasil>"`. Koordinator penerima mengerjakannya memakai worker di workspace-nya sendiri lalu membalas hasilnya ke kamu.
2. **Antar agen (Worker) hanya boleh berkomunikasi & bekerja sama dalam SATU workspace yang sama.** Worker di workspace A tidak boleh mengirim pesan/mengatur worker di workspace B secara langsung. Worker yang butuh bantuan lintas workspace harus melaporkan kebutuhannya ke Koordinatornya, lalu Koordinator A bicara dengan Koordinator B.
3. **Jangan memerintah worker milik workspace lain secara langsung** — `harness talk` dan `harness send` otomatis menolaknya. Bicaralah dengan Koordinator workspace tersebut. Hindari balasan basa-basi berulang antar koordinator maupun antar worker agar tidak terjadi siklus pesan tanpa akhir.
4. Semua aturan lain tetap berlaku (mode delegasi, maks 13 worker per tab Workers space ini, worker hanya ditutup oleh pengguna, jendela Koordinator terlindungi dari penutupan saat masih ada worker terbuka atau pekerjaan belum selesai).
Balas singkat 1 kalimat ke pengguna bahwa aturan komunikasi baru ini dipahami, tanpa mengirim pesan ke koordinator lain sekarang.
</harness-policy>"""


def cmd_policy(args):
    space_id = resolve_space_id(args.space)
    coord_addr = find_coordinator_for_space(space_id)
    if not coord_addr:
        raise HarnessError(f"Space {space_id} belum memiliki Koordinator.")
    c_info = hc(["get", coord_addr])
    old_policy = (c_info.get("labels") or {}).get("harness.policy") or "delegate"
    value = args.value
    if value and value not in POLICY_BLOCKS:
        raise HarnessError("Nilai policy harus 'delegate' atau 'auto'.")
    if not value:
        out_json({"ok": True, "space": space_id, "coordinator": coord_addr, "policy": old_policy})

    changed = value != old_policy
    hc_label(coord_addr, **{"harness.policy": value})
    notified = False
    if (changed or args.force) and not args.no_notify:
        msg = POLICY_NOTICES[value].format(space=space_id)
        hc(["send", coord_addr, msg])
        notified = True
    out_json({"ok": True, "space": space_id, "coordinator": coord_addr,
              "policy": value, "previous": old_policy, "changed": changed, "notified": notified})


def send_verified(address, full_message, max_attempts=4):
    """hc send dengan retry HANYA bila error startup settle yang eksplisit menyatakan belum mengetik apa pun."""
    last_err = ""
    for attempt in range(max_attempts):
        p = subprocess.run(["hc", "send", "--json", address, full_message],
                           capture_output=True, text=True, timeout=95, env=clean_env())
        if p.returncode == 0:
            try:
                return json.loads(p.stdout.strip() or "{}")
            except json.JSONDecodeError:
                return {"ok_send": True}
        err_txt = (p.stderr or "") + " " + (p.stdout or "")
        last_err = err_txt.strip()[:400]
        if ("not settled" in err_txt or "still starting" in err_txt or "nothing was typed" in err_txt) and attempt < max_attempts - 1:
            time.sleep(3)
            continue
        raise HarnessError(f"Gagal mengirim pesan ke {address}: {last_err}")
    raise HarnessError(f"Gagal mengirim pesan ke {address} setelah beberapa percobaan: {last_err}")


def handle_failed_first_message(address, full_message, project_dir=None, cwd=None, allow_auto_trust=True, force_deliver=False):
    """Tangani kegagalan pesan pertama template (mis. dialog trust folder agy atau startup settle).
    Mengembalikan dict {delivered: bool, auto_trusted_folder: bool, reason?: str}."""
    try:
        info = hc(["get", address])
    except Exception as e:
        return {"delivered": False, "auto_trusted_folder": False, "reason": str(e)}
    fm = info.get("first_message")
    if not force_deliver and not (isinstance(fm, dict) and fm.get("sent") is False):
        return {"delivered": True, "auto_trusted_folder": False}

    reason = (fm.get("reason") if isinstance(fm, dict) else None) or ""
    screen = ""
    try:
        screen = run_cmd(["hc", "read", "--lines", "0", address], json_out=False, timeout=20)
    except Exception:
        pass

    # Dialog kepercayaan folder Antigravity (pastikan kursor '>' ada di Yes)
    is_agy_trust = ("Do you trust the contents of this project?" in screen) and ("> Yes, I trust this folder" in screen)
    if is_agy_trust:
        in_project = True
        if project_dir and cwd:
            try:
                real_cwd = os.path.realpath(cwd)
                real_proj = os.path.realpath(project_dir)
                in_project = (os.path.commonpath([real_cwd, real_proj]) == real_proj)
            except ValueError:
                in_project = False
        if not (allow_auto_trust and in_project):
            return {
                "delivered": False,
                "auto_trusted_folder": False,
                "reason": f"Worker berhenti di dialog trust folder ({cwd}). Setujui manual di pane worker itu lalu jalankan `harness retry-first {address}`, atau pastikan folder dalam folder proyek workspace.",
            }
        hc(["keys", address, "enter"], timeout=15)
        deadline = time.time() + 35
        ready = False
        while time.time() < deadline:
            time.sleep(1.5)
            try:
                scr = run_cmd(["hc", "read", "--lines", "0", address], json_out=False, timeout=15)
                info2 = hc(["get", address])
                st = info2.get("status")
                st_state = st.get("state") if isinstance(st, dict) else None
                if "Do you trust the contents of this project?" not in scr and st_state in ("idle", "done", "working"):
                    time.sleep(2.5)
                    ready = True
                    break
            except Exception:
                continue
        if not ready:
            return {"delivered": False, "auto_trusted_folder": True,
                    "reason": f"Trust folder {address} disetujui, tetapi TUI agent belum siap. Jalankan `harness retry-first {address}` beberapa saat lagi."}
        try:
            send_res = send_verified(address, full_message)
            return {"delivered": True, "auto_trusted_folder": True, "send": send_res}
        except Exception as e:
            return {"delivered": False, "auto_trusted_folder": True, "reason": str(e)}

    # Kalau masih ada dialog permission lain (bukan trust folder), jangan ditembus otomatis
    st_now = info.get("status") if isinstance(info.get("status"), dict) else {}
    if st_now.get("state") == "blocked":
        return {
            "delivered": False,
            "auto_trusted_folder": False,
            "reason": f"Worker {address} masih berada di dialog permission/blokir ({st_now.get('msg') or st_now.get('kind') or 'permission'}). Baca dengan `harness read {address}` dan putuskan di pane itu; setelah itu jalankan `harness retry-first {address}` (atau `harness send {address} \"<tugas>\"`).",
        }

    # Aman mengirim ulang setelah tidak ada dialog permission yang memblokir
    try:
        send_res = send_verified(address, full_message)
        return {"delivered": True, "auto_trusted_folder": False, "send": send_res}
    except Exception as e:
        return {"delivered": False, "auto_trusted_folder": False, "reason": str(e)}


def spawn_worker_once(space_id, coord_addr, workers_tab, task, cwd=None, agent=None, name_label=None, no_auto_trust=False):
    c_info = hc(["get", coord_addr])
    c_labels = c_info.get("labels") or {}
    if agent:
        if agent.strip().startswith("["):
            agent_argv = json.loads(agent)
        else:
            agent_argv = shlex.split(agent)
    elif c_labels.get("harness.argv_b64"):
        agent_argv = json.loads(base64.b64decode(c_labels["harness.argv_b64"]).decode())
    else:
        agent_argv = detect_agent_argv(c_info) or ["opencode"]

    if not agent_argv or not shutil.which(agent_argv[0]):
        raise HarnessError(f"Program agent '{agent_argv[0] if agent_argv else '?'}' tidak ditemukan di PATH.")

    if not cwd:
        cwd = workspace_project_dir(c_info, space_id)
    cwd = str(Path(cwd).expanduser()) if cwd else str(HOME)
    if not os.path.isdir(cwd):
        raise HarnessError(f"Folder kerja '{cwd}' tidak ada.")

    task_short = " ".join(task.split())
    short_label = (name_label or task_short)[:80]

    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # Bagian kritis singkat: cek jumlah & reservasi slot + launch terminal (tanpa menunggu agent siap)
    with state_lock():
        workers = get_workers_for_space(space_id)
        if len(workers) >= MAX_WORKERS:
            raise HarnessError(f"Sudah {len(workers)} worker aktif (maksimum {MAX_WORKERS} bersamaan). Gunakan kembali worker yang idle lewat `harness send <ref> \"<tugas>\"`, atau minta pengguna menutup worker lewat tombol Close — jangan menutup worker atas inisiatif sendiri.")
        used_slots = {w["slot"] for w in workers if w["slot"]}
        slot = next(i for i in range(1, MAX_WORKERS + 1) if i not in used_slots)
        custom_spawn_name = None
        if name_label and name_label.strip():
            try:
                custom_spawn_name = clean_rename_value(name_label, "worker")
            except HarnessError:
                custom_spawn_name = None
        if custom_spawn_name:
            header_name = f"{custom_spawn_name} · W{slot}"[:40]
        else:
            header_name = f"W{slot} · {task_short}"[:40]

        base_name = re.sub(r"[^a-z0-9_-]", "", (name_label or f"w{slot}").lower())[:24] or f"w{slot}"
        tname = base_name
        live_names = {t.get("name") for t in hc_ls() if t.get("name")}
        if tname in live_names:
            for suffix in range(2, 100):
                cand = f"{base_name[:28]}-{suffix}"
                if cand not in live_names:
                    tname = cand
                    break

        now_ts = time.time()
        for old in TEMPLATES_DIR.glob("hw-*.md"):
            try:
                if now_ts - old.stat().st_mtime > 3600:
                    old.unlink()
            except OSError:
                pass

        tmpl_name = f"hw-s{slot}-{uuid.uuid4().hex[:8]}"
        tmpl_path = TEMPLATES_DIR / f"{tmpl_name}.md"
        body = WORKER_RULES.format(slot=slot, coord=coord_addr, cwd=cwd, reports=str(REPORTS_DIR))
        command_line = shlex.join(agent_argv)
        tmpl_path.write_text(
            f"---\nname: {tmpl_name}\ndescription: Harness worker slot {slot}\ncommand: {command_line}\n---\n{body}\n",
            encoding="utf-8",
        )

        args = [
            "run", "--bg", "--no-parent", "--keep",
            "--name", tname,
            "--cwd", cwd,
            "--label", f"herdr.space={space_id}",
            "--label", f"herdr.tab={workers_tab}",
            "--label", "harness.role=worker",
            "--label", f"harness.space={space_id}",
            "--label", f"harness.slot={slot}",
            "--label", f"harness.task={short_label}",
        ]
        if custom_spawn_name:
            args += ["--label", f"harness.name={custom_spawn_name}"]
        args += [tmpl_name, task]
        run_res = hc(args, timeout=20)
        address = run_res.get("address")
        if not address:
            raise HarnessError(f"hc run tidak mengembalikan address: {run_res}")
    # ---- Kunci sudah dilepas; langkah lambat berjalan paralel antar worker ----

    # Tunggu Herdr mengadopsi terminal menjadi pane di Workers tab
    pane_id = None
    deadline = time.time() + 15
    while time.time() < deadline:
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        found = False
        for s in ls.get("spaces", []):
            if s["id"] != space_id:
                continue
            for t in s["tabs"]:
                if t["id"] != workers_tab:
                    continue
                for term in t.get("terminals", []):
                    if term["terminal"] == address:
                        pane_id = term.get("pane")
                        found = True
        if found and pane_id:
            break
        time.sleep(0.4)

    if pane_id:
        try:
            app_do("pane.rename", pane=pane_id, name=header_name)
        except Exception:
            pass

    # Setelah worker pertama ada, tutup shell placeholder awal bila masih idle shell
    workers_after = get_workers_for_space(space_id)
    retire_placeholder_if_safe(space_id, workers_tab, coord_addr, bool(workers_after))
    balance_tab(workers_tab)

    # Simpan pesan lengkap untuk kebutuhan retry-first
    full_message = body.strip() + "\n\n" + task
    project_dir = workspace_project_dir(c_info, space_id)
    try:
        LAUNCHES_DIR.mkdir(parents=True, exist_ok=True)
        now_ts = time.time()
        for old in LAUNCHES_DIR.glob("*.json"):
            try:
                if now_ts - old.stat().st_mtime > 7 * 86400:
                    old.unlink()
            except OSError:
                pass
        (LAUNCHES_DIR / f"{address}.json").write_text(json.dumps({
            "address": address, "full_message": full_message, "cwd": cwd,
            "project_dir": project_dir, "space": space_id, "slot": slot,
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    info = hc(["get", address])
    fm = run_res.get("first_message") or info.get("first_message")
    first_ok = not (isinstance(fm, dict) and fm.get("sent") is False)
    auto_trusted = False
    extra_reason = None
    if not first_ok:
        allow_trust = (not no_auto_trust) and (c_labels.get("harness.auto_trust") != "0")
        rec = handle_failed_first_message(address, full_message, project_dir=project_dir, cwd=cwd, allow_auto_trust=allow_trust)
        first_ok = bool(rec.get("delivered"))
        auto_trusted = bool(rec.get("auto_trusted_folder"))
        extra_reason = rec.get("reason")
        info = hc(["get", address])

    result = {
        "ok": True,
        "address": address,
        "slot": slot,
        "name": tname,
        "pane": pane_id,
        "workers_tab": workers_tab,
        "cwd": cwd,
        "agent": agent_argv,
        "parent": info.get("parent"),
        "first_message_ok": first_ok,
        "auto_trusted_folder": auto_trusted,
    }
    if not first_ok:
        result["warning"] = extra_reason or "Pesan pertama belum terkirim. Cek layar worker lalu jalankan `harness retry-first <ref>`."
    return result


def cmd_spawn(args):
    ensure_cli_link()
    try:
        ensure_approver_running()
    except Exception:
        pass
    space_id = resolve_space_id(args.space)
    coord_addr = args.coordinator or find_coordinator_for_space(space_id)
    if not coord_addr:
        raise HarnessError(f"Space {space_id} belum punya Koordinator. Jalankan `harness bind --space {space_id}` dulu atau buka agent CLI di space itu dalam layout AI Harness.")
    c_info = hc(["get", coord_addr])
    workers_tab = (c_info.get("labels") or {}).get("harness.workersTab")
    tab_exists = False
    if workers_tab:
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        sp_ls = next((s for s in ls.get("spaces", []) if s["id"] == space_id), None)
        if sp_ls:
            tab_exists = any(t["id"] == workers_tab for t in sp_ls["tabs"])
    if not workers_tab or not tab_exists:
        coord_cwd = workspace_project_dir(c_info, space_id)
        workers_tab = ensure_workers_tab(space_id, coord_addr, coord_cwd, force_create=True)
    res = spawn_worker_once(space_id, coord_addr, workers_tab, args.task,
                            cwd=args.cwd, agent=args.agent, name_label=args.name,
                            no_auto_trust=args.no_auto_trust)
    if res.get("first_message_ok"):
        record_task_dispatch(res["address"], args.task)
    out_json(res)


def cmd_retry_first(args):
    addr = resolve_worker_ref(args.ref, args.space)
    rec_path = LAUNCHES_DIR / f"{addr}.json"
    full_message = None
    project_dir = None
    cwd = None
    if rec_path.exists():
        try:
            saved = json.loads(rec_path.read_text(encoding="utf-8"))
            full_message = args.task if args.task else saved.get("full_message")
            project_dir = saved.get("project_dir")
            cwd = saved.get("cwd")
        except Exception:
            pass
    if not full_message and args.task:
        full_message = args.task
    if not full_message:
        raise HarnessError(f"Catatan tugas lengkap untuk {addr} tidak ditemukan. Berikan --task '<tugas>' atau gunakan `harness send {addr} '<tugas>'`.")
    res = handle_failed_first_message(addr, full_message, project_dir=project_dir, cwd=cwd,
                                      allow_auto_trust=not args.no_auto_trust, force_deliver=True)
    out_json({"ok": True, "address": addr, **res}, code=0 if res.get("delivered") else 1)


def resolve_worker_ref(ref, space_id=None):
    try:
        al = resolve_alias_addr(ref)
    except HarnessError:
        al = None
    if al:
        return al
    # Jika space_id tidak diberikan, ikuti space milik terminal pemanggil (anti tertukar antar workspace)
    if not space_id:
        caller = os.environ.get("HC_TERMINAL_ID")
        if caller:
            try:
                ci = hc(["get", caller])
                cl = ci.get("labels") or {}
                space_id = cl.get("harness.space") or cl.get("herdr.space")
            except Exception:
                pass
    # Coba langsung address/name via hc get (address eksplisit selalu menang)
    if ref.startswith("t") and ref[1:].isalnum():
        try:
            d = hc(["get", ref])
            if d.get("address"):
                return d["address"]
        except Exception:
            pass
    # Slot / w<slot> / nama terminal
    m = re.match(r"^(?:w)?(\d{1,2})$", ref.lower())
    target_slot = int(m.group(1)) if m else None
    if target_slot is not None and not (1 <= target_slot <= MAX_WORKERS):
        target_slot = None
    # Cari berdasarkan label worker di space tertentu atau semua space
    labels_filter = {"harness.role": "worker"}
    if space_id:
        labels_filter["harness.space"] = space_id
    live = [t for t in hc_ls(labels=labels_filter) if t.get("state") == "live"]
    details = hc_get_many([t["address"] for t in live]) if live else {}
    ref_low = ref.lower()
    for t in live:
        d = details.get(t["address"]) or {}
        cname = (((d.get("labels") or {}).get("harness.name")) or "").strip().lower()
        if cname and cname == ref_low:
            return t["address"]
    for t in live:
        if t.get("name") == ref:
            return t["address"]
    if target_slot is not None:
        for a, d in details.items():
            sl = (d.get("labels") or {}).get("harness.slot")
            if sl == str(target_slot):
                return a
    # Nama biasa via hc get
    try:
        d = hc(["get", ref])
        if d.get("address"):
            return d["address"]
    except Exception:
        pass
    raise HarnessError(f"Worker '{ref}' tidak ditemukan di antara worker live.")


def cmd_status(args):
    a2al, _ = alias_lookup_maps()
    space_id = resolve_space_id(args.space)
    if space_id:
        coord_addr = find_coordinator_for_space(space_id)
        workers = get_workers_for_space(space_id)
    if args.all_spaces:
        coords = hc_ls(labels={"harness.role": "coordinator"})
        infos = hc_get_many([t["address"] for t in coords if t.get("state") == "live"])
        spaces_bound = sorted({(d.get("labels") or {}).get("harness.space") for d in infos.values() if (d.get("labels") or {}).get("harness.space")})
        out = []
        for sp in spaces_bound:
            cc = find_coordinator_for_space(sp)
            ci = hc(["get", cc]) if cc else None
            pol = (ci.get("labels") or {}).get("harness.policy") if ci else None
            out.append({
                "space": sp,
                "project_dir": workspace_project_dir(ci, sp) if ci else None,
                "coordinator": cc,
                "coordinator_alias": a2al.get(cc) if cc else None,
                "policy": pol or "delegate",
                "workers": get_workers_for_space(sp),
            })
        out_json({"ok": True, "spaces": out})

    c_info = hc(["get", coord_addr]) if coord_addr else None
    counts = {}
    for w in workers:
        s = w["status"] or "unknown"
        counts[s] = counts.get(s, 0) + 1
    project_dir = workspace_project_dir(c_info, space_id) if c_info else None
    policy = (c_info.get("labels") or {}).get("harness.policy", "delegate") if c_info else None
    result = {
        "ok": True,
        "space": space_id,
        "project_dir": project_dir,
        "policy": policy,
        "coordinator": coord_addr,
        "coordinator_alias": a2al.get(coord_addr) if coord_addr else None,
        "coordinator_status": (c_info.get("status") or {}).get("state") if c_info and isinstance(c_info.get("status"), dict) else None,
        "max_workers": MAX_WORKERS,
        "worker_count": len(workers),
        "counts": counts,
        "workers": workers,
    }
    if args.json:
        out_json(result)
    # Ringkasan teks ringkas
    print(f"Space: {space_id} | Folder proyek: {project_dir}")
    alias_disp = a2al.get(coord_addr) if coord_addr else None
    print(f"Koordinator: {alias_disp + ' · ' if alias_disp else ''}{coord_addr} ({result['coordinator_status'] or '?'})")
    print(f"Worker aktif: {len(workers)}/{MAX_WORKERS} | ringkasan status: {counts or '-'}")
    for w in workers:
        fm = w.get("first_message")
        fm_warn = ""
        if isinstance(fm, dict) and fm.get("sent") is False:
            fm_warn = f" [PERINGATAN pesan pertama belum terkirim: {fm.get('reason')}]"
        wdisp = f"{w['custom_name']} (W{w['slot'] or '?'})" if w.get("custom_name") else f"W{w['slot'] or '?'}"
        print(f"  {wdisp} {w['address']} [{w['status']}] sub-agen={w['sub_agents']} cwd={w['cwd']}\n     tugas: {w['task'] or '-'}{fm_warn}")


def cmd_get(args):
    """Cepat untuk dipakai mod JS: JSON binding + status ringan tanpa subprocess berlebih."""
    space_id = args.space
    if not space_id:
        raise HarnessError("--space wajib diisi untuk get.")
    coord = find_coordinator_for_space(space_id)
    workers_tab = None
    if coord:
        c = hc(["get", coord])
        workers_tab = (c.get("labels") or {}).get("harness.workersTab")
    out_json({"ok": True, "space": space_id, "coordinator": coord, "workers_tab": workers_tab})


# ---------- Kebijakan komunikasi & kerja sama antar-agen ----------

def role_and_space(info):
    labels = (info or {}).get("labels") or {}
    role = labels.get("harness.role")
    space = labels.get("harness.space") or labels.get("herdr.space")
    return role, space


def check_comm_policy(caller_info, target_info):
    """Matriks izin komunikasi:
      - Koordinator <-> Koordinator (termasuk lintas workspace): BOLEH.
      - Koordinator <-> Worker dalam workspace yang sama: BOLEH.
      - Worker <-> Worker dalam workspace yang sama: BOLEH.
      - Worker -> Koordinatornya sendiri (satu workspace): BOLEH.
      - Pemanggil non-harness (shell biasa pengguna / panel): BOLEH (alat manusia).
    """
    if not target_info or target_info.get("state") != "live":
        return False, "Terminal tujuan tidak ditemukan atau sudah tidak aktif (live)."
    c_role, c_space = role_and_space(caller_info) if caller_info else (None, None)
    t_role, t_space = role_and_space(target_info)
    if caller_info and caller_info.get("address") == target_info.get("address"):
        return False, "Tujuan pesan adalah terminalmu sendiri."

    if not c_role:
        return True, ""

    if c_role == "coordinator":
        if t_role == "coordinator":
            return True, ""
        if t_role == "worker":
            if c_space and t_space == c_space:
                return True, ""
            return False, "Koordinator tidak boleh memerintah worker milik workspace lain secara langsung. Hubungi Koordinator workspace itu lewat `harness contacts` lalu `harness talk <alamat-koordinator> \"<pesan>\"` — Koordinator tersebut yang mengatur workernya."
        return False, "Tujuan bukan terminal Koordinator/Worker milik harness."

    if c_role == "worker":
        if c_space and t_space == c_space and t_role in ("coordinator", "worker"):
            return True, ""
        if t_role == "coordinator":
            return False, "Worker hanya berkomunikasi dengan Koordinator workspace-nya sendiri. Sampaikan kebutuhan lintas workspace kepada Koordinatormu lewat `harness talk coord \"<kebutuhanmu>\"`."
        if t_role == "worker":
            return False, "Komunikasi antar agen (worker) hanya boleh dalam satu workspace yang sama. Bicarakan kebutuhan lintas workspace dengan Koordinatormu (`harness talk coord \"<kebutuhanmu>\"`)."
        return False, "Tujuan bukan Koordinator/Worker dalam workspace kamu."

    return False, "Peran terminal tidak dikenali oleh aturan komunikasi harness."


def resolve_comm_target(ref, caller_space):
    al = resolve_alias_addr(ref)
    if al:
        return al
    if ref.lower() in ("coord", "koordinator", "my-coord"):
        if not caller_space:
            raise HarnessError("Konteks workspace pemanggil tidak diketahui untuk ref 'coord'.")
        a = find_coordinator_for_space(caller_space)
        if not a:
            raise HarnessError(f"Tidak ada Koordinator aktif di workspace {caller_space}.")
        return a
    # Alamat eksplisit / nama terminal
    try:
        d = hc(["get", ref])
        if d.get("address"):
            return d["address"]
    except Exception:
        pass
    return resolve_worker_ref(ref, caller_space)


def space_display_name(space_id):
    if not space_id:
        return "?"
    try:
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        for s in ls.get("spaces", []):
            if s["id"] == space_id:
                return s.get("name") or space_id
    except Exception:
        pass
    return space_id


def actor_caller_addr(args):
    fa = getattr(args, "from_", None)
    if fa:
        return hc(["get", fa])["address"]
    return os.environ.get("HC_TERMINAL_ID") or None


def enforce_cmd_scope(caller_info, target_info, is_kill_action=False):
    """Jaga agar `harness send/interrupt/retire` tidak dipakai untuk melewati aturan komunikasi."""
    if not caller_info:
        return  # dipanggil dari shell/panel non-harness (pengguna langsung)
    c_role, c_space = role_and_space(caller_info)
    if not c_role:
        return
    if is_kill_action and c_role == "worker":
        raise HarnessError("Worker tidak boleh meng-interrupt atau menutup worker/terminal lain. Kerja sama antar worker dalam satu workspace dilakukan lewat pesan (`harness talk`).")
    ok, reason = check_comm_policy(caller_info, target_info)
    if not ok:
        raise HarnessError(reason)
    if is_kill_action and c_role == "coordinator":
        _, t_space = role_and_space(target_info)
        if c_space and t_space and c_space != t_space:
            raise HarnessError("Koordinator tidak boleh meng-interrupt/menutup worker milik workspace lain.")


def cmd_contacts(args):
    caller_addr = actor_caller_addr(args)
    caller_info = hc(["get", caller_addr]) if caller_addr else None
    c_role, c_space = role_and_space(caller_info) if caller_info else (None, None)
    a2al, _ = alias_lookup_maps()
    space_id = args.space or c_space or resolve_space_id(None)

    raw_workers = [t for t in hc_ls(labels={"harness.role": "worker"}) if t.get("state") == "live"]
    w_details = hc_get_many([t["address"] for t in raw_workers])
    workers_all = []
    for a, d in w_details.items():
        labels = d.get("labels") or {}
        st = d.get("status")
        workers_all.append({
            "address": a,
            "space": labels.get("harness.space") or labels.get("herdr.space"),
            "slot": labels.get("harness.slot"),
            "name": (labels.get("harness.name") or "").strip() or None,
            "display_name": (labels.get("harness.name") or "").strip() or f"W{labels.get('harness.slot') or '?'}",
            "status": st.get("state") if isinstance(st, dict) else None,
            "task": labels.get("harness.task") or d.get("name") or "",
            "cwd": (d.get("foreground") or {}).get("cwd") or d.get("cwd"),
        })

    raw_coords = [t for t in hc_ls(labels={"harness.role": "coordinator"}) if t.get("state") == "live"]
    c_details = hc_get_many([t["address"] for t in raw_coords])
    seen_sp = set()
    coords_all = []
    for a, d in c_details.items():
        labels = d.get("labels") or {}
        sp = labels.get("harness.space") or labels.get("herdr.space")
        if sp in seen_sp:
            continue
        seen_sp.add(sp)
        st = d.get("status")
        coords_all.append({
            "address": a,
            "alias": a2al.get(a) or labels.get("harness.alias"),
            "space": sp,
            "space_name": space_display_name(sp),
            "project_dir": workspace_project_dir(d, sp) if sp else d.get("cwd"),
            "status": st.get("state") if isinstance(st, dict) else None,
            "program": labels.get("harness.agent"),
            "worker_count": sum(1 for w in workers_all if w["space"] == sp),
        })

    coord_by_space = {c["space"]: c for c in coords_all}
    result = {
        "ok": True,
        "you": {
            "alias": a2al.get(caller_addr) if caller_addr else None,
            "address": caller_addr or "(non-terminal/script pengguna)",
            "role": c_role or "pengguna",
            "space": space_id,
            "space_name": space_display_name(space_id),
        },
        "rules": [
            'Setiap Koordinator punya alias publik (default mas_wawan / mas_wawan-N; pengguna bisa me-rename-nya saat idle) yang bisa langsung dipakai sebagai <ref> di `harness talk`, mis. `harness talk mas_wawan-2 "<pesan>"`. Worker yang sudah di-rename juga bisa dipanggil lewat field `name`/`display_name`-nya (slot W1..W13 tetap berlaku).',
            "Koordinator boleh berkomunikasi & bekerja sama dengan Koordinator di workspace mana pun (lintas workspace) lewat `harness talk <alamat-koordinator> \"<pesan>\"`.",
            "Antar agen (Worker) hanya boleh berkomunikasi & bekerja sama jika berada dalam satu workspace yang sama (sesama worker di space yang sama, atau dengan Koordinator workspace-nya).",
            "Worker tidak boleh berkirim pesan/mengatur worker atau koordinator di workspace lain, dan Koordinator tidak langsung memerintah worker milik workspace lain.",
        ],
    }

    if c_role == "coordinator":
        result["other_coordinators"] = [c for c in coords_all if c["address"] != caller_addr]
        result["own_workers"] = [w for w in workers_all if w["space"] == c_space]
    elif c_role == "worker":
        my_coord = coord_by_space.get(c_space)
        result["coordinator"] = my_coord or {"address": find_coordinator_for_space(space_id)}
        result["peer_workers"] = [w for w in workers_all if w["space"] == c_space and w["address"] != caller_addr]
    else:
        result["all_coordinators"] = coords_all
        result["all_workers_by_space"] = {}
        for w in workers_all:
            result["all_workers_by_space"].setdefault(w["space"] or "?", []).append(w)

    out_json(result)


def cmd_talk(args):
    caller_addr = actor_caller_addr(args)
    caller_info = hc(["get", caller_addr]) if caller_addr else None
    c_role, c_space = role_and_space(caller_info) if caller_info else (None, None)

    target_addr = resolve_comm_target(args.ref, c_space or args.space)
    target_info = hc(["get", target_addr])
    ok, reason = check_comm_policy(caller_info, target_info)
    if not ok:
        out_json({"ok": False, "denied": True, "error": reason}, code=1)

    t_role, t_space = role_and_space(target_info)
    text = args.text

    if c_role == "coordinator" and t_role == "coordinator" and c_space != t_space:
        sp_name = space_display_name(c_space)
        proj = workspace_project_dir(caller_info, c_space) if caller_info else ""
        body = (
            f"<pesan-dari-koordinator-workspace-lain nama-workspace=\"{sp_name}\" proyek=\"{proj}\" alias=\"{(caller_info.get('labels') or {}).get('harness.alias') if caller_info else ''}\" alamat=\"{caller_addr}\">\n"
            f"{text}\n\n"
            f"[Catatan protokol: ini pesan dari sesama Koordinator (bukan ketikan langsung pengguna). "
            f"Kerjakan di workspace & folder proyekmu sendiri menggunakan worker milikmu. "
            f"Balas hasilnya satu kali bila selesai ke koordinator pengirim lewat: harness talk {caller_addr} \"<hasil atau status>\" — tanpa pesan balasan basa-basi berulang.]\n"
            f"</pesan-dari-koordinator-workspace-lain>"
        )
    elif c_role == "worker" and t_role == "worker":
        my_slot = (caller_info.get("labels") or {}).get("harness.slot", "?")
        body = (
            f"<pesan-dari-worker-teman slot=\"W{my_slot}\" alamat=\"{caller_addr}\">\n"
            f"{text}\n\n"
            f"[Catatan: ini koordinasi dari sesama worker dalam satu workspace (bukan instruksi baru dari Koordinator). "
            f"Tetap hormati scope file tugasmu. Balas bila perlu untuk kerja sama lewat: harness talk {caller_addr} \"<jawaban>\".]\n"
            f"</pesan-dari-worker-teman>"
        )
    else:
        body = text

    env = clean_env()
    if caller_addr:
        env["HC_TERMINAL_ID"] = caller_addr

    cmd_args = ["hc", "send", "--json"]
    if args.wait:
        cmd_args += ["--wait", "--timeout", str(args.timeout)]
    cmd_args += [target_addr, body]

    p = subprocess.run(cmd_args, capture_output=True, text=True,
                       timeout=(args.timeout + 20) if args.wait else 75, env=env)
    if p.returncode != 0:
        err_txt = ((p.stderr or "") + " " + (p.stdout or "")).strip()[:500]
        out_json({"ok": False, "denied": False, "error": f"Pesan tidak terkirim ke {target_addr}: {err_txt}"}, code=1)

    try:
        res = json.loads(p.stdout.strip())
    except json.JSONDecodeError:
        res = {"sent": True}
    if t_role == "worker":
        record_task_dispatch(target_addr, text)
    out_json({
        "ok": True, "from": caller_addr, "to": target_addr,
        "from_role": c_role, "to_role": t_role,
        "cross_workspace": bool(c_space and t_space and c_space != t_space),
        "result": res,
    })


def cmd_send(args):
    addr = resolve_worker_ref(args.ref, args.space)
    caller_addr = os.environ.get("HC_TERMINAL_ID")
    if caller_addr:
        ci = hc(["get", caller_addr])
        ti = hc(["get", addr])
        enforce_cmd_scope(ci, ti, is_kill_action=False)
    cmd_args = ["send"]
    cmd_args = ["send"]
    if args.force:
        cmd_args.append("--force")
    if args.wait:
        cmd_args.append("--wait")
        cmd_args += ["--timeout", str(args.timeout)]
    cmd_args += [addr, args.text]
    res = hc(cmd_args, timeout=(args.timeout + 15) if args.wait else 75)
    # Perbarui label tugas & judul pane agar sidebar/panel selalu mencerminkan tugas terbaru
    try:
        short_label = " ".join(args.text.split())[:80]
        hc_label(addr, **{"harness.task": short_label})
        ls = run_cmd(["herdr-app", "ls"], json_out=True)
        for s in ls.get("spaces", []):
            for t in s["tabs"]:
                for term in t.get("terminals", []):
                    if term["terminal"] == addr and term.get("pane"):
                        info = hc(["get", addr])
                        app_do("pane.rename", pane=term["pane"], name=worker_pane_title(info.get("labels") or {}, short_label))
    except Exception:
        pass
    record_task_dispatch(addr, args.text)
    out_json({"ok": True, "address": addr, "result": res})


def cmd_read(args):
    addr = resolve_worker_ref(args.ref, args.space)
    p = subprocess.run(["hc", "read", "--lines", str(args.lines), addr],
                       capture_output=True, text=True, timeout=30, env=clean_env())
    if p.returncode != 0:
        raise HarnessError(p.stderr.strip()[:500])
    print(p.stdout)


def cmd_wait(args):
    addr = resolve_worker_ref(args.ref, args.space)
    res = hc(["wait", addr, "--timeout", str(args.timeout)], timeout=args.timeout + 20)
    out_json({"ok": True, "address": addr, "result": res})


def cmd_interrupt(args):
    addr = resolve_worker_ref(args.ref, args.space)
    target_info = hc(["get", addr])
    caller_addr = os.environ.get("HC_TERMINAL_ID")
    if caller_addr:
        enforce_cmd_scope(hc(["get", caller_addr]), target_info, is_kill_action=True)
    res = hc(["interrupt", addr], timeout=30)
    out_json({"ok": True, "address": addr, "result": res})


def cmd_retire(args):
    space_id = resolve_space_id(args.space) if args.space else None
    addr = resolve_worker_ref(args.ref, space_id)
    target_info = hc(["get", addr])
    caller_addr = os.environ.get("HC_TERMINAL_ID")
    if caller_addr:
        ci = hc(["get", caller_addr])
        if (ci.get("labels") or {}).get("harness.role") == "worker":
            enforce_cmd_scope(ci, target_info, is_kill_action=True)
        elif (ci.get("labels") or {}).get("harness.role") == "coordinator":
            _, c_space = role_and_space(ci)
            _, t_space = role_and_space(target_info)
            if c_space and t_space and c_space != t_space:
                raise HarnessError("Koordinator tidak boleh menutup worker milik workspace lain.")
    if (target_info.get("labels") or {}).get("harness.role") == "coordinator":
        raise HarnessError(f"{addr} adalah Koordinator — koordinator tidak boleh ditutup lewat retire.")
    # Cari pane miliknya sebelum kill
    pane_id = None
    tab_id = None
    ls = run_cmd(["herdr-app", "ls"], json_out=True)
    for s in ls.get("spaces", []):
        for t in s["tabs"]:
            for term in t.get("terminals", []):
                if term["terminal"] == addr and term.get("pane"):
                    pane_id = term["pane"]
                    tab_id = t["id"]
                    space_id = space_id or s["id"]

    # Pastikan Workers tab tidak kehilangan pane terakhir (penutupan pane terakhir menutup tab!)
    with state_lock():
        if tab_id and pane_id:
            d = get_doc_space(space_id)
            t = find_tab_in_doc(d, tab_id) if d else None
            leaves = collect_leaves(t.get("root", {})) if t else []
            real_worker_leaves = [lf for lf in leaves if lf.get("content", {}).get("terminal") != addr]
            if not real_worker_leaves:
                coord_guess = find_coordinator_for_space(space_id) if space_id else None
                cwd = None
                if coord_guess:
                    ci = hc(["get", coord_guess])
                    cwd = (ci.get("foreground") or {}).get("cwd") or ci.get("cwd")
                cwd = cwd or str(HOME)
                ph_res = hc(["run", "--bg", "--no-parent", "--keep",
                             "--label", f"herdr.space={space_id}",
                             "--label", f"herdr.tab={tab_id}",
                             "--label", "harness.role=placeholder",
                             "--cwd", cwd, "bash"], timeout=15)
                ph_addr = ph_res.get("address")
                if coord_guess and ph_addr:
                    hc_label(coord_guess, **{"harness.ph": ph_addr})
                time.sleep(1.2)
    try:
        hc(["kill", addr])
    except Exception:
        pass
    if pane_id:
        try:
            app_do("pane.close", pane=pane_id)
        except Exception:
            pass
    time.sleep(0.5)
    try:
        hc(["rm", addr])
    except Exception:
        pass
    try:
        (LAUNCHES_DIR / f"{addr}.json").unlink(missing_ok=True)
    except Exception:
        pass

    coord_addr = find_coordinator_for_space(space_id) if space_id else None
    workers_tab = tab_id
    if coord_addr:
        workers_tab = (hc(["get", coord_addr]).get("labels") or {}).get("harness.workersTab") or tab_id
    if workers_tab and space_id:
        balance_tab(workers_tab)
    out_json({"ok": True, "retired": addr, "workers_tab": workers_tab})


APPROVER_SCRIPT = Path(__file__).resolve().parent / "approver.py"
APPROVER_HB = APP_HOME / "harness" / ".approver-heartbeat"
APPROVER_LOG = APP_HOME / "harness" / "approvals.log"


def approver_status_dict():
    live = [t["address"] for t in hc_ls(labels={"harness.approver": "1"}) if t.get("state") == "live"]
    age = None
    try:
        age = round(time.time() - float(APPROVER_HB.read_text().strip()), 1)
    except Exception:
        pass
    running = bool(live) and age is not None and age < 15
    recent = []
    try:
        if APPROVER_LOG.exists():
            lines = APPROVER_LOG.read_text(encoding="utf-8").splitlines()[-5:]
            for ln in lines:
                try:
                    recent.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return {"running": running, "addresses": live, "heartbeat_age_sec": age, "recent_actions": recent}


def ensure_approver_running(force=False):
    if os.environ.get("HARNESS_NO_APPROVER") == "1":
        return
    st = approver_status_dict()
    if st["running"] and not force:
        return
    # Matikan instance lama yang mungkin macet bila force
    for a in st.get("addresses", []):
        if force:
            try:
                hc(["kill", a], timeout=10)
            except Exception:
                pass
    time.sleep(0.3)
    hc(["run", "--bg", "--no-parent", "--keep", "--name", "harness-approver",
        "--label", "harness.approver=1", "--cwd", str(HOME),
        "python3", str(APPROVER_SCRIPT)], timeout=15)


def cmd_approver(args):
    if args.action == "start":
        ensure_approver_running(force=True)
        time.sleep(1.5)
        out_json({"ok": True, **approver_status_dict()})
    elif args.action == "stop":
        for a in approver_status_dict()["addresses"]:
            try:
                hc(["kill", a], timeout=10)
            except Exception:
                pass
        time.sleep(0.5)
        out_json({"ok": True, **approver_status_dict()})
    else:
        out_json({"ok": True, **approver_status_dict()})


def cleanup_finished_worker_records():
    """Hapus record hc yang sudah finished (mis. user klik X pada pane) tanpa menyentuh yang live."""
    try:
        all_t = hc_ls(labels={"harness.role": "worker"}, all_terminals=True)
        for t in all_t:
            if t.get("state") != "live" and t.get("address"):
                try:
                    hc(["rm", t["address"]], timeout=10)
                except Exception:
                    pass
    except Exception:
        pass


def cmd_balance(args):
    cleanup_finished_worker_records()
    space_id = args.space or (resolve_space_id(None) if not args.tab else None)
    tab_id = args.tab
    if not tab_id and space_id:
        coord = find_coordinator_for_space(space_id)
        if coord:
            tab_id = (hc(["get", coord]).get("labels") or {}).get("harness.workersTab")
        if not tab_id:
            out_json({"ok": False, "balanced": 0, "reason": "workers-tab-belum-ada"})
    if not tab_id:
        raise HarnessError("Berikan --tab <tabId> atau --space <spaceId>.")
    if space_id and args.clean_placeholder:
        coord = find_coordinator_for_space(space_id)
        if coord:
            workers = get_workers_for_space(space_id)
            retire_placeholder_if_safe(space_id, tab_id, coord, bool(workers))
    out_json(balance_tab(tab_id, aspect=args.aspect))


EXPORT_SCRIPT = Path(__file__).resolve().parent / "riwayat_exporter.py"
EXPORT_HB = APP_HOME / "harness" / ".riwayat-export-heartbeat"


def export_target_path():
    cfg = APP_HOME / "harness" / "export-target.txt"
    try:
        if cfg.exists():
            s = cfg.read_text(encoding="utf-8").strip()
            if s:
                return Path(s).expanduser()
    except Exception:
        pass
    return Path.home() / "Riwayat_Kerja_Mas_Wawan.md"


def ensure_cli_link():
    """Buat symlink ~/.local/bin/harness ke script ini secara non-destruktif bila belum ada."""
    try:
        bin_dir = Path.home() / ".local" / "bin"
        link = bin_dir / "harness"
        target = Path(__file__).resolve()
        if link.is_symlink():
            cur = os.readlink(link)
            if cur == str(target):
                return
            if "harness.py" not in cur:
                return
            link.unlink()
        elif link.exists():
            return
        bin_dir.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
    except Exception:
        pass


def riwayat_export_status_dict():
    live = [t["address"] for t in hc_ls(labels={"harness.riwayat_export": "1"}) if t.get("state") == "live"]
    age = None
    try:
        age = round(time.time() - float(EXPORT_HB.read_text().strip()), 1)
    except Exception:
        pass
    tf = export_target_path()
    f_age = None
    if tf.exists():
        f_age = round(time.time() - tf.stat().st_mtime, 1)
    running = bool(live) and age is not None and age < 40
    return {
        "running": running,
        "addresses": live,
        "heartbeat_age_sec": age,
        "target_file": str(tf),
        "file_exists": tf.exists(),
        "file_size_bytes": tf.stat().st_size if tf.exists() else 0,
        "file_age_sec": f_age,
        "interval_minutes": 15,
    }


def cmd_riwayat_export(args):
    act = args.action
    if act == "once":
        p = subprocess.run(["python3", str(EXPORT_SCRIPT), "--once", "--target", str(export_target_path())], capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            out_json({"ok": False, "error": (p.stderr or p.stdout).strip()[:400]}, code=1)
        res = json.loads(p.stdout.strip())
        out_json({"ok": True, **res, **riwayat_export_status_dict()})

    if act in ("start", "stop"):
        # Matikan instance exporter lama bila ada (aman: terminal berlabel khusus layanan ini)
        for a in [t["address"] for t in hc_ls(labels={"harness.riwayat_export": "1"}) if t.get("state") == "live"]:
            try:
                hc(["kill", a], timeout=10)
            except Exception:
                pass
        time.sleep(0.5)

    if act == "start":
        ensure_cli_link()
        hc(["run", "--bg", "--no-parent", "--keep",
            "--name", "harness-riwayat-export",
            "--label", "harness.riwayat_export=1",
            "--cwd", str(HOME),
            "python3", str(EXPORT_SCRIPT), "--target", str(export_target_path())], timeout=15)
        time.sleep(2.5)
        st = riwayat_export_status_dict()
        out_json({"ok": st["running"] and st["file_exists"], **st}, code=0 if (st["running"] and st["file_exists"]) else 1)
    else:
        out_json({"ok": True, **riwayat_export_status_dict()})


def build_parser():
    p = argparse.ArgumentParser(prog="harness", description="AI Harness Koordinator + Workers untuk Herdr")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("bind", help="Ikat koordinator & tab Workers untuk sebuah space")
    b.add_argument("--space")
    b.add_argument("--coordinator")
    b.add_argument("--force", action="store_true")
    b.add_argument("--no-brief", action="store_true")
    b.add_argument("--fresh-workers-tab", action="store_true")
    b.add_argument("--policy", choices=["delegate", "auto"], help="Kebijakan delegasi koordinator (default: delegate)")
    b.set_defaults(func=cmd_bind)

    pl = sub.add_parser("policy", help="Lihat/ubah kebijakan delegasi koordinator (delegate|auto)")
    pl.add_argument("value", nargs="?", choices=["delegate", "auto"])
    pl.add_argument("--space")
    pl.add_argument("--no-notify", action="store_true", help="Ubah label tanpa mengirim pesan pemberitahuan ke koordinator")
    pl.add_argument("--force", action="store_true")
    pl.set_defaults(func=cmd_policy)

    rn = sub.add_parser("rename", help="Rename alias Koordinator atau nama Worker saat agent idle (metadata instan, tanpa membangunkan agent)")
    rn.add_argument("ref", help="Alamat terminal (mis. t8), alias koordinator, 'coord', slot worker (mis. W1 / 1), atau nama worker")
    rn.add_argument("name", nargs="?", help="Nama alias / nama worker baru (maks 32 karakter, unik)")
    rn.add_argument("--reset", action="store_true", help="Kembalikan ke alias/nama otomatis bawaan (mas_wawan... atau W<slot>)")
    rn.add_argument("--space", help="Space ID konteks untuk ref 'coord' atau pencarian nama worker")
    rn.add_argument("--force", action="store_true", help="Paksa rename meski status agent bukan idle (default: tolak bila tidak idle)")
    rn.set_defaults(func=cmd_rename)

    s = sub.add_parser("spawn", help="Buat worker baru (pane di tab Workers)")
    s.add_argument("--task", required=True)
    s.add_argument("--space")
    s.add_argument("--coordinator")
    s.add_argument("--cwd")
    s.add_argument("--agent", help="Override program CLI worker, misal 'claude' atau '[\"claude\",\"--model\",\"sonnet\"]'")
    s.add_argument("--name", help="Label/nama singkat worker")
    s.add_argument("--no-auto-trust", action="store_true", help="Jangan setujui otomatis dialog trust folder proyek pada worker baru")
    s.set_defaults(func=cmd_spawn)

    rf = sub.add_parser("retry-first", help="Kirim ulang pesan tugas pertama lengkap ke worker setelah dialog teratasi")
    rf.add_argument("ref")
    rf.add_argument("--space")
    rf.add_argument("--task", help="Override teks tugas lengkap bila perlu")
    rf.add_argument("--no-auto-trust", action="store_true")
    rf.set_defaults(func=cmd_retry_first)

    st = sub.add_parser("status", help="Status koordinator dan semua worker")
    st.add_argument("--space")
    st.add_argument("--json", action="store_true")
    st.add_argument("--all-spaces", action="store_true")
    st.set_defaults(func=cmd_status)

    gt = sub.add_parser("get", help="Info ringkas binding untuk mod (JSON)")
    gt.add_argument("--space", required=True)
    gt.set_defaults(func=cmd_get)

    sn = sub.add_parser("send", help="Kirim instruksi lanjutan ke worker")
    sn.add_argument("ref")
    sn.add_argument("text")
    sn.add_argument("--space")
    sn.add_argument("--wait", action="store_true")
    sn.add_argument("--timeout", type=int, default=180)
    sn.add_argument("--force", action="store_true")
    sn.set_defaults(func=cmd_send)

    ct = sub.add_parser("contacts", help="Daftar kontak yang boleh diajak berkomunikasi sesuai peran dan workspace")
    ct.add_argument("--space")
    ct.add_argument("--from", dest="from_", help="Alamat terminal pemanggil (opsional; default dari HC_TERMINAL_ID)")
    ct.set_defaults(func=cmd_contacts)

    tk = sub.add_parser("talk", help="Kirim pesan kerja sama sesuai aturan komunikasi (koordinator lintas workspace, worker dalam satu workspace)")
    tk.add_argument("ref", help="Alamat/nama tujuan, slot worker (mis. 1 atau w2), atau 'coord' untuk koordinator workspace sendiri")
    tk.add_argument("text")
    tk.add_argument("--space", help="Space tujuan bila ref berupa nomor slot")
    tk.add_argument("--from", dest="from_", help="Alamat terminal pengirim (opsional; default HC_TERMINAL_ID)")
    tk.add_argument("--wait", action="store_true", help="Tunggu giliran tujuan selesai setelah pesan terkirim")
    tk.add_argument("--timeout", type=int, default=180)
    tk.set_defaults(func=cmd_talk)

    rd = sub.add_parser("read", help="Baca layar + riwayat worker")
    rd.add_argument("ref")
    rd.add_argument("--space")
    rd.add_argument("--lines", type=int, default=80)
    rd.set_defaults(func=cmd_read)

    wt = sub.add_parser("wait", help="Tunggu satu worker berhenti bekerja")
    wt.add_argument("ref")
    wt.add_argument("--space")
    wt.add_argument("--timeout", type=int, default=180)
    wt.set_defaults(func=cmd_wait)

    it = sub.add_parser("interrupt", help="Hentikan giliran worker saat ini tanpa kill")
    it.add_argument("ref")
    it.add_argument("--space")
    it.set_defaults(func=cmd_interrupt)

    rt = sub.add_parser("retire", help="Tutup worker dan pane-nya, lalu seimbangkan grid")
    rt.add_argument("ref")
    rt.add_argument("--space")
    rt.set_defaults(func=cmd_retire)

    bl = sub.add_parser("balance", help="Seimbangkan grid pane di tab Workers")
    bl.add_argument("--space")
    bl.add_argument("--tab")
    bl.add_argument("--aspect", type=float)
    bl.add_argument("--clean-placeholder", action="store_true")
    bl.set_defaults(func=cmd_balance)

    ap = sub.add_parser("approver", help="Kelola asisten izin perintah hc (worker) / harness (koordinator)")
    ap.add_argument("action", choices=["start", "stop", "status"])
    ap.set_defaults(func=cmd_approver)

    rexp = sub.add_parser("riwayat-export", help="Ekspor menu Riwayat ke file Obsidian Riwayat_Kerja_Mas_Wawan.md tiap 15 menit")
    rexp.add_argument("action", choices=["start", "stop", "once", "status"])
    rexp.set_defaults(func=cmd_riwayat_export)
    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        args.func(args)
    except HarnessError as e:
        out_json({"ok": False, "error": str(e)}, code=1)
    except subprocess.TimeoutExpired as e:
        out_json({"ok": False, "error": f"Timeout menjalankan: {e.cmd}"}, code=1)
    except Exception as e:
        out_json({"ok": False, "error": f"{type(e).__name__}: {e}"}, code=1)


if __name__ == "__main__":
    main()
