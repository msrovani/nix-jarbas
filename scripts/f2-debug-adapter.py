#!/usr/bin/env python3
"""Debug do fluxo real do adapter: save → search → update_feedback."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

os.environ["OPENJARVIS_NSGDB_DB"] = str(Path(tempfile.mkdtemp()) / "m.db")
os.environ["OPENJARVIS_NSGDB_SCOPE"] = "jarvis-test"

from openjarvis.mcp import nsgdb_adapter as mod
from openjarvis.core.types import StepType, Trace, TraceStep

mod.reset_session()
backend = mod.NsgdbTraceBackend("unused")

tr = Trace(
    trace_id="t-s", query="Qual a capital do Brasil?", agent="simple",
    model="qwen3", engine="ollama", result="Brasilia", outcome="success",
    started_at=100.0, ended_at=101.0, total_tokens=42,
    steps=[TraceStep(step_type=StepType.GENERATE, timestamp=1.0,
                     duration_seconds=0.2)],
)
backend.save(tr)

print("== get:")
loaded = backend.get("t-s")
print("  loaded:", loaded is not None, "| feedback:", loaded.feedback if loaded else None)

print("== search 'capital Brasil':")
session = mod.get_session()
raw = session.call("recall", {"query": "capital Brasil",
                              "scope": session.scope, "k": 20,
                              "format": "json"})
print("  raw hits:", [(h.get("key"), h.get("payload_type"))
                      for h in (raw.get("hits") or [])])
rows = backend.search("capital Brasil")
print("  rows:", len(rows), [r["trace_id"] for r in rows])

print("== search 'capital':")
print("  rows:", [r["trace_id"] for r in backend.search("capital")])

print("== update_feedback 0.9:")
hits = backend._trace_hits("t-s")
print("  _trace_hits keys:", [h.get("key") for h in hits])
meta_hit = [h for h in hits if h.get("key") == backend._meta_key("t-s")]
print("  meta hit presente:", bool(meta_hit))
if meta_hit:
    pl = json.loads(meta_hit[0].get("text") or "{}")
    pl["feedback"] = 0.9
    w = backend._write_meta(pl, create_only=False)
    print("  rewrite resp key:", w.get("storage_key"))
print("  ret:", backend.update_feedback("t-s", 0.9))
print("== _write_meta direto (feedback=0.77):")
resp = backend._write_meta({"trace_id": "t-s", "query": "q", "feedback": 0.77},
                           create_only=False)
print("  resp:", json.dumps(resp, ensure_ascii=False)[:300])
raw2 = session.call("recall", {"query": "", "scope": session.scope,
                               "entities": ["trace/t-s"], "k": 20,
                               "format": "json"})
for h in raw2.get("hits") or []:
    try:
        pl = json.loads(h.get("text") or "{}")
        print("  pos-feedback:", h.get("key"), "| feedback no payload:", pl.get("feedback"))
    except ValueError:
        print("  pos-feedback:", h.get("key"), "| texto n/ json")
loaded = backend.get("t-s")
print("  feedback depois:", loaded.feedback if loaded else None)

# create_only duplicado via fluxo do adapter
print("== duplicate save:")
try:
    backend.save(tr)
    print("  NAO levantou (bug esperado)")
except ValueError as e:
    print("  ValueError OK:", e)

mod.reset_session()
