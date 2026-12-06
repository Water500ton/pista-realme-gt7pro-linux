#!/usr/bin/env python3
"""Shared QRTR / QMI Dual-SIM, IMS (VoLTE/VoNR), and Voice protocol helpers
for Realme GT7 Pro (pista / SM8750 MPSS + IPA v5.5).

Pure Python stdlib (zero external Python dependencies).
"""

from __future__ import annotations

import ipaddress
import socket
import struct
import subprocess
from typing import Any

AF_QIPCRTR = 42
QRTR_PORT_CTRL = 0xFFFFFFFE
QRTR_TYPE_NEW_SERVER = 4
QRTR_TYPE_DEL_SERVER = 5

# Standard QMI service IDs (verified against SM8750 libqmiservices.so & libqmi-glib)
QMI_SVC_WDS = 1
QMI_SVC_DMS = 2
QMI_SVC_NAS = 3
QMI_SVC_VOICE = 9
QMI_SVC_UIM = 11
QMI_SVC_IMSS = 18       # 0x12 (QMI_SERVICE_IMS / imss_qmi_idl_service_object_v01)
QMI_SVC_IMSA = 33       # 0x21 (QMI_SERVICE_IMSA / imsa_qmi_idl_service_object_v01)
QMI_SVC_DPM = 47        # 0x2F (QMI_SERVICE_DPM / dpm_qmi_idl_service_object_v01)
QMI_SVC_IMSDCM = 770    # 0x0302 (AP-side QMI server, 81voltd / Qualcomm IMSDCM)

# QMI message flags
QMI_FLAG_REQUEST = 0x00
QMI_FLAG_RESPONSE = 0x02
QMI_FLAG_INDICATION = 0x04

# QMI WDS message IDs
QMI_WDS_START_NETWORK = 0x0020
QMI_WDS_STOP_NETWORK = 0x0021
QMI_WDS_GET_CURRENT_SETTINGS = 0x002D
QMI_WDS_SET_CLIENT_IP_FAMILY = 0x004D
QMI_WDS_BIND_MUX_DATA_PORT = 0x00A2
QMI_WDS_BIND_SUBSCRIPTION = 0x00AF  # TLV 0x01 u32 (0=primary, 1=secondary)

# QMI NAS message IDs
QMI_NAS_GET_SERVING_SYSTEM = 0x0024
QMI_NAS_GET_RF_BAND_INFO = 0x0031
QMI_NAS_BIND_SUBSCRIPTION = 0x0045  # TLV 0x01 u8 (0=primary, 1=secondary)
QMI_NAS_GET_SIGNAL_INFO = 0x004F

# QMI UIM message IDs
QMI_UIM_GET_CARD_STATUS = 0x002F
QMI_UIM_SWITCH_SLOT = 0x0046
QMI_UIM_GET_SLOT_STATUS = 0x0047

# QMI VOICE (v02) message IDs
QMI_VOICE_INDICATION_REGISTER = 0x0003
QMI_VOICE_DIAL_CALL = 0x0020
QMI_VOICE_END_CALL = 0x0021
QMI_VOICE_ANSWER_CALL = 0x0022
QMI_VOICE_START_CONT_DTMF = 0x0029
QMI_VOICE_STOP_CONT_DTMF = 0x002A
QMI_VOICE_ALL_CALL_STATUS_IND = 0x002E
QMI_VOICE_GET_ALL_CALL_INFO = 0x002F
QMI_VOICE_MANAGE_CALLS = 0x0031
QMI_VOICE_BIND_SUBSCRIPTION = 0x0044  # TLV 0x01 u8 (0=primary, 1=secondary)

# QMI IMSA / IMSS message IDs (verified against stock SM8750 QCRIL & libqmiservices.so)
QMI_IMSA_GET_IMS_REG_STATUS = 0x0020
QMI_IMSA_GET_IMS_SERVICES_STATUS = 0x0021
QMI_IMSA_BIND_SUBSCRIPTION = 0x0033  # TLV 0x10 u32 (0=primary, 1=secondary)

QMI_IMSS_SET_SERVICE_ENABLE_CFG = 0x008F
QMI_IMSS_GET_SERVICE_ENABLE_CFG = 0x0090
QMI_IMSS_BIND_SUBSCRIPTION = 0x0098  # TLV 0x01 u32 (0=primary, 1=secondary)

# QMI DPM message IDs
QMI_DPM_OPEN_PORT = 0x0020
QMI_DPM_CLOSE_PORT = 0x0021

# QMI IMSDCM (service 770) message IDs
QMI_IMSDCM_PDP_ACTIVATE = 0x0020
QMI_IMSDCM_PDP_DEACTIVATE = 0x0021
QMI_IMSDCM_GET_IP_ADDR = 0x0022
QMI_IMSDCM_LINK_STATUS = 0x0023
QMI_IMSDCM_RAT_CHANGE = 0x0024
QMI_IMSDCM_PDN_CONFIG = 0x0025

# Embedded IPA endpoint constants (SM8750)
EP_EMBEDDED = 4
IPA_EP_IFACE = 1
IPA_AP_MODEM_TX_EP = 2
IPA_AP_MODEM_RX_EP = 24

# QMI Voice call states (QMI_VOICE_V02)
VOICE_CALL_STATE_MAP = {
    0x01: "dialing",
    0x02: "incoming",
    0x03: "active",
    0x04: "ringing-out",
    0x05: "held",
    0x06: "waiting",
    0x07: "disconnecting",
    0x08: "terminated",
    0x09: "setup",
    0x0A: "cc-in-progress",
}

VOICE_CALL_TYPE_MAP = {
    0x00: "voice",
    0x02: "voice-ip",     # VoLTE / VoNR IMS voice
    0x04: "vt",           # ViLTE / Video call
    0x09: "emergency",
    0x0B: "emergency-ip", # Emergency VoLTE/VoNR
}

PLMN_MAP = {
    ("460", "0"): "中国移动 (CMCC)",
    ("460", "00"): "中国移动 (CMCC)",
    ("460", "2"): "中国移动 (CMCC)",
    ("460", "02"): "中国移动 (CMCC)",
    ("460", "4"): "中国移动 (CMCC)",
    ("460", "04"): "中国移动 (CMCC)",
    ("460", "7"): "中国移动 (CMCC)",
    ("460", "07"): "中国移动 (CMCC)",
    ("460", "1"): "中国联通 (China Unicom)",
    ("460", "01"): "中国联通 (China Unicom)",
    ("460", "6"): "中国联通 (China Unicom)",
    ("460", "06"): "中国联通 (China Unicom)",
    ("460", "9"): "中国联通 (China Unicom)",
    ("460", "09"): "中国联通 (China Unicom)",
    ("460", "3"): "中国电信 (China Telecom)",
    ("460", "03"): "中国电信 (China Telecom)",
    ("460", "5"): "中国电信 (China Telecom)",
    ("460", "05"): "中国电信 (China Telecom)",
    ("460", "11"): "中国电信 (China Telecom)",
    ("460", "15"): "中国广电 (CBN)",
}


def tlv(tag: int, val: bytes) -> bytes:
    """Encode a single QMI TLV (1-byte tag, 2-byte little-endian length, payload)."""
    return struct.pack("<BH", tag, len(val)) + val


def qmi_result_tlv(result: int = 0, error: int = 0) -> bytes:
    """Encode standard QMI Result Code TLV (tag 0x02)."""
    return tlv(0x02, struct.pack("<HH", result, error))


def parse_tlvs(data: bytes) -> dict[int, bytes]:
    """Decode QMI TLVs into a tag -> payload dict."""
    out: dict[int, bytes] = {}
    i = 0
    n = len(data)
    while i + 3 <= n:
        tag, length = struct.unpack_from("<BH", data, i)
        end = i + 3 + length
        if end > n:
            break
        out[tag] = data[i + 3 : end]
        i = end
    return out


def pack_qmi(flags: int, tx_id: int, msg_id: int, payload: bytes = b"") -> bytes:
    """Pack a QMI service message (7-byte header + TLV payload)."""
    return struct.pack("<BHHH", flags, tx_id & 0xFFFF, msg_id & 0xFFFF, len(payload)) + payload


def unpack_qmi(pkt: bytes) -> tuple[int, int, int, dict[int, bytes]]:
    """Unpack a QMI service message into (flags, tx_id, msg_id, tlvs)."""
    if len(pkt) < 7:
        raise ValueError(f"QMI packet too short: {len(pkt)} bytes")
    flags, tx_id, msg_id, length = struct.unpack_from("<BHHH", pkt, 0)
    return flags, tx_id, msg_id, parse_tlvs(pkt[7 : 7 + length])


def build_qrtr_server_ctrl(cmd: int, service: int, version: int, instance: int,
                           node: int, port: int) -> bytes:
    """Build Linux uapi `struct qrtr_ctrl_pkt` for NEW_SERVER / DEL_SERVER."""
    inst_ver = ((instance & 0xFFFFFF) << 8) | (version & 0xFF)
    return struct.pack("<IIIII", cmd, service, inst_ver, node, port)


def lookup_qrtr_port(service_id: int, node_id: int = 0) -> int:
    """Resolve a QMI service ID on QRTR node `node_id` via `qrtr-lookup`."""
    out = subprocess.check_output(["qrtr-lookup"], text=True, timeout=3.0)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].isdigit():
            if int(parts[0]) == service_id and int(parts[3]) == node_id:
                return int(parts[4])
    raise RuntimeError(f"QRTR service {service_id} on node {node_id} not found")


def list_qrtr_services(node_id: int = 0) -> dict[int, int]:
    """Return {service_id: port} for all active QRTR services on `node_id`."""
    services: dict[int, int] = {}
    try:
        out = subprocess.check_output(["qrtr-lookup"], text=True, timeout=3.0)
    except Exception:
        return services
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].isdigit() and int(parts[3]) == node_id:
            services[int(parts[0])] = int(parts[4])
    return services


def qmi_call(sock: socket.socket, port: int, tx: int, msg_id: int,
             payload: bytes = b"", node: int = 0) -> tuple[int, int, dict[int, bytes]]:
    """Send a synchronous QMI request and wait for its matching response."""
    sock.sendto(pack_qmi(QMI_FLAG_REQUEST, tx, msg_id, payload), (node, port))
    while True:
        pkt, _ = sock.recvfrom(4096)
        if len(pkt) < 7:
            continue
        flags, rtx, rmsg, tlvs = unpack_qmi(pkt)
        if flags == QMI_FLAG_RESPONSE and rtx == (tx & 0xFFFF) and rmsg == msg_id:
            if 0x02 in tlvs and len(tlvs[0x02]) >= 4:
                res, err = struct.unpack_from("<HH", tlvs[0x02], 0)
            else:
                res, err = 0, 0
            return res, err, tlvs


def decode_iccid_bcd(raw: bytes) -> str:
    """Decode QMI UIM BCD-swapped ICCID bytes into a decimal string."""
    digits: list[str] = []
    for b in raw:
        lo = b & 0x0F
        hi = (b >> 4) & 0x0F
        if lo <= 9:
            digits.append(str(lo))
        if hi <= 9:
            digits.append(str(hi))
    return "".join(digits)


def parse_uim_slot_status(tlvs: dict[int, bytes]) -> list[dict[str, Any]]:
    """Parse QMI_UIM_GET_SLOT_STATUS TLV 0x10 (physical slot status array)."""
    slots: list[dict[str, Any]] = []
    raw = tlvs.get(0x10)
    if not raw or len(raw) < 1:
        return slots
    count = raw[0]
    pos = 1
    card_state_names = {0: "absent", 1: "present", 2: "error"}
    slot_state_names = {0: "inactive", 1: "active"}
    for idx in range(count):
        if pos + 4 > len(raw):
            break
        card_state, slot_state, logical_slot, iccid_len = struct.unpack_from("<BBBB", raw, pos)
        pos += 4
        iccid_raw = raw[pos : pos + iccid_len]
        pos += iccid_len
        slots.append({
            "physical_slot": idx + 1,
            "card_state": card_state_names.get(card_state, f"unknown({card_state})"),
            "present": card_state == 1,
            "slot_state": slot_state_names.get(slot_state, f"unknown({slot_state})"),
            "active": slot_state == 1,
            "logical_slot": logical_slot,
            "iccid": decode_iccid_bcd(iccid_raw) if iccid_len else "",
        })
    return slots


def query_uim_slots(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Query physical Dual-SIM slot status directly over QMI_UIM (service 11)."""
    port = lookup_qrtr_port(QMI_SVC_UIM)
    with socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM, 0) as s:
        s.settimeout(timeout)
        res, err, tlvs = qmi_call(s, port, 1, QMI_UIM_GET_SLOT_STATUS)
        if res != 0:
            raise RuntimeError(f"QMI UIM Get Slot Status failed: err={err}")
        return parse_uim_slot_status(tlvs)


def switch_uim_slot(physical_slot: int, logical_slot: int = 1, timeout: float = 5.0) -> None:
    """Switch active physical SIM slot via QMI_UIM_SWITCH_SLOT (0x0046)."""
    port = lookup_qrtr_port(QMI_SVC_UIM)
    payload = tlv(0x01, struct.pack("<B", logical_slot)) + tlv(0x02, struct.pack("<I", physical_slot))
    with socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM, 0) as s:
        s.settimeout(timeout)
        res, err, _ = qmi_call(s, port, 1, QMI_UIM_SWITCH_SLOT, payload)
        if res != 0 and err != 0x001A:  # ignore QMI_ERR_NO_EFFECT
            raise RuntimeError(f"QMI UIM Switch Slot failed: err={err}")


def qmi_bind_subscription(sock: socket.socket, port: int, tx: int,
                          msg_id: int, sub_idx: int) -> tuple[int, int]:
    """Bind a QMI client (WDS/NAS/VOICE/IMSA/IMSS) to subscription 0 (SIM1) or 1 (SIM2).

    Wire encoding verified against stock SM8750 libqmiservices.so & QCRIL:
      - NAS (0x0045) / VOICE (0x0044): TLV 0x01, 1-byte u8 (0=primary, 1=secondary)
      - IMSA (0x0033):                 TLV 0x10, 4-byte u32 (0=primary, 1=secondary)
      - WDS (0x00AF) / IMSS (0x0098):  TLV 0x01, 4-byte u32 (0=primary, 1=secondary)
    """
    if msg_id in (QMI_NAS_BIND_SUBSCRIPTION, QMI_VOICE_BIND_SUBSCRIPTION):
        payload = tlv(0x01, struct.pack("<B", sub_idx & 0xFF))
    elif msg_id == QMI_IMSA_BIND_SUBSCRIPTION:
        payload = tlv(0x10, struct.pack("<I", sub_idx))
    else:
        payload = tlv(0x01, struct.pack("<I", sub_idx))
    res, err, _ = qmi_call(sock, port, tx, msg_id, payload)
    return res, err


def parse_imsa_reg_status(tlvs: dict[int, bytes]) -> dict[str, Any]:
    """Parse QMI_IMSA_GET_IMS_REG_STATUS (0x0020) response TLVs."""
    info: dict[str, Any] = {
        "registered": False,
        "reg_status": "not_registered",
        "error_code": 0,
    }
    # TLV 0x12 = new_ims_registration_status (u32: 0=not reg, 1=registering, 2=registered, 3=limited)
    if 0x12 in tlvs and len(tlvs[0x12]) >= 4:
        st = struct.unpack_from("<I", tlvs[0x12], 0)[0]
        names = {0: "not_registered", 1: "registering", 2: "registered", 3: "limited"}
        info["reg_status"] = names.get(st, f"state_{st}")
        info["registered"] = st == 2
    elif 0x10 in tlvs and len(tlvs[0x10]) >= 1:
        st = tlvs[0x10][0]
        info["registered"] = bool(st)
        info["reg_status"] = "registered" if st else "not_registered"
    if 0x11 in tlvs and len(tlvs[0x11]) >= 2:
        info["error_code"] = struct.unpack_from("<H", tlvs[0x11], 0)[0]
    return info


def parse_imsa_services_status(tlvs: dict[int, bytes]) -> dict[str, Any]:
    """Parse QMI_IMSA_GET_IMS_SERVICES_STATUS (0x0021) response TLVs."""
    svc = {
        "volte": False,
        "vonr": False,
        "sms_ims": False,
        "vt": False,
        "voice_rat": "",
    }
    rat_names = {
        0: "WWAN",
        1: "IWLAN",
        2: "WLAN",
        3: "LTE",
        4: "5G NR",
        5: "C_IWLAN",
    }
    # TLV 0x11 = voip_service_status (u32: 0=none, 1=limited, 2=full)
    voip_full = False
    if 0x11 in tlvs and len(tlvs[0x11]) >= 4:
        voip_full = struct.unpack_from("<I", tlvs[0x11], 0)[0] == 2
    # TLV 0x12 = voip_service_rat (u32)
    voip_rat = -1
    if 0x12 in tlvs and len(tlvs[0x12]) >= 4:
        voip_rat = struct.unpack_from("<I", tlvs[0x12], 0)[0]
        svc["voice_rat"] = rat_names.get(voip_rat, f"RAT_{voip_rat}")
    if voip_full:
        if voip_rat == 4:
            svc["vonr"] = True
            svc["volte"] = True
        else:
            svc["volte"] = True
    # TLV 0x10 = sms_service_status (u32)
    if 0x10 in tlvs and len(tlvs[0x10]) >= 4:
        svc["sms_ims"] = struct.unpack_from("<I", tlvs[0x10], 0)[0] == 2
    # TLV 0x13 = vt_service_status (u32)
    if 0x13 in tlvs and len(tlvs[0x13]) >= 4:
        svc["vt"] = struct.unpack_from("<I", tlvs[0x13], 0)[0] == 2
    return svc


def parse_voice_all_call_info(tlvs: dict[int, bytes]) -> list[dict[str, Any]]:
    """Parse QMI_VOICE_ALL_CALL_STATUS_IND (0x002E) / GET_ALL_CALL_INFO (0x002F)."""
    calls: dict[int, dict[str, Any]] = {}

    # TLV 0x01 (in IND) or 0x10 (in GET_ALL_CALL_INFO): Call Information array
    raw_info = tlvs.get(0x01) or tlvs.get(0x10)
    if raw_info and len(raw_info) >= 1:
        count = raw_info[0]
        pos = 1
        for _ in range(count):
            if pos + 7 > len(raw_info):
                break
            call_id, call_state, call_type, direction, mode, is_mpty, als = struct.unpack_from(
                "<BBBBBBB", raw_info, pos
            )
            pos += 7
            calls[call_id] = {
                "call_id": call_id,
                "state": VOICE_CALL_STATE_MAP.get(call_state, f"state_{call_state}"),
                "state_code": call_state,
                "call_type": VOICE_CALL_TYPE_MAP.get(call_type, f"type_{call_type}"),
                "is_ims": call_type in (0x02, 0x04, 0x0B) or mode in (0x09, 0x0A, 0x0B),
                "direction": "incoming" if direction == 2 else "outgoing",
                "mode": mode,
                "number": "",
            }

    # TLV 0x10 (in IND) or 0x11 (in GET_ALL_CALL_INFO): Remote Party Number array
    raw_num = tlvs.get(0x10) if 0x01 in tlvs else tlvs.get(0x11)
    if raw_num and len(raw_num) >= 1:
        count = raw_num[0]
        pos = 1
        for _ in range(count):
            if pos + 3 > len(raw_num):
                break
            call_id, _pi, num_len = struct.unpack_from("<BBB", raw_num, pos)
            pos += 3
            num = raw_num[pos : pos + num_len].decode("ascii", errors="ignore")
            pos += num_len
            if call_id in calls:
                calls[call_id]["number"] = num

    return list(calls.values())


def decode_ipv6_from_wds(raw: bytes) -> tuple[str, int]:
    """Decode QMI WDS TLV 0x25 (IPv6 address: 16 bytes addr + 1 byte prefix len)."""
    if len(raw) < 17:
        return "", 0
    addr = str(ipaddress.IPv6Address(raw[:16]))
    prefix = raw[16]
    return addr, prefix
