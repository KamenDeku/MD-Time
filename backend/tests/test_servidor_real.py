"""Camino real: el servidor de verdad (``python -m app``) contra carpetas temporales y audio de ffmpeg."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from conftest import requires_ffmpeg, run_ffmpeg

BACKEND = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _call(port: int, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method,
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read() or b"{}")


@requires_ffmpeg
def test_servidor_real_marca_como_copia_la_salida_de_igualar_el_volumen(tmp_path):
    music, data, private = tmp_path / "musica", tmp_path / "datos", tmp_path / "privado"
    music.mkdir()
    run_ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-y", str(music / "tono.flac"))
    run_ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=2", "-y", str(music / "otro.mp3"))
    port = _free_port()
    env = {
        **os.environ, "MUSICA_PORT": str(port), "MUSICA_DIR": str(data), "MUSICA_LOCAL": str(music),
        "MUSICA_PRIVADO": str(private), "MUSICA_HOST": "127.0.0.1",
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "app"], cwd=BACKEND, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                _call(port, "GET", "/api/health")
                break
            except OSError:
                assert server.poll() is None and time.monotonic() < deadline, "el servidor no arrancó"
                time.sleep(0.2)

        before = {f["name"]: f["copy"] for f in _call(port, "GET", "/api/files")["files"]}
        assert before == {"tono.flac": False, "otro.mp3": False}

        ident = next(f["id"] for f in _call(port, "GET", "/api/local")["files"] if f["name"] == "tono.flac")
        job = _call(port, "POST", "/api/local/exports", {"files": [ident], "format": "keep", "target_lufs": -14})
        deadline = time.monotonic() + 60
        while True:
            state = _call(port, "GET", f"/api/jobs/{job['job_id']}")
            if state["status"] in ("done", "failed", "cancelled"):
                break
            assert time.monotonic() < deadline, state
            time.sleep(0.2)
        assert state["status"] == "done", state
        assert (music / "tono (2).flac").is_file()

        after = {f["name"]: f["copy"] for f in _call(port, "GET", "/api/files")["files"]}
        assert after == {"tono.flac": False, "tono (2).flac": True, "otro.mp3": False}
        assert sorted(p.name for p in music.iterdir()) == ["otro.mp3", "tono (2).flac", "tono.flac"]
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
