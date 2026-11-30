"""Máquina de estados de primeiro boot / retomada do JARBAS.

Usada tanto no live USB (`jarvis-live`) quanto no sistema instalado em disco.
A lógica é stdlib-only para poder rodar no alvo NixOS e nos testes do repo.
"""

from .state import BootDecision, BootMode, BootState, decide_boot, load_state, save_state_atomic

__all__ = [
    "BootDecision",
    "BootMode",
    "BootState",
    "decide_boot",
    "load_state",
    "save_state_atomic",
]
