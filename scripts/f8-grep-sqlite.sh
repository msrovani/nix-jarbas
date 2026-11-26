#!/usr/bin/env bash
# Fase 8 — grep sqlite classification (salvo nsgdb documentado)
cd /mnt/c/Users/msrov/Documents/JARBAS
echo "=== grep sqlite3/sqlite em src/ (.py) ==="
grep -riE 'sqlite3|sqlite' OpenJarvis/src --include='*.py' | wc -l
echo ""
echo "=== classificação ==="
echo "-- (a) estado interno ainda em SQLite:" 
grep -rl 'sqlite3' OpenJarvis/src --include='*.py' | sort
