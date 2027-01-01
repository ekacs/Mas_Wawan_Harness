#!/usr/bin/env python3
"""herdr-tg-private — jembatan chat pribadi Telegram (1-on-1) ke agen herdr-app.

Hanya Python 3 stdlib. Terpisah total dari plugin resmi permgps.telegram-agents.
Nama tombol/notifikasi memakai alias herdr-app: harness.alias (koordinator) dan
harness.name (worker, fallback W<slot>). Tidak pernah mengirim pesan ke orang lain
atau chat grup selain operator terverifikasi di chat.type == "private".
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import fcntl
import getpass
import http.client
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

VERSION = 1
EXPECTED_BOT_ID = int(os.environ.get("HERDR_TG_PRIVATE_EXPECTED_BOT_ID", "0") or "0")
UNIT_NAME = "herdr-tg-private.service"
APP_DIR = Path(os.environ.get("HERDR_TG_PRIVATE_APP_DIR", str(Path.home() / ".local/share/herdr-tg-private"))).expanduser()
BRIDGE_SCRIPT = APP_DIR / "bridge.py"
CONFIG_FILENAME = "config.json"
STATE_FILENAME = "state.json"
LOCK_FILENAME = "bridge.lock"
PID_FILENAME = "bridge.pid"

EX_LOCKED = 75   # EX_TEMPFAIL
EX_CONFIG = 78   # EX_CONFIG

MAX_MSG_CHARS = 3800
MAX_CALLBACK_BYTES = 64
MAX_TRACKED_MESSAGES = 500
TOKEN_ATTEMPTS = 3
SETUP_TIMEOUT_SECONDS = 10 * 60

DEFAULT_API_BASE = "https://api.telegram.org"

# Pola penyamaran rahasia — jangan pernah dilonggarkan.
TOKEN_RE = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{20,}")
SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")
GITHUB_RE = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github[_]pat_[A-Za-z0-9_]{20,})\b")
AWS_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
PRIVKEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIV" r"ATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIV" r"ATE KEY-----|\Z)",
    re.DOTALL,
)
ENV_SECRET_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|PASSWD|PRIVATE[_-]?KEY|CREDENTIAL|AUTH)[A-Z0-9_]*)"
    r"\s*=\s*(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s]+)"
)
JSON_SECRET_RE = re.compile(
    r'(?i)("(?:[A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|PRIVATE[_-]?KEY)[A-Z0-9_]*)"\s*:\s*")[^"\n]*(")'
)
ANSI_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
BOX_CHARS_RE = re.compile(
    r"[─━│┃┄┅┆┇┈┉┊┋┌┍┎┏┐┑┒┓└┕┖┗┘┙┚┛├┝┞┟┠┡┢┣┤┥┦┧┨┩┪┫"
    r"┬┭┮┯┰┱┲┳┴┵┶┷┸┹┺┻┼┽┾┿╀╁╂╃╄╅╆╇╈╉╊╋═║╒╓╔╕╖╗╘╙╚╛╜╝"
    r"╞╟╠╡╢╣╤╥╦╧╨╩╪╫╬╭╮╯╰╱╲╳]"
)
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\u200c\u200d\ufeff\u202a-\u202e]")
TASK_BANNER_RE = re.compile(r"^\s*W?\d{1,2}\s*[·:|-]\s*\S", re.IGNORECASE)
SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+_-]{0,31}$")
LEDGER_TS_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


# ---------------------------------------------------------------------------
# Utilitas umum, keamanan rahasia, pembersihan teks, dan file atomik
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def ensure_local_bin_on_path() -> None:
    local_bin = str(Path.home() / ".local" / "bin")
    parts = os.environ.get("PATH", "").split(os.pathsep)
    if local_bin not in parts:
        os.environ["PATH"] = local_bin + os.pathsep + os.environ.get("PATH", "")


def mask_secrets(text: str | None) -> str:
    if not text:
        return ""
    s = str(text)
    s = PRIVKEY_RE.sub("<PRIVATE_KEY_MASKED>", s)
    s = BEARER_RE.sub("Bearer ***", s)
    s = ENV_SECRET_RE.sub(lambda m: f"{m.group(1)}=***", s)
    s = JSON_SECRET_RE.sub(lambda m: f"{m.group(1)}***{m.group(2)}", s)
    s = TOKEN_RE.sub("<MASKED_TOKEN>", s)
    s = SK_RE.sub("<MASKED_KEY>", s)
    s = GITHUB_RE.sub("<MASKED_GH_TOKEN>", s)
    s = AWS_RE.sub("<MASKED_AWS_KEY>", s)
    return s


def clean_screen(text: str | None, max_lines: int = 25, max_chars: int = 0) -> str:
    """Bersihkan ANSI, box-drawing chrome, baris kosong, dan semua rahasia dari layar agen."""
    if not text:
        return ""
    s = ANSI_RE.sub("", str(text))
    s = CONTROL_RE.sub("", s)
    s = BOX_CHARS_RE.sub(" ", s)
    s = mask_secrets(s)
    out: list[str] = []
    for raw_line in s.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip(" \t│|·")
        if not line:
            continue
        # Buang baris dekoratif murni tanpa huruf/angka.
        if not any(ch.isalnum() for ch in line):
            continue
        # Buang garis tabel/kotak ASCII panjang tersisa.
        if re.fullmatch(r"[=\-_.+*~:\s]{6,}", line):
            continue
        out.append(line)
    if max_lines and max_lines > 0:
        out = out[-max_lines:]
    result = "\n".join(out)
    if max_chars and max_chars > 0 and utf16_len(result) > max_chars:
        result = fit_utf16_tail(result, max_chars)
    return result


def fit_utf16_tail(text: str, max_units: int) -> str:
    """Ambil ekor string agar muat dalam max_units UTF-16 code units dan max_units karakter."""
    if utf16_len(text) <= max_units and len(text) <= max_units:
        return text
    # Potong kasar dulu lalu perbaiki bila surrogate split (jarang terjadi pada text string).
    low = 0
    high = len(text)
    best = ""
    while low <= high:
        mid = (low + high) // 2
        cand = text[mid:]
        cand = cand.lstrip("\n ")
        if utf16_len(cand) <= max_units and len(cand) <= max_units:
            best = cand
            high = mid - 1
        else:
            low = mid + 1
    return best or text[-1:]


def fit_utf16_head(text: str, max_units: int) -> str:
    if utf16_len(text) <= max_units and len(text) <= max_units:
        return text
    low, high = 0, len(text)
    best = ""
    while low <= high:
        mid = (low + high) // 2
        cand = text[:mid]
        if utf16_len(cand) <= max_units and len(cand) <= max_units:
            best = cand
            low = mid + 1
        else:
            high = mid - 1
    return best


def chunk_text(text: str, limit: int = MAX_MSG_CHARS) -> list[str]:
    """Pecah pesan menjadi potongan <= limit karakter DAN <= limit unit UTF-16."""
    if limit < 64:
        raise ValueError("limit terlalu kecil")
    text = text if text is not None else ""
    text = text.strip("\n")
    if not text:
        return []
    if len(text) <= limit and utf16_len(text) <= limit:
        return [text]

    chunks: list[str] = []
    rest = text
    while rest:
        rest = rest.lstrip("\n")
        if not rest:
            break
        if len(rest) <= limit and utf16_len(rest) <= limit:
            chunks.append(rest)
            break
        head = fit_utf16_head(rest, limit)
        # Usahakan potong di batas paragraf atau baris agar nyaman dibaca.
        cut = head.rfind("\n\n", 0, max(1, len(head) - 1))
        if cut < limit // 3:
            cut = head.rfind("\n", 0, len(head))
        if cut < limit // 3:
            cut = len(head)
        piece = head[:cut].rstrip()
        if not piece:
            cut = max(1, len(head))
            piece = head[:cut]
        chunks.append(piece)
        rest = rest[cut:]
    return [c for c in chunks if c]


def atomic_write_json(path: Path, data: Any, mode: int = 0o600, dir_mode: int = 0o700) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=dir_mode)
    with contextlib.suppress(OSError):
        os.chmod(path.parent, dir_mode)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def load_json_file(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError):
        return default


def default_config_dir() -> Path:
    return Path(os.environ.get("HERDR_TG_PRIVATE_CONFIG_DIR", str(Path.home() / ".config/herdr-tg-private")))


def default_state_dir() -> Path:
    return Path(os.environ.get("HERDR_TG_PRIVATE_STATE_DIR", str(Path.home() / ".local/state/herdr-tg-private")))


def config_path_for(cfg_dir: Path | None = None) -> Path:
    return (cfg_dir or default_config_dir()) / CONFIG_FILENAME


def state_path_for(state_dir: Path | None = None) -> Path:
    return (state_dir or default_state_dir()) / STATE_FILENAME


def load_config(cfg_dir: Path | None = None) -> dict[str, Any] | None:
    data = load_json_file(config_path_for(cfg_dir), None)
    if not isinstance(data, dict):
        return None
    required = ("bot_token", "bot_username", "bot_id", "operator_user_id", "chat_id")
    if any(k not in data or data[k] in (None, "") for k in required):
        return None
    return data


def default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "offset": 0,
        "active_target": None,
        "messages": {},
        "message_order": [],
        "last_status": {},
        "updated_at": None,
    }


def load_state(state_dir: Path) -> dict[str, Any]:
    raw = load_json_file(state_path_for(state_dir), {})
    st = default_state()
    if isinstance(raw, dict):
        for k in st:
            if k in raw and raw[k] is not None:
                st[k] = raw[k]
    if not isinstance(st.get("messages"), dict):
        st["messages"] = {}
    if not isinstance(st.get("message_order"), list):
        st["message_order"] = []
    if not isinstance(st.get("last_status"), dict):
        st["last_status"] = {}
    try:
        st["offset"] = max(0, int(st.get("offset") or 0))
    except (TypeError, ValueError):
        st["offset"] = 0
    return st


def save_state(state_dir: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = now_iso()
    # Pastikan tidak ada field token yang ikut tertulis ke state.json.
    clean = {k: v for k, v in state.items() if k not in ("bot_token", "token")}
    atomic_write_json(state_path_for(state_dir), clean, mode=0o600, dir_mode=0o700)


def remember_message(state: dict[str, Any], message_id: Any, addr: str) -> None:
    try:
        mid = int(message_id)
    except (TypeError, ValueError):
        return
    key = str(mid)
    msgs = state.setdefault("messages", {})
    order = state.setdefault("message_order", [])
    if key not in msgs:
        order.append(mid)
    msgs[key] = str(addr)
    while len(order) > MAX_TRACKED_MESSAGES:
        old = order.pop(0)
        msgs.pop(str(old), None)


# ---------------------------------------------------------------------------
# Normalisasi alias & status herdr-app
# ---------------------------------------------------------------------------


def norm_status(raw: Any) -> str:
    if isinstance(raw, dict):
        val = raw.get("state")
    else:
        val = raw
    s = str(val or "").strip().lower()
    if s in ("", "unknown"):
        return "unknown"
    return s


def status_icon(status: str) -> str:
    s = (status or "").lower()
    if s in ("idle", "done"):
        return "🟢"
    if s == "working":
        return "⏳"
    if s == "blocked":
        return "🔴"
    return "⚪"


def clean_alias_text(value: Any, max_len: int = 24) -> str:
    if value is None:
        return ""
    s = ANSI_RE.sub("", str(value))
    s = CONTROL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip("·•-–—:_| ").strip()
    if not s or TASK_BANNER_RE.match(s):
        return ""
    return fit_utf16_head(s, max_len).rstrip(" ·•-–—:|")


def worker_slot_label(labels: dict[str, Any]) -> str:
    slot = labels.get("harness.slot")
    try:
        n = int(str(slot).strip())
        if n > 0:
            return f"W{n}"
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d{1,2})", str(labels.get("harness.name") or ""))
    if m:
        return f"W{int(m.group(1))}"
    return ""


def base_alias_for(labels: dict[str, Any], addr: str, role: str) -> str:
    if role == "coordinator":
        a = clean_alias_text(labels.get("harness.alias"))
        if a:
            return a
        a = clean_alias_text(labels.get("harness.name"))
        return a or "koordinator"
    a = clean_alias_text(labels.get("harness.name"))
    if a:
        return a
    ws = worker_slot_label(labels)
    return ws or f"worker-{addr}"


def assign_aliases(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Beri nama alias final yang unik secara deterministik (akhiran -2, -3 bila bentrok)."""
    used: dict[str, int] = {}
    ordered = sorted(
        entries,
        key=lambda e: (0 if e.get("role") == "coordinator" else 1, str(e.get("addr") or "")),
    )
    for e in ordered:
        base = clean_alias_text(e.get("base_alias"), max_len=28) or "agen"
        key = base.casefold()
        n = used.get(key, 0) + 1
        cand = base if n == 1 else f"{fit_utf16_head(base, 24)}-{n}"
        while cand.casefold() in used:
            n += 1
            cand = f"{fit_utf16_head(base, 24)}-{n}"
        used[cand.casefold()] = 1
        used[key] = n
        e["alias"] = cand
    return ordered


def short_task(task: Any, max_len: int = 40) -> str:
    s = ANSI_RE.sub("", str(task or ""))
    s = CONTROL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if TASK_BANNER_RE.match(s):
        s = re.sub(r"^\s*W?\d{1,2}\s*[·:|-]\s*", "", s).strip()
    s = mask_secrets(s)
    if not s:
        return ""
    return fit_utf16_head(s, max_len)


def cb_data(value: str) -> str:
    raw = value.encode("utf-8")
    if len(raw) > MAX_CALLBACK_BYTES:
        raise ValueError("callback_data melebihi 64 byte")
    return value


# ---------------------------------------------------------------------------
# Klien Telegram Bot API (urllib, timeout eksplisit, tanpa bocor token)
# ---------------------------------------------------------------------------


class TelegramApiError(Exception):
    def __init__(self, method: str, code: int | None, description: str, retry_after: float | None = None, token: str = "") -> None:
        safe_desc = mask_secrets(description or "")
        if token:
            safe_desc = safe_desc.replace(token, "<TOKEN>")
        self.method = method
        self.code = int(code) if code is not None else 0
        self.description = safe_desc
        self.retry_after = retry_after
        super().__init__(f"Telegram API {method} gagal (kode {self.code}): {safe_desc}")


class TelegramNetworkError(Exception):
    pass


class FatalBridgeError(Exception):
    pass


class ConfigMissingError(Exception):
    pass


class LocalHcError(Exception):
    """Error lokal sementara saat memanggil hc CLI (bukan error token Telegram)."""
    pass


class TelegramApi:
    def __init__(
        self,
        token: str,
        api_base: str | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._token = str(token or "")
        self.api_base = (api_base or os.environ.get("HERDR_TG_PRIVATE_API_BASE") or DEFAULT_API_BASE).rstrip("/")
        self.sleep_fn = sleep_fn

    def __repr__(self) -> str:
        return "<TelegramApi bot (token disembunyikan)>"

    def _endpoint(self, method: str) -> str:
        return f"{self.api_base}/bot{self._token}/{method}"

    def call(self, method: str, payload: dict[str, Any] | None = None, http_timeout: float = 40.0) -> Any:
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint(method),
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=http_timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = ""
            with contextlib.suppress(Exception):
                raw = exc.read().decode("utf-8", "replace")
            code = exc.code
            desc = raw or str(exc.reason or "HTTP error")
            retry_after = None
            with contextlib.suppress(Exception):
                j = json.loads(raw)
                if isinstance(j, dict):
                    code = int(j.get("error_code") or code)
                    desc = str(j.get("description") or desc)
                    ra = (j.get("parameters") or {}).get("retry_after")
                    if ra is not None:
                        retry_after = float(ra)
            raise TelegramApiError(method, code, desc, retry_after=retry_after, token=self._token) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, http.client.HTTPException, OSError) as exc:
            reason = type(exc).__name__
            detail = str(exc).replace(self._token, "<TOKEN>")[:120]
            raise TelegramNetworkError(f"Koneksi Telegram bermasalah saat {method} ({reason}: {mask_secrets(detail)})") from None

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise TelegramNetworkError(f"Respons Telegram tidak valid JSON pada {method}") from exc
        if not isinstance(data, dict) or not data.get("ok"):
            code = int(data.get("error_code") or 0) if isinstance(data, dict) else 0
            desc = str(data.get("description") or "respons tidak dikenal") if isinstance(data, dict) else "respons tidak dikenal"
            retry_after = None
            if isinstance(data, dict):
                ra = (data.get("parameters") or {}).get("retry_after")
                if ra is not None:
                    with contextlib.suppress(ValueError, TypeError):
                        retry_after = float(ra)
            raise TelegramApiError(method, code, desc, retry_after=retry_after, token=self._token)
        return data.get("result")

    def get_me(self) -> dict[str, Any]:
        result = self.call("getMe", {}, http_timeout=20.0)
        if not isinstance(result, dict) or "id" not in result:
            raise TelegramApiError("getMe", 0, "respons getMe tidak lengkap", token=self._token)
        return result

    def get_updates(self, offset: int | None, timeout: int = 3, limit: int = 100) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "timeout": int(timeout),
            "limit": int(limit),
            "allowed_updates": ["message", "callback_query"],
        }
        if offset is not None:
            payload["offset"] = int(offset)
        result = self.call("getUpdates", payload, http_timeout=float(timeout) + 15.0)
        return result if isinstance(result, list) else []

    def send_message(
        self,
        chat_id: int | str,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        reply_to_message_id: int | None = None,
    ) -> list[dict[str, Any]]:
        chunks = chunk_text(mask_secrets(text), MAX_MSG_CHARS) or [""]
        sent: list[dict[str, Any]] = []
        for idx, ch in enumerate(chunks):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": ch, "disable_web_page_preview": True}
            if idx == 0 and reply_to_message_id is not None:
                payload["reply_to_message_id"] = int(reply_to_message_id)
            if reply_markup is not None:
                payload["reply_markup"] = reply_markup
            res = self.call("sendMessage", payload, http_timeout=25.0)
            if isinstance(res, dict):
                sent.append(res)
        return sent

    def edit_message_text(
        self,
        chat_id: int | str,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        chunks = chunk_text(mask_secrets(text), MAX_MSG_CHARS)
        single = chunks[0] if chunks else ""
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": int(message_id), "text": single}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        try:
            res = self.call("editMessageText", payload, http_timeout=20.0)
            return res if isinstance(res, dict) else None
        except TelegramApiError as exc:
            if "not modified" in exc.description.lower():
                return None
            raise

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = fit_utf16_head(text, 180)
        try:
            self.call("answerCallbackQuery", payload, http_timeout=10.0)
        except (TelegramApiError, TelegramNetworkError):
            pass


def poll_updates_safe(
    api: TelegramApi,
    offset: int | None,
    timeout: int,
    sleep_fn: Callable[[float], None] = time.sleep,
    logger: Callable[[str], None] | None = None,
    net_state: dict[str, float] | None = None,
) -> list[dict[str, Any]] | None:
    """Satu siklus getUpdates dengan penanganan 409 Conflict, 429 retry_after, dan backoff jaringan.

    Mengembalikan list update (bisa kosong), atau None bila siklus ini di-skip karena menunggu backoff.
    Melempar FatalBridgeError bila token tidak sah (401/404) sehingga daemon tidak memutar loop error.
    """
    log = logger or (lambda _msg: None)
    st = net_state if net_state is not None else {}
    backoff = float(st.get("net_backoff", 1.0))

    try:
        updates = api.get_updates(offset=offset, timeout=timeout)
        st["net_backoff"] = 1.0
        return updates
    except TelegramApiError as exc:
        if exc.code in (401, 404):
            raise FatalBridgeError(f"Token bot Telegram ditolak server ({exc.code}). Jalankan ulang setup dengan token yang benar.") from None
        if exc.code == 429:
            ra = exc.retry_after if exc.retry_after is not None else 5.0
            try:
                wait_s = max(0.0, float(ra))
            except (TypeError, ValueError):
                wait_s = 5.0
            log(f"Rate limit Telegram (429). Menunggu retry_after={wait_s} detik.")
            sleep_fn(wait_s)
            return None
        if exc.code == 409:
            log("Konflik getUpdates (HTTP 409): token bot sedang dipoll program lain. Mundur 5 detik (bridge tetap menjaga singleton lock lokal).")
            sleep_fn(5.0)
            return None
        # Error API sementara lain (mis. 5xx) — mundur ringan agar tidak spam server.
        log(f"Error API Telegram sementara ({exc.code}), mencoba lagi setelah jeda singkat.")
        sleep_fn(2.0)
        return None
    except TelegramNetworkError as exc:
        log(f"{exc} — backoff jaringan {backoff:.0f} detik.")
        sleep_fn(backoff)
        st["net_backoff"] = min(backoff * 2.0, 30.0)
        return None


# ---------------------------------------------------------------------------
# Adapter herdr-app (hc CLI) — bisa diganti mock pada pengujian
# ---------------------------------------------------------------------------


class HcAdapter:
    def __init__(self, hc_bin: str | None = None) -> None:
        ensure_local_bin_on_path()
        self.hc_bin = hc_bin or os.environ.get("HERDR_TG_PRIVATE_HC_BIN") or "hc"

    def _run(self, args: list[str], timeout: float = 12.0) -> tuple[int, str, str]:
        argv = [self.hc_bin] + [str(a) for a in args]
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout or "", p.stderr or ""
        except subprocess.TimeoutExpired:
            return 124, "", f"hc {args[0] if args else ''} timeout setelah {timeout:.0f} detik"
        except OSError as exc:
            return 127, "", f"gagal menjalankan hc: {type(exc).__name__}"

    def list_agents(self) -> list[dict[str, Any]]:
        rc, out, err = self._run(["ls", "--json"], timeout=12.0)
        if rc != 0:
            raise LocalHcError(f"hc ls --json gagal: {mask_secrets(err or out)[:160]}")
        try:
            data = json.loads(out or "{}")
        except json.JSONDecodeError:
            raise LocalHcError("hc ls --json mengembalikan JSON tidak valid") from None
        terms = data.get("terminals") if isinstance(data, dict) else data
        if not isinstance(terms, list):
            return []

        candidates = []
        for t in terms:
            if not isinstance(t, dict):
                continue
            addr = str(t.get("address") or "")
            if not addr or t.get("state") not in (None, "live"):
                continue
            lb = t.get("labels")
            if isinstance(lb, dict) and lb.get("harness.role") not in ("coordinator", "worker"):
                continue
            candidates.append(addr)

        def fetch_one(addr: str) -> dict[str, Any] | None:
            r, o, _e = self._run(["get", addr], timeout=8.0)
            if r != 0:
                return None
            try:
                d = json.loads(o or "{}")
            except json.JSONDecodeError:
                return None
            if not isinstance(d, dict):
                return None
            lb = d.get("labels") or {}
            role = lb.get("harness.role")
            if role not in ("coordinator", "worker"):
                return None
            st_live = d.get("state")
            if st_live is not None and st_live != "live":
                return None
            status = norm_status(d.get("status"))
            labels = dict(lb)
            base = base_alias_for(labels, addr, role)
            return {
                "addr": addr,
                "role": role,
                "status": status,
                "slot": labels.get("harness.slot"),
                "name": d.get("name"),
                "task": labels.get("harness.task") or "",
                "base_alias": base,
                "labels": labels,
            }

        raw_entries: list[dict[str, Any]] = []
        if candidates:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(candidates))) as pool:
                for res in pool.map(fetch_one, candidates):
                    if res is not None:
                        raw_entries.append(res)
        return assign_aliases(raw_entries)

    def get_agent(self, addr: str) -> dict[str, Any] | None:
        for a in self.list_agents():
            if a["addr"] == addr:
                return a
        return None

    def read_screen(self, addr: str, lines: int = 40) -> str:
        n = max(1, min(int(lines), 200))
        rc, out, err = self._run(["read", addr, "--lines", str(n)], timeout=12.0)
        if rc != 0:
            return f"(gagal membaca layar: {mask_secrets((err or out).strip())[:150]})"
        return out

    def send_text(self, addr: str, text: str, force: bool = False) -> tuple[bool, str]:
        args = ["send"]
        if force:
            args.append("--force")
        args.extend([addr, text])
        rc, out, err = self._run(args, timeout=20.0)
        detail = mask_secrets((err or out).strip())[:300]
        if rc == 0:
            return True, detail or "ok"
        return False, detail or f"hc send keluar dengan kode {rc}"

    def send_keys(self, addr: str, keys: Iterable[str]) -> tuple[bool, str]:
        keys_list = list(keys)
        if not keys_list:
            return False, "Daftar tombol kosong."
        for k in keys_list:
            if not SAFE_KEY_RE.match(k) or k.startswith("-"):
                return False, f"Nama tombol tidak valid atau tidak aman: {mask_secrets(k)[:30]!r}."
        rc, out, err = self._run(["keys", addr] + keys_list, timeout=12.0)
        detail = mask_secrets((err or out).strip())[:250]
        if rc == 0:
            return True, detail or "ok"
        return False, detail or f"hc keys keluar dengan kode {rc}"

    def interrupt(self, addr: str) -> tuple[bool, str]:
        rc, out, err = self._run(["interrupt", addr], timeout=12.0)
        detail = mask_secrets((err or out).strip())[:250]
        if rc == 0:
            return True, detail or "ok"
        return False, detail or f"hc interrupt keluar dengan kode {rc}"


# ---------------------------------------------------------------------------
# Keyboard & teks bantu Telegram
# ---------------------------------------------------------------------------


def build_agents_keyboard(agents: list[dict[str, Any]], include_footer: bool = True) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    buttons = [
        {"text": f"{status_icon(a['status'])} {a['alias']}", "callback_data": cb_data(f"pick:{a['addr']}")}
        for a in agents
    ]
    for i in range(0, len(buttons), 2):
        rows.append(buttons[i : i + 2])
    if include_footer:
        rows.append([
            {"text": "🔄 Refresh", "callback_data": cb_data("cmd:refresh")},
            {"text": "📋 Daftar alias", "callback_data": cb_data("cmd:aliases")},
        ])
    return {"inline_keyboard": rows}


def target_actions_keyboard(addr: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "✏️ Baca layar", "callback_data": cb_data(f"read:{addr}")},
                {"text": "⏹️ Stop", "callback_data": cb_data(f"stop:{addr}")},
            ],
            [{"text": "📋 Ganti agen", "callback_data": cb_data("cmd:menu")}],
        ]
    }


MENU_GREETING = (
    "Pilih agen berdasarkan alias herdr-app di bawah.\n"
    "Setelah target aktif dipilih, kirim pesan biasa untuk mengirim ke agen itu — "
    "atau cukup Reply pesan notifikasi dari agen mana pun."
)

HELP_TEXT = (
    "Panduan herdr-tg-private (chat pribadi)\n\n"
    "Cara paling mudah:\n"
    "• Kirim /menu atau tekan tombol nama alias (mis. 🟢 wawan) untuk memilih target aktif.\n"
    "• Setelah itu kirim pesan biasa (tanpa /) untuk mengirim ke target aktif.\n"
    "• Bisa juga Reply langsung pesan notifikasi dari agen mana pun — balasan otomatis masuk ke agen pemilik pesan itu, meskipun target aktif sedang agen lain.\n\n"
    "Status ikon tombol: 🟢 idle/done, ⏳ working, 🔴 blocked (menunggu konfirmasi), ⚪ lainnya.\n"
    "Bila agen 🔴 blocked, bot tidak meneruskan teks biasa ke dialog izin demi keamanan.\n\n"
    "Daftar perintah:\n"
    "• /agents — daftar alias, alamat, status, dan tugas singkat.\n"
    "• /use <alias> — pilih target aktif (bisa juga pakai alamat t...).\n"
    "• /send <alias> <pesan> — kirim ke alias tertentu tanpa mengubah target aktif.\n"
    "• /read <alias> — baca potongan layar agen (rahasia disamarkan).\n"
    "• /key <alias> <tombol...> — tekan tombol, mis. /key wawan enter atau /key wawan down enter.\n"
    "• /force <alias> <teks> — kirim teks paksa (hc send --force) bila memang ingin menjawab dialog.\n"
    "• /stop <alias> — hentikan turn yang sedang berjalan (hc interrupt).\n"
    "• /status — ringkasan status agen, target aktif, dan bot.\n"
    "• /help — panduan ini.\n\n"
    "Semua pesan di luar chat pribadi Anda atau dari akun lain diabaikan total."
)


# ---------------------------------------------------------------------------
# Engine utama bridge (dipakai oleh `run` dan dapat diuji langsung)
# ---------------------------------------------------------------------------


class PrivateBridge:
    def __init__(
        self,
        cfg: dict[str, Any],
        api: TelegramApi,
        agents: Any,
        state_dir: Path,
        logger: Callable[[str], None] | None = None,
        status_interval: float = 3.0,
        poll_timeout: int = 3,
    ) -> None:
        self.cfg = cfg
        self.api = api
        self.agents = agents
        self.state_dir = Path(state_dir)
        self.log = logger or (lambda msg: print(f"[herdr-tg-private] {mask_secrets(msg)}", flush=True))
        self.status_interval = float(status_interval)
        self.poll_timeout = int(poll_timeout)

        self.state = load_state(self.state_dir)
        self.offset = int(self.state.get("offset") or 0)
        self.active_target: str | None = self.state.get("active_target") or None
        self.prev_status: dict[str, str] = {}
        self._last_status_check = 0.0
        self._bootstrapped = False
        self._net_state: dict[str, float] = {"net_backoff": 1.0}
        self.ignored_updates = 0

    @property
    def operator_user_id(self) -> int:
        return int(self.cfg["operator_user_id"])

    @property
    def chat_id(self) -> int:
        return int(self.cfg["chat_id"])

    def _persist_state(self) -> None:
        self.state["offset"] = self.offset
        self.state["active_target"] = self.active_target
        save_state(self.state_dir, self.state)

    def bootstrap(self) -> None:
        """Snapshot status awal SEMUA agen tanpa mengirim notifikasi apa pun."""
        if self._bootstrapped:
            return
        agents = self.agents.list_agents()
        self.prev_status = {a["addr"]: a["status"] for a in agents}
        self.state["last_status"] = dict(self.prev_status)
        self._last_status_check = time.monotonic()
        self._bootstrapped = True
        self._persist_state()

    def run_loop(self, max_ticks: int | None = None) -> int:
        ticks = 0
        try:
            while not self._bootstrapped:
                try:
                    self.bootstrap()
                except (LocalHcError, OSError) as exc:
                    self.log(f"hc belum merespons saat snapshot awal ({exc}); mencoba lagi dalam 2 detik...")
                    self.api.sleep_fn(2.0)
            while True:
                if max_ticks is not None and ticks >= max_ticks:
                    return 0
                ticks += 1
                self.tick()
        except KeyboardInterrupt:
            return 0

    def tick(self) -> None:
        updates = poll_updates_safe(
            self.api,
            self.offset,
            self.poll_timeout,
            sleep_fn=self.api.sleep_fn,
            logger=self.log,
            net_state=self._net_state,
        )
        if updates:
            ordered = sorted(updates, key=lambda u: int(u.get("update_id") or 0))
            for u in ordered:
                try:
                    uid = int(u.get("update_id") or 0)
                    if uid >= self.offset:
                        self.offset = uid + 1
                    self.handle_update(u)
                except Exception as exc:
                    self.log(f"Kesalahan menangani satu update diabaikan dengan aman: {type(exc).__name__}: {mask_secrets(str(exc))[:120]}")
            self._persist_state()
        elif updates is not None:
            # Cegah spin CPU bila server/mock mengembalikan kosong seketika.
            self.api.sleep_fn(0.05)

        now_m = time.monotonic()
        if now_m - self._last_status_check >= self.status_interval:
            self._last_status_check = now_m
            try:
                self.check_agent_statuses()
            except Exception as exc:
                self.log(f"Gagal memeriksa status agen (dilewati siklus ini): {type(exc).__name__}: {mask_secrets(str(exc))[:120]}")

    # --- Pagar keamanan penerima ---

    def _is_verified_private(self, from_user: dict[str, Any] | None, chat: dict[str, Any] | None) -> bool:
        if not isinstance(from_user, dict) or not isinstance(chat, dict):
            return False
        try:
            uid_ok = int(from_user.get("id")) == self.operator_user_id
            cid_ok = int(chat.get("id")) == self.chat_id
        except (TypeError, ValueError):
            return False
        return uid_ok and cid_ok and chat.get("type") == "private"

    def _log_ignored(self, kind: str) -> None:
        self.ignored_updates += 1
        self.log(f"Mengabaikan update dari non-operator/non-private (jenis={kind}, total_abaikan={self.ignored_updates}); isi pesan tidak dicatat.")

    # --- Pengiriman & pencatatan message_id -> addr ---

    def _send_and_track(
        self,
        text: str,
        addr: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        reply_to_message_id: int | None = None,
    ) -> list[dict[str, Any]]:
        sent = self.api.send_message(self.chat_id, text, reply_markup=reply_markup, reply_to_message_id=reply_to_message_id)
        if addr:
            for m in sent:
                if isinstance(m, dict) and m.get("message_id") is not None:
                    remember_message(self.state, m["message_id"], addr)
            self._persist_state()
        return sent

    def _reply_or_edit(
        self,
        chat_id: int | str,
        message_id: int | None,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        track_addr: str | None = None,
    ) -> None:
        if message_id is not None and int(chat_id) == self.chat_id:
            try:
                edited = self.api.edit_message_text(chat_id, int(message_id), text, reply_markup=reply_markup)
                if edited is not None and track_addr and edited.get("message_id") is not None:
                    remember_message(self.state, edited["message_id"], track_addr)
                    self._persist_state()
                return
            except TelegramApiError as exc:
                self.log(f"editMessageText gagal, fallback ke sendMessage: {exc.description[:100]}")
            except TelegramNetworkError as exc:
                self.log(f"editMessageText jaringan gagal, fallback ke sendMessage: {exc}")
        self._send_and_track(text, addr=track_addr, reply_markup=reply_markup)

    # --- Resolusi referensi alias / alamat ---

    def _find_agents(self) -> list[dict[str, Any]]:
        try:
            return self.agents.list_agents()
        except Exception as exc:
            self.log(f"Gagal mengambil daftar agen: {type(exc).__name__}: {mask_secrets(str(exc))[:120]}")
            return []

    def _agent_by_addr(self, addr: str, agents: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        lst = agents if agents is not None else self._find_agents()
        for a in lst:
            if a["addr"] == addr:
                return a
        return None

    def resolve_ref(self, ref: str, agents: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any] | None, str]:
        """Kembalikan (agent_dict atau None, pesan_kesalahan_bila_gagal)."""
        r = (ref or "").strip()
        if not r:
            return None, "Sebutkan alias agen atau alamat (mis. /use wawan atau /use t3x)."
        lst = agents if agents is not None else self._find_agents()
        if not lst:
            return None, "Tidak ada agen harness live saat ini (atau herdr-app tidak merespons)."

        for a in lst:
            if a["addr"].lower() == r.lower():
                return a, ""
        exact_alias = [a for a in lst if a["alias"].casefold() == r.casefold()]
        if len(exact_alias) == 1:
            return exact_alias[0], ""
        if len(exact_alias) > 1:
            opts = ", ".join(f"{x['alias']} ({x['addr']})" for x in exact_alias)
            return None, f"Alias '{r}' cocok ke beberapa agen: {opts}. Gunakan alamat t... agar tepat."

        raw_matches = []
        for a in lst:
            lb = a.get("labels") or {}
            cands = [lb.get("harness.name"), lb.get("harness.alias")]
            slot_lbl = worker_slot_label(lb) if a.get("role") == "worker" else ""
            if slot_lbl:
                cands.append(slot_lbl)
            if any(str(c).casefold() == r.casefold() for c in cands if c):
                raw_matches.append(a)
        # Dedup berdasarkan addr.
        seen: set[str] = set()
        uniq = []
        for a in raw_matches:
            if a["addr"] not in seen:
                seen.add(a["addr"])
                uniq.append(a)
        if len(uniq) == 1:
            return uniq[0], ""
        if len(uniq) > 1:
            opts = ", ".join(f"{x['alias']} ({x['addr']})" for x in uniq)
            return None, f"Nama '{r}' merujuk ke beberapa agen: {opts}. Pilih lewat /menu atau alamat t...."

        avail = ", ".join(f"{a['alias']} ({a['addr']})" for a in lst)
        return None, f"Alias '{r}' tidak ditemukan. Agen live: {avail}."

    def _set_active_target(self, addr: str | None) -> None:
        self.active_target = addr
        self.state["active_target"] = addr
        self._persist_state()

    # --- Dispatch update ---

    def handle_update(self, u: dict[str, Any]) -> None:
        if not isinstance(u, dict):
            return
        if "callback_query" in u:
            cq = u.get("callback_query") or {}
            if not isinstance(cq, dict):
                return
            msg = cq.get("message") or {}
            from_u = cq.get("from")
            chat = msg.get("chat") if isinstance(msg, dict) else None
            if not self._is_verified_private(from_u, chat):
                self._log_ignored("callback_query")
                return
            cq_id = str(cq.get("id") or "")
            data_cb = str(cq.get("data") or "")
            mid = msg.get("message_id") if isinstance(msg, dict) else None
            self.handle_callback(cq_id, self.chat_id, int(mid) if mid is not None else None, data_cb)
            return

        if "message" in u:
            m = u.get("message") or {}
            if not isinstance(m, dict):
                return
            if not self._is_verified_private(m.get("from"), m.get("chat")):
                self._log_ignored("message")
                return
            text = m.get("text")
            if not isinstance(text, str) or not text.strip():
                self._send_and_track("Bot ini menerima pesan teks. Kirim /menu untuk melihat tombol agen.")
                return
            stripped = text.strip()
            if stripped.startswith("/"):
                head, _, rest = stripped.partition(" ")
                cmd = head[1:].split("@", 1)[0].lower()
                self.handle_command(cmd, rest.strip(), m)
            else:
                self.handle_plain_text(stripped, m)
            return

        # Jenis update lain dari operator (mis. edit) tidak memicu aksi.

    def _build_menu_text(self, agents: list[dict[str, Any]]) -> str:
        if not agents:
            return "Belum ada agen harness live di herdr-app saat ini.\n\n" + MENU_GREETING
        return f"Menu Agen herdr-app ({len(agents)} live):\n\n" + MENU_GREETING

    def send_menu(self) -> None:
        agents = self._find_agents()
        self._send_and_track(self._build_menu_text(agents), reply_markup=build_agents_keyboard(agents))

    def handle_callback(self, cq_id: str, chat_id: int, message_id: int | None, data_cb: str) -> None:
        agents = self._find_agents()

        if data_cb.startswith("pick:"):
            addr = data_cb[5:]
            agent = self._agent_by_addr(addr, agents)
            self.api.answer_callback_query(cq_id, "Target dipilih" if agent else "Agen tidak live")
            if not agent:
                self._reply_or_edit(chat_id, message_id, "Agen itu sudah tidak live di herdr-app. Silakan pilih agen lain.", build_agents_keyboard(agents))
                return
            self._set_active_target(agent["addr"])
            text = (
                f"Target aktif: {agent['alias']}. Kirim pesan biasa sekarang untuk dikirim ke {agent['alias']} "
                f"(atau reply pesan dari agen mana pun)."
            )
            self._reply_or_edit(chat_id, message_id, text, target_actions_keyboard(agent["addr"]), track_addr=agent["addr"])
            return

        if data_cb.startswith("read:"):
            addr = data_cb[5:]
            self.api.answer_callback_query(cq_id, "Membaca layar")
            agent = self._agent_by_addr(addr, agents)
            if not agent:
                self._send_and_track("Agen itu sudah tidak live di herdr-app.")
                return
            self.send_screen_for(agent)
            return

        if data_cb.startswith("stop:"):
            addr = data_cb[5:]
            agent = self._agent_by_addr(addr, agents)
            ok, detail = self.agents.interrupt(addr)
            self.api.answer_callback_query(cq_id, "Stop dikirim" if ok else "Gagal stop")
            label = agent["alias"] if agent else addr
            if ok:
                self._send_and_track(f"⏹️ Perintah stop (interrupt) dikirim ke {label}.", addr=addr if agent else None)
            else:
                self._send_and_track(f"⚠️ Gagal menghentikan {label}: {mask_secrets(detail)[:200]}")
            return

        if data_cb == "cmd:refresh":
            self.api.answer_callback_query(cq_id, "Diperbarui")
            self._reply_or_edit(chat_id, message_id, self._build_menu_text(agents), build_agents_keyboard(agents))
            return

        if data_cb == "cmd:aliases":
            self.api.answer_callback_query(cq_id, "Daftar alias")
            self._send_agents_list(agents)
            return

        if data_cb == "cmd:menu":
            self.api.answer_callback_query(cq_id, "Menu agen")
            self._reply_or_edit(chat_id, message_id, self._build_menu_text(agents), build_agents_keyboard(agents))
            return

        self.api.answer_callback_query(cq_id)

    def _send_agents_list(self, agents: list[dict[str, Any]] | None = None) -> None:
        lst = agents if agents is not None else self._find_agents()
        if not lst:
            self._send_and_track("Tidak ada agen harness (koordinator/worker) yang sedang live di herdr-app.")
            return
        lines = ["Daftar alias agen live di herdr-app:"]
        for a in lst:
            task = short_task(a.get("task"), max_len=40)
            tpart = f" — tugas: {task}" if task else ""
            lines.append(f"{status_icon(a['status'])} {a['alias']} ({a['addr']}) — {a['status']}{tpart}")
        self._send_and_track("\n".join(lines))

    def handle_command(self, cmd: str, rest: str, m: dict[str, Any]) -> None:
        if cmd in ("start", "menu"):
            self.send_menu()
            return

        if cmd == "help":
            self._send_and_track(HELP_TEXT)
            return

        if cmd == "agents":
            self._send_agents_list()
            return

        if cmd == "status":
            self._send_status_summary()
            return

        if cmd == "use":
            ref = rest.strip()
            if not ref:
                self._send_and_track("Format: /use <alias> — contoh: /use wawan atau /use t3x.")
                return
            agent, err = self.resolve_ref(ref)
            if not agent:
                self._send_and_track(err)
                return
            self._set_active_target(agent["addr"])
            text = (
                f"Target aktif: {agent['alias']}. Kirim pesan biasa sekarang untuk dikirim ke {agent['alias']} "
                f"(atau reply pesan dari agen mana pun)."
            )
            self._send_and_track(text, addr=agent["addr"], reply_markup=target_actions_keyboard(agent["addr"]))
            return

        if cmd == "send":
            ref, _, body = rest.partition(" ")
            body = body.strip()
            if not ref or not body:
                self._send_and_track("Format: /send <alias> <pesan> — contoh: /send riwayat-core lanjutkan bagian tes.")
                return
            agent, err = self.resolve_ref(ref)
            if not agent:
                self._send_and_track(err)
                return
            # Tidak mengubah self.active_target.
            self.deliver_to_agent(agent, body, explicit_force=False, context_note=" (tanpa mengubah target aktif)")
            return

        if cmd == "read":
            ref = rest.strip()
            if ref:
                agent, err = self.resolve_ref(ref)
                if not agent:
                    self._send_and_track(err)
                    return
            else:
                if not self.active_target:
                    self._send_and_track("Belum ada target aktif. Sebutkan alias: /read <alias>, atau pilih lewat /menu.")
                    return
                agent = self._agent_by_addr(self.active_target)
                if not agent:
                    self._send_and_track("Target aktif sudah tidak live. Pilih agen lain lewat /menu.")
                    return
            self.send_screen_for(agent)
            return

        if cmd == "key":
            tokens = rest.split()
            if len(tokens) < 2:
                self._send_and_track("Format: /key <alias> <tombol...> — contoh: /key wawan enter atau /key wawan down enter.")
                return
            ref = tokens[0]
            keys = tokens[1:]
            agent, err = self.resolve_ref(ref)
            if not agent:
                self._send_and_track(err)
                return
            ok, detail = self.agents.send_keys(agent["addr"], keys)
            if ok:
                self._send_and_track(f"✅ Tombol {' '.join(keys)} dikirim ke {agent['alias']}.", addr=agent["addr"])
            else:
                self._send_and_track(f"⚠️ Gagal mengirim tombol ke {agent['alias']}: {mask_secrets(detail)[:200]}")
            return

        if cmd == "force":
            ref, _, body = rest.partition(" ")
            body = body.strip()
            if not ref or not body:
                self._send_and_track("Format: /force <alias> <teks> — contoh: /force wawan y (kirim paksa dengan --force).")
                return
            agent, err = self.resolve_ref(ref)
            if not agent:
                self._send_and_track(err)
                return
            ok, detail = self.agents.send_text(agent["addr"], body, force=True)
            if ok:
                self._send_and_track(f"✅ Dikirim paksa (--force) ke {agent['alias']}.", addr=agent["addr"])
            else:
                self._send_and_track(f"⚠️ Gagal mengirim paksa ke {agent['alias']}: {mask_secrets(detail)[:200]}")
            return

        if cmd == "stop":
            ref = rest.strip()
            agent: dict[str, Any] | None = None
            if ref:
                agent, err = self.resolve_ref(ref)
                if not agent:
                    self._send_and_track(err)
                    return
            else:
                if not self.active_target:
                    self._send_and_track("Format: /stop <alias> (atau pilih target aktif dulu lewat /menu).")
                    return
                agent = self._agent_by_addr(self.active_target)
                if not agent:
                    self._send_and_track("Target aktif sudah tidak live. Sebutkan alias: /stop <alias>.")
                    return
            ok, detail = self.agents.interrupt(agent["addr"])
            if ok:
                self._send_and_track(f"⏹️ Perintah stop (interrupt) dikirim ke {agent['alias']}.", addr=agent["addr"])
            else:
                self._send_and_track(f"⚠️ Gagal menghentikan {agent['alias']}: {mask_secrets(detail)[:200]}")
            return

        self._send_and_track(f"Perintah /{cmd} tidak dikenal. Ketik /help untuk daftar perintah.")

    def _send_status_summary(self) -> None:
        agents = self._find_agents()
        counts = {"idle/done": 0, "working": 0, "blocked": 0, "lainnya": 0}
        for a in agents:
            s = a["status"]
            if s in ("idle", "done"):
                counts["idle/done"] += 1
            elif s == "working":
                counts["working"] += 1
            elif s == "blocked":
                counts["blocked"] += 1
            else:
                counts["lainnya"] += 1
        active_line = "belum dipilih"
        if self.active_target:
            ag = self._agent_by_addr(self.active_target, agents)
            if ag:
                active_line = f"{ag['alias']} ({ag['addr']}, {ag['status']})"
            else:
                active_line = f"{self.active_target} (tidak lagi live)"
        bot_name = self.cfg.get("bot_username") or "?"
        lines = [
            "Status herdr-tg-private:",
            f"• Agen live: {len(agents)} (🟢 idle/done: {counts['idle/done']}, ⏳ working: {counts['working']}, 🔴 blocked: {counts['blocked']}, ⚪ lainnya: {counts['lainnya']})",
            f"• Target aktif: {active_line}",
            f"• Bot terhubung: @{bot_name} (ID {self.cfg.get('bot_id')})",
            "• Keamanan: hanya menerima pesan dari operator di chat pribadi ini.",
        ]
        self._send_and_track("\n".join(lines))

    def send_screen_for(self, agent: dict[str, Any]) -> None:
        addr = agent["addr"]
        raw = self.agents.read_screen(addr, lines=60)
        excerpt = clean_screen(raw, max_lines=25, max_chars=0)
        header = f"Layar terakhir {agent['alias']} ({addr}):\n"
        body = excerpt or "(layar kosong / tidak ada teks bermakna)"
        chunks = chunk_text(header + body, MAX_MSG_CHARS)
        for idx, ch in enumerate(chunks):
            sent = self.api.send_message(self.chat_id, ch, reply_markup=target_actions_keyboard(addr) if idx == len(chunks) - 1 else None)
            for m in sent:
                remember_message(self.state, m["message_id"], addr)
        self._persist_state()

    def handle_plain_text(self, text: str, m: dict[str, Any]) -> None:
        agents = self._find_agents()
        target: dict[str, Any] | None = None

        # 1. Reply ke pesan yang pernah dikirim bot untuk agen tertentu -> prioritas utama.
        reply_to = m.get("reply_to_message")
        if isinstance(reply_to, dict) and reply_to.get("message_id") is not None:
            key = str(reply_to["message_id"]).strip()
            mapped_addr = (self.state.get("messages") or {}).get(key)
            if mapped_addr:
                target = self._agent_by_addr(str(mapped_addr), agents)
                if not target:
                    self._send_and_track(f"Agen asal pesan itu ({mapped_addr}) sudah tidak live. Pilih agen lain lewat /menu.")
                    return

        # 2. Target aktif yang masih live.
        if target is None and self.active_target:
            target = self._agent_by_addr(self.active_target, agents)
            if target is None:
                self._set_active_target(None)
                self._send_and_track("Target aktif sebelumnya sudah tidak live. Silakan pilih agen lewat /menu.")
                return

        # 3. Belum ada target — jangan menebak!
        if target is None:
            self._send_and_track(
                "Belum ada target agen yang dipilih. Tekan tombol nama alias lewat /menu atau pakai /use <alias> dulu — pesan Anda belum dikirim ke agen mana pun.",
                reply_markup=build_agents_keyboard(agents),
            )
            return

        self.deliver_to_agent(target, text, explicit_force=False)

    def deliver_to_agent(self, agent: dict[str, Any], text: str, explicit_force: bool = False, context_note: str = "") -> bool:
        addr = agent["addr"]
        # Cek ulang status terkini agen ini bila memungkinkan.
        fresh = self._agent_by_addr(addr)
        if fresh is not None:
            agent = fresh

        if agent["status"] == "blocked" and not explicit_force:
            al = agent["alias"]
            self._send_and_track(
                f"Agen {al} sedang menunggu konfirmasi (blocked). Kirim /key {al} <tombol> (mis. enter, esc, up, down) "
                f"atau /force {al} <teks> bila memang ingin menjawab dialog.",
                addr=addr,
            )
            return False

        ok, detail = self.agents.send_text(addr, text, force=explicit_force)
        if ok:
            self._send_and_track(f"✅ Terkirim ke {agent['alias']}{context_note}.", addr=addr)
            return True
        self._send_and_track(f"⚠️ Gagal mengirim ke {agent['alias']}: {mask_secrets(detail)[:250]}")
        return False

    # --- Notifikasi push perubahan status ---

    def check_agent_statuses(self) -> None:
        if not self._bootstrapped:
            self.bootstrap()
            return
        agents = self._find_agents()
        cur_status = {a["addr"]: a["status"] for a in agents}
        by_addr = {a["addr"]: a for a in agents}

        # Iterasi urut berdasarkan address agar urutan pesan deterministik.
        for addr in sorted(cur_status):
            st = cur_status[addr]
            old = self.prev_status.get(addr)
            agent = by_addr[addr]
            alias = agent["alias"]

            if st == "blocked" and old != "blocked":
                raw = self.agents.read_screen(addr, lines=40)
                excerpt = clean_screen(raw, max_lines=12, max_chars=400) or "(layar tidak tersedia)"
                text = (
                    f"🔴 {alias} menunggu jawaban (blocked)\n\n{excerpt}\n\n"
                    f"Balas pesan ini untuk menjawab / gunakan /key {alias} <tombol> atau /force {alias} <teks>."
                )
                self._send_and_track(text, addr=addr, reply_markup=target_actions_keyboard(addr))

            elif old == "working" and st in ("idle", "done"):
                raw = self.agents.read_screen(addr, lines=40)
                excerpt = clean_screen(raw, max_lines=14, max_chars=600) or "(layar tidak tersedia)"
                text = (
                    f"✅ {alias} selesai bekerja\n\n{excerpt}\n\n"
                    f"Balas pesan ini untuk melanjutkan percakapan dengan {alias}."
                )
                self._send_and_track(text, addr=addr, reply_markup=target_actions_keyboard(addr))

        self.prev_status = cur_status
        self.state["last_status"] = dict(cur_status)
        self._persist_state()


# ---------------------------------------------------------------------------
# File systemd user service & helper manajemen proses
# ---------------------------------------------------------------------------


def systemd_user_dir() -> Path:
    return Path(os.environ.get("HERDR_TG_PRIVATE_SYSTEMD_USER_DIR", str(Path.home() / ".config/systemd/user")))


def unit_file_path() -> Path:
    return systemd_user_dir() / UNIT_NAME


def render_unit() -> str:
    script = str(BRIDGE_SCRIPT)
    return (
        "[Unit]\n"
        "Description=herdr-tg-private — jembatan Telegram pribadi ke alias agen herdr-app\n"
                "ConditionPathExists=%h/.config/herdr-tg-private/config.json\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={APP_DIR}\n"
        f"ExecStart=/usr/bin/python3 {script} run\n"
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "RestartPreventExitStatus=78\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "NoNewPrivileges=true\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def systemctl_cmd() -> str:
    return os.environ.get("HERDR_TG_PRIVATE_SYSTEMCTL_BIN") or "systemctl"


def run_systemctl(args: list[str], timeout: float = 25.0) -> tuple[int, str, str]:
    argv = [systemctl_cmd(), "--user"] + [str(a) for a in args]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 1, "", f"systemctl error: {type(exc).__name__}"


def write_unit_file(force: bool = True) -> Path:
    path = unit_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    content = render_unit()
    if force or not path.exists():
        tmp = path.with_suffix(".service.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    return path


def systemctl_enabled_mode() -> bool:
    return os.environ.get("HERDR_TG_PRIVATE_SKIP_SYSTEMCTL") != "1"


def start_background_service() -> tuple[bool, str]:
    if not systemctl_enabled_mode():
        return False, "systemctl dilewati (HERDR_TG_PRIVATE_SKIP_SYSTEMCTL=1)"
    write_unit_file(force=True)
    run_systemctl(["daemon-reload"])
    run_systemctl(["enable", UNIT_NAME])
    rc, _out, err = run_systemctl(["start", UNIT_NAME], timeout=30.0)
    if rc != 0:
        return False, f"systemctl start gagal: {err or 'lihat journalctl'}"
    # Beri waktu singkat service mengambil lock.
    for _ in range(25):
        active_rc, active_out, _ = run_systemctl(["is-active", UNIT_NAME], timeout=10.0)
        if active_out.strip() == "active":
            return True, "systemd service aktif"
        time.sleep(0.2)
    return False, "Service belum active setelah start; periksa `herdr-tg-private status` dan journalctl."


def lock_is_held(lock_path: Path) -> bool:
    if not lock_path.exists():
        return False
    try:
        fd = os.open(str(lock_path), os.O_RDONLY)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True
    finally:
        os.close(fd)


def default_start_service_cb(cfg_dir: Path, state_dir: Path) -> bool:
    ok, msg = start_background_service()
    if not ok and systemctl_enabled_mode():
        print(f"Peringatan saat menyalakan service: {msg}")
        # Fallback langsung bila systemctl start gagal tetapi systemd user manager tidak merespons.
        return False
    print(msg)
    return ok


# ---------------------------------------------------------------------------
# Wizard setup interaktif (getpass, getMe, pairing /start chat pribadi)
# ---------------------------------------------------------------------------


def _default_ask_secret(prompt: str) -> str:
    return getpass.getpass(prompt)


def _default_ask_line(prompt: str) -> str:
    return input(prompt)


def run_setup(
    ask_secret: Callable[[str], str] | None = None,
    ask_line: Callable[[str], str] | None = None,
    cfg_dir: Path | None = None,
    state_dir: Path | None = None,
    api_base: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    now_fn: Callable[[], float] = time.time,
    start_service_cb: Callable[[], bool] | None = None,
    manage_service: bool | None = None,
    poll_timeout: int = 2,
) -> int:
    """Wizard interaktif. Mengembalikan exit code (0 sukses). Tidak pernah mencetak token."""
    ask_secret = ask_secret or _default_ask_secret
    ask_line = ask_line or _default_ask_line
    cfg_dir = Path(cfg_dir or default_config_dir())
    state_dir = Path(state_dir or default_state_dir())
    if manage_service is None:
        manage_service = os.environ.get("HERDR_TG_PRIVATE_SKIP_SYSTEMCTL") != "1"

    cfg_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(cfg_dir, 0o700)
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    print("=== Setup herdr-tg-private (chat pribadi Telegram 1-on-1, tanpa grup) ===")
    print("Token diketik tersembunyi (getpass), divalidasi ke getMe, lalu disimpan 0600.")

    lock_path = state_dir / LOCK_FILENAME
    lock_fd: int | None = None

    def acquire_wizard_lock() -> bool:
        nonlocal lock_fd
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock_fd = fd
            return True
        except BlockingIOError:
            os.close(fd)
            return False

    # Pastikan tidak ada bridge daemon lain yang sedang polling.
    if not acquire_wizard_lock():
        print("Bridge lokal sedang berjalan (lockfile aktif). Menghentikan service herdr-tg-private dulu...")
        if manage_service and systemctl_enabled_mode():
            run_systemctl(["stop", UNIT_NAME], timeout=25.0)
        for _ in range(25):
            if acquire_wizard_lock():
                break
            sleep_fn(0.2)
        if lock_fd is None:
            print("Gagal mengambil lock: masih ada proses lain yang memegang bridge.lock. Jalankan 'herdr-tg-private stop' lalu coba lagi.")
            return EX_LOCKED

    try:
        chosen_token = ""
        bot_username = ""
        bot_id = 0

        for attempt in range(1, TOKEN_ATTEMPTS + 1):
            try:
                token = (ask_secret("Bot token dari @BotFather (huruf tidak terlihat): ") or "").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nInput dibatalkan oleh pengguna. Setup berhenti tanpa menyimpan apa pun.")
                return 1

            if not token:
                print(f"Token kosong (percobaan {attempt}/{TOKEN_ATTEMPTS}). Silakan ketik ulang.")
                continue

            api = TelegramApi(token, api_base=api_base, sleep_fn=sleep_fn)
            try:
                me = api.get_me()
            except (TelegramApiError, TelegramNetworkError) as exc:
                safe_msg = str(exc).replace(token, "<TOKEN>")
                print(f"Token gagal diverifikasi oleh Telegram (percobaan {attempt}/{TOKEN_ATTEMPTS}): {mask_secrets(safe_msg)}")
                continue

            b_id = int(me.get("id"))
            b_user = str(me.get("username") or "")
            print(f"Bot terverifikasi: @{b_user}")
            if EXPECTED_BOT_ID > 0 and b_id == EXPECTED_BOT_ID:
                print(f"ID bot: {b_id} (sesuai!)")
                try:
                    ans = ask_line("Lanjut pairing bot ini? [Y/n] (Enter = ya): ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nSetup dibatalkan.")
                    return 1
                if ans in ("n", "no", "tidak"):
                    print("Dibatalkan oleh pengguna. Silakan masukkan token lagi.")
                    continue
            elif EXPECTED_BOT_ID > 0:
                print(f"ID bot: {b_id} (berbeda dari angka {EXPECTED_BOT_ID} yang disebut tadi — pastikan ini bot yang dimaksud)")
                try:
                    ans = ask_line("Lanjut? [y/N]: ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nSetup dibatalkan.")
                    return 1
                if ans not in ("y", "ya", "yes"):
                    print("Tidak lanjut untuk ID bot tersebut. Silakan masukkan token lagi bila tersedia.")
                    continue
            else:
                print(f"ID bot: {b_id}")
                try:
                    ans = ask_line("Lanjut pairing bot ini? [Y/n] (Enter = ya): ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nSetup dibatalkan.")
                    return 1
                if ans not in ("", "y", "ya", "yes"):
                    print("Dibatalkan oleh pengguna. Silakan masukkan token lagi.")
                    continue

            chosen_token = token
            bot_username = b_user
            bot_id = b_id
            break

        if not chosen_token:
            print(f"Gagal mendapatkan token bot yang valid dalam {TOKEN_ATTEMPTS}x percobaan. Tidak ada config yang disimpan.")
            return 1

        api = TelegramApi(chosen_token, api_base=api_base, sleep_fn=sleep_fn)
        link = f"https://t.me/{bot_username}" if bot_username else "(username bot tidak tersedia dari getMe)"
        print("\nSilakan hubungkan chat pribadi Anda dengan bot ini:")
        print(f"  {link}")
        print(
            "Buka tautan di atas di aplikasi Telegram (di HP atau desktop), tekan tombol START / Kirim pesan apa saja ke bot "
            f"dalam waktu {SETUP_TIMEOUT_SECONDS // 60} menit..."
        )
        print("Catatan: hanya pesan dari chat pribadi (private) yang diambil; pesan grup atau chat lain diabaikan.")

        offset = 0
        # Mulai dari offset awal queue saat ini agar pesan lama sebelum link tidak terbaca sebagai pairing baru.
        try:
            initial = api.get_updates(offset=None, timeout=0, limit=100)
            for u in initial:
                offset = max(offset, int(u.get("update_id") or 0) + 1)
        except (TelegramApiError, TelegramNetworkError):
            offset = 0

        deadline = now_fn() + SETUP_TIMEOUT_SECONDS
        operator_user_id: int | None = None
        chat_id: int | None = None
        net_state: dict[str, float] = {"net_backoff": 1.0}

        while now_fn() < deadline:
            try:
                updates = poll_updates_safe(api, offset, poll_timeout, sleep_fn=sleep_fn, logger=lambda m: print(f"  [info] {m}"), net_state=net_state)
            except FatalBridgeError as exc:
                print(f"Token tidak lagi berlaku saat menunggu pairing: {exc}")
                return 1

            if not updates:
                continue

            ordered = sorted(updates, key=lambda u: int(u.get("update_id") or 0))
            for u in ordered:
                uid = int(u.get("update_id") or 0)
                if uid >= offset:
                    offset = uid + 1

            private_msgs = []
            for u in ordered:
                m = u.get("message") if isinstance(u, dict) else None
                if not isinstance(m, dict):
                    continue
                chat = m.get("chat") or {}
                sender = m.get("from") or {}
                if chat.get("type") != "private":
                    continue
                if sender.get("is_bot"):
                    continue
                if sender.get("id") is None or chat.get("id") is None:
                    continue
                private_msgs.append(m)

            if not private_msgs:
                continue

            # Prioritaskan pesan /start dari chat pribadi; bila tidak ada, ambil pesan pertama pengguna di chat pribadi.
            start_msgs = [m for m in private_msgs if str(m.get("text") or "").strip().startswith("/start")]
            chosen = (start_msgs or private_msgs)[0]
            operator_user_id = int(chosen["from"]["id"])
            chat_id = int(chosen["chat"]["id"])
            print(f"Terhubung dengan operator Telegram: user_id={operator_user_id}, chat_id={chat_id} (private).")
            break

        if operator_user_id is None or chat_id is None:
            print("Waktu tunggu 10 menit habis dan belum ada /start dari chat pribadi. Token tidak disimpan.")
            print("Silakan jalankan ulang `herdr-tg-private setup` bila Anda sudah siap menekan Start.")
            return 1

        cfg = {
            "version": VERSION,
            "bot_token": chosen_token,
            "bot_username": bot_username,
            "bot_id": bot_id,
            "operator_user_id": operator_user_id,
            "chat_id": chat_id,
            "created_at": now_iso(),
        }
        cp = config_path_for(cfg_dir)
        atomic_write_json(cp, cfg, mode=0o600, dir_mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(cp, 0o600)
        mode_oct = oct(stat.S_IMODE(os.stat(cp).st_mode))[2:]
        print(f"Konfigurasi tersimpan di {cp} (permission 0{mode_oct}, folder 0700). Token tidak disalin ke state.json.")

        # Siapkan state.json awal tanpa token dan dengan offset sudah melewati update pairing.
        st = default_state()
        st["offset"] = offset
        save_state(state_dir, st)

        # Wizard sudah berhenti memanggil getUpdates sejak baris ini. Pesan sambutan dikirim SEKALI
        # lewat sendMessage (bukan getUpdates) sambil wizard masih memegang lock.
        adapter = HcAdapter()
        try:
            agents_now = adapter.list_agents()
        except Exception:
            agents_now = []
        welcome_text = (
            f"Halo! herdr-tg-private sudah terhubung ke bot @{bot_username}.\n\n"
            "Tekan tombol alias agen di bawah (nama persis seperti di herdr-app), lalu kirim pesan biasa — "
            "atau Reply pesan notifikasi dari agen mana pun. Ketik /help untuk panduan lengkap."
        )
        try:
            api.send_message(chat_id, welcome_text, reply_markup=build_agents_keyboard(agents_now))
            print("Satu pesan sambutan berisi tombol alias agen sudah dikirim ke chat pribadi Anda di Telegram.")
        except (TelegramApiError, TelegramNetworkError) as exc:
            print(f"Pesan sambutan belum terkirim ({exc}), tetapi config sudah tersimpan. Setelah service aktif kirim /menu di bot.")

        # Lepas bridge.lock SEBELUM service latar belakang mulai polling, tanpa ada getUpdates lain dari wizard.
        if lock_fd is not None:
            with contextlib.suppress(OSError):
                os.close(lock_fd)
            lock_fd = None

        if not manage_service and start_service_cb is None:
            print("Mode uji (manage_service=False): service systemd produksi tidak dinyalakan. Config siap.")
            return 0

        starter = start_service_cb
        if starter is None:
            starter = lambda: default_start_service_cb(cfg_dir, state_dir)

        print("Wizard telah berhenti polling getUpdates dan melepas bridge.lock. Menyalakan service latar belakang...")
        service_ok = False
        try:
            service_ok = bool(starter())
        except Exception as exc:
            print(f"Pemanggil service gagal: {type(exc).__name__}: {exc}")

        if service_ok:
            print("Service herdr-tg-private berjalan di background. Selesai!")
            print("Perintah berguna: herdr-tg-private status | stop | restart")
            return 0

        print("Config sudah tersimpan, tetapi service latar belakang belum berhasil dinyalakan otomatis.")
        print("Coba jalankan manual: herdr-tg-private start   (atau systemctl --user start herdr-tg-private.service)")
        return 1
    finally:
        if lock_fd is not None:
            with contextlib.suppress(OSError):
                os.close(lock_fd)
            lock_fd = None


# ---------------------------------------------------------------------------
# Perintah CLI (run, start, stop, restart, status)
# ---------------------------------------------------------------------------


def cmd_run() -> int:
    ensure_local_bin_on_path()
    cfg_dir = default_config_dir()
    state_dir = default_state_dir()
    cfg = load_config(cfg_dir)
    if cfg is None:
        print(
            f"config.json belum ada atau belum lengkap di {config_path_for(cfg_dir)}. "
            "Jalankan 'herdr-tg-private setup' terlebih dahulu.",
            file=sys.stderr,
        )
        return EX_CONFIG

    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(state_dir, 0o700)
    lock_path = state_dir / LOCK_FILENAME
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Bridge sudah berjalan di proses lain (bridge.lock sedang dipegang). Menolak polling ganda.", file=sys.stderr)
            os.close(fd)
            return EX_LOCKED

        # Kita pemegang lock singleton.
        pid_file = state_dir / PID_FILENAME
        atomic_write_json(pid_file, {"pid": os.getpid(), "started_at": now_iso()}, mode=0o600, dir_mode=0o700)

        def _stop_handler(signum: int, frame: Any) -> None:
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, _stop_handler)
        signal.signal(signal.SIGINT, _stop_handler)

        api_base = os.environ.get("HERDR_TG_PRIVATE_API_BASE")
        api = TelegramApi(str(cfg["bot_token"]), api_base=api_base)
        agents = HcAdapter()
        poll_timeout = int(os.environ.get("HERDR_TG_PRIVATE_POLL_TIMEOUT", "3"))
        status_interval = float(os.environ.get("HERDR_TG_PRIVATE_STATUS_INTERVAL", "3"))

        bridge = PrivateBridge(
            cfg=cfg,
            api=api,
            agents=agents,
            state_dir=state_dir,
            status_interval=status_interval,
            poll_timeout=poll_timeout,
        )
        try:
            bridge.run_loop()
        except FatalBridgeError as exc:
            print(f"Bridge berhenti (kesalahan fatal): {exc}", file=sys.stderr)
            return EX_CONFIG
        except KeyboardInterrupt:
            pass
        finally:
            with contextlib.suppress(OSError):
                pid_file.unlink()
        print("Bridge berhenti dengan bersih.")
        return 0
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def cmd_start() -> int:
    cfg = load_config(default_config_dir())
    if cfg is None:
        print("Belum ada config.json yang valid. Jalankan `herdr-tg-private setup` dulu sebelum start.", file=sys.stderr)
        return EX_CONFIG
    if not systemctl_enabled_mode():
        print("systemd dilewati oleh konfigurasi lingkungan.")
        return 0
    write_unit_file(force=True)
    run_systemctl(["daemon-reload"])
    rc, _o, err = run_systemctl(["start", UNIT_NAME], timeout=30.0)
    if rc != 0:
        print(f"Gagal start service: {err}", file=sys.stderr)
        return 1
    _rc, out, _e = run_systemctl(["is-active", UNIT_NAME])
    print(f"herdr-tg-private start: ActiveState={out or 'unknown'}")
    return 0 if out.strip() == "active" else 1


def cmd_stop() -> int:
    if systemctl_enabled_mode():
        rc, _o, err = run_systemctl(["stop", UNIT_NAME], timeout=30.0)
        if rc != 0:
            print(f"systemctl stop mengembalikan kode {rc}: {err or 'unit mungkin sudah berhenti'}")
        else:
            print("herdr-tg-private: perintah stop dikirim ke systemd.")
    else:
        print("systemd dilewati oleh konfigurasi lingkungan.")
    # Verifikasi lock lepas dalam beberapa detik.
    lp = default_state_dir() / LOCK_FILENAME
    for _ in range(20):
        if not lock_is_held(lp):
            break
        time.sleep(0.1)
    return 0


def cmd_restart() -> int:
    cfg = load_config(default_config_dir())
    if cfg is None:
        print("Belum ada config.json yang valid. Jalankan `herdr-tg-private setup` dulu sebelum restart.", file=sys.stderr)
        return EX_CONFIG
    if not systemctl_enabled_mode():
        print("systemd dilewati oleh konfigurasi lingkungan.")
        return 0
    write_unit_file(force=True)
    run_systemctl(["daemon-reload"])
    rc, _o, err = run_systemctl(["restart", UNIT_NAME], timeout=30.0)
    if rc != 0:
        print(f"Gagal restart service: {err}", file=sys.stderr)
        return 1
    _rc, out, _e = run_systemctl(["is-active", UNIT_NAME])
    print(f"herdr-tg-private restart: ActiveState={out or 'unknown'}")
    return 0 if out.strip() == "active" else 1


def cmd_status() -> int:
    ensure_local_bin_on_path()
    cfg_dir = default_config_dir()
    state_dir = default_state_dir()
    cp = config_path_for(cfg_dir)
    cfg = load_config(cfg_dir)

    print("=== Status herdr-tg-private ===")
    if cfg is None:
        print(f"config.json: BELUM ADA / belum lengkap ({cp}) — menunggu `herdr-tg-private setup`.")
        if cp.exists():
            print("  (File ada tetapi field wajib belum lengkap; periksa ulang setup.)")
    else:
        mode = oct(stat.S_IMODE(os.stat(cp).st_mode))[2:]
        print(f"config.json: ADA ({cp}, permission 0{mode})")
        print(f"  Bot: @{cfg.get('bot_username')} (ID {cfg.get('bot_id')}) | token: <tersimpan>")
        print(f"  Operator user_id: {cfg.get('operator_user_id')} | chat_id (private): {cfg.get('chat_id')}")

    # Status systemd (read-only).
    unit_path = unit_file_path()
    print(f"Unit systemd user: {unit_path} ({'ada' if unit_path.exists() else 'belum dibuat'})")
    if systemctl_enabled_mode():
        _rc, is_enabled, _e = run_systemctl(["is-enabled", UNIT_NAME], timeout=10.0)
        _rc2, is_active, _e2 = run_systemctl(["is-active", UNIT_NAME], timeout=10.0)
        _rc3, show_out, _e3 = run_systemctl(["show", UNIT_NAME, "-p", "MainPID", "-p", "ActiveState", "-p", "SubState"], timeout=10.0)
        props = {}
        for ln in show_out.splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                props[k] = v
        print(f"  systemctl is-enabled: {is_enabled or 'unknown'}")
        print(f"  systemctl is-active:  {is_active or props.get('ActiveState') or 'inactive'} (SubState={props.get('SubState', '?')}, MainPID={props.get('MainPID', '0')})")
        if is_active != "active" and cfg is None:
            print("  Service memang belum berjalan (dilindungi ConditionPathExists=config.json sampai setup selesai).")
    else:
        print("  systemd: dilewati oleh konfigurasi lingkungan (HERDR_TG_PRIVATE_SKIP_SYSTEMCTL=1).")

    lp = state_dir / LOCK_FILENAME
    held = lock_is_held(lp)
    print(f"Singleton bridge.lock: {'SEDANG DIPEGANG (ada poller aktif)' if held else 'bebas'}")

    st = load_state(state_dir)
    sp = state_path_for(state_dir)
    if sp.exists():
        mode = oct(stat.S_IMODE(os.stat(sp).st_mode))[2:]
        print(f"state.json: ada (permission 0{mode}, tanpa token) | offset={st['offset']} | active_target={st.get('active_target') or '-'} | terlacak pesan={len(st['messages'])}")
    else:
        print("state.json: belum ada (dibuat setelah setup/daemon berjalan).")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0].strip().lower() if args else "status"
    if cmd == "setup":
        return run_setup()
    if cmd == "run":
        return cmd_run()
    if cmd == "start":
        return cmd_start()
    if cmd == "stop":
        return cmd_stop()
    if cmd == "restart":
        return cmd_restart()
    if cmd == "status":
        return cmd_status()
    print("Pemakaian: herdr-tg-private <setup|run|start|stop|restart|status>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
