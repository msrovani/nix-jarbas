#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

echo "=== KVM? ==="
ls -la /dev/kvm 2>&1
echo "=== CPU virtualization ==="
grep -cE "(vmx|svm)" /proc/cpuinfo 2>/dev/null || echo "0 matches"
echo "=== qemu disponível? ==="
nix develop "$JARBAS_ROOT" --command bash -c 'qemu-system-x86_64 --version 2>&1 | head -1'
echo "=== ISO path ==="
ls -la "$JARBAS_ROOT/scripts/jarvis-live.iso-link" 2>&1
