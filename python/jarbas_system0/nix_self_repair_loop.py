"""Loop fechado de auto-correção Nix (Engrenagem 2 do OPAR, níveis 1–2).

Orquestrador de síntese iterativa acoplado ao :class:`NixRingGate`:

1. **Consulta associativa antes da LLM** — injeta no contexto do sintetizador
   (System-2/Coder) as opções/recibas/módulos recuperados do nsgdb
   (``nix_knowledge_indexer.recall_context``), a allowlist de
   ``ai-managed.nix`` e os anti-patterns anteriores.
2. **Laço de auto-correção contra o compilador** — gera candidato → o gate
   valida (allowlist efetiva + ``nix-instantiate --parse``) → o erro exato
   realimenta o prompt até ``max_attempts``; avaliação semântica opcional
   (``eval-config.nix``/``build-vm``) entra via ``eval_cmd``.
3. **Memória durável** — patch aprovado no staging é registrado como
   ``nix-patch`` (authority 96); promove a 200 (``mark_verified``) somente
   depois de ``build-vm`` + ``switch`` com NOSD_SCORE saudável. Falha final
   vira ``nix-antipattern`` vinculada ao digest do candidato, impedindo o
   gerador de repetir o erro em ciclos futuros.

O loop nunca executa ``nixos-rebuild``: o máximo que atinge é o
``propose_and_stage`` do gate (Fase 1); o ``switch`` continua exigindo o
recibo Ed25519 do HITL (``auth = 255``) — a IA pratica em sandbox e o
hospedeiro só muda com assinatura humana.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from .nix_memory import (
    AUTHORITY_DOCS,
    AUTHORITY_VERIFIED,
    NixMemoryBackend,
    format_hits,
)
from .nix_ring_gate import (
    ALLOW_ATTR_EXACT,
    ALLOW_ATTR_PREFIXES,
    DENY_ATTR_PREFIXES,
    NixRingGate,
    sha256_hex,
)
from .nix_knowledge_indexer import recall_context

DEFAULT_MAX_ATTEMPTS = 3
#: Erros são truncados antes de virarem memória/feedback (o stderr do Nix
#: pode ter megabytes; o padrão do erro cabe em poucas centenas de chars).
MAX_ERROR_CHARS = 600


class Synthesizer(Protocol):
    """Slot Coder do System-2: request JSON-like → texto Nix/JSON."""

    def __call__(self, request: "SynthesisRequest") -> str: ...


@dataclasses.dataclass(frozen=True)
class SynthesisRequest:
    """Entrada do sintetizador — tudo que ele precisa, nada do hospedeiro."""

    need: str
    attempt: int
    context: str
    feedback: str
    allowlist: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class RepairAttempt:
    attempt: int
    ok: bool
    error: str
    candidate_sha256: str


@dataclasses.dataclass(frozen=True)
class RepairResult:
    ok: bool
    need: str
    attempts: int
    candidate: str
    candidate_sha256: str
    stage: Any | None
    history: tuple[RepairAttempt, ...]
    patch_recorded: bool
    anti_pattern_recorded: bool
    note: str


def allowlist_description() -> tuple[str, ...]:
    """Superfície exata que o anel pode declarar (vai no prompt do Coder)."""
    allowed = sorted(ALLOW_ATTR_EXACT) + sorted(
        {p.rstrip(".") + ".*" for p in ALLOW_ATTR_PREFIXES}
    )
    denied = sorted({p.rstrip(".") + ".*" for p in DENY_ATTR_PREFIXES})
    return tuple(
        [
            "candidato = JSON estruturado {packages|kernelModules|firmware|nosd} "
            "OU módulo Nix livre dentro da allowlist",
            "permitidos: " + ", ".join(allowed),
            "negados: " + ", ".join(denied),
        ]
    )


def _error_class(error: str) -> str:
    """Classe de erro do anti-pattern (roteamento do recall futuro)."""
    low = error.lower()
    if "parse failed" in low or "syntax" in low:
        return "syntax"
    if "not allowlisted" in low or "denied path" in low:
        return "allowlist"
    if "no attribute path" in low:
        return "empty"
    if "too large" in low:
        return "size"
    return "eval"


def _tail(text: str, limit: int = MAX_ERROR_CHARS) -> str:
    flat = " ".join(str(text).split())
    if len(flat) <= limit:
        return flat
    return flat[-limit:]


def run_eval_cmd(
    eval_cmd: list[str],
    candidate_path: str,
    *,
    timeout_s: float = 300.0,
) -> tuple[bool, str]:
    """Avaliação semântica opcional (``eval-config.nix``/``build-vm``).

    ``eval_cmd`` é a linha completa, configurada pelo operador no hospedeiro
    (ex.: ``["nix-instantiate", "<nixpkgs/nixos>", "-A", "system",
    "-I", "nixos-config={candidate}"]`` — o placeholder ``{candidate}`` é
    substituído pelo path do staging; sem placeholder o path é anexado ao
    final). Devolve ``(ok, stderr_relevante)``.
    """
    if not eval_cmd:
        return True, ""
    argv = [arg.replace("{candidate}", candidate_path) for arg in eval_cmd]
    if not any("{candidate}" in arg for arg in eval_cmd):
        argv.append(candidate_path)
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"eval_cmd error: {exc}"
    if proc.returncode == 0:
        return True, ""
    err = (proc.stderr or proc.stdout or "").strip()
    return False, _tail(err or f"eval_cmd exited {proc.returncode}")


class NixSelfRepairLoop:
    """Síntese com auto-correção contra o oráculo Nix determinístico."""

    def __init__(
        self,
        backend: NixMemoryBackend,
        gate: NixRingGate | None = None,
        synthesize: Synthesizer | None = None,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        eval_cmd: list[str] | None = None,
        eval_timeout_s: float = 300.0,
        recall_domains: list[str] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.backend = backend
        self.gate = gate if gate is not None else NixRingGate()
        self.synthesize = synthesize
        self.max_attempts = max(1, int(max_attempts))
        self.eval_cmd = list(eval_cmd or [])
        self.eval_timeout_s = eval_timeout_s
        self.recall_domains = list(recall_domains or [])
        self.clock = clock

    # ── contexto (Fase 2 do OPAR: consulta associativa antes da LLM) ─────

    def build_context(self, need: str) -> str:
        context = recall_context(
            self.backend,
            need,
            k=8,
            domains=self.recall_domains or None,
        )
        if not context.strip():
            context = "(nenhum conhecimento indexado para este estímulo)"
        lines = [
            "allowlist do ai-managed.nix:",
            *[f"  {line}" for line in allowlist_description()],
            "conhecimento do nsgdb:",
            context,
        ]
        return "\n".join(lines)

    # ── memória durável ───────────────────────────────────────────────────

    def _need_slug(self, need: str) -> str:
        slug = "".join(
            ch if (ch.isalnum() and ch.isascii()) else "-"
            for ch in need.lower().strip()
        )
        return slug.strip("-")[:48] or "need"

    def record_patch(self, need: str, stage: Any) -> str:
        """Registra o patch staged (authority 96 até o switch confirmar)."""
        key = f"nix-patch/{stage.staging_digest[:16]}"
        text = (
            f"patch staged p/ '{_tail(need, 120)}' "
            f"staging_digest={stage.staging_digest} "
            f"path={stage.staging_path} (verify-required: build-vm + switch)"
        )
        self.backend.remember(
            key,
            text,
            ["nix-patch", f"need/{self._need_slug(need)}"],
            authority=AUTHORITY_DOCS,
        )
        return key

    def mark_verified(self, staging_digest: str) -> bool:
        """Promove o patch a 200 — chamar só após build-vm + switch OK."""
        return self.backend.set_authority(
            f"nix-patch/{staging_digest[:16]}", AUTHORITY_VERIFIED
        )

    def record_negative(self, need: str, candidate: str, error: str) -> str:
        """Memória negativa: erro do avaliador vinculado ao digest do patch."""
        digest = sha256_hex(candidate.encode("utf-8"))
        key = f"nix-antipattern/{digest[:16]}"
        text = (
            f"antipattern {_error_class(error)} p/ '{_tail(need, 120)}' "
            f"candidato_sha256={digest}: {_tail(error)}"
        )
        self.backend.remember(
            key,
            text,
            ["nix-antipattern", f"error/{_error_class(error)}"],
            authority=AUTHORITY_DOCS,
        )
        return key

    # ── o loop fechado ────────────────────────────────────────────────────

    def repair(self, need: str) -> RepairResult:
        """Executa o laço completo para um estímulo e devolve o resultado."""
        if self.synthesize is None:
            raise ValueError("NixSelfRepairLoop.synthesize não configurado")
        context = self.build_context(need)
        history: list[RepairAttempt] = []
        last_error = ""
        candidate = ""
        for attempt in range(1, self.max_attempts + 1):
            request = SynthesisRequest(
                need=need,
                attempt=attempt,
                context=context,
                feedback=_tail(last_error) if last_error else "",
                allowlist=allowlist_description(),
            )
            try:
                candidate = self.synthesize(request)
            except Exception as exc:  # noqa: BLE001 — erro do slot vira feedback
                candidate = ""
                last_error = f"synthesizer raised: {exc}"
                history.append(
                    RepairAttempt(attempt, False, _tail(last_error), "")
                )
                continue
            digest = sha256_hex(candidate.encode("utf-8"))
            # Fase 1 do gate valida (allowlist + --parse) e staging SEM armar
            # o anel: a IA pratica, o request file nunca sai daqui.
            stage = self.gate.propose_and_stage(candidate, arm_ring=False)
            if not stage.ok:
                last_error = "; ".join(stage.validation.errors)
                history.append(RepairAttempt(attempt, False, _tail(last_error), digest))
                continue
            if self.eval_cmd:
                eval_ok, eval_err = run_eval_cmd(
                    self.eval_cmd,
                    stage.staging_path,
                    timeout_s=self.eval_timeout_s,
                )
                if not eval_ok:
                    last_error = eval_err
                    history.append(RepairAttempt(attempt, False, _tail(last_error), digest))
                    continue
            history.append(RepairAttempt(attempt, True, "", digest))
            patch_key = self.record_patch(need, stage)
            return RepairResult(
                ok=True,
                need=need,
                attempts=attempt,
                candidate=candidate,
                candidate_sha256=digest,
                stage=stage,
                history=tuple(history),
                patch_recorded=True,
                anti_pattern_recorded=False,
                note=f"staged ({patch_key}); HITL Ed25519 obrigatório para o switch",
            )
        anti_key = self.record_negative(need, candidate, last_error)
        return RepairResult(
            ok=False,
            need=need,
            attempts=self.max_attempts,
            candidate=candidate,
            candidate_sha256=sha256_hex(candidate.encode("utf-8")),
            stage=None,
            history=tuple(history),
            patch_recorded=False,
            anti_pattern_recorded=True,
            note=f"falha após {self.max_attempts} tentativas ({anti_key})",
        )


# ── CLI ──────────────────────────────────────────────────────────────────────


def build_parser() -> "argparse.ArgumentParser":
    import argparse

    parser = argparse.ArgumentParser(
        prog="jarbas_system0.nix_self_repair_loop",
        description="Loop de síntese Nix com auto-correção contra o gate NX.1.",
    )
    parser.add_argument("--memory-db", default=None, help="fallback JSONL (default $JARBAS_NIX_MEMORY_DB)")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="sintetiza + auto-corrige + stageia")
    run.add_argument("--need", required=True)
    run.add_argument("--synth-cmd", required=True, help="comando: request JSON no stdin → candidato Nix no stdout")
    run.add_argument("--attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    run.add_argument("--eval-cmd", default="", help="linha de eval semântico (placeholder {candidate})")
    promote = sub.add_parser("promote", help="promove patch verificado a 200")
    promote.add_argument("--staging-digest", required=True)
    neg = sub.add_parser("record-rollback", help="memória negativa pós-switch")
    neg.add_argument("--need", default="post-switch rollback")
    neg.add_argument("--staging-digest", default="")
    neg.add_argument("--reason", required=True)
    return parser


def _backend_from(args) -> NixMemoryBackend:
    if args.memory_db:
        from .nix_memory import JsonlNixMemory

        return JsonlNixMemory(Path(args.memory_db))
    return default_backend()


def cli(argv: list[str] | None = None) -> int:
    import argparse
    import os
    import sys

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # pragma: no cover - console sem reconfigure
        pass
    args = build_parser().parse_args(argv)
    backend = _backend_from(args)

    if args.cmd == "run":
        def synth(request: SynthesisRequest) -> str:
            proc = subprocess.run(
                args.synth_cmd,
                input=json.dumps(request.as_dict(), ensure_ascii=False),
                capture_output=True,
                text=True,
                shell=True,  # noqa: S602 — operador configura a linha inteira
                check=False,
                timeout=300,
            )
            if proc.returncode != 0:
                raise RuntimeError(_tail(proc.stderr or f"synth-cmd exited {proc.returncode}"))
            return proc.stdout

        gate = NixRingGate(
            data_dir=Path(os.environ.get("NOSD_DATA_DIR", "/var/lib/nosd")),
            managed_path=Path(os.environ.get("NOSD_AI_MANAGED_PATH", "/var/lib/nosd/ai-managed.nix")),
        )
        loop = NixSelfRepairLoop(
            backend,
            gate=gate,
            synthesize=synth,
            max_attempts=args.attempts,
            eval_cmd=args.eval_cmd.split() if args.eval_cmd else None,
        )
        result = loop.repair(args.need)
        payload = {
            "ok": result.ok,
            "need": result.need,
            "attempts": result.attempts,
            "candidate_sha256": result.candidate_sha256,
            "staging_path": getattr(result.stage, "staging_path", None),
            "staging_digest": getattr(result.stage, "staging_digest", None),
            "history": [dataclasses.asdict(a) for a in result.history],
            "note": result.note,
        }
        code = 0 if result.ok else 1
    elif args.cmd == "promote":
        ok = backend.set_authority(
            f"nix-patch/{args.staging_digest[:16]}", AUTHORITY_VERIFIED
        )
        payload = {"ok": ok, "staging_digest": args.staging_digest, "authority": AUTHORITY_VERIFIED}
        code = 0 if ok else 1
    elif args.cmd == "record-rollback":
        key = NixSelfRepairLoop(backend).record_negative(
            args.need,
            args.staging_digest or "unknown",
            f"rollback pós-switch: {args.reason}",
        )
        payload = {"ok": True, "key": key}
        code = 0
    else:  # pragma: no cover
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return code


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "DEFAULT_MAX_ATTEMPTS",
    "MAX_ERROR_CHARS",
    "RepairAttempt",
    "RepairResult",
    "SynthesisRequest",
    "Synthesizer",
    "NixSelfRepairLoop",
    "allowlist_description",
    "run_eval_cmd",
]
