#!/usr/bin/env python3
"""Touch-friendly GTK3 Dual-SIM 5G Cellular & Voice Call GUI for Realme GT7 Pro (SM8750)."""

from __future__ import annotations

import glob
import json
import os
import subprocess
import threading
import time
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

CONFIG_PATH = "/etc/pista-cellular.conf"
CTL_BIN = "/usr/local/bin/pista-cellular"
VOICE_BIN = "/usr/local/bin/pista-voiced"
SERVICE_NAME = "pista-cellular.service"

CSS = b"""
window {
    background-color: #12151c;
    color: #e6edf7;
}
notebook {
    background-color: #12151c;
}
notebook header {
    background-color: #161b24;
    border-bottom: 1px solid #2b3344;
}
notebook tab {
    padding: 10px 14px;
    color: #93a1b8;
    font-weight: 600;
    font-size: 14px;
}
notebook tab:checked {
    color: #ffffff;
    border-bottom: 3px solid #2563eb;
}
.card {
    background-color: #1b202b;
    border-radius: 16px;
    padding: 14px;
    border: 1px solid #2b3344;
}
.sim-card {
    background-color: #161b25;
    border-radius: 12px;
    padding: 10px 12px;
    border: 1px solid #2d3748;
}
.sim-card-active {
    background-color: #182338;
    border-radius: 12px;
    padding: 10px 12px;
    border: 1px solid #3b82f6;
}
.title-lbl {
    font-size: 19px;
    font-weight: 700;
    color: #ffffff;
}
.sub-lbl {
    font-size: 12px;
    color: #93a1b8;
}
.big-status {
    font-size: 18px;
    font-weight: 700;
}
.call-number {
    font-size: 24px;
    font-weight: 700;
    color: #ffffff;
    background-color: #0e1117;
    border-radius: 12px;
    padding: 10px 14px;
    border: 1px solid #2b3344;
}
.st-ok { color: #3ddc84; }
.st-wait { color: #f5b942; }
.st-off { color: #93a1b8; }
.st-err { color: #ff6b6b; }
.metric-val {
    font-size: 14px;
    font-weight: 600;
    color: #e6edf7;
}
.badge-ok {
    background-color: #132a20;
    border: 1px solid #245c43;
    border-radius: 8px;
    padding: 4px 8px;
    color: #7ee2b8;
    font-size: 11px;
    font-weight: 700;
}
.badge-info {
    background-color: #172542;
    border: 1px solid #2f5596;
    border-radius: 8px;
    padding: 4px 8px;
    color: #93c5fd;
    font-size: 11px;
    font-weight: 700;
}
.badge-warn {
    background-color: #302414;
    border: 1px solid #6b4e1e;
    border-radius: 8px;
    padding: 4px 8px;
    color: #fcd34d;
    font-size: 11px;
    font-weight: 700;
}
.btn-connect {
    background-image: none;
    background-color: #2563eb;
    color: #ffffff;
    border-radius: 14px;
    font-size: 16px;
    font-weight: 700;
    min-height: 50px;
    border: none;
}
.btn-connect:hover { background-color: #1d4ed8; }
.btn-call {
    background-image: none;
    background-color: #16a34a;
    color: #ffffff;
    border-radius: 14px;
    font-size: 16px;
    font-weight: 700;
    min-height: 50px;
    border: none;
}
.btn-call:hover { background-color: #15803d; }
.btn-disconnect {
    background-image: none;
    background-color: #dc2626;
    color: #ffffff;
    border-radius: 14px;
    font-size: 16px;
    font-weight: 700;
    min-height: 50px;
    border: none;
}
.btn-disconnect:hover { background-color: #b91c1c; }
.btn-secondary {
    background-image: none;
    background-color: #262e3e;
    color: #e6edf7;
    border-radius: 12px;
    font-size: 13px;
    font-weight: 600;
    min-height: 40px;
    border: 1px solid #384359;
}
.btn-secondary:hover { background-color: #333e54; }
.btn-secondary:checked {
    background-color: #2563eb;
    border-color: #60a5fa;
    color: #ffffff;
}
.btn-dial {
    background-image: none;
    background-color: #222938;
    color: #ffffff;
    border-radius: 14px;
    font-size: 20px;
    font-weight: 700;
    min-height: 54px;
    border: 1px solid #333f54;
}
.btn-dial:hover { background-color: #2d374a; }
.wifi-ok {
    background-color: #132a20;
    border: 1px solid #245c43;
    border-radius: 10px;
    padding: 7px 11px;
    color: #7ee2b8;
    font-size: 12px;
}
.wifi-warn {
    background-color: #301c1c;
    border: 1px solid #6b2e2e;
    border-radius: 10px;
    padding: 7px 11px;
    color: #ff9c9c;
    font-size: 12px;
}
.ping-box {
    background-color: #0e1117;
    border-radius: 10px;
    padding: 10px;
    font-family: monospace;
    font-size: 12px;
    color: #b8c7de;
}
"""

BACKEND_CHOICES = [
    ("auto", "自动 (优先 ModemManager)"),
    ("mm", "ModemManager (原生接管)"),
    ("qmi", "直连 QMI (独立模式)"),
]


def has_active_iscsi() -> bool:
    return bool(glob.glob("/sys/class/iscsi_session/*"))


def fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


def signal_bars(rsrp: int | None) -> str:
    if rsrp is None:
        return "▁ ▂ ▄ ▆ ▇  (--)"
    if rsrp >= -85:
        return "█████  极佳"
    if rsrp >= -95:
        return "████░  良好"
    if rsrp >= -105:
        return "███░░  一般"
    if rsrp >= -115:
        return "██░░░  较弱"
    return "█░░░░  微弱"


def fmt_duration(sec: int) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


class CellularWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="5G 双卡与语音通话 · Realme GT7 Pro")
        self.set_icon_name("smartphone")
        self.set_default_size(480, 900)
        self.set_border_width(10)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.busy = False
        self.connected = False
        self.primary_sim = 1
        self.dial_sim = 1
        self.in_call = False
        self.incoming_call = False
        self.call_start_ts: float | None = None
        self.last_rx = 0
        self.last_tx = 0
        self.last_ts = time.monotonic()
        self._updating_voice_controls = False

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(outer)

        # Header
        hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label="5G 双卡与语音通话", xalign=0)
        t.get_style_context().add_class("title-lbl")
        s = Gtk.Label(label="Snapdragon 8 Elite · SM8750 IPA v5.5 · AudioReach VCPM", xalign=0)
        s.get_style_context().add_class("sub-lbl")
        hdr.pack_start(t, False, False, 0)
        hdr.pack_start(s, False, False, 0)
        outer.pack_start(hdr, False, False, 0)

        # Wi-Fi / iSCSI status banner
        init_wifi = "Wi-Fi / iSCSI 状态检测中..." if has_active_iscsi() else "Wi-Fi 状态检测中..."
        self.wifi_lbl = Gtk.Label(label=init_wifi, xalign=0)
        self.wifi_lbl.set_line_wrap(True)
        self.wifi_lbl.get_style_context().add_class("wifi-ok")
        outer.pack_start(self.wifi_lbl, False, False, 0)

        # 3-tab Notebook
        self.notebook = Gtk.Notebook()
        self.notebook.set_tab_pos(Gtk.PositionType.TOP)
        outer.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(self._wrap_scroll(self._build_data_tab()), Gtk.Label(label="双卡与 5G"))
        self.notebook.append_page(self._wrap_scroll(self._build_voice_tab()), Gtk.Label(label="语音通话"))
        self.notebook.append_page(self._wrap_scroll(self._build_settings_tab()), Gtk.Label(label="设置与诊断"))

        self._load_initial_config()
        self.poll_async()
        GLib.timeout_add(2000, self._on_timer)
        GLib.timeout_add(1000, self._on_call_clock)

    def _wrap_scroll(self, child: Gtk.Widget) -> Gtk.ScrolledWindow:
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_border_width(6)
        sc.add(child)
        return sc

    def _add_row(self, grid: Gtk.Grid, row: int, label: str) -> Gtk.Label:
        k = Gtk.Label(label=label, xalign=0)
        k.get_style_context().add_class("sub-lbl")
        v = Gtk.Label(label="--", xalign=1)
        v.get_style_context().add_class("metric-val")
        v.set_hexpand(True)
        grid.attach(k, 0, row, 1, 1)
        grid.attach(v, 1, row, 1, 1)
        return v

    # ── Tab 1: Dual-SIM & 5G Data ───────────────────────────────────────────
    def _build_data_tab(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # ModemManager / Kernel DPM banner
        self.lbl_mm_banner = Gtk.Label(label="正在检测 ModemManager 与内核 IPA DPM 状态...", xalign=0)
        self.lbl_mm_banner.set_line_wrap(True)
        self.lbl_mm_banner.get_style_context().add_class("badge-info")
        box.pack_start(self.lbl_mm_banner, False, False, 0)

        # Dual-SIM card
        sim_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sim_outer.get_style_context().add_class("card")
        sim_hdr = Gtk.Label(label="双卡槽状态 (DSDS)", xalign=0)
        sim_hdr.get_style_context().add_class("metric-val")
        sim_outer.pack_start(sim_hdr, False, False, 0)

        self.sim_widgets: dict[int, dict[str, Gtk.Widget]] = {}
        for slot_idx in (1, 2):
            scard = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            scard.get_style_context().add_class("sim-card")

            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            title = Gtk.Label(label=f"SIM {slot_idx} · 检测中", xalign=0)
            title.get_style_context().add_class("metric-val")
            detail = Gtk.Label(label="等待基带就绪", xalign=0)
            detail.get_style_context().add_class("sub-lbl")
            left.pack_start(title, False, False, 0)
            left.pack_start(detail, False, False, 0)
            scard.pack_start(left, True, True, 0)

            btn_set = Gtk.Button(label="设为主卡")
            btn_set.get_style_context().add_class("btn-secondary")
            btn_set.connect("clicked", lambda _b, s=slot_idx: self.on_switch_sim(s))
            scard.pack_end(btn_set, False, False, 0)

            sim_outer.pack_start(scard, False, False, 0)
            self.sim_widgets[slot_idx] = {
                "card": scard,
                "title": title,
                "detail": detail,
                "btn": btn_set,
            }

        box.pack_start(sim_outer, False, False, 0)

        # Main 5G/4G Status card
        status_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        status_card.get_style_context().add_class("card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.lbl_state = Gtk.Label(label="未连接", xalign=0)
        self.lbl_state.get_style_context().add_class("big-status")
        self.lbl_state.get_style_context().add_class("st-off")
        self.lbl_rat = Gtk.Label(label="--", xalign=1)
        self.lbl_rat.get_style_context().add_class("metric-val")
        top_row.pack_start(self.lbl_state, True, True, 0)
        top_row.pack_end(self.lbl_rat, False, False, 0)
        status_card.pack_start(top_row, False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=7)
        self.val_operator = self._add_row(grid, 0, "运营商")
        self.val_signal = self._add_row(grid, 1, "信号强度")
        self.val_ip = self._add_row(grid, 2, "蜂窝 IPv4 / 接口")
        self.val_route = self._add_row(grid, 3, "当前默认出口")
        self.val_traffic = self._add_row(grid, 4, "流量 (下行 / 上行)")
        status_card.pack_start(grid, False, False, 0)

        self.btn_toggle = Gtk.Button(label="开启 5G/4G 蜂窝数据")
        self.btn_toggle.get_style_context().add_class("btn-connect")
        self.btn_toggle.connect("clicked", self.on_toggle_clicked)
        status_card.pack_start(self.btn_toggle, False, False, 4)

        box.pack_start(status_card, False, False, 0)
        return box

    # ── Tab 2: Voice Call Dialer & In-Call AudioReach Controls ──────────────
    def _build_voice_tab(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # Call status banner card
        call_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        call_card.get_style_context().add_class("card")

        c_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.lbl_call_state = Gtk.Label(label="语音待机", xalign=0)
        self.lbl_call_state.get_style_context().add_class("big-status")
        self.lbl_call_state.get_style_context().add_class("st-off")
        self.lbl_call_timer = Gtk.Label(label="00:00", xalign=1)
        self.lbl_call_timer.get_style_context().add_class("metric-val")
        c_top.pack_start(self.lbl_call_state, True, True, 0)
        c_top.pack_end(self.lbl_call_timer, False, False, 0)
        call_card.pack_start(c_top, False, False, 0)

        self.lbl_call_peer = Gtk.Label(label="当前无通话 · ADSP AudioReach VCPM 就绪", xalign=0)
        self.lbl_call_peer.set_line_wrap(True)
        self.lbl_call_peer.get_style_context().add_class("sub-lbl")
        call_card.pack_start(self.lbl_call_peer, False, False, 0)
        box.pack_start(call_card, False, False, 0)

        # Dialer card
        dial_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        dial_card.get_style_context().add_class("card")

        # SIM selector row
        sim_sel = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_dial_sim1 = Gtk.ToggleButton(label="使用 SIM 1 拨出")
        self.btn_dial_sim2 = Gtk.ToggleButton(label="使用 SIM 2 拨出")
        self.btn_dial_sim1.get_style_context().add_class("btn-secondary")
        self.btn_dial_sim2.get_style_context().add_class("btn-secondary")
        self.btn_dial_sim1.set_active(True)
        self.btn_dial_sim1.connect("toggled", self._on_dial_sim_toggled, 1)
        self.btn_dial_sim2.connect("toggled", self._on_dial_sim_toggled, 2)
        sim_sel.pack_start(self.btn_dial_sim1, True, True, 0)
        sim_sel.pack_start(self.btn_dial_sim2, True, True, 0)
        dial_card.pack_start(sim_sel, False, False, 0)

        # Number display + Backspace
        num_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.entry_number = Gtk.Entry()
        self.entry_number.set_placeholder_text("输入号码 (如 10010 / 10086)")
        self.entry_number.get_style_context().add_class("call-number")
        btn_bksp = Gtk.Button(label="⌫")
        btn_bksp.get_style_context().add_class("btn-secondary")
        btn_bksp.connect("clicked", self._on_backspace)
        num_row.pack_start(self.entry_number, True, True, 0)
        num_row.pack_end(btn_bksp, False, False, 0)
        dial_card.pack_start(num_row, False, False, 0)

        # 3x4 keypad
        pad = Gtk.Grid(column_spacing=8, row_spacing=8)
        pad.set_column_homogeneous(True)
        keys = [
            ("1", 0, 0), ("2", 1, 0), ("3", 2, 0),
            ("4", 0, 1), ("5", 1, 1), ("6", 2, 1),
            ("7", 0, 2), ("8", 1, 2), ("9", 2, 2),
            ("*", 0, 3), ("0", 1, 3), ("#", 2, 3),
        ]
        for label, col, row in keys:
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("btn-dial")
            b.connect("clicked", self._on_dialpad_key, label)
            pad.attach(b, col, row, 1, 1)
        dial_card.pack_start(pad, False, False, 2)

        # Call / Answer / Hangup buttons
        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_call = Gtk.Button(label="拨打")
        self.btn_call.get_style_context().add_class("btn-call")
        self.btn_call.connect("clicked", self._on_call_or_answer)

        self.btn_hangup = Gtk.Button(label="挂断")
        self.btn_hangup.get_style_context().add_class("btn-disconnect")
        self.btn_hangup.connect("clicked", self._on_hangup)

        act_row.pack_start(self.btn_call, True, True, 0)
        act_row.pack_start(self.btn_hangup, True, True, 0)
        dial_card.pack_start(act_row, False, False, 2)
        box.pack_start(dial_card, False, False, 0)

        # In-call audio controls card
        aud_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        aud_card.get_style_context().add_class("card")
        aud_hdr = Gtk.Label(label="通话音频路由 (TFA9873 听筒/免提 · WCD9395 麦克风)", xalign=0)
        aud_hdr.get_style_context().add_class("sub-lbl")
        aud_card.pack_start(aud_hdr, False, False, 0)

        ctl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_speaker = Gtk.ToggleButton(label="扬声器免提")
        self.btn_speaker.get_style_context().add_class("btn-secondary")
        self.btn_speaker.connect("toggled", self._on_speaker_toggled)

        self.btn_mute = Gtk.ToggleButton(label="麦克风静音")
        self.btn_mute.get_style_context().add_class("btn-secondary")
        self.btn_mute.connect("toggled", self._on_mute_toggled)

        ctl_row.pack_start(self.btn_speaker, True, True, 0)
        ctl_row.pack_start(self.btn_mute, True, True, 0)
        aud_card.pack_start(ctl_row, False, False, 0)

        vol_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vol_row.pack_start(Gtk.Label(label="通话音量", xalign=0), False, False, 0)
        self.scale_vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.scale_vol.set_value(80)
        self.scale_vol.set_draw_value(True)
        self.scale_vol.connect("value-changed", self._on_volume_changed)
        vol_row.pack_start(self.scale_vol, True, True, 0)
        aud_card.pack_start(vol_row, False, False, 0)

        box.pack_start(aud_card, False, False, 0)
        return box

    # ── Tab 3: Settings & Diagnostics ───────────────────────────────────────
    def _build_settings_tab(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # Connection settings card
        cfg_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        cfg_card.get_style_context().add_class("card")
        cfg_title = Gtk.Label(label="连接与基带接管设置", xalign=0)
        cfg_title.get_style_context().add_class("metric-val")
        cfg_card.pack_start(cfg_title, False, False, 0)

        # Backend selector
        r0 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        r0.pack_start(Gtk.Label(label="基带控制后端", xalign=0), False, False, 0)
        self.combo_backend = Gtk.ComboBoxText()
        for key, label in BACKEND_CHOICES:
            self.combo_backend.append(key, label)
        self.combo_backend.set_active_id("auto")
        r0.pack_end(self.combo_backend, True, True, 0)
        cfg_card.pack_start(r0, False, False, 0)

        # Default route switch
        r1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        r1_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        r1_box.pack_start(Gtk.Label(label="全局上网优先走蜂窝数据", xalign=0), False, False, 0)
        r1_sub = "自动保留 wlan0 局域网 / iSCSI 根盘不断线" if has_active_iscsi() else "自动保留 wlan0 局域网连接不断线"
        r1_l2 = Gtk.Label(label=r1_sub, xalign=0)
        r1_l2.get_style_context().add_class("sub-lbl")
        r1_box.pack_start(r1_l2, False, False, 0)
        self.sw_default = Gtk.Switch()
        self.sw_default.set_valign(Gtk.Align.CENTER)
        r1.pack_start(r1_box, True, True, 0)
        r1.pack_end(self.sw_default, False, False, 0)
        cfg_card.pack_start(r1, False, False, 0)

        # 5G priority switch
        r2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        r2_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        r2_box.pack_start(Gtk.Label(label="5G NR 优先 (5G SA / 4G LTE)", xalign=0), False, False, 0)
        r2_l2 = Gtk.Label(label="关闭则仅使用 4G LTE / 3G / 2G", xalign=0)
        r2_l2.get_style_context().add_class("sub-lbl")
        r2_box.pack_start(r2_l2, False, False, 0)
        self.sw_5g = Gtk.Switch()
        self.sw_5g.set_valign(Gtk.Align.CENTER)
        r2.pack_start(r2_box, True, True, 0)
        r2.pack_end(self.sw_5g, False, False, 0)
        cfg_card.pack_start(r2, False, False, 0)

        # APN preset selector
        r3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        r3.pack_start(Gtk.Label(label="APN 接入点", xalign=0), False, False, 0)
        self.combo_apn = Gtk.ComboBoxText.new_with_entry()
        for item in ("自动 (SIM Profile 1)", "3GNET", "cmnet", "ctnet", "cbnet"):
            self.combo_apn.append_text(item)
        self.combo_apn.set_active(0)
        r3.pack_end(self.combo_apn, True, True, 0)
        cfg_card.pack_start(r3, False, False, 0)

        box.pack_start(cfg_card, False, False, 0)

        # Services health card
        svc_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        svc_card.get_style_context().add_class("card")
        svc_hdr = Gtk.Label(label="上游驱动与后台服务状态", xalign=0)
        svc_hdr.get_style_context().add_class("metric-val")
        svc_card.pack_start(svc_hdr, False, False, 0)

        sgrid = Gtk.Grid(column_spacing=12, row_spacing=6)
        self.val_svc_dpm = self._add_row(sgrid, 0, "内核 IPA 自动 DPM")
        self.val_svc_mm = self._add_row(sgrid, 1, "ModemManager 接管")
        self.val_svc_ims = self._add_row(sgrid, 2, "VoLTE / VoNR (pista-imsd)")
        self.val_svc_voice = self._add_row(sgrid, 3, "语音路由 (pista-voiced)")
        svc_card.pack_start(sgrid, False, False, 0)
        box.pack_start(svc_card, False, False, 0)

        # Diagnostics card
        diag_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        diag_card.get_style_context().add_class("card")
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_ping = Gtk.Button(label="测延迟 (ping baidu.com)")
        self.btn_ping.get_style_context().add_class("btn-secondary")
        self.btn_ping.connect("clicked", self.on_ping_clicked)
        self.btn_refresh = Gtk.Button(label="立即刷新")
        self.btn_refresh.get_style_context().add_class("btn-secondary")
        self.btn_refresh.connect("clicked", lambda _b: self.poll_async())
        btn_row.pack_start(self.btn_ping, True, True, 0)
        btn_row.pack_start(self.btn_refresh, False, False, 0)
        diag_card.pack_start(btn_row, False, False, 0)

        self.lbl_log = Gtk.Label(label="就绪。支持 ModemManager 原生接管、双卡切换与 VoLTE/CS 语音通话。", xalign=0)
        self.lbl_log.set_line_wrap(True)
        self.lbl_log.set_selectable(True)
        self.lbl_log.get_style_context().add_class("ping-box")
        diag_card.pack_start(self.lbl_log, False, False, 0)
        box.pack_start(diag_card, False, False, 0)
        return box

    # ── Config & Polling ────────────────────────────────────────────────────
    def _load_initial_config(self) -> None:
        cfg = {"apn": "", "enable_5g": True, "default_route": True, "backend": "auto", "sim_slot": 1}
        if os.path.exists(CONFIG_PATH):
            try:
                cfg.update(json.load(open(CONFIG_PATH, encoding="utf-8")))
            except Exception:
                pass
        self.sw_default.set_active(bool(cfg.get("default_route", True)))
        self.sw_5g.set_active(bool(cfg.get("enable_5g", True)))
        self.combo_backend.set_active_id(str(cfg.get("backend", "auto")))
        self.primary_sim = int(cfg.get("sim_slot", 1))
        self.dial_sim = self.primary_sim
        apn = cfg.get("apn", "")
        if apn:
            self.combo_apn.get_child().set_text(apn)
        else:
            self.combo_apn.set_active(0)

    def _on_timer(self) -> bool:
        if not self.busy:
            self.poll_async()
        return True

    def _on_call_clock(self) -> bool:
        if self.in_call and self.call_start_ts is not None:
            self.lbl_call_timer.set_text(fmt_duration(int(time.monotonic() - self.call_start_ts)))
        return True

    def poll_async(self) -> None:
        def worker():
            try:
                r = subprocess.run([CTL_BIN, "--status"], capture_output=True, text=True, timeout=6)
                if r.returncode == 0 and r.stdout.strip():
                    data = json.loads(r.stdout)
                    GLib.idle_add(self._apply_status, data)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _apply_status(self, st: dict) -> None:
        now = time.monotonic()
        dt = max(now - self.last_ts, 0.2)
        rx = int(st.get("rx_bytes", 0))
        tx = int(st.get("tx_bytes", 0))
        rx_rate = max(0, rx - self.last_rx) / dt if self.last_rx else 0
        self.last_rx, self.last_tx, self.last_ts = rx, tx, now

        state = st.get("state", "disconnected")
        svc_active = bool(st.get("service_active", False))
        self.connected = (state == "connected") or svc_active

        # ModemManager / DPM status banner
        mm_active = bool(st.get("modemmanager_active", False))
        mm_mid = st.get("modemmanager_modem", "")
        dpm_ok = bool(st.get("kernel_dpm_open", False))
        mctx = self.lbl_mm_banner.get_style_context()
        for c in ("badge-ok", "badge-info", "badge-warn"):
            mctx.remove_class(c)
        if mm_active and mm_mid:
            mctx.add_class("badge-ok")
            dpm_txt = "内核 IPA DPM 已打开" if dpm_ok else "等待 DPM 端口"
            self.lbl_mm_banner.set_text(f"● ModemManager 原生接管中 (Modem #{mm_mid}) · {dpm_txt}")
        elif mm_active:
            mctx.add_class("badge-warn")
            self.lbl_mm_banner.set_text("● ModemManager 已运行，等待基带枚举 (可点击下方直接启动)")
        else:
            mctx.add_class("badge-info")
            self.lbl_mm_banner.set_text("● 独立 QMI 模式 (ModemManager 未运行)")

        # Dual-SIM cards
        self.primary_sim = int(st.get("primary_sim_slot", 1))
        sim_slots = st.get("sim_slots") or [
            {"slot": 1, "present": False, "active": False, "iccid": ""},
            {"slot": 2, "present": False, "active": False, "iccid": ""},
        ]
        for s in sim_slots:
            idx = int(s.get("slot", 1))
            if idx not in self.sim_widgets:
                continue
            w = self.sim_widgets[idx]
            present = bool(s.get("present", False))
            is_primary = (idx == self.primary_sim) and present
            sc_ctx = w["card"].get_style_context()
            sc_ctx.remove_class("sim-card")
            sc_ctx.remove_class("sim-card-active")
            sc_ctx.add_class("sim-card-active" if is_primary else "sim-card")

            badges = []
            if is_primary:
                badges.append("主卡")
            if s.get("vonr"):
                badges.append("VoNR")
            elif s.get("volte"):
                badges.append("VoLTE")
            badge_str = f"  [{' · '.join(badges)}]" if badges else ""

            if present:
                w["title"].set_text(f"SIM {idx} · 已插卡{badge_str}")
                iccid = s.get("iccid", "")
                iccid_tail = f"ICCID ···{iccid[-6:]}" if len(iccid) >= 6 else "已就绪"
                ims_str = "IMS 已注册" if s.get("ims_registered") else "CS/待注册"
                w["detail"].set_text(f"{iccid_tail} · {ims_str}")
            else:
                w["title"].set_text(f"SIM {idx} · 未插卡 / 基带未启动")
                w["detail"].set_text("空卡槽")

            w["btn"].set_label("当前主卡" if is_primary else "设为主卡")
            w["btn"].set_sensitive(present and not is_primary and not self.busy)

        # Data state
        ctx = self.lbl_state.get_style_context()
        for c in ("st-ok", "st-wait", "st-off", "st-err"):
            ctx.remove_class(c)
        state_map = {
            "connected": ("已连接", "st-ok"),
            "starting_modem": ("正在启动基带...", "st-wait"),
            "enabling_radio": ("正在开启射频...", "st-wait"),
            "registering": ("正在搜网注册...", "st-wait"),
            "dialing": ("正在拨号获取 IP...", "st-wait"),
            "error": ("连接失败", "st-err"),
            "disconnected": ("未连接", "st-off"),
        }
        txt, cls = state_map.get(state, (state, "st-off"))
        self.lbl_state.set_text(txt)
        ctx.add_class(cls)

        if st.get("error"):
            self.lbl_log.set_text(f"错误: {st['error']}")

        rat = st.get("rat", "--")
        band = st.get("band", "--")
        bw = st.get("bandwidth", "--")
        if rat != "--" and band != "--":
            self.lbl_rat.set_text(f"{rat} · {band} ({bw})" if bw != "--" else f"{rat} · {band}")
        else:
            self.lbl_rat.set_text(st.get("modem_state", "offline"))

        self.val_operator.set_text(st.get("operator", "--"))
        rsrp = st.get("rsrp")
        rssi = st.get("rssi")
        if rsrp is not None:
            sig_txt = f"{signal_bars(rsrp)}  ({rsrp} dBm)"
        elif rssi is not None:
            sig_txt = f"RSSI {rssi} dBm"
        else:
            sig_txt = "--"
        self.val_signal.set_text(sig_txt)

        ip_str = st.get("ipv4", "")
        iface = st.get("iface", "")
        self.val_ip.set_text(f"{ip_str} ({iface})" if ip_str else "--")
        rt_dev = st.get("default_route_dev", "--")
        rt_name = (
            f"{rt_dev} (蜂窝)"
            if (rt_dev.startswith("rmnet") or rt_dev.startswith("qmapmux"))
            else f"{rt_dev} (Wi-Fi)" if rt_dev == "wlan0" else rt_dev
        )
        self.val_route.set_text(rt_name)
        if rx or tx:
            self.val_traffic.set_text(f"↓ {fmt_bytes(rx)} ({fmt_bytes(int(rx_rate))}/s)  ↑ {fmt_bytes(tx)}")
        else:
            self.val_traffic.set_text("--")

        # Wi-Fi status bar
        wctx = self.wifi_lbl.get_style_context()
        if st.get("wlan0_up"):
            wctx.remove_class("wifi-warn")
            wctx.add_class("wifi-ok")
            suffix = " · iSCSI 根盘保护中" if has_active_iscsi() else ""
            self.wifi_lbl.set_text(f"● Wi-Fi 7 (wlan0: {st.get('wlan0_ip', '')}) 正常在线{suffix}")
        else:
            wctx.remove_class("wifi-ok")
            wctx.add_class("wifi-warn")
            self.wifi_lbl.set_text("▲ Wi-Fi (wlan0) 未连接")

        if not self.busy:
            bctx = self.btn_toggle.get_style_context()
            if self.connected:
                bctx.remove_class("btn-connect")
                bctx.add_class("btn-disconnect")
                self.btn_toggle.set_label("断开蜂窝数据")
            else:
                bctx.remove_class("btn-disconnect")
                bctx.add_class("btn-connect")
                self.btn_toggle.set_label("开启 5G/4G 蜂窝数据")
            self.btn_toggle.set_sensitive(True)

        # Services health (Tab 3)
        self.val_svc_dpm.set_text("已打开 (rx=2, tx=24)" if dpm_ok else "未就绪")
        self.val_svc_mm.set_text(f"运行中 (Modem #{mm_mid})" if (mm_active and mm_mid) else ("运行中" if mm_active else "未运行"))

        ims = st.get("ims") or {}
        if ims.get("daemon_active"):
            subs = ims.get("subscriptions", {})
            s1 = subs.get("sim1", {})
            s2 = subs.get("sim2", {})
            ims_parts = []
            if s1.get("vonr"):
                ims_parts.append("SIM1:VoNR")
            elif s1.get("volte"):
                ims_parts.append("SIM1:VoLTE")
            if s2.get("vonr"):
                ims_parts.append("SIM2:VoNR")
            elif s2.get("volte"):
                ims_parts.append("SIM2:VoLTE")
            self.val_svc_ims.set_text(" / ".join(ims_parts) if ims_parts else "已启动 (等待注册)")
        else:
            self.val_svc_ims.set_text("未运行")

        # Voice status (Tab 2 & Tab 3)
        voice = st.get("voice") or {}
        self._apply_voice_status(voice)

    def _apply_voice_status(self, voice: dict) -> None:
        v_active = bool(voice.get("daemon_active", False))
        calls = voice.get("calls") or []
        audio_active = bool(voice.get("audio_active", False))
        route = voice.get("audio_route") or voice.get("route") or "earpiece"
        muted = bool(voice.get("muted", False))
        vol = int(voice.get("volume", 80))
        vsid = voice.get("vsid", "")

        self.val_svc_voice.set_text(
            f"运行中 ({'音频激活 ' + vsid if audio_active else '待机'})" if v_active else "未运行"
        )

        # Sync audio buttons without firing RPC loop
        self._updating_voice_controls = True
        try:
            self.btn_speaker.set_active(route == "speaker")
            self.btn_mute.set_active(muted)
            if abs(self.scale_vol.get_value() - vol) >= 5:
                self.scale_vol.set_value(vol)
        finally:
            self._updating_voice_controls = False

        cctx = self.lbl_call_state.get_style_context()
        for c in ("st-ok", "st-wait", "st-off", "st-err"):
            cctx.remove_class(c)

        if calls:
            c0 = calls[0]
            cstate = str(c0.get("state", "active")).lower()
            num = c0.get("number") or "未知号码"
            sim_s = c0.get("sim_slot", 1)
            is_ims = bool(c0.get("is_ims", False))
            self.incoming_call = cstate in ("incoming", "ringing", "waiting")
            self.in_call = cstate in ("active", "conversation", "dialing", "alerting", "origination")
            if cstate in ("active", "conversation"):
                if self.call_start_ts is None:
                    self.call_start_ts = time.monotonic()
                self.lbl_call_state.set_text("通话中")
                cctx.add_class("st-ok")
            elif self.incoming_call:
                self.call_start_ts = None
                self.lbl_call_state.set_text("来电振铃")
                cctx.add_class("st-wait")
            else:
                self.call_start_ts = None
                self.lbl_call_state.set_text("正在呼叫...")
                cctx.add_class("st-wait")

            tag = "VoLTE/VoNR" if is_ims else "CS 语音"
            rt_cn = "扬声器免提" if route == "speaker" else "听筒"
            self.lbl_call_peer.set_text(f"{num}  ·  SIM {sim_s} ({tag})  ·  {rt_cn}  [{vsid or 'AudioReach'}]")
            self.btn_call.set_label("接听来电" if self.incoming_call else "拨打")
        else:
            self.in_call = False
            self.incoming_call = False
            self.call_start_ts = None
            self.lbl_call_timer.set_text("00:00")
            self.lbl_call_state.set_text("语音待机" if v_active else "语音服务未启动")
            cctx.add_class("st-off")
            self.lbl_call_peer.set_text(
                "当前无通话 · ADSP AudioReach VCPM 就绪" if v_active else "请启用 pista-voiced.service 以接管通话音频"
            )
            self.btn_call.set_label("拨打")

    # ── Data & SIM Actions ──────────────────────────────────────────────────
    def on_switch_sim(self, slot: int) -> None:
        if self.busy:
            return
        self.busy = True
        self.lbl_log.set_text(f"正在切换主卡至 SIM {slot} ...")

        def worker():
            r = subprocess.run(
                ["sudo", "-n", CTL_BIN, "--switch-sim", str(slot)],
                capture_output=True, text=True, timeout=20,
            )
            msg = f"已切换主卡至 SIM {slot}。" if r.returncode == 0 else f"切卡失败: {(r.stderr or r.stdout).strip()}"
            GLib.idle_add(self._finish_action, msg)

        threading.Thread(target=worker, daemon=True).start()

    def on_toggle_clicked(self, _btn) -> None:
        if self.busy:
            return
        self.busy = True
        self.btn_toggle.set_sensitive(False)

        if self.connected:
            self.btn_toggle.set_label("正在断开...")
            self.lbl_log.set_text("正在停止蜂窝数据并恢复 Wi-Fi 默认路由...")

            def stop_worker():
                r = subprocess.run(["sudo", "-n", "systemctl", "stop", SERVICE_NAME], capture_output=True, text=True)
                msg = "已断开蜂窝数据，默认出口已切回 Wi-Fi。" if r.returncode == 0 else f"断开失败: {r.stderr.strip()}"
                GLib.idle_add(self._finish_action, msg)

            threading.Thread(target=stop_worker, daemon=True).start()
        else:
            apn_raw = self.combo_apn.get_child().get_text().strip()
            apn = "" if (not apn_raw or apn_raw.startswith("自动")) else apn_raw
            backend = self.combo_backend.get_active_id() or "auto"
            cfg = {
                "apn": apn,
                "profile": 1,
                "mux_id": 1,
                "iface": "rmnet_data0",
                "sim_slot": self.primary_sim,
                "backend": backend,
                "enable_5g": self.sw_5g.get_active(),
                "default_route": self.sw_default.get_active(),
            }
            self.btn_toggle.set_label("正在连接 5G/4G...")
            self.lbl_log.set_text("正在保存配置并启动 SM8750 基带拨号（优先 ModemManager，首次约 5~10 秒）...")

            def start_worker():
                r1 = subprocess.run(
                    ["sudo", "-n", CTL_BIN, "--write-config", json.dumps(cfg)],
                    capture_output=True, text=True,
                )
                if r1.returncode != 0:
                    GLib.idle_add(self._finish_action, f"写入配置失败: {r1.stderr.strip()}")
                    return
                r2 = subprocess.run(["sudo", "-n", "systemctl", "restart", SERVICE_NAME], capture_output=True, text=True)
                if r2.returncode != 0:
                    GLib.idle_add(self._finish_action, f"启动服务失败: {r2.stderr.strip()}")
                    return
                for _ in range(25):
                    time.sleep(0.8)
                    sr = subprocess.run([CTL_BIN, "--status"], capture_output=True, text=True)
                    if sr.returncode == 0 and sr.stdout.strip():
                        st = json.loads(sr.stdout)
                        GLib.idle_add(self._apply_status, st)
                        if st.get("state") == "connected":
                            GLib.idle_add(
                                self._finish_action,
                                f"连接成功！IPv4: {st.get('ipv4')} · {st.get('rat')} {st.get('band')}",
                            )
                            return
                        if st.get("state") == "error":
                            GLib.idle_add(self._finish_action, f"连接失败: {st.get('error')}")
                            return
                GLib.idle_add(self._finish_action, "仍在拨号中，请稍候自动刷新...")

            threading.Thread(target=start_worker, daemon=True).start()

    def _finish_action(self, msg: str) -> None:
        self.busy = False
        self.lbl_log.set_text(msg)
        self.poll_async()

    # ── Voice Actions ───────────────────────────────────────────────────────
    def _run_voice_cmd(self, args: list[str], desc: str) -> None:
        def worker():
            try:
                r = subprocess.run(
                    ["sudo", "-n", VOICE_BIN, *args],
                    capture_output=True, text=True, timeout=8,
                )
                out = (r.stdout.strip() or r.stderr.strip())
                msg = f"{desc}完成" if r.returncode == 0 else f"{desc}失败: {out}"
            except Exception as e:
                msg = f"{desc}异常: {e}"
            GLib.idle_add(self.lbl_log.set_text, msg)
            GLib.idle_add(self.poll_async)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dial_sim_toggled(self, btn: Gtk.ToggleButton, slot: int) -> None:
        if not btn.get_active():
            return
        self.dial_sim = slot
        other = self.btn_dial_sim2 if slot == 1 else self.btn_dial_sim1
        if other.get_active():
            other.set_active(False)

    def _on_dialpad_key(self, _btn, digit: str) -> None:
        if self.in_call:
            self._run_voice_cmd(["--dtmf", digit, "--sim-slot", str(self.dial_sim)], f"发送按键 {digit}")
        else:
            self.entry_number.set_text(self.entry_number.get_text() + digit)

    def _on_backspace(self, _btn) -> None:
        txt = self.entry_number.get_text()
        if txt:
            self.entry_number.set_text(txt[:-1])

    def _on_call_or_answer(self, _btn) -> None:
        if self.incoming_call:
            self._run_voice_cmd(["--answer", "--sim-slot", str(self.dial_sim)], "接听来电")
            return
        num = self.entry_number.get_text().strip()
        if not num:
            self.lbl_log.set_text("请先输入要拨打的号码。")
            return
        self._run_voice_cmd(["--dial", num, "--sim-slot", str(self.dial_sim)], f"SIM {self.dial_sim} 拨打 {num}")

    def _on_hangup(self, _btn) -> None:
        self._run_voice_cmd(["--hangup", "--sim-slot", str(self.dial_sim)], "挂断通话")

    def _on_speaker_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._updating_voice_controls:
            return
        route = "speaker" if btn.get_active() else "earpiece"
        self._run_voice_cmd(["--route", route], "切换免提" if route == "speaker" else "切换听筒")

    def _on_mute_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._updating_voice_controls:
            return
        mode = "on" if btn.get_active() else "off"
        self._run_voice_cmd(["--mute", mode], "静音" if mode == "on" else "取消静音")

    def _on_volume_changed(self, scale: Gtk.Scale) -> None:
        if self._updating_voice_controls:
            return
        vol = int(scale.get_value())
        self._run_voice_cmd(["--volume", str(vol)], f"调节通话音量 {vol}%")

    # ── Diagnostics ─────────────────────────────────────────────────────────
    def on_ping_clicked(self, _btn) -> None:
        self.btn_ping.set_sensitive(False)
        self.lbl_log.set_text("正在通过蜂窝接口测试 ping baidu.com ...")

        def ping_worker():
            r = subprocess.run(
                ["sudo", "-n", CTL_BIN, "--ping-test", "baidu.com"],
                capture_output=True, text=True, timeout=15,
            )
            out = r.stdout.strip() or r.stderr.strip() or "无输出"
            GLib.idle_add(self._finish_ping, out)

        threading.Thread(target=ping_worker, daemon=True).start()

    def _finish_ping(self, out: str) -> None:
        self.btn_ping.set_sensitive(True)
        self.lbl_log.set_text(out)


def main() -> None:
    win = CellularWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
