"""Gates de runtime do System-0 (stdlib ``unittest``, sem pytest).

Cobre o que o leitor passivo não cobria: postura/identidade do AETHER
decidindo (1) efeito de ferramenta, (2) orçamento de inferência e
(3) interrupção proativa — com ``fail-closed`` quando falta frame e sem
``last-write-wins`` na borda.

Roda com::

    PYTHONPATH=OpenJarvis/src python -m unittest discover -s OpenJarvis/tests/system0
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import os
import tempfile
import unittest
from pathlib import Path

from jarbas_system0.system0 import (  # noqa: E402
    FLAG_DEGRADED_LOCKED,
    GovernorState,
    S0Snapshot,
    System0Reader,
    System0View,
)
from jarbas_system0.system0_gates import (  # noqa: E402
    MODE_ENFORCE,
    MODE_OFF,
    MODE_SHADOW,
    THROTTLE_MAX_TOKENS,
    TIER_IRREVERSIBLE,
    TIER_READ_ONLY,
    TIER_REVERSIBLE,
    System0Gate,
    classify_tier,
    evaluate_inference,
    evaluate_tool,
    should_suppress_notifications,
)
from jarbas_system0.tests._oj_shims import (  # noqa: E402
    AetherEngine,
    BaseTool,
    ToolCall,
    ToolExecutor,
    ToolSpec,
    _system0_gate,
)


# ---------------------------------------------------------------- fixtures


def _s0(
    tick: int = 5,
    *,
    flow_regime: int = 0,
    contradictions: int = 0,
    self_field_err: float = 0.0,
    free_energy: float = 0.05,
    flags: int = 0,
) -> S0Snapshot:
    return S0Snapshot(
        tick=tick,
        r_order=0.9,
        free_energy=free_energy,
        self_field_err=self_field_err,
        contradictions=contradictions,
        flow_regime=flow_regime,
        flags=flags,
    )


def _state(identity: float = 0.93, period_us: int = 81) -> GovernorState:
    return GovernorState(
        coherence_r=0.9,
        identity_confidence=identity,
        free_energy=0.05,
        flow_regime=0,
        niche_role=0,
        lan_peers=0,
        cycle_us=81,
        period_us=period_us,
    )


class Frames:
    """Diretório temporário com os dois frames publicados."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.s0_path = self.dir / "aether_s0.bin"
        self.state_path = self.dir / "aether_state.bin"

    def publish(self, s0: S0Snapshot | None, state: GovernorState | None) -> None:
        if s0 is not None:
            self.s0_path.write_bytes(s0.encode())
        if state is not None:
            self.state_path.write_bytes(state.encode())

    def reader(self) -> System0Reader:
        return System0Reader(s0_path=self.s0_path, state_path=self.state_path)

    def view(self, s0: S0Snapshot | None, state: GovernorState | None) -> System0View:
        self.publish(s0, state)
        return self.reader().read()

    def gate(self, s0: S0Snapshot | None, state: GovernorState | None, **kwargs) -> System0Gate:
        self.publish(s0, state)
        kwargs.setdefault("mode", MODE_ENFORCE)
        return System0Gate(reader=self.reader(), **kwargs)

    def close(self) -> None:
        self._tmp.cleanup()


class FakeVerdictClient:
    def __init__(self, verdict: str | None) -> None:
        self._verdict = verdict
        self.calls = 0

    def verdict(self, **kwargs: object) -> dict[str, object] | None:
        self.calls += 1
        if self._verdict is None:
            return None
        return {"verdict": self._verdict, "effect_allowed": self._verdict == "Act"}


class FakeBaseline:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def list_models(self) -> list[str]:
        return ["fake-model"]

    def generate(self, messages: object, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {"content": "baseline", "usage": {}, "metadata": {}}


class CountingTool(BaseTool):
    def __init__(self, name: str) -> None:
        self.calls = 0
        self._name = name

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self._name, description="test tool")

    def execute(self, **params: object) -> object:
        self.calls += 1
        raise AssertionError("tool bloqueada não deveria executar")


# ---------------------------------------------------------------- tiers


class ToolTierTests(unittest.TestCase):
    def test_tiers_conhecidos(self) -> None:
        self.assertEqual(classify_tier("file_read"), TIER_READ_ONLY)
        self.assertEqual(classify_tier("file_write"), TIER_REVERSIBLE)
        self.assertEqual(classify_tier("shell_exec"), TIER_IRREVERSIBLE)

    def test_desconhecida_e_irreversivel_por_omissao(self) -> None:
        self.assertEqual(classify_tier("tool_que_nao_existe"), TIER_IRREVERSIBLE)

    def test_tier_declarado_vence_o_mapa(self) -> None:
        self.assertEqual(classify_tier("shell_exec", TIER_READ_ONLY), TIER_READ_ONLY)


# ---------------------------------------------------------------- fail-closed


class FailClosedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.frames = Frames()

    def tearDown(self) -> None:
        self.frames.close()

    def test_sem_frame_bloqueia_efeito(self) -> None:
        view = self.frames.view(None, None)
        self.assertIsNone(view.posture)
        self.assertFalse(view.allows_effects)
        self.assertEqual(view.admission, "quarantine")
        self.assertFalse(evaluate_tool("file_write", view).allowed)
        self.assertEqual(evaluate_tool("file_write", view).reason, "posture_missing")
        shell = evaluate_tool("shell_exec", view)
        self.assertFalse(shell.allowed)
        self.assertEqual(shell.reason, "posture_missing")
        # leitura local serve para diagnosticar a ausência
        self.assertTrue(evaluate_tool("file_read", view).allowed)

    def test_frame_corrompido_nao_vira_saudavel(self) -> None:
        self.frames.publish(_s0(), _state())
        raw = bytearray(self.frames.s0_path.read_bytes())
        raw[16] ^= 0xFF  # r_order adulterado, CRC intacto
        self.frames.s0_path.write_bytes(bytes(raw))
        view = self.frames.reader().read()
        self.assertIsNotNone(view.error)
        self.assertIsNone(view.posture)
        self.assertFalse(view.allows_effects)
        self.assertFalse(evaluate_tool("file_write", view).allowed)

    def test_identity_alert_bloqueia_ate_leitura(self) -> None:
        view = self.frames.view(_s0(), _state(identity=0.2))
        self.assertEqual(view.posture, "IdentityAlert")
        self.assertTrue(view.identity_alert)
        for tool in ("file_read", "file_write", "shell_exec"):
            decision = evaluate_tool(tool, view)
            self.assertFalse(decision.allowed, tool)
            self.assertEqual(decision.reason, "identity_alert", tool)

    def test_degraded_locked_bloqueia_tudo(self) -> None:
        view = self.frames.view(_s0(flags=FLAG_DEGRADED_LOCKED), _state())
        self.assertEqual(view.posture, "DegradedLocked")
        for tool in ("file_read", "file_write", "shell_exec"):
            self.assertFalse(evaluate_tool(tool, view).allowed, tool)


# ---------------------------------------------------------------- DeepFocus


class DeepFocusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.frames = Frames()
        self.view = self.frames.view(_s0(flow_regime=1), _state())
        self.gate = self.frames.gate(_s0(flow_regime=1), _state())

    def tearDown(self) -> None:
        self.frames.close()

    def test_leitura_liberada_e_efeito_liberado(self) -> None:
        self.assertEqual(self.view.posture, "DeepFocus")
        self.assertTrue(self.view.allows_effects)
        self.assertTrue(evaluate_tool("file_read", self.view).allowed)
        self.assertTrue(evaluate_tool("file_write", self.view).allowed)

    def test_notificacao_suprimida_e_enfileirada(self) -> None:
        self.assertTrue(should_suppress_notifications(self.view, "normal"))
        self.assertFalse(should_suppress_notifications(self.view, "urgent"))
        self.assertFalse(self.gate.should_notify("normal"))
        entry = self.gate.defer("resumo diário")
        self.assertEqual(entry["posture"], "DeepFocus")
        self.assertEqual([e["content"] for e in self.gate.flush()], ["resumo diário"])
        self.assertEqual(self.gate.deferred, [])

    def test_urgente_nunca_e_suprimido(self) -> None:
        self.assertTrue(self.gate.should_notify("urgent"))


# ---------------------------------------------------------------- veredito


class VerdictGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.frames = Frames()
        self.frames.publish(_s0(), _state())

    def tearDown(self) -> None:
        self.frames.close()

    def test_act_libera_reversivel(self) -> None:
        client = FakeVerdictClient("Act")
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_ENFORCE,
                           verdict_client=client, require_verdict=True)
        decision = gate.check_tool("file_write")
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.verdict, "Act")
        self.assertEqual(client.calls, 1)

    def test_cite_bloqueia_reversivel(self) -> None:
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_ENFORCE,
                           verdict_client=FakeVerdictClient("Cite"),
                           require_verdict=True)
        decision = gate.check_tool("file_write")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "verdict_not_act")
        self.assertEqual(decision.verdict, "Cite")

    def test_veredito_indisponivel_falha_fechado(self) -> None:
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_ENFORCE,
                           verdict_client=FakeVerdictClient(None),
                           require_verdict=True)
        self.assertEqual(gate.check_tool("file_write").reason, "verdict_missing")

    def test_veredito_nao_bloqueia_irreversivel_por_engano(self) -> None:
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_ENFORCE,
                           verdict_client=FakeVerdictClient("Act"),
                           require_verdict=False)
        decision = gate.check_tool("shell_exec")
        self.assertFalse(decision.allowed)
        self.assertTrue(decision.requires_hitl)

    def test_shadow_registra_sem_bloquear(self) -> None:
        self.frames.publish(_s0(flags=FLAG_DEGRADED_LOCKED), _state())
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_SHADOW)
        decision = gate.check_tool("file_write")
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.enforced)


class GateFailClosedTests(unittest.TestCase):
    """V-10/A2.3d: gate fechado e política local antes da rede."""

    def setUp(self) -> None:
        self.frames = Frames()
        self.frames.publish(_s0(), _state())

    def tearDown(self) -> None:
        self.frames.close()

    def test_enforce_sem_cliente_nega_reversivel(self) -> None:
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_ENFORCE)
        decision = gate.check_tool("file_write")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "verdict_client_missing")

    def test_politica_local_nega_antes_da_rede(self) -> None:
        client = FakeVerdictClient("Act")
        gate = System0Gate(
            reader=self.frames.reader(), mode=MODE_ENFORCE, verdict_client=client
        )
        view = self.frames.view(_s0(), _state(identity=0.2))
        decision = gate.check_tool("file_write", view=view)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "identity_alert")
        self.assertEqual(client.calls, 0, "negação local não paga HTTP")

    def test_act_sem_effect_allowed_nao_libera(self) -> None:
        view = self.frames.view(_s0(), _state())
        decision = evaluate_tool(
            "file_write", view, verdict={"verdict": "Act"}, verdict_required=True
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "verdict_untrusted")

    def test_modo_off_nao_aplica_politica(self) -> None:
        gate = System0Gate(reader=self.frames.reader(), mode=MODE_OFF)
        admission = gate.check_inference()
        self.assertTrue(admission.allowed)
        self.assertEqual(admission.mode, "off")
        self.assertTrue(gate.check_tool("file_write").allowed)


# ---------------------------------------------------------------- inferência


class InferenceBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.frames = Frames()

    def tearDown(self) -> None:
        self.frames.close()

    def test_allow_nominal(self) -> None:
        view = self.frames.view(_s0(), _state())
        admission = evaluate_inference(view)
        self.assertTrue(admission.allowed)
        self.assertIsNone(admission.max_tokens_cap)

    def test_throttle_reduz_teto(self) -> None:
        view = self.frames.view(_s0(contradictions=1), _state())
        admission = evaluate_inference(view)
        self.assertTrue(admission.allowed)
        self.assertEqual(admission.mode, "throttle")
        self.assertEqual(admission.max_tokens_cap, THROTTLE_MAX_TOKENS)

    def test_quarantine_suspende(self) -> None:
        view = self.frames.view(_s0(contradictions=2), _state())
        admission = evaluate_inference(view)
        self.assertFalse(admission.allowed)
        self.assertEqual(admission.mode, "quarantine")

    def test_sem_frame_suspende(self) -> None:
        admission = evaluate_inference(self.frames.view(None, None))
        self.assertFalse(admission.allowed)
        self.assertEqual(admission.reason, "posture_missing")

    def test_engine_quarantine_nao_chama_baseline(self) -> None:
        gate = self.frames.gate(None, None)
        engine = AetherEngine(url="http://127.0.0.1:9", timeout=0.1, system0=gate)
        baseline = FakeBaseline()
        engine._baseline_engine = baseline  # type: ignore[attr-defined]
        result = engine.generate(
            [{"role": "user", "content": "qual o fato?"}], model="aether-local"
        )
        self.assertEqual(baseline.calls, [])
        meta = result["metadata"]["aether"]
        self.assertTrue(meta["governed"])
        self.assertEqual(meta["admission"], "quarantine")
        self.assertIn("suspendeu", result["content"])

    def test_engine_throttle_limita_max_tokens(self) -> None:
        gate = self.frames.gate(_s0(contradictions=1), _state())
        engine = AetherEngine(url="http://127.0.0.1:9", timeout=0.1, system0=gate)
        baseline = FakeBaseline()
        engine._baseline_engine = baseline  # type: ignore[attr-defined]
        engine._ask_aether = lambda query: {"action": "abstain"}  # type: ignore[method-assign]
        engine.generate(
            [{"role": "user", "content": "resuma"}], model="aether-local", max_tokens=1024
        )
        self.assertEqual(len(baseline.calls), 1)
        self.assertEqual(baseline.calls[0]["max_tokens"], THROTTLE_MAX_TOKENS)


# ---------------------------------------------------------------- executor


class ExecutorGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.frames = Frames()

    def tearDown(self) -> None:
        self.frames.close()

    def _executor(self, gate: System0Gate, tool: CountingTool) -> ToolExecutor:
        return ToolExecutor(
            [tool], bus=None, boundary_guard=None, system0_gate=gate
        )

    def test_alerta_bloqueia_tool_antes_de_executar(self) -> None:
        gate = self.frames.gate(_s0(), _state(identity=0.2))
        tool = CountingTool("file_write")
        result = self._executor(gate, tool).execute(
            ToolCall(id="1", name="file_write", arguments="{}")
        )
        self.assertFalse(result.success)
        self.assertIn("system0", result.content)
        self.assertIn("identity_alert", result.content)
        self.assertEqual(tool.calls, 0)

    def test_degradado_bloqueia_ate_leitura(self) -> None:
        gate = self.frames.gate(_s0(flags=FLAG_DEGRADED_LOCKED), _state())
        tool = CountingTool("file_read")
        result = self._executor(gate, tool).execute(
            ToolCall(id="2", name="file_read", arguments="{}")
        )
        self.assertFalse(result.success)
        self.assertEqual(tool.calls, 0)

    def test_irreversivel_exige_hitl(self) -> None:
        gate = self.frames.gate(_s0(), _state())
        tool = CountingTool("shell_exec")
        result = self._executor(gate, tool).execute(
            ToolCall(id="3", name="shell_exec", arguments="{}")
        )
        self.assertFalse(result.success)
        self.assertIn("hitl_required=True", result.content)


# ---------------------------------------------------------------- proativo


class ProactiveGateTests(unittest.TestCase):
    def setUp(self) -> None:
        import os

        self.frames = Frames()
        self.frames.publish(_s0(flow_regime=1), _state())
        self._old_dir = os.environ.get("AETHER_S0_DIR")
        self._old_mode = os.environ.get("OPENJARVIS_SYSTEM0_MODE")
        os.environ["AETHER_S0_DIR"] = str(self.frames.dir)
        os.environ.pop("AETHER_S0_PATH", None)
        os.environ.pop("AETHER_STATE_PATH", None)
        os.environ["OPENJARVIS_SYSTEM0_MODE"] = "enforce"
        from jarbas_system0.system0_gates import reset_default_gate

        reset_default_gate()

    def tearDown(self) -> None:
        import os

        from jarbas_system0.system0_gates import reset_default_gate

        reset_default_gate()
        if self._old_dir is None:
            os.environ.pop("AETHER_S0_DIR", None)
        else:
            os.environ["AETHER_S0_DIR"] = self._old_dir
        if self._old_mode is None:
            os.environ.pop("OPENJARVIS_SYSTEM0_MODE", None)
        else:
            os.environ["OPENJARVIS_SYSTEM0_MODE"] = self._old_mode
        self.frames.close()

    def test_gate_do_processo_le_o_diretorio_configurado(self) -> None:
        gate = _system0_gate()
        self.assertIsNotNone(gate)
        self.assertEqual(gate.view().posture, "DeepFocus")
        self.assertFalse(gate.should_notify("normal"))


class AetherVerdictFailClosedAuditTest(unittest.TestCase):
    """Auditoria 2026-11-30 (B-09/B-12)."""

    def test_verdict_com_ok_false_nao_vira_evidencia(self) -> None:
        from unittest import mock

        from jarbas_system0.nix_ring_gate import VerdictResult
        from jarbas_system0.system0_gates import AetherVerdictClient

        forged = VerdictResult(
            False,
            200,
            "Act",
            True,
            {"verdict": "Act", "effect_allowed": True},
            "invalid_or_missing_receipt_mac",
        )
        with mock.patch(
            "jarbas_system0.system0_gates.fetch_aether_verdict", return_value=forged
        ):
            client = AetherVerdictClient(base_url="http://127.0.0.1:8100")
            self.assertIsNone(client.verdict(cert_digest="00" * 32))

    def test_gate_tem_default_enforce(self) -> None:
        from jarbas_system0.system0_gates import System0Gate

        gate = System0Gate()
        self.assertEqual(gate.mode, MODE_ENFORCE)


if __name__ == "__main__":
    unittest.main()
