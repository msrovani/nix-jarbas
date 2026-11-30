#!/usr/bin/env bash
# Constrói a ISO do live USB (jarvis-live) resolvendo a fonte do OpenJarvis
# explicitamente.
#
# Por que não basta `nix build .#nixosConfigurations.jarvis-live`:
# o input `openjarvis-src = path:./OpenJarvis` só resolve quando o flake é
# copiado do working tree. Numa árvore `git+file:` (a forma normal de avaliar
# este repo) o OpenJarvis — repo externo, read-only, ignorado pelo git daqui —
# não existe na cópia, e o build morre em
#   "do not know how to unpack source archive .../source/./OpenJarvis".
#
# Uso:  scripts/build-live-iso.sh
#   JARBAS_OPENJARVIS_SRC=/caminho/para/OpenJarvis  (default: ../OpenJarvis)
#
# Ao final imprime o outPath e atualiza scripts/jarvis-live.iso-link para ele
# (os scripts `f7-*.sh` de bancada leem esse link).
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
src="${JARBAS_OPENJARVIS_SRC:-$root/OpenJarvis}"

if [ ! -f "$src/pyproject.toml" ]; then
  echo "erro: fonte do OpenJarvis não encontrada em '$src'" >&2
  echo "      defina JARBAS_OPENJARVIS_SRC ou clone o repo ao lado deste." >&2
  exit 2
fi

# `path:` absoluto copia a árvore inteira do OpenJarvis para a store, por isso
# o build é lento no WSL (mount 9p). O resultado fica em cache: as próximas
# execuções só recompilam o que mudou.
out=$(nix build --no-write-lock-file --print-out-paths \
  --override-input openjarvis-src "path:$src" \
  "git+file://$root#nixosConfigurations.jarvis-live")

printf '%s\n' "$out"
ln -sfn "$out" "$root/scripts/jarvis-live.iso-link"
ls -lh "$out"/iso/*.iso
