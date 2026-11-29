"""Adaptador: roda os testes function-style de ``test_system0`` no ``unittest``.

Suporta execução como pacote (discover a partir da raiz de nix-jarbas) e
também import direto no diretório de testes.
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import unittest

try:
    from . import test_system0 as legacy
except Exception:  # pragma: no cover - fallback para execução direta
    import test_system0 as legacy  # type: ignore

_LEGACY_NAMES = sorted(name for name in dir(legacy) if name.startswith("test_"))


def _bind(function):
    def _run(self) -> None:
        function()

    _run.__name__ = function.__name__
    return _run


class LegacySystem0Tests(unittest.TestCase):
    """Um método por função de ``test_system0`` (11 casos)."""


for _name in _LEGACY_NAMES:
    setattr(LegacySystem0Tests, _name, _bind(getattr(legacy, _name)))


del _name


if __name__ == "__main__":
    unittest.main()
