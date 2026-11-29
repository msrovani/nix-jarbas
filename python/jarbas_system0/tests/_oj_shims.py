"""Shims mínimos das interfaces OpenJarvis usadas pelos testes de runtime.

Estes shims existem apenas para permitir que a suíte de gates do System-0 rode
de forma autônoma dentro de nix-jarbas (stdlib), sem depender do pacote
openjarvis. Eles implementam somente o comportamento exercitado pelos testes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(slots=True)
class ToolResult:
    tool_call_id: str
    content: str
    success: bool = True


@dataclass
class ToolSpec:
    name: str
    description: str = ""
    parameters: Dict[str, Any] = field(default_factory=dict)


class BaseTool:
    @property
    def spec(self) -> ToolSpec:
        raise NotImplementedError

    def execute(self, **params: object) -> Any:
        raise NotImplementedError


class ToolExecutor:
    """Executor mínimo: checa o gate System-0 antes de executar a tool."""

    def __init__(self, tools: List[BaseTool], bus=None, boundary_guard=None, system0_gate=None):
        self._tools = {t.spec.name: t for t in tools}
        self._gate = system0_gate

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(tool_call_id=call.id, content=f"unknown tool {call.name}", success=False)
        gate = self._gate
        if gate is not None:
            decision = gate.check_tool(call.name)
            if not decision.allowed:
                return ToolResult(
                    tool_call_id=call.id,
                    content=(
                        f"system0 blocked tool={call.name} reason={decision.reason} "
                        f"hitl_required={decision.requires_hitl}"
                    ),
                    success=False,
                )
        try:
            out = tool.execute()
            return ToolResult(tool_call_id=call.id, content=str(out), success=True)
        except Exception as exc:  # pragma: no cover - defensive
            return ToolResult(tool_call_id=call.id, content=str(exc), success=False)


class AetherEngine:
    """Shim mínimo: aplica gate System-0 ao orçamento de inferência."""

    def __init__(self, url: str | None = None, *, timeout: float = 20.0, system0: Any = None, **_kw):
        self._url = url
        self._timeout = timeout
        self._system0 = system0
        self._baseline_engine: Any = None

    def _ask_aether(self, query: str) -> Dict[str, Any] | None:
        return None

    def generate(self, messages: Any, *, model: str = "", max_tokens: int | None = None, **kwargs: Any) -> Dict[str, Any]:
        gate = self._system0
        admission = gate.check_inference() if gate is not None else None
        if admission is not None and not admission.allowed:
            return {
                "content": "aether suspendeu inferência por admissão/quarentena",
                "usage": {},
                "metadata": {
                    "aether": {
                        "governed": True,
                        "admission": admission.mode,
                        "reason": admission.reason,
                    }
                },
            }
        cap = admission.max_tokens_cap if admission is not None else None
        effective_max = max_tokens if cap is None else (cap if max_tokens is None else min(max_tokens, cap))
        baseline = self._baseline_engine
        if baseline is None:
            return {"content": "", "usage": {}, "metadata": {"aether": {"governed": False}}}
        kw = dict(kwargs)
        if effective_max is not None:
            kw["max_tokens"] = effective_max
        return baseline.generate(messages, model=model, **kw)


def _system0_gate():
    from jarbas_system0.system0_gates import default_gate

    return default_gate()
