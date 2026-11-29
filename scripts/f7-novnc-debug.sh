#!/usr/bin/env bash
# Debug noVNC: o que está servido? qemu vivo? websockify vivo?
set -u
echo "=== qemu ==="
pgrep -la qemu-system 2>/dev/null | head -3
echo "=== websockify ==="
pgrep -la websockify 2>/dev/null | head -3
echo "=== curl 6080 root ==="
curl -s -m 5 http://localhost:6080/ | head -5
echo "=== curl 6080/vnc.html ==="
curl -s -m 5 http://localhost:6080/vnc.html | grep -iE 'vnc|canvas|connect' | head -8
echo "=== noVNC dir tem files? ==="
ls /tmp/novnc/ 2>/dev/null | head -10
echo "=== websockify listening? ==="
ss -tln | grep -E '6080|5900' 2>/dev/null
