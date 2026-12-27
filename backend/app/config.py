"""Ajustes de arranque que también usa la API (puerto de escucha)."""

import json
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Iterable, Optional

DEFAULT_PORT = 8765
EXIT_DATA_DIR = 3  # carpeta de datos sin permiso de escritura


def port_from_env() -> int:
    """Puerto de escucha: ``MUSICA_PORT`` validado (1-65535); 8765 si no se define."""
    raw = os.environ.get("MUSICA_PORT", "").strip()
    if not raw:
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        raise SystemExit(f"MUSICA_PORT no es un número entero: {raw!r}") from None
    if not 1 <= port <= 65535:
        raise SystemExit(f"MUSICA_PORT fuera de rango (1-65535): {port}")
    return port


def public_port_from_env() -> Optional[int]:
    """Puerto por el que el navegador llega a la app cuando Docker lo publica distinto
    del interno (``MUSICA_PUERTO_PUBLICO``, 1-65535). Sin definir, no hay ninguno extra."""
    raw = os.environ.get("MUSICA_PUERTO_PUBLICO", "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        raise SystemExit(f"MUSICA_PUERTO_PUBLICO no es un número entero: {raw!r}") from None
    if not 1 <= port <= 65535:
        raise SystemExit(f"MUSICA_PUERTO_PUBLICO fuera de rango (1-65535): {port}")
    return port


def private_dir() -> Path:
    """Carpeta privada de la app (cookies guardadas desde Ajustes), fuera de datos y música.

    ``MUSICA_PRIVADO`` manda (Docker y pruebas). Si no: ``%LOCALAPPDATA%\\MD-Time\\privado`` en Windows y
    ``$XDG_CONFIG_HOME/md-time/privado`` o ``~/.config/md-time/privado`` en Linux. Solo calcula la ruta."""
    configured = os.environ.get("MUSICA_PRIVADO", "").strip()
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "MD-Time" / "privado"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".config") / "md-time" / "privado"


def allowed_origins(port: int, public_port: Optional[int] = None) -> set[str]:
    """Origin aceptados: solo este equipo y solo los puertos de MD-Time (y el de Vite).

    Con ``public_port`` (Docker) el navegador llega solo por ese puerto, así que el interno
    no se acepta: en Windows el 8765 puede estar ocupado por otro programa. Sin él, vale el puerto de escucha."""
    ports = {5173, public_port if public_port is not None else port}
    return {f"http://{host}:{p}" for host in ("127.0.0.1", "localhost") for p in ports}


PORT = port_from_env()
PUBLIC_PORT = public_port_from_env()


def check_data_dir(data_dir: Path) -> None:
    """La carpeta de datos debe existir y poder escribirse; si no, sale con un aviso corto (código 3).

    Sin traza: el usuario necesita saber qué hacer, no dónde falló Python. No crea nada dentro de una
    carpeta que no se puede escribir."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=data_dir):
            pass
    except OSError as exc:
        if os.environ.get("MUSICA_ESCRITORIO") == "1":
            ayuda = "Revisa que la carpeta exista y que tengas permiso de escritura en ella."
        else:
            ayuda = (
                "En Windows suele pasar si Docker acaba de encender y aún no conectó tus carpetas: "
                "espera unos segundos y vuelve a abrir MD-Time. Si sigue igual, revisa que MUSICA_DIR "
                "en .env apunte a una carpeta tuya con permiso de escritura."
            )
        print(
            f"ERROR: no puedo escribir en la carpeta de datos {data_dir} ({exc.strerror or exc}). {ayuda}",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(EXIT_DATA_DIR) from None


# -- elección de IA para sugerir nombres (ia.json, carpeta privada) --------------------------------------
AI_FILE = "ia.json"
AI_RUNNERS = ("auto", "native", "wsl")
AI_MODEL_RE = re.compile(r"^[A-Za-z0-9._:-]{0,64}$")
AI_DISTRO_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
AI_DEFAULT_PROVIDER = "claude"


def ai_config_path() -> Path:
    return private_dir() / AI_FILE


def ai_defaults() -> dict:
    return {
        "version": 1,
        "enabled": False,
        "provider": AI_DEFAULT_PROVIDER,
        "model": "",
        "style_examples": True,
        "runner": "auto",
        "wsl_distro": "",
    }


def ai_normalize(raw: object, providers: Iterable[str]) -> dict:
    """Valida un ``ia.json``. Lanza ``ValueError`` si algo no es válido (no corrige nada)."""
    if not isinstance(raw, dict):
        raise ValueError("no es un objeto")
    result = ai_defaults()
    for key in ("enabled", "style_examples"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ValueError(key)
            result[key] = raw[key]
    if "provider" in raw:
        if raw["provider"] not in tuple(providers):
            raise ValueError("provider")
        result["provider"] = raw["provider"]
    if "model" in raw:
        if not isinstance(raw["model"], str) or not AI_MODEL_RE.match(raw["model"]):
            raise ValueError("model")
        result["model"] = raw["model"]
    if "runner" in raw:
        if raw["runner"] not in AI_RUNNERS:
            raise ValueError("runner")
        result["runner"] = raw["runner"]
    if "wsl_distro" in raw:
        distro = raw["wsl_distro"]
        if not isinstance(distro, str) or (distro and not AI_DISTRO_RE.match(distro)):
            raise ValueError("wsl_distro")
        result["wsl_distro"] = distro
    return result


def load_ai_config(providers: Iterable[str]) -> tuple[dict, Optional[str]]:
    """``ia.json`` y un aviso si no sirve. Ausente = apagada sin aviso; roto o inválido = apagada con aviso.

    Nunca lanza: una IA mal configurada no puede tumbar la app."""
    providers = tuple(providers)
    path = ai_config_path()
    try:
        if not os.path.lexists(path):
            return ai_defaults(), None
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024:
            raise ValueError("no es un archivo normal")
        return ai_normalize(json.loads(path.read_text(encoding="utf-8-sig")), providers), None
    except (OSError, ValueError, RecursionError):
        return ai_defaults(), "El archivo ia.json no se puede usar; la IA queda apagada."


def save_ai_config(values: dict, providers: Iterable[str]) -> dict:
    """Guarda ``ia.json`` (temporal 0600, fsync, os.replace). Lanza ``ValueError`` u ``OSError``."""
    data = ai_normalize(values, providers)
    directory = ai_config_path().parent
    directory.mkdir(parents=True, exist_ok=True)
    temp = directory / f"guardando-ia-{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(data, target, ensure_ascii=False, indent=2)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temp, ai_config_path())
    finally:
        temp.unlink(missing_ok=True)
    return data
