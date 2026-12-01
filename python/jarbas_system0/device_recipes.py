"""Semente de receitas de hardware — mapeamento determinístico para Nix.

Terceira peça do OPAR: os casos mais frequentes (GPU NVIDIA/AMD/Intel,
adapters USB-serial clássicos) são resolvidos em **milissegundos, sem
tokens do System-2** — assinatura de dispositivo (``/sys``) → proposta JSON
estruturada no formato que o gate NX.1 aceita (``parse_proposal_json`` →
template fixo → ``ai-managed.nix``).

O catálogo também é semeado no nsgdb (entidade ``nix-recipe``), então o
recall associativo do :mod:`jarbas_system0.nix_knowledge_indexer` encontra
a receita antes de qualquer síntese LLM.

Escopo honesto: o gate só permite ``environment.systemPackages``,
``hardware.firmware``, ``boot.kernelModules``, ``jarbas.cortexRing.models``
e o subconjunto ``services.nosd.*`` — então as receitas são *setup de
pacote/módulo/firmware*, não substituto de módulos NixOS completos (o
``nvidia_x11`` completo exige ``services.xserver``, que é fora da
allowlist e continua exigindo HITL no módulo principal do repo).
"""

from __future__ import annotations

import json
from pathlib import Path

from .nix_memory import AUTHORITY_DOCS, NixMemoryBackend

# Assinaturas de GPU: últimos 4 dígitos do vendor em /sys/class/drm.
_GPU_VENDORS = {
    "10de": "gpu-nvidia",
    "1002": "gpu-amd",
    "8086": "gpu-intel",
}

# Assinaturas USB-serial: (idVendor, idProduct) em /sys/bus/usb/devices.
_USB_SERIAL = {
    ("0403", "*"): "usb-ftdi",
    ("10c4", "ea60"): "usb-cp210x",
    ("067b", "2303"): "usb-pl2303",
    ("1a86", "7523"): "usb-ch341",
}

#: Proposta JSON parcial (formato do gate) por assinatura. ``kernelModules``
#: são nomes simples; ``packages`` são expressões Nix de caminho simples.
RECIPE_PROPOSALS: dict[str, dict] = {
    "gpu-nvidia": {
        "packages": ["linuxPackages.nvidia_x11"],
        "kernelModules": ["nvidia", "nvidia_uvm"],
    },
    "gpu-amd": {
        "kernelModules": ["amdgpu"],
        "packages": [],
    },
    "gpu-intel": {
        "kernelModules": ["i915"],
        "packages": [],
    },
    "usb-ftdi": {"kernelModules": ["ftdi_sio"], "packages": []},
    "usb-cp210x": {"kernelModules": ["cp210x"], "packages": []},
    "usb-pl2303": {"kernelModules": ["pl2303"], "packages": []},
    "usb-ch341": {"kernelModules": ["ch341"], "packages": []},
}

#: Texto canônico semeado no nsgdb (recall sem LLM, antes da síntese).
RECIPE_TEXT: dict[str, str] = {
    "gpu-nvidia": (
        "receita gpu-nvidia: GPU NVIDIA detectada → "
        "packages=[linuxPackages.nvidia_x11], kernelModules=[nvidia, nvidia_uvm] "
        "(driver completo no módulo cortex-nix-ring; proposta JSON no gate)"
    ),
    "gpu-amd": (
        "receita gpu-amd: GPU AMD detectada → kernelModules=[amdgpu] "
        "(mesa/vulkan já no base; proposta JSON no gate)"
    ),
    "gpu-intel": (
        "receita gpu-intel: GPU Intel detectada → kernelModules=[i915] "
        "(mesa já no base; proposta JSON no gate)"
    ),
    "usb-ftdi": "receita usb-ftdi: adapter FTDI → kernelModules=[ftdi_sio]",
    "usb-cp210x": "receita usb-cp210x: SiLabs CP210x → kernelModules=[cp210x]",
    "usb-pl2303": "receita usb-pl2303: Prolific PL2303 → kernelModules=[pl2303]",
    "usb-ch341": "receita usb-ch341: WCH CH341 → kernelModules=[ch341]",
}


def _read_sys_value(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip().lower()
    except OSError:
        return ""


def _normalize_vendor(value: str) -> str:
    """``0x10de`` (PCI vendor) e ``0403`` (USB idVendor) → ``10de``."""
    return value.removeprefix("0x").strip().lower()


def detect_gpus(sys_root: str | Path = "/sys") -> list[str]:
    """GPUs por vendor em ``/sys/class/drm/card*/device/vendor``."""
    sigs: list[str] = []
    drm = Path(sys_root) / "class" / "drm"
    try:
        cards = sorted(drm.glob("card*"))
    except OSError:
        return []
    for card in cards:
        vendor = _normalize_vendor(_read_sys_value(card / "device" / "vendor"))
        signature = _GPU_VENDORS.get(vendor)
        if signature and signature not in sigs:
            sigs.append(signature)
    return sigs


def detect_usb_serial(sys_root: str | Path = "/sys") -> list[str]:
    """Adapters USB-serial conhecidos em ``/sys/bus/usb/devices``."""
    sigs: list[str] = []
    bus = Path(sys_root) / "bus" / "usb" / "devices"
    try:
        devices = sorted(bus.iterdir())
    except OSError:
        return []
    for dev in devices:
        vendor = _normalize_vendor(_read_sys_value(dev / "idVendor"))
        product = _normalize_vendor(_read_sys_value(dev / "idProduct"))
        if not vendor:
            continue
        for (vid, pid), signature in _USB_SERIAL.items():
            if vendor != vid:
                continue
            if pid != "*" and product != pid:
                continue
            if signature not in sigs:
                sigs.append(signature)
    return sigs


def detect(sys_root: str | Path = "/sys") -> list[str]:
    """Assinaturas de hardware do hospedeiro (GPUs + USB-serial)."""
    return detect_gpus(sys_root) + detect_usb_serial(sys_root)


def merge_proposals(signatures: list[str]) -> dict[str, list[str]]:
    """Une as receitas das assinaturas numa única proposta (dedup + sort)."""
    merged: dict[str, list[str]] = {
        "packages": [],
        "kernelModules": [],
        "firmware": [],
    }
    for signature in signatures:
        recipe = RECIPE_PROPOSALS.get(signature)
        if not recipe:
            continue
        for key in ("packages", "kernelModules", "firmware"):
            for item in recipe.get(key, []):
                if item not in merged[key]:
                    merged[key].append(item)
    for key in merged:
        merged[key].sort()
    return merged


def proposal_json(signatures: list[str]) -> str | None:
    """Proposta JSON aceita pelo gate (``parse_proposal_json``), ou ``None``."""
    merged = merge_proposals(signatures)
    spec: dict[str, list[str]] = {
        key: merged[key] for key in ("packages", "kernelModules", "firmware")
    }
    if not any(spec.values()):
        return None
    return json.dumps(spec, indent=2, sort_keys=True)


def seed_recipes(backend: NixMemoryBackend) -> int:
    """Semeia o catálogo no nsgdb (entidade ``nix-recipe``, authority=96).

    Receitas semeadas são *documentação da própria máquina* — viram
    ``VERIFIED`` (200) só depois que o patch correspondente passa pelo
    ``build-vm``/``switch``; a promoção é do repair loop, nunca daqui.
    """
    seeded = 0
    for signature, text in sorted(RECIPE_TEXT.items()):
        if backend.remember(
            f"nix-recipe/{signature}",
            text,
            ["nix-recipe", f"device/{signature}"],
            authority=AUTHORITY_DOCS,
        ):
            seeded += 1
    return seeded


__all__ = [
    "RECIPE_PROPOSALS",
    "RECIPE_TEXT",
    "detect",
    "detect_gpus",
    "detect_usb_serial",
    "merge_proposals",
    "proposal_json",
    "seed_recipes",
]
