# PyInstaller: MD-Time.exe (supervisor, sin consola) y md-time-server.exe en una sola carpeta.
# Desde la raíz, con el frontend compilado y las herramientas bajadas:
#   pyinstaller paquete/md-time.spec --distpath dist/app --workpath dist/trabajo --noconfirm
# -*- mode: python ; coding: utf-8 -*-

import re
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

PAQUETE = Path(SPECPATH)
REPO = PAQUETE.parent
BACKEND = REPO / "backend"
WEB = REPO / "frontend" / "dist"
ICONO = str(REPO / "frontend" / "public" / "favicon.ico")
DIST = REPO / "dist"
sys.path.insert(0, str(BACKEND))  # para collect_submodules("app")

for necesario in (WEB / "index.html", DIST / "herramientas" / "ffmpeg.exe",
                  DIST / "herramientas" / "ffprobe.exe", DIST / "herramientas" / "node.exe"):
    if not necesario.is_file():
        raise SystemExit(f"Falta {necesario.relative_to(REPO)}: compila el frontend y baja las herramientas.")

VERSION = re.search(r'__version__ = "([\d.]+)"',
                    (BACKEND / "escritorio" / "__init__.py").read_text(encoding="utf-8"))[1]
NUMEROS = tuple(int(n) for n in (VERSION.split(".") + ["0"] * 4)[:4])


def version_de(nombre, descripcion):
    textos = {
        "ProductName": "MD-Time", "FileDescription": descripcion, "FileVersion": VERSION,
        "ProductVersion": VERSION, "OriginalFilename": f"{nombre}.exe", "InternalName": nombre,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=NUMEROS, prodvers=NUMEROS),
        kids=[
            StringFileInfo([StringTable("0c0a04b0", [StringStruct(k, v) for k, v in textos.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0C0A, 1200])]),
        ],
    )


datos, binarios, ocultos = [], [], []
# yt-dlp entero (todos sus extractores) y sus scripts ejs.
for paquete in ("yt_dlp", "yt_dlp_ejs"):
    d, b, h = collect_all(paquete)
    datos += d
    binarios += b
    ocultos += h
# /api/health lee la versión de ejs de los metadatos del paquete.
datos += copy_metadata("yt-dlp-ejs") + copy_metadata("yt-dlp")

servidor = Analysis(
    [str(PAQUETE / "entrada_servidor.py")], pathex=[str(BACKEND)], binaries=binarios, datas=datos,
    hiddenimports=ocultos + collect_submodules("uvicorn") + collect_submodules("app"),
    excludes=["tkinter", "pytest"],
)
# app.carpetas (reglas de carpetas) la importa el supervisor solo al abrir sus ventanas.
supervisor = Analysis(
    [str(PAQUETE / "entrada_app.py")], pathex=[str(BACKEND)], datas=[(str(WEB), "web")],
    hiddenimports=["app.carpetas"], excludes=["pytest"],
)


def ejecutable(analisis, nombre, descripcion, consola, opciones=()):
    return EXE(
        PYZ(analisis.pure), analisis.scripts, list(opciones), exclude_binaries=True, name=nombre,
        console=consola, icon=ICONO, version=version_de(nombre, descripcion), upx=False,
    )


exe_app = ejecutable(supervisor, "MD-Time", "MD-Time", consola=False)
# UTF-8: los nombres de canciones no caben en la página de códigos de la consola.
exe_servidor = ejecutable(servidor, "md-time-server", "MD-Time (servidor)", consola=True,
                          opciones=[("X utf8", None, "OPTION")])

COLLECT(
    exe_app, supervisor.binaries, supervisor.datas,
    exe_servidor, servidor.binaries, servidor.datas,
    name="MD-Time", upx=False,
)

# Fuera de _internal: herramientas y licencias, junto a los ejecutables.
destino = Path(DISTPATH) / "MD-Time"
shutil.copytree(DIST / "herramientas", destino / "herramientas", dirs_exist_ok=True)
shutil.copytree(DIST / "licencias", destino / "licencias", dirs_exist_ok=True)
shutil.copytree(PAQUETE / "licencias", destino / "licencias", dirs_exist_ok=True)
