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
# chdman: verifies uploaded disc images and converts them to CHD
RUN apt-get update && apt-get install -y --no-install-recommends mame-tools && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /web/dist ./static
COPY --from=ejs /ejs ./emulatorjs
COPY --from=cores /cores ./cores
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/api/status')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
