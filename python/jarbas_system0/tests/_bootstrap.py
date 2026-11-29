"""Bootstrap de ``sys.path`` para a suíte ``jarbas_system0``.

Importado por todo módulo de teste (``import _bootstrap  # noqa: F401``)
para que ``python -m unittest discover -s python/jarbas_system0/tests``
funcione a partir da raiz do repositório, sem ``PYTHONPATH``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PY_ROOT = str(Path(__file__).resolve().parents[2])
if _PY_ROOT not in sys.path:
    sys.path.insert(0, _PY_ROOT)
