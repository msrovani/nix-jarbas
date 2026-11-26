#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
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
