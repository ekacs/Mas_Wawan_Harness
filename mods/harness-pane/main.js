import { View, div, svg, image } from "gpui-kit";
import { h_flex, InputState, Input } from "gpui-base";
import { panes, terminals, agents, props, run, notify, exec, theme, home, layout, appHome } from "herdr";
import { coordinatorCloseBlockReason } from "./guard.js";

function paneFrame(node) {
  if (!node || node.hidden) return null;
  if (node.content?.tab && node.content.pane) return node.content.pane;
  let children = node.children ?? [];
  if (node.type === "stack") {
    const visible = children.filter(child => !child.hidden);
    children = [visible.find(child => child.id === node.active) ?? visible[0]];
  }
  for (const child of children) {
    const frame = paneFrame(child);
    if (frame) return frame;
  }
  return null;
}

function icon(p, size, color) {
  if (!p?.icon) return null;
  return p.tint ? svg(p.icon).size(size).flex_none().text_color(color) : image(p.icon).w(size).h(size).flex_none();
}

function folder(cwd) {
  if (!cwd) return "";
  const h = home();
  return cwd === h ? "~" : cwd.startsWith(h + "/") ? "~" + cwd.slice(h.length) : cwd;
}

export default class HarnessPaneHeader extends View {
  init(_props, cx) {
    this.hovered = false;
    this.editing = false;
    this.inputFocused = false;
    this.saving = false;
    this.script = `${appHome()}/mods/harness-panel/scripts/harness.py`;
    this.handle = cx.focus_handle();

    this.input = InputState.new({ placeholder: "Nama baru…" });
    this.input.on("change", (_e, cx2) => cx2.notify());
    this.input.on("submit", (_e, cx2) => { this.submitRename(cx2); });
    this.input.on("focus", () => { this.inputFocused = true; });
    this.input.on("blur", () => { this.inputFocused = false; });
  }

  close() {
    try { this.input?.release(); } catch {}
  }

  me() {
    return panes().find(p => p.pane === props()?.pane);
  }

  termOf(p) {
    if (!p?.terminal) return null;
    return terminals().find(x => x.address === p.terminal) || null;
  }

  roleOf(p) {
    const t = this.termOf(p);
    return t?.labels?.["harness.role"] || null;
  }

  closeGuarded(p, cx) {
    const ts = terminals();
    const ps = panes();
    const ags = agents();
    const term = p.terminal ? ts.find(x => x.address === p.terminal) : null;
    if (term?.labels?.["harness.role"] === "coordinator") {
      const reason = coordinatorCloseBlockReason(ts, ps, ags, term.address);
      if (reason) {
        notify({ title: "Jendela Koordinator tidak boleh ditutup", body: reason, level: "warning", timeout: 7000 });
        return;
      }
    }
    run("pane.close", { pane: p.pane });
  }

  button(t, id, iconName, onClick) {
    return div()
      .id(id)
      .p(3)
      .rounded(4)
      .text_color(t.dim)
      .hover(s => s.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => {
        cx.stop_propagation();
        onClick();
      })
      .child(svg(`mods/pane/${iconName}.svg`).size(14));
  }

  isIdleForRename(p) {
    const st = p.status;
    return st !== "working" && st !== "blocked" && st !== "error";
  }

  startEdit(p, currentVal, cx) {
    if (this.saving || !cx) return;
    if (!this.isIdleForRename(p)) {
      notify({
        title: "Rename hanya saat idle",
        body: "Agent sedang bekerja / menunggu konfirmasi. Tunggu statusnya Idle atau Selesai dulu, lalu rename lagi.",
        level: "warning",
        timeout: 5000,
      });
      return;
    }
    this.editing = true;
    this.input.set_value(currentVal || "");
    if (currentVal) {
      try { this.input.set_selected_range({ start: 0, end: currentVal.length }); } catch {}
    }
    this.input.focus();
    cx.notify();
  }

  cancelEdit(cx) {
    this.editing = false;
    try { this.input.blur(); } catch {}
    cx?.notify();
  }

  submitRename(cx) {
    if (!this.editing || this.saving || !cx) return;
    const val = (this.input.value() || "").trim();
    if (!val) {
      notify({ title: "Nama tidak boleh kosong", body: "Ketik nama baru lalu Enter, atau Esc untuk batal.", level: "warning", timeout: 3500 });
      return;
    }
    const me = this.me();
    if (!me?.terminal) return;
    const termAddr = me.terminal;
    const paneId = me.pane;
    this.saving = true;
    cx.notify();
    cx.spawn(async (cx2) => {
      try {
        const r = await exec("python3", [this.script, "rename", termAddr, val], { timeout: 25000 });
        let parsed = null;
        try { parsed = JSON.parse((r.stdout || "").trim()); } catch {}
        this.saving = false;
        if (r.code !== 0 || !parsed || parsed.ok === false) {
          notify({
            title: "Gagal rename",
            body: (parsed?.error || r.stderr || r.stdout || "Perintah rename gagal").slice(0, 300),
            level: "error",
            timeout: 6500,
          });
          cx2.notify();
          return;
        }
        this.editing = false;
        try { this.input.blur(); } catch {}
        notify({ title: "Nama diperbarui", body: `Sekarang bernama "${parsed.name || val}".`, level: "info", timeout: 3000 });
        if (paneId) run("pane.focus", { pane: paneId });
        cx2.notify();
      } catch (e) {
        this.saving = false;
        notify({ title: "Gagal rename", body: String(e).slice(0, 300), level: "error", timeout: 6500 });
        cx2.notify();
      }
    });
  }

  render() {
    const t = theme();
    const p = this.me();
    if (!p) return div();
    const role = this.roleOf(p);
    const term = this.termOf(p);
    const labels = term?.labels || {};
    const canRename = role === "coordinator" || role === "worker";
    const defaultName = ((p.program?.agent || p.program?.shell) && p.program.name) || p.title || p.program?.name || "shell";
    const name = role === "coordinator"
      ? (labels["harness.alias"] || p.name || defaultName)
      : role === "worker"
        ? (labels["harness.name"] || p.name || defaultName)
        : (p.name || defaultName);
    const currentRenameVal = role === "coordinator"
      ? (labels["harness.alias"] || "")
      : (labels["harness.name"] || "");
    const pic = icon(p.program, 14, t.dim);
    const st = p.status;
    const pane = p.pane;
    const bottom = paneFrame(layout())?.header?.position === "bottom";

    const root = h_flex()
      .id(`pane-head-${pane}`)
      .size_full()
      .px(10)
      .gap(8)
      .items_center()
      .bg(t.background)
      .when(bottom, el => el.border_t(1))
      .when(!bottom, el => el.border_b(1))
      .border_color(t.border)
      .text_size(12)
      .track_focus(this.handle)
      .on_key_down((e, c) => {
        if (e.key === "escape" && this.editing) {
          this.cancelEdit(c);
          c.stop_propagation();
        }
      })
      .on_hover((hovered, cx) => { this.hovered = hovered; cx.notify(); })
      .on_click(() => { if (!this.editing) run("pane.focus", { pane }); })
      .when(Boolean(pic), el => el.child(pic));

    if (this.editing) {
      root.child(h_flex().gap(6).items_center().flex_none()
        .on_mouse_down("left", (_e, c) => c.stop_propagation())
        .on_click((_e, c) => c.stop_propagation())
        .child(div().text_size(11).text_color(t.dim).child(role === "coordinator" ? "Alias:" : "Nama:"))
        .child(Input.new(this.input).w(180).h(22).px(6).rounded(5).border_1()
          .border_color(this.inputFocused ? t.accent : t.input).bg(t.background).text_size(11.5).text_color(t.foreground))
        .child(div().id(`hph-save-${pane}`).px(6).h(22).flex().items_center().rounded(4).text_size(11).font_semibold()
          .text_color(t.accent).hover(s => s.bg(t.hover))
          .on_click((_e, c) => { c.stop_propagation(); this.submitRename(c); c.notify(); })
          .child(this.saving ? "…" : "✓ Simpan"))
        .child(div().id(`hph-cancel-${pane}`).px(5).h(22).flex().items_center().rounded(4).text_size(11)
          .text_color(t.dim).hover(s => s.bg(t.hover))
          .on_click((_e, c) => { c.stop_propagation(); this.cancelEdit(c); if (pane) run("pane.focus", { pane }); c.notify(); })
          .child("✕"))
        .child(div().text_size(10).text_color(t.dim).child("Enter simpan · Esc batal")));
    } else {
      root.child(div().flex_none().max_w(260).truncate().font_medium().text_color(t.foreground)
        .tooltip(canRename ? "Klik ganda atau klik ✎ untuk rename (saat idle)" : name)
        .on_mouse_down("left", (e, cx) => {
          if (canRename && e.click_count === 2) {
            cx.stop_propagation();
            this.startEdit(p, currentRenameVal, cx);
          }
        })
        .child(name))
      .when(role === "coordinator", el => el.child(div().flex_none().px(5).pt(1).pb(1).rounded(4).bg(t.raised).text_size(10).text_color(t.accent).child("Koordinator")))
      .when(canRename, el => el.child(div().id(`hph-ren-${pane}`).flex_none().px(4).h(20).flex().items_center().justify_center().rounded(4)
        .text_size(11).text_color(t.dim).hover(s => s.bg(t.hover).text_color(t.accent))
        .tooltip(`Rename ${role === "coordinator" ? "alias koordinator" : "nama worker"} (hanya saat idle)`)
        .on_mouse_down("left", (_e, c) => c.stop_propagation())
        .on_click((_e, cx) => {
          cx.stop_propagation();
          this.startEdit(p, currentRenameVal, cx);
        })
        .child("✎")));
    }

    return root
      .child(div().flex_1().truncate().text_color(t.dim).child(folder(p.cwd)))
      .when(st === "working", el => el.child(svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900)))
      .when(st === "blocked", el => el.child(div().flex_none().px(6).h(18).flex().items_center().rounded(5).bg(t.blocked + "26").text_size(10.5).font_semibold().text_color(t.blocked).child("Needs you")))
      .when(st === "done", el => el.child(div().w(7).h(7).flex_none().rounded(4).bg(t.done)))
      .when(this.hovered, el => el
        .child(this.button(t, `hph-r-${pane}`, "split-right", () => run("pane.split", { direction: "right", pane })))
        .child(this.button(t, `hph-d-${pane}`, "split-down", () => run("pane.split", { direction: "down", pane })))
        .child(this.button(t, `hph-z-${pane}`, p.zoomed ? "unzoom" : "zoom", () => run("pane.zoom", { pane })))
        .child(this.button(t, `hph-x-${pane}`, "close", () => this.closeGuarded(p))));
  }
}
