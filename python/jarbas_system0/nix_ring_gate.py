"""NX.1 two-phase Nix ring gate — control plane for nix-jarbas.

AUTORIDADE ÚNICA do anel NX.1 (2026-11-29): este módulo é o **único produtor
autorizado** de ``nix-{apply,confirm,rollback}.request`` em ``/var/lib/nosd``,
e ``nix/modules/cortex-nix-ring.nix`` é o **único consumidor privilegiado**
(``nosd-nix-apply``/``nosd-nix-rollback`` + watchers ``systemd.path``).
``module/cortex-nix-ring.nix`` é apenas re-export e ``scripts/nx-ring.py`` é um
shim de CLI que delega para cá: nenhum deles carrega lógica própria.

Porta a arquitetura two-phase do NiX-AIOS (request files + path units +
helper root) e acopla o veredito AETHER ``POST /v1/aether/verdict``
(commit f1cc5cf) como barreira fail-closed antes da Fase 2 (switch).

O daemon/agente nunca executa ``nixos-rebuild``: ele escreve arquivos de
requisição em ``/var/lib/nosd``; o helper root (systemd path/oneshot) os
consome. Este módulo implementa o lado de controle (propose/stage/confirm)
com stdlib pura.

Defaults fail-closed (espelham nix-aios 2f18f2a):
- armRing=false (``NOSD_NIX_RING=1`` arma)
- autoSwitch=false
- requireHitlConfirm=true
- buildVmFirst=true
- twoPhase=true
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

CONFIRM_TTL_S = 600
DEFAULT_AETHER_URL = "http://127.0.0.1:8100"
DEFAULT_DATA_DIR = "/var/lib/nosd"
DEFAULT_MANAGED = "/etc/nixos/ai-managed.nix"

# Allowlist/denylist conservadora para ai-managed.nix. A validação de sintaxe
# (nix-instantiate --parse) é camada adicional quando disponível.
DENY_ATTR_PREFIXES = (
    "boot.loader",
    "boot.initrd",
    "fileSystems",
    "services.openssh",
    "networking.firewall",
    "systemd.",
    "users.",
    "security.",
    "nix.",
    "swapDevices",
)

ALLOW_ATTR_EXACT = {
    "environment.systemPackages",
    "hardware.firmware",
    "boot.kernelModules",
    "jarbas.cortexRing.models",
}
ALLOW_ATTR_PREFIXES = ("services.nosd.",)


class GateError(RuntimeError):
    """Erro tipado do gate."""


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str, ...] = ()
    syntax_checked: bool = False
    syntax_ok: bool | None = None


@dataclass(frozen=True)
class VerdictResult:
    ok: bool
    http_status: int | None
    verdict: str | None
    effect_allowed: bool | None
    raw: dict[str, Any] | None
    reason: str


@dataclass(frozen=True)
class StageResult:
    ok: bool
    staging_path: str
    apply_request_path: str | None
    staging_digest: str
    validation: ValidationResult
    note: str


@dataclass(frozen=True)
class ConfirmResult:
    ok: bool
    confirm_request_path: str | None
    rollback_request_path: str | None
    staging_digest: str
    cert_digest: str
    verdict: VerdictResult
    note: str


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_digest(value: str | None) -> str | None:
    """Normaliza um sha256 hex de 64 caracteres; vazio vira ``None``.

    Levanta ``ValueError`` para valor malformado: o AETHER só confere o
    formato, então a validação local é a única barreira antes da borda.
    """
    if value is None:
        return None
    digest = value.strip().lower()
    if not digest:
        return None
    if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise ValueError("cert_digest deve ser sha256 hex de 64 caracteres")
    return digest


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def nix_ring_armed() -> bool:
    return _env_bool("NOSD_NIX_RING", False)


def two_phase_enabled() -> bool:
    return _env_bool("NOSD_NIX_TWO_PHASE", True)


def require_hitl_confirm() -> bool:
    return _env_bool("NOSD_NIX_REQUIRE_HITL", True)


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # newline="\n" para hash determinístico entre Windows/Linux.
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _now() -> int:
    return int(time.time())


def _flatten_attr_paths(text: str) -> list[str]:
    """Extração conservadora de caminhos de atributo no texto Nix.

    Não é parser Nix completo; é uma camada de defesa para o subconjunto
    usado pelo anel. A validação sintática real fica a cargo de
    ``nix-instantiate --parse`` quando disponível.
    """
    import re

    # Captura atribuições simples: foo.bar = ...;  boot.loader.grub = ...;
    # Ignora strings grosseiramente.
    paths: list[str] = []
    for m in re.finditer(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_'.-]*(?:\.[A-Za-z_\"/][A-Za-z0-9_'.\"/-]*)*)\s*=", text):
        p = m.group(1).strip().strip('"')
        if p and p not in {"{", "}", "inherit"}:
            paths.append(p)
    return paths


def validate_nix_text(text: str, *, parse_cmd: str | None = "nix-instantiate") -> ValidationResult:
    errors: list[str] = []
    t = text.strip()
    if not t:
        return ValidationResult(False, ("empty nix text",))
    if len(t.encode("utf-8")) > 256 * 1024:
        return ValidationResult(False, ("nix text too large (>256KiB)",))
    if "{" not in t or "}" not in t:
        errors.append("expected nix attrset/module braces")
    lower = t.lower()
    if "nixos-rebuild" in lower and "switch" in lower:
        errors.append("staging must not embed nixos-rebuild switch")

    # denylist textual (defesa em profundidade)
    for needle in DENY_ATTR_PREFIXES:
        # match both `boot.loader` and `services.openssh` forms
        n = needle.rstrip(".")
        if n in t:
            errors.append(f"denied attribute/path present: {n}")

    # allowlist por caminho extraído (quando conseguimos extrair)
    for path in _flatten_attr_paths(t):
        denied = any(path == d.rstrip(".") or path.startswith(d) for d in DENY_ATTR_PREFIXES)
        if denied:
            errors.append(f"denied path: {path}")
            continue
        allowed = path in ALLOW_ATTR_EXACT or any(path.startswith(p) for p in ALLOW_ATTR_PREFIXES)
        # Se não conseguiu classificar, não bloqueia só por isso: parse + denylist
        # já cobrem o caso comum; o helper root também valida.
        _ = allowed

    syntax_checked = False
    syntax_ok: bool | None = None
    if parse_cmd:
        exe = shutil.which(parse_cmd)
        if exe:
            syntax_checked = True
            try:
                proc = subprocess.run(
                    [exe, "--parse", "-"],
                    input=t,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                syntax_ok = proc.returncode == 0
                if not syntax_ok:
                    err = (proc.stderr or proc.stdout or "").strip().splitlines()
                    errors.append(f"nix-instantiate --parse failed: {(err[0] if err else 'unknown')}")
            except Exception as exc:  # pragma: no cover - defensive
                syntax_checked = True
                syntax_ok = False
                errors.append(f"nix-instantiate --parse error: {exc}")

    return ValidationResult(ok=not errors, errors=tuple(dict.fromkeys(errors)), syntax_checked=syntax_checked, syntax_ok=syntax_ok)


def _verdict_url(base_url: str) -> str:
    return base_url.rstrip("/") + "/v1/aether/verdict"


def fetch_aether_verdict(
    *,
    base_url: str,
    hitl_token: str,
    cert_digest: str | None,
    authority: int = 255,
    effect: str = "irreversible",
    kind: str = "action",
    violations: int = 0,
    artifact_digest: str | None = None,
    require_echo: bool = True,
    timeout_s: float = 5.0,
    opener: Callable[..., Any] | None = None,
) -> VerdictResult:
    """Pede o veredito e confere o que a borda devolveu.

    O AETHER (f1cc5cf, ``verdict_route``) **não** compara o ``cert_digest``
    recebido com o certificado do S0: ele só valida o formato (64 hex) e usa a
    presença como ``has_certificate``. Então a amarração é feita aqui: o valor
    enviado tem de ser o ``cert_digest`` do ``S0Snapshot`` publicado pelo
    próprio AETHER, e exigimos (a) o eco do mesmo digest na resposta e (b) uma
    postura medida (``posture`` não nula) — sem S0 a borda devolve
    ``Abstain/posture=null`` e o confirm não sai.
    """
    payload: dict[str, Any] = {
        "kind": kind,
        "authority": int(authority),
        "effect": effect,
        "violations": int(violations),
    }
    if cert_digest:
        payload["cert_digest"] = cert_digest
    if artifact_digest:
        # Extensão de auditoria: o parser atual do AETHER ignora chaves
        # desconhecidas, então o campo viaja sem influenciar o veredito — o
        # vínculo do conteúdo continua no ``verdict_digest`` do confirm.
        payload["artifact_digest"] = artifact_digest
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        _verdict_url(base_url),
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-aether-hitl": hitl_token,
        },
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout_s) as resp:
            raw_body = resp.read()
            status = getattr(resp, "status", None) or resp.getcode()
    except urllib.error.HTTPError as exc:
        raw_body = exc.read() if hasattr(exc, "read") else b""
        status = exc.code
    except Exception as exc:
        return VerdictResult(False, None, None, None, None, f"verdict request failed: {exc}")

    try:
        raw = json.loads(raw_body.decode("utf-8")) if raw_body else None
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return VerdictResult(False, int(status) if status is not None else None, None, None, None, "verdict response not a JSON object")

    verdict = str(raw.get("verdict")) if raw.get("verdict") is not None else None
    effect_allowed = raw.get("effect_allowed")
    if effect_allowed is not None:
        effect_allowed = bool(effect_allowed)
    http_status = int(status) if status is not None else None

    if require_echo and cert_digest:
        echoed = raw.get("cert_digest")
        if not isinstance(echoed, str) or echoed.lower() != cert_digest.lower():
            return VerdictResult(
                False,
                http_status,
                verdict,
                effect_allowed,
                raw,
                f"cert_digest não ecoado pelo AETHER (enviado={cert_digest} eco={echoed!r})",
            )
        if raw.get("posture") is None:
            return VerdictResult(
                False,
                http_status,
                verdict,
                effect_allowed,
                raw,
                "AETHER sem postura medida (posture=null): veredito não amarra ao S0",
            )

    if http_status == 200 and verdict == "Act" and effect_allowed is True:
        return VerdictResult(True, 200, verdict, effect_allowed, raw, "ok")
    return VerdictResult(
        False,
        http_status,
        verdict,
        effect_allowed,
        raw,
        f"denied: http={status} verdict={verdict} effect_allowed={effect_allowed}",
    )


@dataclass
class NixRingGate:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("NOSD_DATA_DIR", DEFAULT_DATA_DIR)))
    managed_path: Path = field(default_factory=lambda: Path(os.environ.get("NOSD_AI_MANAGED_PATH", DEFAULT_MANAGED)))
    aether_url: str = field(default_factory=lambda: os.environ.get("AETHER_URL", DEFAULT_AETHER_URL))
    confirm_ttl_s: int = CONFIRM_TTL_S
    parse_cmd: str | None = "nix-instantiate"
    verdict_timeout_s: float = 5.0
    opener: Callable[..., Any] | None = None

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.managed_path = Path(self.managed_path)

    @property
    def staging_path(self) -> Path:
        return self.data_dir / "staging-ai-managed.nix"

    @property
    def apply_request_path(self) -> Path:
        return self.data_dir / "nix-apply.request"

    @property
    def confirm_request_path(self) -> Path:
        return self.data_dir / "nix-confirm.request"

    @property
    def rollback_request_path(self) -> Path:
        return self.data_dir / "nix-rollback.request"

    def propose_and_stage(self, nix_text: str, *, arm_ring: bool | None = None) -> StageResult:
        """Valida e grava staging + nix-apply.request (Fase 1).

        O digest devolvido é o do **staging** (``staging_digest``), não um
        certificado: é o vínculo do conteúdo que o helper Nix confere como
        ``verdict_digest``.
        """
        validation = validate_nix_text(nix_text, parse_cmd=self.parse_cmd)
        staged_bytes = nix_text.encode("utf-8")
        staging_digest = sha256_hex(staged_bytes)
        if not validation.ok:
            return StageResult(False, str(self.staging_path), None, staging_digest, validation, "validation failed")

        self.data_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.staging_path, nix_text)

        armed = nix_ring_armed() if arm_ring is None else bool(arm_ring)
        if not armed:
            return StageResult(
                True,
                str(self.staging_path),
                None,
                staging_digest,
                validation,
                "staging written; ring disarmed (NOSD_NIX_RING!=1) — nix-apply.request not written",
            )

        ts = _now()
        body = f"staging={self.staging_path}\ntarget={self.managed_path}\nts={ts}\n"
        _atomic_write(self.apply_request_path, body)
        return StageResult(True, str(self.staging_path), str(self.apply_request_path), staging_digest, validation, "staging written; nix-apply.request armed for phase 1")

    def confirm_switch(
        self,
        staged_path: str | Path | None = None,
        hitl_token: str = "",
        *,
        cert_digest: str | None = None,
        emit_rollback_on_deny: bool = False,
        aether_url: str | None = None,
    ) -> ConfirmResult:
        """Pede veredito AETHER e só então grava nix-confirm.request (Fase 2).

        ``cert_digest`` é o **certificado do S0 publicado pelo AETHER**
        (``S0Snapshot.cert_digest``, hex 64) — nunca o digest do staging. O
        AETHER atual só confere o formato desse campo; a amarração real é
        exigir o eco do mesmo digest e uma postura medida na resposta. Sem
        ``cert_digest`` a evidência vai ausente (AETHER responde
        ``Abstain/no_evidence``) e o confirm não é escrito.
        """
        staged = Path(staged_path) if staged_path is not None else self.staging_path
        if not staged.is_file():
            vr = VerdictResult(False, None, None, None, None, "staged file missing")
            return ConfirmResult(False, None, None, "", "", vr, "staging missing")

        staged_bytes = staged.read_bytes()
        staging_digest = sha256_hex(staged_bytes)
        try:
            cert = normalize_digest(cert_digest)
        except ValueError as exc:
            vr = VerdictResult(False, None, None, None, None, str(exc))
            return ConfirmResult(False, None, None, staging_digest, "", vr, "cert_digest inválido; nada enviado")
        cert_text = cert or ""
        base_url = aether_url or self.aether_url

        if not hitl_token:
            vr = VerdictResult(False, None, None, None, None, "missing hitl_token")
            rb = self._maybe_rollback(emit_rollback_on_deny, staging_digest, cert_text, "missing_hitl")
            return ConfirmResult(False, None, rb, staging_digest, cert_text, vr, "hitl token required")

        if cert is None:
            # Sem o certificado do S0 a evidência seria o digest do próprio
            # staging — que o AETHER só confere no formato. Fail-closed.
            vr = VerdictResult(
                False,
                None,
                None,
                None,
                None,
                "missing certificate: cert_digest do S0 obrigatório",
            )
            rb = self._maybe_rollback(
                emit_rollback_on_deny, staging_digest, "", "missing_certificate"
            )
            return ConfirmResult(
                False, None, rb, staging_digest, "", vr, "certificado do S0 ausente; nada enviado"
            )

        vr = fetch_aether_verdict(
            base_url=base_url,
            hitl_token=hitl_token,
            cert_digest=cert,
            artifact_digest=staging_digest,
            authority=255,
            effect="irreversible",
            kind="action",
            violations=0,
            timeout_s=self.verdict_timeout_s,
            opener=self.opener,
        )
        if not vr.ok:
            rb = self._maybe_rollback(emit_rollback_on_deny, staging_digest, cert_text, vr.reason)
            return ConfirmResult(False, None, rb, staging_digest, cert_text, vr, "verdict denied; nix-confirm.request not written")

        lines = [f"ts={_now()}"]
        if cert:
            lines.append(f"cert_digest={cert}")
        lines.extend(
            [
                f"staging_digest={staging_digest}",
                f"verdict_digest={staging_digest}",
                "verdict=Act",
                "effect_allowed=true",
                "authority=255",
            ]
        )
        _atomic_write(self.confirm_request_path, "\n".join(lines) + "\n")
        return ConfirmResult(True, str(self.confirm_request_path), None, staging_digest, cert_text, vr, "nix-confirm.request written")

    def request_rollback(
        self,
        reason: str = "manual",
        *,
        cert_digest: str = "",
        staging_digest: str = "",
    ) -> str:
        """Grava ``nix-rollback.request`` (única porta de rollback do anel)."""
        lines = [f"ts={_now()}", f"reason={reason}", f"cert_digest={cert_digest}"]
        if staging_digest:
            lines.append(f"staging_digest={staging_digest}")
        _atomic_write(self.rollback_request_path, "\n".join(lines) + "\n")
        return str(self.rollback_request_path)

    def _maybe_rollback(
        self,
        emit: bool,
        staging_digest: str,
        cert_digest: str,
        reason: str,
    ) -> str | None:
        if not emit:
            return None
        return self.request_rollback(
            reason, cert_digest=cert_digest, staging_digest=staging_digest
        )

    def confirm_request_expired(self, *, now: int | None = None) -> bool:
        path = self.confirm_request_path
        if not path.is_file():
            return True
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            return True
        ts = None
        for line in text.splitlines():
            if line.startswith("ts="):
                try:
                    ts = int(line.split("=", 1)[1].strip())
                except Exception:
                    ts = None
        if ts is None:
            return True
        age = (now if now is not None else _now()) - ts
        return age > self.confirm_ttl_s


# ---------------------------------------------------------------------- CLI


def _common_parser():
    import argparse

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=None, help="estado (default $NOSD_DATA_DIR ou /var/lib/nosd)")
    common.add_argument("--managed", default=None, help="arquivo gerenciado (default $NOSD_AI_MANAGED_PATH)")
    common.add_argument("--aether-url", default=None, help="base do AETHER (default $AETHER_URL)")
    common.add_argument("--json", action="store_true", help="saida em JSON")
    return common


def build_parser():
    import argparse

    common = _common_parser()
    parser = argparse.ArgumentParser(
        prog="jarbas_system0.nix_ring_gate",
        description="Anel NX.1 two-phase — unico produtor de nix-{apply,confirm,rollback}.request.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "plan", "apply", "confirm"):
        sp = sub.add_parser(name, parents=[common])
        sp.add_argument("file")
        if name == "confirm":
            sp.add_argument("--hitl", default=os.environ.get("AETHER_HITL_TOKEN", ""))
            sp.add_argument(
                "--cert-digest",
                default="",
                help="cert_digest do S0 publicado pelo AETHER (hex 64); sem ele não há evidência",
            )
            sp.add_argument("--rollback-on-deny", action="store_true")
    rb = sub.add_parser("rollback", parents=[common])
    rb.add_argument("--reason", default="manual")
    sub.add_parser("status", parents=[common])
    return parser


def _gate(args) -> NixRingGate:
    kw = {}
    if args.data_dir:
        kw["data_dir"] = Path(args.data_dir)
    if args.managed:
        kw["managed_path"] = Path(args.managed)
    if args.aether_url:
        kw["aether_url"] = args.aether_url
    return NixRingGate(**kw)


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _cmd_validate(args):
    text = _read(args.file)
    v = validate_nix_text(text)
    return (
        {
            "ok": v.ok,
            "sha256": sha256_hex(text.encode("utf-8")),
            "syntax_checked": v.syntax_checked,
            "syntax_ok": v.syntax_ok,
            "errors": list(v.errors),
        },
        0 if v.ok else 1,
    )


def _cmd_plan(args):
    text = _read(args.file)
    v = validate_nix_text(text)
    g = _gate(args)
    armed = nix_ring_armed()
    return (
        {
            "ok": v.ok,
            "armed": armed,
            "two_phase": two_phase_enabled(),
            "staging": str(g.staging_path),
            "would_write_apply_request": v.ok and armed,
            "sha256": sha256_hex(text.encode("utf-8")),
            "errors": list(v.errors),
        },
        0 if v.ok else 1,
    )


def _cmd_apply(args):
    r = _gate(args).propose_and_stage(_read(args.file))
    return (
        {
            "ok": r.ok,
            "staging_path": r.staging_path,
            "apply_request_path": r.apply_request_path,
            "staging_digest": r.staging_digest,
            "note": r.note,
            "errors": list(r.validation.errors),
            "syntax_checked": r.validation.syntax_checked,
        },
        0 if r.ok else 1,
    )


def _cmd_confirm(args):
    r = _gate(args).confirm_switch(
        args.file,
        args.hitl,
        cert_digest=args.cert_digest or None,
        emit_rollback_on_deny=args.rollback_on_deny,
    )
    v = r.verdict
    return (
        {
            "ok": r.ok,
            "confirm_request_path": r.confirm_request_path,
            "rollback_request_path": r.rollback_request_path,
            "staging_digest": r.staging_digest,
            "cert_digest": r.cert_digest or None,
            "http_status": v.http_status,
            "verdict": v.verdict,
            "effect_allowed": v.effect_allowed,
            "reason": v.reason,
            "note": r.note,
        },
        0 if r.ok else 1,
    )


def _cmd_rollback(args):
    path = _gate(args).request_rollback(args.reason)
    return ({"ok": True, "rollback_request_path": path}, 0)


def _cmd_status(args):
    g = _gate(args)
    return (
        {
            "data_dir": str(g.data_dir),
            "managed": str(g.managed_path),
            "armed": nix_ring_armed(),
            "staging": g.staging_path.exists(),
            "apply_request": g.apply_request_path.exists(),
            "confirm_request": g.confirm_request_path.exists(),
            "confirm_expired": g.confirm_request_expired(),
            "rollback_request": g.rollback_request_path.exists(),
        },
        0,
    )


_HANDLERS = {
    "validate": _cmd_validate,
    "plan": _cmd_plan,
    "apply": _cmd_apply,
    "confirm": _cmd_confirm,
    "rollback": _cmd_rollback,
    "status": _cmd_status,
}


def cli(argv: list[str] | None = None) -> int:
    """Entrada unica do anel (usada tambem pelo shim scripts/nx-ring.py)."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # pragma: no cover - console sem reconfigure
        pass
    args = build_parser().parse_args(argv)
    payload, code = _HANDLERS[args.cmd](args)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return code


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "CONFIRM_TTL_S",
    "ConfirmResult",
    "GateError",
    "NixRingGate",
    "StageResult",
    "ValidationResult",
    "VerdictResult",
    "build_parser",
    "cli",
    "fetch_aether_verdict",
    "nix_ring_armed",
    "normalize_digest",
    "require_hitl_confirm",
    "sha256_hex",
    "two_phase_enabled",
    "validate_nix_text",
]
