"""Cierre limpio: con /api/events (SSE) abierto, la app debe apagarse sola y pronto."""

from __future__ import annotations

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(sys.platform == "win32", reason="la señal de apagado no es fiable en Windows")
def test_cierra_con_el_stream_de_eventos_abierto(tmp_path):
    port = _free_port()  # el 8765 puede estar en uso por una app real
    for name in ("datos", "local", "home"):
        (tmp_path / name).mkdir()
    env = {
        **os.environ,
        "MUSICA_PORT": str(port),
        "MUSICA_DIR": str(tmp_path / "datos"),
        "MUSICA_LOCAL": str(tmp_path / "local"),
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "home" / "config"),
    }
    env.pop("MUSICA_COOKIES", None)
    log = tmp_path / "salida.log"
    with log.open("wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "app"], cwd=BACKEND, env=env, stdout=out, stderr=subprocess.STDOUT,
        )
    conn = None
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                probe = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                probe.request("GET", "/api/health")
                if probe.getresponse().status == 200:
                    probe.close()
                    break
            except OSError:
                pass
            assert proc.poll() is None, log.read_text(errors="replace")
            assert time.monotonic() < deadline, "la app no arrancó"
            time.sleep(0.2)

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/events")
        response = conn.getresponse()
        assert response.status == 200
        assert "text/event-stream" in response.getheader("content-type", "")

        started = time.monotonic()
        proc.send_signal(signal.SIGTERM)  # la que manda docker stop
        code = proc.wait(timeout=10)
        assert time.monotonic() - started < 10
        assert code in (0, -signal.SIGTERM), log.read_text(errors="replace")
        assert "Application shutdown complete" in log.read_text(errors="replace")
    finally:
        if conn is not None:
            conn.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
