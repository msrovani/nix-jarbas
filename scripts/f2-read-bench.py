#!/usr/bin/env python3
"""Leitura pura: pycs do prefix (ext4) vs fontes 9p."""
import os, time, glob

prefix = os.environ.get("PYTHONPYCACHEPREFIX", "")
pycs = sorted(glob.glob(prefix + "/**/*.pyc", recursive=True))[:400]
srcs = sorted(glob.glob("/mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/src/openjarvis/*/*.py"))[:400]

def bench(label, files):
    t0 = time.perf_counter()
    n = 0
    for f in files:
        with open(f, "rb") as fh:
            fh.read()
        n += 1
    dt = time.perf_counter() - t0
    print(f"{label}: {n} opens em {dt*1000:.0f}ms -> {dt/max(n,1)*1e6:.0f} us/op")

print("prefix:", prefix, "| pycs:", len(pycs))
if pycs:
    bench("pyc ext4", pycs)
if srcs:
    bench("src 9p  ", srcs)
if pycs:
    bench("pyc ext4 2x", pycs)
