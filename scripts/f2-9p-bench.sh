#!/usr/bin/env bash
echo "=== throughput leitura (10MB do .venv) ==="
time dd if=/mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/.venv/lib/python3.12/site-packages/openjarvis_rust/openjarvis_rust.cpython-312-x86_64-linux-gnu.so of=/dev/null bs=1M count=10 2>&1 | tail -1
echo "=== stat latency: 200 stats de arquivos ==="
time (for f in $(find /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/src/openjarvis/core -name "*.py" | head -100; find /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/src/openjarvis/agents -name "*.py" | head -100); do stat -c %s "$f" > /dev/null; done)
echo "=== stat via ext4 (controle) ==="
time (for f in $(find /nix/store -maxdepth 2 -name "*.so" 2>/dev/null | head -200); do stat -c %s "$f" > /dev/null 2>/dev/null; done)
