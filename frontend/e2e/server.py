"""Servidor SOLO para las pruebas de navegador: analizador y descargador falsos.

Vive fuera de ``backend/app``: producción no lo importa ni lo copia la imagen Docker.
Usa la app real (middleware incluido) con datos en una carpeta temporal y sin red.
"""

from __future__ import annotations

import array
import atexit
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

# Lo primero: la carpeta privada (cookies guardadas) es temporal. Nunca la real del usuario.
_PRIVATE = tempfile.mkdtemp(prefix="musica-e2e-privado-")
atexit.register(shutil.rmtree, _PRIVATE, ignore_errors=True)
os.environ["MUSICA_PRIVADO"] = str(Path(_PRIVATE) / "privado")
# El navegador manda Origin con el puerto de la prueba: debe estar entre los permitidos
# (las cookies exigen Origin propio, no basta Sec-Fetch-Site).
os.environ["MUSICA_PORT"] = sys.argv[1]
# Rutas «del equipo» inventadas, solo para que Ajustes las muestre como texto (la app nunca las abre).
os.environ["MUSICA_DIR_ANFITRION"] = "C:/Users/TU-USUARIO/Music/MD-Time"
os.environ["MUSICA_LOCAL_ANFITRION"] = "C:/Users/TU-USUARIO/Music"

import uvicorn
from yt_dlp.utils import DownloadCancelled

from app import downloads
from app import ai_names
from app.jobs import DownloadResult
from app.main import create_app
from app.safety import ApiError, MediaInfo

PORT = int(sys.argv[1])
DIST = Path(sys.argv[2]) if len(sys.argv) > 2 else None  # copia del build (pwa.spec.ts)


def _param(url: str, name: str) -> str:
    return parse_qs(urlsplit(url).query).get(name, [""])[0]


def _channel(name: str) -> dict:
    return {"channel": f"Canal {name}", "channel_url": f"https://www.youtube.com/channel/{name}"}


def avatar_fetcher(channel_url: str) -> str:
    return f"https://avatars.example/{channel_url.rsplit('/', 1)[-1]}.png"


LONG_LIST = re.compile(r"long(u?)(\d+)$")


def analyzer(url: str, playlist: bool, find_existing, start: int | None = None) -> dict:
    def existing(source_id: str) -> dict:
        return {kind: find_existing("youtube", source_id, kind) for kind in ("video", "audio")}

    base = {"uploader": "Canal de prueba", "channel_avatar": None, "channel_url": None}
    listed = _param(url, "list")
    if not listed:
        video_id = _param(url, "v")
        return {
            **base,
            "kind": "video",
            "url": url,
            "title": f"Canción {video_id}",
            "channel_url": f"https://www.youtube.com/channel/{video_id}",
            "duration": 215.0,
            "thumbnail": None,
            "existing": existing(video_id),
        }
    long_list = LONG_LIST.search(listed)
    if long_list:
        # "long1234": 1234 canciones, con total; "longu1234": sin total. Como el análisis
        # real, devuelve el bloque de 500 que empieza en ``start`` (validado igual).
        size = int(long_list.group(2))
        first, last = downloads.playlist_block(start)
        shown = range(first, min(last, size) + 1)
        more = size > last
        capped = more and last >= downloads.safety.MAX_PLAYLIST_ITEMS
        return {
            **base,
            "kind": "playlist",
            "title": f"Lista {listed}",
            "count": len(shown),
            "start": first,
            "total": None if (long_list.group(1) and more) else size,
            "has_more": more and not capped,
            "limit_reached": capped,
            "max_items": downloads.safety.MAX_PLAYLIST_ITEMS,
            "truncated": more,
            "entries": [
                {
                    "index": n,
                    "url": f"https://www.youtube.com/watch?v={listed}-{n}",
                    "title": f"Pista {n} {listed}",
                    "thumbnail": None,
                    "duration": 200.0,
                    "available": n % 97 != 0,  # algunos privados
                    **_channel(f"{listed}-{n % 200}"),
                    "existing": existing(f"{listed}-{n}"),
                }
                for n in shown
            ],
        }
    # "?list=500-x" da 500 elementos; cualquier otra lista, 3.
    count = 500 if listed.startswith("500") else 3
    entries = [
        {
            "index": n,
            "url": f"https://www.youtube.com/watch?v={listed}-{n}",
            "title": f"Pista {n} {listed}",
            "thumbnail": None,
            "duration": 200.0,
            "available": True,
            **_channel(f"{listed}-{n % 200}"),
            "existing": existing(f"{listed}-{n}"),
        }
        for n in range(1, count + 1)
    ]
    return {
        **base,
        "kind": "playlist",
        "title": f"Lista {listed}",
        "count": count,
        "truncated": False,
        "entries": entries,
    }


def searcher(query: str) -> list[dict]:
    """Búsqueda falsa: "lento" tarda y "nada" no devuelve resultados."""
    if "lento" in query:
        time.sleep(1.5)
    if "nada" in query:
        return []
    return [
        {"title": f"{query} (From \"Serie Falsa\")", "channel": "Canal de prueba",
         "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"},
        {"title": f"Serie Falsa Opening - {query}", "channel": "Otro canal",
         "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"},
    ]


def thumbnail_fetcher(_video_id: str) -> bytes:
    """Miniatura falsa: un JPEG rojo generado aquí, sin red."""
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=red:size=64x36",
         "-frames:v", "1", "-f", "mjpeg", "pipe:1"],
        check=True, capture_output=True,
    ).stdout


def make_local(folder: Path) -> Path:
    """Música propia sintética: dos tonos bajos (uno en subcarpeta) y un archivo roto."""
    (folder / "Discos").mkdir(parents=True)
    for name in ("Discos/propia.mp3", "suelta.flac"):
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
             "-i", "sine=frequency=440:duration=5", "-af", "volume=0.05", str(folder / name)],
            check=True,
        )
    (folder / "rota.wav").write_bytes(b"no soy audio")
    return folder


def make_ai_provider(provider_id: str):
    """Proveedor de IA falso: Copilot instalado, Claude sin instalar (para probar ambos estados)."""

    class FakeProvider:
        id = provider_id
        label = "Claude Code" if provider_id == "claude" else "GitHub Copilot CLI"

        def available(self) -> ai_names.Availability:
            if provider_id == "copilot":
                return ai_names.Availability(True, "1.0-falso", "")
            return ai_names.Availability(False, "", "no encontrado")

        def suggest(self, items, style, deadline):
            # «IA-FALLA» en el título o nombre de archivo fuerza un fallo de fila determinista.
            return [
                ai_names.AiResult(item.key, None, "failed")
                if "IA-FALLA" in item.title
                else ai_names.AiResult(item.key, f"{item.title} - IA", None)
                for item in items
            ]

    return FakeProvider()


def make_downloader(data_dir: Path):
    def download(spec, report, cancel, find_existing) -> DownloadResult:
        video_id = _param(spec.url, "v")
        if video_id.startswith("slow"):  # se queda a medias hasta que la cancelen
            report(stage="downloading", progress=0.4, force=True)
            cancel.wait()
            raise DownloadCancelled()
        if video_id.startswith("bot"):
            raise ApiError(
                502,
                "extractor_error",
                "\x1b[0;31mERROR:\x1b[0m [youtube] " + video_id
                + ": Sign in to confirm you’re not a bot. Use --cookies-from-browser…",
            )
        if video_id.startswith("unavail"):
            raise ApiError(
                502,
                "extractor_error",
                "\x1b[0;31mERROR:\x1b[0m [youtube] " + video_id + ": Video unavailable",
            )
        tmp_dir = data_dir / "tmp" / spec.job_id
        tmp_dir.mkdir(parents=True, exist_ok=True)
        if spec.mode == "video":  # MP4 real y corto para el editor de video
            path = tmp_dir / f"{spec.item_id}.mp4"
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error",
                 "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=10",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
                check=True,
            )
            media = MediaInfo("mp4", "h264", "aac", 90, 10.0, path)
        else:
            path = tmp_dir / f"{spec.item_id}.wav"
            tone = (int(12000 * math.sin(n / 3) * (n % 8000) / 8000) for n in range(80000))
            with wave.open(str(path), "wb") as handle:  # WAV real: ffmpeg lo exporta
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(array.array("h", tone).tobytes())
            media = MediaInfo("wav", None, "pcm_s16le", None, 10.0, path)
        return DownloadResult(
            kind=spec.mode,
            extractor="youtube",
            source_id=video_id,
            source_url=spec.url,
            title=spec.title,
            artist="Canal de prueba",
            channel="Canal de prueba",
            channel_url=f"https://www.youtube.com/channel/{video_id}",
            media=media,
        )

    return download


def main() -> None:
    # uvicorn reenvía SIGTERM al terminar; así se ejecuta la limpieza del temporal.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="musica-e2e-", ignore_cleanup_errors=True) as tmp:
        data_dir = Path(tmp)
        app = create_app(
            dist_dir=DIST,
            data_dir=data_dir,
            analyzer=analyzer,
            downloader=make_downloader(data_dir),
            avatar_fetcher=avatar_fetcher,
            launcher=lambda _path: False,
            searcher=searcher,
            thumbnail_fetcher=thumbnail_fetcher,
            local_dir=make_local(data_dir / "mi-musica"),
            ai_provider_factory=lambda cfg: make_ai_provider(cfg["provider"]),
        )
        # El SSE abierto no debe retrasar el apagado.
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning",
                    timeout_graceful_shutdown=1)


if __name__ == "__main__":
    main()
