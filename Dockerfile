# syntax=docker/dockerfile:1
# ---------------------------------------------------------------- frontend
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- EmulatorJS (GPL-3.0) + libretro cores
FROM alpine:3.21 AS ejs
ARG EJS_VERSION=4.2.3
RUN apk add --no-cache 7zip curl
RUN curl -fsSL -o /tmp/ejs.7z "https://github.com/EmulatorJS/EmulatorJS/releases/download/v${EJS_VERSION}/${EJS_VERSION}.7z" \
 && mkdir -p /ejs && 7z x -y -o/tmp/ejs /tmp/ejs.7z >/dev/null \
 && mv /tmp/ejs/data /ejs/data && cp /tmp/ejs/LICENSE /ejs/LICENSE \
 && rm -rf /tmp/ejs /tmp/ejs.7z
# DOS: hand the game's zip to DOSBox Pure as it is (it mounts zips itself), the way
# EmulatorJS already treats arcade sets, instead of unpacking it and guessing a file
RUN sed -i 's/\["arcade","mame"\]\.includes(this\.getCore(!0))/["arcade","mame","dos"].includes(this.getCore(!0))/' /ejs/data/emulator.min.js \
 && sed -i 's/\["arcade", "mame"\]\.includes(this\.getCore(true))/["arcade", "mame", "dos"].includes(this.getCore(true))/' /ejs/data/src/emulator.js \
 && grep -q '"arcade","mame","dos"' /ejs/data/emulator.min.js && grep -q '"arcade", "mame", "dos"' /ejs/data/src/emulator.js
# DOS: the DOSBox Pure core from EmulatorJS 4.3.0-pre. The 4.2.3 build fails to load
# games ("memory access out of bounds"), and a rebuild on the 4.2.3 RetroArch runs
# away with memory once DOS starts. The 4.3 build works with the 4.2.3 loader; it
# only says it needs 4.3.0, so its build.json gets the 4.2.2 minimum the others carry.
ARG DOS_CORE_URL=https://cdn.emulatorjs.org/4.3.0-pre/data/cores
RUN cd /ejs/data/cores \
 && curl -fsSL -o dosbox_pure-thread-wasm.data "$DOS_CORE_URL/dosbox_pure-thread-wasm.data" \
 && curl -fsSL -o dosbox_pure-thread-legacy-wasm.data "$DOS_CORE_URL/dosbox_pure-thread-legacy-wasm.data" \
 && printf '%s  %s\n' \
      89b0e89b03ced9ba07c5fe27bc789fd0f42bd5378b399f93befa2edc3571a70a dosbox_pure-thread-wasm.data \
      12c236b1fead1f331e3193366618eba0ac540bd69f4abd8961492d559e4583f4 dosbox_pure-thread-legacy-wasm.data \
    | sha256sum -c - \
 && printf '{\n    "minimumEJSVersion": "4.2.2",\n    "version": "2.0.3-ejs4.3.0-pre"\n}\n' > /tmp/build.json \
 && cd /tmp && for f in dosbox_pure-thread-wasm.data dosbox_pure-thread-legacy-wasm.data; do \
      7z a "/ejs/data/cores/$f" build.json >/dev/null && 7z e -so "/ejs/data/cores/$f" build.json | grep -q '"4.2.2"' || exit 1; done \
 && rm /tmp/build.json

# ---------------------------------------------------------------- RcadeStation-patched cores
# From cores/dist/bundle/ if you unpacked a cores package there, else from the
# release asset at CORES_URL (empty: no bundled cores; stock EmulatorJS cores
# still work, without lag-free multiplayer).
FROM alpine:3.21 AS cores
ARG CORES_URL=""
RUN apk add --no-cache curl
COPY cores/dist/bundle/ /cores/
RUN rm -f /cores/.keep; if [ ! -f /cores/manifest.json ] && [ -n "$CORES_URL" ]; then \
      curl -fsSL "$CORES_URL" | tar -xz -C /cores; fi; ls /cores

# ---------------------------------------------------------------- server
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RCADE_DATA=/data RCADE_STATIC=/app/static RCADE_EJS=/app/emulatorjs RCADE_BROWSE_ROOT=/roms
WORKDIR /app
# chdman: verifies uploaded disc images and converts them to CHD. mame: Sound Test's ripper runs games
# headless to log their sound chips (backend/app/soundrip.py); its artwork, shaders, hash and plugin
# files aren't used, so they're dropped.
# lame: a disc game's CD audio tracks to MP3 for Sound Test (backend/app/ripcd.py).
RUN apt-get update && apt-get install -y --no-install-recommends mame-tools mame lame && rm -rf /var/lib/apt/lists/* \
 && rm -rf /usr/share/games/mame/artwork /usr/share/games/mame/bgfx /usr/share/games/mame/shader /usr/share/games/mame/hash \
      /usr/share/games/mame/plugins /usr/share/games/mame/language /usr/share/games/mame/ctrlr
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# OCR (backend/app/ocr.py): fetch its models (PP-OCRv5 for Famicom lines, PP-OCRv6 for screens) now, so the
# server never downloads at run time, and set their denormal weights to zero: on Intel processors they made each
# reading 20x slower. The fixed copies go to /app/ocr-models; the three downloaded originals are never read, so
# they're removed in the same step (178 MB less image). (The wheel's own models stay: RapidOCR checks those.)
COPY tools/ocr_denormals.py /tmp/
RUN python -c "\
import numpy as np; from rapidocr import RapidOCR, LangRec, OCRVersion, ModelType; \
[print(RapidOCR(params={'Rec.lang_type': LangRec.CH, 'Rec.ocr_version': v, 'Rec.model_type': m})(np.full((64, 256, 3), 255, np.uint8), use_det=False, use_cls=False).txts) for v, m in ((OCRVersion.PPOCRV5, ModelType.MOBILE), (OCRVersion.PPOCRV5, ModelType.SERVER), (OCRVersion.PPOCRV6, ModelType.MEDIUM))]" && \
    pip install --no-cache-dir --target /tmp/onnx onnx && \
    M="$(python -c 'import rapidocr, os; print(os.path.dirname(rapidocr.__file__))')/models" && \
    PYTHONPATH=/tmp/onnx python /tmp/ocr_denormals.py "$M" /app/ocr-models && \
    rm -f "$M/PP-OCRv6_rec_medium.onnx" "$M/ch_PP-OCRv5_rec_server.onnx" "$M/ch_PP-OCRv5_rec_mobile.onnx" && \
    rm -rf /tmp/onnx /tmp/ocr_denormals.py
COPY backend/app ./app
COPY --from=web /web/dist ./static
COPY --from=ejs /ejs ./emulatorjs
COPY --from=cores /cores ./cores
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/api/status')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
