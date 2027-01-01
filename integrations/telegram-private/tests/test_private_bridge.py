#!/usr/bin/env python3
"""Pengujian herdr-tg-private tanpa token asli dan tanpa menyentuh agen produksi.

Menggunakan Mock Telegram Bot API HTTP di 127.0.0.1 dan executable `hc` palsu di
direktori sementara. Tidak ada pesan ke Telegram asli maupun ke agen herdr-app asli.
"""

from __future__ import annotations

import contextlib
import fcntl
import http.server
import io
import json
import os
import pty
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tty
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge  # noqa: E402

MOCK_BOT_ID = 424242
MOCK_TOKEN = "123456789:MockTestTokenABCDEFGH"
WRONG_TOKEN = "987654321:WrongMockTokenABCDEFGH"
BRIDGE_SCRIPT = Path(bridge.__file__).resolve()
PYTHON = sys.executable


def assert_secret_absent(tc: unittest.TestCase, secret: str, haystack: str | bytes, label: str = "") -> None:
    if isinstance(haystack, bytes):
        present = secret.encode("utf-8") in haystack
    else:
        present = secret in haystack
    tc.assertFalse(present, f"SECRET LEAK ({label}): nilai rahasia tidak ditampilkan di pesan assert demi keamanan.")


def safe_read_log(path: Path, token: str = MOCK_TOKEN, lines: int = 25) -> str:
    if not path.exists():
        return "(log tidak ada)"
    txt = path.read_text(encoding="utf-8", errors="replace").replace(token, "<TOKEN>")
    return "\n".join(txt.splitlines()[-lines:])


# ---------------------------------------------------------------------------
# Fake `hc` executable (mencatat aksi ke JSON ber-flock)
# ---------------------------------------------------------------------------

FAKE_HC_SOURCE = r'''#!/usr/bin/env python3
import fcntl, json, os, sys
from pathlib import Path

state_file = Path(os.environ["FAKE_HC_STATE"])
lock_file = state_file.with_suffix(".lock")

def load():
    if not state_file.exists():
        return {"terminals": [], "screens": {}, "actions": []}
    return json.loads(state_file.read_text())

def save(d):
    tmp = state_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    os.replace(tmp, state_file)

with open(lock_file, "a+") as lf:
    fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
    d = load()
    args = sys.argv[1:]
    if not args:
        print("{}")
        sys.exit(0)
    cmd = args[0]
    if cmd == "ls":
        terms = []
        for t in d.get("terminals", []):
            terms.append({
                "address": t.get("address"),
                "state": t.get("state", "live"),
                "status": t.get("status"),
                "name": t.get("name"),
            })
        print(json.dumps({"terminals": terms, "hidden_finished": []}))
        sys.exit(0)
    if cmd == "get":
        target = args[1]
        for t in d.get("terminals", []):
            if t.get("address") == target or t.get("name") == target:
                print(json.dumps(t, ensure_ascii=False))
                sys.exit(0)
        print("{}")
        sys.exit(1)
    if cmd == "read":
        addr = args[1]
        print(d.get("screens", {}).get(addr, ""))
        sys.exit(0)
    if cmd == "send":
        rest = args[1:]
        force = False
        pos = []
        i = 0
        while i < len(rest):
            a = rest[i]
            if a == "--force":
                force = True
                i += 1
            elif a == "--if":
                i += 2
            else:
                pos.append(a)
                i += 1
        addr, text = pos[0], pos[1]
        d.setdefault("actions", []).append({"op": "send", "addr": addr, "text": text, "force": force, "argv": args})
        save(d)
        print(json.dumps({"ok": True}))
        sys.exit(0)
    if cmd == "keys":
        addr = args[1]
        keys = args[2:]
        d.setdefault("actions", []).append({"op": "keys", "addr": addr, "keys": keys, "argv": args})
        save(d)
        print(json.dumps({"ok": True}))
        sys.exit(0)
    if cmd == "interrupt":
        addr = args[1]
        d.setdefault("actions", []).append({"op": "interrupt", "addr": addr, "argv": args})
        save(d)
        print(json.dumps({"ok": True}))
        sys.exit(0)
print("{}")
sys.exit(0)
'''


def make_harness_terminals() -> list[dict]:
    def term(addr, labels, status="idle", name=None):
        return {
            "address": addr,
            "state": "live",
            "status": {"app": "opencode", "state": status},
            "name": name,
            "labels": labels,
        }

    return [
        term("t3x", {"harness.role": "coordinator", "harness.alias": "wawan", "harness.task": "koordinasi"}, "idle"),
        term("t3z", {"harness.role": "worker", "harness.slot": "1", "harness.name": "riwayat-core", "harness.task": "W1 · inti riwayat"}, "idle"),
        term("t40", {"harness.role": "worker", "harness.slot": "2", "harness.name": "riwayat-audit", "harness.task": "W2 · audit riwayat"}, "working"),
        term("t42", {"harness.role": "worker", "harness.slot": "3", "harness.name": "tui-theme", "harness.task": "W3 · tema tui"}, "working"),
        term("t43", {"harness.role": "worker", "harness.slot": "4", "harness.name": "tg-alias-sync", "harness.task": "W4 · bridge"}, "idle"),
        # Non-harness: shell biasa & approver — TIDAK boleh muncul.
        term("t9v", {}, "idle"),
        term("t3r", {"herdr.tab": "abc"}, "idle"),
    ]


# ---------------------------------------------------------------------------
# Mock Telegram Bot API HTTP server di 127.0.0.1
# ---------------------------------------------------------------------------


class MockBotHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr):
        super().__init__(addr, MockBotHandler)
        self.lock = threading.RLock()
        self.state = {
            "next_mid": 5000,
            "next_update_id": 1,
            "bot_id": MOCK_BOT_ID,
            "bot_username": "MockWawanBot",
            "updates": [],
            "sent_messages": [],
            "edited_messages": [],
            "answered_callbacks": [],
            "requests": [],
            "getupdates_count": 0,
            "getme_count": 0,
            "updates_script": [],
            "hooks": [],
            "long_poll_sleep": 0.12,
            "simulate_not_modified": False,
        }

    @property
    def base_url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"


class MockBotHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - jangan cetak path URL yang berisi token!
        return

    def _send_json(self, status: int, obj: dict) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_POST(self):  # noqa: N802
        try:
            self._handle_post()
        except Exception:
            # Jangan pernah membiarkan traceback server mencetak self.path (mengandung token).
            self._send_json(500, {"ok": False, "error_code": 500, "description": "mock internal error"})

    def _handle_post(self) -> None:
        srv: MockBotHTTPServer = self.server  # type: ignore[assignment]
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            body = {}
        parts = self.path.strip("/").split("/")
        method = parts[-1] if parts else ""
        token_part = parts[0][3:] if parts and parts[0].startswith("bot") else ""

        with srv.lock:
            st = srv.state
            st["requests"].append({"method": method, "token_ok": token_part in (MOCK_TOKEN, WRONG_TOKEN)})

            if method == "getMe":
                st["getme_count"] += 1
                if token_part != MOCK_TOKEN:
                    self._send_json(401, {"ok": False, "error_code": 401, "description": "Unauthorized: invalid token"})
                    return
                self._send_json(200, {"ok": True, "result": {"id": st["bot_id"], "is_bot": True, "username": st["bot_username"]}})
                return

            if method == "getUpdates":
                st["getupdates_count"] += 1
                poll_no = st["getupdates_count"]
                # Jalankan hook penjadwalan update simulasi.
                for h in list(st["hooks"]):
                    if isinstance(h, dict):
                        if poll_no >= h["at_poll"] and not h.get("done"):
                            h["done"] = True
                            for u in h["updates"]:
                                u.setdefault("update_id", st["next_update_id"])
                                if u["update_id"] >= st["next_update_id"]:
                                    st["next_update_id"] = u["update_id"] + 1
                                st["updates"].append(u)
                        continue
                    h(poll_no, st)

                if st["updates_script"]:
                    scripted = st["updates_script"].pop(0)
                    self._send_json(scripted["http_status"], scripted["body"])
                    return

                offset = body.get("offset")
                lim = int(body.get("limit") or 100)
                # Konfirmasi offset ala Telegram: buang update yang sudah dikonfirmasi client.
                if offset is not None:
                    st["updates"] = [u for u in st["updates"] if int(u["update_id"]) >= int(offset)]

                ready = [u for u in st["updates"] if offset is None or int(u["update_id"]) >= int(offset)][:lim]
                if not ready:
                    wait_s = min(float(body.get("timeout") or 0), float(st["long_poll_sleep"]))
                    st_ref = st
                else:
                    wait_s = 0.0
                    st_ref = None
            else:
                wait_s = 0.0
                st_ref = None

        # Di luar lock saat menunggu long-poll agar pengirim update lain tidak terblokir.
        if method == "getUpdates" and wait_s > 0:
            time.sleep(wait_s)

        if method == "getUpdates":
            with srv.lock:
                st = srv.state
                offset = body.get("offset")
                if offset is not None:
                    st["updates"] = [u for u in st["updates"] if int(u["update_id"]) >= int(offset)]
                ready = [u for u in st["updates"] if offset is None or int(u["update_id"]) >= int(offset)][: int(body.get("limit") or 100)]
                self._send_json(200, {"ok": True, "result": ready})
                return

        with srv.lock:
            st = srv.state
            if method == "sendMessage":
                mid = st["next_mid"]
                st["next_mid"] += 1
                msg = {
                    "message_id": mid,
                    "date": int(time.time()),
                    "chat": {"id": body.get("chat_id"), "type": "private"},
                    "text": body.get("text", ""),
                }
                if body.get("reply_markup") is not None:
                    msg["reply_markup"] = body.get("reply_markup")
                rec = {
                    "message_id": mid,
                    "chat_id": body.get("chat_id"),
                    "text": body.get("text", ""),
                    "reply_markup": body.get("reply_markup"),
                    "reply_to_message_id": body.get("reply_to_message_id"),
                }
                st["sent_messages"].append(rec)
                self._send_json(200, {"ok": True, "result": msg})
                return

            if method == "editMessageText":
                rec = dict(body)
                st["edited_messages"].append(rec)
                if st["simulate_not_modified"]:
                    self._send_json(400, {"ok": False, "error_code": 400, "description": "Bad Request: message is not modified"})
                    return
                self._send_json(200, {"ok": True, "result": {"message_id": body.get("message_id"), "text": body.get("text"), "chat": {"id": body.get("chat_id"), "type": "private"}}})
                return

            if method == "answerCallbackQuery":
                st["answered_callbacks"].append(body.get("callback_query_id"))
                self._send_json(200, {"ok": True, "result": True})
                return

            self._send_json(404, {"ok": False, "error_code": 404, "description": f"mock method {method} tidak dikenal"})


# Helpers untuk menyusun update Telegram simulasi.

def msg_update(uid_msg, text, from_id=555001, chat_id=555001, chat_type="private", reply_to=None, first_name="Bos"):
    m = {
        "message_id": uid_msg,
        "from": {"id": from_id, "is_bot": False, "first_name": first_name},
        "chat": {"id": chat_id, "type": chat_type},
        "date": int(time.time()),
        "text": text,
    }
    if reply_to is not None:
        m["reply_to_message"] = {"message_id": reply_to}
    return {"message": m}


def cb_update(cq_id, data, from_id=555001, chat_id=555001, msg_id=10):
    return {
        "callback_query": {
            "id": cq_id,
            "from": {"id": from_id, "is_bot": False, "first_name": "Bos"},
            "message": {"message_id": msg_id, "chat": {"id": chat_id, "type": "private"}, "text": "menu"},
            "data": data,
        }
    }


def push_raw(srv: MockBotHTTPServer, upd: dict) -> int:
    with srv.lock:
        st = srv.state
        u = dict(upd)
        u["update_id"] = st["next_update_id"]
        st["next_update_id"] += 1
        st["updates"].append(u)
        return u["update_id"]


def push_many(srv: MockBotHTTPServer, upds: list[dict]) -> list[int]:
    return [push_raw(srv, u) for u in upds]


def wait_until(pred, timeout: float = 8.0, interval: float = 0.08) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(interval)
    return bool(pred())


# ---------------------------------------------------------------------------
# Base TestCase dengan temp dir & fake hc
# ---------------------------------------------------------------------------


class BridgeTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hctp-test-"))
        self.cfg_dir = self.tmp / "cfg"
        self.state_dir = self.tmp / "state"
        self.cfg_dir.mkdir(parents=True, mode=0o700)
        self.state_dir.mkdir(parents=True, mode=0o700)
        self.fake_hc_bin = self.tmp / "hc-fake"
        self.fake_hc_bin.write_text(FAKE_HC_SOURCE, encoding="utf-8")
        self.fake_hc_bin.chmod(0o755)
        self.fake_hc_state = self.tmp / "fake-hc.json"
        self.write_fake_hc_state(make_harness_terminals(), self.default_screens())
        self._old_env = dict(os.environ)
        os.environ.pop("HERDR_TG_PRIVATE_EXPECTED_BOT_ID", None)
        self._old_expected_bot_id = bridge.EXPECTED_BOT_ID
        bridge.EXPECTED_BOT_ID = 0
        os.environ["HERDR_TG_PRIVATE_HC_BIN"] = str(self.fake_hc_bin)
        os.environ["FAKE_HC_STATE"] = str(self.fake_hc_state)
        os.environ.pop("HERDR_TG_PRIVATE_SYSTEMCTL_BIN", None)

    def tearDown(self) -> None:
        bridge.EXPECTED_BOT_ID = self._old_expected_bot_id
        os.environ.clear()
        os.environ.update(self._old_env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def default_screens(self) -> dict[str, str]:
        return {
            "t3x": "OpenCode wawan\nKoordinator siap menerima instruksi.",
            "t3z": "OpenCode riwayat-core\nMenulis modul inti...",
            "t40": "OpenCode riwayat-audit\nSedang mengaudit...",
            "t42": "OpenCode tui-theme\nMenyiapkan tema...",
            "t43": "OpenCode tg-alias-sync\nMengerjakan bridge...",
        }

    def write_fake_hc_state(self, terminals: list[dict], screens: dict[str, str]) -> None:
        data = {"terminals": terminals, "screens": screens, "actions": []}
        self.fake_hc_state.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def read_fake_hc(self) -> dict:
        lf = open(str(self.fake_hc_state) + ".lock", "a+")
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_SH)
            return json.loads(self.fake_hc_state.read_text())
        finally:
            lf.close()

    def update_fake_hc(self, fn) -> None:
        with open(str(self.fake_hc_state) + ".lock", "a+") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            data = json.loads(self.fake_hc_state.read_text())
            fn(data)
            tmp = self.fake_hc_state.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.fake_hc_state)

    def set_agent_status(self, addr: str, status: str, screen: str | None = None) -> None:
        def mut(d):
            for t in d["terminals"]:
                if t["address"] == addr:
                    t["status"] = {"app": "opencode", "state": status}
            if screen is not None:
                d.setdefault("screens", {})[addr] = screen
        self.update_fake_hc(mut)

    def seed_config(self, token: str = MOCK_TOKEN) -> dict:
        cfg = {
            "version": 1,
            "bot_token": token,
            "bot_username": "MockWawanBot",
            "bot_id": MOCK_BOT_ID,
            "operator_user_id": 555001,
            "chat_id": 555001,
            "created_at": bridge.now_iso(),
        }
        bridge.atomic_write_json(bridge.config_path_for(self.cfg_dir), cfg, mode=0o600, dir_mode=0o700)
        return cfg

    def start_mock_server(self) -> MockBotHTTPServer:
        srv = MockBotHTTPServer(("127.0.0.1", 0))
        th = threading.Thread(target=srv.serve_forever, name="mock-bot-api", daemon=True)
        th.start()
        self._servers = getattr(self, "_servers", [])
        self._servers.append((srv, th))
        return srv

    def stop_mock_servers(self) -> None:
        for srv, th in getattr(self, "_servers", []):
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
            th.join(timeout=3.0)
        self._servers = []


class IsolatedEnvTestCase(BridgeTestBase):
    def tearDown(self) -> None:
        self.stop_mock_servers()
        super().tearDown()


# ---------------------------------------------------------------------------
# 1. Unit test logika murni & adapter HcAdapter pada fake hc
# ---------------------------------------------------------------------------


class PureLogicTests(BridgeTestBase):
    def test_alias_mapping_fallback_and_dedup(self) -> None:
        labels_c = {"harness.role": "coordinator", "harness.alias": "wawan"}
        self.assertEqual(bridge.base_alias_for(labels_c, "t3x", "coordinator"), "wawan")
        self.assertEqual(
            bridge.base_alias_for({"harness.role": "coordinator", "harness.alias": "mas_wawan-2"}, "t44", "coordinator"),
            "mas_wawan-2",
        )
        self.assertEqual(bridge.base_alias_for({"harness.role": "coordinator"}, "t99", "coordinator"), "koordinator")

        # Worker custom name vs fallback W<slot> vs penolakan banner tugas.
        lb_worker = {"harness.role": "worker", "harness.slot": "2", "harness.name": "riwayat-audit", "harness.task": "W2 · tugas panjang"}
        self.assertEqual(bridge.base_alias_for(lb_worker, "t40", "worker"), "riwayat-audit")
        self.assertEqual(bridge.base_alias_for({"harness.role": "worker", "harness.slot": "2", "harness.name": ""}, "t40", "worker"), "W2")
        self.assertEqual(bridge.base_alias_for({"harness.role": "worker", "harness.slot": "1", "harness.name": "W1 · tugas sangat panjang sekali"}, "t3z", "worker"), "W1")
        self.assertEqual(bridge.base_alias_for({"harness.role": "worker", "harness.slot": "3", "harness.task": "tugas"}, "t42", "worker"), "W3")

        # Dedup deterministik & stabil terhadap urutan awal berbeda.
        items_a = [
            {"addr": "t40", "role": "worker", "base_alias": "wawan", "status": "idle"},
            {"addr": "t3x", "role": "coordinator", "base_alias": "wawan", "status": "idle"},
            {"addr": "t3z", "role": "worker", "base_alias": "Wawan", "status": "idle"},
        ]
        out1 = bridge.assign_aliases([dict(x) for x in items_a])
        out2 = bridge.assign_aliases([dict(x) for x in reversed(items_a)])
        m1 = {x["addr"]: x["alias"] for x in out1}
        m2 = {x["addr"]: x["alias"] for x in out2}
        self.assertEqual(m1, m2)
        self.assertEqual(m1["t3x"], "wawan")   # koordinator lebih dulu karena sort stabil by role+addr
        self.assertEqual(len({v.casefold() for v in m1.values()}), 3)
        self.assertTrue(any(v.endswith("-2") for v in m1.values()))

    def test_mask_secrets_covers_all_patterns(self) -> None:
        raw = "\n".join([
            "bot=" + "123456789" + ":" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567",
            "key=" + "sk-" + "abcdefghijklmnop1234567890",
            "gh=" + "ghp" + "_" + "1234567890abcdefghijABCDEFGHIJ",
            "gh2=" + "github" + "_pat_" + "11ABCDEFGHIJKLMNOPQRSTUV_abcdefghijkl",
            "aws=" + "AKIA" + "1234567890ABCDEF",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature",
            "API_KEY=superrahasia TOKEN='tokensecretvalue' PASSWORD=\"pass dengan spasi\" SECRET=abc123",
            '{"api_key": "jsonsecret123", "password": "pwjson"}',
            "-----BEGIN RSA " + "PRIV" + "ATE KEY-----\nMIIEpAIBAAKCAQEA1234567890\n-----END RSA " + "PRIV" + "ATE KEY-----",
            "-----BEGIN OPENSSH " + "PRIV" + "ATE KEY-----\nTANPA PENUTUP BARIS BAWAHNYA_JUGA_RAHASIA",
        ])
        masked = bridge.mask_secrets(raw)
        for secret in (
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567",
            "sk-" + "abcdefghijklmnop1234567890",
            "ghp" + "_" + "1234567890abcdefghijABCDEFGHIJ",
            "github" + "_pat_" + "11ABCDEFGHIJKLMNOPQRSTUV_abcdefghijkl",
            "AKIA" + "1234567890ABCDEF",
            "eyJhbGciOiJIUzI1NiJ9",
            "superrahasia",
            "tokensecretvalue",
            "pass dengan spasi",
            "abc123",
            "jsonsecret123",
            "pwjson",
            "MIIEpAIBAAKCAQEA1234567890",
            "TANPA PENUTUP BARIS BAWAHNYA_JUGA_RAHASIA",
        ):
            assert_secret_absent(self, secret, masked, "mask_secrets")
        self.assertIn("API_KEY=***", masked)
        self.assertIn("TOKEN=***", masked)

    def test_clean_screen_ansi_box_and_limits(self) -> None:
        lines = [
            "\x1b[32m│ \x1b[0mStatus bekerja normal",
            "─" * 40,
            "╔═══╗",
            "  ",
            "\x1b]0;judul tersembunyi\x07Halo\u202e pengguna",
            "TOKEN=rahasia123 dan sk-test" + "1234567890abcdef",
        ] + [f"baris isi ke-{i}" for i in range(60)]
        cleaned = bridge.clean_screen("\n".join(lines), max_lines=25, max_chars=400)
        assert_secret_absent(self, "rahasia123", cleaned)
        assert_secret_absent(self, "sk-test" + "1234567890abcdef", cleaned)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\u202e", cleaned)
        self.assertLessEqual(len(cleaned.splitlines()), 25)
        self.assertLessEqual(bridge.utf16_len(cleaned), 400)
        self.assertIn("baris isi ke-59", cleaned)

    def test_chunk_text_limit_and_integrity(self) -> None:
        text = ("Paragraf pertama dengan isi.\n\n" + "🔥 baris emoji dan huruf biasa abcdefg " * 40 + "\n") * 9
        chunks = bridge.chunk_text(text, 3800)
        self.assertGreater(len(chunks), 2)
        for c in chunks:
            self.assertLessEqual(len(c), 3800)
            self.assertLessEqual(bridge.utf16_len(c), 3800)
        joined = "".join(chunks).replace(" ", "").replace("\n", "")
        self.assertEqual(joined, text.replace(" ", "").replace("\n", ""))

    def test_keyboards_labels_and_callback_bytes(self) -> None:
        agents = [
            {"addr": "t3x", "alias": "wawan", "status": "idle"},
            {"addr": "t3z", "alias": "riwayat-core", "status": "working"},
            {"addr": "t40", "alias": "riwayat-audit", "status": "blocked"},
            {"addr": "t42", "alias": "tui-theme", "status": "unknown"},
        ]
        kb = bridge.build_agents_keyboard(agents)
        self.assertTrue(all(len(row) <= 2 for row in kb["inline_keyboard"]))
        texts = [b["text"] for row in kb["inline_keyboard"] for b in row]
        self.assertIn("🟢 wawan", texts)
        self.assertIn("⏳ riwayat-core", texts)
        self.assertIn("🔴 riwayat-audit", texts)
        self.assertIn("⚪ tui-theme", texts)
        for k in (kb, bridge.target_actions_keyboard("t1234567890abcdef")):
            for row in k["inline_keyboard"]:
                for b in row:
                    self.assertLessEqual(len(b["callback_data"].encode("utf-8")), 64)

    def test_hc_adapter_real_argv_safety(self) -> None:
        ad = bridge.HcAdapter(hc_bin=str(self.fake_hc_bin))
        agents = ad.list_agents()
        by_addr = {a["addr"]: a for a in agents}
        self.assertEqual(set(by_addr), {"t3x", "t3z", "t40", "t42", "t43"}, "Agen non-harness tidak boleh ikut")
        self.assertEqual(by_addr["t3x"]["alias"], "wawan")
        self.assertEqual(by_addr["t3z"]["alias"], "riwayat-core")
        self.assertEqual(by_addr["t3x"]["status"], "idle")  # diambil dari dict status.state

        ok, _ = ad.send_text("t3x", "halo bos")
        self.assertTrue(ok)
        ok2, _ = ad.send_text("t3x", "iya lanjut", force=True)
        self.assertTrue(ok2)
        ok3, _ = ad.send_keys("t3x", ["enter", "ctrl+c"])
        self.assertTrue(ok3)
        bad_ok, bad_msg = ad.send_keys("t3x", ["--force", "x"])
        self.assertFalse(bad_ok)
        self.assertIn("tidak valid", bad_msg.lower() + " ")
        ok4, _ = ad.interrupt("t3z")
        self.assertTrue(ok4)

        hc = self.read_fake_hc()
        sends = [a for a in hc["actions"] if a["op"] == "send"]
        self.assertEqual(len(sends), 2)
        self.assertFalse(sends[0]["force"])
        self.assertNotIn("--force", sends[0]["argv"])
        self.assertEqual(sends[0]["addr"], "t3x")
        self.assertTrue(sends[1]["force"])
        self.assertIn("--force", sends[1]["argv"])
        keys_ops = [a for a in hc["actions"] if a["op"] == "keys"]
        self.assertEqual(len(keys_ops), 1, "keys injection berbahaya tidak boleh menjalankan hc keys")
        self.assertEqual(keys_ops[0]["keys"], ["enter", "ctrl+c"])
        ints = [a for a in hc["actions"] if a["op"] == "interrupt"]
        self.assertEqual(len(ints), 1)
        self.assertEqual(ints[0]["addr"], "t3z")

    def test_edit_message_not_modified_is_benign(self) -> None:
        srv = self.start_mock_server()
        with srv.lock:
            srv.state["simulate_not_modified"] = True
        api = bridge.TelegramApi(MOCK_TOKEN, api_base=srv.base_url)
        res = api.edit_message_text(555001, 999, "teks sama", reply_markup=None)
        self.assertIsNone(res)
        self.assertEqual(len(srv.state["edited_messages"]), 1)


# ---------------------------------------------------------------------------
# 2. Unit test PrivateBridge langsung dengan FakeApi & FakeAdapter (tanpa HTTP)
# ---------------------------------------------------------------------------


class FakeApiInProc:
    def __init__(self):
        self.sleep_fn = time.sleep
        self.sent: list[dict] = []
        self.edits: list[dict] = []
        self.answers: list[str] = []
        self._mid = 9000

    def send_message(self, chat_id, text, reply_markup=None, reply_to_message_id=None):
        self._mid += 1
        m = {"message_id": self._mid, "chat_id": chat_id, "text": text, "reply_markup": reply_markup, "reply_to_message_id": reply_to_message_id}
        self.sent.append(m)
        return [dict(m)]

    def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})
        return {"message_id": message_id, "chat_id": chat_id, "text": text}

    def answer_callback_query(self, cq_id, text=None):
        self.answers.append(cq_id)


class FakeAdapterInProc:
    def __init__(self):
        self.agents = {
            "t3x": {"addr": "t3x", "role": "coordinator", "alias": "wawan", "status": "idle", "task": "koordinasi", "labels": {"harness.alias": "wawan", "harness.role": "coordinator"}},
            "t3z": {"addr": "t3z", "role": "worker", "alias": "riwayat-core", "status": "working", "task": "inti", "labels": {"harness.name": "riwayat-core", "harness.slot": "1", "harness.role": "worker"}},
            "t40": {"addr": "t40", "role": "worker", "alias": "riwayat-audit", "status": "idle", "task": "audit", "labels": {"harness.name": "riwayat-audit", "harness.slot": "2", "harness.role": "worker"}},
        }
        self.screens = {"t3x": "layar wawan", "t3z": "layar riwayat", "t40": "layar audit"}
        self.sent: list[tuple] = []
        self.keys: list[tuple] = []
        self.interrupts: list[str] = []

    def list_agents(self):
        return [dict(a) for a in self.agents.values()]

    def read_screen(self, addr, lines=40):
        return self.screens.get(addr, "")

    def send_text(self, addr, text, force=False):
        self.sent.append((addr, text, force))
        return True, "ok"

    def send_keys(self, addr, keys):
        ks = list(keys)
        self.keys.append((addr, ks))
        return True, "ok"

    def interrupt(self, addr):
        self.interrupts.append(addr)
        return True, "ok"


class EngineUnitTests(BridgeTestBase):
    def make_bridge(self) -> tuple[bridge.PrivateBridge, FakeApiInProc, FakeAdapterInProc]:
        cfg = self.seed_config()
        api = FakeApiInProc()
        ad = FakeAdapterInProc()
        br = bridge.PrivateBridge(cfg, api, ad, self.state_dir, logger=lambda _m: None, status_interval=0.01)
        br.bootstrap()
        return br, api, ad

    def test_stranger_group_and_other_chat_ignored(self) -> None:
        br, api, ad = self.make_bridge()
        br.handle_update(msg_update(1, "halo bos", from_id=777, chat_id=777, chat_type="private"))
        br.handle_update(msg_update(2, "dari grup", from_id=555001, chat_id=-100123, chat_type="supergroup"))
        br.handle_update(msg_update(3, "chat id salah", from_id=555001, chat_id=999999, chat_type="private"))
        br.handle_update(cb_update("cb-asing", "pick:t3x", from_id=777, chat_id=777))
        br.handle_update(cb_update("cb-grup", "pick:t3x", from_id=555001, chat_id=-100123))
        self.assertEqual(api.sent, [])
        self.assertEqual(api.edits, [])
        self.assertEqual(api.answers, [], "Callback orang asing/grup tidak boleh dijawab")
        self.assertEqual(ad.sent, [])
        self.assertEqual(br.ignored_updates, 5)
        self.assertIsNone(br.active_target)

    def test_reply_routing_priority_vs_active_target(self) -> None:
        br, api, ad = self.make_bridge()
        # Belum ada target -> jangan menebak.
        br.handle_update(msg_update(1, "pesan tanpa target"))
        self.assertEqual(ad.sent, [])
        self.assertTrue(any("Belum ada target" in m["text"] for m in api.sent))

        # Pilih wawan via callback tombol.
        br.handle_update(cb_update("cb1", "pick:t3x"))
        self.assertEqual(br.active_target, "t3x")
        self.assertIn("cb1", api.answers)
        self.assertTrue(any("Target aktif: wawan" in e["text"] for e in api.edits))
        self.assertTrue(any("✏️ Baca layar" in b["text"] for e in api.edits for r in e.get("reply_markup", {}).get("inline_keyboard", []) for b in r))

        # Kirim teks biasa -> ke t3x tanpa --force.
        br.handle_update(msg_update(2, "halo bos"))
        self.assertEqual(ad.sent[-1], ("t3x", "halo bos", False))

        # Buat push selesai dari riwayat-core -> simpan message_id lalu reply.
        ad.agents["t3z"]["status"] = "idle"
        br.check_agent_statuses()
        push_msgs = [m for m in api.sent if "riwayat-core selesai bekerja" in m["text"]]
        self.assertEqual(len(push_msgs), 1)
        push_mid = push_msgs[0]["message_id"]
        self.assertEqual(br.state["messages"][str(push_mid)], "t3z")

        br.handle_update(msg_update(3, "lanjutkan", reply_to=push_mid))
        self.assertEqual(ad.sent[-1], ("t3z", "lanjutkan", False), "Reply routing harus mengalahkan active_target (t3x)")
        self.assertEqual(br.active_target, "t3x", "Reply routing tidak mengubah target aktif")

        # Callback pick juga memperbarui state.json di disk.
        saved = bridge.load_state(self.state_dir)
        self.assertEqual(saved["active_target"], "t3x")

    def test_blocked_guard_and_explicit_key_force(self) -> None:
        br, api, ad = self.make_bridge()
        ad.agents["t40"]["status"] = "blocked"
        br.handle_update(msg_update(1, "/use riwayat-audit"))
        self.assertEqual(br.active_target, "t40")
        ad.sent.clear()
        br.handle_update(msg_update(2, "teks biasa ke agen blocked"))
        self.assertEqual(ad.sent, [], "Teks biasa tidak boleh dikirim ke agen blocked")
        self.assertTrue(any("menunggu konfirmasi (blocked)" in m["text"] and "/key" in m["text"] and "/force" in m["text"] for m in api.sent))

        br.handle_update(msg_update(3, "/key riwayat-audit enter down"))
        self.assertEqual(ad.keys[-1], ("t40", ["enter", "down"]))

        br.handle_update(msg_update(4, "/force riwayat-audit y"))
        self.assertEqual(ad.sent[-1], ("t40", "y", True))

        # /send tidak mengubah target aktif (masih t40).
        br.handle_update(msg_update(5, "/send wawan pesan khusus"))
        self.assertEqual(ad.sent[-1], ("t3x", "pesan khusus", False))
        self.assertEqual(br.active_target, "t40")

        # /use case-insensitive & alamat t....
        br.handle_update(msg_update(6, "/use WAWAN"))
        self.assertEqual(br.active_target, "t3x")
        br.handle_update(msg_update(7, "/use t40"))
        self.assertEqual(br.active_target, "t40")

        # /stop via interrupt
        br.handle_update(msg_update(8, "/stop wawan"))
        self.assertEqual(ad.interrupts[-1], "t3x")

    def test_push_transitions_silent_bootstrap_and_no_duplicates(self) -> None:
        br, api, ad = self.make_bridge()
        # Bootstrap sudah dilakukan di make_bridge -> tidak ada push awal.
        br.check_agent_statuses()
        self.assertEqual(api.sent, [], "Startup tidak boleh mengirim notifikasi status awal")

        # t3z working -> idle dengan rahasia di layar.
        ad.screens["t3z"] = "Hasil akhir sukses\nTOKEN=rahasia123\nsk-test" + "1234567890abcdef"
        ad.agents["t3z"]["status"] = "idle"
        br.check_agent_statuses()
        done_msgs = [m for m in api.sent if "✅ riwayat-core selesai bekerja" in m["text"]]
        self.assertEqual(len(done_msgs), 1)
        assert_secret_absent(self, "rahasia123", done_msgs[0]["text"])
        assert_secret_absent(self, "sk-test" + "1234567890abcdef", done_msgs[0]["text"])
        excerpt = done_msgs[0]["text"].split("\n\n")[1]
        self.assertLessEqual(len(excerpt), 600)

        # Status tetap -> tidak ada push ulang.
        br.check_agent_statuses()
        self.assertEqual(len([m for m in api.sent if "selesai bekerja" in m["text"]]), 1)

        # t40 idle -> blocked (menjadi blocked) dengan excerpt <= 400.
        ad.screens["t40"] = "Dialog izin:\n" + ("Rincian detail yang cukup panjang sekali " * 30) + "\nAllow? [y/n]"
        ad.agents["t40"]["status"] = "blocked"
        br.check_agent_statuses()
        blocked_msgs = [m for m in api.sent if "🔴 riwayat-audit menunggu jawaban (blocked)" in m["text"]]
        self.assertEqual(len(blocked_msgs), 1)
        excerpt_b = blocked_msgs[0]["text"].split("\n\n")[1]
        self.assertLessEqual(len(excerpt_b), 400)
        self.assertEqual(br.state["messages"][str(blocked_msgs[0]["message_id"])], "t40")


# ---------------------------------------------------------------------------
# 3. HTTP backoff/429/409 & wizard interaktif (in-process + PTY subprocess)
# ---------------------------------------------------------------------------


class HttpAndWizardTests(IsolatedEnvTestCase):
    def test_401_never_leaks_token_and_409_429_backoff(self) -> None:
        srv = self.start_mock_server()
        # 1) Token salah -> 401, pesan exception tidak mengandung token.
        api_bad = bridge.TelegramApi(WRONG_TOKEN, api_base=srv.base_url)
        try:
            api_bad.get_me()
            self.fail("getMe dengan token salah harusnya gagal")
        except bridge.TelegramApiError as exc:
            assert_secret_absent(self, WRONG_TOKEN, str(exc), "401 description")
            assert_secret_absent(self, WRONG_TOKEN, repr(exc), "401 repr")

        # 2) 409 dua kali lalu sukses -> backoff 5.0 detik (sleep di-mock).
        api = bridge.TelegramApi(MOCK_TOKEN, api_base=srv.base_url)
        sleeps: list[float] = []
        logs: list[str] = []
        with srv.lock:
            srv.state["updates_script"] = [
                {"http_status": 409, "body": {"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates"}},
                {"http_status": 409, "body": {"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates"}},
                {"http_status": 429, "body": {"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 2.5}}},
            ]
        net = {"net_backoff": 1.0}
        self.assertIsNone(bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, logger=logs.append, net_state=net))
        self.assertIsNone(bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, logger=logs.append, net_state=net))
        self.assertIsNone(bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, logger=logs.append, net_state=net))
        res4 = bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, logger=logs.append, net_state=net)
        self.assertEqual(res4, [])
        self.assertEqual(sleeps, [5.0, 5.0, 2.5])
        joined_logs = "\n".join(logs)
        assert_secret_absent(self, MOCK_TOKEN, joined_logs)

        # 3) 401 pada getUpdates memicu FatalBridgeError (daemon berhenti, bukan loop error).
        with srv.lock:
            srv.state["updates_script"] = [{"http_status": 401, "body": {"ok": False, "error_code": 401, "description": f"Unauthorized {MOCK_TOKEN}"}}]
        # Server mengembalikan description dari mock; pastikan bridge membuang token dari string error.
        try:
            bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, logger=logs.append, net_state=net)
            self.fail("401 getUpdates harus FatalBridgeError")
        except bridge.FatalBridgeError as exc:
            assert_secret_absent(self, MOCK_TOKEN, str(exc))

    def test_network_backoff_exponential_with_closed_port(self) -> None:
        # Cari port yang sedang tertutup.
        import socket as pysock
        with pysock.socket() as s:
            s.bind(("127.0.0.1", 0))
            dead_port = s.getsockname()[1]
        api = bridge.TelegramApi(MOCK_TOKEN, api_base=f"http://127.0.0.1:{dead_port}")
        sleeps: list[float] = []
        net = {"net_backoff": 1.0}
        for _ in range(4):
            self.assertIsNone(bridge.poll_updates_safe(api, 0, 1, sleep_fn=sleeps.append, net_state=net))
        self.assertEqual(sleeps, [1.0, 2.0, 4.0, 8.0])

    def test_wizard_e2e_full_success_permissions_and_single_welcome(self) -> None:
        srv = self.start_mock_server()
        # Grup decoy sudah menunggu di queue SEBELUM wizard mulai -> harus terkuras/diabaikan.
        push_raw(srv, msg_update(1, "/start dari grup", from_id=777, chat_id=-100999, chat_type="supergroup"))
        push_raw(srv, msg_update(2, "/start dari grup operator juga", from_id=555001, chat_id=-100888, chat_type="supergroup"))

        # Setelah polling berjalan (setelah drain awal), kirim pesan grup lagi lalu /start private dari user 555001.
        with srv.lock:
            srv.state["hooks"].append({
                "at_poll": 3,
                "updates": [
                    msg_update(3, "/start grup telat", from_id=777, chat_id=-100777, chat_type="supergroup"),
                    msg_update(4, "/start", from_id=555001, chat_id=555001, chat_type="private"),
                ],
            })

        secrets_in: list[str] = [WRONG_TOKEN, MOCK_TOKEN]  # percobaan pertama salah token -> retry
        lines_in: list[str] = [""]  # Enter = ya pada konfirmasi ID sesuai

        starter_checks: dict = {}

        def fake_starter() -> bool:
            starter_checks["lock_held_during_starter"] = bridge.lock_is_held(self.state_dir / bridge.LOCK_FILENAME)
            starter_checks["polls_at_starter"] = srv.state["getupdates_count"]
            return True

        buf_out = io.StringIO()
        with contextlib.redirect_stdout(buf_out):
            rc = bridge.run_setup(
                ask_secret=lambda _p: secrets_in.pop(0),
                ask_line=lambda _p: lines_in.pop(0),
                cfg_dir=self.cfg_dir,
                state_dir=self.state_dir,
                api_base=srv.base_url,
                start_service_cb=fake_starter,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc, 0, f"Wizard harusnya sukses; output ter-mask: {buf_out.getvalue().replace(MOCK_TOKEN,'<TOKEN>').replace(WRONG_TOKEN,'<WRONG>')}")
        time.sleep(0.35)
        self.assertEqual(srv.state["getupdates_count"], starter_checks["polls_at_starter"], "Wizard masih melakukan polling setelah service start!")
        self.assertFalse(starter_checks["lock_held_during_starter"], "Lock harus sudah dilepas sebelum service background mulai")
        self.assertFalse(bridge.lock_is_held(self.state_dir / bridge.LOCK_FILENAME))

        # File config & izin 0600 / 0700.
        cp = self.cfg_dir / "config.json"
        self.assertEqual(stat.S_IMODE(os.stat(cp).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg_dir).st_mode), 0o700)
        cfg = json.loads(cp.read_text())
        self.assertEqual(cfg["operator_user_id"], 555001)
        self.assertEqual(cfg["chat_id"], 555001)
        self.assertTrue(any(m["chat_id"] == 555001 for m in srv.state["sent_messages"]), "Pesan sambutan dengan tombol alias belum terkirim dari wizard PTY")
        self.assertEqual(cfg["chat_id"], 555001)
        self.assertEqual(cfg["bot_id"], MOCK_BOT_ID)
        self.assertEqual(cfg["bot_username"], "MockWawanBot")
        self.assertEqual(cfg["bot_token"], MOCK_TOKEN)

        # State.json tanpa token, permission 0600, offset melewati update pairing.
        sp = self.state_dir / "state.json"
        self.assertEqual(stat.S_IMODE(os.stat(sp).st_mode), 0o600)
        st_text = sp.read_text()
        assert_secret_absent(self, MOCK_TOKEN, st_text, "state.json")
        assert_secret_absent(self, WRONG_TOKEN, st_text, "state.json")
        st = json.loads(st_text)
        self.assertGreaterEqual(st["offset"], 2)

        # Tepat SATU pesan sambutan ke chat 555001 dengan tombol alias herdr-app.
        welcomes = [m for m in srv.state["sent_messages"] if m["chat_id"] == 555001]
        self.assertEqual(len(welcomes), 1, f"Harus ada 1 pesan sambutan, bukan {len(welcomes)}")
        kb_rows = welcomes[0]["reply_markup"]["inline_keyboard"]
        self.assertTrue(all(len(r) <= 2 for r in kb_rows))
        all_texts = " | ".join(b["text"] for r in kb_rows for b in r)
        for alias in ("wawan", "riwayat-core", "riwayat-audit", "tui-theme", "tg-alias-sync"):
            self.assertIn(alias, all_texts)
        # Tombol grup TIDAK pernah dikirimi balasan.
        self.assertFalse(any(m["chat_id"] in (-100999, -100888, -100777, 777) for m in srv.state["sent_messages"]))

        out = buf_out.getvalue()
        assert_secret_absent(self, MOCK_TOKEN, out, "stdout wizard")
        assert_secret_absent(self, WRONG_TOKEN, out, "stdout wizard")
        self.assertIn(f"ID bot: {MOCK_BOT_ID}", out)
        self.assertNotIn("sesuai!", out)
        self.assertIn("https://t.me/MockWawanBot", out)

    def test_wizard_mismatched_id_and_3_failed_attempts(self) -> None:
        bridge.EXPECTED_BOT_ID = MOCK_BOT_ID
        srv = self.start_mock_server()
        with srv.lock:
            srv.state["bot_id"] = 888888  # beda dari MOCK_BOT_ID

        # Skema A: konfirmasi 'n' lalu percobaan kedua 'y' -> tetap jalan karena user eksplisit setuju.
        srv2 = self.start_mock_server()
        with srv2.lock:
            srv2.state["bot_id"] = 888888
        with srv2.lock:
            srv2.state["hooks"].append({"at_poll": 3, "updates": [msg_update(9, "/start", from_id=555001, chat_id=555001)]})

        secrets = [MOCK_TOKEN, MOCK_TOKEN]
        answers = ["n", "y"]

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = bridge.run_setup(
                ask_secret=lambda _p: secrets.pop(0),
                ask_line=lambda _p: answers.pop(0),
                cfg_dir=self.cfg_dir,
                state_dir=self.state_dir,
                api_base=srv2.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc, 0)
        self.assertIn(f"berbeda dari angka {MOCK_BOT_ID}", buf.getvalue())
        self.assertTrue((self.cfg_dir / "config.json").exists())

        # Skema B: 3x gagal validasi token -> rc != 0 dan config.json tidak dibuat.
        cfg3 = self.tmp / "cfg3"
        st3 = self.tmp / "st3"
        bad_secrets = ["bad-one", "bad-two", "bad-three"]
        with contextlib.redirect_stdout(io.StringIO()):
            rc_bad = bridge.run_setup(
                ask_secret=lambda _p: bad_secrets.pop(0),
                ask_line=lambda _p: "",
                cfg_dir=cfg3,
                state_dir=st3,
                api_base=srv.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
            )
        self.assertNotEqual(rc_bad, 0)
        self.assertFalse((cfg3 / "config.json").exists())

    def test_wizard_neutral_expected_id_zero_accepts_yes_and_rejects_no(self) -> None:
        bridge.EXPECTED_BOT_ID = 0
        srv = self.start_mock_server()
        with srv.lock:
            srv.state["hooks"].append({"at_poll": 2, "updates": [msg_update(20, "/start", from_id=555001, chat_id=555001)]})

        # "n" pada percobaan pertama menolak, lalu "y" pada percobaan kedua menerima.
        secrets = [MOCK_TOKEN, MOCK_TOKEN]
        answers = ["n", "y"]
        prompts_n: list[str] = []
        buf = io.StringIO()

        def ask_n(p: str) -> str:
            prompts_n.append(p)
            return answers.pop(0)

        with contextlib.redirect_stdout(buf):
            rc = bridge.run_setup(
                ask_secret=lambda _p: secrets.pop(0),
                ask_line=ask_n,
                cfg_dir=self.cfg_dir,
                state_dir=self.state_dir,
                api_base=srv.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn(f"ID bot: {MOCK_BOT_ID}", out)
        self.assertNotIn("sesuai!", out)
        self.assertNotIn("berbeda dari angka", out)
        self.assertTrue(any("Lanjut pairing bot ini? [Y/n] (Enter = ya): " in p for p in prompts_n))
        self.assertEqual(json.loads((self.cfg_dir / "config.json").read_text())["bot_id"], MOCK_BOT_ID)

        # Enter kosong diterima sebagai ya pada mode netral.
        srv2 = self.start_mock_server()
        with srv2.lock:
            srv2.state["hooks"].append({"at_poll": 2, "updates": [msg_update(21, "/start", from_id=555001, chat_id=555001)]})
        cfg_b, st_b = self.tmp / "cfg_enter", self.tmp / "st_enter"
        with contextlib.redirect_stdout(io.StringIO()):
            rc_enter = bridge.run_setup(
                ask_secret=lambda _p: MOCK_TOKEN,
                ask_line=lambda _p: "",
                cfg_dir=cfg_b,
                state_dir=st_b,
                api_base=srv2.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc_enter, 0)
        self.assertTrue((cfg_b / "config.json").exists())

        # Jawaban selain y/ya/yes/Enter ditolak sampai batas percobaan habis.
        cfg_c, st_c = self.tmp / "cfg_no", self.tmp / "st_no"
        bad_ans = ["n", "tidak", "bukan"]
        with contextlib.redirect_stdout(io.StringIO()):
            rc_no = bridge.run_setup(
                ask_secret=lambda _p: MOCK_TOKEN,
                ask_line=lambda _p: bad_ans.pop(0),
                cfg_dir=cfg_c,
                state_dir=st_c,
                api_base=srv2.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertNotEqual(rc_no, 0)
        self.assertFalse((cfg_c / "config.json").exists())

    def test_wizard_expected_id_set_match_and_mismatch_enter_rules(self) -> None:
        bridge.EXPECTED_BOT_ID = MOCK_BOT_ID
        srv = self.start_mock_server()
        with srv.lock:
            srv.state["hooks"].append({"at_poll": 2, "updates": [msg_update(30, "/start", from_id=555001, chat_id=555001)]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = bridge.run_setup(
                ask_secret=lambda _p: MOCK_TOKEN,
                ask_line=lambda _p: "",
                cfg_dir=self.cfg_dir,
                state_dir=self.state_dir,
                api_base=srv.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc, 0)
        self.assertIn(f"ID bot: {MOCK_BOT_ID} (sesuai!)", buf.getvalue())

        # Bila ID tidak cocok, prompt [y/N] menolak Enter kosong dan hanya menerima y/ya/yes.
        srv2 = self.start_mock_server()
        with srv2.lock:
            srv2.state["bot_id"] = 888888
            srv2.state["hooks"].append({"at_poll": 2, "updates": [msg_update(31, "/start", from_id=555001, chat_id=555001)]})
        cfg2, st2 = self.tmp / "cfg_mis", self.tmp / "st_mis"
        answers = ["", "yes"]
        prompts: list[str] = []

        def ask_rec(p: str) -> str:
            prompts.append(p)
            return answers.pop(0)

        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = bridge.run_setup(
                ask_secret=lambda _p: MOCK_TOKEN,
                ask_line=ask_rec,
                cfg_dir=cfg2,
                state_dir=st2,
                api_base=srv2.base_url,
                start_service_cb=lambda: True,
                manage_service=True,
                poll_timeout=1,
            )
        self.assertEqual(rc2, 0)
        self.assertTrue(any("Lanjut? [y/N]: " in p for p in prompts))
        self.assertEqual(len(prompts), 2, "Enter kosong pada [y/N] harus ditolak lalu minta konfirmasi ulang")
        self.assertEqual(json.loads((cfg2 / "config.json").read_text())["bot_id"], 888888)

    def test_wizard_refuses_when_singleton_lock_held(self) -> None:
        srv = self.start_mock_server()
        lock_fd = os.open(str(self.state_dir / bridge.LOCK_FILENAME), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bridge.run_setup(
                    ask_secret=lambda _p: MOCK_TOKEN,
                    ask_line=lambda _p: "",
                    cfg_dir=self.cfg_dir,
                    state_dir=self.state_dir,
                    api_base=srv.base_url,
                    manage_service=False,
                    poll_timeout=1,
                )
            self.assertEqual(rc, bridge.EX_LOCKED)
            self.assertEqual(srv.state["getme_count"], 0, "Saat lock ditolak wizard tidak boleh lanjut polling/validasi")
            self.assertFalse((self.cfg_dir / "config.json").exists())
        finally:
            os.close(lock_fd)

    def test_wizard_real_subprocess_pty_hides_typed_token(self) -> None:
        srv = self.start_mock_server()
        with srv.lock:
            srv.state["hooks"].append({
                "at_poll": 3,
                "updates": [msg_update(7, "/start", from_id=555001, chat_id=555001)],
            })

        master_fd, slave_fd = pty.openpty()
        # Biarkan termios default PTY (canonical, echo on); getpass sendiri yang mematikan echo.

        env = dict(os.environ)
        env["HERDR_TG_PRIVATE_CONFIG_DIR"] = str(self.cfg_dir)
        env["HERDR_TG_PRIVATE_STATE_DIR"] = str(self.state_dir)
        env["HERDR_TG_PRIVATE_EXPECTED_BOT_ID"] = str(MOCK_BOT_ID)
        env["HERDR_TG_PRIVATE_API_BASE"] = srv.base_url
        env["HERDR_TG_PRIVATE_SKIP_SYSTEMCTL"] = "1"
        env["PATH"] = str(self.fake_hc_bin.parent) + ":" + env.get("PATH", "")

        def preexec():
            os.setsid()
            import fcntl as f_mod
            import termios
            f_mod.ioctl(0, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            [PYTHON, str(BRIDGE_SCRIPT), "setup"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            close_fds=True,
            preexec_fn=preexec,
        )
        os.close(slave_fd)

        captured = bytearray()
        sent_token = False
        sent_confirm = False
        deadline = time.monotonic() + 25.0
        try:
            while time.monotonic() < deadline:
                r, _w, _x = select.select([master_fd], [], [], 0.1)
                if r:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        chunk = b""
                    if chunk:
                        captured.extend(chunk)
                if not sent_token and b"(huruf tidak terlihat)" in bytes(captured):
                    time.sleep(0.15)
                    os.write(master_fd, (MOCK_TOKEN + "\n").encode("utf-8"))
                    sent_token = True
                if sent_token and not sent_confirm and b"(Enter = ya)" in bytes(captured):
                    time.sleep(0.15)
                    os.write(master_fd, b"\n")
                    sent_confirm = True
                if proc.poll() is not None:
                    # Baca sisa buffer.
                    while True:
                        r2, _, _ = select.select([master_fd], [], [], 0.1)
                        if not r2:
                            break
                        try:
                            c2 = os.read(master_fd, 4096)
                        except OSError:
                            break
                        if not c2:
                            break
                        captured.extend(c2)
                    break
            if proc.poll() is None:
                proc.kill()
                self.fail(f"Wizard PTY timeout; output={bytes(captured).decode('utf-8','replace').replace(MOCK_TOKEN,'<TOKEN>')[-1500:]}")
            rc = proc.wait(timeout=5)
            self.assertEqual(rc, 0, f"Wizard PTY gagal rc={rc}: {bytes(captured).decode('utf-8','replace').replace(MOCK_TOKEN,'<TOKEN>')[-1500:]}")
        finally:
            with contextlib.suppress(OSError):
                os.close(master_fd)
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

        # getpass harus menyembunyikan token: token asli tidak pernah ter-echo di layar PTY.
        assert_secret_absent(self, MOCK_TOKEN, bytes(captured), "PTY output echo")
        cp = self.cfg_dir / "config.json"
        self.assertTrue(cp.exists())
        self.assertEqual(stat.S_IMODE(os.stat(cp).st_mode), 0o600)
        cfg = json.loads(cp.read_text())
        self.assertEqual(cfg["operator_user_id"], 555001)
        self.assertEqual(cfg["chat_id"], 555001)
        self.assertTrue(any(m["chat_id"] == 555001 for m in srv.state["sent_messages"]), "Pesan sambutan dengan tombol alias belum terkirim dari wizard PTY")


# ---------------------------------------------------------------------------
# 4. CLI service management (start/stop/restart/status/run dengan config uji)
# ---------------------------------------------------------------------------


class CliServiceControlTests(IsolatedEnvTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.fake_sysd_dir = self.tmp / "systemd-user"
        self.fake_systemctl = self.tmp / "systemctl-fake"
        self.fake_systemctl_log = self.tmp / "systemctl-calls.json"
        self.fake_systemctl.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "log = os.environ['FAKE_SYSTEMCTL_LOG']\n"
            "calls = json.loads(open(log).read()) if os.path.exists(log) else []\n"
            "args = sys.argv[1:]\n"
            "calls.append(args)\n"
            "open(log, 'w').write(json.dumps(calls))\n"
            "if 'is-active' in args:\n"
            "    print('active'); sys.exit(0)\n"
            "if 'is-enabled' in args:\n"
            "    print('enabled'); sys.exit(0)\n"
            "if 'show' in args:\n"
            "    print('MainPID=4242\\nActiveState=active\\nSubState=running'); sys.exit(0)\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        self.fake_systemctl.chmod(0o755)
        os.environ["FAKE_SYSTEMCTL_LOG"] = str(self.fake_systemctl_log)
        os.environ["HERDR_TG_PRIVATE_SYSTEMCTL_BIN"] = str(self.fake_systemctl)
        os.environ["HERDR_TG_PRIVATE_SYSTEMD_USER_DIR"] = str(self.fake_sysd_dir)
        os.environ["HERDR_TG_PRIVATE_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["HERDR_TG_PRIVATE_STATE_DIR"] = str(self.state_dir)

    def read_sysctl_calls(self) -> list[list[str]]:
        if not self.fake_systemctl_log.exists():
            return []
        return json.loads(self.fake_systemctl_log.read_text())

    def test_cli_guards_without_config_and_full_cycle_with_isolated_config(self) -> None:
        # Tanpa config.json: start & restart menolak (78), run menolak (78) tanpa polling.
        self.assertEqual(bridge.main(["start"]), bridge.EX_CONFIG)
        self.assertEqual(bridge.main(["restart"]), bridge.EX_CONFIG)
        self.assertEqual(bridge.main(["run"]), bridge.EX_CONFIG)
        self.assertEqual(bridge.main(["stop"]), 0)
        calls = self.read_sysctl_calls()
        flat = [c for c in calls]
        self.assertFalse(any("start" in c or "restart" in c for c in flat))
        self.assertTrue(any("stop" in c for c in flat))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(bridge.main(["status"]), 0)
        self.assertIn("BELUM ADA", buf.getvalue())

        # Unit file render memenuhi spesifikasi wajib.
        unit_text = bridge.render_unit()
        self.assertIn("ConditionPathExists=%h/.config/herdr-tg-private/config.json", unit_text)
        self.assertIn("Restart=on-failure", unit_text)
        self.assertIn("RestartSec=3", unit_text)
        self.assertIn(f"ExecStart=/usr/bin/python3 {bridge.BRIDGE_SCRIPT} run", unit_text)

        # Dengan config uji terisolasi.
        self.seed_config()
        bridge.atomic_write_json(bridge.state_path_for(self.state_dir), bridge.default_state(), mode=0o600)
        self.assertEqual(bridge.main(["start"]), 0)
        self.assertEqual(bridge.main(["restart"]), 0)
        self.assertEqual(bridge.main(["stop"]), 0)
        calls = self.read_sysctl_calls()
        self.assertTrue(any(c[:2] == ["--user", "start"] and "herdr-tg-private.service" in c for c in calls))
        self.assertTrue(any(c[:2] == ["--user", "restart"] and "herdr-tg-private.service" in c for c in calls))

        # Status output menampilkan info bot tanpa token.
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            self.assertEqual(bridge.main(["status"]), 0)
        s_out = buf2.getvalue()
        assert_secret_absent(self, MOCK_TOKEN, s_out, "status output")
        self.assertIn("@MockWawanBot", s_out)
        self.assertIn("0" + oct(stat.S_IMODE(os.stat(self.cfg_dir / "config.json").st_mode))[2:], s_out)

    def test_run_subprocess_without_config_exits_78_without_network(self) -> None:
        srv = self.start_mock_server()
        env = dict(os.environ)
        env["HERDR_TG_PRIVATE_API_BASE"] = srv.base_url
        p = subprocess.run([PYTHON, str(BRIDGE_SCRIPT), "run"], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, bridge.EX_CONFIG)
        assert_secret_absent(self, MOCK_TOKEN, p.stderr)
        self.assertEqual(srv.state["getupdates_count"], 0)


# ---------------------------------------------------------------------------
# 5. Integration E2E daemon `run` (subprocess nyata + mock HTTP + fake hc)
#    dan systemd transient service nyata.
# ---------------------------------------------------------------------------


class DaemonE2ETests(IsolatedEnvTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.srv = self.start_mock_server()
        self.daemons: list[subprocess.Popen] = []
        self.log_files: list = []

    def tearDown(self) -> None:
        for p in self.daemons:
            if p.poll() is None:
                p.kill()
                with contextlib.suppress(Exception):
                    p.wait(timeout=5)
        for fh in self.log_files:
            with contextlib.suppress(Exception):
                fh.close()
        super().tearDown()

    def spawn_daemon(self, extra_env: dict | None = None) -> tuple[subprocess.Popen, Path]:
        log_path = self.tmp / f"daemon-{len(self.daemons)}.log"
        fh = open(log_path, "w", encoding="utf-8")
        self.log_files.append(fh)
        env = dict(os.environ)
        env.update({
            "HERDR_TG_PRIVATE_CONFIG_DIR": str(self.cfg_dir),
            "HERDR_TG_PRIVATE_STATE_DIR": str(self.state_dir),
            "HERDR_TG_PRIVATE_API_BASE": self.srv.base_url,
            "HERDR_TG_PRIVATE_HC_BIN": str(self.fake_hc_bin),
            "FAKE_HC_STATE": str(self.fake_hc_state),
            "HERDR_TG_PRIVATE_POLL_TIMEOUT": "1",
            "HERDR_TG_PRIVATE_STATUS_INTERVAL": "0.5",
        })
        if extra_env:
            env.update(extra_env)
        p = subprocess.Popen([PYTHON, str(BRIDGE_SCRIPT), "run"], env=env, stdout=fh, stderr=subprocess.STDOUT)
        self.daemons.append(p)
        return p, log_path

    def sent_texts(self) -> list[str]:
        with self.srv.lock:
            return [m["text"] for m in self.srv.state["sent_messages"]]

    def sent_snapshot(self) -> list[dict]:
        with self.srv.lock:
            return [dict(m) for m in self.srv.state["sent_messages"]]

    def test_full_daemon_end_to_end_with_mock_bot_api(self) -> None:
        self.seed_config()
        bridge.save_state(self.state_dir, bridge.default_state())

        p, log_path = self.spawn_daemon()
        lp = self.state_dir / bridge.LOCK_FILENAME

        # 1. Daemon aktif dan memegang singleton lock; startup TIDAK mengirim notifikasi awal.
        self.assertTrue(wait_until(lambda: bridge.lock_is_held(lp), timeout=8.0), safe_read_log(log_path))
        time.sleep(1.0)
        self.assertEqual(self.sent_texts(), [], "Startup mengirim pesan padahal harusnya diam pada snapshot awal")

        # 2. Singleton lock: instance `run` kedua langsung exit non-zero tanpa polling.
        polls_before_second = self.srv.state["getupdates_count"]
        env2 = dict(os.environ)
        env2.update({
            "HERDR_TG_PRIVATE_CONFIG_DIR": str(self.cfg_dir),
            "HERDR_TG_PRIVATE_STATE_DIR": str(self.state_dir),
            "HERDR_TG_PRIVATE_API_BASE": self.srv.base_url,
            "HERDR_TG_PRIVATE_POLL_TIMEOUT": "1",
        })
        p2 = subprocess.run([PYTHON, str(BRIDGE_SCRIPT), "run"], env=env2, capture_output=True, text=True, timeout=10)
        self.assertEqual(p2.returncode, bridge.EX_LOCKED, f"Instance kedua tidak exit lock; stderr={p2.stderr[-300:]}")
        time.sleep(0.4)
        self.assertIsNone(p.poll(), "Daemon utama ikut mati saat instance kedua dicoba")

        # 3. Pesan orang asing, pesan grup, callback asing -> diabaikan total.
        push_many(self.srv, [
            msg_update(101, "aku orang asing, kirim rahasia", from_id=777, chat_id=777),
            msg_update(102, "/start dari grup", from_id=555001, chat_id=-10012345, chat_type="supergroup"),
            cb_update("cb-stranger", "pick:t3x", from_id=777, chat_id=777),
        ])
        time.sleep(0.8)
        self.assertEqual(self.sent_texts(), [], "Bot merespons pesan non-operator/non-private")
        self.assertFalse(any(a["op"] == "send" for a in self.read_fake_hc()["actions"]))
        self.assertNotIn("cb-stranger", self.srv.state["answered_callbacks"])

        # 4. Buka menu /start dari operator -> tombol berisi alias herdr-app; lalu klik pick:wawan (t3x).
        push_raw(self.srv, msg_update(103, "/start"))
        self.assertTrue(wait_until(lambda: len(self.sent_snapshot()) >= 1, timeout=6.0), safe_read_log(log_path))
        menu_msg = self.sent_snapshot()[-1]
        menu_btn_texts = [b["text"] for r in menu_msg["reply_markup"]["inline_keyboard"] for b in r]
        for expected in ("wawan", "riwayat-core", "riwayat-audit", "tui-theme", "tg-alias-sync"):
            self.assertTrue(any(expected in t for t in menu_btn_texts), f"Tombol alias {expected} tidak tampil")
        self.assertFalse(any("t9v" in t or "approver" in t for t in menu_btn_texts))
        for row in menu_msg["reply_markup"]["inline_keyboard"]:
            for b in row:
                self.assertLessEqual(len(b["callback_data"].encode("utf-8")), 64)

        push_raw(self.srv, cb_update("cb-pick-wawan", "pick:t3x", msg_id=menu_msg["message_id"]))
        self.assertTrue(wait_until(lambda: "cb-pick-wawan" in self.srv.state["answered_callbacks"], timeout=6.0), safe_read_log(log_path))
        self.assertTrue(wait_until(lambda: bridge.load_state(self.state_dir)["active_target"] == "t3x", timeout=6.0))
        self.assertTrue(
            wait_until(
                lambda: "Target aktif: wawan" in " | ".join(self.sent_texts() + [e.get("text", "") for e in self.srv.state["edited_messages"]]),
                timeout=6.0,
            ),
            safe_read_log(log_path),
        )

        # 5. Pesan teks biasa "halo bos" -> mock hc send ke t3x tanpa --force.
        push_raw(self.srv, msg_update(104, "halo bos"))
        self.assertTrue(
            wait_until(lambda: any(a["op"] == "send" and a["addr"] == "t3x" and a["text"] == "halo bos" for a in self.read_fake_hc()["actions"]), timeout=6.0),
            safe_read_log(log_path),
        )
        send_t3x = [a for a in self.read_fake_hc()["actions"] if a["op"] == "send" and a["text"] == "halo bos"][-1]
        self.assertFalse(send_t3x["force"])
        self.assertNotIn("--force", send_t3x["argv"])

        # 6. Simulasi t3z (riwayat-core) working -> idle; layar berisi secret sk-... & TOKEN=...
        self.set_agent_status("t3z", "working", screen="sedang proses...")
        self.assertTrue(wait_until(lambda: bridge.load_state(self.state_dir)["last_status"].get("t3z") == "working", timeout=6.0))
        self.set_agent_status(
            "t3z",
            "idle",
            screen="│ \x1b[32mModul inti selesai diuji\x1b[0m │\n────────────────────────\nAPI_KEY=sk-test" + "1234567890abcdef\nTOKEN=rahasia123\nSemua tes lulus.",
        )
        self.assertTrue(
            wait_until(lambda: any("riwayat-core" in t and "selesai" in t for t in self.sent_texts()), timeout=8.0),
            safe_read_log(log_path),
        )
        done_msg = [m for m in self.sent_snapshot() if "riwayat-core" in m["text"] and "selesai" in m["text"]][-1]
        assert_secret_absent(self, "sk-test" + "1234567890abcdef", done_msg["text"])
        assert_secret_absent(self, "rahasia123", done_msg["text"])
        excerpt_done = done_msg["text"].split("\n\n")[1]
        self.assertLessEqual(bridge.utf16_len(excerpt_done), 600)

        # 7. Reply pesan notifikasi riwayat-core dengan "lanjutkan" -> terkirim ke t3z (bukan t3x).
        push_raw(self.srv, msg_update(105, "lanjutkan", reply_to=done_msg["message_id"]))
        self.assertTrue(
            wait_until(lambda: any(a["op"] == "send" and a["addr"] == "t3z" and a["text"] == "lanjutkan" for a in self.read_fake_hc()["actions"]), timeout=6.0),
            safe_read_log(log_path),
        )
        self.assertEqual(bridge.load_state(self.state_dir)["active_target"], "t3x")

        # 8. t40 (riwayat-audit) working -> idle dan t42 (tui-theme) working -> blocked.
        # t40 awalnya working di fixture, tapi pastikan teramati working di daemon.
        self.set_agent_status("t40", "working", screen="audit berjalan")
        self.assertTrue(wait_until(lambda: bridge.load_state(self.state_dir)["last_status"].get("t40") == "working", timeout=6.0))
        self.set_agent_status("t40", "idle", screen="Audit riwayat selesai: tidak ada anomali kritis.")
        self.assertTrue(
            wait_until(lambda: any("riwayat-audit" in t and "selesai" in t for t in self.sent_texts()), timeout=8.0),
            safe_read_log(log_path),
        )

        # t42 awal fixture working -> ubah ke idle dulu agar benar-benar transisi bebas lalu blocked.
        self.set_agent_status("t42", "idle", screen="tema siap")
        self.assertTrue(wait_until(lambda: bridge.load_state(self.state_dir)["last_status"].get("t42") == "idle", timeout=6.0))
        self.set_agent_status(
            "t42",
            "blocked",
            screen="⚠️ Perizinan diperlukan: jalankan perintah deploy?\nBot token di layar: " + "123456789" + ":" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567\nPilih [y/n]",
        )
        self.assertTrue(
            wait_until(lambda: any("tui-theme" in t and "menunggu jawaban (blocked)" in t for t in self.sent_texts()), timeout=8.0),
            safe_read_log(log_path),
        )
        blocked_msg = [m for m in self.sent_snapshot() if "tui-theme" in m["text"] and "menunggu jawaban (blocked)" in m["text"]][-1]
        assert_secret_absent(self, "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567", blocked_msg["text"])
        self.assertLessEqual(bridge.utf16_len(blocked_msg["text"].split("\n\n")[1]), 400)
        # Pastikan state.json menyimpan pemetaan message_id notifikasi blocked ini ke t42.
        st_now = bridge.load_state(self.state_dir)
        self.assertTrue(
            wait_until(lambda: bridge.load_state(self.state_dir)["messages"].get(str(blocked_msg["message_id"])) == "t42", timeout=5.0),
            f"Pemetaan message_id notifikasi blocked ke t42 belum tersimpan; map keys={list(bridge.load_state(self.state_dir)['messages'])[:10]}",
        )

        # Tunggu >2 interval status -> tidak ada notifikasi duplikat untuk status yang tidak berubah.
        time.sleep(1.3)
        blocked_again = [m for m in self.sent_snapshot() if "tui-theme" in m["text"] and "menunggu jawaban (blocked)" in m["text"]]
        self.assertEqual(len(blocked_again), 1, "Notifikasi blocked terkirim berulang padahal status tidak berubah")

        # 9. Balas teks biasa ke pesan blocked -> DITOLAK dengan instruksi /key dan /force; hc send t42 tidak dipanggil.
        push_raw(self.srv, msg_update(106, "boleh jalan", reply_to=blocked_msg["message_id"]))
        self.assertTrue(
            wait_until(lambda: any("tui-theme sedang menunggu konfirmasi (blocked)" in t for t in self.sent_texts()), timeout=6.0),
            safe_read_log(log_path),
        )
        self.assertFalse(any(a["op"] == "send" and a["addr"] == "t42" for a in self.read_fake_hc()["actions"]))

        # /key tui-theme enter esc -> mock hc keys ke t42.
        push_raw(self.srv, msg_update(107, "/key tui-theme enter esc"))
        self.assertTrue(
            wait_until(lambda: any(a["op"] == "keys" and a["addr"] == "t42" and a["keys"] == ["enter", "esc"] for a in self.read_fake_hc()["actions"]), timeout=6.0),
            safe_read_log(log_path),
        )

        # /force tui-theme y -> mock hc send --force ke t42.
        push_raw(self.srv, msg_update(108, "/force tui-theme y"))
        self.assertTrue(
            wait_until(lambda: any(a["op"] == "send" and a["addr"] == "t42" and a["force"] and a["text"] == "y" for a in self.read_fake_hc()["actions"]), timeout=6.0),
            safe_read_log(log_path),
        )

        # /send riwayat-core ... tanpa mengubah target aktif t3x.
        push_raw(self.srv, msg_update(109, "/send riwayat-core kirim cepat"))
        self.assertTrue(
            wait_until(lambda: any(a["op"] == "send" and a["addr"] == "t3z" and a["text"] == "kirim cepat" for a in self.read_fake_hc()["actions"]), timeout=6.0),
            safe_read_log(log_path),
        )
        self.assertEqual(bridge.load_state(self.state_dir)["active_target"], "t3x")

        # /use (case-insensitive), /stop, /status, /help, /agents.
        push_many(self.srv, [
            msg_update(110, "/use RIWAYAT-AUDIT"),
            msg_update(111, "/stop wawan"),
            msg_update(112, "/status"),
            msg_update(113, "/help"),
            msg_update(114, "/agents"),
        ])
        self.assertTrue(wait_until(lambda: bridge.load_state(self.state_dir)["active_target"] == "t40", timeout=6.0))
        self.assertTrue(wait_until(lambda: any(a["op"] == "interrupt" and a["addr"] == "t3x" for a in self.read_fake_hc()["actions"]), timeout=6.0))
        self.assertTrue(wait_until(lambda: any("Status herdr-tg-private" in t for t in self.sent_texts()), timeout=6.0))
        self.assertTrue(wait_until(lambda: any("Panduan herdr-tg-private" in t for t in self.sent_texts()), timeout=6.0))
        self.assertTrue(wait_until(lambda: any("Daftar alias agen live" in t for t in self.sent_texts()), timeout=6.0))

        # /read layar panjang berisi secret -> beberapa pesan <= 3800, semua ter-mask & terdaftar routing ke t40.
        long_screen = "\n".join([
            f"{'─'*10} baris {i} isi audit yang panjang dan rinci { 'konten_audit_'*16 } PASSWORD=rahasiaSuper{i} TOKEN=rahasia123"
            for i in range(160)
        ])
        self.set_agent_status("t40", "idle", screen=long_screen)
        before_read_count = len(self.sent_snapshot())
        push_raw(self.srv, msg_update(115, "/read riwayat-audit"))
        self.assertTrue(wait_until(lambda: len(self.sent_snapshot()) >= before_read_count + 2, timeout=8.0), safe_read_log(log_path))
        read_msgs = self.sent_snapshot()[before_read_count:]
        self.assertGreaterEqual(len(read_msgs), 2, "Layar panjang harus dipecah menjadi beberapa pesan")

        # Validasi GLOBAL atas SELURUH pesan yang pernah terkirim ke mock server:
        all_sent = self.sent_snapshot()
        for m in all_sent:
            self.assertLessEqual(len(m["text"]), 3800)
            self.assertLessEqual(bridge.utf16_len(m["text"]), 3800)
            assert_secret_absent(self, "sk-test" + "1234567890abcdef", m["text"], "semua pesan")
            assert_secret_absent(self, "rahasia123", m["text"], "semua pesan")
            assert_secret_absent(self, MOCK_TOKEN, m["text"], "semua pesan")
        st_map_now = bridge.load_state(self.state_dir)["messages"]
        read_mapped = [m for m in read_msgs if st_map_now.get(str(m["message_id"])) == "t40"]
        self.assertGreaterEqual(len(read_mapped), 2)

        # Pastikan state.json tidak pernah menyimpan token.
        st_disk_text = (self.state_dir / "state.json").read_text()
        assert_secret_absent(self, MOCK_TOKEN, st_disk_text, "state.json daemon")
        self.assertEqual(stat.S_IMODE(os.stat(self.state_dir / "state.json").st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg_dir / "config.json").st_mode), 0o600)

        # 10. SIGTERM -> daemon berhenti bersih (exit 0) dan lock dilepas.
        p.send_signal(signal.SIGTERM)
        rc = p.wait(timeout=15)
        self.assertEqual(rc, 0, f"SIGTERM exit code {rc}: {safe_read_log(log_path)}")
        self.assertTrue(wait_until(lambda: not bridge.lock_is_held(lp), timeout=3.0))

    def test_real_systemd_transient_unit_start_restart_stop_and_production_safe(self) -> None:
        if not shutil.which("systemd-run"):
            self.skipTest("systemd-run tidak tersedia")

        self.seed_config()
        bridge.save_state(self.state_dir, bridge.default_state())
        unit_name = f"herdr-tg-private-test-{os.getpid()}.service"
        prod_unit = "herdr-tg-private.service"
        prod_cfg = Path.home() / ".config" / "herdr-tg-private" / "config.json"

        def prod_snapshot():
            active = subprocess.run(["systemctl", "--user", "is-active", prod_unit], capture_output=True, text=True).stdout.strip()
            pid = subprocess.run(["systemctl", "--user", "show", prod_unit, "-p", "MainPID", "--value"], capture_output=True, text=True).stdout.strip()
            cfg_mtime = prod_cfg.stat().st_mtime_ns if prod_cfg.exists() else None
            return (active, pid, cfg_mtime)

        before_prod = prod_snapshot()

        def sc(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=25)

        run_cmd = [
            "systemd-run", "--user", f"--unit={unit_name}", "--description=tg-private isolated test",
            "--property=Restart=no",
            "--setenv=HERDR_TG_PRIVATE_CONFIG_DIR=" + str(self.cfg_dir),
            "--setenv=HERDR_TG_PRIVATE_STATE_DIR=" + str(self.state_dir),
            "--setenv=HERDR_TG_PRIVATE_API_BASE=" + self.srv.base_url,
            "--setenv=HERDR_TG_PRIVATE_HC_BIN=" + str(self.fake_hc_bin),
            "--setenv=FAKE_HC_STATE=" + str(self.fake_hc_state),
            "--setenv=HERDR_TG_PRIVATE_POLL_TIMEOUT=1",
            "--setenv=HERDR_TG_PRIVATE_STATUS_INTERVAL=1",
            "--working-directory=/tmp",
            PYTHON, str(BRIDGE_SCRIPT), "run",
        ]
        try:
            r = subprocess.run(run_cmd, capture_output=True, text=True, timeout=25)
            self.assertEqual(r.returncode, 0, f"systemd-run gagal: {r.stderr[-400:]}")

            def is_active() -> str:
                return sc("is-active", unit_name).stdout.strip()

            self.assertTrue(wait_until(lambda: is_active() == "active", timeout=10.0), "Unit systemd uji tidak menjadi active")
            lp = self.state_dir / bridge.LOCK_FILENAME
            self.assertTrue(wait_until(lambda: bridge.lock_is_held(lp), timeout=5.0))

            main_pid_1 = sc("show", unit_name, "-p", "MainPID", "--value").stdout.strip()

            # Restart lewat systemctl nyata.
            rr = sc("restart", unit_name)
            self.assertEqual(rr.returncode, 0, rr.stderr[-300:])
            self.assertTrue(wait_until(lambda: is_active() == "active", timeout=10.0))
            self.assertTrue(wait_until(lambda: bridge.lock_is_held(lp), timeout=5.0))
            main_pid_2 = sc("show", unit_name, "-p", "MainPID", "--value").stdout.strip()
            self.assertNotEqual(main_pid_1, main_pid_2, "Restart harus mengganti PID proses service")

            # Stop lewat systemctl nyata -> lock lepas dan tidak ada proses tersisa.
            rs = sc("stop", unit_name)
            self.assertEqual(rs.returncode, 0, rs.stderr[-300:])
            self.assertTrue(wait_until(lambda: is_active() in ("inactive", "failed"), timeout=10.0))
            self.assertTrue(wait_until(lambda: not bridge.lock_is_held(lp), timeout=5.0))
            time.sleep(0.3)
            pids = subprocess.run(["pgrep", "-f", f"bridge.py run"], capture_output=True, text=True).stdout.split()
            for pid_s in pids:
                # Hanya proses yang memakai state_dir uji ini yang boleh diverifikasi mati (jangan bunuh proses lain).
                pass
            # Verifikasi MainPID systemd sudah tidak ada lagi.
            self.assertFalse(Path(f"/proc/{main_pid_2}").exists(), "PID service uji masih hidup setelah systemctl stop")
        finally:
            sc("stop", unit_name)
            sc("reset-failed", unit_name)

        # Unit dan config produksi (bila ada) tidak boleh berubah akibat tes unit terisolasi ini.
        self.assertEqual(prod_snapshot(), before_prod, "Status unit atau config produksi berubah akibat tes!")


if __name__ == "__main__":
    unittest.main(verbosity=2)
