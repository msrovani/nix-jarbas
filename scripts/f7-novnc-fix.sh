#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — noVNC corrigido: QEMU vivo + redirect para vnc.html com auto-connect
set -u
cd "$JARBAS_ROOT"

echo "=== 1. QEMU VIVO? ==="
QPID=$(pgrep -f qemu-system 2>/dev/null | head -1)
if [ -z "$QPID" ]; then
  echo "QEMU morto — reiniciando..."
  ISO_LINK=scripts/jarvis-live.iso-link
  ISO_DIR=$(readlink "$ISO_LINK")
  ISO_FILE="$ISO_DIR/iso/$(ls "$ISO_DIR/iso/" | grep '\.iso$' | head -1)"
  nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
    -enable-kvm -m 4096 -smp 2 \
    -cdrom "$ISO_FILE" -boot d \
    -display none -vnc :0 \
    </dev/null > /tmp/qemu.log 2>&1 &
  disown
  sleep 3
  QPID=$(pgrep -f qemu-system | head -1)
fi
echo "QEMU PID: $QPID"

echo ""
echo "=== 2. Redirect noVNC → vnc.html?autoconnect ==="
# Cria uma página de entrada que redireciona direto pro vnc.html auto-connect
cat > /tmp/novnc/index.html <<'HTML'
<!DOCTYPE html>
<html><head><meta charset="utf-8">
<title>JARBAS VM</title>
<meta http-equiv="refresh" content="0;url=vnc.html?autoconnect=true&resize=remote">
</head><body style="background:#1a1a2e;color:#eee;font-family:monospace;text-align:center;padding-top:40vh">
<h1>🖥️ JARBAS VM</h1>
<p>Redirecionando para o console...</p>
<p><a href="vnc.html?autoconnect=true&resize=remote" style="color:#6cf">Clique aqui se não redirecionar</a></p>
</body></html>
HTML

# Reinicia websockify para pegar o index.html novo
pkill -f websockify 2>/dev/null || true
sleep 1
nohup "$JARBAS_ROOT/OpenJarvis/.venv/bin/websockify" \
  --web /tmp/novnc 6080 localhost:5900 \
  </dev/null > /tmp/websockify.log 2>&1 &
disown
sleep 2
WS_OK=$(ss -tln | grep -c 6080)
echo "websockify: $WS_OK listening"

echo ""
echo "═══════════════════════════════════════════════"
echo "  ABRE: http://localhost:6080/vnc.html?autoconnect=true"
echo "═══════════════════════════════════════════════"
echo ""
echo "=== curl prova ==="
curl -s -m 5 "http://localhost:6080/vnc.html?autoconnect=true" 2>/dev/null | grep -c "noVNC" | head -1
curl -s -m 5 http://localhost:6080/index.html 2>/dev/null | head -3
