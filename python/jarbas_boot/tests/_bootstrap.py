"""Bootstrap de sys.path para a suíte jarbas_boot."""

from __future__ import annotations

import sys
from pathlib import Path

_PY_ROOT = str(Path(__file__).resolve().parents[2])
if _PY_ROOT not in sys.path:
    sys.path.insert(0, _PY_ROOT)
