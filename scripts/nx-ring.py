#!/usr/bin/env python3
"""nx-ring — anel declarativo NixOS do JARBAS (`NX.1`).

O agente (ou um humano) nunca edita `/etc/nixos` à mão. Ele **propõe** um
patch isolado em `ai-managed.nix`; este programa valida o patch contra uma
allowlist estrita, testa numa micro-VM, exige um token HITL de autoridade 255,
instala de forma atômica, fixa a geração anterior (*pin*) e arma um watchdog de
30 s que desfaz o switch se o organismo não voltar saudável.

Subcomandos:

    nx-ring.py validate FILE [--json]
    nx-ring.py plan FILE [--managed PATH] [--json]
    nx-ring.py apply FILE --token TOKEN.json [--dry-run] [--state-dir DIR]
    nx-ring.py guard --check [--state-dir DIR] [--score N]
    nx-ring.py status [--state-dir DIR]

Só biblioteca padrão (Python 3.11+). Nada de `nix` é necessário para validar,
planejar ou simular; quando `nixos-rebuild` não existe, o passo é registrado
como `simulated` no transcript (nunca como se tivesse rodado).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import hmac
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_POSTURE_GUARD = "nx-ring.guard/1"
SCHEMA_HITL = "hitl.card/1"
SCHEMA_TRANSCRIPT = "nx-ring.transcript/1"
AUTHORITY_REQUIRED = 255
GUARD_DEADLINE_S = 30
MIN_SCORE_DEFAULT = 60

# --------------------------------------------------------------------- regras

#: Superfícies que o patch gerenciado pode tocar.
ALLOW_EXACT = {
    "environment.systemPackages",
    "hardware.firmware",
    "boot.kernelModules",
    "jarbas.cortexRing.models",
}
#: Subárvores inteiras permitidas (o serviço que o próprio organismo declara).
ALLOW_PREFIX = ("services.nosd.",)
#: Módulos de kernel que não podem brickar o boot.
NON_CRITICAL_KERNEL_MODULES = frozenset(
    {
        "kvm_intel",
        "kvm_amd",
        "coretemp",
        "nct6775",
        "acpi_cpufreq",
        "thinkpad_acpi",
        "iwlwifi",
        "bluetooth",
    }
)
#: Superfícies proibidas — recusadas com mensagem específica.
DENY_PREFIX = (
    "boot.loader",
    "boot.initrd",
    "boot.supportedFilesystems",
    "fileSystems",
    "networking.",
    "services.openssh",
    "services.xserver",
    "systemd.",
    "users.",
    "security.",
    "nix.",
    "environment.etc",
    "virtualisation.",
    "swapDevices",
)


class NixParseError(Exception):
    """O patch não pertence ao subconjunto aceito da linguagem Nix."""


# ------------------------------------------------------------------- parser


@dataclass(frozen=True)
class NixValue:
    """Valor do subconjunto (sem funções, sem `let`, sem `with`)."""

    kind: str  # attrset | list | string | int | bool | path | pkgref
    value: Any


TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<comment>\#[^\n]*)
  | (?P<string>"(?:[^"\\$]|\\.)*")
  | (?P<lbrace>\{)
  | (?P<rbrace>\})
  | (?P<lbracket>\[)
  | (?P<rbracket>\])
  | (?P<semi>;)
  | (?P<eq>=)
  | (?P<ellipsis>\.\.\.)
  | (?P<path>(?:\./|/)[A-Za-z0-9_./+-]*)
  | (?P<dot>\.)
  | (?P<colon>:)
  | (?P<comma>,)
  | (?P<int>\d+)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_'\-]*)
  | (?P<other>.)
    """,
    re.VERBOSE,
)


def tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m:
            raise NixParseError(f"token inválido na posição {pos}")
        pos = m.end()
        kind = m.lastgroup or ""
        if kind in ("ws", "comment"):
            continue
        token = m.group()
        if kind == "other":
            raise NixParseError(f"caractere fora do subconjunto: {token!r}")
        if kind == "string" and "${" in token:
            raise NixParseError("interpolação de string não é aceita em ai-managed.nix")
        if token == "...":
            tokens.append(("ellipsis", token))
        else:
            tokens.append((kind, token))
    return tokens


class Parser:
    def __init__(self, tokens: list[tuple[str, str]]):
        self.tokens = tokens
        self.i = 0

    # -- utilidades ---------------------------------------------------
    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def next(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise NixParseError("fim inesperado do arquivo")
        self.i += 1
        return tok

    def expect(self, kind: str) -> str:
        tok = self.next()
        if tok[0] != kind:
            raise NixParseError(f"esperava {kind}, veio {tok[1]!r}")
        return tok[1]

    # -- gramática ----------------------------------------------------
    def module(self) -> NixValue:
        """`{ args }: expr` ou `expr`."""
        if self.peek() and self.peek()[0] == "lbrace":
            end = self._matching_brace(self.i)
            after = self.tokens[end + 1] if end + 1 < len(self.tokens) else None
            if after and after[0] == "colon":
                self.i = end + 2  # consome cabeçalho e ':'
        value = self.expr()
        if self.peek() is not None:
            raise NixParseError(f"sobrou conteúdo: {self.peek()[1]!r}")
        return value

    def _matching_brace(self, start: int) -> int:
        depth = 0
        for idx in range(start, len(self.tokens)):
            kind = self.tokens[idx][0]
            if kind == "lbrace":
                depth += 1
            elif kind == "rbrace":
                depth -= 1
                if depth == 0:
                    return idx
        raise NixParseError("chave não fechada")

    def expr(self) -> NixValue:
        tok = self.peek()
        if tok is None:
            raise NixParseError("expressão vazia")
        kind, text = tok
        if kind == "lbrace":
            return self.attrset()
        if kind == "lbracket":
            return self.list_value()
        if kind == "string":
            self.next()
            return NixValue("string", text[1:-1])
        if kind == "int":
            self.next()
            return NixValue("int", int(text))
        if kind == "path":
            self.next()
            return NixValue("path", text)
        if kind == "ident":
            if text == "rec":
                self.next()
                return self.attrset()
            if text in ("true", "false"):
                self.next()
                return NixValue("bool", text == "true")
            if text == "pkgs":
                self.next()
                self.expect("dot")
                name = self.expect("ident")
                return NixValue("pkgref", name)
            raise NixParseError(f"identificador não aceito: {text!r}")
        raise NixParseError(f"expressão não aceita: {text!r}")

    def attrset(self) -> NixValue:
        self.expect("lbrace")
        pairs: list[tuple[str, NixValue]] = []
        while True:
            tok = self.peek()
            if tok is None:
                raise NixParseError("attrset não fechado")
            if tok[0] == "rbrace":
                self.next()
                return NixValue("attrset", pairs)
            name = self.attr_name()
            self.expect("eq")
            value = self.expr()
            self.expect("semi")
            pairs.append((name, value))

    def attr_name(self) -> str:
        parts = [self._name_part()]
        while self.peek() and self.peek()[0] == "dot":
            self.next()
            parts.append(self._name_part())
        return ".".join(parts)

    def _name_part(self) -> str:
        """Nome de atributo: identificador ou string (`fileSystems."/"`)."""
        tok = self.next()
        if tok[0] == "ident":
            return tok[1]
        if tok[0] == "string":
            return tok[1][1:-1]
        raise NixParseError(f"esperava nome de atributo, veio {tok[1]!r}")

    def list_value(self) -> NixValue:
        self.expect("lbracket")
        items: list[NixValue] = []
        while True:
            tok = self.peek()
            if tok is None:
                raise NixParseError("lista não fechada")
            if tok[0] == "rbracket":
                self.next()
                return NixValue("list", items)
            items.append(self.expr())


def parse_module(text: str) -> NixValue:
    return Parser(tokenize(text)).module()


def flatten(value: NixValue, prefix: str = "") -> dict[str, NixValue]:
    """Achata attrsets aninhados em caminhos pontuados."""
    out: dict[str, NixValue] = {}
    if value.kind != "attrset":
        raise NixParseError("o módulo precisa ser um attrset")
    for name, child in value.value:
        path = f"{prefix}{name}"
        if child.kind == "attrset":
            out.update(flatten(child, path + "."))
        else:
            out[path] = child
    return out


# ---------------------------------------------------------------- validação


@dataclass
class Finding:
    rule: str
    path: str
    detail: str


@dataclass
class ValidationReport:
    ok: bool
    paths: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "paths": self.paths,
            "findings": [f.__dict__ for f in self.findings],
        }


def _deny_rule(path: str) -> str | None:
    for prefix in DENY_PREFIX:
        if path == prefix.rstrip(".") or path.startswith(prefix):
            return f"proibido: {prefix}"
    return None


def _allow_rule(path: str) -> bool:
    if path in ALLOW_EXACT:
        return True
    return any(path.startswith(prefix) for prefix in ALLOW_PREFIX)


def validate_paths(flat: dict[str, NixValue]) -> ValidationReport:
    findings: list[Finding] = []
    for path, value in flat.items():
        deny = _deny_rule(path)
        if deny is not None:
            findings.append(Finding("denylist", path, deny))
            continue
        if not _allow_rule(path):
            findings.append(Finding("allowlist", path, "fora da allowlist do anel"))
            continue
        if path == "environment.systemPackages":
            findings.extend(_check_pkg_list(path, value))
        elif path == "hardware.firmware":
            findings.extend(_check_pkg_list(path, value))
        elif path == "jarbas.cortexRing.models":
            findings.extend(_check_path_list(path, value))
        elif path == "boot.kernelModules":
            findings.extend(_check_kernel_modules(path, value))
    return ValidationReport(
        ok=not findings, paths=sorted(flat), findings=findings
    )


def _check_pkg_list(path: str, value: NixValue) -> list[Finding]:
    if value.kind != "list":
        return [Finding("shape", path, "precisa ser uma lista")]
    bad = [
        item.value
        for item in value.value
        if item.kind not in ("pkgref", "string")
    ]
    if bad:
        return [Finding("shape", path, f"itens não são pacotes: {bad!r}")]
    return []


def _check_path_list(path: str, value: NixValue) -> list[Finding]:
    if value.kind != "list":
        return [Finding("shape", path, "precisa ser uma lista de caminhos")]
    bad = [item.value for item in value.value if item.kind != "path"]
    if bad:
        return [Finding("shape", path, f"itens não são caminhos: {bad!r}")]
    return []


def _check_kernel_modules(path: str, value: NixValue) -> list[Finding]:
    if value.kind != "list":
        return [Finding("shape", path, "precisa ser uma lista")]
    findings: list[Finding] = []
    for item in value.value:
        if item.kind != "string":
            findings.append(
                Finding("kernel_module", path, f"módulo não é string: {item.value!r}")
            )
        elif item.value not in NON_CRITICAL_KERNEL_MODULES:
            findings.append(
                Finding(
                    "kernel_module",
                    path,
                    f"módulo fora da lista não-crítica: {item.value}",
                )
            )
    return findings


def validate_file(path: Path) -> ValidationReport:
    try:
        flat = flatten(parse_module(path.read_text(encoding="utf-8")))
    except NixParseError as err:
        return ValidationReport(
            ok=False, findings=[Finding("parse", str(path), str(err))]
        )
    return validate_paths(flat)


# ------------------------------------------------------------- infraestrutura


def state_dir_from(args: argparse.Namespace) -> Path:
    raw = (
        getattr(args, "state_dir", None)
        or os.environ.get("NX_RING_STATE_DIR")
        or "/var/lib/nosd"
    )
    return Path(raw)


def managed_from(args: argparse.Namespace) -> Path:
    return Path(
        getattr(args, "managed", None)
        or os.environ.get("NX_RING_MANAGED")
        or "/etc/nixos/ai-managed.nix"
    )


def transcript(state: Path, stage: str, ok: bool, **detail: Any) -> dict[str, Any]:
    entry = {
        "schema": SCHEMA_TRANSCRIPT,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "stage": stage,
        "ok": ok,
        **{k: v for k, v in detail.items() if v is not None},
    }
    state.mkdir(parents=True, exist_ok=True)
    with (state / "transcript.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def which(cmd: str) -> str | None:
    return shutil.which(cmd)


def unified_diff(old: str, new: str, path: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hitl_card(patch: str, diff: str, report: ValidationReport) -> dict[str, Any]:
    return {
        "schema": SCHEMA_HITL,
        "authority_required": AUTHORITY_REQUIRED,
        "digest": digest_of(patch),
        "diff": diff,
        "valid": report.ok,
        "paths": report.paths,
        "findings": [f.__dict__ for f in report.findings],
    }


def check_token(
    token_path: Path | None, digest: str, allow_unsigned: bool
) -> tuple[bool, str]:
    if token_path is None:
        return False, "hitl_required"
    try:
        doc = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return False, f"token ilegível: {err}"
    if doc.get("authority") != AUTHORITY_REQUIRED:
        return False, "authority diferente de 255"
    if doc.get("digest") != digest:
        return False, "digest do token não casa com o patch"
    key = os.environ.get("NX_RING_HITL_KEY")
    if key:
        want = hmac.new(key.encode("utf-8"), digest.encode("utf-8"), hashlib.sha256)
        if not hmac.compare_digest(str(doc.get("hmac", "")), want.hexdigest()):
            return False, "hmac inválido"
    elif not allow_unsigned:
        return False, "token sem assinatura (defina NX_RING_HITL_KEY ou --allow-unsigned-hitl)"
    return True, "ok"


# -------------------------------------------------------------- S0 snapshot


def default_s0_path() -> Path:
    raw = os.environ.get("AETHER_S0_PATH")
    if raw:
        return Path(raw)
    shared = os.environ.get("AETHER_S0_DIR")
    if shared:
        return Path(shared) / "aether_s0.bin"
    shm = Path("/dev/shm")
    base = shm if shm.is_dir() else Path(os.environ.get("TEMP", "/tmp"))
    return base / "aether_s0.bin"


def read_s0(path: Path | None = None) -> dict[str, Any] | None:
    """Valida o frame de 80 B do contrato `S0Snapshot v1` (espelho em Python)."""
    path = path or default_s0_path()
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) != 80 or raw[0:4] != b"AES0":
        return None
    if struct.unpack_from("<H", raw, 4)[0] != 1:
        return None
    if struct.unpack_from("<H", raw, 6)[0] != 80:
        return None
    want = struct.unpack_from("<I", raw, 76)[0]
    if (zlib.crc32(raw[:76]) & 0xFFFFFFFF) != want:
        return None
    tiers = list(raw[33:37])
    if tiers != [96, 120, 128, 200]:
        return None
    niche_role = raw[37]
    if niche_role > 2:
        return None
    return {
        "tick": struct.unpack_from("<Q", raw, 8)[0],
        "free_energy": struct.unpack_from("<f", raw, 20)[0],
        "contradictions": struct.unpack_from("<I", raw, 28)[0],
        "flow_regime": raw[32],
        "niche_role": niche_role,
        "flags": struct.unpack_from("<H", raw, 38)[0],
        "source": str(path),
    }


# ------------------------------------------------------------------ pipeline


@dataclass
class ApplyResult:
    exit_code: int
    applied: bool
    rolled_back: bool
    entries: list[dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "rolled_back": self.rolled_back,
            "entries": self.entries,
        }


def _pin_previous(state: Path, managed: Path) -> str | None:
    if not managed.exists():
        return None
    pins = state / "pins"
    pins.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    dest = pins / f"previous-{stamp}.nix"
    shutil.copy2(managed, dest)
    return str(dest)


def _install_atomic(staged: Path, managed: Path) -> None:
    managed.parent.mkdir(parents=True, exist_ok=True)
    tmp = managed.with_name(managed.name + ".tmp")
    shutil.copyfile(staged, tmp)
    os.replace(tmp, managed)


def _rollback(state: Path, managed: Path, previous: str | None) -> str:
    if previous and Path(previous).exists():
        shutil.copyfile(previous, managed)
        return f"restaurado de {previous}"
    if managed.exists():
        managed.unlink()
        return "arquivo gerenciado removido (não havia geração anterior)"
    return "nada a desfazer"


def apply_patch(args: argparse.Namespace) -> ApplyResult:
    state = state_dir_from(args)
    managed = managed_from(args)
    staging = state / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    source = Path(args.file)
    patch = source.read_text(encoding="utf-8")
    staged = staging / "ai-managed.nix"

    # 1) validação
    report = validate_file(source)
    entries.append(
        transcript(state, "validate", report.ok, findings=[f.__dict__ for f in report.findings])
    )
    if not report.ok:
        return ApplyResult(2, False, False, entries)
    shutil.copyfile(source, staged)

    # 2) micro-VM (build-vm) — simulado quando não há nix neste host
    nixos_rebuild = which("nixos-rebuild")
    build_ok = True
    if args.simulate_fail == "build_vm":
        build_ok = False
        mode = "injected_failure"
    elif nixos_rebuild is None or args.dry_run:
        mode = "simulated"
    else:
        mode = "executed"
        cmd = [
            nixos_rebuild,
            "build-vm",
            "--flake",
            os.environ.get("NX_RING_FLAKE", "/etc/nixos#nixos"),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)
        build_ok = proc.returncode == 0
        entries.append(
            transcript(state, "build_vm_cmd", build_ok, cmd=" ".join(cmd), rc=proc.returncode)
        )
    entries.append(transcript(state, "build_vm", build_ok, mode=mode))
    if not build_ok:
        return ApplyResult(4, False, False, entries)

    # 3) HITL
    digest = digest_of(patch)
    token_ok, reason = check_token(
        Path(args.token) if args.token else None, digest, args.allow_unsigned_hitl
    )
    entries.append(transcript(state, "hitl", token_ok, reason=reason, digest=digest))
    if not token_ok:
        return ApplyResult(3, False, False, entries)

    # 4) instalação atômica + pin
    previous = _pin_previous(state, managed)
    if args.simulate_fail == "install":
        entries.append(transcript(state, "install", False, mode="injected_failure"))
        return ApplyResult(4, False, False, entries)
    if args.dry_run:
        entries.append(transcript(state, "install", True, mode="simulated", previous=previous))
    else:
        _install_atomic(staged, managed)
        entries.append(transcript(state, "install", True, mode="executed", previous=previous))

    # 5) switch
    switch_ok = True
    if args.simulate_fail == "switch":
        switch_ok = False
        mode = "injected_failure"
    elif nixos_rebuild is None or args.dry_run:
        mode = "simulated"
    else:
        mode = "executed"
        cmd = [
            nixos_rebuild,
            "switch",
            "--flake",
            os.environ.get("NX_RING_FLAKE", "/etc/nixos#nixos"),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)
        switch_ok = proc.returncode == 0
        entries.append(
            transcript(state, "switch_cmd", switch_ok, cmd=" ".join(cmd), rc=proc.returncode)
        )
    entries.append(transcript(state, "switch", switch_ok, mode=mode))
    if not switch_ok:
        detail = _rollback(state, managed, previous)
        entries.append(transcript(state, "rollback", True, detail=detail))
        return ApplyResult(4, False, True, entries)

    # 6) arma o watchdog de 30 s
    armed = {
        "digest": digest,
        "armed_at": int(time.time()),
        "deadline_s": GUARD_DEADLINE_S,
        "previous": previous,
        "managed": str(managed),
        "dry_run": bool(args.dry_run),
    }
    (state / "armed.json").write_text(json.dumps(armed, indent=2), encoding="utf-8")
    entries.append(transcript(state, "arm", True, deadline_s=GUARD_DEADLINE_S))
    return ApplyResult(0, True, False, entries)


def guard_check(args: argparse.Namespace) -> dict[str, Any]:
    state = state_dir_from(args)
    managed = managed_from(args)
    armed_path = state / "armed.json"
    if not armed_path.exists():
        return {"schema": SCHEMA_POSTURE_GUARD, "mode": "idle", "ok": True}
    armed = json.loads(armed_path.read_text(encoding="utf-8"))
    if args.score is not None:
        score = args.score
    elif os.environ.get("NOSD_SCORE"):
        score = int(os.environ["NOSD_SCORE"])
    else:
        score = None
    frame = read_s0()
    degraded = (
        score is None
        or score < args.min_score
        or frame is None
        or frame["contradictions"] >= 3
        or (frame["flags"] & 0x1) != 0
    )
    if not degraded:
        return {
            "schema": SCHEMA_POSTURE_GUARD,
            "mode": "armed",
            "ok": True,
            "score": score,
            "tick": frame["tick"],
            "summary": "saudável dentro da janela de 30 s",
        }
    detail = _rollback(state, managed, armed.get("previous"))
    transcript(state, "guard_rollback", True, detail=detail, score=score, s0=frame is not None)
    armed_path.unlink(missing_ok=True)
    return {
        "schema": SCHEMA_POSTURE_GUARD,
        "mode": "rolled_back",
        "ok": True,
        "score": score,
        "reason": "degradado" if score is not None and score < args.min_score else "sem prova",
        "detail": detail,
    }


# ---------------------------------------------------------------------- CLI


def cmd_validate(args: argparse.Namespace) -> int:
    report = validate_file(Path(args.file))
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    elif report.ok:
        print(f"ok: {args.file} ({len(report.paths)} caminhos)")
    else:
        for finding in report.findings:
            print(f"REJEITADO [{finding.rule}] {finding.path}: {finding.detail}")
    return 0 if report.ok else 2


def cmd_plan(args: argparse.Namespace) -> int:
    source = Path(args.file)
    patch = source.read_text(encoding="utf-8")
    report = validate_file(source)
    managed = managed_from(args)
    old = managed.read_text(encoding="utf-8") if managed.exists() else ""
    diff = unified_diff(old, patch, str(managed))
    card = hitl_card(patch, diff, report)
    if args.json:
        print(json.dumps(card, indent=2))
    else:
        print(f"autoridade exigida: {card['authority_required']}")
        print(f"digest: {card['digest']}")
        print(f"validado: {card['valid']}")
        print(diff or "(sem diferença)")
    return 0 if report.ok else 2


def cmd_apply(args: argparse.Namespace) -> int:
    result = apply_patch(args)
    print(json.dumps(result.as_dict(), indent=2))
    return result.exit_code


def cmd_guard(args: argparse.Namespace) -> int:
    print(json.dumps(guard_check(args), indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    state = state_dir_from(args)
    armed = state / "armed.json"
    print(
        json.dumps(
            {
                "state_dir": str(state),
                "armed": json.loads(armed.read_text(encoding="utf-8"))
                if armed.exists()
                else None,
                "s0": read_s0(),
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="anel declarativo NixOS do JARBAS (NX.1)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="valida o patch contra a allowlist")
    v.add_argument("file")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_validate)

    p = sub.add_parser("plan", help="emite o HitlCard (diff + digest)")
    p.add_argument("file")
    p.add_argument("--managed")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_plan)

    a = sub.add_parser("apply", help="staging -> build-vm -> HITL -> switch -> guard")
    a.add_argument("file")
    a.add_argument("--token")
    a.add_argument("--managed")
    a.add_argument("--state-dir")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--allow-unsigned-hitl", action="store_true")
    a.add_argument(
        "--simulate-fail",
        choices=("", "build_vm", "install", "switch"),
        default="",
        help="injeção de falha para o gate (nunca usar em produção)",
    )
    a.set_defaults(func=cmd_apply)

    g = sub.add_parser("guard", help="watchdog pós-switch")
    g.add_argument("--check", action="store_true", required=True)
    g.add_argument("--state-dir")
    g.add_argument("--managed")
    g.add_argument("--score", type=int)
    g.add_argument("--min-score", type=int, default=MIN_SCORE_DEFAULT)
    g.set_defaults(func=cmd_guard)

    s = sub.add_parser("status", help="estado atual do anel")
    s.add_argument("--state-dir")
    s.set_defaults(func=cmd_status)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
