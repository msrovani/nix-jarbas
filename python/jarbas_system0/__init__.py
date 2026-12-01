"""jarbas_system0 — System-0 (propriocepção AETHER) + gates, autônomo (stdlib)."""

from .system0 import System0Reader, System0View, read_system0
from .system0_gates import System0Gate, AetherVerdictClient
from .runtime_bridge import JarbasRuntimeBridge
from .nix_memory import (
    AUTHORITY_DOCS,
    AUTHORITY_VERIFIED,
    JsonlNixMemory,
    NsgdbNixMemory,
    NixMemoryBackend,
)
from .nix_knowledge_indexer import (
    index_modules,
    index_options_json,
    locate_options_json,
    recall_context,
)
from .device_recipes import detect, proposal_json, seed_recipes
from .nix_self_repair_loop import NixSelfRepairLoop, SynthesisRequest

__all__ = [
    "System0Reader",
    "System0View",
    "read_system0",
    "System0Gate",
    "AetherVerdictClient",
    "JarbasRuntimeBridge",
    "AUTHORITY_DOCS",
    "AUTHORITY_VERIFIED",
    "JsonlNixMemory",
    "NsgdbNixMemory",
    "NixMemoryBackend",
    "index_modules",
    "index_options_json",
    "locate_options_json",
    "recall_context",
    "detect",
    "proposal_json",
    "seed_recipes",
    "NixSelfRepairLoop",
    "SynthesisRequest",
]

