#!/usr/bin/env bash
# Fase 1 — git init do JARBAS: fonte do flake passa a ser SÓ o que está
# rastreado (OpenJarvis/ tem .venv+target de GBs e travava cada eval).
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS

cat >> .gitignore <<'EOF'

# Clone do upstream — fonte enorme p/ flake (.venv, target, .git do clone).
# Nossos patches no clone estao documentados em PLANO-JARBAS.md §9.
OpenJarvis/
# Bundle NixOS-WSL (551 MB) baixado pelos scripts
scripts/*.wsl
scripts/*.wsl.sha256
EOF

git init 2>&1 | head -1
git config core.autocrlf false
git config user.name "JARBAS"
git config user.email "jarbas@local"
git add -A
echo "=== arquivos rastreados: $(git ls-files | wc -l) ==="
echo "=== tamanho total rastreado ==="
git ls-files -z | xargs -0 du -ch 2>/dev/null | tail -1
git commit -q -m "Fase 0+1: flake, modulos NixOS, scripts e plano (OpenJarvis/ e bundle ignorados)"
git log --oneline | head -2
