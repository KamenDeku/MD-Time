"""Servidor falso que cumple el contrato supervisor ↔ servidor (spec windows-exe).

Lo lanza el supervisor como proceso real (``python test_escritorio_falso_servidor.py``). No tiene
pruebas propias; el nombre cumple el patrón de los archivos de esta parte.

Se maneja desde las pruebas con ``<MUSICA_DIR>/falso.json`` ({"al_arrancar": código | "colgado"}) y
con las rutas ``/_prueba/*``. Apunta cada arranque y su entorno en ``<MUSICA_DIR>/arranques.jsonl``.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def main() -> None:
    data = Path(os.environ["MUSICA_DIR"])
    port = int(os.environ["MUSICA_PORT"])
    data.mkdir(parents=True, exist_ok=True)
    with (data / "arranques.jsonl").open("a", encoding="utf-8") as log:
        entorno = {k: v for k, v in os.environ.items() if k.startswith("MUSICA_") or k == "PATH"}
        log.write(json.dumps({"pid": os.getpid(), "env": entorno}) + "\n")
    orden = {}
    if (data / "falso.json").is_file():
        orden = json.loads((data / "falso.json").read_text(encoding="utf-8"))
    al_arrancar = orden.get("al_arrancar")
    if al_arrancar == "colgado":
        threading.Event().wait()
    if al_arrancar is not None:
        if al_arrancar == 4:
            print("MD-Time ya está abierto con esta biblioteca (en Docker)", flush=True)
        if al_arrancar == 1:
            print("Traceback (most recent call last):", flush=True)
            print('  File "/ruta/privada/app/db.py", line 7, in abrir', flush=True)
            print("ValueError: Cancion Secreta.mp3", flush=True)
        sys.exit(al_arrancar)

    origin = f"http://127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _json(self, code: int, body) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            self.wfile.flush()

        def do_GET(self) -> None:
            if self.path == "/api/health":
                self._json(200, {"status": "ok"})
            elif self.path.startswith("/api/jobs"):
                jobs = data / "trabajos.json"
                self._json(200, json.loads(jobs.read_text()) if jobs.is_file() else [])
            else:
                self._json(404, {})

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/api/desktop/quit":
                if self.headers.get("Origin") != origin:
                    return self._json(403, {})
                (data / "quit").write_text("ok")
                if orden.get("ignora_quit"):
                    return self._json(202, {})
                self._json(202, {})
                os._exit(0)
            if self.path == "/_prueba/salir":
                self._json(200, {})
                os._exit(json.loads(body)["codigo"])
            if self.path == "/_prueba/cambiar":
                nueva = Path(os.environ["MUSICA_CONFIG"]).with_name("config.nueva.json")
                nueva.write_text(json.dumps({"version": 1, **json.loads(body)}), encoding="utf-8")
                self._json(200, {})
                os._exit(75)
            self._json(404, {})

    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
