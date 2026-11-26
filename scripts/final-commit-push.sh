#!/usr/bin/env bash
# FINAL — commit + push de TODOS os repos
set -u

echo "═══════════════════════════════════════════"
echo "  JARBAS — commit + push final"
echo "═══════════════════════════════════════════"

echo ""
echo "=== 1. JARBAS (organismo) ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "JARBAS completo: 8/8 fases + model-fit runtime + CHANGELOG.md

Organismo operacional: NixOS(26.05) + OpenJarvis(10011 testes) + nsgdb(hipocampo)
+ AETHER(EXP3, 0 tokens em fatos). 13 anticorpos. I2 vivo. Live USB ISO 551MB.
SQLite zero nas 5 portas de estado. Auditoria hash-chain. Telemetria JSONL.
Model-fit multi-propósito (llmfit). Ciclo auto-melhoria. Doutrina L4 sem pesos.
"
git log --oneline | head -3
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 2. OpenJarvis (clone com patches) ==="
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
git add -A
git commit -q -m "JARBAS patches: LoopGuard(#1173) + cloud(#1088) + audit JSONL + telemetry JSONL + approval/session/digest/attachment JSONL + gates de anticorpos" 2>&1 | head -2
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 3. AETHER (cerebelo) ==="
cd /mnt/c/Users/msrov/Documents/AETHER
git add src/api/mod.rs src/agent/experts.rs
git commit -q -m "feat(api): MemoryExpert no agente da borda + calibração BM25→confiança + grupos de claim por storage_key" 2>&1 | head -2
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "=== 4. neural-sgdb (hipocampo) ==="
cd /mnt/c/Users/msrov/Documents/neural-sgdb
git add src/lexical.rs
git commit -q -m "fix(lexical): stop-words pt/en + tokens de 1 char (BM25 limpo)" 2>&1 | head -2
git log --oneline | head -2
echo "files dirty: $(git status --porcelain | wc -l)"

echo ""
echo "═══════════════════════════════════════════"
echo "  PUSH"
echo "═══════════════════════════════════════════"

echo "=== push AETHER (origin/msrovani) ==="
cd /mnt/c/Users/msrov/Documents/AETHER
git push origin HEAD:main 2>&1 | tail -4

echo "=== push neural-sgdb (origin/msrovani) ==="
cd /mnt/c/Users/msrov/Documents/neural-sgdb
git push origin HEAD:main 2>&1 | tail -4

echo "=== push OpenJarvis (fork/openjarvis — SEM credenciais upstream) ==="
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
echo "NOTA: o remote aponta para o upstream (open-jarvis/OpenJarvis)."
echo "Para PR: criar fork pessoal e push nele. Os 4 commits estão prontos."
echo "Commits aguardando: $(git log --oneline origin/main..HEAD | wc -l)"

echo "=== JARBAS: sem remote (novo repo local) ==="
echo "Para push: criar repo no GitHub e adicionar remote"

echo ""
echo "═══════════════════════════════════════════"
echo "  ESTADO FINAL"
echo "═══════════════════════════════════════════"
cd /mnt/c/Users/msrov/Documents/JARBAS
echo "JARBAS: $(git log --oneline | wc -l) commits | dirty: $(git status --porcelain | wc -l)"
cd OpenJarvis && echo "OpenJarvis: $(git log --oneline origin/main..HEAD | wc -l) commits à frente | dirty: $(git status --porcelain | wc -l)"
cd /mnt/c/Users/msrov/Documents/AETHER && echo "AETHER: $(git log --oneline -1)"
cd /mnt/c/Users/msrov/Documents/neural-sgdb && echo "nsgdb: $(git log --oneline -1)"
