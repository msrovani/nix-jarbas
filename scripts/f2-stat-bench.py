#!/usr/bin/env python3
"""Stat puro in-process: 9p vs ext4 (nix store)."""
import os, time, glob

def bench(label, files):
    t0 = time.perf_counter()
    for f in files:
        os.stat(f)
    dt = time.perf_counter() - t0
    print(f"{label}: {len(files)} stats em {dt*1000:.0f}ms -> {dt/len(files)*1e6:.0f} us/stat")

nine = sorted(glob.glob("/mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/src/openjarvis/*/*.py"))[:400]
ext = sorted(glob.glob("/nix/store/*-python3-3.12.16/lib/python3.12/*.py"))[:400] or \
      sorted(glob.glob("/nix/store/*/lib/*.so*"))[:400]

bench("9p  (/mnt/c src)", nine)
bench("ext4 (/nix store)", ext)
bench("9p  de novo", nine)
bench("ext4 de novo", ext)
