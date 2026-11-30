"""The updater helper: `python -m app.updater`, run as its own container next
to RcadeStation (see docker-compose.yml) with the Docker socket mounted.

It does one thing, on request from RcadeStation: pull the newest image for the
RcadeStation container and recreate that container from it, with exactly the
same settings, volumes and networks. If the new container doesn't start, the
old one is put back. It never listens outside the server's private network,
takes no parameters, and only answers requests carrying the secret that
RcadeStation keeps in its data folder (data/.updater-token).

Environment:
  RCADE_TARGET   container to update (default: rcadestation)
  RCADE_DATA     where the token file is (default: /data)
"""
from __future__ import annotations

import http.client
import hmac
import json
import logging
import os
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TARGET = os.environ.get("RCADE_TARGET", "rcadestation")
TOKEN_FILE = Path(os.environ.get("RCADE_DATA", "/data")) / ".updater-token"
SOCK = "/var/run/docker.sock"
log = logging.getLogger("rcade.updater")
state = {"phase": "idle", "message": "", "at": 0}
_busy = threading.Lock()


class _Unix(http.client.HTTPConnection):
    def __init__(self, timeout=300):
        super().__init__("localhost", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCK)


def docker(method: str, path: str, body=None, stream=False, ok=(200, 201, 204, 304)):
    c = _Unix()
    data = json.dumps(body).encode() if body is not None else None
    c.request(method, "/v1.41" + path, body=data, headers={"Content-Type": "application/json"} if data else {})
    r = c.getresponse()
    raw = r.read()          # pulls stream progress lines until the pull ends
    if r.status not in ok:
        raise RuntimeError(f"docker {method} {path}: {r.status} {raw[:300]!r}")
    if stream:
        for line in raw.splitlines():
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get("error"):
                raise RuntimeError(j["error"])
        return None
    return json.loads(raw) if raw.strip() else None


def _set(phase, message=""):
    state.update(phase=phase, message=message, at=int(time.time()))
    log.info("%s %s", phase, message)


def update():
    """Pull the target's image and recreate the target from it."""
    try:
        _set("pulling", "Downloading the new version…")
        old = docker("GET", f"/containers/{TARGET}/json")
        ref = old["Config"]["Image"]
        name, _, tag = ref.rpartition(":") if ":" in ref.rsplit("/", 1)[-1] else (ref, "", "latest")
        docker("POST", f"/images/create?fromImage={urllib.parse.quote(name)}&tag={urllib.parse.quote(tag or 'latest')}", stream=True)
        new_img = docker("GET", f"/images/{urllib.parse.quote(ref, safe='')}/json")
        if new_img["Id"] == old["Image"]:
            _set("idle", "Already up to date.")
            return
        _set("restarting", "Installing the new version…")
        cfg = dict(old["Config"])
        cfg["Image"] = ref
        cfg.pop("Hostname", None)       # let Docker give the new container its own
        cfg["HostConfig"] = old["HostConfig"]
        nets = old.get("NetworkSettings", {}).get("Networks", {}) or {}
        cfg["NetworkingConfig"] = {"EndpointsConfig": {n: {"Aliases": v.get("Aliases"), "IPAMConfig": v.get("IPAMConfig")} for n, v in nets.items()}}
        backup = f"{TARGET}-previous"
        try:
            docker("DELETE", f"/containers/{backup}?force=true", ok=(204, 404))
        except Exception:
            pass
        docker("POST", f"/containers/{TARGET}/stop?t=20")
        docker("POST", f"/containers/{TARGET}/rename?name={backup}")
        try:
            docker("POST", f"/containers/create?name={TARGET}", body=cfg)
            docker("POST", f"/containers/{TARGET}/start")
            # healthy enough: still running after a short while
            time.sleep(8)
            if not docker("GET", f"/containers/{TARGET}/json")["State"]["Running"]:
                raise RuntimeError("the new version stopped right after starting")
        except Exception as e:
            _set("rolling-back", f"Update failed ({e}); restoring the previous version…")
            docker("DELETE", f"/containers/{TARGET}?force=true", ok=(204, 404))
            docker("POST", f"/containers/{backup}/rename?name={TARGET}")
            docker("POST", f"/containers/{TARGET}/start")
            _set("failed", f"Update failed and was undone: {e}")
            return
        docker("DELETE", f"/containers/{backup}?force=true", ok=(204, 404))
        _set("done", "Updated.")
    except Exception as e:
        _set("failed", str(e)[:300])
    finally:
        _busy.release()


class Handler(BaseHTTPRequestHandler):
    def _authed(self) -> bool:
        try:
            want = TOKEN_FILE.read_text().strip()
        except OSError:
            return False
        got = self.headers.get("X-Rcade-Token", "")
        return bool(want) and hmac.compare_digest(want, got)

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/status" or not self._authed():
            return self._send(403, {"error": "forbidden"})
        self._send(200, {**state, "target": TARGET})

    def do_POST(self):
        if self.path != "/update" or not self._authed():
            return self._send(403, {"error": "forbidden"})
        if not _busy.acquire(blocking=False):
            return self._send(409, {**state, "error": "An update is already running"})
        threading.Thread(target=update, daemon=True).start()
        self._send(202, {"phase": "starting"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    log.info("updater for container %r listening on :8081", TARGET)
    ThreadingHTTPServer(("0.0.0.0", 8081), Handler).serve_forever()
