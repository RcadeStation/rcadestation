# Toolchain for RcadeStation's patched EmulatorJS cores.
# Same Emscripten release EmulatorJS used for its 4.2.x cores.
FROM emscripten/emsdk:3.1.74
RUN apt-get update && apt-get install -y --no-install-recommends p7zip-full jq git make python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY apply_patch.py build.sh build_ppsspp.sh build_dosbox.sh /tools/
COPY meta /tools/meta
COPY patches /tools/patches
ENTRYPOINT ["bash", "/tools/build.sh"]
