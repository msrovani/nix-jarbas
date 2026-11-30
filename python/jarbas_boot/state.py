"""Estado persistente e decisão de boot do JARBAS.

O estado canônico vive em ``/persist/jarbas/state.json`` quando o volume
persistente está disponível e gravável. A escrita é transacional
(tmp + fsync + os.replace) para não corromper o estado em queda de energia.

O layout esperado em ``/persist/jarbas`` é:
  state.json
  markers/
    provisioned.ok
    openjarvis.configured
    hw-signature.json
    nixos.profile
    last_boot_ok
  hw/
  networkmanager/system-connections/
  openjarvis/
  nixos/
  logs/
  import/
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional


class BootMode(str, Enum):
    LIVE = "live"
    INSTALLED = "installed"


class BootDecision(str, Enum):
    DEGRADED_NO_PERSIST = "DEGRADED_NO_PERSIST"
    FIRST_BOOT = "FIRST_BOOT"
    RESUME_SAME_HW = "RESUME_SAME_HW"
    RESUME_DIFFERENT_HW = "RESUME_DIFFERENT_HW"


STATE_SCHEMA = 1

DEFAULT_LAYOUT_DIRS = [
    "markers",
    "hw",
    "networkmanager/system-connections",
    "openjarvis",
    "nixos",
    "logs",
    "import",
]


@dataclass
class BootState:
    schema: int = STATE_SCHEMA
    mode: str = BootMode.LIVE.value
    provisioned: bool = False
    openjarvis_configured: bool = False
    hw_signature: Optional[str] = None
    hw_signature_path: Optional[str] = None
    nix_profile: Optional[str] = None
    image_rev: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    last_boot_ok_at: Optional[str] = None
    last_decision: Optional[str] = None
    hw_mismatch: bool = False
    hw_mismatch_at: Optional[str] = None
    hw_previous_signature: Optional[str] = None
    notes: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BootState":
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in data.items() if k in known}
        if "schema" not in filtered:
            filtered["schema"] = data.get("schema", STATE_SCHEMA)
        return cls(**filtered)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_state(path: Path) -> Optional[BootState]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return BootState.from_dict(data)


def save_state_atomic(path: Path, state: BootState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state.to_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        # fsync dir para durabilidade do rename
        try:
            dfd = os.open(str(path.parent), os.O_DIRECTORY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except Exception:
            # Windows/alguns FS não suportam fsync em dir; rename já ocorreu.
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except Exception:
            pass
        raise


def ensure_layout(persist_root: Path) -> None:
    for rel in DEFAULT_LAYOUT_DIRS:
        (persist_root / rel).mkdir(parents=True, exist_ok=True)
    # system-connections precisa ser 0700 para o NM aceitar
    nm_dir = persist_root / "networkmanager" / "system-connections"
    nm_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(nm_dir, 0o700)
    except Exception:
        pass


def write_marker(markers_dir: Path, name: str, content: str = "ok\n") -> None:
    markers_dir.mkdir(parents=True, exist_ok=True)
    p = markers_dir / name
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, p)


def marker_present(markers_dir: Path, name: str) -> bool:
    return (markers_dir / name).exists()


def persist_is_usable(persist_root: Path) -> bool:
    """Retorna True se /persist existe, é mountpoint/dir e é gravável."""
    if not persist_root.exists():
        return False
    if not persist_root.is_dir():
        return False
    probe = persist_root / ".jarbas-write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def decide_boot(
    *,
    persist_root: Path,
    current_hw_signature: Optional[str],
    mode: BootMode,
) -> BootDecision:
    """Decide o ramo de boot com base no estado persistido e no HW atual."""
    if not persist_is_usable(persist_root):
        return BootDecision.DEGRADED_NO_PERSIST

    state_path = persist_root / "jarbas" / "state.json"
    state = load_state(state_path)
    markers_dir = persist_root / "jarbas" / "markers"
    provisioned = bool(state and state.provisioned and marker_present(markers_dir, "provisioned.ok"))

    if not provisioned:
        return BootDecision.FIRST_BOOT

    previous = state.hw_signature if state else None
    if current_hw_signature and previous and current_hw_signature == previous:
        return BootDecision.RESUME_SAME_HW

    # HW desconhecido ou diferente: não destrói dados; reconfigura dependências de HW.
    return BootDecision.RESUME_DIFFERENT_HW
