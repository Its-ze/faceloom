from __future__ import annotations

import json
import mimetypes
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .config import APP_NAME, APP_REPO, APP_VERSION, ROOT, THUMB_DIR
from .face_engine import FaceEngine
from .models import models_ready
from .updater import check_latest, launch_update


WEB_ROOT = ROOT / "web"


class AppState:
    def __init__(self) -> None:
        self.engine = FaceEngine()
        self.lock = threading.Lock()
        self.scan_job: dict[str, object] | None = None

    def start_scan(self, payload: dict[str, object]) -> dict[str, object]:
        with self.lock:
            if self.scan_job and self.scan_job.get("running"):
                return {"ok": False, "error": "A scan is already running.", "job": self.scan_job}
            job = {
                "id": str(int(time.time())),
                "running": True,
                "done": False,
                "progress": {"phase": "queued", "processed": 0, "total": 0},
                "result": None,
                "error": "",
            }
            self.scan_job = job

        def update(progress: dict[str, object]) -> None:
            with self.lock:
                if self.scan_job:
                    self.scan_job["progress"] = progress

        def worker() -> None:
            try:
                result = self.engine.scan(
                    roots=[str(x) for x in payload.get("roots", []) if str(x).strip()],
                    recursive=bool(payload.get("recursive", True)),
                    threshold=float(payload.get("threshold", 0.46)),
                    max_images=int(payload.get("maxImages", 0) or 0),
                    min_detection=float(payload.get("minDetection", 0.70)),
                    progress=update,
                )
                with self.lock:
                    if self.scan_job:
                        self.scan_job.update({"running": False, "done": True, "result": result, "progress": {"phase": "complete"}})
            except Exception as exc:
                with self.lock:
                    if self.scan_job:
                        self.scan_job.update({"running": False, "done": True, "error": str(exc), "progress": {"phase": "error"}})

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True, "job": job}

    def get_job(self) -> dict[str, object] | None:
        with self.lock:
            return json.loads(json.dumps(self.scan_job)) if self.scan_job else None


STATE = AppState()


class FaceLoomHandler(BaseHTTPRequestHandler):
    server_version = f"{APP_NAME}/{APP_VERSION}"

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            return self.serve_file(WEB_ROOT / "index.html")
        if path == "/api/status":
            return self.json_response(
                {
                    "name": APP_NAME,
                    "version": APP_VERSION,
                    "repo": APP_REPO,
                    "modelsReady": models_ready(),
                    "hasScan": STATE.engine.current_scan() is not None,
                }
            )
        if path == "/api/scan/status":
            return self.json_response({"job": STATE.get_job()})
        if path == "/api/scan/current":
            return self.json_response({"scan": STATE.engine.current_scan()})
        if path == "/api/update/check":
            return self.json_response(check_latest())
        if path.startswith("/thumbs/"):
            name = Path(unquote(path.split("/", 2)[2])).name
            return self.serve_file(THUMB_DIR / name)
        if path.startswith("/web/"):
            rel = unquote(path.removeprefix("/web/"))
            return self.serve_file(WEB_ROOT / rel)
        return self.not_found()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        payload = self.read_json()
        if path == "/api/scan/start":
            return self.json_response(STATE.start_scan(payload))
        if path == "/api/export":
            result = STATE.engine.export_clusters(
                cluster_ids=[str(x) for x in payload.get("clusterIds", [])],
                destination=str(payload.get("destination") or (ROOT / "exports")),
                limit_per_cluster=int(payload.get("limitPerCluster", 30) or 30),
            )
            return self.json_response(result)
        if path == "/api/update/apply":
            result = launch_update(str(payload.get("downloadUrl", "")))
            return self.json_response(result)
        return self.not_found()

    def read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def json_response(self, data: object, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_file(self, path: Path) -> None:
        try:
            resolved = path.resolve()
            allowed_roots = [WEB_ROOT.resolve(), THUMB_DIR.resolve()]
            if not any(str(resolved).lower().startswith(str(root).lower()) for root in allowed_roots):
                return self.not_found()
            if not resolved.exists() or not resolved.is_file():
                return self.not_found()
            body = resolved.read_bytes()
            mime = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            self.not_found()

    def not_found(self) -> None:
        self.json_response({"error": "Not found"}, 404)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def run(host: str = "127.0.0.1", port: int = 8766, open_browser: bool = False) -> None:
    server = ThreadingHTTPServer((host, port), FaceLoomHandler)
    url = f"http://{host}:{port}/"
    print(f"{APP_NAME} {APP_VERSION} running at {url}")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
