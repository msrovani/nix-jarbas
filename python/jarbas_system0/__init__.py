"""jarbas_system0 — System-0 (propriocepção AETHER) + gates, autônomo (stdlib)."""

from .system0 import System0Reader, System0View, read_system0
from .system0_gates import System0Gate, AetherVerdictClient
from .runtime_bridge import JarbasRuntimeBridge

__all__ = [
    "System0Reader",
    "System0View",
    "read_system0",
    "System0Gate",
    "AetherVerdictClient",
    "JarbasRuntimeBridge",
]

