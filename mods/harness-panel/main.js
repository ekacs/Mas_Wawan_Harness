import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import {
  spaces, panes, agents, terminals, theme, run, notify, exec, pickFolder,
  checking, window, layoutOptions, appHome, nextCommand, home,
} from "herdr";
import { coordinatorCloseBlockReason, tabCloseBlockReason } from "./guard.js";

const MAX_WORKERS = 13;

// 6 status dengan label teks + warna berbeda
const STATUS_META = {
  working: { text: "Sedang bekerja", color: "#eab308" },
  antri: { text: "Antri", color: "#38bdf8" },
  idle: { text: "Idle", color: "#94a3b8" },
  blocked: { text: "Menunggu konfirmasi", color: "#f97316" },
  done: { text: "Selesai", color: "#22c55e" },
  error: { text: "Error", color: "#ef4444" },
};

function statusKeyOf(raw) {
  if (raw === "working" || raw === "antri" || raw === "idle" || raw === "done" || raw === "error") return raw;
  if (raw === "blocked") return "blocked";
  return "idle";
}

function statusColorSafe(t, status) {
  return t[status] ?? t.dim;
}

function baseName(p) {
  if (!p) return "";
  const s = p.replace(/\/+$/, "");
  return s.split("/").pop() || "/";
}

function shortHome(cwd, homeDir) {
  if (!cwd) return "";
  if (homeDir && (cwd === homeDir || cwd.startsWith(homeDir + "/"))) return "~" + cwd.slice(homeDir.length);
  return cwd;
}

function fmtInt(n) {
  return String(Math.round(n || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

function fmtTokCompact(n) {
  n = Number(n || 0);
  if (n >= 1_000_000_000) return (n / 1_000_000_000).toFixed(2).replace(".", ",") + " miliar";
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(2).replace(".", ",") + " jt";
  if (n >= 1_000) return (n / 1_000).toFixed(1).replace(".", ",") + " rb";
  return String(Math.round(n));
}

function fmtUsd(x) {
  x = Number(x || 0);
  if (x >= 100) return "$" + x.toFixed(2);
  if (x >= 1) return "$" + x.toFixed(3);
  if (x > 0) return "$" + x.toFixed(4);
  return "$0.00";
}

function fmtDurParts(ms) {
  const totalMin = Math.floor(Math.max(0, Number(ms || 0)) / 60000);
  const d = Math.floor(totalMin / 1440);
  const h = Math.floor((totalMin % 1440) / 60);
  const m = totalMin % 60;
  return { d, h, m, text: `${d} hari ${h} jam ${m} menit` };
}

export default class HarnessPanel extends View {
  init(_props, cx) {
    this.script = `${appHome()}/mods/harness-panel/scripts/harness.py`;
    this.usageScript = `${appHome()}/mods/harness-panel/scripts/usage_stats.py`;
    this.busy = false;
    this.busyLabel = null;
    this.error = null;
    this.notice = null;
    this.addOpen = false;
    this.pickerOpen = false;
    this.bindingSpace = null;
    this.lastCounts = {};
    this.balancing = {};
    this.inputFocused = false;

    // Menubar: hanya satu menu aktif dalam satu waktu: 'utama' | 'riwayat' | 'usage'
    this.activeMenu = "utama";
    try {
      const m = localStorage.getItem("harness.activeMenu");
      if (m === "utama" || m === "riwayat" || m === "usage") this.activeMenu = m;
    } catch {}
    this.scrollUtama = ScrollHandle.new();
    this.scrollSpaces = ScrollHandle.new();
    this.scrollRiwayat = ScrollHandle.new();
    this.scrollUsage = ScrollHandle.new();

    this.usage = null;
    this.usageError = null;
    this.usageBusy = false;
    this.usageUpdatedAt = 0;

    this.input = InputState.new({ placeholder: "Tugas untuk worker baru…" });
    this.input.on("change", (_e, cx2) => { cx2.notify(); });
    this.input.on("submit", (_e, cx2) => {
      const text = (this.input.value() || "").trim();
      const sp = spaces().find(s => s.active);
      if (text && sp) {
        this.addOpen = false;
        this.input.set_value("");
        this.input.blur();
        this.runAction(["spawn", "--space", sp.id, "--task", text], "Menjalankan worker baru…", cx2);
      }
      cx2.notify();
    });
    this.input.on("focus", () => { this.inputFocused = true; });
    this.input.on("blur", () => { this.inputFocused = false; });

    this.renameTarget = null; // { addr, kind: "coordinator"|"worker", current }
    this.renameBusy = false;
    this.renameFocused = false;
    this.renameInput = InputState.new({ placeholder: "Nama baru…" });
    this.renameInput.on("change", (_e, cx2) => cx2.notify());
    this.renameInput.on("submit", (_e, cx2) => { this.submitRename(cx2); });
    this.renameInput.on("focus", () => { this.renameFocused = true; });
    this.renameInput.on("blur", () => { this.renameFocused = false; });

    this.spaceListOpen = true;
    try {
      if (localStorage.getItem("harness.spaceListOpen") === "0") this.spaceListOpen = false;
    } catch {}
    this.spaceAddOpen = false;
    this.spaceNameFocused = false;
    this.spaceNameInput = InputState.new({ placeholder: "Nama space baru (opsional)…" });
    this.spaceNameInput.on("change", (_e, cx2) => cx2.notify());
    this.spaceNameInput.on("submit", (_e, cx2) => { this.submitNewSpace(cx2); });
    this.spaceNameInput.on("focus", () => { this.spaceNameFocused = true; });
    this.spaceNameInput.on("blur", () => { this.spaceNameFocused = false; });

    this.handle = cx.focus_handle();
    if (!checking()) {
      cx.timer.every(2500, (cx2) => {
        const w = window();
        if (w && w.visible === false) return;
        this.tick(cx2);
      });
      cx.timer.every(15000, (cx2) => {
        const w = window();
        if (w && w.visible === false) return;
        this.refreshUsage(cx2, false);
      });
      cx.timer.after(900, (cx2) => {
        this.tick(cx2);
        this.refreshUsage(cx2, false);
      });

      cx.spawn(async (cx2) => {
        for (;;) {
          const c = await nextCommand();
          if (c === "balance") {
            const sp = spaces().find(s => s.active);
            if (sp) this.triggerBalance(sp, true, cx2, true);
          } else if (c === "add") {
            this.openAddFromAnywhere();
          } else if (c === "close-focused-pane") {
            this.closeFocusedPaneGuarded();
          } else if (c === "close-focused-tab") {
            this.closeFocusedTabGuarded();
          } else if (c === "rename-coord") {
            this.renameActiveCoordinatorFromCommand(cx2);
          }
          cx2.notify();
        }
      });
    }
  }

  close() {
    try { this.input?.release(); } catch {}
    try { this.renameInput?.release(); } catch {}
  }

  setMenu(menu, cx, refresh = false) {
    this.activeMenu = menu;
    try { localStorage.setItem("harness.activeMenu", menu); } catch {}
    if (refresh) this.refreshUsage(cx, false);
  }

  refreshUsage(cx, manual = false) {
    if (checking() || !cx || this.usageBusy) return;
    this.usageBusy = true;
    if (manual) {
      this.usageError = null;
      cx.notify();
    }
    cx.spawn(async (cx2) => {
      try {
        const r = await exec("python3", [this.usageScript], { timeout: 25000 });
        if (r.code === 0) {
          const parsed = JSON.parse((r.stdout || "").trim());
          if (parsed && parsed.ok) {
            this.usage = parsed;
            this.usageUpdatedAt = Date.now();
            this.usageError = null;
          } else {
            this.usageError = "Format data penggunaan tidak valid";
          }
        } else {
          this.usageError = (r.stderr || r.stdout || "Gagal membaca data penggunaan").slice(0, 200);
        }
      } catch (e) {
        this.usageError = String(e).slice(0, 200);
      }
      this.usageBusy = false;
      cx2.notify();
    });
  }

  liveMaps() {
    const terms = terminals();
    const termByAddr = new Map(terms.map(t => [t.address, t]));
    const ps = panes();
    const paneByTerm = new Map();
    for (const p of ps) {
      if (p.terminal && !paneByTerm.has(p.terminal)) paneByTerm.set(p.terminal, p);
    }
    const ags = agents();
    const agByAddr = new Map(ags.map(a => [a.address, a]));
    return { terms, termByAddr, ps, paneByTerm, ags, agByAddr };
  }

  spaceWorkers(sp, maps) {
    return maps.terms
      .filter(t => t.labels?.["harness.role"] === "worker" && t.labels?.["harness.space"] === sp.id && t.state !== "finished")
      .map(t => {
        const slotRaw = t.labels?.["harness.slot"];
        const slot = parseInt(slotRaw || "0", 10) || 999;
        const p = maps.paneByTerm.get(t.address);
        const ag = maps.agByAddr.get(t.address);
        const st = ag?.status || p?.status || (typeof t.status === "string" ? t.status : null) || "idle";
        const subCount = maps.terms.filter(k => k.parent === t.address && k.state !== "finished").length;
        return {
          addr: t.address,
          slot: slot === 999 ? null : slot,
          customName: (t.labels?.["harness.name"] || "").trim() || null,
          task: t.labels?.["harness.task"] || p?.title || t.name || "worker",
          status: st,
          cwd: p?.cwd || t.cwd,
          pane: p?.pane || null,
          tab: p?.tab || null,
          subCount,
        };
      })
      .sort((a, b) => (a.slot ?? 999) - (b.slot ?? 999));
  }

  effectiveWorkerState(w) {
    const st = statusKeyOf(w.status);
    if (st === "error") return "error";
    if (st === "blocked") return "blocked";
    if (st === "working") return "working";
    const u = this.usage;
    if (u && Array.isArray(u.antri_workers) && (Date.now() - this.usageUpdatedAt) < 45000) {
      if (u.antri_workers.includes(w.addr)) return "antri";
    }
    return st;
  }

  findCandidate(sp, maps) {
    const cands = [];
    for (const a of maps.ags) {
      if (a.space !== sp.id || !a.pane) continue;
      const t = maps.termByAddr.get(a.address);
      if (t?.parent) continue;
      const role = t?.labels?.["harness.role"];
      if (role === "worker" || role === "coordinator") continue;
      cands.push({ addr: a.address, created: t?.created_ms || 0, app: a.app || a.program?.name || "agent" });
    }
    cands.sort((x, y) => x.created - y.created);
    return cands[0] || null;
  }

  findOtherAgents(sp, coordAddr, maps) {
    const out = [];
    for (const a of maps.ags) {
      if (a.space !== sp.id || a.address === coordAddr || !a.pane) continue;
      const t = maps.termByAddr.get(a.address);
      if (t?.parent || t?.labels?.["harness.role"] === "worker") continue;
      out.push({ addr: a.address, label: a.program?.name || a.app || "Agent", pane: a.pane });
    }
    return out;
  }

  tick(cx) {
    if (checking() || this.busy || this.bindingSpace) return;
    const sp = spaces().find(s => s.active);
    if (!sp || sp.machine) return;
    const maps = this.liveMaps();
    const coordTerm = maps.terms.find(t =>
      t.labels?.["harness.role"] === "coordinator" && t.labels?.["harness.space"] === sp.id && t.state !== "finished");

    if (!coordTerm) {
      const cand = this.findCandidate(sp, maps);
      if (cand) this.runBind(sp.id, cand.addr, false, cx, true);
      return;
    }

    const autoBal = layoutOptions().auto_balance !== false;
    const wtab = coordTerm.labels?.["harness.workersTab"];
    if (autoBal && wtab && this.lastCounts[wtab] === undefined) {
      this.lastCounts[wtab] = maps.ps.filter(p => p.tab === wtab && p.terminal).length;
    } else if (autoBal && wtab) {
      const count = maps.ps.filter(p => p.tab === wtab && p.terminal).length;
      if (count !== this.lastCounts[wtab]) {
        this.lastCounts[wtab] = count;
        this.triggerBalance(sp, true, cx, true);
      }
    }
  }

  runAction(args, busyText, cx, doneMsg) {
    if (!cx || this.busy) return;
    this.busy = true;
    this.busyLabel = busyText || "Memproses…";
    this.error = null;
    this.notice = null;
    cx.notify();
    cx.spawn(async (cx2) => {
      try {
        const r = await exec("python3", [this.script, ...args], { timeout: 180000 });
        let parsed = null;
        try { parsed = JSON.parse((r.stdout || "").trim()); } catch {}
        if (r.code !== 0 || (parsed && parsed.ok === false)) {
          this.error = parsed?.error || (r.stderr || r.stdout || "Perintah gagal").slice(0, 300);
        } else {
          this.notice = doneMsg || "Selesai";
          if (parsed?.warning) this.error = parsed.warning;
          if (parsed?.address && args[0] === "spawn") {
            this.notice = `Worker W${parsed.slot} (${parsed.address}) berjalan di tab Workers`;
          }
          this.refreshUsage(cx2, false);
        }
      } catch (e) {
        this.error = String(e).slice(0, 300);
      }
      this.busy = false;
      this.busyLabel = null;
      cx2.notify();
    });
  }

  runBind(spaceId, coordAddr, force, cx, silent = false) {
    if (this.bindingSpace || !cx) return;
    this.bindingSpace = spaceId;
    if (!silent) {
      this.busy = true;
      this.busyLabel = "Menautkan koordinator…";
      this.error = null;
      this.notice = null;
    }
    cx.notify();
    cx.spawn(async (cx2) => {
      const full = ["bind", "--space", spaceId, "--coordinator", coordAddr];
      if (force) full.push("--force");
      try {
        const r = await exec("python3", [this.script, ...full], { timeout: 90000 });
        let parsed = null;
        try { parsed = JSON.parse((r.stdout || "").trim()); } catch {}
        if (r.code !== 0 || parsed?.ok === false) {
          this.error = parsed?.error || (r.stderr || "Gagal mengikat koordinator").slice(0, 300);
        } else if (!silent) {
          this.notice = "Koordinator terhubung";
        }
      } catch (e) {
        this.error = String(e).slice(0, 300);
      }
      this.bindingSpace = null;
      this.busy = false;
      this.busyLabel = null;
      this.pickerOpen = false;
      cx2.notify();
    });
  }

  triggerBalance(sp, cleanPlaceholder, cx, silent = false) {
    if (!cx) return;
    const maps = this.liveMaps();
    const coordTerm = maps.terms.find(t =>
      t.labels?.["harness.role"] === "coordinator" && t.labels?.["harness.space"] === sp.id && t.state !== "finished");
    const wtab = coordTerm?.labels?.["harness.workersTab"];
    if (!wtab || this.balancing[wtab]) return;
    this.balancing[wtab] = true;
    const args = ["balance", "--tab", wtab, "--space", sp.id];
    if (cleanPlaceholder) args.push("--clean-placeholder");
    cx.spawn(async (cx2) => {
      try {
        await exec("python3", [this.script, ...args], { timeout: 30000 });
      } catch {}
      this.balancing[wtab] = false;
      if (!silent) {
        this.notice = "Grid pane dirapikan";
      }
      cx2.notify();
    });
  }

  toggleAdd() {
    this.addOpen = !this.addOpen;
    if (this.addOpen) {
      this.input.set_value("");
      this.input.focus();
    } else {
      this.input.blur();
    }
  }

  openAddFromAnywhere() {
    this.activeMenu = "utama";
    try { localStorage.setItem("harness.activeMenu", "utama"); } catch {}
    if (!this.addOpen) this.toggleAdd();
    else {
      this.input.set_value("");
      this.input.focus();
    }
  }

  isIdleStatus(st) {
    const k = statusKeyOf(st);
    return k === "idle" || k === "done";
  }

  renameActiveCoordinatorFromCommand(cx) {
    const sp = spaces().find(s => s.active);
    if (!sp) return;
    const maps = this.liveMaps();
    const coordTerm = maps.terms.find(t =>
      t.labels?.["harness.role"] === "coordinator" && t.labels?.["harness.space"] === sp.id && t.state !== "finished");
    if (!coordTerm) {
      this.error = "Tidak ada Koordinator aktif di space ini untuk di-rename.";
      cx?.notify();
      return;
    }
    const cPane = maps.paneByTerm.get(coordTerm.address);
    const cAg = maps.agByAddr.get(coordTerm.address);
    const st = cAg?.status || cPane?.status || "idle";
    this.activeMenu = "utama";
    const curAlias = coordTerm.labels?.["harness.alias"] || "";
    this.startRename("coordinator", coordTerm.address, curAlias, st, cx);
  }

  startRename(kind, addr, currentName, rawStatus, cx) {
    if (!cx) return;
    if (!this.isIdleStatus(rawStatus)) {
      const stLabel = rawStatus === "working" ? "sedang bekerja" : rawStatus === "antri" ? "sedang antri tugas" : rawStatus === "blocked" ? "sedang menunggu konfirmasi" : `berstatus ${rawStatus || "?"}`;
      notify({
        title: "Rename hanya saat idle",
        body: `${kind === "coordinator" ? "Koordinator" : "Worker"} ${stLabel}. Tunggu statusnya menjadi Idle atau Selesai dulu, lalu klik Rename lagi.`,
        level: "warning",
        timeout: 5000,
      });
      cx.notify();
      return;
    }
    if (this.addOpen) {
      this.addOpen = false;
      this.input.blur();
    }
    this.pickerOpen = false;
    this.error = null;
    this.notice = null;
    this.renameTarget = { addr, kind, current: currentName || "" };
    this.renameInput.set_value(currentName || "");
    if (currentName) {
      try { this.renameInput.set_selected_range({ start: 0, end: currentName.length }); } catch {}
    }
    this.renameInput.focus();
    cx.notify();
  }

  cancelRename(cx) {
    this.renameTarget = null;
    try { this.renameInput.blur(); } catch {}
    cx?.notify();
  }

  submitRename(cx) {
    const target = this.renameTarget;
    if (!target || this.renameBusy || !cx) return;
    const val = (this.renameInput.value() || "").trim();
    if (!val) {
      this.error = "Nama baru tidak boleh kosong. Ketik nama baru lalu Enter, atau Esc untuk batal.";
      cx.notify();
      return;
    }
    const addr = target.addr;
    const kind = target.kind;
    this.renameTarget = null;
    try { this.renameInput.blur(); } catch {}
    this.renameBusy = true;
    this.error = null;
    this.notice = null;
    cx.notify();
    cx.spawn(async (cx2) => {
      try {
        const r = await exec("python3", [this.script, "rename", addr, val], { timeout: 25000 });
        let parsed = null;
        try { parsed = JSON.parse((r.stdout || "").trim()); } catch {}
        if (r.code !== 0 || !parsed || parsed.ok === false) {
          this.error = parsed?.error || (r.stderr || r.stdout || "Gagal rename").slice(0, 300);
        } else {
          const newName = parsed.name || val;
          this.notice = kind === "coordinator"
            ? `Alias Koordinator berhasil diubah menjadi "${newName}"`
            : `Nama worker berhasil diubah menjadi "${newName}"`;
          notify({ title: "Nama diperbarui", body: this.notice, level: "info", timeout: 3500 });
        }
      } catch (e) {
        this.error = String(e).slice(0, 300);
      }
      this.renameBusy = false;
      cx2.notify();
    });
  }

  buildRenameBox(t, target) {
    const title = target.kind === "coordinator" ? "Alias baru Koordinator" : "Nama baru Worker";
    return v_flex().w_full().p(8).gap(6).rounded(7).bg(t.raised).border_1().border_color(t.accent)
      .on_mouse_down("left", (_e, c) => c.stop_propagation())
      .on_click((_e, c) => c.stop_propagation())
      .child(h_flex().w_full().items_center().justify_between()
        .child(div().text_size(10.5).font_semibold().text_color(t.foreground).child(title))
        .child(div().text_size(9.5).text_color(t.dim).child("Enter simpan · Esc batal")))
      .child(Input.new(this.renameInput).w_full().h(32).px(8).rounded(6).border_1()
        .border_color(this.renameFocused ? t.accent : t.input).bg(t.background).text_size(12).text_color(t.foreground))
      .child(h_flex().w_full().gap(6).justify_end()
        .child(this.smallBtn(t, `rename-cancel-${target.addr}`, "Batal", (c) => this.cancelRename(c), { allowWhenBusy: true }))
        .child(this.smallBtn(t, `rename-save-${target.addr}`, this.renameBusy ? "Menyimpan…" : "Simpan", (c) => this.submitRename(c), { primary: true, allowWhenBusy: true })));
  }

  goToPane(tabId, paneId) {
    if (tabId) run("tab.select", { id: tabId });
    if (paneId) run("pane.focus", { pane: paneId });
  }

  openInExplorer(dir) {
    if (!dir || this._openingDir) return;
    this._openingDir = dir;
    const self = this;
    const plat = window()?.platform;
    const cmd = plat === "macos" ? "open" : plat === "windows" ? "explorer.exe" : "xdg-open";
    exec(cmd, [dir], { timeout: 15000 })
      .then(() => { self._openingDir = null; })
      .catch(() => { self._openingDir = null; });
  }

  closeFocusedPaneGuarded() {
    const ps = panes();
    const p = ps.find(x => x.focused);
    if (!p) {
      notify({ title: "Tidak ada pane terminal yang fokus", body: "Klik pane terminal yang ingin ditutup terlebih dahulu.", level: "info" });
      return;
    }
    const ts = terminals();
    const t = p.terminal ? ts.find(x => x.address === p.terminal) : null;
    if (t?.labels?.["harness.role"] === "coordinator") {
      const reason = coordinatorCloseBlockReason(ts, ps, agents(), t.address);
      if (reason) {
        notify({ title: "Jendela Koordinator tidak boleh ditutup", body: reason, level: "warning", timeout: 7000 });
        return;
      }
    }
    run("pane.close", { pane: p.pane });
  }

  closeFocusedTabGuarded() {
    const sp = spaces().find(s => s.active);
    const tab = sp?.tabs?.find(t => t.active);
    if (!tab) return;
    const reason = tabCloseBlockReason(terminals(), panes(), agents(), tab.id);
    if (reason) {
      notify({ title: "Tab Koordinator tidak boleh ditutup", body: reason, level: "warning", timeout: 7000 });
      return;
    }
    run("tab.close", { id: tab.id });
  }

  statusBadge(t, stateKey) {
    const meta = STATUS_META[stateKey] || STATUS_META.idle;
    return h_flex().px(6).h(20).items_center().gap(4).rounded(5).flex_none()
      .bg(meta.color + "22")
      .child(div().w(6).h(6).rounded(3).bg(meta.color).flex_none())
      .child(div().text_size(10).font_semibold().text_color(meta.color).child(meta.text));
  }

  smallBtn(t, id, labelText, onClick, opts = {}) {
    return h_flex().id(id).h(24).px(8).items_center().justify_center().rounded(6).flex_none()
      .bg(opts.primary ? t.solid : t.raised)
      .text_color(opts.primary ? t.solid_foreground : (opts.color || t.muted))
      .text_size(11).font_medium()
      .when(!opts.noBorder, el => el.border_1().border_color(t.border))
      .hover(s => s.bg(opts.primary ? t.solid : t.hover))
      .when(!this.busy || opts.allowWhenBusy, el => el.on_click((_e, c) => { onClick(c); c.notify(); }))
      .when(this.busy && !opts.allowWhenBusy, el => el.opacity(0.45))
      .child(labelText);
  }

  toggleSpaceList(cx) {
    this.spaceListOpen = !this.spaceListOpen;
    try { localStorage.setItem("harness.spaceListOpen", this.spaceListOpen ? "1" : "0"); } catch {}
    if (this.spaceListOpen) this.spaceAddOpen = false;
    cx?.notify();
  }

  toggleSpaceAdd(cx) {
    this.spaceAddOpen = !this.spaceAddOpen;
    this.error = null;
    if (this.spaceAddOpen) {
      this.spaceListOpen = true;
      try { localStorage.setItem("harness.spaceListOpen", "1"); } catch {}
      try { this.spaceNameInput.focus(); } catch {}
    } else {
      try { this.spaceNameInput.blur(); } catch {}
    }
    cx?.notify();
  }

  closeSpaceAdd(cx) {
    this.spaceAddOpen = false;
    try { this.spaceNameInput.blur(); } catch {}
    cx?.notify();
  }

  submitNewSpace(cx, folderOverride) {
    const name = (this.spaceNameInput.value() || "").trim();
    const cur = spaces().find(s => s.active);
    const args = {};
    if (name) args.name = name;
    if (folderOverride && (!cur || !cur.machine)) args.folder = folderOverride;
    run("space.new", args);
    this.spaceAddOpen = false;
    try { this.spaceNameInput.set_value(""); } catch {}
    try { this.spaceNameInput.blur(); } catch {}
    cx?.notify();
  }

  pickSpaceFolderAndCreate(cx) {
    cx.spawn(async (cx2) => {
      try {
        const folder = await pickFolder({ prompt: "Pilih folder space baru" });
        if (folder) this.submitNewSpace(cx2, folder);
      } catch (e) {
        this.error = String(e).slice(0, 200);
      }
      cx2.notify();
    });
  }

  buildSpaceBar(t, sp) {
    const all = spaces();
    const homeDir = home();
    const dispFolder = (p) => {
      const sh = shortHome(p, homeDir);
      return sh && sh !== "~" ? sh : (p || sh);
    };
    const box = v_flex().w_full().flex_none().p(6).gap(5).rounded(8).bg(t.raised).border_1().border_color(t.border);

    box.child(h_flex().w_full().items_center().gap(5)
      .child(h_flex().id("space-list-toggle").flex_1().min_w(0).h(24).items_center().gap(5)
        .on_click((_e, c) => this.toggleSpaceList(c))
        .child(div().flex_none().text_size(9.5).text_color(t.dim).child(this.spaceListOpen ? "▾" : "▸"))
        .child(div().flex_none().text_size(10.5).font_semibold().text_color(t.foreground).child("SPACES"))
        .child(h_flex().flex_none().px(5).rounded(4).bg(t.background).text_size(9.5).text_color(t.muted).child(String(all.length)))
        .child(div().flex_1().min_w(0).truncate().text_size(10.5).text_color(t.accent).child(sp.name)))
      .child(this.smallBtn(t, "btn-space-new", this.spaceAddOpen ? "Tutup" : "+ Space", (c) => this.toggleSpaceAdd(c), { primary: !this.spaceAddOpen, allowWhenBusy: true })));

    box.child(v_flex().w_full().px(1).gap(1)
      .child(h_flex().w_full().items_center().gap(4)
        .child(div().flex_none().text_size(10).text_color(t.dim).child("Space aktif:"))
        .child(div().flex_1().min_w(0).truncate().text_size(11).font_medium().text_color(t.foreground).child(sp.name))
        .when(Boolean(sp.branch), el => el.child(div().flex_none().text_size(9.5).text_color(t.dim).child(sp.branch))))
      .child(div().w_full().truncate().text_size(9.5).text_color(t.dim).child(dispFolder(sp.folder))));

    if (this.spaceAddOpen) {
      box.child(v_flex().w_full().p(7).gap(5).rounded(6).bg(t.background).border_1().border_color(t.accent)
        .on_mouse_down("left", (_e, c) => c.stop_propagation())
        .on_click((_e, c) => c.stop_propagation())
        .child(h_flex().w_full().items_center().justify_between()
          .child(div().text_size(10.5).font_semibold().text_color(t.foreground).child("Space baru"))
          .child(div().text_size(9.5).text_color(t.dim).child("Enter buat · Esc batal")))
        .child(Input.new(this.spaceNameInput).w_full().h(32).px(8).rounded(6).border_1()
          .border_color(this.spaceNameFocused ? t.accent : t.input).bg(t.background).text_size(12).text_color(t.foreground))
        .child(div().w_full().text_size(9).text_color(t.dim).child("Kosongkan nama untuk memakai prompt nama Herdr. Tombol folder membuka pencari folder."))
        .child(h_flex().w_full().gap(6).justify_end()
          .child(this.smallBtn(t, "btn-space-cancel", "Batal", (c) => this.closeSpaceAdd(c), { allowWhenBusy: true }))
          .child(this.smallBtn(t, "btn-space-pickfolder", "Folder…", (c) => this.pickSpaceFolderAndCreate(c), { allowWhenBusy: true }))
          .child(this.smallBtn(t, "btn-space-create", "Buat", (c) => this.submitNewSpace(c, null), { primary: true, allowWhenBusy: true }))));
    }

    if (this.spaceListOpen && all.length > 0) {
      const rows = v_flex().id("space-rows").w_full().h(Math.min(all.length, 4) * 40 + 4).min_h(0)
        .overflow_y_scrollbar().track_scroll(this.scrollSpaces).gap(4).pr(1);
      all.forEach((s, idx) => {
        const tabCount = s.tabs && s.tabs.length ? s.tabs.length : 0;
        const dotColor = s.active ? t.accent : (s.status ? STATUS_META[statusKeyOf(s.status)].color : t.dim);
        const row = h_flex().w_full().h(36).flex_none().items_center().rounded(6).px(6).gap(4).border_1()
          .when(s.active, el => el.bg(t.background).border_color(t.accent))
          .when(!s.active, el => el.border_color(t.raised).hover(st => st.bg(t.hover)));

        const mainBtn = h_flex().id(`space-pick-${s.id}`).flex_1().min_w(0).h_full().items_center().gap(6)
          .on_click((_e, c) => { if (!s.active) { run("space.select", { id: s.id }); c.notify(); } })
          .child(div().size(7).rounded(4).flex_none().bg(dotColor))
          .child(v_flex().flex_1().min_w(0).gap(0)
            .child(h_flex().w_full().items_center().gap(5)
              .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(s.active ? t.accent : t.foreground)
                .when(s.active, el => el.font_semibold()).child(s.name))
              .when(s.active, el => el.child(div().flex_none().text_size(9).text_color(t.accent).child("aktif")))
              .when(idx < 9, el => el.child(div().flex_none().text_size(9).text_color(t.dim).child(`Alt+${idx + 1}`))))
            .child(div().w_full().truncate().text_size(9).text_color(t.dim)
              .child(`${dispFolder(s.folder)} · ${tabCount} tab`)));

        const actions = h_flex().flex_none().items_center().gap(1)
          .child(h_flex().id(`space-rename-${s.id}`).w(22).h(24).flex_none().items_center().justify_center()
            .rounded(4).text_size(11).text_color(t.dim).hover(st => st.text_color(t.foreground).bg(t.raised))
            .on_click((_e, c) => { run("space.rename", { id: s.id }); c.notify(); })
            .child("✎"));

        if (all.length > 1) {
          actions.child(h_flex().id(`space-close-${s.id}`).w(22).h(24).flex_none().items_center().justify_center()
            .rounded(4).text_size(13).text_color(t.dim).hover(st => st.text_color(t.blocked).bg(t.raised))
            .on_click((_e, c) => { run("space.close", { id: s.id }); c.notify(); })
            .child("×"));
        }

        rows.child(row.child(mainBtn).child(actions));
      });
      box.child(rows);
      box.child(div().w_full().px(1).text_size(9).text_color(t.dim).child("Klik pilih · ✎ nama · × tutup · Alt+1..9"));
    }

    return box;
  }

  buildUtamaView(t, sp, maps, coordTerm, workers) {
    const view = v_flex().w_full().flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.scrollUtama).gap(8);

    const seenSpaces = new Set();
    const allCoords = [];
    for (const s of spaces()) {
      const ct = maps.terms.find(x =>
        x.labels?.["harness.role"] === "coordinator" && x.labels?.["harness.space"] === s.id && x.state !== "finished");
      if (!ct || seenSpaces.has(s.id)) continue;
      seenSpaces.add(s.id);
      const cp = maps.paneByTerm.get(ct.address);
      const ca = maps.agByAddr.get(ct.address);
      allCoords.push({
        spaceId: s.id, alias: ct.labels?.["harness.alias"] || null, spaceName: s.name,
        prog: cp?.program?.name || cp?.program?.key || "Agent",
        projectDir: cp?.cwd || s.folder || "", addr: ct.address,
        status: ca?.status || cp?.status || "idle",
        tabId: cp?.tab || null, paneId: cp?.pane || null,
        workersTab: ct.labels?.["harness.workersTab"] || null,
        workerCount: this.spaceWorkers(s, maps).length,
      });
    }

    if (allCoords.length >= 2) {
      const multiBox = v_flex().w_full().p(7).gap(4).rounded(8).bg(t.surface).border_1().border_color(t.border)
        .child(div().text_size(10.5).font_semibold().text_color(t.dim).child(`SEMUA KOORDINATOR (${allCoords.length} workspace)`));
      for (const c of allCoords) {
        const isActive = c.spaceId === sp.id;
        multiBox.child(h_flex().id(`allcoord-${c.addr}`).w_full().h(30).px(6).items_center().gap(6)
          .rounded(6).bg(isActive ? t.selected : (t.chrome ?? t.raised))
          .when(!isActive, el => el.hover(s2 => s2.bg(t.hover)))
          .on_click(() => {
            run("space.select", { id: c.spaceId });
            if (c.tabId) run("tab.select", { id: c.tabId });
            if (c.paneId) run("pane.focus", { pane: c.paneId });
          })
          .child(div().w(7).h(7).rounded(4).bg(statusColorSafe(t, c.status)).flex_none())
          .child(v_flex().flex_1().min_w(0)
            .child(div().w_full().truncate().text_size(11).font_medium().text_color(t.foreground).child(c.alias || `${c.spaceName} · ${c.prog}`))
            .child(div().w_full().truncate().text_size(9.5).text_color(t.dim).child(`${c.spaceName} · ${baseName(c.projectDir)}`)))
          .child(h_flex().gap(4).flex_none().items_center()
            .child(div().text_size(10).text_color(t.muted).child(`${c.workerCount}/13`))
            .child(div().id(`allcoord-w-${c.addr}`).h(20).px(5).rounded(4).bg(t.raised).items_center().justify_center()
              .text_size(10).text_color(t.accent).child("W")
              .on_click((_e, cx2) => {
                cx2.stop_propagation();
                run("space.select", { id: c.spaceId });
                if (c.workersTab) run("tab.select", { id: c.workersTab });
              }))));
      }
      view.child(multiBox);
    }

    if (!coordTerm) {
      const cand = this.findCandidate(sp, maps);
      const box = v_flex().w_full().p(10).gap(8).rounded(9).bg(t.surface).border_1().border_color(t.border)
        .child(div().text_size(12).font_semibold().text_color(t.accent).child("Belum ada Koordinator di space ini"))
        .child(div().text_size(11.5).text_color(t.muted).child(
          cand
            ? `Mendeteksi ${cand.app} (${cand.addr}) — agent CLI pertama yang dibuka di space ini menjadi Koordinator.`
            : "Buka agent CLI apa saja di space ini (OpenCode, Claude, agy, Copilot, dll). Agent pertama yang kamu buka otomatis menjadi Koordinator, dan worker akan memakai jenis CLI yang sama."
        ));
      if (cand) {
        box.child(h_flex().gap(6).child(
          this.smallBtn(t, "btn-bind-now", "Jadikan Koordinator sekarang", (c) => this.runBind(sp.id, cand.addr, false, c), { primary: true })
        ));
      } else {
        box.child(h_flex().gap(6)
          .child(this.smallBtn(t, "btn-quick-oc", "+ OpenCode", () => {
            run("tab.new", { space: sp.id, name: "Coordinator", argv: ["opencode"] });
          }, { allowWhenBusy: true }))
          .child(this.smallBtn(t, "btn-quick-claude", "+ Claude", () => {
            run("tab.new", { space: sp.id, name: "Coordinator", argv: ["claude"] });
          }, { allowWhenBusy: true })));
      }
      view.child(box);
      return view;
    }

    const coordAddr = coordTerm.address;
    const cPane = maps.paneByTerm.get(coordAddr);
    const cAg = maps.agByAddr.get(coordAddr);
    const cStatus = cAg?.status || cPane?.status || "idle";
    const wtab = coordTerm.labels?.["harness.workersTab"];
    const progName = cPane?.program?.name || cPane?.program?.key || "Agent";
    const cAlias = coordTerm.labels?.["harness.alias"] || "Koordinator";

    const coordIdle = this.isIdleStatus(cStatus);
    const coordCard = v_flex().w_full().p(9).gap(6).rounded(9).bg(t.surface).border_1().border_color(t.accent)
      .child(h_flex().w_full().items_center().justify_between()
        .child(h_flex().gap(6).items_center().flex_1().min_w(0)
          .child(div().w(8).h(8).rounded(4).bg(statusColorSafe(t, cStatus)).flex_none())
          .child(div().flex_none().max_w(150).truncate().text_size(12).font_semibold().text_color(t.foreground)
            .tooltip("Klik ganda atau klik Rename untuk mengganti alias saat idle")
            .on_mouse_down("left", (e, cx2) => {
              if (e.click_count === 2) {
                cx2.stop_propagation();
                this.startRename("coordinator", coordAddr, coordTerm.labels?.["harness.alias"] || "", cStatus, cx2);
              }
            })
            .child(cAlias))
          .child(div().truncate().text_size(10.5).text_color(t.muted).child("· " + progName)))
        .child(h_flex().gap(6).items_center().flex_none()
          .child(this.smallBtn(t, `btn-rename-coord-${coordAddr}`, "Rename", (c) => {
            this.startRename("coordinator", coordAddr, coordTerm.labels?.["harness.alias"] || "", cStatus, c);
          }, { color: coordIdle ? t.accent : t.dim }))
          .child(div().text_size(10.5).text_color(t.dim).child(coordAddr))))
      .child(h_flex().w_full().items_center().justify_between().gap(6)
        .child(div().flex_1().truncate().text_size(11).text_color(cStatus === "working" ? statusColorSafe(t, cStatus) : t.muted).child(
          cStatus === "working" ? "Sedang bekerja / merespons chat" : cStatus === "blocked" ? "Menunggu izin / keputusanmu" : (cPane?.name || cPane?.title || "Siap menerima chat")))
        .child(this.smallBtn(t, "btn-to-coord", "Buka chat", () => {
          this.goToPane(cPane?.tab || null, cPane?.pane || null);
        }, { allowWhenBusy: true })))
      .child(h_flex().w_full().gap(4).items_center().justify_between()
        .child(this.smallBtn(t, "btn-pick-coord", this.pickerOpen ? "Tutup pilih" : "Ganti koordinator", () => { this.pickerOpen = !this.pickerOpen; }))
        .child(this.smallBtn(t, "btn-toggle-policy",
          (coordTerm.labels?.["harness.policy"] || "delegate") === "delegate" ? "Mode: Delegasi" : "Mode: Auto",
          (c) => {
            const cur = coordTerm.labels?.["harness.policy"] || "delegate";
            const next = cur === "delegate" ? "auto" : "delegate";
            this.runAction(["policy", next, "--space", sp.id], "Mengubah mode koordinator…", c, `Mode diubah ke ${next}`);
          }, { primary: (coordTerm.labels?.["harness.policy"] || "delegate") === "delegate", allowWhenBusy: false })))
      .child(h_flex().w_full().items_center().gap(4)
        .child(div().text_size(10).text_color(t.dim).child("Folder proyek:"))
        .child(div().flex_1().truncate().text_size(10.5).text_color(t.muted).child(cPane?.cwd || sp.folder || "")));

    const otherAgents = this.findOtherAgents(sp, coordAddr, maps);
    if (this.pickerOpen) {
      if (otherAgents.length === 0) {
        coordCard.child(div().text_size(11).text_color(t.dim).child("Tidak ada agent CLI lain dengan pane di space ini."));
      }
      otherAgents.forEach((o, i) => {
        coordCard.child(h_flex().id(`pick-coord-${i}`).w_full().h(26).px(6).items_center().justify_between()
          .rounded(6).hover(s => s.bg(t.hover))
          .on_click((_e, c) => this.runBind(sp.id, o.addr, true, c))
          .child(div().text_size(11.5).text_color(t.foreground).child(`${o.label} · ${o.addr}`))
          .child(div().text_size(10.5).text_color(t.accent).child("Jadikan")));
      });
    }
    if (this.renameTarget && this.renameTarget.addr === coordAddr) {
      coordCard.child(this.buildRenameBox(t, this.renameTarget));
    }
    view.child(coordCard);

    const workersHeader = h_flex().w_full().items_center().justify_between().px(2).pt(2)
      .child(div().text_size(11.5).font_semibold().text_color(t.muted).child(`WORKERS RUANG INI (${workers.length}/13)`))
      .child(wtab ? this.smallBtn(t, "btn-open-wtab", "Buka tab Workers", () => run("tab.select", { id: wtab }), { allowWhenBusy: true }) : div());
    view.child(workersHeader);

    if (this.addOpen) {
      const addBox = v_flex().w_full().p(9).gap(7).rounded(9).bg(t.raised).border_1().border_color(t.input)
        .child(h_flex().w_full().items_center().justify_between()
          .child(div().text_size(11.5).font_semibold().text_color(t.foreground).child("Tugas baru untuk Worker"))
          .child(div().text_size(10).text_color(t.dim).child("Enter kirim · Esc batal")))
        .child(Input.new(this.input).w_full().h(34).px(9).rounded(7).border_1()
          .border_color(this.inputFocused ? t.accent : t.input).bg(t.background).text_size(12).text_color(t.foreground))
        .child(div().text_size(10.5).text_color(t.dim).child("CLI mengikuti koordinator, folder mengikuti folder proyek di space ini."))
        .child(h_flex().gap(6).justify_end()
          .child(this.smallBtn(t, "btn-add-cancel", "Batal", () => { this.addOpen = false; this.input.blur(); }, { allowWhenBusy: true }))
          .child(this.smallBtn(t, "btn-add-go", "Jalankan", (c) => {
            const val = (this.input.value() || "").trim();
            if (val) {
              this.addOpen = false;
              this.input.set_value("");
              this.input.blur();
              this.runAction(["spawn", "--space", sp.id, "--task", val], "Menjalankan worker baru…", c);
            }
          }, { primary: true })));
      view.child(addBox);
    }

    if (workers.length === 0) {
      view.child(v_flex().w_full().p(10).gap(4).rounded(8).bg(t.surface).border_1().border_color(t.border)
        .child(div().text_size(11.5).text_color(t.muted).child("Belum ada worker aktif di space ini."))
        .child(div().text_size(11).text_color(t.dim).child("Minta koordinator membagi tugas di chat, atau klik + Worker. Setiap worker punya pane sendiri di tab Workers (maks 13 paralel).")));
    }

    workers.forEach((w, idx) => {
      const eff = this.effectiveWorkerState(w);
      const wIdle = this.isIdleStatus(eff);
      const slotTxt = w.slot ? `W${w.slot}` : "W?";
      const startWRename = (c) => this.startRename("worker", w.addr, w.customName || "", eff, c);
      const row = v_flex().id(`worker-row-${w.addr}-${idx}`).w_full().p(8).gap(4).rounded(8)
        .bg(t.surface).border_1().border_color(t.border)
        .hover(s => s.bg(t.raised))
        .on_click(() => { this.goToPane(w.tab || wtab, w.pane); })
        .child(h_flex().w_full().items_center().gap(6)
          .child(div().w(7).h(7).rounded(4).bg(statusColorSafe(t, w.status)).flex_none())
          .when(Boolean(w.customName), el => el
            .child(div().flex_none().max_w(130).truncate().text_size(11.5).font_semibold().text_color(t.foreground)
              .tooltip("Klik ganda untuk rename nama worker saat idle")
              .on_mouse_down("left", (e, cx2) => { if (e.click_count === 2) { cx2.stop_propagation(); startWRename(cx2); } })
              .child(w.customName))
            .child(div().flex_none().px(4).pt(1).pb(1).rounded(4).bg(t.raised).text_size(9.5).text_color(t.dim).child(slotTxt))
            .child(div().flex_1().truncate().text_size(10.5).text_color(t.dim).child(w.task)))
          .when(!w.customName, el => el
            .child(div().flex_none().text_size(11.5).font_semibold().text_color(t.foreground)
              .on_mouse_down("left", (e, cx2) => { if (e.click_count === 2) { cx2.stop_propagation(); startWRename(cx2); } })
              .child(slotTxt))
            .child(div().flex_1().truncate().text_size(11.5).text_color(t.foreground).child(w.task))))
        .child(h_flex().w_full().items_center().justify_between()
          .child(h_flex().gap(6).items_center()
            .child(div().text_size(10.5).text_color(statusColorSafe(t, w.status)).child(w.status))
            .child(div().text_size(10).text_color(t.dim).child(w.addr))
            .when(w.subCount > 0, el => el.child(div().px(4).rounded(4).bg(t.raised).text_size(10).text_color(t.accent).child(`${w.subCount} sub-agen`))))
          .child(h_flex().gap(4)
            .child(div().flex_none()
              .on_mouse_down("left", (_e, c) => c.stop_propagation())
              .on_click((_e, c) => c.stop_propagation())
              .child(this.smallBtn(t, `w-ren-${w.addr}`, "Rename", startWRename, { color: wIdle ? t.accent : t.dim })))
            .when(Boolean(w.pane), el => el.child(this.smallBtn(t, `w-zoom-${w.addr}`, "Zoom", () => {
              this.goToPane(w.tab || wtab, w.pane);
              run("pane.zoom", { pane: w.pane });
            }, { allowWhenBusy: true })))
            .child(this.smallBtn(t, `w-ret-${w.addr}`, "Close", (c) => {
              this.runAction(["retire", w.addr, "--space", sp.id], `Menutup ${w.addr}…`, c, `Worker ${w.addr} ditutup`);
            }, { color: t.muted }))));
      if (this.renameTarget && this.renameTarget.addr === w.addr) {
        row.child(this.buildRenameBox(t, this.renameTarget));
      }
      view.child(row);
    });

    return view;
  }

  buildRiwayatView(t, maps) {
    const view = v_flex().w_full().flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.scrollRiwayat).gap(8);

    view.child(h_flex().w_full().items_center().justify_between().px(2).pt(2).gap(6)
      .child(div().flex_1().text_size(10.5).text_color(t.muted).child("Auto-simpan Obsidian tiap 15 menit"))
      .child(this.smallBtn(t, "riwayat-export-now", "Update Obsidian", (c) => {
        this.runAction(["riwayat-export", "once"], "Menyimpan Riwayat ke Obsidian…", c, "Riwayat_Kerja_Mas_Wawan.md berhasil diperbarui di Obsidian");
      }, { allowWhenBusy: true })));

    view.child(v_flex().w_full().px(6).pt(4).pb(4).gap(5).rounded(7).bg(t.surface)
      .child(div().text_size(10).text_color(t.dim).child("Klik baris = lompat ke pane · Klik link folder biru / Buka folder ↗ = File Explorer"))
      .child(h_flex().w_full().items_center().justify_between()
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.working.color)).child(div().text_size(9.5).text_color(STATUS_META.working.color).child("Bekerja")))
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.antri.color)).child(div().text_size(9.5).text_color(STATUS_META.antri.color).child("Antri")))
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.idle.color)).child(div().text_size(9.5).text_color(STATUS_META.idle.color).child("Idle")))
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.blocked.color)).child(div().text_size(9.5).text_color(STATUS_META.blocked.color).child("Konfirmasi")))
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.done.color)).child(div().text_size(9.5).text_color(STATUS_META.done.color).child("Selesai")))
        .child(h_flex().gap(4).items_center().child(div().w(6).h(6).rounded(3).bg(STATUS_META.error.color)).child(div().text_size(9.5).text_color(STATUS_META.error.color).child("Error")))));

    let cards = 0;
    for (const s of spaces()) {
      const ct = maps.terms.find(x =>
        x.labels?.["harness.role"] === "coordinator" && x.labels?.["harness.space"] === s.id && x.state !== "finished");
      const sWorkers = this.spaceWorkers(s, maps);
      if (!ct && sWorkers.length === 0) continue;
      cards++;

      const cp = ct ? maps.paneByTerm.get(ct.address) : null;
      const projDir = cp?.cwd || (sWorkers[0]?.cwd || s.folder || "");
      const projName = baseName(projDir) || s.name;
      const spNameLabel = s.name && s.name !== projName ? ` · ${s.name}` : "";

      const card = v_flex().id(`hist-proj-${s.id}`).w_full().p(9).gap(6).rounded(8)
        .bg(t.surface).border_1().border_color(t.border);

      const folderLink = h_flex().flex_none().px(7).h(24).items_center().rounded(5)
        .bg(t.raised).text_color(t.accent).text_size(10.5).font_medium()
        .hover(st => st.bg(t.hover))
        .on_mouse_down("left", (_e, c) => c.stop_propagation())
        .on_click((_e, c) => { c.stop_propagation(); this.openInExplorer(projDir); })
        .child("Buka folder ↗");

      card.child(h_flex().w_full().items_center().justify_between().gap(6)
        .child(v_flex().flex_1().min_w(0)
          .child(h_flex().gap(4).items_center().min_w(0)
            .child(div().flex_1().truncate().text_size(12).font_semibold().text_color(t.foreground).child(projName))
            .when(Boolean(spNameLabel), el => el.child(div().flex_none().text_size(10).text_color(t.dim).child(spNameLabel))))
          .child(div().w_full().truncate().text_size(10).text_color(t.dim).child(shortHome(projDir, home()))))
        .child(folderLink));

      if (ct) {
        const ca = maps.agByAddr.get(ct.address);
        const cSt = ca?.status || cp?.status || "idle";
        const cAlias = ct.labels?.["harness.alias"] || ct.address;
        card.child(h_flex().id(`hist-coord-${s.id}`).w_full().items_center().justify_between().gap(4)
          .on_click(() => this.goToPane(cp?.tab || null, cp?.pane || null))
          .child(h_flex().flex_1().min_w(0).gap(5).items_center()
            .child(div().flex_none().text_size(10).text_color(t.dim).child("Koordinator"))
            .child(div().flex_1().truncate().text_size(11).font_medium().text_color(t.foreground).child(cAlias)))
          .child(this.statusBadge(t, statusKeyOf(cSt))));
      }

      sWorkers.forEach((w, idx) => {
        const eff = this.effectiveWorkerState(w);
        const wDir = w.cwd || projDir;
        const pathLink = h_flex().id(`hist-dir-${w.addr}-${idx}`).h(20).px(2).flex_1().min_w(0).items_center().gap(4)
          .rounded(4).hover(st => st.bg(t.raised))
          .on_mouse_down("left", (_e, c) => c.stop_propagation())
          .on_click((_e, c) => { c.stop_propagation(); this.openInExplorer(wDir); })
          .child(div().flex_none().text_size(10).text_color(t.accent).child("↗"))
          .child(div().flex_1().truncate().text_size(10).text_color(t.accent).child(shortHome(wDir, home())));

        card.child(v_flex().id(`hist-w-${w.addr}-${idx}`).w_full().px(5).pt(4).pb(4).gap(3).rounded(6)
          .bg(t.chrome ?? t.raised)
          .hover(st => st.bg(t.hover))
          .on_click(() => this.goToPane(w.tab || ct?.labels?.["harness.workersTab"] || null, w.pane))
          .child(h_flex().w_full().items_center().gap(5)
            .child(div().flex_none().max_w(150).truncate().text_size(10.5).font_semibold().text_color(t.foreground)
              .child(w.customName ? `${w.customName} · W${w.slot || "?"}` : (w.slot ? `W${w.slot}` : "W?")))
            .child(div().flex_1().truncate().text_size(10.5).text_color(t.muted).child(w.task))
            .child(this.statusBadge(t, eff)))
          .child(h_flex().w_full().items_center().child(pathLink)));
      });

      view.child(card);
    }

    if (cards === 0) {
      view.child(v_flex().w_full().p(10).rounded(8).bg(t.surface)
        .child(div().text_size(11).text_color(t.dim).child("Belum ada proyek dengan koordinator atau worker aktif di semua workspace.")));
    }

    return view;
  }

  buildUsageView(t) {
    const view = v_flex().w_full().flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.scrollUsage).gap(8);

    view.child(h_flex().w_full().items_center().justify_between().px(2)
      .child(div().text_size(11).text_color(t.muted).child("Diperbarui otomatis tiap 15 detik"))
      .child(this.smallBtn(t, "usage-refresh-btn", this.usageBusy ? "Memuat…" : "↻ Segarkan", (c) => this.refreshUsage(c, true), { allowWhenBusy: true })));

    if (!this.usage) {
      view.child(v_flex().w_full().p(10).rounded(8).bg(t.surface).border_1().border_color(t.border)
        .child(div().text_size(11).text_color(t.muted).child(this.usageError || "Memuat data token & biaya dari log agent…")));
      return view;
    }

    const tot = this.usage.totals || {};
    const durT = fmtDurParts(tot.active_ms || 0);
    const cNat = Number(tot.cost_native_usd || 0);
    const cEst = Number(tot.cost_est_usd || 0);

    const totCard = v_flex().w_full().p(10).gap(6).rounded(9).bg(t.raised).border_1().border_color(t.accent)
      .child(h_flex().w_full().items_center().justify_between()
        .child(div().text_size(11).font_semibold().text_color(t.accent).child("TOTAL SELURUH PROYEK"))
        .child(div().text_size(10).text_color(t.dim).child(`${tot.project_count || 0} folder proyek`)))
      .child(h_flex().w_full().items_center().justify_between().gap(6)
        .child(div().text_size(11).text_color(t.muted).child("Token total"))
        .child(div().tooltip(fmtInt(tot.tokens_total || 0) + " token").text_size(12.5).font_semibold().text_color(t.foreground).child(fmtTokCompact(tot.tokens_total || 0))))
      .child(h_flex().w_full().items_center().justify_between().gap(6)
        .child(div().text_size(11).text_color(t.muted).child("Biaya total ($)"))
        .child(h_flex().gap(6).items_center()
          .child(div().text_size(10).text_color(t.dim).child(`native ${fmtUsd(cNat)} + est ${fmtUsd(cEst)}`))
          .child(div().text_size(12.5).font_semibold().text_color(t.done).child(fmtUsd(tot.cost_usd || 0)))))
      .child(h_flex().w_full().items_center().justify_between().gap(6)
        .child(div().text_size(11).text_color(t.muted).child("Waktu total"))
        .child(div().text_size(12).font_semibold().text_color(t.foreground).child(durT.text)));

    view.child(totCard);
    view.child(div().px(2).text_size(11).font_semibold().text_color(t.muted).child("PER PROYEK (semua riwayat sesi)"));

    const pu = this.usage.projects_usage || [];
    pu.forEach((p, idx) => {
      const d = fmtDurParts(p.active_ms || 0);
      const pLink = h_flex().id(`use-dir-${idx}`).flex_1().min_w(0).h(20).items_center().gap(4)
        .rounded(4).hover(st => st.bg(t.hover))
        .on_mouse_down("left", (_e, c) => c.stop_propagation())
        .on_click((_e, c) => { c.stop_propagation(); this.openInExplorer(p.project); })
        .child(div().flex_none().text_size(10).text_color(t.accent).child("↗"))
        .child(div().flex_1().truncate().text_size(10).text_color(t.accent).child(shortHome(p.project, home())));

      view.child(v_flex().id(`use-row-${idx}`).w_full().px(8).pt(6).pb(6).gap(3).rounded(7)
        .bg(t.surface).border_1().border_color(t.border)
        .child(h_flex().w_full().items_center().justify_between().gap(6)
          .child(div().flex_1().truncate().text_size(11.5).font_medium().text_color(t.foreground).child(p.name || baseName(p.project)))
          .child(div().flex_none().text_size(11.5).font_semibold().text_color(t.done).child(fmtUsd(p.cost_usd || 0))))
        .child(h_flex().w_full().items_center().justify_between().gap(4)
          .child(div().tooltip(fmtInt(p.tokens_total) + " token").text_size(10.5).text_color(t.muted).child(`${fmtTokCompact(p.tokens_total)} token`))
          .child(div().text_size(10.5).text_color(t.foreground).child(d.text)))
        .child(h_flex().w_full().items_center().justify_between().gap(4)
          .child(pLink)
          .when(Number(p.cost_est_usd || 0) > 0, el => el.child(div().flex_none().text_size(9.5).text_color(t.dim).child(`est ${fmtUsd(p.cost_est_usd)}`)))));
    });

    view.child(div().w_full().px(2).pt(2).text_size(9.5).text_color(t.dim).child(
      "Sumber: log lokal OpenCode & Antigravity. Token = input + output (+reasoning) + cache (bucket terpisah). Waktu = akumulasi durasi giliran model aktif, tidak termasuk jeda menunggu Anda mengetik. Nilai $: native $ dari OpenCode ($0 bila langganan melaporkan biaya 0); Antigravity menggunakan estimasi ekuivalen tarif API referensi $2/$0,10/$10 per 1 jt token (langganan kuota)."));

    return view;
  }

  render(_cx) {
    const t = theme();
    const sp = spaces().find(s => s.active);
    if (!sp) return v_flex().size_full().p(12).child("Tidak ada space aktif.");

    const maps = this.liveMaps();
    const coordTerm = maps.terms.find(term =>
      term.labels?.["harness.role"] === "coordinator" && term.labels?.["harness.space"] === sp.id && term.state !== "finished");
    const workers = this.spaceWorkers(sp, maps);

    const header = h_flex().w_full().items_center().justify_between()
      .child(h_flex().gap(6).items_center()
        .child(div().text_size(13).font_semibold().text_color(t.foreground).child("AI Harness"))
        .child(h_flex().px(6).pt(1).pb(1).rounded(5).bg(t.raised).text_size(10.5).text_color(t.muted)
          .child(`${workers.length}/${MAX_WORKERS}`)))
      .child(h_flex().gap(4)
        .child(this.smallBtn(t, "btn-balance", "Grid", (c) => this.triggerBalance(sp, true, c, false), { allowWhenBusy: true }))
        .child(this.smallBtn(t, "btn-add-top", "+ Worker", () => this.openAddFromAnywhere(), { primary: !this.addOpen })));

    // MENUBAR — satu menu aktif dalam satu waktu
    const anyWorkerWorking = maps.terms.some(x =>
      x.labels?.["harness.role"] === "worker" && x.state !== "finished" && x.status === "working");
    const menuBtn = (key, labelText, dotColor) => {
      const active = this.activeMenu === key;
      return h_flex().id(`menubar-${key}`).flex_1().h_full().rounded(6).items_center().justify_center().gap(5)
        .bg(active ? t.background : t.raised)
        .border_1().border_color(active ? t.accent : t.raised)
        .text_color(active ? t.accent : t.muted)
        .text_size(11.5).font_medium()
        .hover(s => s.bg(active ? t.background : t.hover))
        .on_click((_e, c) => {
          this.setMenu(key, c, true);
          c.notify();
        })
        .child(div().child(labelText))
        .when(Boolean(dotColor), el => el.child(div().w(6).h(6).rounded(3).bg(dotColor).flex_none()));
    };

    const menuBar = h_flex().w_full().h(32).px(2).gap(3).rounded(8).bg(t.raised)
      .child(menuBtn("utama", "Utama", null))
      .child(menuBtn("riwayat", "Riwayat", anyWorkerWorking ? STATUS_META.working.color : null))
      .child(menuBtn("usage", "Penggunaan", null));

    let view = null;
    if (this.activeMenu === "riwayat") {
      view = this.buildRiwayatView(t, maps);
    } else if (this.activeMenu === "usage") {
      view = this.buildUsageView(t);
    } else {
      view = this.buildUtamaView(t, sp, maps, coordTerm, workers);
    }

    let footer = null;
    if (this.busy) {
      footer = h_flex().w_full().p(7).rounded(7).bg(t.raised).items_center().gap(6)
        .child(div().text_size(11).text_color(t.accent).loop("opacity", { from: 0.3, to: 1, period: 1100 }).child("●"))
        .child(div().text_size(11).text_color(t.foreground).child(this.busyLabel || "Memproses…"));
    } else if (this.error) {
      footer = div().w_full().p(7).rounded(7).bg(t.raised).border_1().border_color(t.blocked)
        .text_size(10.5).text_color(t.blocked).child(this.error);
    } else if (this.notice) {
      footer = h_flex().w_full().p(7).rounded(7).bg(t.raised).items_center().justify_between()
        .child(div().flex_1().text_size(10.5).text_color(t.done).child(this.notice))
        .child(div().id("btn-dismiss-notice").text_size(11).text_color(t.dim).child("×").on_click(() => { this.notice = null; }));
    }

    const keysHint = div().w_full().px(1).text_size(9.5).text_color(t.dim)
      .child("Ctrl+1/2 tab · Alt+Z zoom · Ctrl+Shift+G grid");

    return v_flex().id("root").size_full().min_h(0).bg(t.chrome ?? t.surface).p(10).gap(8).text_color(t.foreground)
      .track_focus(this.handle)
      .on_key_down((e, c) => {
        if (e.key === "escape" && this.renameTarget) {
          this.cancelRename(c);
          c.stop_propagation();
          return;
        }
        if (e.key === "escape" && this.spaceAddOpen) {
          this.spaceAddOpen = false;
          try { this.spaceNameInput.blur(); } catch {}
          c.stop_propagation();
          c.notify();
          return;
        }
        if (e.key === "escape" && this.addOpen) {
          this.addOpen = false;
          this.input.blur();
          c.stop_propagation();
          c.notify();
        }
      })
      .child(header)
      .child(menuBar)
      .child(this.buildSpaceBar(t, sp))
      .child(view)
      .when(Boolean(footer), el => el.child(footer))
      .child(keysHint);
  }
}
