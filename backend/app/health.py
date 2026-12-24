"""Sondas de versión para /api/health: yt-dlp, ffmpeg, node, ejs (§9)."""

from __future__ import annotations

import functools
import importlib.metadata
import re
import shutil
import subprocess
from typing import Optional

import yt_dlp.version

from .downloads import EJS_PACKAGE, NODE_MIN_VERSION

_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


def yt_dlp_version() -> Optional[str]:
    return yt_dlp.version.__version__


def _binary_version(name: str, args: list[str]) -> Optional[str]:
    """Devuelve la versión del binario o None si no está en PATH o no responde.

    Se ejecuta con una lista de argumentos (sin shell).
    """
    path = shutil.which(name)
    if path is None:
        return None
    try:
        result = subprocess.run(
            [path, *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = (result.stdout or result.stderr or "").strip()
    if result.returncode != 0 or not output:
        return None
    match = _VERSION_RE.search(output.splitlines()[0])
    return match.group(1) if match else output.splitlines()[0]


@functools.lru_cache(maxsize=1)
def ffmpeg_version() -> Optional[str]:
    # La primera línea es "ffmpeg version 6.1.1-... Copyright ..."
    return _binary_version("ffmpeg", ["-version"])


@functools.lru_cache(maxsize=1)
def node_version() -> Optional[str]:
    # "v22.12.0" -> "22.12.0"
    return _binary_version("node", ["--version"])


@functools.lru_cache(maxsize=1)
def ejs_version() -> Optional[str]:
    # El paquete yt-dlp-ejs debe coincidir con yt-dlp[default] (§9).
    try:
        return importlib.metadata.version(EJS_PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return None


def _version_tuple(text: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", text)
    return tuple(int(number) for number in numbers[:3]) or (0,)


def js_runtime() -> Optional[str]:
    """``node 26.13.1`` si Node existe y es al menos 22.0.0; si no, None."""
    version = node_version()
    if version is None:
        return None
    if _version_tuple(version) < NODE_MIN_VERSION:
        return None
    return f"node {version}"


def health_payload() -> dict[str, Optional[str]]:
    return {
        "status": "ok",
        "yt_dlp": yt_dlp_version(),
        "ffmpeg": ffmpeg_version(),
        "node": node_version(),
        "js_runtime": js_runtime(),
        "ejs": ejs_version(),
    }
