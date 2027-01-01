#!/usr/bin/env python3
"""Unit & integrasi berbasis proses nyata (subprocess) untuk tg_alias_sync.py.

Menggunakan binary tiruan `herdr`, `hc`, dan `herdr-app` di direktori sementara
yang meniru format JSON dan aturan Herdr 0.9.5 (termasuk validasi nama agen dan
penolakan rename bila target tidak ada). Tidak menyentuh Herdr/herdr-app sungguhan.
"""

from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "tg_alias_sync.py"
sys.path.insert(0, str(HERE))

import tg_alias_sync as mod  # noqa: E402


FAKE_HERDR = r'''#!/usr/bin/env python3
import fcntl, json, os, re, sys
from pathlib import Path

home = Path(os.environ["FAKE_HOME"])
state_p = home / "tui_state.json"
lock_p = home / "tui_state.lock"

argv = sys.argv[1:]
session = None
if argv[:1] == ["--session"]:
    session = argv[1]
    argv = argv[2:]

def out(obj, rc=0):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.exit(rc)

def err(code, msg):
    out({"id": "fake", "error": {"code": code, "message": msg}}, 1)

with open(lock_p, "w") as lf:
    fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
    s = json.loads(state_p.read_text())
    s.setdefault("mutations", [])
    s.setdefault("plugin_actions", [])
    s.setdefault("action_log_entries", [])
    s["sessions_seen"] = sorted(set(s.get("sessions_seen", []) + ([session] if session else [])))

    def save():
        state_p.write_text(json.dumps(s, ensure_ascii=False))

    if len(argv) < 2:
        err("bad_args", "butuh group dan subcommand")
    g, sub = argv[0], argv[1]

    if (g, sub) == ("tab", "list"):
        out({"result": {"type": "tab_list", "tabs": list(s["tabs"].values())}})
    elif (g, sub) == ("tab", "rename"):
        tid, label = argv[2], " ".join(argv[3:])
        if tid not in s["tabs"]:
            err("tab_not_found", f"tab {tid} not found")
        if label == "FAILME":
            err("injected_failure", "gagal disuntik untuk uji")
        old = s["tabs"][tid].get("label", "")
        s["tabs"][tid]["label"] = label
        s["mutations"].append({"cmd": "tab.rename", "id": tid, "old": old, "new": label})
        save()
        out({"result": {"type": "tab_info", "tab": s["tabs"][tid]}})
    elif (g, sub) == ("agent", "list"):
        out({"result": {"type": "agent_list", "agents": list(s["agents"].values())}})
    elif (g, sub) == ("agent", "rename"):
        target = argv[2]
        rest = argv[3:]
        found = None
        for a in s["agents"].values():
            if a.get("pane_id") == target or (a.get("name") and a.get("name") == target):
                found = a
                break
        if not found:
            err("agent_not_found", f"agent target {target} not found")
        if rest == ["--clear"]:
            old = found.pop("name", None)
            s["mutations"].append({"cmd": "agent.clear_name", "id": found["pane_id"], "old": old})
        elif len(rest) == 1:
            nm = rest[0]
            if not re.match(r"^[a-z][a-z0-9_-]{0,31}$", nm):
                err("invalid_agent_name", "agent name must start with a lowercase letter and contain only lowercase letters, digits, '-' or '_' (1-32 characters)")
            for pid, a in s["agents"].items():
                if pid != found["pane_id"] and a.get("name") == nm:
                    err("agent_name_conflict", f"agent name {nm} already in use")
            old = found.get("name")
            found["name"] = nm
            s["mutations"].append({"cmd": "agent.rename", "id": found["pane_id"], "old": old, "new": nm})
        else:
            err("bad_args", "argumen agent rename salah")
        save()
        out({"result": {"type": "agent_info", "agent": found}})
    elif (g, sub) == ("workspace", "list"):
        out({"result": {"type": "workspace_list", "workspaces": list(s["workspaces"].values())}})
    elif (g, sub) == ("workspace", "rename"):
        wid, label = argv[2], " ".join(argv[3:])
        if wid not in s["workspaces"]:
            err("workspace_not_found", f"workspace {wid} not found")
        old = s["workspaces"][wid].get("label", "")
        s["workspaces"][wid]["label"] = label
        s["mutations"].append({"cmd": "workspace.rename", "id": wid, "old": old, "new": label})
        save()
        out({"result": {"type": "workspace_info", "workspace": s["workspaces"][wid]}})
    elif (g, sub) == ("pane", "list"):
        out({"result": {"type": "pane_list", "panes": list(s["panes"].values())}})
    elif (g, sub) == ("pane", "rename"):
        pid, label = argv[2], " ".join(argv[3:])
        if pid not in s["panes"]:
            err("pane_not_found", f"pane {pid} not found")
        old = s["panes"][pid].get("label") or ""
        s["panes"][pid]["label"] = label
        s["mutations"].append({"cmd": "pane.rename", "id": pid, "old": old, "new": label})
        save()
        out({"result": {"type": "pane_info", "pane": s["panes"][pid]}})
    elif (g, sub) == ("plugin", "action") and len(argv) >= 4 and argv[2] == "invoke":
        full = argv[3]
        act = full.split(".")[-1]
        s["plugin_actions"].append(full)
        lid = f"fake-log-{len(s['action_log_entries']) + 1}"
        if act == "status":
            stxt = s.get("plugin_status_stdout", "daemon not running")
        elif act == "resync":
            stxt = "resync requested"
        else:
            stxt = "ok"
        s["action_log_entries"].append({
            "log_id": lid, "action_id": act, "status": "succeeded",
            "exit_code": 0, "stdout": stxt, "stderr": ""
        })
        save()
        out({"result": {"log": {"log_id": lid}}})
    elif (g, sub) == ("plugin", "log"):
        out({"result": {"logs": list(reversed(s["action_log_entries"]))}})
    else:
        err("unsupported", f"perintah tiruan tidak didukung: {argv}")
'''


FAKE_HC = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

home = Path(os.environ["FAKE_HOME"])
hc_p = home / "hc_state.json"
data = json.loads(hc_p.read_text())
terms = data["terminals"]
argv = sys.argv[1:]

if argv and argv[0] == "ls":
    sys.stdout.write(json.dumps({"terminals": list(terms.values()), "hidden_finished": []}) + "\n")
    sys.exit(0)
if len(argv) >= 2 and argv[0] == "get":
    t = terms.get(argv[1])
    if t is None:
        sys.stdout.write(json.dumps({"error": "not_found"}) + "\n")
        sys.exit(1)
    sys.stdout.write(json.dumps(t) + "\n")
    sys.exit(0)
sys.exit(2)
'''


FAKE_APP = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
home = Path(os.environ["FAKE_HOME"])
data = json.loads((home / "app_ls.json").read_text())
sys.stdout.write(json.dumps(data) + "\n")
'''


class BridgeTestCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="tg-alias-unit-")
        self.tmp = Path(self._td.name)
        self.fake_home = self.tmp / "fakehome"
        self.fake_home.mkdir()
        os.chmod(self.fake_home, 0o700)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.herdr_bin = self._write_exe("herdr", FAKE_HERDR)
        self.hc_bin = self._write_exe("hc", FAKE_HC)
        self.app_bin = self._write_exe("herdr-app", FAKE_APP)

        self.cfg_path = self.tmp / "config.json"
        self.map_path = self.tmp / "mappings.json"
        self.state_dir = self.tmp / "bridge-state"

        self.env = dict(os.environ)
        self.env["FAKE_HOME"] = str(self.fake_home)
        self.reset_fixtures()

    def tearDown(self):
        # Pastikan tidak ada watcher uji yang tertinggal.
        self.run_cli("stop")
        self._td.cleanup()

    def _write_exe(self, name: str, content: str) -> str:
        p = self.bin_dir / name
        p.write_text(content)
        p.chmod(0o755)
        return str(p)

    def reset_fixtures(self):
        tui = {
            "workspaces": {
                "w1": {"workspace_id": "w1", "label": "~", "active_tab_id": "w1:t1"},
                "w2": {"workspace_id": "w2", "label": "Proyek2", "active_tab_id": "w2:t20"},
            },
            "tabs": {
                "w1:t1": {"tab_id": "w1:t1", "workspace_id": "w1", "label": "1"},
                "w1:t10": {"tab_id": "w1:t10", "workspace_id": "w1", "label": "10"},
                "w1:t11": {"tab_id": "w1:t11", "workspace_id": "w1", "label": "11"},
                "w1:t12": {"tab_id": "w1:t12", "workspace_id": "w1", "label": "12"},
                "w2:t20": {"tab_id": "w2:t20", "workspace_id": "w2", "label": "20"},
            },
            "agents": {
                "w1:p10": {
                    "pane_id": "w1:p10", "tab_id": "w1:t10", "workspace_id": "w1",
                    "name": "agen-lama", "agent": "opencode", "agent_status": "idle",
                    "terminal_id": "term-A",
                },
                "w1:p12": {
                    "pane_id": "w1:p12", "tab_id": "w1:t12", "workspace_id": "w1",
                    "name": "agent-dua", "agent": "claude", "agent_status": "idle",
                    "terminal_id": "term-B",
                },
                "w2:p20": {
                    "pane_id": "w2:p20", "tab_id": "w2:t20", "workspace_id": "w2",
                    "agent": "opencode", "agent_status": "idle", "terminal_id": "term-C",
                },
            },
            "panes": {
                "w1:p1": {"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "cwd": "/home/u"},
                "w1:p10": {"pane_id": "w1:p10", "tab_id": "w1:t10", "workspace_id": "w1", "label": "p10"},
                "w1:p11": {"pane_id": "w1:p11", "tab_id": "w1:t11", "workspace_id": "w1"},
                "w1:p12": {"pane_id": "w1:p12", "tab_id": "w1:t12", "workspace_id": "w1"},
                "w2:p20": {"pane_id": "w2:p20", "tab_id": "w2:t20", "workspace_id": "w2"},
            },
            "mutations": [],
            "plugin_actions": [],
            "action_log_entries": [],
        }
        hc = {
            "terminals": {
                "t3x": {"address": "t3x", "state": "live", "labels": {
                    "harness.role": "coordinator", "harness.alias": "wawan",
                    "harness.space": "sp1", "where": "Github / Coordinator",
                }},
                "t44": {"address": "t44", "state": "live", "labels": {
                    "harness.role": "coordinator", "harness.alias": "mas_wawan-2",
                    "harness.space": "sp1",
                }},
                "t3z": {"address": "t3z", "state": "live", "labels": {
                    "harness.role": "worker", "harness.slot": "1",
                    "harness.name": "riwayat-core",
                    "harness.task": "W1 · tugas panjang yang tidak boleh bocor ke nama topik",
                    "harness.space": "sp1",
                }},
                "t40": {"address": "t40", "state": "live", "labels": {
                    "harness.role": "worker", "harness.slot": "2",
                    "harness.name": "",
                    "harness.task": "W2 · Audit keamanan pembayaran yang panjang sekali",
                    "harness.space": "sp1",
                }},
                "t42": {"address": "t42", "state": "live", "labels": {
                    "harness.role": "worker", "harness.slot": "3",
                    "harness.name": "tui-theme", "harness.space": "sp1",
                }},
                "t9z": {"address": "t9z", "state": "live", "labels": {"where": "Github / 3"}},
                "tdead": {"address": "tdead", "state": "finished", "labels": {
                    "harness.role": "worker", "harness.slot": "9", "harness.name": "lama",
                }},
            }
        }
        app_ls = {"spaces": [{"id": "sp1", "name": "Github", "tabs": [{"id": "tb1", "name": "Coordinator"}]}], "recent": []}
        (self.fake_home / "tui_state.json").write_text(json.dumps(tui, ensure_ascii=False))
        (self.fake_home / "hc_state.json").write_text(json.dumps(hc, ensure_ascii=False))
        (self.fake_home / "app_ls.json").write_text(json.dumps(app_ls, ensure_ascii=False))
        self.set_config({})
        self.set_mappings([])

    # Helper I/O di bawah flock agar aman dibaca bersamaan dengan watcher.
    def _locked_read(self, path: Path):
        lp = path.parent / "tui_state.lock"
        with open(lp, "a+") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_SH)
            try:
                return json.loads(path.read_text())
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def _locked_write_tui(self, mutate_fn):
        lp = self.fake_home / "tui_state.lock"
        with open(lp, "w") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            p = self.fake_home / "tui_state.json"
            s = json.loads(p.read_text())
            mutate_fn(s)
            p.write_text(json.dumps(s, ensure_ascii=False))
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def read_tui(self):
        return self._locked_read(self.fake_home / "tui_state.json")

    def read_hc_raw_bytes(self) -> bytes:
        return (self.fake_home / "hc_state.json").read_bytes()

    def write_hc(self, data):
        (self.fake_home / "hc_state.json").write_text(json.dumps(data, ensure_ascii=False))

    def set_config(self, cfg: dict):
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False))

    def set_mappings(self, bindings: list):
        self.map_path.write_text(json.dumps({"version": 1, "bindings": bindings}, ensure_ascii=False))

    def run_cli(self, *cli_args: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        argv = [
            sys.executable, str(SCRIPT), *cli_args,
            "--config", str(self.cfg_path),
            "--mappings", str(self.map_path),
            "--state-dir", str(self.state_dir),
            "--herdr-bin", self.herdr_bin,
            "--hc-bin", self.hc_bin,
            "--herdr-app-bin", self.app_bin,
        ]
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=40)

    def ok_json(self, *cli_args: str):
        p = self.run_cli(*cli_args, "--json")
        self.assertEqual(p.returncode, 0, f"CLI gagal rc={p.returncode}\nstdout={p.stdout}\nstderr={p.stderr}")
        return json.loads(p.stdout)

    # ------------------------------------------------------------------
    # 1. Nama koordinator & worker (pure functions + integrasi)
    # ------------------------------------------------------------------

    def test_01_coordinator_alias_custom_and_fallbacks(self):
        cfg = mod.load_config(None)
        lb = {"harness.role": "coordinator", "harness.alias": "wawan"}
        self.assertEqual(mod.coordinator_alias(lb, "t3x", cfg), "wawan")
        self.assertEqual(mod.coordinator_alias({"harness.alias": "mas_wawan-2"}, "t3x", cfg), "mas_wawan-2")

        # Fallback saat label kosong
        empty = {"harness.alias": "   "}
        self.assertEqual(mod.coordinator_alias(empty, "t3x", cfg), "coordinator")
        cfg_addr = dict(cfg, coordinator_fallback="address")
        self.assertEqual(mod.coordinator_alias(empty, "t3x", cfg_addr), "t3x")
        cfg_name = dict(cfg, coordinator_fallback="name")
        self.assertEqual(
            mod.coordinator_alias({"harness.alias": "", "harness.name": "bos-ku"}, "t3x", cfg_name), "bos-ku"
        )
        # Label alias berisi banner tugas dianggap bukan alias
        self.assertEqual(mod.coordinator_alias({"harness.alias": "1 · tugas panjang"}, "t3x", cfg), "coordinator")

    def test_02_worker_styles_and_no_task_leak(self):
        lb_name = {"harness.role": "worker", "harness.slot": "1", "harness.name": "riwayat-core",
                   "harness.task": "W1 · tugas sangat panjang yang tidak boleh bocor"}
        lb_noname = {"harness.role": "worker", "harness.slot": "2", "harness.name": "",
                     "harness.task": "W2 · Audit keamanan pembayaran yang panjang sekali"}
        base = mod.load_config(None)

        c1 = dict(base, worker_style="name_or_slot")
        self.assertEqual(mod.worker_alias(lb_name, "t3z", c1), "riwayat-core")
        self.assertEqual(mod.worker_alias(lb_noname, "t40", c1), "W2")

        c2 = dict(base, worker_style="slot")
        self.assertEqual(mod.worker_alias(lb_name, "t3z", c2), "W1")
        self.assertEqual(mod.worker_alias(lb_noname, "t40", c2), "W2")

        c3 = dict(base, worker_style="task_short")
        self.assertEqual(mod.worker_alias(lb_name, "t3z", c3), "riwayat-core")
        ts = mod.worker_alias(lb_noname, "t40", c3)
        self.assertTrue(ts.startswith("Audit keamanan"), ts)
        self.assertNotIn("W2", ts)
        self.assertNotIn("·", ts)
        self.assertLessEqual(len(ts), 32)

        # harness.name terkontaminasi banner tugas W<n> · -> dibuang, pakai fallback slot
        dirty_name = {"harness.role": "worker", "harness.slot": "3", "harness.name": "W3 · tugas panjang..."}
        got = mod.worker_alias(dirty_name, "t42", c1)
        self.assertEqual(got, "W3")
        self.assertNotIn("tugas panjang", got)

        # Slot tidak ada -> fallback deterministik dari alamat terminal
        self.assertEqual(mod.worker_alias({}, "t99", c1), "worker-t99")

    def test_03_cleaning_chars_emoji_and_max_length(self):
        raw = "\x1b[31m\x00wawan\n\x07\x07  ·  \u202emas\u200b_wawan\ufe0f 🔥🔥🔥  "
        out = mod.clean_label(raw, 32)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x00", out)
        self.assertNotIn("\u202e", out)
        self.assertNotIn("\u200b", out)
        self.assertNotIn("\n", out)
        self.assertNotIn("🔥🔥", out)
        self.assertFalse(out.startswith("-"))
        self.assertNotIn("  ", out)

        long_name = "alias-" + ("a" * 100)
        cleaned = mod.clean_label(long_name, 32)
        self.assertLessEqual(len(cleaned), 32)
        self.assertEqual(cleaned, mod.clean_label(long_name, 32))

        dashy = mod.clean_label("-rf / jangan", 32)
        self.assertFalse(dashy.startswith("-"), dashy)

    def test_04_to_agent_name_and_topic_prediction_limits(self):
        for raw in ["Wawan ☕ 123", "99 bot", "___", "a" * 60, "🔥api", "mas_wawan-2", ""]:
            an = mod.to_agent_name(raw)
            self.assertRegex(an, r"^[a-z][a-z0-9_-]{0,31}$", f"input={raw!r} -> {an!r}")

        t1 = mod.predict_telegram_topic_name("Github", "w1", "", "wawan", "opencode")
        self.assertEqual(t1, "Github · wawan")
        t2 = mod.predict_telegram_topic_name("Github", "w1", "agenCustom", "tabLabel", "opencode")
        self.assertEqual(t2, "Github · agenCustom")
        t3 = mod.predict_telegram_topic_name("", "w1", "", "", "opencode")
        self.assertEqual(t3, "w1 · opencode")
        t4 = mod.predict_telegram_topic_name("", "", "", "", "")
        self.assertEqual(t4, "agent")
        # Uji batas UTF-16 unit = 128 dengan emoji astral (2 unit per emoji)
        huge = "🔥" * 200
        t5 = mod.predict_telegram_topic_name("W" * 50, "w1", huge, "", "opencode")
        self.assertLessEqual(len(t5.encode("utf-16-le")) // 2, 128)

    # ------------------------------------------------------------------
    # 2. Mapping, anti-duplikasi, idempotensi, dry-run, snapshot, rollback
    # ------------------------------------------------------------------

    def test_05_antidup_deterministic_and_once_idempotent(self):
        # Dua koordinator sama-sama ingin nama 'wawan', satu tab non-target sudah bernama 'wawan'.
        def mut(s):
            s["tabs"]["w1:t1"]["label"] = "wawan"  # tab non-target milik user
        self._locked_write_tui(mut)
        self.set_mappings([
            {"id": "b-second-addr", "source": {"terminal": "t44"}, "target": {"tab_id": "w1:t11"}, "alias_override": "wawan"},
            {"id": "a-first-addr", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}, "alias_override": "wawan"},
        ])
        cfg = {"default_workspace_label": "keep"}
        self.set_config(cfg)

        r1 = self.ok_json("--once")
        self.assertEqual(r1["failed_count"], 0, r1)
        self.assertGreaterEqual(r1["changes"], 2)
        tui1 = self.read_tui()
        self.assertEqual(tui1["tabs"]["w1:t10"]["label"], "wawan-2")
        self.assertEqual(tui1["tabs"]["w1:t11"]["label"], "wawan-3")
        self.assertEqual(tui1["tabs"]["w1:t1"]["label"], "wawan")  # milik user tidak disentuh
        mut_count_after_run1 = len(tui1["mutations"])

        # Run kedua harus 0 perubahan (tidak bergeser jadi -4/-5, tidak memanggil mutasi sama sekali)
        r2 = self.ok_json("--once")
        self.assertEqual(r2["changes"], 0, r2)
        tui2 = self.read_tui()
        self.assertEqual(len(tui2["mutations"]), mut_count_after_run1)
        self.assertEqual(tui2["tabs"]["w1:t10"]["label"], "wawan-2")
        self.assertEqual(tui2["tabs"]["w1:t11"]["label"], "wawan-3")

    def test_06_casefold_antidup_and_worker_fallback_labels(self):
        self.set_mappings([
            {"id": "w1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}, "alias_override": "Wawan"},
            {"id": "w2", "source": {"terminal": "t44"}, "target": {"tab_id": "w1:t11"}, "alias_override": "wawan"},
            {"id": "wk1", "source": {"terminal": "t3z"}, "target": {"tab_id": "w1:t12"}},
            {"id": "wk2", "source": {"terminal": "t40"}, "target": {"tab_id": "w2:t20"}},
        ])
        self.set_config({"default_workspace_label": "keep", "clear_agent_name": False})
        self.ok_json("--once")
        tui = self.read_tui()
        labels = {tui["tabs"][k]["label"] for k in ("w1:t10", "w1:t11")}
        self.assertEqual(labels, {"Wawan", "wawan-2"})
        self.assertEqual(tui["tabs"]["w1:t12"]["label"], "riwayat-core")
        self.assertEqual(tui["tabs"]["w2:t20"]["label"], "W2")

        # Pastikan prediksi judul topik memakai format plugin "<ws> · <alias>" atau nama agen live.
        plan = self.ok_json("--dry-run")
        for it in plan["items"]:
            if "predicted_topic_title" in it:
                self.assertLessEqual(len(it["predicted_topic_title"].encode("utf-16-le")) // 2, 128)

    def test_07_dry_run_mutates_nothing_and_creates_no_state_dir(self):
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
            {"id": "w1", "source": {"terminal": "t3z"}, "target": {"tab_id": "w1:t11"}},
        ])
        tui_before = self.read_tui()
        hc_before = self.read_hc_raw_bytes()

        self.assertFalse(self.state_dir.exists())
        p = self.run_cli("--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("DRY-RUN", p.stdout)
        self.assertIn("wawan", p.stdout)

        # Dry-run tanpa flag apa pun juga default aman.
        p2 = self.run_cli()
        self.assertEqual(p2.returncode, 0, p2.stderr)

        tui_after = self.read_tui()
        self.assertEqual(tui_after["tabs"], tui_before["tabs"])
        self.assertEqual(tui_after["workspaces"], tui_before["workspaces"])
        self.assertEqual(tui_after["agents"], tui_before["agents"])
        self.assertEqual(tui_after["mutations"], [])
        self.assertEqual(self.read_hc_raw_bytes(), hc_before)
        self.assertFalse(self.state_dir.exists(), "dry-run tidak boleh membuat direktori state")

    def test_08_snapshot_merge_and_rollback_restores_true_originals(self):
        # Mulai dengan clear_agent_name=False agar fokus label tab, lalu ganti strategi.
        self.set_config({"default_workspace_label": "keep", "clear_agent_name": False})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
            {"id": "wk", "source": {"terminal": "t3z"}, "target": {"tab_id": "w2:t20"}},
        ])
        self.ok_json("--once")
        tui = self.read_tui()
        self.assertEqual(tui["tabs"]["w1:t10"]["label"], "wawan")
        self.assertEqual(tui["tabs"]["w2:t20"]["label"], "riwayat-core")

        # Ganti strategi ke slot murni; snapshot harus tetap menyimpan old ASLI ("10"), bukan "wawan".
        self.set_config({"worker_style": "slot", "default_workspace_label": "keep", "clear_agent_name": False})
        r2 = self.ok_json("--once")
        self.assertEqual(r2["changes"], 1)
        self.assertEqual(self.read_tui()["tabs"]["w2:t20"]["label"], "W1")
        snap = json.loads((self.state_dir / "snapshots" / "latest.json").read_text())
        self.assertEqual(snap["entries"]["tab:w1:t10"]["old"], "10")
        self.assertEqual(snap["entries"]["tab:w2:t20"]["old"], "20")

        # Rollback dry-run tidak mengubah apa pun.
        rb_dry = self.ok_json("--rollback", "--dry-run")
        self.assertTrue(rb_dry["dry_run"])
        self.assertEqual(self.read_tui()["tabs"]["w1:t10"]["label"], "wawan")

        # Rollback nyata mengembalikan label asli.
        rb = self.ok_json("--rollback")
        self.assertEqual(rb["failed_count"], 0)
        tui_rb = self.read_tui()
        self.assertEqual(tui_rb["tabs"]["w1:t10"]["label"], "10")
        self.assertEqual(tui_rb["tabs"]["w2:t20"]["label"], "20")
        self.assertFalse((self.state_dir / "snapshots" / "latest.json").exists())
        self.assertTrue(list((self.state_dir / "snapshots").glob("rolled-back-*.json")))

        # Rollback kedua idempoten / no-op bersih.
        rb2 = self.ok_json("--rollback")
        self.assertEqual(rb2.get("rolled_back", 0), 0)

    def test_09_agent_mode_sanitizes_names_and_rollback_clear(self):
        self.set_config({"apply_mode": "agent", "default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "a1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}, "alias_override": "Mas Wawan"},
            {"id": "a2", "source": {"terminal": "t3z"}, "target": {"agent_name": "agent-dua"}, "alias_override": "Mas Wawan"},
            {"id": "a3", "source": {"terminal": "t42"}, "target": {"pane_id": "w2:p20"}, "alias_override": "🔥 Worker 3"},
        ])
        r = self.ok_json("--once")
        self.assertEqual(r["failed_count"], 0, r.get("failed"))
        agents = self.read_tui()["agents"]
        self.assertEqual(agents["w1:p10"]["name"], "mas-wawan")
        self.assertEqual(agents["w1:p12"]["name"], "mas-wawan-2")
        self.assertRegex(agents["w2:p20"]["name"], r"^[a-z][a-z0-9_-]{0,31}$")

        # agent.name dipakai lebih dulu daripada tab label oleh plugin -> prediksi topik memakai nama agen.
        items = [i for i in r["items"] if i.get("status") in ("ok", "noop")]
        by_bid = {i["binding_id"]: i for i in items}
        self.assertEqual(by_bid["a1"]["predicted_topic_title"], "~ · mas-wawan")

        self.ok_json("--rollback")
        agents2 = self.read_tui()["agents"]
        self.assertEqual(agents2["w1:p10"]["name"], "agen-lama")
        self.assertEqual(agents2["w1:p12"]["name"], "agent-dua")
        self.assertNotIn("name", agents2["w2:p20"], "agent yang tadinya tanpa name harus kembali --clear")

    def test_10_clear_agent_name_for_tab_mode_and_terminal_guard_on_rollback(self):
        self.set_config({"apply_mode": "tab", "clear_agent_name": True, "default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
        ])
        self.ok_json("--once")
        s = self.read_tui()
        self.assertEqual(s["tabs"]["w1:t10"]["label"], "wawan")
        self.assertNotIn("name", s["agents"]["w1:p10"], "agent.name custom harus di-clear agar TabLabel dipakai plugin")

        # Simulasikan pane diganti sesi agen BARU (terminal_id berbeda) sebelum rollback:
        def swap_term(st):
            st["agents"]["w1:p10"]["terminal_id"] = "term-BARU-MILIK-ORANG-LAIN"
            st["agents"]["w1:p10"]["name"] = "agenOrangLain"
        self._locked_write_tui(swap_term)
        rb = self.ok_json("--rollback")
        self.assertTrue(any("terminal_id" in x["reason"] for x in rb["skipped"]))
        # Label tab dikembalikan ("10"), tapi agent.name milik sesi baru TIDAK ditimpa.
        s2 = self.read_tui()
        self.assertEqual(s2["tabs"]["w1:t10"]["label"], "10")
        self.assertEqual(s2["agents"]["w1:p10"]["name"], "agenOrangLain")

    # ------------------------------------------------------------------
    # 3. Pagar keamanan target (tidak menebak pane/shell/user)
    # ------------------------------------------------------------------

    def test_11_safety_gates_reject_non_agent_pane_non_harness_unknown_tab(self):
        self.set_config({"default_workspace_label": "always"})
        self.set_mappings([
            # Pane shell biasa tanpa agen live (mirip pane setup / bash) -> WAJIB ditolak.
            {"id": "bad-pane", "source": {"terminal": "t3x"}, "target": {"pane_id": "w1:p1"}},
            # Terminal herdr-app bukan koordinator/worker -> WAJIB ditolak.
            {"id": "bad-src", "source": {"terminal": "t9z"}, "target": {"tab_id": "w1:t1"}},
            # Terminal yang sudah exited -> ditolak.
            {"id": "dead-src", "source": {"terminal": "tdead"}, "target": {"tab_id": "w1:t11"}},
            # Tab ID tidak ada -> tidak membuat tab baru, tidak rename.
            {"id": "no-tab", "source": {"terminal": "t3x"}, "target": {"tab_id": "w9:t99"}},
            # Mode agent pada tab tanpa agen TUI live -> tidak ada agent rename.
            {"id": "no-live-agent", "source": {"terminal": "t3z"}, "target": {"tab_id": "w1:t11"}, "apply_mode": "agent"},
            # Target sah (untuk memastikan sisanya jalan dan pagar di atas memang yang menahan).
            {"id": "good", "source": {"terminal": "t3z"}, "target": {"tab_id": "w1:t12"}},
        ])
        r = self.ok_json("--once")
        reasons = {i["binding_id"]: i.get("reason", "") for i in r["items"] if i.get("status") == "skipped"}
        self.assertIn("bad-pane", reasons)
        self.assertIn("tidak memiliki agen TUI live", reasons["bad-pane"])
        self.assertIn("bad-src", reasons)
        self.assertIn("dead-src", reasons)
        self.assertIn("no-tab", reasons)
        self.assertIn("no-live-agent", reasons)
        s = self.read_tui()
        self.assertEqual(s["tabs"]["w1:t1"]["label"], "1")
        self.assertEqual(s["tabs"]["w1:t11"]["label"], "11")
        self.assertNotIn("w9:t99", s["tabs"])
        # Workspace `always` boleh disinkronkan bila aman, tapi di w1 ada agen non-target -> managed_only menahan.
        self.assertEqual(s["tabs"]["w1:t12"]["label"], "riwayat-core")

    def test_12_forbid_tab_ids_conflict_claim_and_multi_agent_tab_guard(self):
        # Tab w1:t10 punya >1 agen live -> mode tab default menolak demi mencegah judul topik kembar.
        def add_agent(st):
            st["agents"]["w1:p10b"] = {
                "pane_id": "w1:p10b", "tab_id": "w1:t10", "workspace_id": "w1",
                "name": "agensekunder", "agent": "opencode", "terminal_id": "term-X",
            }
        self._locked_write_tui(add_agent)
        self.set_config({"forbid_tab_ids": ["w1:t12"]})
        self.set_mappings([
            {"id": "multi", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
            {"id": "forbidden", "source": {"terminal": "t44"}, "target": {"tab_id": "w1:t12"}},
            {"id": "claim1", "source": {"terminal": "t3z"}, "target": {"tab_id": "w2:t20"}},
            {"id": "claim2", "source": {"terminal": "t40"}, "target": {"tab_id": "w2:t20"}},
        ])
        r = self.ok_json("--once")
        by_id = {i["binding_id"]: i for i in r["items"]}
        self.assertEqual(by_id["multi"]["status"], "skipped")
        self.assertIn("memiliki2agen", by_id["multi"]["reason"].replace(" ", ""))
        self.assertEqual(by_id["forbidden"]["status"], "skipped")
        self.assertEqual(by_id["claim1"]["status"], "ok")
        self.assertEqual(by_id["claim2"]["status"], "skipped")
        self.assertIn("sudah diklaim", by_id["claim2"]["reason"])
        # Idempoten pada run kedua walau ada klaim konflik.
        r2 = self.ok_json("--once")
        self.assertEqual(r2["changes"], 0)

    def test_13_workspace_label_managed_only_and_conflict(self):
        # w2 hanya punya 1 agen live (w2:p20) yang menjadi target binding kita -> label ws boleh disinkronkan ke "Github".
        # w1 punya agen non-target -> label ws w1 ("~") tidak disentuh dalam mode managed_only.
        self.set_config({"workspace_label_mode": "managed_only", "default_workspace_label": "auto"})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
            {"id": "w2b", "source": {"terminal": "t42"}, "target": {"tab_id": "w2:t20"}},
        ])
        r = self.ok_json("--once")
        s = self.read_tui()
        self.assertEqual(s["workspaces"]["w1"]["label"], "~")
        self.assertEqual(s["workspaces"]["w2"]["label"], "Github")
        self.assertTrue(any("managed_only" in w for w in r["warnings"]))

        by_id = {i["binding_id"]: i for i in r["items"] if "binding_id" in i}
        self.assertEqual(by_id["w2b"]["predicted_topic_title"], "Github · tui-theme")

        # Konflik label workspace dalam workspace yang sama -> tidak saling rebut.
        self.set_mappings([
            {"id": "k1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w2:t20"}, "workspace_label": "Alpha"},
            {"id": "k2", "source": {"terminal": "t42"}, "target": {"tab_id": "w2:t20"}, "workspace_label": "Beta"},
        ])
        # binding kedua ke tab sama akan konflik klaim tab; uji dengan pane/tab berbeda di ws yang sama:
        def add_t21(st):
            st["tabs"]["w2:t21"] = {"tab_id": "w2:t21", "workspace_id": "w2", "label": "21"}
            st["agents"]["w2:p21"] = {"pane_id": "w2:p21", "tab_id": "w2:t21", "workspace_id": "w2",
                                      "name": "agenTiga", "agent": "opencode", "terminal_id": "term-D"}
        self._locked_write_tui(add_t21)
        self.set_mappings([
            {"id": "k1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w2:t20"}, "workspace_label": "Alpha"},
            {"id": "k2", "source": {"terminal": "t42"}, "target": {"tab_id": "w2:t21"}, "workspace_label": "Beta"},
        ])
        before_ws = self.read_tui()["workspaces"]["w2"]["label"]
        rc = self.ok_json("--once")
        self.assertEqual(self.read_tui()["workspaces"]["w2"]["label"], before_ws)
        self.assertTrue(any("Konflik workspace_label" in w for w in rc["warnings"]))

    def test_14_partial_failure_keeps_snapshot_and_reports_failed(self):
        self.set_config({"default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "badop", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}, "alias_override": "FAILME"},
            {"id": "goodop", "source": {"terminal": "t44"}, "target": {"tab_id": "w1:t11"}},
        ])
        p = self.run_cli("--once", "--json")
        self.assertEqual(p.returncode, 1, p.stdout)
        out = json.loads(p.stdout)
        self.assertEqual(out["failed_count"], 1)
        self.assertEqual(out["applied_count"], 1)
        s = self.read_tui()
        self.assertEqual(s["tabs"]["w1:t10"]["label"], "10")
        self.assertEqual(s["agents"]["w1:p10"]["name"], "agen-lama", "agent --clear milik binding yang gagal tidak boleh ikut jalan")
        self.assertEqual(s["tabs"]["w1:t11"]["label"], "mas_wawan-2")

    # ------------------------------------------------------------------
    # 4. Lockfile, Watcher daemon (start/status/stop/flock), bind/unbind
    # ------------------------------------------------------------------

    def test_15_apply_lockfile_blocks_concurrent_once(self):
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t10"}},
        ])
        self.state_dir.mkdir(parents=True, exist_ok=True)
        lock_f = open(self.state_dir / "apply.lock", "w")
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            p = self.run_cli("--once", "--json")
            self.assertEqual(p.returncode, 2)
            self.assertIn("lock", p.stdout.lower())
            self.assertEqual(self.read_tui()["tabs"]["w1:t10"]["label"], "10")
            self.assertEqual(self.read_tui()["mutations"], [])
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            lock_f.close()

    def test_16_watcher_start_status_singleton_sync_stop(self):
        self.set_config({"default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t11"}},
        ])
        # status awal: tidak berjalan, dan tidak membuat state_dir / pidfile
        st0 = self.ok_json("status")
        self.assertFalse(st0["running"])
        self.assertFalse((self.state_dir / "watcher.pid").exists())

        s1 = self.ok_json("start", "--interval", "2")
        self.assertTrue(s1.get("running"), s1)
        self.assertTrue(s1.get("started") or s1.get("already_running"))
        pid1 = s1["pid"]
        try:
            s2 = self.ok_json("start", "--interval", "2")
            self.assertTrue(s2["already_running"])
            self.assertEqual(s2["pid"], pid1)

            # Status pelacak read-only tidak merusak lock maupun pidfile.
            st = self.ok_json("status")
            self.assertTrue(st["running"])
            self.assertEqual(st["pid"], pid1)

            # Proses watch liar kedua langsung keluar karena flock singleton.
            direct = subprocess.run(
                [sys.executable, str(SCRIPT), "watch",
                 "--state-dir", str(self.state_dir),
                 "--config", str(self.cfg_path), "--mappings", str(self.map_path),
                 "--herdr-bin", self.herdr_bin, "--hc-bin", self.hc_bin, "--herdr-app-bin", self.app_bin],
                capture_output=True, text=True, env=self.env, timeout=10,
            )
            self.assertEqual(direct.returncode, 0)
            st_after_dup = self.ok_json("status")
            self.assertEqual(st_after_dup["pid"], pid1)

            # Tunggu siklus pertama (interval <=2s + toleransi): label tab berubah jadi wawan.
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if self.read_tui()["tabs"]["w1:t11"]["label"] == "wawan":
                    break
                time.sleep(0.2)
            self.assertEqual(self.read_tui()["tabs"]["w1:t11"]["label"], "wawan")

            # Ubah harness.alias di herdr-app -> watcher ikut menyinkronkan perubahan berikutnya.
            hc = json.loads((self.fake_home / "hc_state.json").read_text())
            hc["terminals"]["t3x"]["labels"]["harness.alias"] = "wawan_baru"
            (self.fake_home / "hc_state.json").write_text(json.dumps(hc))

            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if self.read_tui()["tabs"]["w1:t11"]["label"] == "wawan_baru":
                    break
                time.sleep(0.2)
            self.assertEqual(self.read_tui()["tabs"]["w1:t11"]["label"], "wawan_baru")
        finally:
            stp = self.ok_json("stop")
        self.assertTrue(stp["stopped"], stp)
        st_end = self.ok_json("status")
        self.assertFalse(st_end["running"])
        self.assertFalse((self.state_dir / "watcher.pid").exists())
        # Stop lagi tetap sukses / idempoten.
        stp2 = self.run_cli("stop")
        self.assertEqual(stp2.returncode, 0)

    def test_17_rollback_stops_running_watcher_so_it_does_not_reapply(self):
        self.set_config({"default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t11"}},
        ])
        self.ok_json("--once")
        self.assertEqual(self.read_tui()["tabs"]["w1:t11"]["label"], "wawan")
        s1 = self.ok_json("start", "--interval", "2")
        self.assertTrue(s1.get("running"))
        rb = self.ok_json("--rollback")
        self.assertEqual(rb["failed_count"], 0)
        self.assertEqual(self.read_tui()["tabs"]["w1:t11"]["label"], "11")
        time.sleep(2.5)
        # Setelah rollback, label tetap "11" (watcher sudah berhenti).
        self.assertEqual(self.read_tui()["tabs"]["w1:t11"]["label"], "11")
        self.assertFalse(self.ok_json("status")["running"])

    def test_18_bind_unbind_cli_and_validation(self):
        # Target pane non-agen ditolak saat `bind`.
        p_bad = self.run_cli("bind", "--terminal", "t3x", "--pane", "w1:p1")
        self.assertEqual(p_bad.returncode, 2)
        p_nonhc = self.run_cli("bind", "--terminal", "t9z", "--tab", "w1:t1")
        self.assertEqual(p_nonhc.returncode, 2)
        self.assertEqual(json.loads(self.map_path.read_text())["bindings"], [])

        b1 = self.ok_json("bind", "--terminal", "t3x", "--tab", "w1:t10")
        self.assertEqual(b1["binding"]["target"]["tab_id"], "w1:t10")
        self.assertEqual(b1["binding"]["source"]["terminal"], "t3x")
        m = json.loads(self.map_path.read_text())
        self.assertEqual(len(m["bindings"]), 1)

        # `bind` ulang untuk terminal yang sama memperbarui, bukan menumpuk duplikat.
        b2 = self.ok_json("bind", "--terminal", "t3x", "--tab", "w1:t11", "--alias", "wawan2")
        m2 = json.loads(self.map_path.read_text())
        self.assertEqual(len(m2["bindings"]), 1)
        self.assertEqual(m2["bindings"][0]["target"]["tab_id"], "w1:t11")

        u = self.ok_json("unbind", "--id", b2["binding"]["id"])
        self.assertEqual(u["removed"], 1)
        self.assertEqual(json.loads(self.map_path.read_text())["bindings"], [])

    # ------------------------------------------------------------------
    # 5. Privasi / secret masking & action plugin Telegram resmi
    # ------------------------------------------------------------------

    def test_19_telegram_status_masks_token_and_chat_id(self):
        secret_token = "123456789:ABCDEFGHIJ" + "KLMNOPQRSTUVWXYZabcdefghi"
        secret_chat = "-1001234567890"
        def mut(s):
            s["plugin_status_stdout"] = f"daemon version=0.18.1 token={secret_token} chat_id={secret_chat} agents=3"
        self._locked_write_tui(mut)
        p = self.run_cli("telegram-status", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(secret_token, p.stdout)
        self.assertNotIn(secret_chat, p.stdout)
        self.assertIn("<MASKED_TOKEN>", p.stdout)
        self.assertIn("<MASKED_CHAT_ID>", p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["daemon_running"])
        self.assertEqual(data["config_exists"], mod.plugin_config_exists())

    def test_20_never_calls_setup_or_send_test_and_optional_resync_safe(self):
        self.set_config({"default_workspace_label": "keep"})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t11"}},
        ])
        # Tanpa --plugin-resync: tidak ada satu pun action plugin dipanggil.
        self.ok_json("--once")
        self.assertEqual(self.read_tui()["plugin_actions"], [])

        # Dengan --plugin-resync tapi daemon belum jalan -> cek status saja, TIDAK panggil resync.
        self.set_config({"default_workspace_label": "keep", "clear_agent_name": False})
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t11"}, "alias_override": "wawan-baru"},
        ])
        r1 = self.ok_json("--once", "--plugin-resync")
        acts = self.read_tui()["plugin_actions"]
        self.assertIn(f"{mod.PLUGIN_ID}.status", acts)
        self.assertNotIn(f"{mod.PLUGIN_ID}.resync", acts)
        self.assertFalse(r1["plugin_resync"]["resync"])

        # Saat daemon running & ada perubahan -> resync dipanggil (aman, editForumTopic saja).
        # Saat run kedua 0 perubahan -> resync TIDAK dipanggil lagi.
        def set_running(s):
            s["plugin_status_stdout"] = "daemon version=0.18.1 pid=99 uptime=1m agents=1 sync=on telegram=ready"
        self._locked_write_tui(set_running)
        self.set_mappings([
            {"id": "c1", "source": {"terminal": "t3x"}, "target": {"tab_id": "w1:t11"}, "alias_override": "wawan-baru-2"},
        ])
        self.ok_json("--once", "--plugin-resync")
        acts2 = self.read_tui()["plugin_actions"]
        self.assertEqual(acts2.count(f"{mod.PLUGIN_ID}.resync"), 1)

        self.ok_json("--once", "--plugin-resync")
        acts3 = self.read_tui()["plugin_actions"]
        self.assertEqual(acts3.count(f"{mod.PLUGIN_ID}.resync"), 1, "resync tidak dipanggil bila 0 perubahan")

        # Pastikan tidak pernah ada action berbahaya yang dipanggil bridge.
        for forbidden in ("send-test", "setup", "restart", "stop", "start"):
            self.assertNotIn(f"{mod.PLUGIN_ID}.{forbidden}", acts3)


    def test_21_noop_once_writes_no_snapshot_and_no_labels(self):
        self.set_mappings([])
        before = self.read_tui()
        r = self.run_cli("--once", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["changes"], 0)
        self.assertIsNone(out["snapshot_path"])
        self.assertFalse((self.state_dir / "snapshots" / "latest.json").exists())
        self.assertEqual(self.read_tui(), before)
        self.assertEqual(self.read_tui()["mutations"], [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
