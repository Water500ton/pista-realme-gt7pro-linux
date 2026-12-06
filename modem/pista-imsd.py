#!/usr/bin/env python3
"""81voltd-compatible QMI IMSDCM (service 770) & Dual-SIM VoLTE/VoNR IMS daemon
for Realme GT7 Pro (pista / SM8750 MPSS + IPA v5.5).

Responsibilities:
1. Registers as the AP-side QMI IMSDCM server (QRTR service 770, version 1) so
   SM8750 MPSS can request dedicated IMS PDN activation/deactivation (`ims` APN).
2. Handles PDP activate (`0x0020`) and deactivate (`0x0021`) using independent
   QMAPv5 mux interfaces (`rmnet_ims0` mux_id=2 for SIM 1, `rmnet_ims1` mux_id=3
   for SIM 2) without ever disturbing wlan0/iSCSI or user data routes.
3. Enables VoLTE & VoNR via QMI_IMSS (service 34) and tracks live per-SIM IMS
   registration & voice capability via QMI_IMSA (service 33), publishing JSON
   status to `/run/pista-imsd.status`.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time
from typing import Any

# Allow importing sibling pista_qmi when installed in /usr/local/lib/pista or same dir
for _d in (os.path.dirname(os.path.abspath(__file__)), "/usr/local/lib/pista", "/usr/local/bin"):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import pista_qmi as qmi  # noqa: E402

DEFAULT_STATUS_PATH = "/run/pista-imsd.status"
IMS_MUX_BASE = 2  # mux_id 1 = user data; mux_id 2 = SIM1 IMS; mux_id 3 = SIM2 IMS


def write_json_atomic(path: str, data: dict[str, Any]) -> None:
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def parse_imsdcm_activate_req(tlvs: dict[int, bytes]) -> dict[str, Any]:
    """Parse QMI IMSDCM 0x0020 (PDP Activate Request) TLVs (libqmi 1.37 / 81voltd wire format).

    TLV 0x01 (Connection Parameters):
      u8 apn_len + ascii apn + u32 apn_type + u32 rat_type + u32 ip_family + u32 wds_profile_number
      (Also falls back gracefully if TLV 0x01 contains a bare NUL-terminated ASCII APN string.)
    TLV 0x10: u32 pdp_request_sequence_number
    TLV 0x11: u32 pdp_subscription_id (0=SIM1, 1=SIM2)
    TLV 0x12: u32 pdp_slot_id (1=SIM1, 2=SIM2)
    TLV 0x13: u32 instance_id (1=Global, 2=ID1, 3=ID2)
    """
    req: dict[str, Any] = {
        "apn": "ims",
        "apn_type": 0,      # 0 = IMS, 1 = Internet, 2 = Emergency
        "rat_type": 1,      # 0 = eHRPD, 1 = LTE, 2 = EPC, 3 = WLAN
        "ip_family": 6,     # 4 = IPv4, 6 = IPv6, 10 = IPv4v6
        "profile_id": 0,
        "seq_num": 0,
        "sub_idx": 0,
        "slot_id": 1,
        "instance_id": 1,   # QMI_IMSDCM_INSTANCE_GLOBAL
    }
    if 0x01 in tlvs and tlvs[0x01]:
        raw = tlvs[0x01]
        apn_len = raw[0]
        if apn_len > 0 and 1 + apn_len + 16 <= len(raw):
            apn_s = raw[1 : 1 + apn_len].decode("ascii", errors="ignore").strip("\x00 ")
            if apn_s:
                req["apn"] = apn_s
            apn_type, rat_type, ip_fam, prof = struct.unpack_from("<IIII", raw, 1 + apn_len)
            req["apn_type"] = apn_type
            req["rat_type"] = rat_type
            req["ip_family"] = 4 if ip_fam == 0 else (6 if ip_fam == 1 else 10)
            req["profile_id"] = prof
        else:
            s = raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
            if s:
                req["apn"] = s
    if 0x10 in tlvs and len(tlvs[0x10]) >= 4:
        req["seq_num"] = struct.unpack_from("<I", tlvs[0x10], 0)[0]
    if 0x11 in tlvs and len(tlvs[0x11]) >= 4:
        req["sub_idx"] = struct.unpack_from("<I", tlvs[0x11], 0)[0]
    if 0x12 in tlvs and len(tlvs[0x12]) >= 4:
        slot = struct.unpack_from("<I", tlvs[0x12], 0)[0]
        req["slot_id"] = slot
        if 0x11 not in tlvs and slot in (1, 2):
            req["sub_idx"] = slot - 1
    if 0x13 in tlvs and len(tlvs[0x13]) >= 4:
        req["instance_id"] = struct.unpack_from("<I", tlvs[0x13], 0)[0]
        if 0x11 not in tlvs and 0x12 not in tlvs and req["instance_id"] in (2, 3):
            req["sub_idx"] = req["instance_id"] - 2
    return req


def build_imsdcm_activate_ind(pdp_id: int, ipv4: str = "", ipv6: str = "",
                              err_code: int = 0, seq_num: int = 0,
                              instance_id: int = 1) -> bytes:
    """Build QMI IMSDCM 0x0020 PDP Activate Indication TLVs (verified against libqmi 1.37).

    TLV 0x01: u8 pdp_id
    TLV 0x02: QMI Result (u16 result, u16 error)
    TLV 0x10: u32 pdp_request_sequence_number
    TLV 0x11: Address Info (u32 ip_family [0=V4, 1=V6] + u8 addr_len + ascii ip)
    TLV 0x12: u32 instance_id (1=Global, 2=ID1, 3=ID2)
    """
    qmi_res = 0 if err_code == 0 else 1
    payload = qmi.tlv(0x01, struct.pack("<B", pdp_id & 0xFF))
    payload += qmi.qmi_result_tlv(qmi_res, err_code)
    payload += qmi.tlv(0x10, struct.pack("<I", seq_num))
    # Prefer IPv6 if present (standard for VoLTE/VoNR IMS), else IPv4
    if ipv6:
        b = ipv6.encode("ascii")
        payload += qmi.tlv(0x11, struct.pack("<IB", 1, len(b)) + b)
    elif ipv4:
        b = ipv4.encode("ascii")
        payload += qmi.tlv(0x11, struct.pack("<IB", 0, len(b)) + b)
    payload += qmi.tlv(0x12, struct.pack("<I", instance_id))
    return payload


class ImsPdnSession:
    """Manages one dedicated IMS PDN bearer (`rmnet_ims0` or `rmnet_ims1`)."""

    def __init__(self, pdp_id: int, sub_idx: int, apn: str, ip_family: int) -> None:
        self.pdp_id = pdp_id
        self.sub_idx = sub_idx
        self.apn = apn
        self.ip_family = ip_family
        self.mux_id = IMS_MUX_BASE + sub_idx
        self.iface = f"rmnet_ims{sub_idx}"
        self.wds_sock: socket.socket | None = None
        self.wds_port: int = 0
        self.pkt_handle: int = 0
        self.ipv4: str = ""
        self.ipv6: str = ""

    def start(self) -> tuple[str, str]:
        self.wds_port = qmi.lookup_qrtr_port(qmi.QMI_SVC_WDS)
        self.wds_sock = socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0)
        self.wds_sock.settimeout(12.0)

        subprocess.run(["modprobe", "-q", "rmnet"], check=False)
        subprocess.run(["ip", "link", "set", "rmnet_ipa0", "up"], check=False)

        # Bind subscription (SIM1=0, SIM2=1)
        qmi.qmi_bind_subscription(self.wds_sock, self.wds_port, 1,
                                  qmi.QMI_WDS_BIND_SUBSCRIPTION, self.sub_idx)

        # Bind embedded IPA mux_id
        res, err, _ = qmi.qmi_call(
            self.wds_sock, self.wds_port, 2, qmi.QMI_WDS_BIND_MUX_DATA_PORT,
            qmi.tlv(0x10, struct.pack("<II", qmi.EP_EMBEDDED, qmi.IPA_EP_IFACE))
            + qmi.tlv(0x11, struct.pack("<B", self.mux_id)),
        )
        if res != 0:
            raise RuntimeError(f"IMS WDS Bind Mux failed: err={err}")

        # Try preferred IP family (IPv6 first for VoLTE/VoNR IMS, then IPv4 fallback)
        families = [6, 4] if self.ip_family in (6, 10) else [4, 6]
        tx = 3
        connected_fam = 0
        last_err = 0
        for fam in families:
            qmi.qmi_call(self.wds_sock, self.wds_port, tx, qmi.QMI_WDS_SET_CLIENT_IP_FAMILY,
                         qmi.tlv(0x01, struct.pack("<B", fam)))
            tx += 1
            start_tlvs = (
                qmi.tlv(0x14, self.apn.encode("ascii"))
                + qmi.tlv(0x19, struct.pack("<B", fam))
            )
            res, err, tlvs = qmi.qmi_call(self.wds_sock, self.wds_port, tx,
                                          qmi.QMI_WDS_START_NETWORK, start_tlvs)
            tx += 1
            if res == 0 and 0x01 in tlvs:
                self.pkt_handle = struct.unpack("<I", tlvs[0x01])[0]
                connected_fam = fam
                break
            last_err = err

        if not self.pkt_handle:
            raise RuntimeError(f"IMS WDS Start Network ({self.apn}) failed: err={last_err}")

        res, err, tlvs = qmi.qmi_call(
            self.wds_sock, self.wds_port, tx, qmi.QMI_WDS_GET_CURRENT_SETTINGS,
            qmi.tlv(0x10, struct.pack("<I", 0x00003FD0)),
        )
        if res == 0:
            if 0x1E in tlvs and len(tlvs[0x1E]) >= 4:
                self.ipv4 = socket.inet_ntoa(struct.pack(">I", struct.unpack("<I", tlvs[0x1E])[0]))
            if 0x25 in tlvs and len(tlvs[0x25]) >= 17:
                self.ipv6, prefix = qmi.decode_ipv6_from_wds(tlvs[0x25])
            else:
                prefix = 64

            # Create dedicated QMAPv5 IMS rmnet netdev (never modifies default route!)
            subprocess.run(["ip", "link", "del", self.iface], stderr=subprocess.DEVNULL)
            subprocess.run(
                [
                    "ip", "link", "add", "link", "rmnet_ipa0", "name", self.iface,
                    "type", "rmnet", "mux_id", str(self.mux_id),
                    "ingress-deaggregation", "on",
                    "ingress-mapv5-checksum", "on",
                    "egress-mapv5-checksum", "on",
                ],
                check=True,
            )
            subprocess.run(["ip", "link", "set", self.iface, "up"], check=True)
            if self.ipv4:
                subprocess.run(["ip", "addr", "replace", f"{self.ipv4}/32", "dev", self.iface],
                               check=False)
            if self.ipv6:
                subprocess.run(["ip", "-6", "addr", "replace", f"{self.ipv6}/{prefix or 64}",
                                "dev", self.iface], check=False)
        else:
            print(f"[pista-imsd] WARN: WDS Get Current Settings err={err} (fam={connected_fam})",
                  flush=True)

        return self.ipv4, self.ipv6

    def stop(self) -> None:
        subprocess.run(["ip", "link", "del", self.iface], stderr=subprocess.DEVNULL)
        if self.wds_sock and self.pkt_handle:
            try:
                qmi.qmi_call(self.wds_sock, self.wds_port, 99, qmi.QMI_WDS_STOP_NETWORK,
                             qmi.tlv(0x01, struct.pack("<I", self.pkt_handle)))
            except Exception:
                pass
        if self.wds_sock:
            try:
                self.wds_sock.close()
            except OSError:
                pass
            self.wds_sock = None
        self.pkt_handle = 0


def enable_volte_imss(sub_idx: int) -> bool:
    """Enable VoLTE/VoNR service flags via QMI_IMSS (service 18 / 0x12) on `sub_idx`."""
    try:
        port = qmi.lookup_qrtr_port(qmi.QMI_SVC_IMSS)
        with socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0) as s:
            s.settimeout(2.5)
            qmi.qmi_bind_subscription(s, port, 1, qmi.QMI_IMSS_BIND_SUBSCRIPTION, sub_idx)
            # Verified against stock SM8750 libqmiservices.so & libqmi-glib (0x008F):
            # 0x10 = IMS Voice Over LTE Enable (1), 0x15 = Call Mode Preference (1=cellular),
            # 0x18 = IMS Service Enabled (1), 0x19 = UT Service Enable (1), 0x1A = SMS over IMS (1)
            payload = (
                qmi.tlv(0x10, struct.pack("<B", 1))
                + qmi.tlv(0x15, struct.pack("<B", 1))
                + qmi.tlv(0x18, struct.pack("<B", 1))
                + qmi.tlv(0x19, struct.pack("<B", 1))
                + qmi.tlv(0x1A, struct.pack("<B", 1))
            )
            res, _err, _ = qmi.qmi_call(s, port, 2, qmi.QMI_IMSS_SET_SERVICE_ENABLE_CFG, payload)
            return res == 0
    except Exception:
        return False


def poll_imsa_subscription(sub_idx: int) -> dict[str, Any]:
    """Query QMI_IMSA (service 33) registration & VoLTE/VoNR status for one SIM."""
    res_data: dict[str, Any] = {
        "sub_idx": sub_idx,
        "sim_slot": sub_idx + 1,
        "registered": False,
        "reg_status": "unknown",
        "volte": False,
        "vonr": False,
        "sms_ims": False,
        "voice_rat": "",
    }
    try:
        port = qmi.lookup_qrtr_port(qmi.QMI_SVC_IMSA)
        with socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0) as s:
            s.settimeout(2.0)
            qmi.qmi_bind_subscription(s, port, 1, qmi.QMI_IMSA_BIND_SUBSCRIPTION, sub_idx)
            r1, _, tlvs1 = qmi.qmi_call(s, port, 2, qmi.QMI_IMSA_GET_IMS_REG_STATUS)
            if r1 == 0:
                res_data.update(qmi.parse_imsa_reg_status(tlvs1))
            r2, _, tlvs2 = qmi.qmi_call(s, port, 3, qmi.QMI_IMSA_GET_IMS_SERVICES_STATUS)
            if r2 == 0:
                res_data.update(qmi.parse_imsa_services_status(tlvs2))
    except Exception as e:
        res_data["error"] = str(e)
    return res_data


class PistaImsDaemon:
    def __init__(self, status_path: str = DEFAULT_STATUS_PATH, enable_imss: bool = True) -> None:
        self.status_path = status_path
        self.enable_imss = enable_imss
        self.stop_flag = False
        self.srv_sock: socket.socket | None = None
        self.sessions: dict[int, ImsPdnSession] = {}
        self.next_pdp_id = 1
        self.tx_counter = 1
        self.imss_configured: set[int] = set()

    def _register_imsdcm_server(self) -> socket.socket:
        sock = socket.socket(qmi.AF_QIPCRTR, socket.SOCK_DGRAM, 0)
        sock.bind((0, 0))
        node, port = sock.getsockname()
        ctrl = qmi.build_qrtr_server_ctrl(
            qmi.QRTR_TYPE_NEW_SERVER, qmi.QMI_SVC_IMSDCM, version=1, instance=0,
            node=node, port=port,
        )
        sock.sendto(ctrl, (node, qmi.QRTR_PORT_CTRL))
        print(f"[pista-imsd] Registered QMI IMSDCM service {qmi.QMI_SVC_IMSDCM} v1 on QRTR ({node}:{port})",
              flush=True)
        return sock

    def _handle_imsdcm_packet(self, pkt: bytes, addr: tuple[int, int]) -> None:
        assert self.srv_sock is not None
        try:
            flags, tx_id, msg_id, tlvs = qmi.unpack_qmi(pkt)
        except ValueError:
            return
        if flags != qmi.QMI_FLAG_REQUEST:
            return

        if msg_id == qmi.QMI_IMSDCM_PDP_ACTIVATE:
            req = parse_imsdcm_activate_req(tlvs)
            pdp_id = self.next_pdp_id
            self.next_pdp_id = (self.next_pdp_id % 15) + 1
            print(f"[pista-imsd] IMSDCM PDP_ACTIVATE req: apn={req['apn']} fam={req['ip_family']} "
                  f"sub={req['sub_idx']} -> pdp_id={pdp_id}", flush=True)
            sess = ImsPdnSession(pdp_id, req["sub_idx"], req["apn"], req["ip_family"])
            try:
                ipv4, ipv6 = sess.start()
                self.sessions[pdp_id] = sess
                resp_tlvs = qmi.qmi_result_tlv(0, 0) + qmi.tlv(0x10, struct.pack("<B", pdp_id))
                self.srv_sock.sendto(qmi.pack_qmi(qmi.QMI_FLAG_RESPONSE, tx_id, msg_id, resp_tlvs), addr)
                ind_tlvs = build_imsdcm_activate_ind(
                    pdp_id, ipv4=ipv4, ipv6=ipv6, err_code=0,
                    seq_num=req["seq_num"], instance_id=req["instance_id"],
                )
                self.srv_sock.sendto(
                    qmi.pack_qmi(qmi.QMI_FLAG_INDICATION, self.tx_counter, msg_id, ind_tlvs), addr
                )
                self.tx_counter += 1
                print(f"[pista-imsd] IMS PDN up on {sess.iface}: IPv4={ipv4 or '-'} IPv6={ipv6 or '-'}",
                      flush=True)
            except Exception as e:
                print(f"[pista-imsd] IMS PDN activate failed: {e}", file=sys.stderr, flush=True)
                sess.stop()
                resp_tlvs = qmi.qmi_result_tlv(1, 0x0003)  # QMI_ERR_INTERNAL
                self.srv_sock.sendto(qmi.pack_qmi(qmi.QMI_FLAG_RESPONSE, tx_id, msg_id, resp_tlvs), addr)
        elif msg_id == qmi.QMI_IMSDCM_PDP_DEACTIVATE:
            pdp_id = tlvs[0x01][0] if (0x01 in tlvs and tlvs[0x01]) else 0
            sess = self.sessions.pop(pdp_id, None)
            if sess:
                print(f"[pista-imsd] IMSDCM PDP_DEACTIVATE pdp_id={pdp_id} ({sess.iface})", flush=True)
                sess.stop()
            self.srv_sock.sendto(
                qmi.pack_qmi(qmi.QMI_FLAG_RESPONSE, tx_id, msg_id, qmi.qmi_result_tlv(0, 0)), addr
            )
        else:
            # Acknowledge auxiliary IMSDCM config/link/RAT messages cleanly
            self.srv_sock.sendto(
                qmi.pack_qmi(qmi.QMI_FLAG_RESPONSE, tx_id, msg_id, qmi.qmi_result_tlv(0, 0)), addr
            )

    def _poll_and_publish(self) -> None:
        mpss_running = False
        try:
            mpss_running = open("/sys/class/remoteproc/remoteproc0/state").read().strip() == "running"
        except OSError:
            pass

        subs: dict[str, Any] = {}
        if mpss_running:
            for sub_idx in (0, 1):
                if self.enable_imss and sub_idx not in self.imss_configured:
                    if enable_volte_imss(sub_idx):
                        self.imss_configured.add(sub_idx)
                subs[f"sim{sub_idx + 1}"] = poll_imsa_subscription(sub_idx)
        else:
            self.imss_configured.clear()

        status = {
            "daemon_active": True,
            "imsdcm_service": qmi.QMI_SVC_IMSDCM,
            "mpss_running": mpss_running,
            "active_pdns": [
                {
                    "pdp_id": s.pdp_id,
                    "sim_slot": s.sub_idx + 1,
                    "iface": s.iface,
                    "apn": s.apn,
                    "ipv4": s.ipv4,
                    "ipv6": s.ipv6,
                }
                for s in self.sessions.values()
            ],
            "subscriptions": subs,
            "updated_at": int(time.time()),
        }
        write_json_atomic(self.status_path, status)

    def run(self) -> int:
        def _sig(_s, _f):
            self.stop_flag = True

        signal.signal(signal.SIGINT, _sig)
        signal.signal(signal.SIGTERM, _sig)

        self.srv_sock = self._register_imsdcm_server()
        last_poll = 0.0
        try:
            while not self.stop_flag:
                rlist, _, _ = select.select([self.srv_sock], [], [], 1.0)
                if rlist:
                    try:
                        pkt, addr = self.srv_sock.recvfrom(4096)
                        self._handle_imsdcm_packet(pkt, addr)
                    except OSError:
                        pass
                now = time.monotonic()
                if now - last_poll >= 5.0:
                    self._poll_and_publish()
                    last_poll = now
        finally:
            for sess in list(self.sessions.values()):
                sess.stop()
            self.sessions.clear()
            if self.srv_sock:
                self.srv_sock.close()
            write_json_atomic(self.status_path, {"daemon_active": False, "subscriptions": {}})
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Realme GT7 Pro SM8750 QMI IMSDCM & Dual-SIM VoLTE/VoNR daemon")
    ap.add_argument("--status-file", default=DEFAULT_STATUS_PATH)
    ap.add_argument("--status", action="store_true", help="Print live IMS/VoLTE JSON status and exit")
    ap.add_argument("--no-enable-imss", action="store_true", help="Do not push VoLTE enable via QMI_IMSS")
    args = ap.parse_args()

    if args.status:
        if os.path.exists(args.status_file):
            print(open(args.status_file, encoding="utf-8").read())
        else:
            print(json.dumps({
                "daemon_active": False,
                "subscriptions": {
                    "sim1": poll_imsa_subscription(0),
                    "sim2": poll_imsa_subscription(1),
                },
            }, ensure_ascii=False))
        return 0

    if os.geteuid() != 0:
        print("pista-imsd must run as root", file=sys.stderr)
        return 1

    return PistaImsDaemon(
        status_path=args.status_file,
        enable_imss=not args.no_enable_imss,
    ).run()


if __name__ == "__main__":
    sys.exit(main())
