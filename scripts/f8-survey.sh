#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT/OpenJarvis"
for f in tools/approval_store.py sessions/session.py server/session_store.py \
         agents/manager.py agents/digest_store.py learning/optimize/store.py \
         learning/spec_search/storage/session_store.py connectors/store.py \
         connectors/embedding_store.py connectors/attachment_store.py \
         connectors/sync_engine.py tools/storage/sqlite.py \
         tools/storage/knowledge_graph.py traces/store.py scheduler/store.py; do
  n=$(wc -l < "src/openjarvis/$f")
  c=$(grep -c 'sqlite3.connect' "src/openjarvis/$f")
  echo "$f: $n linhas, $c conn(s)"
done
