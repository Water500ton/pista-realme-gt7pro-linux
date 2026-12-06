#!/usr/bin/env python3
"""Cellular Voice Call Controller & ADSP AudioReach VCPM Audio Router
for Realme GT7 Pro (pista / SM8750).

Capabilities:
- Unified call state monitor supporting BOTH ModemManager (`mmcli` / D-Bus,
  keeping gnome-calls / plasma-dialer in sync) AND direct QMI_VOICE (service 9)
  on Dual-SIM subscriptions (SIM 1 & SIM 2).
- Automatic ADSP AudioReach VCPM voice call graph activation:
  * Selects exact VSID kcontrol (`Voice1`, `Voice2`, `VoLTE1`, `VoLTE2`)
  * Switches ALSA UCM2 to `Voice Call` (Earpiece or Speakerphone + Mic)
  * Holds hostless ALSA PCMs (`hw:0,3` Voice RX + `hw:0,4` Voice TX) open for
    the lifetime of active/ringing calls via libasound.so.2
  * Restores `HiFi` profile cleanly on hangup so PipeWire audio resumes
- Local JSON-over-UNIX-socket RPC (`/run/pista-voiced.sock`) + CLI client flags
  (`--dial`, `--answer`, `--hangup`, `--dtmf`, `--route`, `--mute`, `--volume`,
  `--status`).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import select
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

DEFAULT_SOCK_PATH = "/run/pista-voiced.sock"
DEFAULT_STATUS_PATH = "/run/pista-voiced.status"
ALSA_CARD = "0"
UCM_CARD_NAME = "Realme-pista"
VOICE_RX_PCM = "hw:0,3"  # MultiMedia4 Playback (AudioReach VCPM Voice RX)
VOICE_TX_PCM = "hw:0,4"  # MultiMedia5 Capture  (AudioReach VCPM Voice TX)

# ALSA constants
SND_PCM_STREAM_PLAYBACK = 0
SND_PCM_STREAM_CAPTURE = 1
SND_PCM_NONBLOCK = 1
SND_PCM_FORMAT_S16_LE = 2
SND_PCM_ACCESS_RW_INTERLEAVED = 3


def write_json_atomic(path: str, data: dict[str, Any]) -> None:
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def run_cmd(cmd: list[str], timeout: float = 3.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return -1, "", str(e)


def select_vsid_name(sim_slot: int, is_ims: bool) -> str:
    """Map (sim_slot 1|2, is_ims bool) -> AudioReach `Voice Call VSID` enum label."""
    if sim_slot == 2:
        return "VoLTE2" if is_ims else "Voice2"
    return "VoLTE1" if is_ims else "Voice1"


class AudioReachVoiceRouter:
    """Controls ADSP AudioReach VCPM Voice RX/TX hostless PCMs, UCM2, and TFA9873 routing."""

    def __init__(self, card: str = ALSA_CARD) -> None:
        self.card = card
        self.active = False
        self.route = "earpiece"  # "earpiece" | "speaker"
        self.muted = False
        self.volume = 80         # 0..100
        self.vsid_name = "VoLTE1"
        self._alsa: ctypes.CDLL | None = None
        self._rx_handle = ctypes.c_void_p()
        self._tx_handle = ctypes.c_void_p()

    def _load_alsa(self) -> ctypes.CDLL | None:
        if self._alsa is not None:
            return self._alsa
        for libname in ("libasound.so.2", "libasound.so"):
            try:
                lib = ctypes.CDLL(libname)
                lib.snd_pcm_open.argtypes = [
                    ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p, ctypes.c_int, ctypes.c_int
                ]
                lib.snd_pcm_open.restype = ctypes.c_int
                lib.snd_pcm_set_params.argtypes = [
                    ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                    ctypes.c_uint, ctypes.c_uint, ctypes.c_int, ctypes.c_uint,
                ]
                lib.snd_pcm_set_params.restype = ctypes.c_int
                lib.snd_pcm_prepare.argtypes = [ctypes.c_void_p]
                lib.snd_pcm_prepare.restype = ctypes.c_int
                lib.snd_pcm_start.argtypes = [ctypes.c_void_p]
                lib.snd_pcm_start.restype = ctypes.c_int
                lib.snd_pcm_close.argtypes = [ctypes.c_void_p]
                lib.snd_pcm_close.restype = ctypes.c_int
                self._alsa = lib
                return lib
            except OSError:
                continue
        return None

    def _amixer_cset(self, ctl: str, val: str) -> None:
        if shutil.which("amixer"):
            subprocess.run(
                ["amixer", "-q", "-c", self.card, "cset", f"name={ctl}", val],
                stderr=subprocess.DEVNULL, check=False,
            )

    def _apply_route_controls(self) -> None:
        if self.route == "speaker":
            self._amixer_cset("Left Amp Switch", "1")
            self._amixer_cset("Right Amp Switch", "1")
            self._amixer_cset("Left Amp Gain", "8")
            self._amixer_cset("Right Amp Gain", "8")
        else:
            # Earpiece mode: Top Left TFA9873 only at ear-safe gain
            self._amixer_cset("Right Amp Switch", "0")
            self._amixer_cset("Left Amp Switch", "1")
            self._amixer_cset("Left Amp Gain", "4")

        # DSP call RX volume (0..8192) and TX mic mute/gain
        rx_vol = int(max(0, min(100, self.volume)) * 8192 / 100)
        tx_vol = 0 if self.muted else 8192
        self._amixer_cset("stream3.vol_ctrl3 MultiMedia4 Playback Volu", str(rx_vol))
        self._amixer_cset("stream4.vol_ctrl4 MultiMedia5 Playback Volu", str(tx_vol))

    def _open_hostless_pcm(self, dev_name: str, stream: int) -> ctypes.c_void_p:
        lib = self._load_alsa()
        if not lib:
            return ctypes.c_void_p()
        handle = ctypes.c_void_p()
        rc = lib.snd_pcm_open(ctypes.byref(handle), dev_name.encode("ascii"), stream, SND_PCM_NONBLOCK)
        if rc < 0:
            print(f"[pista-voiced] WARN: snd_pcm_open({dev_name}) rc={rc}", flush=True)
            return ctypes.c_void_p()
        rc = lib.snd_pcm_set_params(
            handle, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED,
            2, 48000, 0, 40000,
        )
        if rc < 0:
            print(f"[pista-voiced] WARN: snd_pcm_set_params({dev_name}) rc={rc}", flush=True)
            lib.snd_pcm_close(handle)
            return ctypes.c_void_p()
        lib.snd_pcm_prepare(handle)
        lib.snd_pcm_start(handle)
        return handle

    def _close_hostless_pcms(self) -> None:
        lib = self._alsa
        if not lib:
            return
        for h in (self._rx_handle, self._tx_handle):
            if h.value:
                try:
                    lib.snd_pcm_close(h)
                except Exception:
                    pass
        self._rx_handle = ctypes.c_void_p()
        self._tx_handle = ctypes.c_void_p()

    def start(self, sim_slot: int = 1, is_ims: bool = True) -> None:
        vsid_name = select_vsid_name(sim_slot, is_ims)
        if self.active and self.vsid_name == vsid_name:
            return

        self.vsid_name = vsid_name
        print(f"[pista-voiced] Activating AudioReach VCPM voice audio: VSID={vsid_name}, route={self.route}",
              flush=True)

        # 1. Set VCPM VSID kcontrol before preparing graphs
        self._amixer_cset("Voice Call VSID", vsid_name)

        # 2. Switch UCM2 verb to Voice Call (or direct mixer setup fallback)
        ucm_dev = "Speaker" if self.route == "speaker" else "Earpiece"
        if shutil.which("alsaucm"):
            rc, _, _ = run_cmd([
                "alsaucm", "-c", UCM_CARD_NAME,
                "set", "_verb", "Voice Call",
                "set", "_enadev", ucm_dev,
                "set", "_enadev", "Mic",
            ], timeout=3.0)
            if rc != 0:
                self._enable_voice_mixers_direct()
        else:
            self._enable_voice_mixers_direct()

        self._apply_route_controls()

        # 3. Open and start hostless Voice RX (MultiMedia4) & Voice TX (MultiMedia5)
        self._close_hostless_pcms()
        self._rx_handle = self._open_hostless_pcm(VOICE_RX_PCM, SND_PCM_STREAM_PLAYBACK)
        self._tx_handle = self._open_hostless_pcm(VOICE_TX_PCM, SND_PCM_STREAM_CAPTURE)
        self.active = True

    def _enable_voice_mixers_direct(self) -> None:
        self._amixer_cset("SECONDARY_MI2S_RX Audio Mixer MultiMedia1", "0")
        self._amixer_cset("SECONDARY_MI2S_RX Audio Mixer MultiMedia2", "0")
        self._amixer_cset("MultiMedia3 Mixer TX_CODEC_DMA_TX_3", "0")
        self._amixer_cset("SECONDARY_MI2S_RX Audio Mixer MultiMedia4", "1")
        self._amixer_cset("MultiMedia5 Mixer TX_CODEC_DMA_TX_3", "1")
        self._amixer_cset("TX_AIF1_CAP Mixer DEC0", "1")
        self._amixer_cset("TX_AIF1_CAP Mixer DEC1", "1")
        self._amixer_cset("TX DEC0 MUX", "SWR_MIC")
        self._amixer_cset("TX DEC1 MUX", "SWR_MIC")
        self._amixer_cset("TX SMIC MUX0", "SWR_MIC0")
        self._amixer_cset("TX SMIC MUX1", "SWR_MIC3")
        self._amixer_cset("ADC1 MUX", "CH1_AMIC1")
        self._amixer_cset("ADC4 MUX", "CH4_AMIC5")
        self._amixer_cset("ADC1 Switch", "1")
        self._amixer_cset("ADC4 Switch", "1")
        self._amixer_cset("ADC1_MIXER Switch", "1")
        self._amixer_cset("ADC4_MIXER Switch", "1")

    def stop(self) -> None:
        if not self.active:
            return
        print("[pista-voiced] Deactivating AudioReach voice audio and restoring HiFi", flush=True)
        self._close_hostless_pcms()
        if shutil.which("alsaucm"):
            run_cmd([
                "alsaucm", "-c", UCM_CARD_NAME,
                "set", "_verb", "HiFi",
                "set", "_enadev", "Speaker",
                "set", "_enadev", "Mic",
            ], timeout=3.0)
        self._amixer_cset("SECONDARY_MI2S_RX Audio Mixer MultiMedia4", "0")
        self._amixer_cset("MultiMedia5 Mixer TX_CODEC_DMA_TX_3", "0")
        self._amixer_cset("SECONDARY_MI2S_RX Audio Mixer MultiMedia1", "1")
        self._amixer_cset("MultiMedia3 Mixer TX_CODEC_DMA_TX_3", "1")
        self._amixer_cset("Left Amp Switch", "1")
        self._amixer_cset("Right Amp Switch", "1")
        self._amixer_cset("Left Amp Gain", "6")
        self._amixer_cset("Right Amp Gain", "6")
        self.active = False

    def set_route(self, route: str) -> None:
        self.route = "speaker" if route == "speaker" else "earpiece"
        if self.active:
            self._apply_route_controls()

    def set_mute(self, muted: bool) -> None:
        self.muted = bool(muted)
        if self.active:
            self._apply_route_controls()

    def set_volume(self, vol: int) -> None:
        self.volume = max(0, min(100, int(vol)))
        if self.active:
            self._apply_route_controls()


class ModemVoiceBackend:
    """Executes voice call operations via ModemManager (primary) or direct QMI_VOICE (fallback)."""

    def __init__(self) -> None:
        self._tx = 1

    def _next_tx(self) -> int:
        tx = self._tx
        self._tx = (self._tx % 65000) + 1
        return tx

    def has_modemmanager(self) -> bool:
        if not shutil.which("mmcli"):
            return False
        rc, out, _ = run_cmd(["mmcli", "-L"], timeout=1.5)
        return rc == 0 and "/org/freedesktop/ModemManager1/Modem/" in out

    def _qmi_voice_sock(self, sim_slot: int) -> tuple[socket.socket, int]:
        port = qmi.lookup_qrtr_port(qmi.QMI_SVC_VOICE)
        s = socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0)
        s.settimeout(4.0)
        qmi.qmi_bind_subscription(s, port, self._next_tx(),
                                  qmi.QMI_VOICE_BIND_SUBSCRIPTION, max(0, sim_slot - 1))
        return s, port

    def list_calls(self) -> tuple[str, list[dict[str, Any]]]:
        """Return (backend_name, list_of_calls) across ModemManager or QMI_VOICE."""
        if self.has_modemmanager():
            calls = self._mm_list_calls()
            return "ModemManager", calls
        return "QMI", self._qmi_list_calls()

    def _mm_list_calls(self) -> list[dict[str, Any]]:
        rc, out, _ = run_cmd(["mmcli", "-m", "any", "--voice-list-calls", "-J"], timeout=2.0)
        if rc != 0 or not out.strip():
            return []
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return []
        paths = data.get("modem", {}).get("voice", {}).get("call", []) or []
        calls: list[dict[str, Any]] = []
        for path in paths:
            rc2, out2, _ = run_cmd(["mmcli", "-o", path, "-J"], timeout=2.0)
            if rc2 != 0 or not out2.strip():
                continue
            try:
                cd = json.loads(out2).get("call", {})
                props = cd.get("properties", {})
                cid = int(path.rsplit("/", 1)[-1]) if "/" in path else 1
                calls.append({
                    "call_id": cid,
                    "mm_path": path,
                    "sim_slot": 1,
                    "number": props.get("number", ""),
                    "state": props.get("state", "unknown"),
                    "direction": props.get("direction", "outgoing"),
                    "is_ims": True,
                })
            except Exception:
                continue
        return calls

    def _qmi_list_calls(self) -> list[dict[str, Any]]:
        all_calls: list[dict[str, Any]] = []
        for sim_slot in (1, 2):
            try:
                s, port = self._qmi_voice_sock(sim_slot)
                with s:
                    res, _err, tlvs = qmi.qmi_call(s, port, self._next_tx(),
                                                   qmi.QMI_VOICE_GET_ALL_CALL_INFO)
                    if res == 0:
                        for c in qmi.parse_voice_all_call_info(tlvs):
                            c["sim_slot"] = sim_slot
                            all_calls.append(c)
            except Exception:
                continue
        return all_calls

    def dial(self, number: str, sim_slot: int = 1) -> dict[str, Any]:
        num = re.sub(r"[^0-9+*#]", "", number)
        if not num:
            raise ValueError("Invalid phone number")
        if self.has_modemmanager() and sim_slot == 1:
            rc, out, err = run_cmd(
                ["mmcli", "-m", "any", f"--voice-create-call=number={num}"], timeout=5.0
            )
            if rc == 0:
                m = re.search(r"(/org/freedesktop/ModemManager1/Call/\d+)", out)
                if m:
                    cpath = m.group(1)
                    rc2, _, err2 = run_cmd(["mmcli", "-o", cpath, "--start"], timeout=5.0)
                    if rc2 == 0:
                        return {"ok": True, "backend": "ModemManager", "call_path": cpath, "number": num}
                    raise RuntimeError(err2.strip() or "mmcli call start failed")
        # Direct QMI_VOICE_DIAL_CALL (0x0020): TLV 0x01 = calling_number, TLV 0x10 = call_type (0=voice)
        s, port = self._qmi_voice_sock(sim_slot)
        with s:
            payload = qmi.tlv(0x01, num.encode("ascii")) + qmi.tlv(0x10, struct.pack("<B", 0x00))
            res, err, tlvs = qmi.qmi_call(s, port, self._next_tx(), qmi.QMI_VOICE_DIAL_CALL, payload)
            if res != 0:
                raise RuntimeError(f"QMI Voice Dial failed: err={err}")
            call_id = tlvs[0x10][0] if (0x10 in tlvs and tlvs[0x10]) else 1
            return {"ok": True, "backend": "QMI", "call_id": call_id, "sim_slot": sim_slot, "number": num}

    def answer(self, call_id: int = 0, sim_slot: int = 1) -> dict[str, Any]:
        if self.has_modemmanager():
            for c in self._mm_list_calls():
                if c.get("state") in ("ringing-in", "incoming", "waiting"):
                    rc, _, err = run_cmd(["mmcli", "-o", c["mm_path"], "--accept"], timeout=4.0)
                    if rc == 0:
                        return {"ok": True, "backend": "ModemManager", "call_id": c["call_id"]}
                    raise RuntimeError(err.strip() or "mmcli accept failed")
        cid = call_id or 1
        s, port = self._qmi_voice_sock(sim_slot)
        with s:
            res, err, _ = qmi.qmi_call(s, port, self._next_tx(), qmi.QMI_VOICE_ANSWER_CALL,
                                       qmi.tlv(0x01, struct.pack("<B", cid)))
            if res != 0:
                raise RuntimeError(f"QMI Voice Answer failed: err={err}")
            return {"ok": True, "backend": "QMI", "call_id": cid}

    def hangup(self, call_id: int = 0, sim_slot: int = 1) -> dict[str, Any]:
        if self.has_modemmanager():
            calls = self._mm_list_calls()
            if calls:
                for c in calls:
                    if not call_id or c["call_id"] == call_id:
                        run_cmd(["mmcli", "-o", c["mm_path"], "--hangup"], timeout=4.0)
                return {"ok": True, "backend": "ModemManager"}
        targets = [call_id] if call_id else [c["call_id"] for c in self._qmi_list_calls()] or [1]
        s, port = self._qmi_voice_sock(sim_slot)
        with s:
            for cid in targets:
                qmi.qmi_call(s, port, self._next_tx(), qmi.QMI_VOICE_END_CALL,
                             qmi.tlv(0x01, struct.pack("<B", cid)))
        return {"ok": True, "backend": "QMI"}

    def send_dtmf(self, digit: str, call_id: int = 0, sim_slot: int = 1) -> dict[str, Any]:
        d = digit.strip()[:1]
        if d not in "0123456789*#ABCD":
            raise ValueError(f"Invalid DTMF digit: {digit!r}")
        if self.has_modemmanager():
            for c in self._mm_list_calls():
                if c.get("state") == "active":
                    rc, _, err = run_cmd(["mmcli", "-o", c["mm_path"], f"--send-dtmf={d}"], timeout=3.0)
                    if rc == 0:
                        return {"ok": True, "backend": "ModemManager", "digit": d}
                    raise RuntimeError(err.strip() or "mmcli send-dtmf failed")
        cid = call_id or 1
        s, port = self._qmi_voice_sock(sim_slot)
        with s:
            payload = qmi.tlv(0x01, struct.pack("<BB", cid, ord(d)))
            res, err, _ = qmi.qmi_call(s, port, self._next_tx(), qmi.QMI_VOICE_START_CONT_DTMF, payload)
            if res != 0:
                raise RuntimeError(f"QMI DTMF failed: err={err}")
            time.sleep(0.15)
            qmi.qmi_call(s, port, self._next_tx(), qmi.QMI_VOICE_STOP_CONT_DTMF,
                         qmi.tlv(0x01, struct.pack("<B", cid)))
            return {"ok": True, "backend": "QMI", "digit": d}


class PistaVoiceDaemon:
    def __init__(self, sock_path: str = DEFAULT_SOCK_PATH,
                 status_path: str = DEFAULT_STATUS_PATH) -> None:
        self.sock_path = sock_path
        self.status_path = status_path
        self.stop_flag = False
        self.router = AudioReachVoiceRouter()
        self.backend = ModemVoiceBackend()
        self.calls: list[dict[str, Any]] = []
        self.backend_name = "QMI"
        self.active_since: float = 0.0

    def _sync_audio_routing(self) -> None:
        audio_states = {"dialing", "ringing-out", "active", "held"}
        live = [c for c in self.calls if c.get("state") in audio_states]
        if live:
            primary = live[0]
            if not self.active_since and primary.get("state") == "active":
                self.active_since = time.monotonic()
            self.router.start(
                sim_slot=int(primary.get("sim_slot", 1)),
                is_ims=bool(primary.get("is_ims", True)),
            )
        else:
            self.active_since = 0.0
            self.router.stop()

    def _publish_status(self) -> dict[str, Any]:
        duration = int(time.monotonic() - self.active_since) if self.active_since else 0
        st = {
            "daemon_active": True,
            "backend": self.backend_name,
            "calls": self.calls,
            "audio_active": self.router.active,
            "audio_route": self.router.route,
            "vsid": self.router.vsid_name,
            "muted": self.router.muted,
            "volume": self.router.volume,
            "duration_sec": duration,
            "updated_at": int(time.time()),
        }
        write_json_atomic(self.status_path, st)
        return st

    def _handle_rpc(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = req.get("cmd", "")
        try:
            if cmd == "status":
                return self._publish_status()
            if cmd == "dial":
                res = self.backend.dial(str(req.get("number", "")), int(req.get("sim_slot", 1)))
                self._poll_calls()
                return res
            if cmd == "answer":
                res = self.backend.answer(int(req.get("call_id", 0)), int(req.get("sim_slot", 1)))
                self._poll_calls()
                return res
            if cmd == "hangup":
                res = self.backend.hangup(int(req.get("call_id", 0)), int(req.get("sim_slot", 1)))
                self._poll_calls()
                return res
            if cmd == "dtmf":
                return self.backend.send_dtmf(
                    str(req.get("digit", "")), int(req.get("call_id", 0)), int(req.get("sim_slot", 1))
                )
            if cmd == "route":
                self.router.set_route(str(req.get("route", "earpiece")))
                return {"ok": True, "audio_route": self.router.route}
            if cmd == "mute":
                self.router.set_mute(bool(req.get("muted", False)))
                return {"ok": True, "muted": self.router.muted}
            if cmd == "volume":
                self.router.set_volume(int(req.get("volume", 80)))
                return {"ok": True, "volume": self.router.volume}
            return {"ok": False, "error": f"unknown command: {cmd}"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _poll_calls(self) -> None:
        mpss_running = False
        try:
            mpss_running = open("/sys/class/remoteproc/remoteproc0/state").read().strip() == "running"
        except OSError:
            pass
        if mpss_running:
            self.backend_name, self.calls = self.backend.list_calls()
        else:
            self.calls = []
        self._sync_audio_routing()
        self._publish_status()

    def run(self) -> int:
        def _sig(_s, _f):
            self.stop_flag = True

        try:
            signal.signal(signal.SIGINT, _sig)
            signal.signal(signal.SIGTERM, _sig)
        except ValueError:
            pass

        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.sock_path)
        os.chmod(self.sock_path, 0o666)
        srv.listen(8)
        print(f"[pista-voiced] Listening on {self.sock_path}", flush=True)

        last_poll = 0.0
        try:
            while not self.stop_flag:
                rlist, _, _ = select.select([srv], [], [], 0.5)
                if rlist:
                    conn, _ = srv.accept()
                    with conn:
                        conn.settimeout(3.0)
                        raw = conn.recv(4096)
                        if raw:
                            try:
                                req = json.loads(raw.decode("utf-8"))
                                resp = self._handle_rpc(req)
                            except Exception as e:
                                resp = {"ok": False, "error": str(e)}
                            conn.sendall(json.dumps(resp, ensure_ascii=False).encode("utf-8"))
                now = time.monotonic()
                if now - last_poll >= 1.5:
                    self._poll_calls()
                    last_poll = now
        finally:
            self.router.stop()
            srv.close()
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            write_json_atomic(self.status_path, {"daemon_active": False, "calls": []})
        return 0


def rpc_call(req: dict[str, Any], sock_path: str = DEFAULT_SOCK_PATH) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(6.0)
        s.connect(sock_path)
        s.sendall(json.dumps(req, ensure_ascii=False).encode("utf-8"))
        data = s.recv(8192)
        return json.loads(data.decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Realme GT7 Pro SM8750 Voice Call & AudioReach Router")
    ap.add_argument("--sock", default=DEFAULT_SOCK_PATH)
    ap.add_argument("--status-file", default=DEFAULT_STATUS_PATH)
    ap.add_argument("--status", action="store_true", help="Print live voice status JSON and exit")
    ap.add_argument("--dial", default="", help="Dial phone number")
    ap.add_argument("--sim-slot", type=int, default=1, choices=(1, 2), help="SIM slot (1 or 2)")
    ap.add_argument("--answer", action="store_true", help="Answer incoming call")
    ap.add_argument("--hangup", action="store_true", help="Hang up active/incoming call")
    ap.add_argument("--dtmf", default="", help="Send DTMF digit (0-9, *, #)")
    ap.add_argument("--route", choices=("earpiece", "speaker"), default="", help="Switch audio route")
    ap.add_argument("--mute", choices=("on", "off"), default="", help="Toggle mic mute")
    ap.add_argument("--volume", type=int, default=-1, help="Set call volume (0..100)")
    args = ap.parse_args()

    # Client RPC mode
    if args.status:
        if os.path.exists(args.sock):
            print(json.dumps(rpc_call({"cmd": "status"}, args.sock), ensure_ascii=False))
        elif os.path.exists(args.status_file):
            print(open(args.status_file, encoding="utf-8").read())
        else:
            print(json.dumps({"daemon_active": False, "calls": []}, ensure_ascii=False))
        return 0

    for flag, payload in (
        (bool(args.dial), {"cmd": "dial", "number": args.dial, "sim_slot": args.sim_slot}),
        (args.answer, {"cmd": "answer", "sim_slot": args.sim_slot}),
        (args.hangup, {"cmd": "hangup", "sim_slot": args.sim_slot}),
        (bool(args.dtmf), {"cmd": "dtmf", "digit": args.dtmf, "sim_slot": args.sim_slot}),
        (bool(args.route), {"cmd": "route", "route": args.route}),
        (bool(args.mute), {"cmd": "mute", "muted": args.mute == "on"}),
        (args.volume >= 0, {"cmd": "volume", "volume": args.volume}),
    ):
        if flag:
            if os.path.exists(args.sock):
                resp = rpc_call(payload, args.sock)
                print(json.dumps(resp, ensure_ascii=False))
                return 0 if resp.get("ok", True) else 1
            print(json.dumps({"ok": False, "error": "pista-voiced daemon not running"}, ensure_ascii=False),
                  file=sys.stderr)
            return 1

    if os.geteuid() != 0:
        print("pista-voiced daemon must run as root", file=sys.stderr)
        return 1

    return PistaVoiceDaemon(sock_path=args.sock, status_path=args.status_file).run()


if __name__ == "__main__":
    sys.exit(main())
