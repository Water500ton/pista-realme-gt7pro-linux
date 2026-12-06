#!/usr/bin/env python3
"""5G/4G Dual-SIM Cellular Data & ModemManager Helper for Realme GT7 Pro (SM8750 IPA v5.5).

Handles:
- Automatic MPSS (`remoteproc0`) startup & kernel IPA auto-DPM detection
- ModemManager-first takeover (`--backend auto|mm|qmi`) with iSCSI-safe routing
  (metric 100 on cellular interface; never touches wlan0/LAN iSCSI routes)
- Direct QMI fallback (DPM if not opened by kernel + WDA QMAPv5 + WDS mux bind)
- Full Dual-SIM (DSDS) inspection (`QMI_UIM_GET_SLOT_STATUS`, per-SIM NAS/IMSA)
  and active SIM slot switching (`--switch-sim 1|2`, `--sim-slot 1|2`)
- Live JSON status snapshot (`--status`) including Dual-SIM, ModemManager,
  VoLTE/VoNR (`pista-imsd`), and Voice Call (`pista-voiced`) state
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from typing import Any

for _d in (os.path.dirname(os.path.abspath(__file__)), "/usr/local/lib/pista", "/usr/local/bin"):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import pista_qmi as qmi  # noqa: E402

RPROC_STATE = "/sys/class/remoteproc/remoteproc0/state"
RPROC_RECOVERY = "/sys/class/remoteproc/remoteproc0/recovery"
IPA_DPM_SYSFS = "/sys/class/net/rmnet_ipa0/dpm_port_open"
DEFAULT_CONFIG_PATH = "/etc/pista-cellular.conf"
DEFAULT_STATUS_PATH = "/run/pista-cellular.status"
IMSD_STATUS_PATH = "/run/pista-imsd.status"
VOICED_STATUS_PATH = "/run/pista-voiced.status"


def write_status(path: str, data: dict[str, Any]) -> None:
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


RESOLV_BEGIN = "# >>> pista-cellular >>>"
RESOLV_END = "# <<< pista-cellular <<<"


def _strip_resolv_block(text: str) -> str:
    return re.sub(
        rf"(?ms)^{re.escape(RESOLV_BEGIN)}\n.*?^{re.escape(RESOLV_END)}\n?",
        "",
        text,
    )


def apply_cellular_dns(iface: str, dns_list: list[str]) -> None:
    eff_dns = [d for d in dns_list if d] or ["223.5.5.5", "114.114.114.114"]
    resolved_ok = False
    if shutil.which("resolvectl"):
        r1 = subprocess.run(["resolvectl", "dns", iface, *eff_dns], stderr=subprocess.DEVNULL)
        subprocess.run(["resolvectl", "domain", iface, "~."], stderr=subprocess.DEVNULL)
        resolved_ok = (r1.returncode == 0)

    resolv_path = "/etc/resolv.conf"
    if not os.path.islink(resolv_path):
        existing = ""
        if os.path.isfile(resolv_path):
            try:
                existing = open(resolv_path, encoding="utf-8", errors="ignore").read()
            except OSError:
                return
        cleaned = _strip_resolv_block(existing)
        has_working_ns = any(
            re.match(r"^\s*nameserver\s+(?!127\.)\S+", ln)
            for ln in cleaned.splitlines()
        )
        if (not resolved_ok) or (not has_working_ns):
            block = (
                f"{RESOLV_BEGIN}\n"
                + "".join(f"nameserver {d}\n" for d in eff_dns)
                + f"{RESOLV_END}\n"
            )
            prefix = cleaned if (not cleaned or cleaned.endswith("\n")) else cleaned + "\n"
            try:
                with open(resolv_path, "w", encoding="utf-8") as f:
                    f.write(prefix + block)
            except OSError:
                pass


def revert_cellular_dns(iface: str) -> None:
    if shutil.which("resolvectl"):
        subprocess.run(["resolvectl", "revert", iface], stderr=subprocess.DEVNULL)
    resolv_path = "/etc/resolv.conf"
    if os.path.isfile(resolv_path) and not os.path.islink(resolv_path):
        try:
            existing = open(resolv_path, encoding="utf-8", errors="ignore").read()
            cleaned = _strip_resolv_block(existing)
            if cleaned != existing:
                with open(resolv_path, "w", encoding="utf-8") as f:
                    f.write(cleaned)
            # Clean empty comment leftovers
        except OSError:
            pass


def read_config(path: str) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "apn": "",
        "profile": 1,
        "mux_id": 1,
        "iface": "rmnet_data0",
        "sim_slot": 1,
        "backend": "auto",  # "auto" | "mm" | "qmi"
        "enable_5g": True,
        "default_route": True,
    }
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def read_net_stats(iface: str) -> tuple[int, int]:
    base = f"/sys/class/net/{iface}/statistics"
    try:
        rx = int(open(f"{base}/rx_bytes").read().strip())
        tx = int(open(f"{base}/tx_bytes").read().strip())
        return rx, tx
    except OSError:
        return 0, 0


def run_cmd(cmd: list[str], timeout: float = 3.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except Exception:
        return ""


def is_kernel_dpm_open() -> bool:
    try:
        return open(IPA_DPM_SYSFS).read().strip() == "1"
    except OSError:
        return False


def detect_modemmanager() -> tuple[bool, str, dict[str, Any]]:
    """Return (mm_active, modem_id_or_empty, parsed_mm_json)."""
    svc = run_cmd(["systemctl", "is-active", "ModemManager.service"], timeout=1.5).strip()
    if svc != "active" or not shutil.which("mmcli"):
        return False, "", {}
    out = run_cmd(["mmcli", "-L", "-J"], timeout=2.0)
    if not out.strip():
        return True, "", {}
    try:
        modems = json.loads(out).get("modem-list", [])
    except Exception:
        modems = []
    if not modems:
        return True, "", {}
    mpath = modems[0]
    mid = mpath.rsplit("/", 1)[-1]
    info_out = run_cmd(["mmcli", "-m", mid, "-J"], timeout=2.5)
    try:
        info = json.loads(info_out).get("modem", {})
    except Exception:
        info = {}
    return True, mid, info


def load_json_file(path: str) -> dict[str, Any]:
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:
            pass
    return {}


def query_dual_sim_slots(ims_status: dict[str, Any], mm_info: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    """Query Dual-SIM physical slots (SIM 1 & SIM 2) with IMS/VoLTE/VoNR enrichment."""
    primary_slot = 1
    slots: list[dict[str, Any]] = []

    # Try QMI_UIM_GET_SLOT_STATUS directly first (gives both physical slots & ICCIDs in DSDS)
    try:
        raw_slots = qmi.query_uim_slots(timeout=2.0)
        for s in raw_slots:
            pidx = s["physical_slot"]
            if s["active"] and s["logical_slot"] == 1:
                primary_slot = pidx
            ims_sub = ims_status.get("subscriptions", {}).get(f"sim{pidx}", {})
            slots.append({
                "slot": pidx,
                "present": s["present"],
                "active": s["active"],
                "logical_slot": s["logical_slot"],
                "iccid": s["iccid"],
                "ims_registered": bool(ims_sub.get("registered", False)),
                "volte": bool(ims_sub.get("volte", False)),
                "vonr": bool(ims_sub.get("vonr", False)),
                "voice_rat": ims_sub.get("voice_rat", ""),
            })
    except Exception:
        pass

    # Merge ModemManager primary slot info if present
    if mm_info:
        gen = mm_info.get("generic", {})
        ps = gen.get("primary-sim-slot")
        if ps and str(ps).isdigit():
            primary_slot = int(ps)
        if not slots:
            sim_slots = gen.get("sim-slots", []) or []
            for idx, spath in enumerate(sim_slots, start=1):
                present = bool(spath and spath != "/")
                ims_sub = ims_status.get("subscriptions", {}).get(f"sim{idx}", {})
                slots.append({
                    "slot": idx,
                    "present": present,
                    "active": idx == primary_slot and present,
                    "logical_slot": 1 if idx == primary_slot else 2,
                    "iccid": "",
                    "ims_registered": bool(ims_sub.get("registered", False)),
                    "volte": bool(ims_sub.get("volte", False)),
                    "vonr": bool(ims_sub.get("vonr", False)),
                    "voice_rat": ims_sub.get("voice_rat", ""),
                })

    if not slots:
        # Ensure GUI always has 2 physical slot entries for GT7 Pro dual tray
        for idx in (1, 2):
            ims_sub = ims_status.get("subscriptions", {}).get(f"sim{idx}", {})
            slots.append({
                "slot": idx,
                "present": False,
                "active": False,
                "logical_slot": 0,
                "iccid": "",
                "ims_registered": bool(ims_sub.get("registered", False)),
                "volte": bool(ims_sub.get("volte", False)),
                "vonr": bool(ims_sub.get("vonr", False)),
                "voice_rat": ims_sub.get("voice_rat", ""),
            })

    return primary_slot, slots


def get_live_status(iface: str = "rmnet_data0") -> dict[str, Any]:
    cfg = read_config(DEFAULT_CONFIG_PATH)
    st: dict[str, Any] = {
        "service_active": False,
        "backend": cfg.get("backend", "auto"),
        "active_backend": "qmi",
        "modemmanager_active": False,
        "modemmanager_modem": "",
        "kernel_dpm_open": is_kernel_dpm_open(),
        "state": "disconnected",
        "modem_state": "offline",
        "operating_mode": "offline",
        "registration": "unregistered",
        "operator": "--",
        "rat": "--",
        "band": "--",
        "bandwidth": "--",
        "rssi": None,
        "rsrp": None,
        "sinr": None,
        "primary_sim_slot": int(cfg.get("sim_slot", 1)),
        "sim_slots": [],
        "iface": iface,
        "ipv4": "",
        "gw": "",
        "dns": [],
        "default_route_dev": "",
        "rx_bytes": 0,
        "tx_bytes": 0,
        "wlan0_up": False,
        "wlan0_ip": "",
        "ims": load_json_file(IMSD_STATUS_PATH),
        "voice": load_json_file(VOICED_STATUS_PATH),
        "error": "",
    }

    svc = run_cmd(["systemctl", "is-active", "pista-cellular.service"], timeout=1.5).strip()
    st["service_active"] = svc in ("active", "activating")
    if os.path.exists(DEFAULT_STATUS_PATH):
        saved = load_json_file(DEFAULT_STATUS_PATH)
        for k in ("state", "ipv4", "gw", "dns", "error", "iface", "active_backend"):
            if k in saved:
                st[k] = saved[k]
        iface = st["iface"] or iface

    mm_active, mm_mid, mm_info = detect_modemmanager()
    st["modemmanager_active"] = mm_active
    st["modemmanager_modem"] = mm_mid
    if mm_active and mm_mid:
        st["active_backend"] = "mm"

    try:
        st["modem_state"] = open(RPROC_STATE).read().strip()
    except OSError:
        pass

    # Detect active cellular netdev (either rmnet_data0 or ModemManager qmapmux0.0)
    cand_ifaces = [iface] + [
        n for n in ("qmapmux0.0", "rmnet_data0", "rmnet_ipa0") if n != iface
    ]
    for cand in cand_ifaces:
        if os.path.exists(f"/sys/class/net/{cand}"):
            ip_out = run_cmd(["ip", "-4", "-br", "addr", "show", cand], timeout=1.5)
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)", ip_out)
            if m:
                st["iface"] = cand
                st["ipv4"] = m.group(1)
                st["state"] = "connected"
                st["rx_bytes"], st["tx_bytes"] = read_net_stats(cand)
                break

    if st["state"] != "connected" and not st["service_active"]:
        st["state"] = "disconnected"
        st["ipv4"] = ""
        st["gw"] = ""
        st["dns"] = []

    wlan_out = run_cmd(["ip", "-4", "-br", "addr", "show", "wlan0"], timeout=1.5)
    st["wlan0_up"] = "UP" in wlan_out
    m = re.search(r"(\d+\.\d+\.\d+\.\d+)", wlan_out)
    if m:
        st["wlan0_ip"] = m.group(1)

    rt = run_cmd(["ip", "route", "show", "default"], timeout=1.5)
    for line in rt.splitlines():
        m = re.search(r"\bdev\s+(\S+)", line)
        if m:
            st["default_route_dev"] = m.group(1)
            break

    if st["modem_state"] == "running":
        pslot, slots = query_dual_sim_slots(st["ims"], mm_info)
        st["primary_sim_slot"] = pslot
        st["sim_slots"] = slots

        dms = run_cmd(["qmicli", "-d", "qrtr://0", "--dms-get-operating-mode"], timeout=2.0)
        m = re.search(r"Mode:\s*'([^']+)'", dms)
        if m:
            st["operating_mode"] = m.group(1)

        nas = run_cmd(["qmicli", "-d", "qrtr://0", "--nas-get-serving-system"], timeout=2.0)
        m = re.search(r"Registration state:\s*'([^']+)'", nas)
        if m:
            st["registration"] = m.group(1)
        mcc_m = re.search(r"MCC:\s*'(\d+)'", nas)
        mnc_m = re.search(r"MNC:\s*'(\d+)'", nas)
        if mcc_m and mnc_m:
            mcc, mnc = mcc_m.group(1), mnc_m.group(1)
            st["operator"] = qmi.PLMN_MAP.get((mcc, mnc), f"PLMN {mcc}-{mnc}")

        band = run_cmd(["qmicli", "-d", "qrtr://0", "--nas-get-rf-band-info"], timeout=2.0)
        m_rat = re.search(r"Radio Interface:\s*'([^']+)'", band)
        m_bnd = re.search(r"Active Band Class:\s*'([^']+)'", band)
        m_bw = re.search(r"Bandwidth:\s*'([^']+)'", band)
        if m_rat:
            rat = m_rat.group(1).lower()
            st["rat"] = "5G NR" if rat == "5gnr" else rat.upper()
        if m_bnd:
            b = m_bnd.group(1).replace("nr5g-", "n").replace("eutran-", "B")
            st["band"] = b
        if m_bw:
            bw = m_bw.group(1).replace("5gnr-", "")
            st["bandwidth"] = f"{bw} MHz" if bw.isdigit() else bw

        sig = run_cmd(["qmicli", "-d", "qrtr://0", "--nas-get-signal-info"], timeout=2.0)
        m_rsrp = re.search(r"RSRP:\s*'(-?\d+)\s*dBm'", sig)
        m_rssi = re.search(r"RSSI:\s*'(-?\d+)\s*dBm'", sig)
        m_snr = re.search(r"SNR:\s*'(-?[\d.]+)\s*dB'", sig)
        if m_rsrp:
            st["rsrp"] = int(m_rsrp.group(1))
        if m_rssi:
            st["rssi"] = int(m_rssi.group(1))
        if m_snr:
            st["sinr"] = float(m_snr.group(1))
    else:
        _, slots = query_dual_sim_slots(st["ims"], mm_info)
        st["sim_slots"] = slots

    return st


def ensure_modem_registered(enable_5g: bool, status_path: str) -> None:
    if not shutil.which("qmicli"):
        raise RuntimeError("缺少 qmicli，请先安装 libqmi-utils (missing qmicli, install libqmi-utils)")
    if os.path.exists(RPROC_STATE):
        state = open(RPROC_STATE).read().strip()
        if state != "running":
            write_status(status_path, {"state": "starting_modem", "error": ""})
            print("Starting MPSS (remoteproc0)...", flush=True)
            try:
                open(RPROC_RECOVERY, "w").write("disabled")
            except OSError:
                pass
            open(RPROC_STATE, "w").write("start")
            for _ in range(24):
                if os.path.exists("/sys/class/net/rmnet_ipa0"):
                    break
                time.sleep(0.5)
            time.sleep(2.0)

    mode = run_cmd(["qmicli", "-d", "qrtr://0", "--dms-get-operating-mode"], timeout=3.0)
    if "'online'" not in mode:
        write_status(status_path, {"state": "enabling_radio", "error": ""})
        print("Bringing modem radio online...", flush=True)
        subprocess.run(["qmicli", "-d", "qrtr://0", "--dms-set-operating-mode=online"], check=True)
        time.sleep(1.5)

    pref = "5gnr|lte|umts|gsm" if enable_5g else "lte|umts|gsm"
    subprocess.run(
        ["qmicli", "-d", "qrtr://0", f"--nas-set-system-selection-preference={pref}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    write_status(status_path, {"state": "registering", "error": ""})
    print("Waiting for cellular network registration...", flush=True)
    for _ in range(30):
        out = run_cmd(["qmicli", "-d", "qrtr://0", "--nas-get-serving-system"], timeout=3.0)
        if "Registration state: 'registered'" in out:
            return
        time.sleep(1.0)
    raise RuntimeError("Timed out waiting for cellular registration")


def switch_primary_sim(slot: int) -> None:
    if slot not in (1, 2):
        raise ValueError("SIM slot must be 1 or 2")
    mm_active, mm_mid, _ = detect_modemmanager()
    if mm_active and mm_mid:
        r = subprocess.run(
            ["mmcli", "-m", mm_mid, f"--set-primary-sim-slot={slot}"],
            capture_output=True, text=True, timeout=10.0,
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or f"mmcli switch SIM to slot {slot} failed")
    else:
        qmi.switch_uim_slot(physical_slot=slot, logical_slot=1)
    cfg = read_config(DEFAULT_CONFIG_PATH)
    cfg["sim_slot"] = slot
    with open(DEFAULT_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.chmod(DEFAULT_CONFIG_PATH, 0o644)


def run_mm_session(mm_mid: str, apn: str, enable_5g: bool, default_route: bool,
                   status_path: str) -> int:
    """Connect and hold a ModemManager multiplexed QMAPv5 bearer with iSCSI-safe routing."""
    write_status(status_path, {"state": "dialing", "active_backend": "mm", "error": ""})
    subprocess.run(["mmcli", "-m", mm_mid, "-e"], stderr=subprocess.DEVNULL)
    modes = "5g|4g|3g|2g" if enable_5g else "4g|3g|2g"
    subprocess.run(["mmcli", "-m", mm_mid, f"--set-allowed-modes={modes}"], stderr=subprocess.DEVNULL)

    conn_arg = f"ip-type=ipv4,multiplex=requested"
    if apn:
        conn_arg = f"apn={apn}," + conn_arg
    r = subprocess.run(
        ["mmcli", "-m", mm_mid, f"--simple-connect={conn_arg}"],
        capture_output=True, text=True, timeout=30.0,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "ModemManager simple-connect failed")

    # Query bearer IP configuration
    m_out = run_cmd(["mmcli", "-m", mm_mid, "-J"], timeout=3.0)
    bearers = json.loads(m_out).get("modem", {}).get("generic", {}).get("bearers", [])
    if not bearers:
        raise RuntimeError("ModemManager connected but no bearer found")
    bpath = bearers[-1]
    b_info = json.loads(run_cmd(["mmcli", "-b", bpath, "-J"], timeout=3.0)).get("bearer", {})
    b_iface = b_info.get("status", {}).get("interface", "qmapmux0.0")
    ipv4_cfg = b_info.get("ipv4-config", {})
    ip_str = ipv4_cfg.get("address", "")
    prefix = ipv4_cfg.get("prefix", "32") or "32"
    gw_str = ipv4_cfg.get("gateway", "")
    dns_list = [d for d in (ipv4_cfg.get("dns", []) or []) if d]

    if not ip_str:
        raise RuntimeError("ModemManager bearer has no IPv4 address")

    subprocess.run(["ip", "link", "set", b_iface, "up"], check=True)
    subprocess.run(["ip", "addr", "replace", f"{ip_str}/{prefix}", "dev", b_iface], check=True)
    if default_route:
        subprocess.run(
            ["ip", "route", "replace", "default", "dev", b_iface, "src", ip_str, "metric", "100"],
            check=True,
        )
    apply_cellular_dns(b_iface, dns_list)

    write_status(status_path, {
        "state": "connected",
        "active_backend": "mm",
        "iface": b_iface,
        "ipv4": ip_str,
        "gw": gw_str,
        "dns": dns_list,
        "default_route": default_route,
        "error": "",
    })
    print(f"Connected via ModemManager on {b_iface}: IPv4={ip_str} GW={gw_str}", flush=True)

    stop = False

    def _sig(_s, _f):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    while not stop:
        time.sleep(0.5)

    revert_cellular_dns(b_iface)
    subprocess.run(["ip", "route", "del", "default", "dev", b_iface, "metric", "100"], stderr=subprocess.DEVNULL)
    subprocess.run(["mmcli", "-m", mm_mid, "--simple-disconnect"], stderr=subprocess.DEVNULL)
    write_status(status_path, {"state": "disconnected", "active_backend": "mm", "ipv4": "", "gw": "", "dns": [], "error": ""})
    print("Disconnected ModemManager session cleanly.", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Realme GT7 Pro SM8750 5G/4G Dual-SIM cellular helper")
    ap.add_argument("--config", default="", help="Load JSON config file (e.g. /etc/pista-cellular.conf)")
    ap.add_argument("--write-config", default="", help="Write JSON config string to /etc/pista-cellular.conf and exit")
    ap.add_argument("--status", action="store_true", help="Print live JSON status and exit")
    ap.add_argument("--switch-sim", type=int, choices=(1, 2), default=0, help="Switch primary SIM slot (1 or 2)")
    ap.add_argument("--sim-slot", type=int, choices=(1, 2), default=None, help="SIM subscription slot for data (1 or 2)")
    ap.add_argument("--backend", choices=("auto", "mm", "qmi"), default=None, help="Control backend (auto|mm|qmi)")
    ap.add_argument("--ping-test", default="", help="Run 3-packet ping test over cellular interface and exit")
    ap.add_argument("--status-file", default=DEFAULT_STATUS_PATH, help="Runtime status JSON file path")
    ap.add_argument("--apn", default=None, help="3GPP APN name (e.g. 3GNET, cmnet, ctnet); empty uses --profile")
    ap.add_argument("--profile", type=int, default=None, help="3GPP profile index when --apn is empty (default: 1)")
    ap.add_argument("--mux-id", type=int, default=None, help="RMNET QMAP mux_id (default: 1)")
    ap.add_argument("--iface", default=None, help="Virtual rmnet netdev name (default: rmnet_data0)")
    ap.add_argument("--no-5g", action="store_true", help="Use 4G LTE/UMTS/GSM instead of 5G NR priority")
    ap.add_argument(
        "--default-route", "--set-default-route", dest="default_route", action="store_true",
        help="Route internet via cellular (metric 100) while keeping wlan0/LAN iSCSI routes untouched",
    )
    args = ap.parse_args()

    if args.status:
        print(json.dumps(get_live_status(args.iface or "rmnet_data0"), ensure_ascii=False))
        return 0

    if args.switch_sim:
        if os.geteuid() != 0:
            print("Root required for --switch-sim", file=sys.stderr)
            return 1
        try:
            switch_primary_sim(args.switch_sim)
            print(f"Switched primary SIM slot to SIM {args.switch_sim}")
            return 0
        except Exception as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1

    if args.write_config:
        if os.geteuid() != 0:
            print("Root required for --write-config", file=sys.stderr)
            return 1
        data = json.loads(args.write_config)
        cfg = read_config(DEFAULT_CONFIG_PATH)
        for k in ("apn", "profile", "mux_id", "iface", "sim_slot", "backend", "enable_5g", "default_route"):
            if k in data:
                cfg[k] = data[k]
        with open(DEFAULT_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.chmod(DEFAULT_CONFIG_PATH, 0o644)
        return 0

    if args.ping_test:
        st = get_live_status(args.iface or "rmnet_data0")
        iface = st.get("iface") or args.iface or "rmnet_data0"
        host = args.ping_test
        if not os.path.exists(f"/sys/class/net/{iface}"):
            print("蜂窝接口未连接", file=sys.stderr)
            return 1
        try:
            ip = socket.gethostbyname(host)
        except Exception as e:
            print(f"DNS 解析失败: {e}", file=sys.stderr)
            return 1
        ip_out = run_cmd(["ip", "-4", "-br", "addr", "show", iface], timeout=1.5)
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)", ip_out)
        if not m:
            print("未获取到蜂窝 IPv4", file=sys.stderr)
            return 1
        src_ip = m.group(1)
        added_route = False
        rt_check = run_cmd(["ip", "route", "get", ip], timeout=1.5)
        if f"dev {iface}" not in rt_check and os.geteuid() == 0:
            subprocess.run(["ip", "route", "replace", f"{ip}/32", "dev", iface, "src", src_ip], check=False)
            added_route = True
        try:
            r = subprocess.run(["ping", "-I", iface, "-c", "3", "-W", "3", ip], capture_output=True, text=True)
            print(r.stdout.strip() or r.stderr.strip())
            return r.returncode
        finally:
            if added_route:
                subprocess.run(["ip", "route", "del", f"{ip}/32", "dev", iface], stderr=subprocess.DEVNULL)

    if os.geteuid() != 0:
        print("Please run as root (sudo pista-cellular).", file=sys.stderr)
        return 1

    cfg = read_config(args.config)
    apn = args.apn if args.apn is not None else cfg["apn"]
    profile = args.profile if args.profile is not None else int(cfg["profile"])
    mux_id = args.mux_id if args.mux_id is not None else int(cfg["mux_id"])
    iface = args.iface if args.iface is not None else cfg["iface"]
    sim_slot = args.sim_slot if args.sim_slot is not None else int(cfg.get("sim_slot", 1))
    backend = args.backend if args.backend is not None else str(cfg.get("backend", "auto"))
    enable_5g = (not args.no_5g) if args.no_5g else bool(cfg["enable_5g"])
    default_route = True if args.default_route else (bool(cfg["default_route"]) if args.config else False)

    try:
        mm_active, mm_mid, _ = detect_modemmanager()
        if backend in ("auto", "mm") and mm_active and mm_mid:
            try:
                return run_mm_session(mm_mid, apn, enable_5g, default_route, args.status_file)
            except Exception as mm_err:
                if backend == "mm":
                    raise
                print(f"ModemManager connect failed ({mm_err}), falling back to direct QMI...", flush=True)

        ensure_modem_registered(enable_5g=enable_5g, status_path=args.status_file)
        write_status(args.status_file, {"state": "dialing", "active_backend": "qmi", "error": ""})

        wds_port = qmi.lookup_qrtr_port(qmi.QMI_SVC_WDS)
        subprocess.run(["modprobe", "rmnet"], check=False)
        subprocess.run(["ip", "link", "set", "rmnet_ipa0", "up"], check=True)

        # 1. Open embedded IPA hardware data port ONLY if kernel ipa.ko didn't already open it
        dpm_sock = None
        if not is_kernel_dpm_open():
            dpm_port = qmi.lookup_qrtr_port(qmi.QMI_SVC_DPM)
            dpm_sock = socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0)
            dpm_sock.settimeout(10.0)
            res, err, _ = qmi.qmi_call(
                dpm_sock, dpm_port, 1, qmi.QMI_DPM_OPEN_PORT,
                qmi.tlv(0x11, struct.pack(
                    "<BIIII", 1, qmi.EP_EMBEDDED, qmi.IPA_EP_IFACE,
                    qmi.IPA_AP_MODEM_TX_EP, qmi.IPA_AP_MODEM_RX_EP,
                )),
            )
            if res != 0 and err != 0x001A:
                raise RuntimeError(f"QMI DPM Open Port failed: err={err}")
        else:
            print("Kernel IPA driver already opened embedded QMI DPM port.", flush=True)

        # 2. Configure QMAPv5 raw-IP aggregation on embedded IPA endpoint
        subprocess.run(
            [
                "qmicli", "-d", "qrtr://0",
                f"--wda-set-data-format=link-layer-protocol=raw-ip,ul-protocol=qmapv5,dl-protocol=qmapv5,"
                f"dl-max-datagrams=32,dl-datagram-max-size=16384,ep-type=embedded,ep-iface-number={qmi.IPA_EP_IFACE}",
            ],
            check=True, stdout=subprocess.DEVNULL,
        )

        # 3. Bind WDS subscription (SIM1=0 / SIM2=1), mux port, and start IPv4 packet data call
        wds_sock = socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0)
        wds_sock.settimeout(15.0)
        qmi.qmi_bind_subscription(wds_sock, wds_port, 1, qmi.QMI_WDS_BIND_SUBSCRIPTION, sim_slot - 1)
        res, err, _ = qmi.qmi_call(
            wds_sock, wds_port, 2, qmi.QMI_WDS_BIND_MUX_DATA_PORT,
            qmi.tlv(0x10, struct.pack("<II", qmi.EP_EMBEDDED, qmi.IPA_EP_IFACE))
            + qmi.tlv(0x11, struct.pack("<B", mux_id)),
        )
        if res != 0:
            raise RuntimeError(f"QMI WDS Bind Mux failed: err={err}")

        qmi.qmi_call(wds_sock, wds_port, 3, qmi.QMI_WDS_SET_CLIENT_IP_FAMILY,
                     qmi.tlv(0x01, struct.pack("<B", 4)))

        start_tlvs = qmi.tlv(0x19, struct.pack("<B", 4))
        if apn:
            start_tlvs = qmi.tlv(0x14, apn.encode("ascii")) + start_tlvs
        else:
            start_tlvs = qmi.tlv(0x31, struct.pack("<B", profile)) + start_tlvs

        res, err, tlvs = qmi.qmi_call(wds_sock, wds_port, 4, qmi.QMI_WDS_START_NETWORK, start_tlvs)
        if res != 0:
            raise RuntimeError(f"QMI WDS Start Network failed: err={err}")
        pkt_handle = struct.unpack("<I", tlvs[0x01])[0]

        res, err, tlvs = qmi.qmi_call(
            wds_sock, wds_port, 5, qmi.QMI_WDS_GET_CURRENT_SETTINGS,
            qmi.tlv(0x10, struct.pack("<I", 0x00001FD0)),
        )
        if res != 0:
            raise RuntimeError(f"QMI WDS Get Current Settings failed: err={err}")

        ip_str = socket.inet_ntoa(struct.pack(">I", struct.unpack("<I", tlvs[0x1E])[0]))
        gw_str = socket.inet_ntoa(struct.pack(">I", struct.unpack("<I", tlvs[0x20])[0])) if 0x20 in tlvs else ""
        dns_list = []
        if 0x15 in tlvs:
            dns_list.append(socket.inet_ntoa(struct.pack(">I", struct.unpack("<I", tlvs[0x15])[0])))
        if 0x16 in tlvs:
            dns_list.append(socket.inet_ntoa(struct.pack(">I", struct.unpack("<I", tlvs[0x16])[0])))

        # 4. Create QMAPv5 rmnet interface with hardware checksum offload
        subprocess.run(["ip", "link", "del", iface], stderr=subprocess.DEVNULL)
        subprocess.run(
            [
                "ip", "link", "add", "link", "rmnet_ipa0", "name", iface,
                "type", "rmnet", "mux_id", str(mux_id),
                "ingress-deaggregation", "on",
                "ingress-mapv5-checksum", "on",
                "egress-mapv5-checksum", "on",
            ],
            check=True,
        )
        subprocess.run(["ip", "link", "set", iface, "up"], check=True)
        subprocess.run(["ip", "addr", "add", f"{ip_str}/32", "dev", iface], check=True)
        if default_route:
            subprocess.run(
                ["ip", "route", "replace", "default", "dev", iface, "src", ip_str, "metric", "100"],
                check=True,
            )
        apply_cellular_dns(iface, dns_list)

        write_status(args.status_file, {
            "state": "connected",
            "active_backend": "qmi",
            "iface": iface,
            "sim_slot": sim_slot,
            "ipv4": ip_str,
            "gw": gw_str,
            "dns": dns_list,
            "default_route": default_route,
            "error": "",
        })
        print(f"Connected on {iface} (SIM {sim_slot}): IPv4={ip_str} GW={gw_str} DNS={','.join(dns_list)}", flush=True)
    except Exception as e:
        write_status(args.status_file, {"state": "error", "error": str(e)})
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    stop = False

    def _sig(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    while not stop:
        time.sleep(0.5)

    revert_cellular_dns(iface)
    subprocess.run(["ip", "route", "del", "default", "dev", iface, "metric", "100"], stderr=subprocess.DEVNULL)
    subprocess.run(["ip", "link", "del", iface], stderr=subprocess.DEVNULL)
    try:
        qmi.qmi_call(wds_sock, wds_port, 6, qmi.QMI_WDS_STOP_NETWORK,
                     qmi.tlv(0x01, struct.pack("<I", pkt_handle)))
    except Exception:
        pass
    if dpm_sock:
        dpm_sock.close()
    write_status(args.status_file, {"state": "disconnected", "ipv4": "", "gw": "", "dns": [], "error": ""})
    print("Disconnected cleanly.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
