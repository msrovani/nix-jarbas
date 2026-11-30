#!/usr/bin/env python3
"""nx-ring — shim de CLI (DEPRECADO) do anel NX.1 do JARBAS.

Toda a lógica vive em `python/jarbas_system0/nix_ring_gate.py`, o único
produtor autorizado de `nix-{apply,confirm,rollback}.request`. Este arquivo
só traduz argv e delega; não valida, não faz staging e não grava request
files por conta própria.

    python scripts/nx-ring.py validate FILE [--json]
    python scripts/nx-ring.py plan FILE [--json]
    python scripts/nx-ring.py apply FILE [--data-dir DIR] [--json]
    python scripts/nx-ring.py confirm FILE --hitl TOKEN --cert-digest SHA [--data-dir DIR] [--rollback-on-deny]
    python scripts/nx-ring.py rollback [--reason TEXTO] [--data-dir DIR]
    python scripts/nx-ring.py status [--data-dir DIR]

Ponto de entrada recomendado: `python -m jarbas_system0.nix_ring_gate`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from jarbas_system0 import nix_ring_gate as gate  # noqa: E402

WARNING = "nx-ring.py: shim deprecado — use `python -m jarbas_system0.nix_ring_gate`"


def main(argv: list[str]) -> int:
    print(WARNING, file=sys.stderr)
    return gate.cli(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
