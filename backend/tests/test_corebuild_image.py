"""The core build image (cores/Dockerfile) holds every file the build scripts read from /tools.

Local builds mount the whole cores/ folder at /tools, so a file missing from the image
only shows in the nightly core updater, which builds from the image: every core then
fails to build (2026-12-16: fingerprint.sh)."""
import re
from pathlib import Path

CORES = Path(__file__).resolve().parents[2] / "cores"


def _in_image() -> set[str]:
    out = set()
    for line in (CORES / "Dockerfile").read_text().splitlines():
        m = re.match(r"COPY\s+(.+)\s+(\S+)$", line.strip())
        if not m:
            continue
        srcs, dest = m.group(1).split(), m.group(2)
        for s in srcs:
            out.add(dest.rstrip("/") + "/" + s if dest.endswith("/") else dest)
    return out


def test_build_scripts_only_read_files_in_the_image():
    image = _in_image()
    used = set()
    for script in ("build.sh", "build_ppsspp.sh"):
        used |= set(re.findall(r"/tools/[A-Za-z0-9_.-]+", (CORES / script).read_text()))
    assert used, "no /tools paths found"
    missing = sorted(u for u in used if u not in image)
    assert not missing, f"read by the build scripts but not copied into the image: {missing}"
    for u in used:   # and the file exists to be copied
        assert (CORES / u[len("/tools/"):]).exists(), u
