#!/usr/bin/env bash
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
cp /mnt/c/Users/msrov/Documents/JARBAS/module/configuration.nix /etc/nixos/configuration.nix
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
