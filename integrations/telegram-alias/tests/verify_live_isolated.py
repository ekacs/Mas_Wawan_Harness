#!/usr/bin/env python3
"""Verifikasi LIVE aman dengan binary herdr & hc asli.

Keamanan:
1. Sesuai aturan keselamatan Herdr, SEMUA perintah mutasi diarahkan ke sesi Herdr TUI
   bernama khusus uji (`tg-alias-e2e-<pid>`) yang dibuat & dihapus oleh skrip ini sendiri.
   Sesi `default` TIDAK PERNAH di-rename/ditutup/diubah.
2. Sebelum & sesudah semua langkah, skrip mengambil snapshot read-only `tab list`,
   `agent list`, `workspace list`, `pane list` pada sesi `default` dan membuktikan
   isinya 100% identik (termasuk setelah `--dry-run` yang diarahkan ke sesi default).
3. Memakai sumber label NYATA dari `hc` (herdr-app) dan `herdr-app ls`.
4. Membersihkan HANYA sesi uji miliknya sendiri di blok `finally`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "tg_alias_sync.py"
sys.path.insert(0, str(HERE))
import tg_alias_sync as mod  # noqa: E402


def run(argv: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def herdr_sess(sess: str | None, args: list[str], timeout: int = 20) -> dict:
    argv = ["herdr"]
    if sess:
        argv += ["--session", sess]
    argv += args
    p = run(argv, timeout=timeout)
    obj = json.loads(p.stdout)
    if obj.get("error"):
        raise RuntimeError(f"herdr {' '.join(args)} error: {obj['error']}")
    return obj.get("result", {})


def snap_tui(sess: str | None) -> str:
    data = {
        "tabs": herdr_sess(sess, ["tab", "list"]).get("tabs", []),
        "agents": herdr_sess(sess, ["agent", "list"]).get("agents", []),
        "workspaces": herdr_sess(sess, ["workspace", "list"]).get("workspaces", []),
        "panes": herdr_sess(sess, ["pane", "list"]).get("panes", []),
    }
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def pgrep_opencode() -> set[str]:
    p = run(["pgrep", "-af", "opencode"])
    return {line.strip() for line in p.stdout.splitlines() if line.strip() and "pgrep" not in line}


REPORT: dict = {"checks": [], "ok": True}


def main() -> int:
    report = REPORT

    def check(name: str, cond: bool, detail: object = None):
        report["checks"].append({"name": name, "ok": bool(cond), "detail": detail})
        if not cond:
            report["ok"] = False
            raise AssertionError(f"CHECK GAGAL: {name} -> {detail}")

    # 1. Keadaan bot Telegram resmi (masked) & keberadaan config.json.
    plugin_status = mod.invoke_official_action(
        mod.Runner(herdr_bin="herdr"), "status", wait_seconds=8.0
    )
    report["telegram_plugin_at_test"] = plugin_status

    # 2. Alias yang dihitung dari label herdr-app NYATA saat ini.
    cfg_default = mod.load_config(None)
    engine0 = mod.SyncEngine(mod.Runner(), cfg_default, {"version": 1, "bindings": []})
    src_aliases = engine0.compute_source_aliases()
    report["herdr_app_live_aliases"] = src_aliases

    # 3. Snapshot sesi default sebelum apa pun.
    default_before = snap_tui(None)
    default_panes = herdr_sess(None, ["pane", "list"]).get("panes", [])
    non_agent_pane_id = default_panes[0]["pane_id"] if default_panes else "w1:p2"
    tabs_before = herdr_sess(None, ["tab", "list"]).get("tabs", [])
    sample_tab_id = tabs_before[0]["tab_id"] if tabs_before else "w1:t1"

    with tempfile.TemporaryDirectory(prefix="tg-alias-live-") as tmp_s:
        tmp = Path(tmp_s)
        state_default_dry = tmp / "state-dry-default"
        map_default_dry = tmp / "mappings-dry-default.json"
        map_default_dry.write_text(json.dumps({
            "version": 1,
            "bindings": [
                # Binding ini SENGAJA mengarah ke tab & pane non-agen milik user di sesi default
                # untuk membuktikan bahwa --dry-run benar-benar tidak mengubah apa pun
                # dan pagar pane non-agen menolak --once.
                {"id": "dry-user-tab", "source": {"terminal": "t3x"},
                 "target": {"tab_id": sample_tab_id}, "alias_override": "wawan"},
                {"id": "dry-nonagent-pane", "source": {"terminal": "t3z"},
                 "target": {"pane_id": non_agent_pane_id}},
            ],
        }))

        base_dry = [
            sys.executable, str(SCRIPT),
            "--mappings", str(map_default_dry),
            "--state-dir", str(state_default_dry),
        ]
        pd = run(base_dry + ["--dry-run", "--json"])
        check("default_dry_run_rc0", pd.returncode == 0, pd.stderr)
        pd_obj = json.loads(pd.stdout)
        check("default_dry_run_state_dir_not_created", not state_default_dry.exists())
        check("default_dry_run_planned_positive", pd_obj["changes"] >= 1, pd_obj["changes"])
        check("default_dry_run_zero_mutations", snap_tui(None) == default_before)
        skipped_dry = {i["binding_id"]: i for i in pd_obj["items"] if i.get("status") == "skipped"}
        check("default_nonagent_pane_rejected_in_plan", "dry-nonagent-pane" in skipped_dry, skipped_dry)

        # 4. Sesi Herdr TUI terisolasi milik tes ini.
        sess = f"tg-alias-e2e-{os.getpid()}"
        logf = open(tmp / "test-server.log", "w")
        proc = subprocess.Popen(["herdr", "--session", sess, "server"], stdout=logf, stderr=logf)
        sock = Path.home() / f".config/herdr/sessions/{sess}/herdr.sock"
        try:
            running = False
            for _ in range(60):
                if sock.exists():
                    st = run(["herdr", "--session", sess, "status"], timeout=5)
                    if "status: running" in st.stdout:
                        running = True
                        break
                time.sleep(0.1)
            check("isolated_session_running", running)

            cwd_test = tmp / "cwd-uji"
            cwd_test.mkdir()
            ws_res = herdr_sess(sess, ["workspace", "create", "--label", "WS-Uji", "--cwd", str(cwd_test), "--no-focus"])
            ws_id = ws_res["workspace"]["workspace_id"]
            tab1_id = ws_res["tab"]["tab_id"]
            pane1_id = ws_res["root_pane"]["pane_id"]

            t2 = herdr_sess(sess, ["tab", "create", "--workspace", ws_id, "--label", "TabDua", "--cwd", str(cwd_test), "--no-focus"])["tab"]["tab_id"]
            t3 = herdr_sess(sess, ["tab", "create", "--workspace", ws_id, "--label", "TabTiga", "--cwd", str(cwd_test), "--no-focus"])["tab"]["tab_id"]
            t4_res = herdr_sess(sess, ["tab", "create", "--workspace", ws_id, "--label", "TabShell", "--cwd", str(cwd_test), "--no-focus"])
            t4_id = t4_res["tab"]["tab_id"]
            pane4_id = t4_res["root_pane"]["pane_id"]

            # Pane agen TUI sungguhan di tab3 (kita cari pane_id tab3 lewat pane list).
            panes_now = herdr_sess(sess, ["pane", "list"]).get("panes", [])
            pane3_id = next(p["pane_id"] for p in panes_now if p["tab_id"] == t3)

            ag_res = herdr_sess(sess, ["agent", "start", "asliagen", "--kind", "opencode", "--pane", pane3_id, "--timeout", "25000"], timeout=35)
            check("live_tui_agent_started", ag_res.get("agent", {}).get("name") == "asliagen", ag_res.get("type"))

            # Binding ke sumber herdr-app NYATA yang sedang live sekarang.
            live_by_role = {r["role"]: r for r in src_aliases}
            coords = [r for r in src_aliases if r["role"] == "coordinator"]
            workers = [r for r in src_aliases if r["role"] == "worker"]
            check("real_harness_sources_found", len(coords) >= 1 and len(workers) >= 3, src_aliases)

            c_term = coords[0]["terminal"]
            w1_term, w2_term, w3_term = workers[0]["terminal"], workers[1]["terminal"], workers[2]["terminal"]
            c_alias = coords[0]["desired_alias"]
            w1_alias = workers[0]["desired_alias"]
            w2_alias = workers[1]["desired_alias"]
            w2_agent_name = mod.to_agent_name(w2_alias)
            w3_alias = workers[2]["desired_alias"]

            cfg_live = dict(mod.DEFAULT_CONFIG)
            cfg_live.update({
                "herdr_session": sess,
                "worker_style": "name_or_slot",
                "default_workspace_label": "auto",
                "workspace_label_mode": "managed_only",
            })
            cfg_path = tmp / "config-live.json"
            cfg_path.write_text(json.dumps(cfg_live))
            map_path = tmp / "mappings-live.json"
            bindings_live = [
                {"id": "live-coord-tab", "source": {"terminal": c_term}, "target": {"tab_id": t2}},
                {"id": "live-w1-tab", "source": {"terminal": w1_term}, "target": {"tab_id": tab1_id}},
                {"id": "live-w2-agent", "source": {"terminal": w2_term}, "target": {"pane_id": pane3_id}, "apply_mode": "agent"},
                # Target pane shell non-agen (TabShell) -> HARUS DITOLAK walau --once nyata!
                {"id": "live-unsafe-pane", "source": {"terminal": w3_term}, "target": {"pane_id": pane4_id}},
            ]
            map_path.write_text(json.dumps({"version": 1, "bindings": bindings_live}))

            base_live = [
                sys.executable, str(SCRIPT),
                "--config", str(cfg_path), "--mappings", str(map_path),
                "--state-dir", str(tmp / "state-live"), "--herdr-session", sess,
            ]

            # 4a. DRY-RUN pada sesi terisolasi -> state TUI harus identik sebelum-sesudah.
            iso_before_dry = snap_tui(sess)
            pdry = run(base_live + ["--dry-run", "--json"])
            check("iso_dry_run_rc0", pdry.returncode == 0, pdry.stderr)
            pdry_obj = json.loads(pdry.stdout)
            check("iso_dry_run_planned_changes_positive", pdry_obj["changes"] > 0, pdry_obj["changes"])
            check("iso_dry_run_no_mutation_real_tui", snap_tui(sess) == iso_before_dry)
            items_dry = {i["binding_id"]: i for i in pdry_obj["items"]}
            report["isolated_dry_run_plan_items"] = pdry_obj["items"]

            # 4b. ONCE pertama -> terapkan nyata.
            p1 = run(base_live + ["--once", "--json"])
            check("iso_once1_rc0", p1.returncode == 0, p1.stdout + p1.stderr)
            p1_obj = json.loads(p1.stdout)
            check("iso_once1_zero_failed", p1_obj["failed_count"] == 0, p1_obj.get("failed"))

            tabs_after1 = {t["tab_id"]: t["label"] for t in herdr_sess(sess, ["tab", "list"])["tabs"]}
            agents_after1 = {a["pane_id"]: a for a in herdr_sess(sess, ["agent", "list"])["agents"]}
            wss_after1 = {w["workspace_id"]: w["label"] for w in herdr_sess(sess, ["workspace", "list"])["workspaces"]}
            tab1_orig_label = iso_before_dry and next(t["label"] for t in json.loads(iso_before_dry)["tabs"] if t["tab_id"] == tab1_id)
            tab2_orig_label = next(t["label"] for t in json.loads(iso_before_dry)["tabs"] if t["tab_id"] == t2)

            check("real_tab_renamed_coordinator", tabs_after1[t2] == c_alias, {t2: tabs_after1[t2], "want": c_alias})
            check("real_tab_renamed_worker", tabs_after1[tab1_id] == w1_alias, {tab1_id: tabs_after1[tab1_id], "want": w1_alias})
            check("real_agent_renamed_worker", agents_after1[pane3_id].get("name") == w2_agent_name, agents_after1[pane3_id].get("name"))
            check("real_nonagent_shell_tab_untouched", tabs_after1[t4_id] == "TabShell", tabs_after1[t4_id])
            check("real_workspace_label_managed_only", wss_after1[ws_id] == "Github", wss_after1[ws_id])
            check("unsafe_pane_marked_skipped", items_dry["live-unsafe-pane"]["status"] == "skipped")
            items_once1 = {i["binding_id"]: i for i in p1_obj["items"]}
            check("once1_unsafe_pane_skipped", items_once1["live-unsafe-pane"]["status"] == "skipped")

            # 4c. ONCE kedua -> 0 perubahan pada TUI nyata.
            snap_mid = snap_tui(sess)
            p2 = run(base_live + ["--once", "--json"])
            p2_obj = json.loads(p2.stdout)
            check("iso_once2_idempotent_zero_changes", p2_obj["changes"] == 0 and p2_obj["applied_count"] == 0, p2_obj["changes"])
            check("iso_once2_state_identical", snap_tui(sess) == snap_mid)

            # 4d. Rollback dry-run -> tidak mengubah state.
            prd = run(base_live + ["--rollback", "--dry-run", "--json"])
            check("rollback_dry_run_rc0", prd.returncode == 0, prd.stderr)
            check("rollback_dry_run_no_change", snap_tui(sess) == snap_mid)

            # 4e. Rollback nyata -> semua label & nama agen kembali persis seperti awal.
            prb = run(base_live + ["--rollback", "--json"])
            prb_obj = json.loads(prb.stdout)
            check("rollback_once_rc0", prb.returncode == 0, prb.stdout + prb.stderr)
            check("rollback_zero_failed", prb_obj["failed_count"] == 0, prb_obj.get("failed"))
            tabs_rb = {t["tab_id"]: t["label"] for t in herdr_sess(sess, ["tab", "list"])["tabs"]}
            agents_rb = {a["pane_id"]: a for a in herdr_sess(sess, ["agent", "list"])["agents"]}
            wss_rb = {w["workspace_id"]: w["label"] for w in herdr_sess(sess, ["workspace", "list"])["workspaces"]}
            check("rollback_tab_labels_restored", tabs_rb[tab1_id] == tab1_orig_label and tabs_rb[t2] == tab2_orig_label,
                  {"tab1": tabs_rb[tab1_id], "tab2": tabs_rb[t2]})
            check("rollback_agent_name_restored", agents_rb[pane3_id].get("name") == "asliagen", agents_rb[pane3_id].get("name"))
            check("rollback_workspace_restored", wss_rb[ws_id] == "WS-Uji", wss_rb[ws_id])

            report["live_examples_applied_then_rolled_back"] = [
                {
                    "source_terminal": it.get("source_terminal"),
                    "role": it.get("role"),
                    "base_alias": it.get("base_alias"),
                    "tab_id": it.get("tab_id"),
                    "applied_tab_label_seen_on_real_tui": (
                        tabs_after1.get(it["tab_id"]) if it.get("tab_id") else None
                    ),
                    "predicted_topic_title": it.get("predicted_topic_title"),
                }
                for it in p1_obj["items"] if it.get("status") in ("ok", "noop")
            ]
        finally:
            # Hentikan & hapus HANYA sesi uji milik skrip ini.
            with contextlib_suppress_all():
                run(["herdr", "session", "stop", sess, "--json"], timeout=15)
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
            with contextlib_suppress_all():
                run(["herdr", "session", "delete", sess, "--json"], timeout=15)
            logf.close()

    # 5. Bukti akhir: sesi default 100% identik dan tidak ada agen uji tersisa.
    default_after = snap_tui(None)
    check("default_session_untouched_end_to_end", default_after == default_before)
    sessions_out = run(["herdr", "session", "list"]).stdout
    report["herdr_sessions_after"] = sessions_out
    check("only_default_session_remains", "tg-alias" not in sessions_out, sessions_out)

    # Cek status plugin sekali lagi di akhir verifikasi.
    report["telegram_plugin_final"] = mod.invoke_official_action(
        mod.Runner(herdr_bin="herdr"), "status", wait_seconds=8.0
    )
    return 0 if report["ok"] else 1


class contextlib_suppress_all:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return True


if __name__ == "__main__":
    out_path = Path("/tmp/opencode/tg-alias-sync/live-verify-result.json")
    rc = 1
    err = None
    try:
        rc = main()
    except Exception as exc:
        err = str(exc)
        REPORT["ok"] = False
    finally:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(REPORT, ensure_ascii=False, indent=2))
    print("REPORT_FILE:", str(out_path))
    print("OVERALL_OK:", REPORT["ok"], "checks_total:", len(REPORT["checks"]), "checks_passed:", sum(1 for c in REPORT["checks"] if c["ok"]))
    for c in REPORT["checks"]:
        if not c["ok"]:
            print("FAILED_CHECK:", c)
    if err:
        print("ERROR:", err)
    sys.exit(rc)
