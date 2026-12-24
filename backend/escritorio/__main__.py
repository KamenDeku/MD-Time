"""Entrada de MD-Time.exe.

  (sin argumentos)                   abre MD-Time, o trae delante el que ya está abierto
  --elegir-carpeta INICIAL SALIDA    selector de carpetas; escribe {"path": ...} en SALIDA
  --cerrar [--forzar]                cierra el que esté abierto (instalador): 0 cerrado,
                                     2 hay trabajos en curso, 1 no se pudo
  --sin-ventana                      sin ventanas ni avisos (pruebas del instalador)
  --autocomprobar                    el paquete tiene lo necesario: 0 sí, 1 no
"""

from __future__ import annotations

import json
import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from escritorio import dialogos, sistema
from escritorio.config import escribir_json
from escritorio.servidor import trabajos_activos
from escritorio.supervisor import Supervisor
from escritorio.ventana import Ventana

registro = logging.getLogger("md-time")


def preparar_registro(base: Path) -> None:
    (base / "registros").mkdir(parents=True, exist_ok=True)
    destino = RotatingFileHandler(
        base / "registros" / "md-time.log", maxBytes=500_000, backupCount=3, encoding="utf-8")
    destino.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    for viejo in list(registro.handlers):
        registro.removeHandler(viejo)
        viejo.close()
    registro.addHandler(destino)
    registro.setLevel(logging.INFO)


def cerrar(base: Path, forzar: bool, plazo: float = 40) -> int:
    if not sistema.hay_instancia(base):
        return 0
    if not forzar:
        try:
            puerto = int(json.loads((base / "instancia.json").read_text())["port"])
        except (OSError, ValueError, KeyError, TypeError):
            pass  # aún no sirve nada: no hay trabajos
        else:
            if trabajos_activos(f"http://127.0.0.1:{puerto}"):
                return 2
    sistema.dar_orden(base, "salir")
    fin = time.monotonic() + plazo
    while time.monotonic() < fin:
        if not sistema.hay_instancia(base):
            return 0
        time.sleep(0.2)
    return 1


def autocomprobar() -> int:
    try:
        import tkinter

        from app.carpetas import check_pair, find_libraries  # noqa: F401

        tkinter.Tk().destroy()
    except Exception as exc:
        registro.error("autocomprobación: %s: %s", type(exc).__name__, exc)
        return 1
    return 0


def partes() -> dict:
    """Dónde está cada pieza, instalado (PyInstaller) o desde el código."""
    if getattr(sys, "frozen", False):
        instalada = Path(sys.executable).parent
        return {
            "comando": [str(instalada / "md-time-server.exe")],
            "web": Path(sys._MEIPASS) / "web",
            "herramientas": instalada / "herramientas",
            "elegir": sys.executable,
        }
    repo = Path(__file__).resolve().parents[2]
    return {
        "comando": [sys.executable, "-m", "app"], "web": repo / "frontend" / "dist",
        "herramientas": None, "elegir": None,
    }


def main(argv: Optional[list[str]] = None, *, base: Optional[Path] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    base = base or sistema.carpeta_app()
    if argv[:1] == ["--elegir-carpeta"] and len(argv) == 3:
        elegida = dialogos.elegir_carpeta(argv[1])
        escribir_json(Path(argv[2]), {"path": str(Path(elegida)) if elegida else None})
        return 0
    if argv[:1] == ["--cerrar"]:  # sin registro: lo tiene abierto el que corre
        return cerrar(base, "--forzar" in argv)
    preparar_registro(base)
    if argv == ["--autocomprobar"]:
        return autocomprobar()
    sin_ventana = argv == ["--sin-ventana"]
    ui = dialogos.SinUi() if sin_ventana else dialogos.Ui(base)
    ventana = None
    if not sin_ventana:
        edge = sistema.windows.buscar_edge() if sistema.ES_WINDOWS else None
        ventana = Ventana(base / "ventana", edge)
    try:
        return Supervisor(base=base, ui=ui, ventana=ventana, **partes()).ejecutar()
    except Exception as exc:
        # Sin el mensaje: puede llevar rutas del usuario.
        traza = exc.__traceback__
        while traza and traza.tb_next:
            traza = traza.tb_next
        donde = f"{Path(traza.tb_frame.f_code.co_filename).name}:{traza.tb_lineno}" if traza else "?"
        registro.error("fallo inesperado: %s en %s", type(exc).__name__, donde)
        ui.aviso(f"MD-Time no pudo abrirse ({type(exc).__name__}). Vuelve a intentarlo o reinstálalo.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
