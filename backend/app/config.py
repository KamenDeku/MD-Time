"""Ajustes de arranque que también usa la API (puerto de escucha)."""

import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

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
