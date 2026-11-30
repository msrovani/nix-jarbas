"""Coleta de hardware e assinatura estável para decisão de retomada.

A assinatura inclui apenas campos relativamente estáveis do host:
DMI produto/board/vendor/UUID (quando legíveis), CPU, RAM arredondada,
GPUs por PCI ID e modo de boot. Não inclui MAC, IP, hostname transitório,
temperatura, carga, seriais voláteis de USB removível ou relógio.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


def _read_text(path: str) -> Optional[str]:
    try:
        value = Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return None
    return value or None


def _run(cmd: List[str], timeout: float = 3.0) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except Exception:
        return ""
    return (p.stdout or "").strip()


def _mem_total_gib() -> Optional[int]:
    meminfo = _read_text("/proc/meminfo")
    if not meminfo:
        return None
    m = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
    if not m:
        return None
    kib = int(m.group(1))
    # arredonda para GiB para tolerar pequenas variações de reserva de firmware
    gib = int(round(kib / (1024 * 1024)))
    return max(gib, 0)


def _cpu_info() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "arch": platform.machine() or None,
        "logical_cores": os.cpu_count(),
        "model": None,
    }
    cpuinfo = _read_text("/proc/cpuinfo")
    if cpuinfo:
        for key in ("model name", "Hardware", "Processor", "vendor_id"):
            m = re.search(rf"^{re.escape(key)}\s*:\s*(.+)$", cpuinfo, re.M)
            if m:
                info["model"] = m.group(1).strip()
                break
    return info


def _dmi_info() -> Dict[str, Any]:
    fields = {
        "sys_vendor": "/sys/devices/virtual/dmi/id/sys_vendor",
        "product_name": "/sys/devices/virtual/dmi/id/product_name",
        "product_uuid": "/sys/devices/virtual/dmi/id/product_uuid",
        "board_vendor": "/sys/devices/virtual/dmi/id/board_vendor",
        "board_name": "/sys/devices/virtual/dmi/id/board_name",
    }
    out: Dict[str, Any] = {}
    for k, p in fields.items():
        v = _read_text(p)
        if v and v.lower() not in {"none", "to be filled by o.e.m.", "default string", "not specified"}:
            out[k] = v
    return out


def _gpu_info() -> List[Dict[str, Any]]:
    gpus: List[Dict[str, Any]] = []
    # lspci é estável e disponível em muitas imagens NixOS; se ausente, tenta sysfs.
    lspci = _run(["lspci", "-Dnmm"])
    if lspci:
        for line in lspci.splitlines():
            # formato -Dnmm: slot "class" "vendor" "device" "rev" ...
            if '"0300"' in line or '"0302"' in line or '"0380"' in line:
                parts = re.findall(r'"([^"]*)"', line)
                slot = line.split()[0] if line.split() else None
                rec = {"slot": slot}
                if len(parts) >= 3:
                    rec["class"] = parts[0]
                    rec["vendor"] = parts[1]
                    rec["device"] = parts[2]
                gpus.append(rec)
    if not gpus:
        drm = Path("/sys/class/drm")
        if drm.exists():
            for card in sorted(drm.glob("card[0-9]*")):
                dev = card / "device"
                vendor = _read_text(str(dev / "vendor"))
                device = _read_text(str(dev / "device"))
                if vendor or device:
                    gpus.append({"slot": card.name, "vendor": vendor, "device": device})
    # dedup por slot/vendor/device
    seen = set()
    uniq = []
    for g in gpus:
        key = (g.get("slot"), g.get("vendor"), g.get("device"), g.get("class"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(g)
    return uniq


def _boot_mode() -> str:
    return "uefi" if Path("/sys/firmware/efi").exists() else "bios"


def collect_hw_report() -> Dict[str, Any]:
    report = {
        "schema": 1,
        "arch": platform.machine() or None,
        "kernel": platform.release() or None,
        "boot_mode": _boot_mode(),
        "cpu": _cpu_info(),
        "mem_total_gib": _mem_total_gib(),
        "dmi": _dmi_info(),
        "gpus": _gpu_info(),
    }
    return report


def canonical_signature_payload(report: Dict[str, Any]) -> Dict[str, Any]:
    """Subconjunto canônico usado no hash — só campos estáveis."""
    dmi = report.get("dmi") or {}
    cpu = report.get("cpu") or {}
    gpus = report.get("gpus") or []
    gpu_ids = sorted(
        [
            {
                "vendor": g.get("vendor"),
                "device": g.get("device"),
                "class": g.get("class"),
            }
            for g in gpus
            if isinstance(g, dict)
        ],
        key=lambda x: (str(x.get("vendor")), str(x.get("device")), str(x.get("class"))),
    )
    return {
        "schema": 1,
        "arch": report.get("arch"),
        "boot_mode": report.get("boot_mode"),
        "cpu_model": cpu.get("model"),
        "cpu_logical_cores": cpu.get("logical_cores"),
        "mem_total_gib": report.get("mem_total_gib"),
        "dmi": {
            k: dmi.get(k)
            for k in ("sys_vendor", "product_name", "product_uuid", "board_vendor", "board_name")
            if dmi.get(k)
        },
        "gpus": gpu_ids,
    }


def compute_hw_signature(report: Dict[str, Any]) -> str:
    payload = canonical_signature_payload(report)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def signatures_match(a: Optional[str], b: Optional[str]) -> bool:
    return bool(a) and bool(b) and a == b
