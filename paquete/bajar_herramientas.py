"""Baja ffmpeg, ffprobe y node de versión fija y comprueba su SHA-256.

  python paquete/bajar_herramientas.py             deja dist/herramientas y dist/licencias
  python paquete/bajar_herramientas.py --anotar    baja y muestra los hashes; no empaqueta

Sin ``sha256`` en herramientas.json falla: hay que compararlo antes con el que publica cada
proyecto. Solo biblioteca estándar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional

AQUI = Path(__file__).resolve().parent


def descargar(url: str, destino: Path) -> str:
    resumen = hashlib.sha256()
    pedido = urllib.request.Request(url, headers={"User-Agent": "md-time-build"})
    with urllib.request.urlopen(pedido, timeout=120) as origen, destino.open("wb") as salida:
        while bloque := origen.read(1 << 20):
            resumen.update(bloque)
            salida.write(bloque)
    return resumen.hexdigest()


def buscar(zip_: zipfile.ZipFile, nombre: str) -> zipfile.ZipInfo:
    """El archivo con ese nombre más cercano a la raíz (su ruta dentro del zip no se usa)."""
    iguales = [i for i in zip_.infolist() if not i.is_dir() and PurePosixPath(i.filename).name == nombre]
    if not iguales:
        raise ValueError(f"la descarga no trae {nombre}")
    return min(iguales, key=lambda i: len(PurePosixPath(i.filename).parts))


def extraer(zip_: zipfile.ZipFile, nombre: str, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with zip_.open(buscar(zip_, nombre)) as origen, destino.open("wb") as salida:
        shutil.copyfileobj(origen, salida)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifiesto", type=Path, default=AQUI / "herramientas.json")
    parser.add_argument("--destino", type=Path, default=AQUI.parent / "dist")
    parser.add_argument("--anotar", action="store_true")
    args = parser.parse_args(argv)
    lista = json.loads(args.manifiesto.read_text(encoding="utf-8"))["herramientas"]

    sin_hash = [h["nombre"] for h in lista if not h["sha256"]]
    if sin_hash and not args.anotar:
        print(f"ERROR: falta el sha256 de {', '.join(sin_hash)} en {args.manifiesto.name}. "
              "Usa --anotar, compáralo con el que publica cada proyecto y escríbelo.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as temporal:
        bajados = []
        try:
            for h in lista:
                archivo = Path(temporal) / f"{h['nombre']}.zip"
                print(f"Bajando {h['nombre']} {h['version']}: {h['url']}", flush=True)
                real = descargar(h["url"], archivo)
                print(f"  sha256 {real}", flush=True)
                if not args.anotar and real != h["sha256"].lower():
                    raise ValueError(f"el sha256 de {h['nombre']} no coincide: esperaba {h['sha256']}")
                bajados.append((h, archivo))
            if args.anotar:
                print("Nada empaquetado.")
                return 0
            for carpeta in ("herramientas", "licencias"):
                shutil.rmtree(args.destino / carpeta, ignore_errors=True)
            for h, archivo in bajados:
                licencias = args.destino / "licencias"
                with zipfile.ZipFile(archivo) as zip_:
                    for nombre in h["extraer"]:
                        extraer(zip_, nombre, args.destino / "herramientas" / nombre)
                    for nombre in h["licencias"]:
                        extraer(zip_, nombre, licencias / f"{h['nombre']}-{Path(nombre).stem}.txt")
                (licencias / f"{h['nombre']}.txt").write_text(
                    f"{h['nombre']} {h['version']}\nBinarios: {h['url']}\nCódigo fuente: {h['fuente']}\n",
                    encoding="utf-8")
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
