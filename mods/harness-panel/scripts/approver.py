#!/usr/bin/env python3
"""approver.py — asisten izin komunikasi untuk terminal AI Harness.

Hanya bertindak pada terminal berlabel harness.role=worker atau harness.role=coordinator
yang sedang `blocked` pada dialog `Approve Bash:` dan hanya bila:
  - Worker: perintah diawali `hc ` (atau tepat `hc`) dan layar menawarkan opsi
    "always allow in this conversation for commands that start with 'hc'".
  - Koordinator: perintah diawali `harness ` (atau tepat `harness`) dengan opsi conversation untuk 'harness'.
Memilih opsi conversation (bukan persist ke settings.json) dan memverifikasi posisi kursor
lewat pembacaan ulang layar sebelum menekan Enter. Semua aksi dicatat ke approvals.log.
"""

import concurrent.futures
import json
import os
import subprocess
import sys
sys.dont_write_bytecode = True
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

APP_HOME = Path(os.environ.get("HERDR_APP_HOME") or (Path.home() / ".config/herdr-app"))
LOG_FILE = APP_HOME / "harness" / "approvals.log"
STATE_FILE = APP_HOME / "harness" / ".approver-heartbeat"

POLL_SEC = 2.0
PRESS_COOLDOWN_SEC = 10.0

last_press = {}


def hc_raw(args, timeout=15):
    env = dict(os.environ)
    env.pop("HC_TERMINAL_ID", None)
    p = subprocess.run(["hc"] + args, capture_output=True, text=True, timeout=timeout, env=env)
    if p.returncode != 0:
        return None
    return p.stdout


def hc_json(args, timeout=15):
    out = hc_raw(args + ["--json"], timeout=timeout)
    if out is None:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def log_event(obj):
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = {"ts": datetime.now(timezone.utc).isoformat(), **obj}
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def command_target_addr(cmd_part):
    """Ekstrak argumen tujuan dari perintah 'hc send ...' (melewati flag yang dikenal)."""
    try:
        toks = cmd_part.split()
    except Exception:
        return None
    i = 2  # lewati 'hc' dan 'send'
    while i < len(toks):
        t = toks[i]
        if t in ("--if", "--timeout"):
            i += 2
            continue
        if t.startswith("-"):
            i += 1
            continue
        return t
    return None


def target_harness_space(ref):
    info = hc_json(["get", ref], timeout=10)
    if not info:
        return None
    labels = info.get("labels") or {}
    return labels.get("harness.space") or labels.get("herdr.space")


def inspect_and_approve(item):
    addr, role, prefix, msg, my_space = item
    now = time.time()
    if now - last_press.get(addr, 0) < PRESS_COOLDOWN_SEC:
        return None

    # Lapis kedua: jangan setujui otomatis perintah `hc send` lintas workspace dari worker
    if role == "worker" and prefix == "hc":
        cmd_part0 = msg.split("Approve Bash:", 1)[1].strip() if "Approve Bash:" in msg else ""
        if cmd_part0.startswith("hc send"):
            t_ref = command_target_addr(cmd_part0)
            if t_ref:
                t_space = target_harness_space(t_ref)
                if t_space and my_space and t_space != my_space:
                    last_press[addr] = now
                    log_event({
                        "action": "skipped-policy-cross-workspace-hc-send",
                        "address": addr, "target": t_ref,
                        "my_space": my_space, "target_space": t_space,
                    })
                    return None

    screen = hc_raw(["read", "--lines", "0", addr], timeout=12)
    if not screen or "Run this command?" not in screen:
        return None

    conv_marker = "always allow in this conversation"
    target_frag = f"commands that start with '{prefix}'"
    if conv_marker not in screen or target_frag not in screen:
        return None

    # Pastikan teks perintah yang diminta memang diawali prefix (bukan 'foo && hc')
    cmd_part = msg.split("Approve Bash:", 1)[1].strip() if "Approve Bash:" in msg else ""
    if not (cmd_part == prefix or cmd_part.startswith(prefix + " ") or cmd_part.startswith(prefix + "\n")):
        return None

    lines = screen.splitlines()
    cursor_idx = None
    opt2_idx = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(">") and cursor_idx is None:
            cursor_idx = i
        if conv_marker in line and f"'{prefix}'" in line:
            opt2_idx = i
            break

    if cursor_idx is None or opt2_idx is None:
        return None

    delta = opt2_idx - cursor_idx
    if delta > 0:
        keys = ["down"] * min(delta, 4)
        hc_raw(["keys", addr] + keys, timeout=10)
    elif delta < 0:
        keys = ["up"] * min(-delta, 4)
        hc_raw(["keys", addr] + keys, timeout=10)

    # Verifikasi ulang layar sebelum menekan Enter
    screen2 = hc_raw(["read", "--lines", "0", addr], timeout=12)
    if not screen2 or "Run this command?" not in screen2:
        return None
    verified = False
    for line in screen2.splitlines():
        s = line.strip()
        if conv_marker in s and f"'{prefix}'" in s and s.startswith(">"):
            verified = True
            break
    if not verified:
        log_event({"action": "aborted-cursor-mismatch", "address": addr, "role": role})
        return None

    last_press[addr] = now
    res = hc_raw(["keys", addr, "enter"], timeout=10)
    if res is not None:
        log_event({"action": "allowed-conversation-prefix", "address": addr, "role": role, "prefix": prefix, "command": cmd_part[:200]})
        return {"address": addr, "role": role, "prefix": prefix}
    return None


def collect_targets():
    targets = []
    # Worker boleh mengeluarkan perintah 'hc' (lapor/sub-agen) dan 'harness' (talk/contacts — ditegakkan policy di CLI).
    # Koordinator hanya 'harness' (spawn/send/status/talk/contacts). Persetujuan selalu hanya dalam percakapan.
    role_prefixes = (("worker", ("hc", "harness")), ("coordinator", ("harness",)))
    for role, prefixes in role_prefixes:
        out = hc_json(["ls", "--label", f"harness.role={role}"])
        terms = (out or {}).get("terminals", []) if isinstance(out, dict) else []
        addrs = [t["address"] for t in terms if t.get("state") == "live"]
        if not addrs:
            continue
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, len(addrs))) as ex:
            infos = list(ex.map(lambda a: hc_json(["get", a]), addrs))
        for a, info in zip(addrs, infos):
            if not info:
                continue
            st = info.get("status") if isinstance(info.get("status"), dict) else {}
            if st.get("state") != "blocked":
                continue
            msg = st.get("msg") or ""
            labels = info.get("labels") or {}
            my_space = labels.get("harness.space") or labels.get("herdr.space")
            for prefix in prefixes:
                if msg.startswith(f"Approve Bash: {prefix} ") or msg.strip() == f"Approve Bash: {prefix}":
                    targets.append((a, role, prefix, msg, my_space))
                    break
    return targets


def deliver_policy_updates():
    """Kirim pemberitahuan aturan komunikasi v2 ke koordinator lama HANYA saat sedang idle/done (tidak pernah saat working/blocked)."""
    import harness as h
    out = hc_json(["ls", "--label", "harness.role=coordinator"])
    terms = (out or {}).get("terminals", []) if isinstance(out, dict) else []
    addrs = [t["address"] for t in terms if t.get("state") == "live"]
    if not addrs:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(addrs))) as ex:
        infos = list(ex.map(lambda a: hc_json(["get", a]), addrs))
    for a, info in zip(addrs, infos):
        if not info:
            continue
        labels = info.get("labels") or {}
        if labels.get("harness.briefed") != "1" or labels.get("harness.policy_ver") == "2":
            continue
        st = info.get("status") if isinstance(info.get("status"), dict) else {}
        if st.get("state") not in ("idle", "done"):
            continue
        env = dict(os.environ)
        env.pop("HC_TERMINAL_ID", None)
        p = subprocess.run(["hc", "send", "--json", a, h.COMM_POLICY_V2_NOTICE],
                           capture_output=True, text=True, timeout=90, env=env)
        if p.returncode == 0:
            subprocess.run(["hc", "label", a, "harness.policy_ver=2"], capture_output=True, text=True, timeout=10, env=env)
            log_event({"action": "delivered-comm-policy-v2", "address": a})


def main():
    log_event({"action": "approver-started", "pid": os.getpid()})
    while True:
        try:
            targets = collect_targets()
            if targets:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(targets))) as ex:
                    list(ex.map(inspect_and_approve, targets))
            deliver_policy_updates()
            STATE_FILE.write_text(str(time.time()))
        except Exception as e:
            log_event({"action": "error", "error": str(e)[:200]})
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
