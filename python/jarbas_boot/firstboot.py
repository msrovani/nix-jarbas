"""CLI de primeiro boot / retomada do JARBAS.

Projetado para rodar como oneshot systemd no live USB e no sistema instalado.
Não depende de rede, não imprime segredos e degrada graciosamente sem /persist.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from .hw import collect_hw_report, compute_hw_signature
from .state import (
    BootDecision,
    BootMode,
    BootState,
    decide_boot,
    ensure_layout,
    load_state,
    marker_present,
    persist_is_usable,
    save_state_atomic,
    utc_now_iso,
    write_marker,
)


def _log(msg: str, log_path: Optional[Path] = None) -> None:
    line = f"[jarbas-firstboot] {msg}"
    print(line, flush=True)
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def _run(cmd: list[str], *, env: Optional[Dict[str, str]] = None, timeout: float = 120.0) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env or os.environ.copy(),
            check=False,
        )
    except Exception as e:
        return 127, str(e)
    out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
    if len(out) > 4000:
        out = out[:4000] + "\n...[truncated]"
    return p.returncode, out


def _atomic_copy(src: Path, dst: Path, mode: Optional[int] = None) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    if mode is not None:
        try:
            os.chmod(tmp, mode)
        except Exception:
            pass
    os.replace(tmp, dst)
    if mode is not None:
        try:
            os.chmod(dst, mode)
        except Exception:
            pass
    return True


def _sync_dir(src: Path, dst: Path, *, mode: Optional[int] = None) -> int:
    """Copia arquivos (não recursivo) de src para dst."""
    if not src.exists() or not src.is_dir():
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for p in src.iterdir():
        if p.is_file() and _atomic_copy(p, dst / p.name, mode=mode):
            count += 1
    return count


def ensure_openjarvis_home(
    *,
    openjarvis_home: Path,
    seed_config: Optional[Path],
    seed_soul: Optional[Path],
    log_path: Optional[Path],
) -> Dict[str, Any]:
    openjarvis_home.mkdir(parents=True, exist_ok=True)
    status: Dict[str, Any] = {"config_present": False, "soul_present": False, "seeded": []}
    cfg = openjarvis_home / "config.toml"
    soul = openjarvis_home / "SOUL.md"
    if not cfg.exists() and seed_config and seed_config.exists():
        _atomic_copy(seed_config, cfg, mode=0o644)
        status["seeded"].append("config.toml")
        _log(f"seed config.toml <- {seed_config}", log_path)
    if not soul.exists() and seed_soul and seed_soul.exists():
        _atomic_copy(seed_soul, soul, mode=0o644)
        status["seeded"].append("SOUL.md")
        _log(f"seed SOUL.md <- {seed_soul}", log_path)
    status["config_present"] = cfg.exists()
    status["soul_present"] = soul.exists()
    return status


def openjarvis_is_configured(openjarvis_home: Path, markers_dir: Optional[Path] = None) -> bool:
    cfg = openjarvis_home / "config.toml"
    soul = openjarvis_home / "SOUL.md"
    if not (cfg.exists() and soul.exists()):
        return False
    try:
        text = cfg.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False
    if len(text.strip()) < 10:
        return False
    if markers_dir and marker_present(markers_dir, "openjarvis.configured"):
        return True
    # seed válido conta como baseline configurado (sem wizard interativo no boot)
    return ("[intelligence]" in text) or ("[system_prompt]" in text) or ("[engine" in text)


def persist_networkmanager(
    *, persist_root: Path, nm_system_connections: Path, log_path: Optional[Path]
) -> Dict[str, Any]:
    persist_nm = persist_root / "jarbas" / "networkmanager" / "system-connections"
    persist_nm.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(persist_nm, 0o700)
    except Exception:
        pass
    restored = 0
    saved = 0
    # restaura do persist para o sistema apenas se ausente (não sobrescreve config ativa)
    if persist_nm.exists():
        for p in persist_nm.iterdir():
            if p.is_file():
                dst = nm_system_connections / p.name
                if not dst.exists():
                    nm_system_connections.mkdir(parents=True, exist_ok=True)
                    if _atomic_copy(p, dst, mode=0o600):
                        restored += 1
    # salva do sistema para o persist (backup)
    if nm_system_connections.exists():
        for p in nm_system_connections.iterdir():
            if p.is_file():
                if _atomic_copy(p, persist_nm / p.name, mode=0o600):
                    saved += 1
    if restored or saved:
        _log(f"NetworkManager: restored={restored} saved={saved}", log_path)
    return {"restored": restored, "saved": saved, "persist_dir": str(persist_nm)}


def maybe_import_from_usb(
    *, persist_root: Path, import_source: Optional[Path], log_path: Optional[Path]
) -> Dict[str, Any]:
    """Importa estado de outro /persist (ex.: USB) para o sistema instalado."""
    if not import_source:
        return {"imported": False, "reason": "no_source"}
    src = import_source
    src_state = src / "jarbas" / "state.json"
    if not src_state.exists():
        return {"imported": False, "reason": "missing_state", "source": str(src)}
    imported: list[str] = []
    for rel, mode in [
        ("jarbas/openjarvis", None),
        ("jarbas/networkmanager/system-connections", 0o600),
        ("jarbas/nixos", None),
    ]:
        s = src / rel
        d = persist_root / rel
        if s.exists() and s.is_dir():
            n = _sync_dir(s, d, mode=mode)
            if n:
                imported.append(f"{rel}:{n}")
    for rel in ["jarbas/model", "jarbas/f7-ollama-profile"]:
        s = src / rel
        d = persist_root / rel
        if s.exists() and s.is_file() and _atomic_copy(s, d):
            imported.append(rel)
    _log(f"importação de {src}: {imported or 'nada'}", log_path)
    return {"imported": bool(imported), "items": imported, "source": str(src)}


def run_firstboot(args: argparse.Namespace) -> int:
    persist_root = Path(args.persist_root)
    mode = BootMode(args.mode)
    openjarvis_home = Path(args.openjarvis_home)
    nm_system_connections = Path(args.nm_system_connections)
    seed_config = Path(args.seed_config) if args.seed_config else None
    seed_soul = Path(args.seed_soul) if args.seed_soul else None

    report = collect_hw_report()
    hw_sig = compute_hw_signature(report)
    decision = decide_boot(persist_root=persist_root, current_hw_signature=hw_sig, mode=mode)
    log_path = persist_root / "jarbas" / "logs" / "firstboot.log" if persist_is_usable(persist_root) else None
    _log(f"decision={decision.value} mode={mode.value} hw={hw_sig[:12]} persist={persist_root}", log_path)

    if decision == BootDecision.DEGRADED_NO_PERSIST:
        ensure_openjarvis_home(
            openjarvis_home=openjarvis_home, seed_config=seed_config, seed_soul=seed_soul, log_path=None
        )
        _log(
            "MODO DEGRADADO: /persist ausente ou não gravável; estado NÃO será lembrado no próximo boot.",
            None,
        )
        print(
            json.dumps(
                {"decision": decision.value, "hw_signature": hw_sig, "persist_usable": False},
                ensure_ascii=False,
            )
        )
        return 0

    jarbas_dir = persist_root / "jarbas"
    markers_dir = jarbas_dir / "markers"
    state_path = jarbas_dir / "state.json"
    ensure_layout(jarbas_dir)
    log_path = jarbas_dir / "logs" / "firstboot.log"

    # Relatório completo de HW só é gravado quando o baseline muda; na
    # retomada em HW idêntico o custo de coleta/escrita é desnecessário.
    hw_report_path: Optional[Path] = None
    if decision != BootDecision.RESUME_SAME_HW:
        hw_dir = jarbas_dir / "hw"
        hw_dir.mkdir(parents=True, exist_ok=True)
        hw_report_path = hw_dir / f"report-{utc_now_iso().replace(':', '').replace('-', '')}.json"
        hw_report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (jarbas_dir / "hw-signature.json").write_text(
            json.dumps({"schema": 1, "signature": hw_sig, "report": str(hw_report_path.name)}, indent=2) + "\n",
            encoding="utf-8",
        )
        write_marker(
            markers_dir, "hw-signature.json", json.dumps({"signature": hw_sig}, ensure_ascii=False) + "\n"
        )

    prev_state = load_state(state_path)
    now = utc_now_iso()
    state = prev_state or BootState(mode=mode.value, created_at=now)
    state.mode = mode.value
    state.updated_at = now
    state.last_decision = decision.value
    state.hw_signature = hw_sig
    if hw_report_path is not None:
        state.hw_signature_path = str(hw_report_path)

    if decision == BootDecision.RESUME_DIFFERENT_HW:
        state.hw_mismatch = True
        state.hw_mismatch_at = now
        if prev_state and prev_state.hw_signature and prev_state.hw_signature != hw_sig:
            state.hw_previous_signature = prev_state.hw_signature
        _log(
            "HW diferente do baseline: preservando dados; etapas dependentes de HW devem ser reexecutadas.",
            log_path,
        )
        # HW diferente invalida perfil/gate dependente de máquina, mas não apaga dados do usuário.
        for marker in ("nixos.profile.applied", "f7-profile.done"):
            p = markers_dir / marker
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass
        state.nix_profile = None

    if args.import_source:
        maybe_import_from_usb(persist_root=persist_root, import_source=Path(args.import_source), log_path=log_path)

    nm_status = persist_networkmanager(
        persist_root=persist_root, nm_system_connections=nm_system_connections, log_path=log_path
    )
    state.notes["networkmanager"] = nm_status

    oj_status = ensure_openjarvis_home(
        openjarvis_home=openjarvis_home, seed_config=seed_config, seed_soul=seed_soul, log_path=log_path
    )
    oj_ok = openjarvis_is_configured(openjarvis_home, markers_dir)
    state.openjarvis_configured = bool(oj_ok)
    state.notes["openjarvis"] = oj_status
    if oj_ok:
        write_marker(markers_dir, "openjarvis.configured")

    if prev_state and prev_state.nix_profile and not state.hw_mismatch:
        state.nix_profile = prev_state.nix_profile
    # Perfil aplicado pelo f7-profile.sh (grava em <persist>/jarbas/nixos/profile).
    if not state.hw_mismatch:
        profile_record = jarbas_dir / "nixos" / "profile"
        try:
            applied = profile_record.read_text(encoding="utf-8").strip()
        except Exception:
            applied = ""
        if applied:
            state.nix_profile = applied

    baseline_ok = bool(oj_ok and hw_sig)
    if decision == BootDecision.FIRST_BOOT:
        state.provisioned = baseline_ok
        if baseline_ok:
            write_marker(markers_dir, "provisioned.ok")
    elif state.provisioned:
        write_marker(markers_dir, "provisioned.ok")

    state.last_boot_ok_at = now
    write_marker(markers_dir, "last_boot_ok", now + "\n")
    save_state_atomic(state_path, state)

    summary = {
        "decision": decision.value,
        "mode": mode.value,
        "hw_signature": hw_sig,
        "persist_usable": True,
        "state_path": str(state_path),
        "openjarvis_configured": state.openjarvis_configured,
        "provisioned": state.provisioned,
        "hw_mismatch": state.hw_mismatch,
    }
    print(json.dumps(summary, ensure_ascii=False))
    _log(f"concluído: {summary}", log_path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="JARBAS firstboot/state machine")
    p.add_argument("--persist-root", default=os.environ.get("JARBAS_PERSIST_ROOT", "/persist"))
    p.add_argument(
        "--mode",
        choices=[m.value for m in BootMode],
        default=os.environ.get("JARBAS_BOOT_MODE", "live"),
    )
    p.add_argument("--openjarvis-home", default=os.environ.get("OPENJARVIS_HOME", "/var/lib/jarbas"))
    p.add_argument(
        "--nm-system-connections",
        default=os.environ.get("JARBAS_NM_SYSTEM_CONNECTIONS", "/etc/NetworkManager/system-connections"),
    )
    p.add_argument("--seed-config", default=os.environ.get("JARBAS_SEED_CONFIG"))
    p.add_argument("--seed-soul", default=os.environ.get("JARBAS_SEED_SOUL"))
    p.add_argument("--import-source", default=os.environ.get("JARBAS_IMPORT_SOURCE"))
    p.add_argument("--print-decision", action="store_true", help="Apenas imprime decisão e sai")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.print_decision:
        report = collect_hw_report()
        hw_sig = compute_hw_signature(report)
        decision = decide_boot(
            persist_root=Path(args.persist_root), current_hw_signature=hw_sig, mode=BootMode(args.mode)
        )
        print(json.dumps({"decision": decision.value, "hw_signature": hw_sig}, ensure_ascii=False))
        return 0
    return run_firstboot(args)


if __name__ == "__main__":
    raise SystemExit(main())
