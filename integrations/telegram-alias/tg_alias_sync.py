#!/usr/bin/env python3
"""Bridge penyama nama alias herdr-app (hc) -> label tab/agen Herdr TUI -> topik Telegram.

Sumber kebenaran alias: label `harness.*` di herdr-app (diakses lewat CLI `hc`).
Target perubahan: HANYA tab/agen/workspace di Herdr TUI yang dipetakan eksplisit di
`mappings.json` (via `tab_id`, `agent_name`, atau `pane_id` agen live di `agent.list`).
Bridge ini TIDAK pernah memanggil API Telegram dan TIDAK pernah menyimpan/membaca
token bot. Pembaruan judul topik Telegram dilakukan otomatis oleh plugin resmi
`permgps.telegram-agents` ketika label tab/workspace Herdr TUI berubah.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PLUGIN_ID = "permgps.telegram-agents"
PLUGIN_CONFIG_DIR_DEFAULT = Path(
    "~/.config/herdr/plugins/config/permgps.telegram-agents"
).expanduser()

DEFAULT_INSTALL_DIR = Path("~/.local/share/herdr-tg-alias-sync").expanduser()
DEFAULT_CONFIG_DIR = Path(
    os.environ.get(
        "TG_ALIAS_SYNC_CONFIG_DIR", "~/.config/herdr-tg-alias-sync"
    )
).expanduser()
DEFAULT_STATE_DIR = Path(
    os.environ.get(
        "TG_ALIAS_SYNC_STATE_DIR", "~/.local/state/herdr-tg-alias-sync"
    )
).expanduser()

TELEGRAM_TOPIC_MAX_UTF16 = 128
AGENT_NAME_MAX = 32
AGENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

# Pola judul tugas harness seperti "W1 · kerjakan fitur panjang..." atau "1 · ...".
# String seperti ini BUKAN alias; jangan jadikan nama utama saat mode alias murni.
TASK_BANNER_RE = re.compile(r"^\s*(?:[WCwc]\s*)?\d+\s*[·•]\s+\S")
TASK_BANNER_PREFIX_RE = re.compile(r"^\s*(?:[WCwc]\s*)?\d+\s*[·•]\s*")

TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{20,}\b")
CHAT_ID_RE = re.compile(r"-100\d{6,}")
CHAT_ID_KV_RE = re.compile(r"(chat[_ ]?id[\"'\s:=]+)(-?\d{6,})", re.IGNORECASE)

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    # "name_or_slot" (default): harness.name bila diisi, selain itu W<slot>.
    # "slot": selalu W<slot>.
    # "task_short": harness.name bila diisi, selain itu potongan harness.task tanpa banner W<n> ·.
    "worker_style": "name_or_slot",
    # Fallback koordinator bila harness.alias kosong: "coordinator" (atau teks lain),
    # "address" (mis. t3x), atau "name" (harness.name / name terminal).
    "coordinator_fallback": "coordinator",
    "max_label_length": 32,
    "max_topic_length": 128,
    # "tab" (default): ubah label tab TUI + (opsional) --clear agent.name.
    # "agent": ubah agent.name TUI (wajib agen live di agent.list).
    "apply_mode": "tab",
    "clear_agent_name": True,
    "sync_pane_label": False,
    # "managed_only" (default): rename workspace TUI hanya bila semua agen TUI live di
    # workspace itu adalah target binding kita. "always" atau "keep".
    "workspace_label_mode": "managed_only",
    # "auto" = nama space herdr-app (mis. "Github"); "keep"; atau string literal.
    "default_workspace_label": "auto",
    "herdr_session": None,
    "plugin_resync_after_change": False,
    "forbid_tab_ids": [],
}

DEFAULT_MAPPINGS: dict[str, Any] = {
    "version": 1,
    "bindings": [],
}


class BridgeError(Exception):
    pass


class HerdrCliError(BridgeError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


USER_LOCAL_BIN = str(Path.home() / ".local" / "bin")
if USER_LOCAL_BIN not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = USER_LOCAL_BIN + os.pathsep + os.environ.get("PATH", "")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def mask_secrets(text: Any) -> str:
    if text is None:
        return ""
    s = str(text)
    s = TOKEN_RE.sub("<MASKED_TOKEN>", s)
    s = CHAT_ID_KV_RE.sub(lambda m: m.group(1) + "<MASKED_CHAT_ID>", s)
    s = CHAT_ID_RE.sub("<MASKED_CHAT_ID>", s)
    return s


def atomic_write_json(path: Path, data: Any, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def load_json_file(path: Path, default: Any = None, strict: bool = True) -> Any:
    if not path.exists():
        return copy.deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        if strict:
            raise BridgeError(f"Gagal membaca JSON {path}: {exc}") from exc
        return copy.deepcopy(default)


def load_config(path: Path | None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    p = path or (DEFAULT_CONFIG_DIR / "config.json")
    if p.exists():
        raw = load_json_file(p, {}, strict=True)
        if not isinstance(raw, dict):
            raise BridgeError(f"Config harus berupa objek JSON: {p}")
        unknown = sorted(set(raw.keys()) - set(DEFAULT_CONFIG.keys()))
        if unknown:
            raise BridgeError(f"Kunci config tidak dikenal: {', '.join(unknown)}")
        cfg.update(raw)
    if cfg["worker_style"] not in ("name_or_slot", "slot", "task_short"):
        raise BridgeError("worker_style harus salah satu dari: name_or_slot, slot, task_short")
    if cfg["apply_mode"] not in ("tab", "agent"):
        raise BridgeError("apply_mode harus 'tab' atau 'agent'")
    if cfg["workspace_label_mode"] not in ("managed_only", "always", "keep"):
        raise BridgeError("workspace_label_mode harus managed_only, always, atau keep")
    cfg["max_label_length"] = max(4, min(int(cfg["max_label_length"]), 128))
    cfg["max_topic_length"] = max(16, min(int(cfg["max_topic_length"]), TELEGRAM_TOPIC_MAX_UTF16))
    if cfg["herdr_session"] in ("", None):
        cfg["herdr_session"] = None
    return cfg


def load_mappings(path: Path | None) -> tuple[dict[str, Any], Path]:
    p = path or (DEFAULT_CONFIG_DIR / "mappings.json")
    data = load_json_file(p, DEFAULT_MAPPINGS, strict=True)
    if not isinstance(data, dict) or not isinstance(data.get("bindings", []), list):
        raise BridgeError(f"mappings tidak valid (butuh objek dengan list 'bindings'): {p}")
    data.setdefault("version", 1)
    data.setdefault("bindings", [])
    return data, p


# ---------------------------------------------------------------------------
# Pembersihan & pembentukan nama (fungsi murni)
# ---------------------------------------------------------------------------


def is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x1F000 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or cp in (0x203C, 0x2049, 0x2139, 0x3030, 0x303D, 0x3297, 0x3299)
    )


def clean_label(raw: Any, max_len: int = 32, allow_emoji: bool = True) -> str:
    if raw is None:
        return ""
    s = unicodedata.normalize("NFKC", str(raw))
    s = s.replace("\t", " ").replace("\n", " ").replace("\r", " ")
    out: list[str] = []
    prev_emoji = False
    for ch in s:
        cp = ord(ch)
        cat = unicodedata.category(ch)
        # Buang semua karakter kontrol/format (Cc, Cf termasuk bidi override & zero-width),
        # surrogate, private-use, unassigned, dan variation selector emoji.
        if cat[0] == "C" or cp in (0xFE0E, 0xFE0F):
            continue
        if is_emoji(ch):
            if not allow_emoji:
                continue
            if prev_emoji:
                # Batasi emoji beruntun berlebihan menjadi maksimal satu.
                continue
            prev_emoji = True
        else:
            prev_emoji = False
        out.append(ch)
    s = "".join(out)
    s = " ".join(s.split())
    s = re.sub(r"(?:\s*·\s*){2,}", " · ", s)
    # Tidak pernah diawali tanda "-" agar aman sebagai argumen CLI clap tanpa shell.
    s = s.strip(" ·•-–—:_|")
    if max_len > 0 and len(s) > max_len:
        s = s[:max_len].rstrip(" ·")
    return s


def is_task_banner(s: Any) -> bool:
    if not s:
        return False
    return bool(TASK_BANNER_RE.match(str(s)))


def slot_fallback(labels: dict[str, Any], address: str, max_len: int) -> str:
    raw_slot = labels.get("harness.slot")
    slot_str = clean_label(raw_slot, 16) if raw_slot is not None else ""
    digits = re.sub(r"\D", "", slot_str)
    if digits:
        return f"W{int(digits)}"
    if slot_str:
        return clean_label(f"W{slot_str}", max_len)
    addr = clean_label(address, 20)
    return clean_label(f"worker-{addr or 'tanpa-slot'}", max_len)


def coordinator_alias(labels: dict[str, Any], address: str, cfg: dict[str, Any]) -> str:
    max_len = int(cfg.get("max_label_length", 32))
    alias = clean_label(labels.get("harness.alias"), max_len)
    if alias and not is_task_banner(alias):
        return alias
    fb = cfg.get("coordinator_fallback", "coordinator")
    if fb == "address":
        base = address
    elif fb == "name":
        base = labels.get("harness.name") or labels.get("name") or "coordinator"
    else:
        base = str(fb or "coordinator")
    out = clean_label(base, max_len)
    return out or "coordinator"


def worker_alias(labels: dict[str, Any], address: str, cfg: dict[str, Any]) -> str:
    max_len = int(cfg.get("max_label_length", 32))
    style = cfg.get("worker_style", "name_or_slot")
    raw_name = labels.get("harness.name")
    hname = clean_label(raw_name, max_len) if raw_name is not None else ""
    if not hname or is_task_banner(hname):
        hname = ""

    if style == "slot":
        base = slot_fallback(labels, address, max_len)
    elif style == "task_short":
        if hname:
            base = hname
        else:
            raw_task = str(labels.get("harness.task") or "")
            task_wo_banner = TASK_BANNER_PREFIX_RE.sub("", raw_task)
            base = clean_label(task_wo_banner, max_len)
            if not base or is_task_banner(base):
                base = slot_fallback(labels, address, max_len)
    else:  # name_or_slot
        base = hname if hname else slot_fallback(labels, address, max_len)

    return clean_label(base, max_len) or slot_fallback(labels, address, max_len)


def alias_for_labels(labels: dict[str, Any], address: str, cfg: dict[str, Any]) -> str:
    role = labels.get("harness.role")
    if role == "coordinator":
        return coordinator_alias(labels, address, cfg)
    if role == "worker":
        return worker_alias(labels, address, cfg)
    return ""


def to_agent_name(base: str, max_len: int = AGENT_NAME_MAX) -> str:
    """Konversi ke pola resmi Herdr: ^[a-z][a-z0-9_-]{0,31}$."""
    max_len = max(1, min(int(max_len), AGENT_NAME_MAX))
    s = unicodedata.normalize("NFKC", str(base or "")).lower()
    s = s.replace("·", "-")
    s = re.sub(r"[^a-z0-9_-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    s = re.sub(r"^[^a-z]+", "", s)
    s = s[:max_len]
    return s or "w"


def dedup_value(
    base: str,
    is_taken: Any,
    max_len: int,
    make_candidate: Any = None,
) -> str:
    """Tambahkan akhiran deterministik -2, -3, ... bila sudah dipakai."""
    if make_candidate is None:
        def make_candidate(s: str) -> str:
            return clean_label(s, max_len) or "w"
    cand = make_candidate(base)
    if not is_taken(cand):
        return cand
    n = 2
    while True:
        suffix = f"-{n}"
        keep = max(1, max_len - len(suffix))
        trimmed = base[:keep].rstrip(" ·")
        cand = make_candidate(trimmed + suffix)
        if not is_taken(cand):
            return cand
        n += 1


def truncate_utf16(s: str, max_units: int) -> str:
    units = 0
    out: list[str] = []
    for ch in s:
        u = len(ch.encode("utf-16-le")) // 2
        if units + u > max_units:
            break
        units += u
        out.append(ch)
    return "".join(out)


def predict_telegram_topic_name(
    ws_label: str | None,
    ws_id: str | None,
    agent_name: str | None,
    tab_label: str | None,
    kind: str = "agent",
    max_topic_length: int = TELEGRAM_TOPIC_MAX_UTF16,
) -> str:
    """Replika persis Agent.Label() (agent.go:125-144) + DisplayName (status.go:84-90)
    + truncateName (format.go:88-101, gateway.go:22)."""
    ws = (ws_label or "").strip() or (ws_id or "").strip()
    who = (agent_name or "").strip() or (tab_label or "").strip() or (kind or "").strip()
    if not ws:
        label = who
    elif not who:
        label = ws
    else:
        label = f"{ws} · {who}"
    label = label[:128]  # displayNameMaxRunes = 128 (rune)
    out = truncate_utf16(label, TELEGRAM_TOPIC_MAX_UTF16)
    if max_topic_length < TELEGRAM_TOPIC_MAX_UTF16 and len(out) > max_topic_length:
        out = out[:max_topic_length].rstrip(" ·")
    return out or "agent"


# ---------------------------------------------------------------------------
# Runner CLI (hc, herdr-app, herdr)
# ---------------------------------------------------------------------------


class Runner:
    def __init__(
        self,
        herdr_bin: str = "herdr",
        hc_bin: str = "hc",
        herdr_app_bin: str = "herdr-app",
        herdr_session: str | None = None,
        timeout: int = 15,
    ):
        self.herdr_bin = herdr_bin
        self.hc_bin = hc_bin
        self.herdr_app_bin = herdr_app_bin
        self.herdr_session = herdr_session
        self.timeout = timeout
        self._hc_cache: dict[str, dict[str, Any] | None] = {}
        self._spaces_cache: dict[str, dict[str, Any]] | None = None

    def reset_cache(self) -> None:
        self._hc_cache.clear()
        self._spaces_cache = None

    def _exec(self, argv: list[str], timeout: int | None = None) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise BridgeError(f"Binary tidak ditemukan: {argv[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BridgeError(f"Perintah timeout ({timeout or self.timeout}s): {argv[:3]}") from exc
        return proc.returncode, proc.stdout, proc.stderr

    @staticmethod
    def _parse_json_output(stdout: str, argv: list[str]) -> dict[str, Any]:
        text = stdout.strip()
        candidates = [text] if text else []
        if text:
            candidates.extend(line for line in reversed(text.splitlines()) if line.strip().startswith("{"))
        for c in candidates:
            try:
                obj = json.loads(c)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
        raise BridgeError(f"Output JSON tidak valid dari {' '.join(argv[:4])}")

    def herdr(self, args: list[str], timeout: int | None = None) -> dict[str, Any]:
        argv = [self.herdr_bin]
        if self.herdr_session:
            argv += ["--session", self.herdr_session]
        argv += args
        rc, out, err = self._exec(argv, timeout=timeout)
        try:
            obj = self._parse_json_output(out or err, argv)
        except BridgeError:
            if rc != 0:
                raise HerdrCliError(str(rc), mask_secrets((err or out).strip())[:400])
            raise
        if isinstance(obj.get("error"), dict):
            e = obj["error"]
            raise HerdrCliError(str(e.get("code", "error")), str(e.get("message", "")))
        if rc != 0:
            raise HerdrCliError(str(rc), mask_secrets((err or out).strip())[:400])
        res = obj.get("result", obj)
        return res if isinstance(res, dict) else {"value": res}

    def herdr_mutate(self, args: list[str]) -> dict[str, Any]:
        return self.herdr(args, timeout=20)

    def hc_raw(self, args: list[str]) -> Any:
        argv = [self.hc_bin] + args
        rc, out, err = self._exec(argv)
        if rc != 0:
            raise BridgeError(f"hc {' '.join(args[:2])} gagal (rc={rc}): {mask_secrets(err or out)[:200]}")
        return self._parse_json_output(out, argv)

    def hc_get(self, address: str) -> dict[str, Any] | None:
        if address in self._hc_cache:
            return self._hc_cache[address]
        try:
            data = self.hc_raw(["get", address])
            if isinstance(data, dict) and isinstance(data.get("terminal"), dict):
                data = data["terminal"]
            elif isinstance(data, dict) and isinstance(data.get("result"), dict):
                data = data["result"]
            if not isinstance(data, dict):
                data = None
        except BridgeError:
            data = None
        self._hc_cache[address] = data
        return data

    def hc_live_terminals(self) -> list[dict[str, Any]]:
        data = self.hc_raw(["ls", "--json"])
        items = data.get("terminals", []) if isinstance(data, dict) else []
        live_addrs = [
            str(t.get("address"))
            for t in items
            if isinstance(t, dict) and t.get("address") and t.get("state", "live") == "live"
        ]
        result: list[dict[str, Any]] = []
        for addr in live_addrs:
            full = self.hc_get(addr)
            if full is not None:
                result.append(full)
        return result

    def herdr_app_spaces(self) -> dict[str, dict[str, Any]]:
        if self._spaces_cache is not None:
            return self._spaces_cache
        spaces: dict[str, dict[str, Any]] = {}
        try:
            argv = [self.herdr_app_bin, "ls"]
            rc, out, _ = self._exec(argv)
            if rc == 0:
                obj = json.loads(out)
                for s in obj.get("spaces", []):
                    if isinstance(s, dict) and s.get("id"):
                        spaces[str(s["id"])] = {
                            "name": str(s.get("name") or ""),
                            "tabs": {
                                str(t["id"]): str(t.get("name") or "")
                                for t in s.get("tabs", [])
                                if isinstance(t, dict) and t.get("id")
                            },
                        }
        except (BridgeError, ValueError, OSError):
            spaces = {}
        self._spaces_cache = spaces
        return spaces


# ---------------------------------------------------------------------------
# Plugin Telegram resmi (hanya action resmi read-only/status & resync opsional)
# ---------------------------------------------------------------------------


def plugin_config_dir(herdr_bin: str = "herdr") -> Path:
    return PLUGIN_CONFIG_DIR_DEFAULT


def plugin_config_exists(plugin_cfg_dir: Path | None = None) -> bool:
    d = plugin_cfg_dir or plugin_config_dir()
    return (d / "config.json").is_file()


def mask_log_entries(logs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    masked = []
    for entry in logs:
        masked.append(
            {
                "log_id": entry.get("log_id"),
                "action_id": entry.get("action_id") or entry.get("event"),
                "status": entry.get("status"),
                "exit_code": entry.get("exit_code"),
                "stdout": mask_secrets(entry.get("stdout", "")).strip(),
                "stderr": mask_secrets(entry.get("stderr", "")).strip(),
            }
        )
    return masked


def invoke_official_action(
    runner: Runner, action: str, wait_seconds: float = 8.0
) -> dict[str, Any]:
    if action not in ("status", "doctor", "resync"):
        raise BridgeError(f"Action plugin '{action}' tidak diizinkan bridge ini.")
    res = runner.herdr(["plugin", "action", "invoke", f"{PLUGIN_ID}.{action}"], timeout=25)
    log_obj = res.get("log") if isinstance(res.get("log"), dict) else {}
    log_id = log_obj.get("log_id") or res.get("log_id")
    found: dict[str, Any] | None = None
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        lst = runner.herdr(
            ["plugin", "log", "list", "--plugin", PLUGIN_ID, "--limit", "30"]
        )
        logs = lst.get("logs", []) if isinstance(lst, dict) else []
        for entry in logs:
            if isinstance(entry, dict) and entry.get("log_id") == log_id:
                st = str(entry.get("status", ""))
                if st and st != "running":
                    found = entry
                    break
        if found is not None or time.monotonic() >= deadline:
            break
        time.sleep(0.4)
    masked = mask_log_entries([found] if found else [])
    entry = masked[0] if masked else {"log_id": log_id, "status": "unknown"}
    stdout_text = entry.get("stdout", "")
    return {
        "action": action,
        "log_id": log_id,
        "status": entry.get("status", "pending"),
        "stdout": stdout_text,
        "stderr": entry.get("stderr", ""),
        "daemon_running": bool(stdout_text.startswith("daemon ") and "not running" not in stdout_text),
        "config_exists": plugin_config_exists(),
    }


# ---------------------------------------------------------------------------
# Mesin sinkronisasi
# ---------------------------------------------------------------------------


def casefold_key(s: Any) -> str:
    return str(s or "").strip().casefold()


class SyncEngine:
    def __init__(self, runner: Runner, config: dict[str, Any], mappings: dict[str, Any]):
        self.runner = runner
        self.cfg = config
        self.mappings = mappings

    def read_tui_state(self) -> dict[str, Any]:
        tabs = self.runner.herdr(["tab", "list"]).get("tabs", [])
        agents = self.runner.herdr(["agent", "list"]).get("agents", [])
        workspaces = self.runner.herdr(["workspace", "list"]).get("workspaces", [])
        panes: list[dict[str, Any]] = []
        if self.cfg.get("sync_pane_label"):
            panes = self.runner.herdr(["pane", "list"]).get("panes", [])
        return {"tabs": tabs, "agents": agents, "workspaces": workspaces, "panes": panes}

    def compute_source_aliases(self) -> list[dict[str, Any]]:
        """Daftar semua terminal harness koordinator/worker live di herdr-app beserta aliasnya."""
        self.runner.reset_cache()
        terms = self.runner.hc_live_terminals()
        rows = []
        for t in terms:
            labels = t.get("labels") or {}
            role = labels.get("harness.role")
            if role not in ("coordinator", "worker") or t.get("state", "live") != "live":
                continue
            addr = str(t.get("address") or "")
            alias = alias_for_labels(labels, addr, self.cfg)
            rows.append(
                {
                    "terminal": addr,
                    "role": role,
                    "slot": labels.get("harness.slot"),
                    "harness_alias": labels.get("harness.alias"),
                    "harness_name": labels.get("harness.name"),
                    "harness_space": labels.get("harness.space") or labels.get("herdr.space"),
                    "desired_alias": alias,
                }
            )
        rows.sort(key=lambda r: (0 if r["role"] == "coordinator" else 1, r["terminal"]))
        return rows

    def build_plan(self, dry_run: bool = True) -> dict[str, Any]:
        self.runner.reset_cache()
        state = self.read_tui_state()
        tabs: list[dict[str, Any]] = state["tabs"]
        agents: list[dict[str, Any]] = state["agents"]
        workspaces: list[dict[str, Any]] = state["workspaces"]
        panes: list[dict[str, Any]] = state["panes"]

        tabs_by_id = {str(t.get("tab_id")): t for t in tabs if t.get("tab_id")}
        ws_by_id = {str(w.get("workspace_id")): w for w in workspaces if w.get("workspace_id")}
        agents_by_pane = {str(a.get("pane_id")): a for a in agents if a.get("pane_id")}
        agents_by_tab: dict[str, list[dict[str, Any]]] = {}
        agents_by_name: dict[str, list[dict[str, Any]]] = {}
        for a in agents:
            if a.get("tab_id"):
                agents_by_tab.setdefault(str(a["tab_id"]), []).append(a)
            if a.get("name"):
                agents_by_name.setdefault(str(a["name"]), []).append(a)

        # Kumpulkan sumber dari herdr-app (koordinator + worker live).
        hc_terms: dict[str, dict[str, Any]] = {}
        for t in self.runner.hc_live_terminals():
            if t.get("address"):
                hc_terms[str(t["address"])] = t

        spaces = self.runner.herdr_app_spaces()
        bindings = self.mappings.get("bindings", [])
        forbid_tabs = {str(x) for x in (self.cfg.get("forbid_tab_ids") or [])}

        # Pass 1: validasi & resolve sumber untuk tiap binding aktif.
        sourced: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        seen_binding_ids: set[str] = set()

        for idx, b in enumerate(bindings):
            if not isinstance(b, dict):
                skipped.append({"binding_id": f"#{idx}", "reason": "entri binding bukan objek JSON"})
                continue
            bid = str(b.get("id") or f"binding-{idx + 1}")
            if bid in seen_binding_ids:
                skipped.append({"binding_id": bid, "reason": "id binding duplikat di mappings.json"})
                continue
            seen_binding_ids.add(bid)
            if b.get("enabled", True) is False:
                skipped.append({"binding_id": bid, "status": "disabled", "reason": "enabled=false"})
                continue

            src = b.get("source") or {}
            target = b.get("target") or {}
            if not isinstance(src, dict) or not isinstance(target, dict):
                skipped.append({"binding_id": bid, "reason": "source/target harus objek JSON"})
                continue

            src_term: dict[str, Any] | None = None
            src_desc = ""
            if src.get("terminal"):
                addr = str(src["terminal"])
                src_desc = f"terminal:{addr}"
                src_term = hc_terms.get(addr) or self.runner.hc_get(addr)
            else:
                role = src.get("role")
                slot = src.get("slot")
                space = src.get("space")
                candidates = []
                for t in hc_terms.values():
                    lb = t.get("labels") or {}
                    if role and lb.get("harness.role") != role:
                        continue
                    if slot is not None and str(lb.get("harness.slot")) != str(slot):
                        continue
                    if space and str(lb.get("harness.space") or lb.get("herdr.space")) != str(space):
                        continue
                    if t.get("state", "live") == "live" and lb.get("harness.role") in ("coordinator", "worker"):
                        candidates.append(t)
                candidates.sort(key=lambda t: str(t.get("address") or ""))
                src_desc = f"selector:{src}"
                src_term = candidates[0] if candidates else None

            if not src_term:
                skipped.append(
                    {"binding_id": bid, "source": src_desc, "reason": "terminal/sumber herdr-app tidak ditemukan"}
                )
                continue
            if src_term.get("state", "live") != "live":
                skipped.append(
                    {"binding_id": bid, "source": src_desc, "reason": f"terminal herdr-app state={src_term.get('state')}, bukan live"}
                )
                continue
            labels = src_term.get("labels") or {}
            role = labels.get("harness.role")
            if role not in ("coordinator", "worker"):
                skipped.append(
                    {
                        "binding_id": bid,
                        "source": src_desc,
                        "reason": f"terminal tidak berlabel harness.role koordinator/worker (role={role!r}); ditolak",
                    }
                )
                continue
            addr = str(src_term.get("address") or "")
            sort_key = (0 if role == "coordinator" else 1, addr, bid)
            sourced.append(
                {
                    "binding": b,
                    "binding_id": bid,
                    "source_desc": src_desc,
                    "source_terminal": addr,
                    "role": role,
                    "labels": labels,
                    "target": target,
                    "sort_key": sort_key,
                }
            )

        sourced.sort(key=lambda item: item["sort_key"])

        # Pass 2: resolve target TUI, klaim eksklusif, dan hitung alias dasar.
        resolved: list[dict[str, Any]] = []
        claimed_tabs: dict[str, str] = {}
        claimed_agent_panes: dict[str, str] = {}

        for item in sourced:
            b = item["binding"]
            target = item["target"]
            bid = item["binding_id"]
            apply_mode = str(b.get("apply_mode") or self.cfg.get("apply_mode", "tab"))
            if apply_mode not in ("tab", "agent"):
                skipped.append({"binding_id": bid, "reason": f"apply_mode tidak valid: {apply_mode}"})
                continue

            override = b.get("alias_override")
            base_alias = clean_label(override, self.cfg["max_label_length"]) if override else ""
            if base_alias and is_task_banner(base_alias):
                base_alias = ""
            if not base_alias:
                base_alias = alias_for_labels(item["labels"], item["source_terminal"], self.cfg)
            if not base_alias:
                skipped.append({"binding_id": bid, "reason": "alias kosong setelah dibersihkan"})
                continue

            tab_id: str | None = None
            pane_id: str | None = None
            ws_id: str | None = None
            agent: dict[str, Any] | None = None

            if target.get("tab_id"):
                tab_id = str(target["tab_id"])
                if tab_id in forbid_tabs:
                    skipped.append({"binding_id": bid, "reason": f"tab {tab_id} ada di forbid_tab_ids config"})
                    continue
                if tab_id not in tabs_by_id:
                    skipped.append({"binding_id": bid, "reason": f"tab TUI {tab_id} tidak ditemukan (tidak mengarang tab baru)"})
                    continue
                ws_id = str(tabs_by_id[tab_id].get("workspace_id") or "")
                tab_agents = agents_by_tab.get(tab_id, [])
                if apply_mode == "tab" and len(tab_agents) > 1 and not b.get("allow_multi_agent_tab"):
                    skipped.append(
                        {
                            "binding_id": bid,
                            "reason": f"tab {tab_id} memiliki {len(tab_agents)} agen TUI live; petakan per agen via pane_id/agent_name agar nama tidak kembar",
                        }
                    )
                    continue
                agent = tab_agents[0] if tab_agents else None
                pane_id = str(agent.get("pane_id")) if agent else None
            elif target.get("agent_name"):
                aname = str(target["agent_name"])
                matches = agents_by_name.get(aname, [])
                if not matches:
                    skipped.append({"binding_id": bid, "reason": f"agen TUI '{aname}' tidak ditemukan di agent.list (belum live)"})
                    continue
                if len(matches) > 1:
                    skipped.append({"binding_id": bid, "reason": f"agen TUI '{aname}' ambigu ({len(matches)} cocok)"})
                    continue
                agent = matches[0]
                pane_id = str(agent.get("pane_id"))
                tab_id = str(agent.get("tab_id")) if agent.get("tab_id") else None
                ws_id = str(agent.get("workspace_id") or (tabs_by_id.get(tab_id or "", {}).get("workspace_id") if tab_id else "") or "")
            elif target.get("pane_id"):
                req_pane = str(target["pane_id"])
                pane_id = req_pane
                agent = agents_by_pane.get(req_pane)
                if not agent:
                    # Pagar pengaman utama: pane tanpa agen TUI live di agent.list DILARANG diubah.
                    skipped.append(
                        {
                            "binding_id": bid,
                            "reason": f"pane {req_pane} tidak memiliki agen TUI live di agent.list (bukan agen / shell biasa / setup-pane); ditolak demi keamanan",
                        }
                    )
                    continue
                tab_id = str(agent.get("tab_id")) if agent.get("tab_id") else None
                ws_id = str(agent.get("workspace_id") or (tabs_by_id.get(tab_id or "", {}).get("workspace_id") if tab_id else "") or "")
            else:
                skipped.append({"binding_id": bid, "reason": "target harus berisi salah satu: tab_id, agent_name, atau pane_id"})
                continue

            if apply_mode == "tab":
                if not tab_id or tab_id not in tabs_by_id:
                    skipped.append({"binding_id": bid, "reason": f"tab TUI {tab_id} untuk target tidak ditemukan"})
                    continue
                if tab_id in claimed_tabs:
                    skipped.append(
                        {"binding_id": bid, "reason": f"konflik: tab {tab_id} sudah diklaim binding '{claimed_tabs[tab_id]}'"}
                    )
                    continue
                claimed_tabs[tab_id] = bid
            else:  # apply_mode == "agent"
                if not agent or not pane_id:
                    skipped.append({"binding_id": bid, "reason": "apply_mode='agent' membutuhkan agen TUI yang sedang live di agent.list"})
                    continue
                if pane_id in claimed_agent_panes:
                    skipped.append(
                        {"binding_id": bid, "reason": f"konflik: agen di pane {pane_id} sudah diklaim binding '{claimed_agent_panes[pane_id]}'"}
                    )
                    continue
                claimed_agent_panes[pane_id] = bid

            if not ws_id:
                skipped.append({"binding_id": bid, "reason": "workspace_id target tidak dapat ditentukan"})
                continue

            # Label workspace yang diinginkan untuk prefix "<ws> · <alias>".
            ws_opt = b.get("workspace_label", self.cfg.get("default_workspace_label", "auto"))
            desired_ws_label: str | None
            if ws_opt is None or str(ws_opt) == "keep" or self.cfg.get("workspace_label_mode") == "keep":
                desired_ws_label = None
            elif str(ws_opt) == "auto":
                space_id = str(item["labels"].get("harness.space") or item["labels"].get("herdr.space") or "")
                sp_name = (spaces.get(space_id) or {}).get("name", "")
                if not sp_name:
                    where = str(item["labels"].get("where") or "")
                    sp_name = where.split(" / ")[0] if " / " in where else ""
                desired_ws_label = clean_label(sp_name, self.cfg["max_label_length"]) or None
            else:
                desired_ws_label = clean_label(ws_opt, self.cfg["max_label_length"]) or None

            resolved.append(
                {
                    **item,
                    "apply_mode": apply_mode,
                    "base_alias": base_alias,
                    "tab_id": tab_id,
                    "pane_id": pane_id,
                    "ws_id": ws_id,
                    "agent": agent,
                    "desired_ws_label": desired_ws_label,
                }
            )

        # Himpunan target terkelola (dikecualikan dari benih duplikasi agar idempoten!).
        target_tab_ids = {r["tab_id"] for r in resolved if r.get("tab_id")}
        target_pane_ids_all = {
            str(r["agent"]["pane_id"]) for r in resolved if r.get("agent") and r["agent"].get("pane_id")
        }
        # Untuk mode tab, pane yang tab-nya diklaim binding juga dianggap terkelola saat clear_agent_name.
        for r in resolved:
            if r["apply_mode"] == "tab" and r.get("agent"):
                target_pane_ids_all.add(str(r["agent"]["pane_id"]))

        # Benih nama yang sudah dipakai entitas NON-target (agar tidak menabrak orang lain).
        used_ws_labels: dict[str, set[str]] = {}
        for t in tabs:
            wid = str(t.get("workspace_id") or "")
            tid = str(t.get("tab_id") or "")
            used_ws_labels.setdefault(wid, set())
            if tid not in target_tab_ids and t.get("label"):
                used_ws_labels[wid].add(casefold_key(t.get("label")))
        for a in agents:
            wid = str(a.get("workspace_id") or "")
            apid = str(a.get("pane_id") or "")
            tid = str(a.get("tab_id") or "")
            used_ws_labels.setdefault(wid, set())
            if apid not in target_pane_ids_all and tid not in target_tab_ids:
                tlabel = (tabs_by_id.get(tid) or {}).get("label") or ""
                who_unmanaged = a.get("name") or tlabel or a.get("agent") or ""
                if who_unmanaged:
                    used_ws_labels[wid].add(casefold_key(who_unmanaged))

        used_agent_names: set[str] = set()
        for a in agents:
            apid = str(a.get("pane_id") or "")
            if apid not in target_pane_ids_all and a.get("name"):
                used_agent_names.add(casefold_key(a["name"]))

        # Deteksi konflik label workspace per workspace.
        ws_proposals: dict[str, set[str]] = {}
        for r in resolved:
            if r["desired_ws_label"]:
                ws_proposals.setdefault(r["ws_id"], set()).add(r["desired_ws_label"])
        ws_conflicts: set[str] = set()
        for wid, props in ws_proposals.items():
            if len(props) > 1:
                ws_conflicts.add(wid)

        ops: list[dict[str, Any]] = []
        items: list[dict[str, Any]] = []
        warnings: list[str] = []

        for r in resolved:
            bid = r["binding_id"]
            wid = r["ws_id"]
            tid = r["tab_id"]
            agent = r["agent"]
            apply_mode = r["apply_mode"]
            current_tab_label = str((tabs_by_id.get(tid or "") or {}).get("label") or "")
            current_agent_name = str((agent or {}).get("name") or "")
            current_ws_label = str((ws_by_id.get(wid) or {}).get("label") or "")

            # 1) Tentukan nama agent (bila mode agent) dengan dedup global nama agen.
            desired_agent_name: str | None = None
            if apply_mode == "agent":
                base_an = to_agent_name(r["base_alias"], AGENT_NAME_MAX)

                def an_taken(c: str) -> bool:
                    return casefold_key(c) in used_agent_names

                desired_agent_name = dedup_value(
                    base_an,
                    an_taken,
                    AGENT_NAME_MAX,
                    make_candidate=lambda s: to_agent_name(s, AGENT_NAME_MAX)[:AGENT_NAME_MAX],
                )
                # Pastikan kandidat selalu cocok pola ^[a-z][a-z0-9_-]{0,31}$ setelah suffix.
                if not AGENT_NAME_RE.match(desired_agent_name):
                    desired_agent_name = to_agent_name(desired_agent_name, AGENT_NAME_MAX)
                used_agent_names.add(casefold_key(desired_agent_name))

            # 2) Tentukan label tab dengan dedup lokal di workspace.
            if apply_mode == "tab":
                pool = used_ws_labels.setdefault(wid, set())

                def tab_taken(c: str) -> bool:
                    return casefold_key(c) in pool

                desired_tab_label = dedup_value(
                    r["base_alias"], tab_taken, self.cfg["max_label_length"]
                )
                pool.add(casefold_key(desired_tab_label))
            else:
                desired_tab_label = current_tab_label

            # 3) Susun operasi perubahan state.
            item_ops_before = len(ops)
            ws_label_after = current_ws_label
            if r["desired_ws_label"]:
                if wid in ws_conflicts:
                    warnings.append(
                        f"Konflik workspace_label pada workspace {wid} antar binding ({sorted(ws_proposals[wid])}); label workspace dipertahankan."
                    )
                else:
                    mode_ws = self.cfg.get("workspace_label_mode", "managed_only")
                    ws_agents = [a for a in agents if str(a.get("workspace_id") or "") == wid]
                    unmanaged = [
                        a for a in ws_agents
                        if str(a.get("pane_id")) not in target_pane_ids_all
                    ]
                    if mode_ws == "managed_only" and unmanaged:
                        warnings.append(
                            f"Workspace {wid} berisi {len(unmanaged)} agen TUI non-target; label workspace '{current_ws_label}' dipertahankan (mode managed_only)."
                        )
                    elif current_ws_label != r["desired_ws_label"]:
                        ops.append(
                            {
                                "key": f"workspace:{wid}",
                                "kind": "workspace",
                                "id": wid,
                                "old": current_ws_label,
                                "new": r["desired_ws_label"],
                                "binding_id": bid,
                                "args": ["workspace", "rename", wid, r["desired_ws_label"]],
                            }
                        )
                        ws_label_after = r["desired_ws_label"]

            if apply_mode == "tab":
                if current_tab_label != desired_tab_label:
                    ops.append(
                        {
                            "key": f"tab:{tid}",
                            "kind": "tab",
                            "id": tid,
                            "old": current_tab_label,
                            "new": desired_tab_label,
                            "binding_id": bid,
                            "args": ["tab", "rename", str(tid), desired_tab_label],
                        }
                    )
                clear_agent = bool(self.cfg.get("clear_agent_name", True)) and b_clear_allowed(r)
                if clear_agent and agent and current_agent_name:
                    apid = str(agent["pane_id"])
                    if not any(o["kind"] == "agent_name" and o["id"] == apid for o in ops):
                        ops.append(
                            {
                                "key": f"agent:{apid}",
                                "kind": "agent_name",
                                "id": apid,
                                "terminal_id": agent.get("terminal_id"),
                                "old": current_agent_name,
                                "new": "",
                                "clear": True,
                                "binding_id": bid,
                                "args": ["agent", "rename", apid, "--clear"],
                            }
                        )
                who_after = (
                    desired_tab_label
                    if (not agent or not current_agent_name or (clear_agent and current_agent_name))
                    else current_agent_name
                )
                kind_for_topic = str((agent or {}).get("agent") or "agent")
            else:
                apid = str(agent["pane_id"]) if agent else ""
                if agent and current_agent_name != desired_agent_name:
                    ops.append(
                        {
                            "key": f"agent:{apid}",
                            "kind": "agent_name",
                            "id": apid,
                            "terminal_id": agent.get("terminal_id"),
                            "old": current_agent_name,
                            "new": desired_agent_name or "",
                            "clear": False,
                            "binding_id": bid,
                            "args": ["agent", "rename", apid, str(desired_agent_name)],
                        }
                    )
                who_after = desired_agent_name or current_agent_name
                kind_for_topic = str((agent or {}).get("agent") or "agent")

            if self.cfg.get("sync_pane_label"):
                pane_obj = None
                if agent and agent.get("pane_id"):
                    for p in panes:
                        if str(p.get("pane_id")) == str(agent["pane_id"]):
                            pane_obj = p
                            break
                if pane_obj is None and r.get("pane_id"):
                    for p in panes:
                        if str(p.get("pane_id")) == str(r["pane_id"]):
                            pane_obj = p
                            break
                if pane_obj is not None:
                    pid = str(pane_obj["pane_id"])
                    cur_pane_label = str(pane_obj.get("label") or "")
                    label_for_pane = desired_tab_label if apply_mode == "tab" else (desired_agent_name or r["base_alias"])
                    if cur_pane_label != label_for_pane and not any(o["key"] == f"pane:{pid}" for o in ops):
                        ops.append(
                            {
                                "key": f"pane:{pid}",
                                "kind": "pane",
                                "id": pid,
                                "old": cur_pane_label,
                                "new": label_for_pane,
                                "binding_id": bid,
                                "args": ["pane", "rename", pid, label_for_pane],
                            }
                        )

            new_ops_count = len(ops) - item_ops_before
            items.append(
                {
                    "binding_id": bid,
                    "status": "ok" if new_ops_count > 0 else "noop",
                    "source_terminal": r["source_terminal"],
                    "role": r["role"],
                    "harness_alias": r["labels"].get("harness.alias"),
                    "harness_name": r["labels"].get("harness.name"),
                    "base_alias": r["base_alias"],
                    "apply_mode": apply_mode,
                    "target": r["target"],
                    "tab_id": tid,
                    "pane_id": (agent or {}).get("pane_id") or r.get("pane_id"),
                    "workspace_id": wid,
                    "current_tab_label": current_tab_label,
                    "desired_tab_label": desired_tab_label,
                    "current_agent_name": current_agent_name,
                    "desired_agent_name": desired_agent_name if apply_mode == "agent" else ("" if (clear_agent_effective(agent, self.cfg, r) and current_agent_name) else current_agent_name),
                    "current_ws_label": current_ws_label,
                    "workspace_label_after": ws_label_after,
                    "predicted_topic_title": "",  # diisi tepat di bawah dari state akhir rencana
                    "planned_ops": new_ops_count,
                }
            )

        # Perbaiki prediksi topik yang memperhitungkan state workspace akhir lintas binding:
        # hitung ulang dengan nilai akhir yang direncanakan.
        final_agent_name_by_pane: dict[str, str] = {}
        final_tab_label_by_id: dict[str, str] = {tid: str(t.get("label") or "") for tid, t in tabs_by_id.items()}
        final_ws_label_by_id: dict[str, str] = {wid: str(w.get("label") or "") for wid, w in ws_by_id.items()}
        for o in ops:
            if o["kind"] == "workspace":
                final_ws_label_by_id[o["id"]] = o["new"]
            elif o["kind"] == "tab":
                final_tab_label_by_id[o["id"]] = o["new"]
            elif o["kind"] == "agent_name":
                final_agent_name_by_pane[o["id"]] = "" if o.get("clear") else str(o["new"])

        for it in items:
            apid = it.get("pane_id")
            tid = it.get("tab_id")
            wid = it["workspace_id"]
            ag = agents_by_pane.get(str(apid)) if apid else None
            ag_name = final_agent_name_by_pane.get(str(apid), (ag or {}).get("name") or "") if ag else ""
            ag_tab = final_tab_label_by_id.get(str(tid), it["current_tab_label"]) if tid else ""
            ag_kind = (ag or {}).get("agent") or "agent"
            it["predicted_topic_title"] = predict_telegram_topic_name(
                final_ws_label_by_id.get(wid, it["current_ws_label"]),
                wid,
                ag_name,
                ag_tab,
                str(ag_kind),
            )

        all_items = items + [
            {
                "binding_id": s.get("binding_id"),
                "status": s.get("status", "skipped"),
                "reason": s.get("reason", ""),
            }
            for s in skipped
        ]
        return {
            "dry_run": dry_run,
            "changes": len(ops),
            "ops": ops,
            "items": all_items,
            "warnings": warnings,
            "tui_session": self.runner.herdr_session or "default",
            "config": {
                "worker_style": self.cfg["worker_style"],
                "apply_mode": self.cfg["apply_mode"],
                "clear_agent_name": self.cfg["clear_agent_name"],
                "workspace_label_mode": self.cfg["workspace_label_mode"],
                "max_label_length": self.cfg["max_label_length"],
            },
        }

    def apply_ops(self, ops: list[dict[str, Any]], state_dir: Path) -> dict[str, Any]:
        applied: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        snap_path = state_dir / "snapshots" / "latest.json"
        snap = load_json_file(
            snap_path,
            {"version": 1, "created_at": now_iso(), "entries": {}},
            strict=True,
        )
        snap.setdefault("entries", {})

        failed_bindings: set[Any] = set()
        skipped_due_to_failure: list[dict[str, Any]] = []
        for op in ops:
            entry = dict(op)
            bid = op.get("binding_id")
            if bid is not None and bid in failed_bindings:
                entry["status"] = "skipped_due_to_binding_failure"
                entry["error"] = "dilewati karena operasi lain pada binding yang sama gagal"
                skipped_due_to_failure.append(entry)
                continue
            try:
                self.runner.herdr_mutate(list(op["args"]))
            except BridgeError as exc:
                entry["status"] = "failed"
                entry["error"] = mask_secrets(str(exc))
                failed.append(entry)
                if bid is not None:
                    failed_bindings.add(bid)
                continue

            key = op["key"]
            if key in snap["entries"]:
                prev = snap["entries"][key]
                prev["new"] = op["new"]
                prev["updated_at"] = now_iso()
                prev["binding_id"] = op.get("binding_id")
            else:
                snap["entries"][key] = {
                    "key": key,
                    "kind": op["kind"],
                    "id": op["id"],
                    "terminal_id": op.get("terminal_id"),
                    "old": op["old"],
                    "new": op["new"],
                    "binding_id": op.get("binding_id"),
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                }
            snap["updated_at"] = now_iso()
            atomic_write_json(snap_path, snap)
            entry["status"] = "applied"
            applied.append(entry)

        return {
            "applied_count": len(applied),
            "failed_count": len(failed),
            "applied": applied,
            "failed": failed,
            "skipped_due_to_failure": skipped_due_to_failure,
            "snapshot_path": str(snap_path) if applied else None,
        }


def b_clear_allowed(r: dict[str, Any]) -> bool:
    b = r.get("binding") or {}
    return bool(b.get("clear_agent_name", True))


def clear_agent_effective(agent: dict[str, Any] | None, cfg: dict[str, Any], r: dict[str, Any]) -> bool:
    return bool(cfg.get("clear_agent_name", True)) and b_clear_allowed(r) and bool(agent)


# ---------------------------------------------------------------------------
# Locking, Snapshot & Rollback
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def exclusive_lock(state_dir: Path, name: str = "apply.lock"):
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = state_dir / name
    f = open(lock_path, "w", encoding="utf-8")
    try:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            f.close()
            raise BridgeError(f"Proses lain sedang memegang lock ({lock_path}). Coba lagi sebentar.") from exc
        try:
            yield f
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    finally:
        if not f.closed:
            f.close()


def is_watcher_running(state_dir: Path) -> tuple[bool, int | None, str]:
    pid_file = state_dir / "watcher.pid"
    lock_path = state_dir / "watcher.lock"
    pid: int | None = None
    if pid_file.exists():
        try:
            data = json.loads(pid_file.read_text(encoding="utf-8"))
            pid = int(data.get("pid"))
        except (ValueError, TypeError, OSError, json.JSONDecodeError):
            pid = None

    lock_held = False
    if lock_path.exists():
        try:
            f = open(lock_path, "r", encoding="utf-8")
        except OSError:
            f = None
        if f is not None:
            try:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                except BlockingIOError:
                    lock_held = True
            finally:
                f.close()

    if pid is None:
        return lock_held, None, "pidfile tidak ada (lock terpakai)" if lock_held else "tidak berjalan"

    alive = False
    cmd_ok = False
    try:
        os.kill(pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    except PermissionError:
        alive = True

    if alive:
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
            cmd_ok = ("tg_alias_sync.py" in cmdline) and ("\x00watch\x00" in cmdline)
        except OSError:
            cmd_ok = False

    if lock_held and alive and cmd_ok:
        return True, pid, "berjalan"
    if not alive and pid_file.exists():
        return False, pid, "pidfile stale (proses sudah mati)"
    return False, pid, f"tidak aktif (lock_held={lock_held}, alive={alive}, cmd_ok={cmd_ok})"


def stop_watcher(state_dir: Path, timeout: float = 6.0) -> dict[str, Any]:
    running, pid, detail = is_watcher_running(state_dir)
    if not running or pid is None:
        # Bersihkan pidfile stale bila memang tidak ada lock.
        if pid is not None and "stale" in detail:
            with contextlib.suppress(OSError):
                (state_dir / "watcher.pid").unlink()
        return {"stopped": False, "was_running": False, "detail": detail}

    # Verifikasi ulang cmdline sebelum mengirim sinyal apa pun (anti PID daur ulang).
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        cmdline = ""
    if "tg_alias_sync.py" not in cmdline or "watch" not in cmdline:
        return {"stopped": False, "was_running": True, "detail": "PID tidak cocok cmdline watcher kita; tidak dikirim sinyal"}

    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.1)
        except ProcessLookupError:
            break

    still_alive = True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        still_alive = False
    except PermissionError:
        still_alive = True

    if still_alive:
        # Bisa jadi zombie anak proses kita sendiri; cek state /proc.
        try:
            stat_txt = Path(f"/proc/{pid}/stat").read_text()
            state_char = stat_txt.rsplit(")", 1)[1].strip().split()[0]
            if state_char == "Z":
                still_alive = False
        except (OSError, IndexError):
            pass

    with contextlib.suppress(OSError):
        (state_dir / "watcher.pid").unlink()
    return {
        "stopped": not still_alive,
        "was_running": True,
        "pid": pid,
        "detail": "SIGTERM terkirim dan proses berhenti" if not still_alive else "proses masih hidup setelah timeout",
    }


def start_watcher(
    state_dir: Path,
    config_path: Path | None,
    mappings_path: Path | None,
    interval: float,
    herdr_session: str | None,
    extra_args: list[str] | None = None,
) -> dict[str, Any]:
    running, pid, detail = is_watcher_running(state_dir)
    if running:
        return {"started": False, "already_running": True, "running": True, "pid": pid, "detail": detail}

    # Pastikan lock watcher benar-benar bebas sebelum spawn.
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    state_dir.chmod(0o700)
    log_path = state_dir / "watcher.log"
    script_path = str(Path(__file__).resolve())
    argv = [
        sys.executable,
        script_path,
        "watch",
        "--state-dir",
        str(state_dir),
        "--interval",
        str(interval),
    ]
    if config_path:
        argv += ["--config", str(config_path)]
    if mappings_path:
        argv += ["--mappings", str(mappings_path)]
    if herdr_session:
        argv += ["--herdr-session", str(herdr_session)]
    if extra_args:
        argv += extra_args

    with log_path.open("a", encoding="utf-8") as lf:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
            close_fds=True,
        )

    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = ""
            with contextlib.suppress(OSError):
                tail = mask_secrets(log_path.read_text(encoding="utf-8")[-600:])
            raise BridgeError(f"Watcher gagal start (exit {proc.returncode}). Log: {tail}")
        run, wpid, det = is_watcher_running(state_dir)
        if run and wpid == proc.pid:
            return {
                "started": True,
                "running": True,
                "pid": proc.pid,
                "log": str(log_path),
                "interval": interval,
            }
        time.sleep(0.15)

    raise BridgeError(f"Watcher tidak mengonfirmasi pidfile dalam 6 detik (pid anak={proc.pid}). Cek {log_path}")


def run_rollback(
    engine: SyncEngine,
    state_dir: Path,
    dry_run: bool,
    snapshot_path: Path | None = None,
) -> dict[str, Any]:
    snap_path = snapshot_path or (state_dir / "snapshots" / "latest.json")
    if not snap_path.exists():
        return {
            "dry_run": dry_run,
            "rolled_back": 0,
            "changes": 0,
            "message": f"Tidak ada snapshot di {snap_path}; tidak ada yang dikembalikan.",
            "ops": [],
            "skipped": [],
        }
    snap = load_json_file(snap_path, {}, strict=True)
    entries: list[dict[str, Any]] = list((snap.get("entries") or {}).values())
    state = engine.read_tui_state()
    tabs_by_id = {str(t.get("tab_id")): t for t in state["tabs"]}
    ws_by_id = {str(w.get("workspace_id")): w for w in state["workspaces"]}
    panes_by_id = {str(p.get("pane_id")): p for p in state["panes"]}
    agents_by_pane = {str(a.get("pane_id")): a for a in state["agents"]}

    # Urutan terbalik terhadap apply: pane/agent dulu, lalu tab, terakhir workspace.
    order = {"pane": 0, "agent_name": 1, "tab": 2, "workspace": 3}
    entries.sort(key=lambda e: (order.get(str(e.get("kind")), 9), str(e.get("key"))))

    planned: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for e in entries:
        kind = e.get("kind")
        old = e.get("old")
        if old is None:
            old = ""
        old = str(old)
        eid = str(e.get("id") or "")
        if kind == "tab":
            cur = tabs_by_id.get(eid)
            if not cur:
                skipped.append({"key": e["key"], "reason": "tab sudah tidak ada di TUI"})
                continue
            if str(cur.get("label") or "") == old:
                continue
            planned.append(
                {
                    "key": e["key"],
                    "kind": kind,
                    "id": eid,
                    "old": cur.get("label") or "",
                    "new": old,
                    "args": ["tab", "rename", eid, old],
                }
            )
        elif kind == "agent_name":
            ag = agents_by_pane.get(eid)
            if not ag:
                skipped.append({"key": e["key"], "reason": f"pane {eid} tidak lagi memiliki agen TUI live"})
                continue
            term_snap = e.get("terminal_id")
            if term_snap and ag.get("terminal_id") and str(ag["terminal_id"]) != str(term_snap):
                skipped.append(
                    {"key": e["key"], "reason": "terminal_id agen di pane ini sudah berbeda; tidak menimpa agen baru"}
                )
                continue
            cur_name = str(ag.get("name") or "")
            if cur_name == old:
                continue
            args = ["agent", "rename", eid, old] if old else ["agent", "rename", eid, "--clear"]
            planned.append(
                {
                    "key": e["key"],
                    "kind": kind,
                    "id": eid,
                    "old": cur_name,
                    "new": old,
                    "clear": not bool(old),
                    "args": args,
                }
            )
        elif kind == "workspace":
            ws = ws_by_id.get(eid)
            if not ws:
                skipped.append({"key": e["key"], "reason": "workspace sudah tidak ada"})
                continue
            if str(ws.get("label") or "") == old:
                continue
            planned.append(
                {
                    "key": e["key"],
                    "kind": kind,
                    "id": eid,
                    "old": ws.get("label") or "",
                    "new": old,
                    "args": ["workspace", "rename", eid, old],
                }
            )
        elif kind == "pane":
            if not panes_by_id:
                try:
                    live_panes = engine.runner.herdr(["pane", "list"]).get("panes", [])
                    panes_by_id = {str(p.get("pane_id")): p for p in live_panes}
                except BridgeError:
                    panes_by_id = {}
            p_obj = panes_by_id.get(eid)
            if not p_obj:
                skipped.append({"key": e["key"], "reason": f"pane {eid} tidak ditemukan"})
                continue
            cur_label = str(p_obj.get("label") or "")
            if cur_label == old:
                continue
            planned.append(
                {
                    "key": e["key"],
                    "kind": kind,
                    "id": eid,
                    "old": cur_label,
                    "new": old,
                    "args": ["pane", "rename", eid, old],
                }
            )

    if dry_run:
        return {
            "dry_run": True,
            "changes": len(planned),
            "rolled_back": 0,
            "ops": planned,
            "skipped": skipped,
            "snapshot": str(snap_path),
        }

    results = _apply_plain(engine.runner, planned)
    # Hanya arsipkan snapshot default bila tidak ada kegagalan (atau tetap arsipkan dengan catatan).
    archived = None
    if snapshot_path is None or snap_path.resolve() == (state_dir / "snapshots" / "latest.json").resolve():
        if snap_path.exists() and results["failed_count"] == 0:
            dest = state_dir / "snapshots" / f"rolled-back-{stamp()}.json"
            os.replace(snap_path, dest)
            archived = str(dest)
    return {
        "dry_run": False,
        "changes": results["applied_count"],
        "rolled_back": results["applied_count"],
        "failed_count": results["failed_count"],
        "ops": results["applied"],
        "failed": results["failed"],
        "skipped": skipped,
        "archived_snapshot": archived,
        "snapshot": str(snap_path),
    }


def _apply_plain(runner: Runner, ops: list[dict[str, Any]]) -> dict[str, Any]:
    applied, failed = [], []
    for op in ops:
        try:
            runner.herdr_mutate(list(op["args"]))
            e = dict(op)
            e["status"] = "applied"
            applied.append(e)
        except BridgeError as exc:
            e = dict(op)
            e["status"] = "failed"
            e["error"] = mask_secrets(str(exc))
            failed.append(e)
    return {"applied_count": len(applied), "failed_count": len(failed), "applied": applied, "failed": failed}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="harness-tg-alias",
        description=(
            "Samakan alias koordinator/worker herdr-app dengan label tab/agen Herdr TUI "
            "(yang otomatis dipakai plugin Telegram Agents sebagai judul topik)."
        ),
    )
    p.add_argument(
        "command",
        nargs="?",
        default=None,
        choices=["watch", "start", "stop", "status", "list", "mapping", "bind", "unbind", "init", "telegram-status"],
        help="Perintah tambahan (default tanpa argumen = --dry-run).",
    )
    p.add_argument("--once", action="store_true", help="Terapkan perubahan sekali (idempoten).")
    p.add_argument("--dry-run", action="store_true", help="Cetak rencana tanpa mengubah apa pun (default bila tanpa mode).")
    p.add_argument("--rollback", action="store_true", help="Kembalikan label seperti snapshot terakhir.")
    p.add_argument("--config", type=Path, default=None, help=f"Path config.json (default {DEFAULT_CONFIG_DIR}/config.json).")
    p.add_argument("--mappings", type=Path, default=None, help=f"Path mappings.json (default {DEFAULT_CONFIG_DIR}/mappings.json).")
    p.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Direktori state/lock/snapshot/pid.")
    p.add_argument("--snapshot", type=Path, default=None, help="Path file snapshot khusus untuk --rollback.")
    p.add_argument("--interval", type=float, default=4.0, help="Interval polling watcher dalam detik (min 2.0, default 4.0).")
    p.add_argument("--herdr-bin", default=os.environ.get("HERDR_BIN", "herdr"), help="Path binary herdr CLI TUI.")
    p.add_argument("--hc-bin", default=os.environ.get("HC_BIN", "hc"), help="Path binary hc (herdr-core/herdr-app).")
    p.add_argument("--herdr-app-bin", default=os.environ.get("HERDR_APP_BIN", "herdr-app"), help="Path binary herdr-app.")
    p.add_argument("--herdr-session", default=None, help="Nama sesi Herdr TUI (opsi global `--session`); default = sesi default.")
    p.add_argument("--plugin-resync", action="store_true", help="Opsional: setelah ada perubahan & daemon jalan, panggil action resync resmi.")
    p.add_argument("--json", action="store_true", help="Output JSON mentah (ter-mask dari secret).")
    # Opsi bind:
    p.add_argument("--terminal", default=None, help="Alamat terminal herdr-app untuk `bind` (mis. t3x).")
    p.add_argument("--tab", default=None, help="tab_id TUI eksplisit untuk `bind` (mis. w1:t3).")
    p.add_argument("--agent-name", default=None, help="Nama agen TUI live untuk `bind` (harus ada di agent.list).")
    p.add_argument("--pane", default=None, help="pane_id TUI agen live untuk `bind` (harus ada di agent.list).")
    p.add_argument("--id", dest="binding_id", default=None, help="ID binding untuk `bind`/`unbind`.")
    p.add_argument("--alias", default=None, help="Override alias manual untuk binding.")
    p.add_argument("--workspace-label", default=None, help="Override label workspace untuk binding (atau 'keep'/'auto').")
    p.add_argument("--force", action="store_true", help="Izinkan overwrite saat `init`.")
    return p


def human_plan(result: dict[str, Any]) -> str:
    lines: list[str] = []
    mode_label = "DRY-RUN (tidak mengubah apa pun)" if result.get("dry_run") else "SEKALI (--once)"
    lines.append(f"=== Sinkronisasi alias herdr-app -> Herdr TUI [{mode_label}] ===")
    lines.append(
        f"Sesi TUI: {result.get('tui_session')} | worker_style={result['config']['worker_style']} | "
        f"apply_mode={result['config']['apply_mode']} | perubahan direncanakan/diterapkan: {result['changes']}"
    )
    changed_items = [i for i in result["items"] if i.get("status") in ("ok", "noop")]
    for it in changed_items:
        if it.get("status") == "noop":
            lines.append(
                f"  [SUDAH SESUAI] {it['source_terminal']} ({it['role']}) -> tab {it['tab_id']} "
                f"'{it['current_tab_label']}' | prediksi topik: {it['predicted_topic_title']}"
            )
        else:
            lines.append(
                f"  [RENCANA] {it['source_terminal']} ({it['role']}) tab {it['tab_id']}: "
                f"'{it['current_tab_label']}' -> '{it['desired_tab_label']}'"
                + (
                    f" | agent.name: '{it['current_agent_name']}' -> '{it['desired_agent_name']}'"
                    if it.get("desired_agent_name") != it.get("current_agent_name") and it.get("apply_mode") == "tab"
                    else ""
                )
                + f"\n             prediksi judul topik Telegram: {it['predicted_topic_title']}"
            )
    others = [i for i in result["items"] if i.get("status") not in ("ok", "noop")]
    for it in others:
        lines.append(f"  [{str(it.get('status', 'skipped')).upper()}] {it.get('binding_id')}: {it.get('reason', '')}")
    for w in result.get("warnings", []):
        lines.append(f"  [CATATAN] {w}")
    if result.get("applied") is not None and not result.get("dry_run"):
        lines.append(f"Berhasil diterapkan: {len(result.get('applied', []))}, gagal: {len(result.get('failed', []))}")
        for f in result.get("failed", []):
            lines.append(f"  [GAGAL] {f.get('key')}: {f.get('error')}")
        if result.get("snapshot_path"):
            lines.append(f"Snapshot rollback disimpan di: {result['snapshot_path']}")
    return "\n".join(lines)


def resolve_cfg_and_mappings(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any], Path]:
    cfg = load_config(args.config)
    if args.herdr_session:
        cfg["herdr_session"] = args.herdr_session
    mappings, mpath = load_mappings(args.mappings)
    return cfg, mappings, mpath


def make_engine(args: argparse.Namespace) -> tuple[SyncEngine, dict[str, Any], Path]:
    cfg, mappings, mpath = resolve_cfg_and_mappings(args)
    runner = Runner(
        herdr_bin=args.herdr_bin,
        hc_bin=args.hc_bin,
        herdr_app_bin=args.herdr_app_bin,
        herdr_session=cfg.get("herdr_session"),
    )
    return SyncEngine(runner, cfg, mappings), cfg, mpath


def maybe_plugin_resync(args: argparse.Namespace, cfg: dict[str, Any], changes: int) -> dict[str, Any] | None:
    want = bool(args.plugin_resync or cfg.get("plugin_resync_after_change"))
    if not want or changes <= 0:
        return None
    runner = Runner(herdr_bin=args.herdr_bin, herdr_session=cfg.get("herdr_session"))
    try:
        st = invoke_official_action(runner, "status", wait_seconds=6.0)
    except BridgeError as exc:
        return {"resync": False, "reason": f"gagal cek status plugin: {mask_secrets(str(exc))}"}
    if not st.get("daemon_running"):
        return {"resync": False, "reason": "daemon plugin Telegram tidak berjalan; resync dilewati (tidak perlu & tidak menyalakan daemon).", "status": st}
    rs = invoke_official_action(runner, "resync", wait_seconds=6.0)
    return {"resync": True, "status_action": st.get("stdout"), "resync_action": rs}


def command_bind(args: argparse.Namespace) -> dict[str, Any]:
    if not args.terminal:
        raise BridgeError("`bind` membutuhkan --terminal <alamat herdr-app> (mis. --terminal t3x).")
    selectors = [x for x in (args.tab, args.agent_name, args.pane) if x]
    if len(selectors) != 1:
        raise BridgeError("`bind` membutuhkan tepat satu target: --tab, --agent-name, atau --pane.")

    cfg = load_config(args.config)
    runner = Runner(
        herdr_bin=args.herdr_bin,
        hc_bin=args.hc_bin,
        herdr_app_bin=args.herdr_app_bin,
        herdr_session=args.herdr_session or cfg.get("herdr_session"),
    )
    src = runner.hc_get(args.terminal)
    if not src or src.get("state", "live") != "live":
        raise BridgeError(f"Terminal herdr-app {args.terminal} tidak live.")
    role = (src.get("labels") or {}).get("harness.role")
    if role not in ("coordinator", "worker"):
        raise BridgeError(
            f"Terminal {args.terminal} bukan koordinator/worker harness (harness.role={role!r}). Binding ditolak."
        )

    target: dict[str, Any] = {}
    tabs = runner.herdr(["tab", "list"]).get("tabs", [])
    agents = runner.herdr(["agent", "list"]).get("agents", [])
    if args.tab:
        if not any(str(t.get("tab_id")) == args.tab for t in tabs):
            raise BridgeError(f"tab_id {args.tab} tidak ditemukan di `herdr tab list`.")
        target["tab_id"] = args.tab
    elif args.agent_name:
        if not any(a.get("name") == args.agent_name for a in agents):
            raise BridgeError(f"Nama agen '{args.agent_name}' tidak ada di `herdr agent list` saat ini.")
        target["agent_name"] = args.agent_name
    else:
        if not any(str(a.get("pane_id")) == args.pane for a in agents):
            raise BridgeError(
                f"pane {args.pane} tidak memiliki agen TUI live di `herdr agent list`. Binding pane non-agen ditolak demi keamanan."
            )
        target["pane_id"] = args.pane

    mpath = args.mappings or (DEFAULT_CONFIG_DIR / "mappings.json")
    mappings = load_json_file(mpath, DEFAULT_MAPPINGS, strict=True)
    bindings = mappings.setdefault("bindings", [])
    bid = args.binding_id or f"{role}-{args.terminal}"
    new_b = {
        "id": bid,
        "enabled": True,
        "source": {"terminal": args.terminal},
        "target": target,
    }
    if args.alias:
        new_b["alias_override"] = clean_label(args.alias, cfg["max_label_length"])
    if args.workspace_label:
        new_b["workspace_label"] = args.workspace_label

    replaced = False
    for i, b in enumerate(bindings):
        if isinstance(b, dict) and (b.get("id") == bid or (b.get("source") or {}).get("terminal") == args.terminal):
            new_b["id"] = b.get("id") or bid
            bindings[i] = new_b
            replaced = True
            break
    if not replaced:
        bindings.append(new_b)
    atomic_write_json(mpath, mappings)
    return {"saved": str(mpath), "binding": new_b, "updated_existing": replaced}


def command_unbind(args: argparse.Namespace) -> dict[str, Any]:
    if not args.binding_id:
        raise BridgeError("`unbind` membutuhkan --id <binding_id>.")
    mpath = args.mappings or (DEFAULT_CONFIG_DIR / "mappings.json")
    mappings = load_json_file(mpath, DEFAULT_MAPPINGS, strict=True)
    before = len(mappings.get("bindings", []))
    mappings["bindings"] = [b for b in mappings.get("bindings", []) if str(b.get("id")) != args.binding_id]
    removed = before - len(mappings["bindings"])
    if removed:
        atomic_write_json(mpath, mappings)
    return {"removed": removed, "id": args.binding_id, "saved": str(mpath)}


def command_list(args: argparse.Namespace) -> dict[str, Any]:
    cfg, mappings, mpath = resolve_cfg_and_mappings(args)
    runner = Runner(
        herdr_bin=args.herdr_bin,
        hc_bin=args.hc_bin,
        herdr_app_bin=args.herdr_app_bin,
        herdr_session=cfg.get("herdr_session"),
    )
    engine = SyncEngine(runner, cfg, mappings)
    src_aliases = engine.compute_source_aliases()
    plan = engine.build_plan(dry_run=True)
    state = runner
    tabs = state.herdr(["tab", "list"]).get("tabs", [])
    agents = state.herdr(["agent", "list"]).get("agents", [])
    workspaces = state.herdr(["workspace", "list"]).get("workspaces", [])
    return {
        "herdr_app_aliases": src_aliases,
        "mappings_file": str(mpath),
        "bindings": mappings.get("bindings", []),
        "resolved_plan": plan,
        "tui_summary": {
            "workspaces": [{"workspace_id": w.get("workspace_id"), "label": w.get("label")} for w in workspaces],
            "tabs": [{"tab_id": t.get("tab_id"), "workspace_id": t.get("workspace_id"), "label": t.get("label")} for t in tabs],
            "agents": [
                {
                    "pane_id": a.get("pane_id"),
                    "tab_id": a.get("tab_id"),
                    "name": a.get("name"),
                    "kind": a.get("agent"),
                }
                for a in agents
            ],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    cmd = args.command

    try:
        # --rollback memiliki prioritas bila dipilih sebagai flag utama.
        if args.rollback:
            engine, cfg, _ = make_engine(args)
            state_dir = args.state_dir
            watcher_stop_info = None
            if args.dry_run:
                res = run_rollback(engine, state_dir, dry_run=True, snapshot_path=args.snapshot)
            else:
                # Hentikan watcher kita dulu agar tidak langsung menimpa hasil rollback.
                watcher_stop_info = stop_watcher(state_dir)
                with exclusive_lock(state_dir, "apply.lock"):
                    res = run_rollback(engine, state_dir, dry_run=False, snapshot_path=args.snapshot)
                res["watcher"] = watcher_stop_info
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                tag = "DRY-RUN rollback" if args.dry_run else "ROLLBACK"
                print(f"=== {tag} ===")
                if res.get("message"):
                    print(res["message"])
                for o in res.get("ops", []):
                    lines = o.get("args", [])
                    printable = mask_secrets("herdr " + " ".join(str(x) for x in lines))
                    lines_str = printable if args.dry_run else f"OK: {printable}"
                    print(f"  {lines_str}")
                for s in res.get("skipped", []):
                    print(f"  [DILEWATI] {s['key']}: {s['reason']}")
                print(f"Jumlah label/agent/workspace dikembalikan: {res.get('rolled_back', res.get('changes', 0))}")
                if res.get("archived_snapshot"):
                    print(f"Snapshot lama diarsipkan ke: {res['archived_snapshot']}")
                if watcher_stop_info and watcher_stop_info.get("was_running"):
                    print("Watcher sync otomatis ikut dihentikan agar hasil rollback tidak ditimpa ulang.")
            failed = res.get("failed_count", 0) if isinstance(res.get("failed_count", 0), int) else 0
            return 1 if failed else 0

        if cmd == "init":
            cfg_path = args.config or (DEFAULT_CONFIG_DIR / "config.json")
            m_path = args.mappings or (DEFAULT_CONFIG_DIR / "mappings.json")
            created = []
            for p, data in ((cfg_path, DEFAULT_CONFIG), (m_path, DEFAULT_MAPPINGS)):
                if p.exists() and not args.force:
                    continue
                atomic_write_json(p, data)
                created.append(str(p))
            out = {"created": created, "config": str(cfg_path), "mappings": str(m_path)}
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else f"Config siap: {', '.join(created) or 'sudah ada (tidak ditimpa)'}")
            return 0

        if cmd == "bind":
            out = command_bind(args)
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else f"Binding disimpan ke {out['saved']}:\n{json.dumps(out['binding'], ensure_ascii=False, indent=2)}")
            return 0

        if cmd == "unbind":
            out = command_unbind(args)
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else f"Binding '{args.binding_id}' dihapus: {out['removed']}")
            return 0

        if cmd in ("list", "mapping"):
            out = command_list(args)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print("=== Alias yang dihitung dari herdr-app (sumber kebenaran) ===")
                for r in out["herdr_app_aliases"]:
                    print(
                        f"  {r['terminal']:5s} {r['role']:11s} slot={str(r['slot'] or '-'):3s} "
                        f"alias={r['harness_alias'] or '-'} name={r['harness_name'] or '-'}  =>  NAMA BERSIH: {r['desired_alias']}"
                    )
                print(f"\nFile mapping: {out['mappings_file']} ({len(out['bindings'])} binding)")
                print(human_plan(out["resolved_plan"]))
                tui = out["tui_summary"]
                print("\n=== State Herdr TUI saat ini ===")
                print(f"  Workspaces: {tui['workspaces']}")
                print(f"  Tabs: {[(t['tab_id'], t['label']) for t in tui['tabs']]}")
                print(f"  Agents (agent.list): {[(a['pane_id'], a['name'], a['kind']) for a in tui['agents']]}")
            return 0

        if cmd == "telegram-status":
            runner = Runner(herdr_bin=args.herdr_bin)
            out = invoke_official_action(runner, "status", wait_seconds=8.0)
            out["config_dir"] = str(plugin_config_dir())
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print(f"config.json ada: {out['config_exists']} ({out['config_dir']}/config.json)")
                print(f"Action status ({out['log_id']}): status={out['status']}, daemon_running={out['daemon_running']}")
                print(f"stdout: {out['stdout']}")
            return 0

        if cmd == "status":
            running, pid, detail = is_watcher_running(args.state_dir)
            last_run = load_json_file(args.state_dir / "last_run.json", None, strict=False)
            out = {
                "running": running,
                "pid": pid if running else None,
                "detail": detail,
                "state_dir": str(args.state_dir),
                "last_run": last_run,
            }
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print(f"Watcher sync otomatis: {'BERJALAN' if running else 'TIDAK BERJALAN'} (pid={out['pid']}, {detail})")
                if last_run:
                    print(f"Run terakhir: {last_run.get('ts')} changes={last_run.get('changes')} errors={len(last_run.get('failed', []))}")
            return 0

        if cmd == "start":
            cfg = load_config(args.config)
            herdr_session = args.herdr_session or cfg.get("herdr_session")
            extra = []
            for flag, attr in (("--herdr-bin", "herdr_bin"), ("--hc-bin", "hc_bin"), ("--herdr-app-bin", "herdr_app_bin")):
                val = getattr(args, attr)
                if val and val != parser.get_default(attr):
                    extra += [flag, val]
            if args.plugin_resync:
                extra.append("--plugin-resync")
            out = start_watcher(
                args.state_dir,
                args.config,
                args.mappings,
                max(2.0, float(args.interval)),
                herdr_session,
                extra_args=extra,
            )
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else (
                f"Watcher sudah berjalan (PID {out['pid']})." if out.get("already_running") else f"Watcher dimulai (PID {out['pid']}, interval {out['interval']}s, log {out['log']})."
            ))
            return 0

        if cmd == "stop":
            out = stop_watcher(args.state_dir)
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else (
                f"Watcher dihentikan (PID {out.get('pid')})." if out.get("stopped") else f"Tidak ada watcher yang dihentikan ({out.get('detail')})."
            ))
            return 0 if out.get("stopped") or not out.get("was_running") else 1

        if cmd == "watch":
            interval = max(2.0, float(args.interval))
            state_dir = args.state_dir
            state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            lock_file = open(state_dir / "watcher.lock", "w", encoding="utf-8")
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock_file.close()
                print("Watcher lain sudah memegang lock; keluar.", file=sys.stderr)
                return 0

            stop_flag = {"stop": False}

            def handle_sig(signum, frame):
                stop_flag["stop"] = True

            signal.signal(signal.SIGTERM, handle_sig)
            signal.signal(signal.SIGINT, handle_sig)

            pid_payload = {"pid": os.getpid(), "started_at": now_iso(), "script": str(Path(__file__).resolve())}
            atomic_write_json(state_dir / "watcher.pid", pid_payload)
            engine, cfg, _ = make_engine(args)
            print(f"[{now_iso()}] watcher mulai pid={os.getpid()} interval={interval}s", flush=True)
            try:
                while not stop_flag["stop"]:
                    tick: dict[str, Any]
                    try:
                        with exclusive_lock(state_dir, "apply.lock"):
                            plan = engine.build_plan(dry_run=False)
                            if plan["changes"] > 0:
                                ap = engine.apply_ops(plan["ops"], state_dir)
                            else:
                                ap = {"applied_count": 0, "failed_count": 0, "applied": [], "failed": [], "snapshot_path": None}
                            rs = maybe_plugin_resync(args, cfg, ap["applied_count"])
                        tick = {
                            "ts": now_iso(),
                            "changes": ap["applied_count"],
                            "failed": ap["failed"],
                            "skipped": [i for i in plan["items"] if i.get("status") == "skipped"],
                            "plugin_resync": rs,
                        }
                    except BridgeError as exc:
                        tick = {"ts": now_iso(), "changes": 0, "error": mask_secrets(str(exc)), "failed": []}
                    atomic_write_json(state_dir / "last_run.json", tick)
                    stop_wait = interval
                    # Tidur dengan interval, bangun cepat bila sinyal stop datang.
                    deadline = time.monotonic() + stop_wait
                    while time.monotonic() < deadline and not stop_flag["stop"]:
                        time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
            finally:
                try:
                    cur = json.loads((state_dir / "watcher.pid").read_text(encoding="utf-8"))
                    if int(cur.get("pid", -1)) == os.getpid():
                        (state_dir / "watcher.pid").unlink()
                except (OSError, ValueError, KeyError):
                    pass
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                lock_file.close()
                print(f"[{now_iso()}] watcher berhenti pid={os.getpid()}", flush=True)
            return 0

        # Mode inti: --once atau --dry-run (default aman bila tanpa flag).
        engine, cfg, _ = make_engine(args)
        run_once = bool(args.once) and not args.dry_run
        if not run_once:
            plan = engine.build_plan(dry_run=True)
            if args.json:
                print(json.dumps(plan, ensure_ascii=False, indent=2))
            else:
                print(human_plan(plan))
            return 0

        with exclusive_lock(args.state_dir, "apply.lock"):
            plan = engine.build_plan(dry_run=False)
            if plan["changes"] > 0:
                ap = engine.apply_ops(plan["ops"], args.state_dir)
            else:
                ap = {"applied_count": 0, "failed_count": 0, "applied": [], "failed": [], "snapshot_path": None}
            rs = maybe_plugin_resync(args, cfg, ap["applied_count"])

        result = dict(plan)
        result["dry_run"] = False
        result["planned_changes"] = plan["changes"]
        result["changes"] = ap["applied_count"]
        result["applied_count"] = ap["applied_count"]
        result["failed_count"] = ap["failed_count"]
        result["applied"] = ap["applied"]
        result["failed"] = ap["failed"]
        result["snapshot_path"] = ap["snapshot_path"]
        if rs is not None:
            result["plugin_resync"] = rs
        atomic_write_json(
            args.state_dir / "last_run.json",
            {"ts": now_iso(), "changes": result["changes"], "failed": result["failed"], "once": True},
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(human_plan(result))
        return 1 if result["failed_count"] else 0

    except BridgeError as exc:
        msg = mask_secrets(str(exc))
        if args.json:
            print(json.dumps({"error": msg}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
