"""NX.1 two-phase Nix ring gate — control plane for nix-jarbas.

AUTORIDADE ÚNICA do anel NX.1 (2026-11-29): este módulo é o **único produtor
autorizado** de ``nix-{apply,confirm,rollback}.request`` em ``/var/lib/nosd``,
e ``nix/modules/cortex-nix-ring.nix`` é o **único consumidor privilegiado**
(``nosd-nix-apply``/``nosd-nix-rollback`` + watchers ``systemd.path``).
``module/cortex-nix-ring.nix`` é apenas re-export e ``scripts/nx-ring.py`` é um
shim de CLI que delega para cá: nenhum deles carrega lógica própria.

Porta a arquitetura two-phase do NiX-AIOS (request files + path units +
helper root) e acopla o veredito AETHER ``POST /v1/aether/verdict``
(commits f1cc5cf → 48eb123) como barreira fail-closed antes da Fase 2
(switch). Quando ``AETHER_HITL_TOKEN`` está no ambiente, o recibo
``receipt_mac`` devolvido pela borda é conferido por HMAC antes de qualquer
escrita: sem recibo válido o ``nix-confirm.request`` não sai.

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
import hmac
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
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

#: Prefixo da string canônica assinada pela borda (``aether`` 48eb123).
RECEIPT_SCHEMA = "aether.receipt/1"
#: Motivo devolvido quando o recibo falta ou não confere com o canônico.
RECEIPT_MISMATCH_REASON = "invalid_or_missing_receipt_mac"
#: Motivo devolvido quando o recibo é exigido e não há segredo para conferir.
RECEIPT_SECRET_MISSING_REASON = "receipt_secret_unavailable"

# Auditoria 2026-11-30 (B-03/B-06): rollback e confirm ganham nonce de
# single-use. O nonce do confirm viaja no request file; o helper root mantém
# um ledger root-only em /run/lock/jarbas-nix e recusa replay. O rollback é
# assinado com o mesmo segredo HMAC do recibo AETHER, mas com schema próprio
# (a borda não emite veredito para rollback).
ROLLBACK_SCHEMA = "jarbas.rollback/1"
CONFIRM_NONCE_BYTES = 16

# Recibo v2: assinatura Ed25519 com chave HUMANA separada do token do agente.
# `AETHER_HITL_PUBLIC_KEY` aponta para a chave pública PEM; quando configurado,
# um `Act` sem `receipt_sig` verificável é recusado (o v1/HMAC continua válido
# como compatibilidade quando nenhuma chave pública é configurada).
RECEIPT_V2_SCHEMA = "aether.receipt/2"
HITL_PUBLIC_KEY_ENV = "AETHER_HITL_PUBLIC_KEY"
OPENSSL_BIN_ENV = "JARBAS_OPENSSL_BIN"


def rollback_canonical_string(
    *,
    ts: int,
    cert_digest: str,
    staging_digest: str,
    reason: str,
    nonce: str,
) -> str:
    """String canônica assinada pelo gate para ``nix-rollback.request``."""
    safe_reason = str(reason).replace("|", "/").replace("\n", " ").strip()[:128]
    return "|".join(
        (
            ROLLBACK_SCHEMA,
            str(int(ts)),
            str(cert_digest),
            str(staging_digest),
            safe_reason,
            str(nonce),
        )
    )


def sign_rollback(canonical: str, secret: str) -> str:
    """HMAC-SHA256 do rollback; ``''`` quando não há segredo configurado."""
    if not secret:
        return ""
    return hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()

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
    receipt_mac: str | None = None
    verdict_tick: int | None = None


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


def verify_receipt_v2_bindings(payload: dict[str, Any], canonical: str) -> bool:
    """O canônico v2 não pode divergir dos campos ecoados na resposta."""
    parts = canonical.split("|")
    if len(parts) != 10 or parts[0] != RECEIPT_V2_SCHEMA:
        return False
    try:
        expected = (
            str(int(payload["tick"])),
            str(payload["posture"]),
            str(payload["cert_digest"]).strip().lower(),
            "none" if payload.get("artifact_digest") is None else str(payload["artifact_digest"]).strip().lower(),
            str(payload["verdict"]),
            "true" if payload.get("effect_allowed") is True else "false",
        )
    except (KeyError, TypeError, ValueError):
        return False
    actual = (parts[1], parts[2], parts[3], parts[4], parts[5], parts[6])
    # `authority` é assinado e tem de ser 255; `ts`/`nonce` não são ecoados,
    # mas o helper root os confere contra o request file.
    return actual == expected and parts[7] == "255" and all(parts[8:10])


def verify_receipt_signature(payload: dict[str, Any]) -> bool:
    """Verifica Ed25519 do recibo v2 com chave pública configurada.

    Sem `AETHER_HITL_PUBLIC_KEY` a checagem fica desligada (modo legado v1).
    """
    pubkey = os.environ.get(HITL_PUBLIC_KEY_ENV, "").strip()
    if not pubkey:
        return True  # compatibilidade: sem chave pública, vale o HMAC v1
    if payload.get("receipt_schema") != RECEIPT_V2_SCHEMA:
        return False
    sig = payload.get("receipt_sig")
    canonical = payload.get("receipt_canonical")
    if (
        not isinstance(sig, str)
        or not isinstance(canonical, str)
        or not verify_receipt_v2_bindings(payload, canonical)
    ):
        return False
    try:
        signature = bytes.fromhex(sig.strip())
    except ValueError:
        return False
    openssl = os.environ.get(OPENSSL_BIN_ENV, "openssl")
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "canonical.bin"
        sigfile = Path(tmp) / "canonical.sig"
        data.write_bytes(canonical.encode("utf-8"))
        sigfile.write_bytes(signature)
        try:
            result = subprocess.run(
                [
                    openssl, "pkeyutl", "-verify", "-rawin",
                    "-pubin", "-inkey", pubkey,
                    "-in", str(data), "-sigfile", str(sigfile),
                ],
                capture_output=True,
                check=False,
            )
        except OSError:
            return False
        return result.returncode == 0


def receipt_canonical_string(payload: dict[str, Any]) -> str:
    """Reproduz a string canônica assinada pelo AETHER (``48eb123``).

    ``aether.receipt/1|<tick>|<posture>|<cert_digest>|<artifact_digest|none>|<verdict>|<effect_allowed>``

    Usa **os campos ecoados** na resposta — é exatamente o que o servidor
    assinou. Campo obrigatório ausente/nulo levanta ``ValueError``: nunca se
    inventa valor para a conta bater.
    """
    # v2: o servidor já devolve o canônico exato que assinou. Reusá-lo evita
    # divergência de formatação; as amarrações são conferidas separadamente.
    if payload.get("receipt_schema") == RECEIPT_V2_SCHEMA:
        canonical = payload.get("receipt_canonical")
        if (
            isinstance(canonical, str)
            and verify_receipt_v2_bindings(payload, canonical)
        ):
            return canonical
        raise ValueError("receipt_canonical v2 ausente ou divergente dos campos ecoados")
    for name in ("tick", "posture", "cert_digest", "verdict"):
        if name not in payload:
            raise ValueError(f"resposta do AETHER sem {name}")
    tick = payload["tick"]
    posture = payload["posture"]
    cert = payload["cert_digest"]
    verdict = payload["verdict"]
    if tick is None or posture is None or cert is None or verdict is None:
        raise ValueError("resposta do AETHER com tick/posture/cert_digest/verdict nulos")
    artifact = payload.get("artifact_digest")
    artifact_text = "none" if artifact is None else str(artifact).strip().lower()
    effect_text = "true" if payload.get("effect_allowed") else "false"
    return "|".join(
        (
            RECEIPT_SCHEMA,
            str(int(tick)),
            str(posture),
            str(cert).strip().lower(),
            artifact_text,
            str(verdict),
            effect_text,
        )
    )


def receipt_canonical_v1_string(payload: dict[str, Any]) -> str:
    """Canônico v1 (7 campos) — é o que ``receipt_mac`` assina."""
    tick = payload["tick"]
    if tick is None or payload.get("posture") is None or payload.get("cert_digest") is None:
        raise ValueError("resposta do AETHER sem tick/posture/cert_digest")
    artifact = payload.get("artifact_digest")
    return "|".join(
        (
            RECEIPT_SCHEMA,
            str(int(tick)),
            str(payload["posture"]),
            str(payload["cert_digest"]).strip().lower(),
            "none" if artifact is None else str(artifact).strip().lower(),
            str(payload["verdict"]),
            "true" if payload.get("effect_allowed") is True else "false",
        )
    )


def verify_receipt_mac(payload: dict[str, Any], secret: str) -> bool:
    """Confere o ``receipt_mac`` recomputando o HMAC do canônico v1.

    Chave vazia nunca valida (a borda não emite HMAC de chave vazia) e a
    comparação é em tempo constante.
    """
    if not secret:
        return False
    provided = payload.get("receipt_mac")
    if not isinstance(provided, str) or not provided.strip():
        return False
    try:
        canonical = receipt_canonical_v1_string(payload)
    except (TypeError, ValueError, KeyError):
        return False
    expected = hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, provided.strip().lower())


def receipt_secret_from_env(
    *, hitl_token: str = "", required: bool = False
) -> str | None:
    """Segredo do recibo, na ordem: ``AETHER_RECEIPT_SECRET`` → ``AETHER_HITL_TOKEN``.

    O AETHER assina com o segredo HITL que já conhece, então o cliente usa o
    token que precisa enviar em ``x-aether-hitl``. Com ``required`` e nenhum
    segredo no ambiente, cai no ``hitl_token`` recebido do chamador; sem nada, a
    verificação fica desligada (compatível com borda anterior ao ``48eb123``).
    """
    for name in ("AETHER_RECEIPT_SECRET", "AETHER_HITL_TOKEN"):
        raw = os.environ.get(name)
        if raw is not None and raw.strip():
            return raw.strip()
    if required and hitl_token and hitl_token.strip():
        return hitl_token.strip()
    return None


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def receipt_mac_required() -> bool:
    """Exige ``receipt_mac`` quando o anel está armado e em two-phase (V-09).

    ``NOSD_NIX_REQUIRE_RECEIPT_MAC`` sobrepõe explicitamente; o default deixa
    de ser "desligado" justamente no caminho perigoso (``NOSD_NIX_RING=1`` +
    ``NOSD_NIX_TWO_PHASE=1``).
    """
    return _env_bool(
        "NOSD_NIX_REQUIRE_RECEIPT_MAC",
        nix_ring_armed() and two_phase_enabled(),
    )


def nix_ring_armed() -> bool:
    return _env_bool("NOSD_NIX_RING", False)


def two_phase_enabled() -> bool:
    return _env_bool("NOSD_NIX_TWO_PHASE", True)


def require_hitl_confirm() -> bool:
    return _env_bool("NOSD_NIX_REQUIRE_HITL", True)


def _fsync_dir(directory: Path) -> None:
    """``fsync`` do diretório (best-effort; não existe no Windows)."""
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path: Path, content: str) -> None:
    """Escrita atômica com tmp único + ``fsync`` + ``os.replace``.

    O tmp fixo (``path.tmp``) deixava dois produtores intercalarem no mesmo
    inode (JSON truncado) ou um renomear o tmp do outro. Aqui o nome é único,
    o conteúdo é ``fsync``-ado antes do replace e falha de I/O vira
    :class:`GateError` tipado, nunca traceback cru.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise GateError(f"falha ao gravar {path}: {exc}") from exc
    _fsync_dir(path.parent)


#: Alias histórico (o gate sempre chamou ``_atomic_write``).
_atomic_write = atomic_write_text


def _now() -> int:
    return int(time.time())


#: Tamanho máximo de uma proposta (nix ou JSON).
MAX_PROPOSAL_BYTES = 256 * 1024

_IDENT_START = frozenset(string.ascii_letters + "_")
_IDENT_CHARS = frozenset(string.ascii_letters + string.digits + "_'-")
_MAX_PATH_SEGMENTS = 16


def _strip_comment(line: str) -> str:
    """Remove ``#...`` fora de strings Nix (comentário não é atributo)."""
    out: list[str] = []
    in_string = False
    escaped = False
    for ch in line:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == "#":
            break
        if ch == '"':
            in_string = True
        out.append(ch)
    return "".join(out)


def _logical_lines(text: str) -> list[str]:
    """Linhas sem comentário, com continuações ``foo`` + ``.bar`` unidas."""
    merged: list[str] = []
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if not line:
            continue
        if merged and line.lstrip().startswith("."):
            merged[-1] = merged[-1].rstrip() + line.strip()
        else:
            merged.append(line)
    return merged


def _find_assignment(line: str) -> int | None:
    """Índice do ``=`` de atribuição (ignora ``==``/``<=`` e ``=`` em string)."""
    in_string = False
    escaped = False
    for index, ch in enumerate(line):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch != "=":
            continue
        before = line[index - 1] if index else ""
        after = line[index + 1] if index + 1 < len(line) else ""
        if before in "=!<>" or after == "=":
            continue
        return index
    return None


def _split_path(lhs: str) -> list[str] | None:
    """Divide ``a.b."c".d`` em segmentos; ``None`` se não for caminho Nix."""
    segments: list[str] = []
    buf: list[str] = []
    in_string = False
    escaped = False
    for ch in lhs:
        if in_string:
            if escaped:
                escaped = False
                buf.append(ch)
            elif ch == "\\":
                escaped = True
                buf.append(ch)
            elif ch == '"':
                in_string = False
            else:
                buf.append(ch)
            continue
        if ch == '"':
            if buf:
                return None
            in_string = True
            continue
        if ch == ".":
            segments.append("".join(buf).strip())
            buf = []
            continue
        if ch.isspace():
            continue
        buf.append(ch)
    if in_string:
        return None
    segments.append("".join(buf).strip())
    if len(segments) > _MAX_PATH_SEGMENTS:
        return None
    for segment in segments:
        if not segment:
            return None
        if segment[0] not in _IDENT_START:
            return None
        if any(ch not in _IDENT_CHARS for ch in segment):
            return None
    return segments


def _extract_attr_paths(text: str) -> list[str]:
    """Caminhos de atributo do texto (linear, sem regex/backtracking)."""
    paths: list[str] = []
    for line in _logical_lines(text):
        index = _find_assignment(line)
        if index is None:
            continue
        lhs = line[:index]
        # Em ``{ ... }: { a.b = 1; }`` o caminho começa depois do último
        # delimitador de escopo — não no começo da linha.
        cut = max(lhs.rfind("{"), lhs.rfind("}"), lhs.rfind(";"))
        if cut != -1:
            lhs = lhs[cut + 1 :]
        segments = _split_path(lhs.strip())
        if segments:
            paths.append(".".join(segments))
    return paths


def _classify_path(path: str) -> str:
    """``denied``, ``allowed`` ou ``unlisted`` — allowlist efetiva (não no-op)."""
    for deny in DENY_ATTR_PREFIXES:
        base = deny.rstrip(".")
        if path == base or path.startswith(base + "."):
            return "denied"
    if path in ALLOW_ATTR_EXACT:
        return "allowed"
    for prefix in ALLOW_ATTR_PREFIXES:
        if path == prefix.rstrip(".") or path.startswith(prefix):
            return "allowed"
    return "unlisted"


PROPOSAL_KEYS = frozenset({"packages", "kernelModules", "firmware", "nosd"})


def _valid_kernel_module(value: str) -> bool:
    segments = _split_path(value)
    return bool(segments) and len(segments) == 1


def parse_proposal_json(text: str) -> dict[str, Any] | None:
    """Interpreta proposta **JSON estruturada** (D1=A) ou devolve ``None``.

    O anel só precisa declarar pacotes, módulos de kernel, firmware e o
    subconjunto ``services.nosd``. Aceitar um programa Nix livre e tentar
    provar por regex que ele não faz mais nada é impossível; um schema pequeno
    com tipos estritos torna ``system.activationScripts`` inexprimível por
    construção. ``None`` = o texto não é JSON (segue o caminho Nix validado).
    """
    stripped = text.strip()
    if not stripped.startswith("{"):
        return None
    try:
        raw = json.loads(stripped)
    except (TypeError, ValueError):
        return None
    if not isinstance(raw, dict):
        raise ValueError("proposta JSON deve ser um objeto")
    unknown = sorted(set(raw) - PROPOSAL_KEYS)
    if unknown:
        raise ValueError(f"chaves não suportadas na proposta: {', '.join(unknown)}")
    spec: dict[str, Any] = {"nosd": {}}
    for key in ("packages", "kernelModules", "firmware"):
        value = raw.get(key, [])
        if not isinstance(value, list):
            raise ValueError(f"{key} deve ser uma lista de string")
        items: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{key} contém item que não é string")
            expr = item.strip()
            if key == "kernelModules":
                if not _valid_kernel_module(expr):
                    raise ValueError(f"{key}: módulo inválido {expr!r}")
            elif not _split_path(expr):
                raise ValueError(f"{key}: expressão Nix inválida {expr!r}")
            items.append(expr)
        spec[key] = items
    nosd = raw.get("nosd", {})
    if not isinstance(nosd, dict):
        raise ValueError("nosd deve ser um objeto")
    unknown_nosd = sorted(set(nosd) - {"enable"})
    if unknown_nosd:
        raise ValueError(f"nosd: chaves não suportadas: {', '.join(unknown_nosd)}")
    enable = nosd.get("enable", True)
    if not isinstance(enable, bool):
        # ``"false"`` (string) não é booleano: recusa, não coage.
        raise ValueError("nosd.enable deve ser booleano")
    spec["nosd"] = {"enable": enable}
    return spec


def render_proposal(spec: dict[str, Any]) -> str:
    """Renderiza a proposta JSON com template fixo (nenhum Nix do usuário)."""
    lines = ["{ lib, pkgs, ... }:", "{"]
    lines.append("  environment.systemPackages = with pkgs; [")
    lines.extend(f"    {pkg}" for pkg in spec.get("packages") or [])
    lines.append("  ];")
    modules = spec.get("kernelModules") or []
    if modules:
        lines.append("  boot.kernelModules = [")
        lines.extend(f'    "{module}"' for module in modules)
        lines.append("  ];")
    firmware = spec.get("firmware") or []
    if firmware:
        lines.append("  hardware.firmware = [")
        lines.extend(f"    {pkg}" for pkg in firmware)
        lines.append("  ];")
    if (spec.get("nosd") or {}).get("enable", True):
        lines.append("  services.nosd.enable = true;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def validate_nix_text(text: str, *, parse_cmd: str | None = "nix-instantiate") -> ValidationResult:
    """Valida a superfície que o anel pode escrever.

    A allowlist é **efetiva**: caminho fora dela é erro (antes era ``_ = allowed``
    e a única barreira era uma denylist textual contornável). A extração é
    linear — sem regex com backtracking —, ignora comentários e une linhas de
    continuação, então o falso positivo de comentário e o falso negativo
    multilinha deixam de existir.
    """
    errors: list[str] = []
    t = text.strip()
    if not t:
        return ValidationResult(False, ("empty nix text",))
    if len(t.encode("utf-8")) > MAX_PROPOSAL_BYTES:
        return ValidationResult(
            False, (f"nix text too large (>{MAX_PROPOSAL_BYTES} bytes)",)
        )
    if "{" not in t or "}" not in t:
        errors.append("expected nix attrset/module braces")
    flat = "\n".join(_logical_lines(t)).lower()
    if "nixos-rebuild" in flat and "switch" in flat:
        errors.append("staging must not embed nixos-rebuild switch")
    if "activationscripts" in flat:
        errors.append("denied attribute/path present: system.activationScripts")

    paths = _extract_attr_paths(t)
    if not paths:
        errors.append("no attribute path found in proposal")
    for path in paths:
        verdict = _classify_path(path)
        if verdict == "denied":
            errors.append(f"denied path: {path}")
        elif verdict == "unlisted":
            errors.append(f"attribute not allowlisted: {path}")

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
                    errors.append(
                        f"nix-instantiate --parse failed: {(err[0] if err else 'unknown')}"
                    )
            except Exception as exc:  # pragma: no cover - defensive
                syntax_checked = True
                syntax_ok = False
                errors.append(f"nix-instantiate --parse error: {exc}")

    return ValidationResult(
        ok=not errors,
        errors=tuple(dict.fromkeys(errors)),
        syntax_checked=syntax_checked,
        syntax_ok=syntax_ok,
    )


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
    receipt_secret: str | None = None,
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

    Com ``receipt_secret`` (o ``AETHER_HITL_TOKEN`` da borda, ``48eb123``), um
    ``Act`` só vale se o ``receipt_mac`` recomputado sobre os campos ecoados
    conferir; recibo ausente ou divergente recusa o veredito. Como o canônico
    assina ``artifact_digest`` e ``cert_digest``, o recibo também prova que a
    borda viu o mesmo conteúdo e o mesmo certificado que enviamos.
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

    raw_verdict = raw.get("verdict")
    verdict = raw_verdict if isinstance(raw_verdict, str) else None
    http_status = int(status) if status is not None else None
    if raw_verdict is not None and verdict is None:
        return VerdictResult(
            False, http_status, None, None, raw, "verdict deve ser string"
        )
    effect_allowed = raw.get("effect_allowed")
    if effect_allowed is not None and not isinstance(effect_allowed, bool):
        # ``bool("false")`` é True: o contrato exige booleano, não coerção.
        return VerdictResult(
            False, http_status, verdict, None, raw, "effect_allowed deve ser booleano"
        )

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
        if receipt_secret and not verify_receipt_mac(raw, receipt_secret):
            return VerdictResult(
                False,
                http_status,
                verdict,
                effect_allowed,
                raw,
                RECEIPT_MISMATCH_REASON,
            )
        if not verify_receipt_signature(raw):
            return VerdictResult(
                False,
                http_status,
                verdict,
                effect_allowed,
                raw,
                "invalid_or_missing_hitl_signature",
            )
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
    #: Recusa ``Act`` sem ``receipt_mac`` verificável, mesmo com segredo implícito.
    require_receipt_mac: bool = field(default_factory=receipt_mac_required)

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
        try:
            spec = parse_proposal_json(nix_text)
        except ValueError as exc:
            validation = ValidationResult(False, (str(exc),))
            return StageResult(
                False,
                str(self.staging_path),
                None,
                sha256_hex(nix_text.encode("utf-8")),
                validation,
                "validation failed",
            )
        # Proposta JSON é renderizada por template fixo; Nix livre só passa
        # pela allowlist efetiva (nunca é executado nem avaliado como programa).
        candidate = render_proposal(spec) if spec is not None else nix_text
        validation = validate_nix_text(candidate, parse_cmd=self.parse_cmd)
        if not validation.ok:
            return StageResult(
                False,
                str(self.staging_path),
                None,
                sha256_hex(candidate.encode("utf-8")),
                validation,
                "validation failed",
            )

        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write(self.staging_path, candidate)
            # Digest do arquivo (não do texto): o que o helper hasheia é o byte
            # que está no disco, e normalização de newline não pode divergir.
            staging_digest = sha256_hex(self.staging_path.read_bytes())
        except GateError as exc:
            return StageResult(
                False, str(self.staging_path), None, "", validation, f"write failed: {exc}"
            )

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
        try:
            _atomic_write(self.apply_request_path, body)
        except GateError as exc:
            return StageResult(
                False, str(self.staging_path), None, staging_digest, validation,
                f"write failed: {exc}",
            )
        return StageResult(True, str(self.staging_path), str(self.apply_request_path), staging_digest, validation, "staging written; nix-apply.request armed for phase 1")

    def confirm_switch(
        self,
        staged_path: str | Path | None = None,
        hitl_token: str = "",
        *,
        cert_digest: str | None = None,
        receipt_secret: str | None = None,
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

        ``receipt_secret`` é o segredo HITL do recibo; sem argumento usa
        ``AETHER_HITL_TOKEN`` do ambiente. Havendo segredo, o ``receipt_mac``
        do ``Act`` é conferido por HMAC e um recibo ausente/divergente recusa
        antes de qualquer escrita (``invalid_or_missing_receipt_mac``).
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
        required = self.require_receipt_mac or receipt_mac_required()
        secret = (
            receipt_secret
            if receipt_secret is not None
            else receipt_secret_from_env(hitl_token=hitl_token, required=required)
        )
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

        if required and not secret:
            # Exigir recibo e não ter segredo é insolúvel: recusa antes da rede.
            vr = VerdictResult(False, None, None, None, None, RECEIPT_SECRET_MISSING_REASON)
            rb = self._maybe_rollback(
                emit_rollback_on_deny, staging_digest, cert_text, RECEIPT_SECRET_MISSING_REASON
            )
            return ConfirmResult(
                False,
                None,
                rb,
                staging_digest,
                cert_text,
                vr,
                "recibo obrigatório sem segredo para conferir; nada enviado",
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
            receipt_secret=secret,
            timeout_s=self.verdict_timeout_s,
            opener=self.opener,
        )
        if not vr.ok:
            rb = self._maybe_rollback(emit_rollback_on_deny, staging_digest, cert_text, vr.reason)
            return ConfirmResult(False, None, rb, staging_digest, cert_text, vr, "verdict denied; nix-confirm.request not written")

        raw = vr.raw if isinstance(vr.raw, dict) else {}
        tick = raw.get("tick")
        mac = raw.get("receipt_mac")
        # B-06: nonce de single-use. O helper root registra o hash do recibo
        # num ledger root-only e recusa o segundo uso do mesmo confirm.
        lines = [f"ts={_now()}", f"nonce={secrets.token_hex(CONFIRM_NONCE_BYTES)}"]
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
        # Trilha de auditoria: o quadro do S0 e o recibo que a borda emitiu.
        if tick is not None:
            lines.append(f"verdict_tick={int(tick)}")
        if isinstance(mac, str) and mac:
            lines.append(f"receipt_mac={mac}")
            try:
                # O helper root recomputa o HMAC sobre esta string canônica;
                # sem ela o recibo não é verificável por quem tem privilégio.
                lines.append(f"receipt_canonical={receipt_canonical_string(raw)}")
                schema = raw.get("receipt_schema")
                if isinstance(schema, str) and schema:
                    lines.append(f"receipt_schema={schema}")
                    # HMAC v1 e assinatura v2 usam canônicos diferentes.
                    try:
                        lines.append(
                            f"receipt_canonical_v1={receipt_canonical_v1_string(raw)}"
                        )
                    except (TypeError, ValueError, KeyError):
                        pass
                if raw.get("posture") is not None:
                    lines.append(f"posture={raw['posture']}")
                sig = raw.get("receipt_sig")
                if isinstance(sig, str) and sig:
                    lines.append(f"receipt_sig={sig}")
            except (TypeError, ValueError):
                pass
        try:
            _atomic_write(self.confirm_request_path, "\n".join(lines) + "\n")
        except GateError as exc:
            vr = VerdictResult(
                False,
                vr.http_status,
                vr.verdict,
                vr.effect_allowed,
                vr.raw,
                f"confirm write failed: {exc}",
            )
            return ConfirmResult(
                False, None, None, staging_digest, cert_text, vr,
                "nix-confirm.request write failed",
            )
        return ConfirmResult(
            True,
            str(self.confirm_request_path),
            None,
            staging_digest,
            cert_text,
            vr,
            "nix-confirm.request written",
            receipt_mac=str(mac) if isinstance(mac, str) and mac else None,
            verdict_tick=int(tick) if tick is not None else None,
        )

    def request_rollback(
        self,
        reason: str = "manual",
        *,
        cert_digest: str = "",
        staging_digest: str = "",
    ) -> str:
        """Grava ``nix-rollback.request`` (única porta de rollback do anel)."""
        # B-03: rollback só é confiável quando emitido pelo gate. O helper
        # exige MAC sobre TODOS os campos (inclusive ts/nonce) e consome o
        # nonce uma única vez; `touch` manual passa a ser recusado.
        ts = _now()
        nonce = secrets.token_hex(CONFIRM_NONCE_BYTES)
        safe_reason = str(reason).replace("|", "/").replace("\n", " ").strip()[:128]
        canonical = rollback_canonical_string(
            ts=ts,
            cert_digest=cert_digest,
            staging_digest=staging_digest,
            reason=safe_reason,
            nonce=nonce,
        )
        secret = receipt_secret_from_env()
        mac = sign_rollback(canonical, secret)
        lines = [
            f"ts={ts}",
            f"reason={safe_reason}",
            f"cert_digest={cert_digest}",
            f"nonce={nonce}",
            f"rollback_canonical={canonical}",
            f"rollback_mac={mac}",
        ]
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
        try:
            return self.request_rollback(
                reason, cert_digest=cert_digest, staging_digest=staging_digest
            )
        except GateError:
            # Falha de I/O no rollback não pode mascarar a recusa original.
            return None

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
        # B-06: timestamp futuro é replay/erro de relógio — nunca é válido.
        return age < 0 or age > self.confirm_ttl_s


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
    try:
        payload, code = _HANDLERS[args.cmd](args)
    except GateError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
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
    "MAX_PROPOSAL_BYTES",
    "NixRingGate",
    "RECEIPT_MISMATCH_REASON",
    "RECEIPT_SCHEMA",
    "RECEIPT_SECRET_MISSING_REASON",
    "ROLLBACK_SCHEMA",
    "StageResult",
    "ValidationResult",
    "VerdictResult",
    "build_parser",
    "cli",
    "fetch_aether_verdict",
    "nix_ring_armed",
    "atomic_write_text",
    "parse_proposal_json",
    "normalize_digest",
    "receipt_canonical_string",
    "receipt_mac_required",
    "receipt_secret_from_env",
    "render_proposal",
    "require_hitl_confirm",
    "rollback_canonical_string",
    "sign_rollback",
    "sha256_hex",
    "two_phase_enabled",
    "validate_nix_text",
    "verify_receipt_mac",
]
