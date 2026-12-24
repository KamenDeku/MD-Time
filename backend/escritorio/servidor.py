"""El proceso ``md-time-server``: variables del contrato, puerto, salud y cierre."""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterable, Optional, Union

from . import sistema
from .config import Config

registro = logging.getLogger("md-time")
# Sin proxy: el del sistema no sabe llegar a 127.0.0.1.
_abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
_ARCHIVO = re.compile(r'^\s*File "([^"]*)", line (\d+), in (\S+)')
_EXCEPCION = re.compile(r"^((?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception|Interrupt))\b")
EN_USO = "MD-Time ya está abierto"


def filtrar(linea: str) -> Optional[str]:
    """Lo único de la salida del servidor que puede ir al registro: la forma de un error.

    Nunca mensajes ni rutas completas: pueden llevar canciones, enlaces o carpetas del usuario."""
    if linea.startswith("Traceback ("):
        return "Traceback"
    archivo = _ARCHIVO.match(linea)
    if archivo:
        nombre = re.split(r"[\\/]", archivo[1])[-1]
        return f"  {nombre}:{archivo[2]} en {archivo[3]}"
    excepcion = _EXCEPCION.match(linea)
    return excepcion[1] if excepcion else None


def puerto_libre(puertos: Iterable[int]) -> Optional[int]:
    for puerto in puertos:
        try:
            socket.create_connection(("127.0.0.1", puerto), timeout=0.3).close()
            continue  # alguien responde
        except OSError:
            pass
        with socket.socket() as prueba:
            if os.name == "nt":
                prueba.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                prueba.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                prueba.bind(("127.0.0.1", puerto))
            except OSError:
                continue
        return puerto
    return None


def trabajos_activos(url: str) -> Optional[bool]:
    """True si queda algo en cola o en marcha (también reintentos); None si no se pudo saber."""
    try:
        with _abrir(f"{url}/api/jobs?limit=500", timeout=10) as respuesta:
            pendientes = list(json.load(respuesta))
        while pendientes:
            trabajo = pendientes.pop()
            if trabajo["status"] in ("queued", "running"):
                return True
            pendientes.extend(trabajo.get("retries") or [])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return False


class Servidor:
    def __init__(
        self, comando: list[str], puerto: int, config: Config, *, privado: Path, web: Optional[Path],
        ruta_config: Path, herramientas: Optional[Path], elegir: Optional[str], aviso: Optional[str],
    ) -> None:
        self.url = f"http://127.0.0.1:{puerto}"
        self.en_uso: Optional[str] = None  # mensaje del servidor con el código 4
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MUSICA_")}
        env.update(
            MUSICA_ESCRITORIO="1", MUSICA_DIR=str(config.data_dir), MUSICA_LOCAL=str(config.music_dir),
            MUSICA_PRIVADO=str(privado), MUSICA_PORT=str(puerto), MUSICA_CONFIG=str(ruta_config),
            PYTHONIOENCODING="utf-8",
        )
        if web:
            env["MUSICA_WEB"] = str(web)
        if elegir:
            env["MUSICA_ELEGIR"] = elegir
        if aviso:
            env["MUSICA_AVISO"] = aviso
        if herramientas:
            env["PATH"] = str(herramientas) + os.pathsep + env.get("PATH", "")
        opciones = {}
        if os.name == "nt":
            # Consola oculta: ffmpeg y node la heredan y no abren ventanas.
            opciones["creationflags"] = subprocess.CREATE_NO_WINDOW
        if len(comando) > 1 and comando[1] == "-m":
            opciones["cwd"] = str(Path(__file__).resolve().parents[1])
        self.grupo = sistema.Grupo(
            comando, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **opciones)
        self._lector = threading.Thread(target=self._leer, daemon=True)
        self._lector.start()

    def _leer(self) -> None:
        """Vacía siempre la tubería (si se llena, el servidor se queda parado)."""
        for cruda in self.grupo.proceso.stdout:
            linea = cruda.decode("utf-8", "replace").rstrip()
            if EN_USO in linea:
                self.en_uso = linea[linea.index(EN_USO):][:300]
            limpia = filtrar(linea)
            if limpia:
                registro.warning("servidor: %s", limpia)

    def codigo(self) -> Optional[int]:
        codigo = self.grupo.proceso.poll()
        if codigo is not None:
            self._lector.join(2)  # que llegue el mensaje del código 4
        return codigo

    def esperar_salud(self, plazo: float, cancelar: Callable[[], bool]) -> Union[str, int]:
        """'ok', 'cancelado', 'plazo' o el código con el que terminó."""
        fin = time.monotonic() + plazo
        while time.monotonic() < fin:
            if cancelar():
                return "cancelado"
            codigo = self.codigo()
            if codigo is not None:
                return codigo
            try:
                with _abrir(f"{self.url}/api/health", timeout=15) as respuesta:
                    if json.load(respuesta).get("status") == "ok":
                        return "ok"
            except (OSError, ValueError, AttributeError):
                pass
            time.sleep(0.1)
        return "plazo"

    def salir(self, plazo: float) -> None:
        """Cierre ordenado; pasado el plazo se termina el proceso."""
        if self.grupo.proceso.poll() is None:
            pedido = urllib.request.Request(
                f"{self.url}/api/desktop/quit", data=b"{}", method="POST",
                headers={"Origin": self.url, "Content-Type": "application/json"},
            )
            try:
                with _abrir(pedido, timeout=plazo):
                    pass
                self.grupo.proceso.wait(plazo)
            except (OSError, subprocess.TimeoutExpired):
                registro.warning("el servidor no se cerró a tiempo; se termina")
        self.terminar()

    def terminar(self) -> None:
        self.grupo.cerrar()
        self._lector.join(2)
