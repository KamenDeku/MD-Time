"""Fixtures compartidas: medios sintéticos con ffmpeg y API con yt-dlp simulado."""

from __future__ import annotations

import atexit
import ipaddress
import os
import shutil
import socket
import subprocess
import time
import wave
from pathlib import Path
from typing import Iterator, Optional

import tempfile

import pytest

# Lo primero, antes de importar la app: ninguna prueba puede llegar a la carpeta privada ni al HOME
# reales. Todo lo que dependa de HOME, XDG o LOCALAPPDATA cae en una carpeta temporal.
_SANDBOX = Path(tempfile.mkdtemp(prefix="musica-pruebas-"))
atexit.register(shutil.rmtree, _SANDBOX, ignore_errors=True)
os.environ["HOME"] = str(_SANDBOX / "home")
os.environ["USERPROFILE"] = str(_SANDBOX / "home")
os.environ["XDG_CONFIG_HOME"] = str(_SANDBOX / "config")
os.environ["LOCALAPPDATA"] = str(_SANDBOX / "localappdata")
os.environ["MUSICA_PRIVADO"] = str(_SANDBOX / "privado")
REAL_PRIVATE_NAMES = ("md-time", "MD-Time")  # nada de esto puede aparecer fuera del sandbox

from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadCancelled, DownloadError

from app.jobs import DownloadResult, ItemSpec
from app.main import create_app
from app.safety import MediaInfo

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

# JPEG 1x1 válido para probar la portada sin ffmpeg.
TINY_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707"
    "070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c"
    "1c28372f2c3131343434341c293839342e372e333331ffc0000b0800010001010111"
    "00ffc4001f0000010501010101010100000000000000000102030405060708090a0b"
    "ffc400b5100002010303020403050504040000017d01020300041105122131410613"
    "516107227114328191a1082342b1c11552d1f02433627282090a161718191a252627"
    "28292a3435363738393a434445464748494a535455565758595a636465666768696a"
    "737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aa"
    "b2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6"
    "e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfa28a28a28afff"
    "d9"
)


def ffmpeg_available() -> bool:
    return FFMPEG is not None and FFPROBE is not None


requires_ffmpeg = pytest.mark.skipif(
    not ffmpeg_available(), reason="ffmpeg/ffprobe no están instalados"
)


def run_ffmpeg(*args: str) -> None:
    result = subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"ffmpeg falló: {result.stderr}")


def make_video(path: Path, seconds: float = 1.0) -> Path:
    run_ffmpeg(
        "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=10:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        "-y", str(path),
    )
    return path


def make_audio(path: Path | None = None, seconds: float = 0.5) -> Path:
    target = path or Path("audio.mp3")
    codec = "libmp3lame" if target.suffix == ".mp3" else "aac"
    extra = ["-c:a", codec]
    if target.suffix == ".opus":
        extra = ["-c:a", "libopus"]
    run_ffmpeg(
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        *extra, "-y", str(target),
    )
    return target


def write_tiny_wav(path: Path, seconds: float = 0.2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * int(8000 * seconds))
    return path


def wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    last: Optional[dict] = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in ("done", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"El trabajo {job_id} no terminó: {last}")


def fake_analyzer(url: str, playlist: bool, find_existing) -> dict:
    if "unsupported" in url:
        from app.safety import ApiError

        raise ApiError(422, "unsupported_url", "yt-dlp no reconoce la URL.")
    existing = {
        "video": find_existing("youtube", "vid1", "video"),
        "audio": find_existing("youtube", "vid1", "audio"),
    }
    if playlist or "playlist" in url:
        entries = [
            {
                "index": 1,
                "url": "https://www.youtube.com/watch?v=a1",
                "title": "Uno",
                "thumbnail": "https://i.ytimg.com/vi/a1/hqdefault.jpg",
                "duration": 200.0,
                "available": True,
                "existing": {"video": None, "audio": None},
            },
            {
                "index": 2,
                "url": None,
                "title": "[Private video]",
                "thumbnail": None,
                "duration": None,
                "available": False,
                "existing": {"video": None, "audio": None},
            },
        ]
        return {
            "kind": "playlist",
            "title": "Mi lista",
            "uploader": "Canal",
            "channel_avatar": "https://yt3.ggpht.com/canal=s88",
            "count": len(entries),
            "truncated": False,
            "entries": entries,
        }
    return {
        "kind": "video",
        "url": url,
        "title": "Canción",
        "uploader": "Canal",
        "channel_avatar": "https://yt3.ggpht.com/canal=s88",
        "duration": 215.0,
        "thumbnail": "https://i.ytimg.com/vi/vid1/hqdefault.jpg",
        "existing": existing,
    }


@pytest.fixture(autouse=True)
def no_real_cookies(monkeypatch, tmp_path_factory) -> None:
    """Ninguna prueba lee ni escribe las cookies reales: la carpeta privada es temporal y propia."""
    monkeypatch.delenv("MUSICA_COOKIES", raising=False)
    monkeypatch.delenv("MUSICA_COOKIES_MODE", raising=False)
    monkeypatch.setenv("MUSICA_PRIVADO", str(tmp_path_factory.mktemp("privado") / "privado"))


def pytest_sessionfinish(session, exitstatus) -> None:
    """Si algo creó la carpeta de la app bajo el HOME/XDG de prueba, no era el sandbox: se avisa."""
    stray = [
        str(path.relative_to(_SANDBOX))
        for base in (_SANDBOX / "home", _SANDBOX / "config", _SANDBOX / "localappdata")
        for path in ([base / name for name in REAL_PRIVATE_NAMES] if base.exists() else [])
        if path.exists()
    ]
    if stray:  # pragma: no cover - solo si una prueba usa la ruta por defecto
        print(f"\nAVISO: una prueba escribió en la ruta por defecto de la app: {stray}")


def _is_local_host(host: object) -> bool:
    if not isinstance(host, str):
        return False
    if host in ("localhost", "testserver", ""):
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def block_external_sockets(monkeypatch) -> None:
    """NF7: una prueba que abre un socket a un host no local falla en el acto."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def check(address: object) -> None:
        if isinstance(address, tuple) and address and not _is_local_host(address[0]):
            raise AssertionError(f"Las pruebas no pueden conectarse a un host externo: {address[0]!r}")

    def connect(self, address):
        if self.family != getattr(socket, "AF_UNIX", None):
            check(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        if self.family != getattr(socket, "AF_UNIX", None):
            check(address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and not _is_local_host(host):
            raise AssertionError(f"Las pruebas no pueden resolver un host externo: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def local_dir(tmp_path: Path, monkeypatch) -> Path:
    """Ninguna prueba mira la carpeta de música real."""
    folder = tmp_path / "musica-local"
    folder.mkdir()
    monkeypatch.setenv("MUSICA_LOCAL", str(folder))
    return folder


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    data_dir = tmp_path / "datos"

    def fake_downloader(
        spec: ItemSpec, report, cancel, find_existing
    ) -> DownloadResult:
        if "fail" in spec.url:
            raise DownloadError("Video unavailable")
        if "slow" in spec.url:
            report(stage="downloading", progress=0.1, force=True)
            while not cancel.is_set():
                time.sleep(0.01)
            raise DownloadCancelled()
        if "dup" in spec.url:
            existing = find_existing("youtube", "dup", spec.mode)
            if existing:
                return DownloadResult(duplicate=True, track_id=existing)
        tmp_dir = data_dir / "tmp" / spec.job_id
        media_path = write_tiny_wav(tmp_dir / f"{spec.item_id}.wav")
        cover: Optional[Path] = None
        if "cover" in spec.url:
            cover = tmp_dir / f"{spec.item_id}.jpg"
            cover.write_bytes(TINY_JPEG)
        report(stage="downloading", progress=0.5, downloaded_bytes=5, total_bytes=10, force=True)
        report(stage="processing", progress=None, force=True)
        return DownloadResult(
            kind=spec.mode,
            extractor="youtube",
            source_id="dup" if "dup" in spec.url else (spec.title or spec.url),
            source_url=spec.url,
            title=spec.title or "Canción",
            artist="Canal",
            album=None,
            media=MediaInfo(
                container="wav",
                vcodec=None,
                acodec="pcm_s16le",
                height=None,
                duration=0.2,
                path=media_path,
            ),
            cover=cover,
        )

    app = create_app(
        dist_dir=None,
        data_dir=data_dir,
        analyzer=fake_analyzer,
        downloader=fake_downloader,
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as test_client:
        yield test_client
