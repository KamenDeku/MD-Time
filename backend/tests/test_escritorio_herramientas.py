"""``paquete/bajar_herramientas.py`` con descargas locales (file://) inventadas."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import zipfile
from pathlib import Path

import pytest

PAQUETE = Path(__file__).resolve().parents[2] / "paquete"
spec = importlib.util.spec_from_file_location("bajar_herramientas", PAQUETE / "bajar_herramientas.py")
bajar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bajar)


def manifiesto(tmp_path: Path, sha256="bueno", nombres=("ffmpeg.exe",)) -> Path:
    archivo = tmp_path / "f.zip"
    with zipfile.ZipFile(archivo, "w") as z:
        z.writestr("ffmpeg-1/bin/ffmpeg.exe", b"binario")
        z.writestr("ffmpeg-1/LICENSE", b"GPL")
        z.writestr("ffmpeg-1/doc/otra.txt", b"no")
    if sha256 == "bueno":
        sha256 = hashlib.sha256(archivo.read_bytes()).hexdigest()
    ruta = tmp_path / "herramientas.json"
    ruta.write_text(json.dumps({"herramientas": [{
        "nombre": "ffmpeg", "version": "1", "url": archivo.as_uri(), "sha256": sha256,
        "extraer": list(nombres), "licencias": ["LICENSE"], "fuente": "https://ejemplo.invalid",
    }]}), encoding="utf-8")
    return ruta


def ejecutar(tmp_path: Path, ruta: Path, *extra: str) -> int:
    return bajar.main(["--manifiesto", str(ruta), "--destino", str(tmp_path / "out"), *extra])


def test_extrae_solo_lo_pedido_y_las_licencias(tmp_path):
    assert ejecutar(tmp_path, manifiesto(tmp_path)) == 0
    salida = sorted(p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*") if p.is_file())
    assert salida == ["herramientas/ffmpeg.exe", "licencias/ffmpeg-LICENSE.txt", "licencias/ffmpeg.txt"]
    assert "https://ejemplo.invalid" in (tmp_path / "out" / "licencias" / "ffmpeg.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("sha256", [None, "0" * 64])
def test_sin_hash_o_con_otro_hash_no_empaqueta(tmp_path, sha256):
    assert ejecutar(tmp_path, manifiesto(tmp_path, sha256)) == 1
    assert not (tmp_path / "out").exists()


def test_anotar_muestra_el_hash_y_no_empaqueta(tmp_path, capsys):
    ruta = manifiesto(tmp_path, None)
    assert ejecutar(tmp_path, ruta, "--anotar") == 0
    assert hashlib.sha256((tmp_path / "f.zip").read_bytes()).hexdigest() in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_falta_un_archivo_en_la_descarga(tmp_path):
    assert ejecutar(tmp_path, manifiesto(tmp_path, nombres=("ffprobe.exe",))) == 1


def test_el_manifiesto_real():
    datos = json.loads((PAQUETE / "herramientas.json").read_text(encoding="utf-8"))["herramientas"]
    extraidos = {n for h in datos for n in h["extraer"]}
    assert extraidos == {"ffmpeg.exe", "ffprobe.exe", "node.exe"}
    for h in datos:
        assert h["url"].startswith("https://") and h["version"] in h["url"] and h["licencias"]
        assert h["sha256"] is None or re.fullmatch(r"[0-9a-f]{64}", h["sha256"])
