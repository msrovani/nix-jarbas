#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 2 — organismo usa o hipocampo: config.toml + rebuild + verificação
set -u
# config.toml mínimo (persistente em /var/lib/jarbas — tmpfiles da Fase 0)
mkdir -p /var/lib/jarbas
cat > /var/lib/jarbas/config.toml <<'EOF'
# JARBAS — configuração do organismo (gerada em Fase 2)
# backend do hipocampo: nsgdb via MCP (interface I1 do PLANO-JARBAS.md)
[memory]
backend = "nsgdb"
EOF
chmod 600 /var/lib/jarbas/config.toml
echo "=== config.toml ==="
cat /var/lib/jarbas/config.toml

echo "=== rebuild ==="
# W2-10: configuration.nix usa imports relativos — copiar o diretorio inteiro
# e exportar os caminhos de deploy como variaveis documentadas.
cp "$JARBAS_ROOT"/module/*.nix /etc/nixos/
# NX.1: implementacao unica em nix/modules/ (module/cortex-nix-ring.nix re-exporta).
install -d /etc/nixos/nix/modules
cp "$JARBAS_ROOT"/nix/modules/*.nix /etc/nixos/nix/modules/
# Superficie gerenciada: seed so quando ainda nao existe (nao sobrescreve estado aprovado).
[ -f /etc/nixos/ai-managed.nix ] || cp "$JARBAS_ROOT"/nix/modules/ai-managed.nix /etc/nixos/ai-managed.nix
export JARBAS_FRONTEND_DIR="$JARBAS_ROOT/OpenJarvis/frontend"
export JARBAS_NSGDB_BIN="$NSGDB_BIN"
export JARBAS_AETHER_BIN="$AETHER_API_BIN"
nixos-rebuild switch 2>&1 | tail -3
echo "=== units ==="
systemctl is-active jarvis-backend jarvis-frontend
sleep 8
echo "=== health ==="
curl -s -m 10 http://127.0.0.1:8000/health
echo
echo "=== backend log (erros?) ==="
journalctl -u jarvis-backend -n 15 --no-pager 2>/dev/null | grep -iE "error|traceback|nsgdb" | head -8
echo "=== DB nsgdb do organismo ==="
ls -la /var/lib/jarbas/nsgdb/ 2>/dev/null
echo "=== failed units ==="
systemctl --failed --no-pager --no-legend | head -3
