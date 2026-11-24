#!/usr/bin/env bash
# Fase 3 — rebuild do organismo com aether-api + verificação das 4 portas
set -u
cp /mnt/c/Users/msrov/Documents/JARBAS/module/configuration.nix /etc/nixos/configuration.nix
nixos-rebuild switch 2>&1 | tail -3
echo "=== units ==="
systemctl is-active aether-api jarvis-backend jarvis-frontend
sleep 5
echo "=== aether :8100 ==="
curl -s -m 10 http://127.0.0.1:8100/health | head -c 200; echo
echo "=== backend :8000 ==="
curl -s -m 10 http://127.0.0.1:8000/health; echo
echo "=== failed ==="
systemctl --failed --no-pager --no-legend | head -3
