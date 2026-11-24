#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
echo "=== .so no venv (top12 por tamanho) ==="
find .venv -name '*.so' -printf '%s %p\n' 2>/dev/null | sort -rn | head -12 | awk '{printf "%8.1f MB  %s\n", $1/1048576, $2}'
echo "=== total ==="
find .venv -name '*.so' -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {printf "%.1f MB\n", s/1048576}'
echo "=== openjarvis_rust: debug? ==="
ls -la .venv/lib/python3.12/site-packages/ | grep -i rust
