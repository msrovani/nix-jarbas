#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# FINAL — commit + push de TODOS os repos
# W1-01: set -euo pipefail + commits guardados (nada é reportado como sucesso
#        quando o commit/push falhou).
set -euo pipefail

echo "═══════════════════════════════════════════"
echo "  JARBAS — commit + push final"
echo "═══════════════════════════════════════════"

commit_if_dirty() {
  local repo="$1" msg="$2" paths="${3:-}"
  cd "$repo"
  if [ -n "$paths" ]; then
    # shellcheck disable=SC2086
    git add $paths
  else
    git add -A
  fi
  if git diff --cached --quiet; then
    echo "  (nada para commitar em $repo)"
  else
    # shellcheck disable=SC2086
    git commit -q -m "$msg"
  fi
}

echo ""
echo "=== 1. JARBAS (organismo) ==="
commit_if_dirty "$JARBAS_ROOT" "JARBAS completo: 8/8 fases + model-fit runtime + CHANGELOG.md

Organismo operacional: NixOS(26.05) + OpenJarvis(10019 testes) + nsgdb(hipocampo)
+ AETHER(EXP3, 0 tokens em fatos). 13 anticorpos. I2 vivo. Live USB ISO 551MB.
SQLite removido de 15 arquivos de estado interno (restam ~10, documentados). Auditoria hash-chain. Telemetria JSONL.
Model-fit multi-propósito (llmfit). Ciclo auto-melhoria. Doutrina L4 sem pesos.
"
git log --oneline | head -3
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 2. OpenJarvis (clone com patches) ==="
commit_if_dirty "$JARBAS_ROOT"/OpenJarvis "JARBAS patches: LoopGuard(#1173) + cloud(#1088) + audit JSONL + telemetry JSONL + approval/session/digest/attachment JSONL + gates de anticorpos"
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 3. AETHER (cerebelo) ==="
commit_if_dirty "$AETHER_DIR" "feat(api): MemoryExpert no agente da borda + calibração BM25→confiança + grupos de claim por storage_key" "src/api/mod.rs src/agent/experts.rs"
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 4. neural-sgdb (hipocampo) ==="
commit_if_dirty "$NSGDB_DIR" "fix(lexical): stop-words pt/en + tokens de 1 char (BM25 limpo)" "src/lexical.rs"
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "═══════════════════════════════════════════"
echo "  PUSH"
echo "═══════════════════════════════════════════"

echo "=== push AETHER (origin/msrovani) ==="
cd "$AETHER_DIR"
git push origin HEAD:main

echo "=== push neural-sgdb (origin/msrovani) ==="
cd "$NSGDB_DIR"
git push origin HEAD:main

echo "=== push OpenJarvis (fork/openjarvis — SEM credenciais upstream) ==="
cd "$JARBAS_ROOT/OpenJarvis"
echo "NOTA: o remote aponta para o upstream (open-jarvis/OpenJarvis)."
echo "Para PR: criar fork pessoal e push nele. Os commits estão prontos."
echo "Commits aguardando: $(git log --oneline origin/main..HEAD | wc -l)"

echo "=== JARBAS: sem remote (novo repo local) ==="
echo "Para push: criar repo no GitHub e adicionar remote"

echo ""
echo "═══════════════════════════════════════════"
echo "  ESTADO FINAL"
echo "═══════════════════════════════════════════"
cd "$JARBAS_ROOT"
echo "JARBAS: $(git log --oneline | wc -l) commits | dirty: $(git status --porcelain | wc -l)"
cd OpenJarvis && echo "OpenJarvis: $(git log --oneline origin/main..HEAD | wc -l) commits à frente | dirty: $(git status --porcelain | wc -l)"
cd "$AETHER_DIR" && echo "AETHER: $(git log --oneline -1)"
cd "$NSGDB_DIR" && echo "nsgdb: $(git log --oneline -1)"
