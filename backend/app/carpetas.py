"""Reglas de carpetas de datos y de música (las de ``windows/Carpetas.ps1``, en Python).

Solo comprueba: no crea, mueve, copia ni borra nada. Sirve a la app de escritorio y a su supervisor, por eso
importa solo la biblioteca estándar. Las rutas se entienden según el sistema donde corre: en Windows con letra de
unidad; en Linux (pruebas) absolutas con «/». Las de red se rechazan en los dos.
"""

from __future__ import annotations

import ntpath
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SUBCARPETA = "MD-Time"
BASE_DE_DATOS = "musica.db"
MARCA = ".md-time-en-uso.json"  # la de ``enuso``; este módulo no importa nada de la app
_WINDOWS = os.name == "nt"
_NUBE = tuple(
    re.compile(patron, re.IGNORECASE)
    for patron in (r"^OneDrive", r"^Dropbox$", r"^Google ?Drive", r"^iCloud", r"^MEGA$", r"^pCloud")
)
_DRIVE_REMOTE = 4  # GetDriveTypeW

AVISO_NUBE = (
    "Esa carpeta está en OneDrive u otra nube. Los programas de sincronización pueden bloquear o duplicar "
    "archivos de la base de datos; se recomienda otra."
)


@dataclass(frozen=True)
class Verdict:
    """``ok`` = el par se puede usar. ``library`` = la carpeta de datos ya tiene una biblioteca."""

    ok: bool
    code: str
    message: str
    warnings: list[str] = field(default_factory=list)
    library: bool = False


def _no(code: str, message: str) -> Verdict:
    return Verdict(False, code, message)


# -- rutas ------------------------------------------------------------------


def ruta_completa(ruta: str) -> Optional[str]:
    """Ruta absoluta y normalizada, o ``None`` si no es absoluta (de unidad, de red o, en Linux, con «/»)."""
    texto = (ruta or "").strip().strip('"')
    if not texto:
        return None
    if es_de_red(texto):
        return texto
    if _WINDOWS:
        texto = texto.replace("/", "\\")
        if not re.match(r"^[A-Za-z]:\\", texto):
            return None
    elif not texto.startswith("/"):
        return None
    try:
        return os.path.abspath(texto)  # en Windows, como GetFullPath
    except (OSError, ValueError):
        return None


def es_de_red(ruta: str) -> bool:
    return ruta.replace("/", "\\").startswith("\\\\")


def _unidad_de_red(completa: str) -> bool:
    if not _WINDOWS:
        return False
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(completa[:3]) == _DRIVE_REMOTE


def _clave(ruta: str) -> str:
    if _WINDOWS:
        ruta = ruta.lower()
    return ruta.rstrip("/\\") or os.sep


def _formas(ruta: str) -> set[str]:
    """La ruta escrita y la real: un enlace (o junction) no sirve para saltarse «una dentro de otra»."""
    formas = {_clave(ruta)}
    try:
        formas.add(_clave(os.path.realpath(ruta)))
    except (OSError, ValueError):
        pass
    return formas


def misma_carpeta(a: str, b: str) -> bool:
    if _formas(a) & _formas(b):
        return True
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def dentro_de(hijo: str, padre: str) -> bool:
    """``True`` si ``hijo`` está dentro de ``padre`` (no si es la misma)."""
    return any(
        h != p and h.startswith(p.rstrip(os.sep) + os.sep) for h in _formas(hijo) for p in _formas(padre)
    )


def es_raiz_de_disco(ruta: str) -> bool:
    texto = ruta.strip().strip('"')
    if re.match(r"^[A-Za-z]:[\\/]*$", texto):
        return True
    return bool(texto) and texto.startswith("/") and not texto.strip("/")


def raices_de_nube() -> list[str]:
    nombres = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
    return [os.environ[n] for n in nombres if os.environ.get(n)]


def en_nube(completa: str, raices: Optional[list[str]] = None) -> bool:
    for raiz in raices_de_nube() if raices is None else raices:
        if raiz and (misma_carpeta(completa, raiz) or dentro_de(completa, raiz)):
            return True
    partes = re.split(r"[\\/]", completa)
    return any(patron.search(parte) for parte in partes for patron in _NUBE)


def _carpetas_del_sistema() -> list[str]:
    if not _WINDOWS:
        return ["/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr"]
    env = os.environ
    carpetas = [env.get(n, "") for n in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")]
    local = env.get("LOCALAPPDATA", "")
    if local:  # lo propio de la app: el programa y sus ajustes
        carpetas += [ntpath.join(local, "Programs", "MD-Time"), ntpath.join(local, "MD-Time-App")]
    return [c for c in carpetas if c]


def _rechazo_comun(ruta: str) -> tuple[Optional[str], Optional[Verdict]]:
    """Lo que vale para datos y música. Devuelve la ruta completa, o el motivo del rechazo."""
    if es_raiz_de_disco(ruta or ""):
        return None, _no("drive_root", "No uses la raíz de un disco. Elige una carpeta dentro de él.")
    completa = ruta_completa(ruta)
    if completa is None:
        return None, _no("invalid_path", "Escribe una ruta completa, por ejemplo C:\\Users\\TU-USUARIO\\Music.")
    if es_de_red(completa) or _unidad_de_red(completa) or es_de_red(os.path.realpath(completa)):
        return None, _no(
            "network", "No puedo usar una carpeta de red ni de WSL (\\\\wsl$). Elige una carpeta de este equipo."
        )
    if es_raiz_de_disco(completa):
        return None, _no("drive_root", "No uses la raíz de un disco. Elige una carpeta dentro de él.")
    if _WINDOWS and not os.path.exists(completa[:3]):
        return None, _no("missing_drive", "No encuentro esa unidad.")
    for sistema in _carpetas_del_sistema():
        if misma_carpeta(completa, sistema) or dentro_de(completa, sistema):
            return None, _no("system_folder", "Esa carpeta es del sistema o de un programa. Elige una tuya.")
    return completa, None


def _vacia(carpeta: str) -> bool:
    """La marca de «en uso» que dejó un cierre de golpe no cuenta."""
    with os.scandir(carpeta) as entradas:
        return all(entrada.name.startswith(MARCA) for entrada in entradas)


# -- clasificar -------------------------------------------------------------


def check_music(music: Path | str) -> Verdict:
    """La carpeta de música tiene que existir, ser local y poder leerse. Nunca se escribe."""
    completa, rechazo = _rechazo_comun(str(music))
    if rechazo:
        return rechazo
    if not os.path.isdir(completa):
        return _no("music_missing", "Esa carpeta no existe. Elige la carpeta donde tienes tu música.")
    try:
        _vacia(completa)  # basta con que se pueda recorrer
    except OSError:
        return _no("music_unreadable", "No tengo permiso para leer esa carpeta. Elige otra.")
    return Verdict(True, "ok", "Se usará para buscar tu música.")


def check_data(data: Path | str, music: Optional[Path | str] = None) -> Verdict:
    """La carpeta de datos: nueva (no existe o vacía), biblioteca existente o rechazada.

    Con otras cosas dentro da ``subfolder``: no se usa tal cual, se puede proponer ``data/MD-Time``."""
    completa, rechazo = _rechazo_comun(str(data))
    if rechazo:
        return rechazo
    musica = ruta_completa(str(music)) if music else None
    if musica:
        if misma_carpeta(completa, musica):
            return _no("same_folder", "Esa es la carpeta de tu música. Las descargas necesitan su propia carpeta.")
        if dentro_de(musica, completa):
            return _no(
                "data_contains_music",
                "Esa carpeta contiene a la de tu música. Elige una carpeta aparte o una dentro de la música.",
            )
    if os.path.isfile(completa):
        return _no("not_a_folder", "Eso es un archivo, no una carpeta.")
    avisos = [AVISO_NUBE] if en_nube(completa) else []
    if not os.path.isdir(completa):
        return Verdict(True, "ok", "Se creará una biblioteca nueva en esta carpeta.", avisos)
    try:
        vacia = _vacia(completa)
    except OSError:
        return _no("unreadable", "No puedo leer esa carpeta. Elige otra.")
    if vacia:
        return Verdict(True, "ok", "Carpeta vacía: se usará para una biblioteca nueva.", avisos)
    if os.path.isfile(os.path.join(completa, BASE_DE_DATOS)):
        mensaje = "Aquí ya hay una biblioteca de MD-Time. Se usará tal como está."
        return Verdict(True, "ok", mensaje, avisos, library=True)
    return Verdict(
        False, "subfolder", "Esa carpeta ya tiene otros archivos, así que MD-Time no la usará directamente.", avisos
    )


def check_pair(data: Path, music: Path) -> Verdict:
    """Veredicto del par (datos, música). El mensaje es el de la carpeta de datos si todo va bien."""
    musica = check_music(music)
    if not musica.ok:
        return musica
    return check_data(data, music)


def find_libraries(music: Path) -> list[Path]:
    """Bibliotecas ya existentes en la carpeta de música o justo dentro de ella («MD-Time» primero)."""
    raiz = Path(music)
    try:
        hijas = [hija for hija in raiz.iterdir() if hija.is_dir() and not hija.name.startswith(".")]
    except OSError:
        return []
    hijas.sort(key=lambda p: (p.name.lower() != SUBCARPETA.lower(), p.name.lower()))
    return [carpeta for carpeta in (*hijas, raiz) if (carpeta / BASE_DE_DATOS).is_file()]
