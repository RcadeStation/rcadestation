#!/usr/bin/env python3
"""Rewrite #include names whose case differs from the Windows SDK's headers.

Windows doesn't care about case in file names; this PC's file system does, and the SDK copy
cargo-xwin keeps has its own spelling (d3dcompiler.h where sources write D3Dcompiler.h). Each
include whose file isn't in the source tree as written but is in the SDK under another case is
rewritten to the SDK's spelling.

Usage: fix_include_case.py <sdk include dir> <source dir> [<source dir> ...]
"""
import re
import sys
from pathlib import Path

sdk = Path(sys.argv[1])
sdk_names = {}
for p in sdk.rglob("*"):
    if p.is_file():
        sdk_names.setdefault(p.name.lower(), set()).add(p.name)
INC = re.compile(r'^(\s*#\s*include\s*[<"])([^>"]+)([>"])', re.M)
changed = 0
for root in map(Path, sys.argv[2:]):
    tree = {p.name for p in root.rglob("*") if p.is_file()}
    for f in root.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in (".h", ".hpp", ".c", ".cc", ".cpp", ".inl"):
            continue
        s = f.read_text(errors="surrogateescape")

        def fix(m):
            path = m.group(2)
            name = path.rsplit("/", 1)[-1]
            if "/" in path or name in tree:
                return m.group(0)
            real = sdk_names.get(name.lower())
            if not real or name in real:
                return m.group(0)
            # (several spellings: the all-lower-case one if there is one)
            pick = name.lower() if name.lower() in real else sorted(real)[0]
            return m.group(1) + pick + m.group(3)

        t = INC.sub(fix, s)
        if t != s:
            f.write_text(t, errors="surrogateescape")
            changed += 1
print(f"include case: {changed} files")
