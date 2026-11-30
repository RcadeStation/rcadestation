import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("RCADE_DATA", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = str(DATA_DIR / "rcadestation.db")

MEDIA_DIR = DATA_DIR / "media"          # scraped covers/snaps
USER_DIR = DATA_DIR / "users"           # per-user saves and states
BIOS_DIR = DATA_DIR / "bios"            # BIOS files (uploaded or imported)
CACHE_DIR = DATA_DIR / "cache"          # downloaded databases
CORES_DIR = Path(os.environ.get("RCADE_CORES", DATA_DIR / "cores"))         # RcadeStation-patched cores (override stock EmulatorJS ones)
# Patched cores shipped inside the Docker image (see cores/package.sh); copied
# into CORES_DIR at startup unless an admin installed their own build there.
BUNDLED_CORES_DIR = Path(os.environ.get("RCADE_BUNDLED_CORES", "/app/cores"))
for d in (MEDIA_DIR, USER_DIR, BIOS_DIR, CACHE_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Where the built frontend and EmulatorJS live inside the image.
STATIC_DIR = Path(os.environ.get("RCADE_STATIC", Path(__file__).resolve().parent.parent / "static"))
EJS_DIR = Path(os.environ.get("RCADE_EJS", Path(__file__).resolve().parent.parent / "emulatorjs"))

# Folder that local ROM sources are browsed from (bind-mount your library here).
BROWSE_ROOT = Path(os.environ.get("RCADE_BROWSE_ROOT", "/roms"))

SESSION_DAYS = int(os.environ.get("RCADE_SESSION_DAYS", "60"))
