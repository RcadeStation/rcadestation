"""Round the OCR models' denormal weights to zero (run once, at image build: see the Dockerfile).

PP-OCRv5's recognition models keep millions of weights below the smallest normal float
(the server model: 5.2 million of 21 million). They change nothing in what the model reads,
but an Intel processor works through each one in slow microcode: on the test server's
i5-11400 one reading took 850 ms, against 42 ms with them set to zero (AMD processors don't
mind, so it never showed on a Ryzen). The output is the same to the last bit.

The copies go to a folder of their own (backend/app/ocr.py loads them from there): RapidOCR
checks its own model files against their checksums and would download them again.

usage: python ocr_denormals.py SRC_DIR DEST_DIR   (every .onnx file in SRC_DIR)
"""
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import numpy_helper

TINY = np.finfo(np.float32).tiny

dest = Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=True)
for path in sorted(Path(sys.argv[1]).glob("*.onnx")):
    model = onnx.load(str(path))
    n = 0
    for init in model.graph.initializer:
        a = numpy_helper.to_array(init)
        if a.dtype != np.float32:
            continue
        tiny = (a != 0) & (np.abs(a) < TINY)
        if tiny.any():
            n += int(tiny.sum())
            a = a.copy()
            a[tiny] = 0
            init.CopyFrom(numpy_helper.from_array(a, init.name))
    onnx.save(model, str(dest / path.name))
    print(f"{path.name}: {n} denormal weights set to zero")
