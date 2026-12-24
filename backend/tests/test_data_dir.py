"""Carpeta de datos sin permiso de escritura: aviso corto en español, código 3, sin traza ni biblioteca vacía."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import EXIT_DATA_DIR, check_data_dir

BACKEND = Path(__file__).resolve().parents[1]
ES_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def _solo_lectura(path: Path) -> None:
    path.mkdir()
    path.chmod(0o500)


@pytest.mark.skipif(sys.platform == "win32" or ES_ROOT, reason="necesita permisos POSIX y no ser root")
def test_carpeta_sin_escritura_sale_con_codigo_3_y_aviso(tmp_path, capsys):
    datos = tmp_path / "datos"
    _solo_lectura(datos)
    try:
        with pytest.raises(SystemExit) as exc:
            check_data_dir(datos)
    finally:
        datos.chmod(0o700)
    assert exc.value.code == EXIT_DATA_DIR == 3
    err = capsys.readouterr().err
    assert "no puedo escribir en la carpeta de datos" in err
    assert "Traceback" not in err
    assert list(datos.iterdir()) == []


def test_ruta_que_es_un_archivo_tambien_avisa(tmp_path, capsys):
    archivo = tmp_path / "datos"
    archivo.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        check_data_dir(archivo)
    assert exc.value.code == 3
    assert "no puedo escribir" in capsys.readouterr().err


def test_carpeta_escribible_pasa_y_no_deja_restos(tmp_path):
    datos = tmp_path / "datos"
    datos.mkdir()
    check_data_dir(datos)
    assert list(datos.iterdir()) == []


def test_crea_la_carpeta_propia_si_falta(tmp_path):
    check_data_dir(tmp_path / "a" / "datos")
    assert (tmp_path / "a" / "datos").is_dir()


@pytest.mark.skipif(sys.platform == "win32" or ES_ROOT, reason="necesita permisos POSIX y no ser root")
def test_python_m_app_sale_con_3_sin_traza_y_sin_biblioteca(tmp_path):
    datos = tmp_path / "datos"
    _solo_lectura(datos)
    env = {**os.environ, "MUSICA_DIR": str(datos), "MUSICA_PORT": "8799"}
    try:
        r = subprocess.run(
            [sys.executable, "-m", "app"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=30,
        )
    finally:
        datos.chmod(0o700)
    assert r.returncode == 3
    assert "no puedo escribir en la carpeta de datos" in r.stderr
    assert "Traceback" not in r.stderr + r.stdout
    assert not (datos / "biblioteca").exists()
