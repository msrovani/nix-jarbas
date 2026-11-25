#!/usr/bin/env python3
"""Fase 4 — probes: G-1175 loaders, G-1077 imports voz, G-1088 tool_calls."""
import sys

print("== G-1175: carregar TODOS os templates/recipes/skills shipped ==")
try:
    from openjarvis.templates import agent_templates
    import glob, os
    root = os.path.dirname(os.path.dirname(agent_templates.__file__))
    t_files = glob.glob(root + "/templates/data/*.toml")
    r_files = glob.glob(root + "/recipes/data/*.toml")
    s_files = glob.glob(root + "/skills/data/*.toml")
    print(f"arquivos: {len(t_files)} templates, {len(r_files)} recipes, {len(s_files)} skills")
    fails = []
    for f in t_files + r_files + s_files:
        try:
            import tomllib
            with open(f, "rb") as fh:
                data = tomllib.load(fh)
            if "name" not in data and "id" not in data:
                fails.append((os.path.basename(f), "sem name/id"))
        except Exception as e:
            fails.append((os.path.basename(f), str(e)[:60]))
    print("falhas:", fails if fails else "NENHUMA")
except Exception as e:
    print("ERRO G-1175:", e)

print()
print("== G-1077: importar speech SEM deps de voz instaladas ==")
for mod in ["openjarvis.speech", "openjarvis.speech.kokoro_tts",
            "openjarvis.speech.faster_whisper", "openjarvis.speech.voice_io"]:
    try:
        __import__(mod)
        print(f"OK   {mod}")
    except Exception as e:
        print(f"FALH {mod}: {type(e).__name__}: {e}")

print()
print("== G-1088: shape tool_calls no openai_compat ==")
try:
    from openjarvis.engine import _openai_compat as oc
    names = [n for n in dir(oc) if "tool" in n.lower() or "normal" in n.lower()]
    print("módulo:", names[:12])
    src = open(oc.__file__, encoding="utf-8").read()
    print("menciona 'nested'?", "nested" in src.lower())
    print("normaliza tool_calls?", "tool_calls" in src)
except Exception as e:
    print("ERRO G-1088:", e)
