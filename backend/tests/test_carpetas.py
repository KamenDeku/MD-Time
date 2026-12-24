"""Reglas de carpetas: los casos de «Clasificar carpetas» de ``windows/Carpetas.Pruebas.ps1``."""

from __future__ import annotations

import hashlib
import os
import string
import subprocess
import sys
from pathlib import Path

import pytest

from app import carpetas
from app.carpetas import check_data, check_music, check_pair, find_libraries

WINDOWS = sys.platform == "win32"
BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_real_cloud(monkeypatch):
    for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(name, raising=False)


def folder(path: Path, *files: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for name in files:
        (path / name).write_text("x", encoding="utf-8")
    return path


def snapshot(path: Path) -> list:
    return [
        (p.relative_to(path).as_posix(), "" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
        for p in sorted(path.rglob("*"))
    ]


def test_no_existe_es_nueva_y_no_se_crea(tmp_path: Path):
    verdict = check_data(tmp_path / "MD-Time")
    assert (verdict.ok, verdict.code, verdict.library) == (True, "ok", False)
    assert not (tmp_path / "MD-Time").exists()


def test_vacia_es_nueva(tmp_path: Path):
    verdict = check_data(folder(tmp_path / "c"))
    assert verdict.ok and not verdict.library


def test_la_marca_de_un_cierre_de_golpe_no_ocupa_la_carpeta(tmp_path: Path):
    assert check_data(folder(tmp_path / "c", carpetas.MARCA)).ok


def test_con_musica_db_es_existente_con_el_aviso_exacto(tmp_path: Path):
    verdict = check_data(folder(tmp_path / "c", "musica.db", "otra.txt"))
    assert verdict.ok and verdict.library
    assert verdict.message == "Aquí ya hay una biblioteca de MD-Time. Se usará tal como está."


def test_con_otras_cosas_pide_subcarpeta(tmp_path: Path):
    verdict = check_data(folder(tmp_path / "c", "foto.jpg"))
    assert (verdict.ok, verdict.code) == (False, "subfolder")
    assert check_data(tmp_path / "c" / "MD-Time").ok


def test_una_carpeta_oculta_tambien_cuenta_como_otras_cosas(tmp_path: Path):
    folder(tmp_path / "c" / ".oculta")
    assert check_data(tmp_path / "c").code == "subfolder"


def test_subcarpeta_con_otras_cosas_o_ya_biblioteca(tmp_path: Path):
    folder(tmp_path / "a" / "MD-Time", "x.txt")
    assert check_data(tmp_path / "a" / "MD-Time").code == "subfolder"
    folder(tmp_path / "b" / "MD-Time", "musica.db")
    assert check_data(tmp_path / "b" / "MD-Time").library


def test_es_la_carpeta_de_musica(tmp_path: Path):
    music = folder(tmp_path / "Musica")
    assert check_data(music, music).code == "same_folder"
    assert check_data(str(music) + os.sep, music).code == "same_folder"
    if WINDOWS:
        assert check_data(str(music).upper(), music).code == "same_folder"


def test_contiene_a_la_de_musica(tmp_path: Path):
    music = folder(tmp_path / "c" / "Musica")
    assert check_data(tmp_path / "c", music).code == "data_contains_music"


def test_dentro_de_la_de_musica_se_acepta(tmp_path: Path):
    music = folder(tmp_path / "Musica")
    assert check_data(music / "MD-Time", music).ok


def test_hermana_con_el_mismo_prefijo_no_esta_contenida(tmp_path: Path):
    music = folder(tmp_path / "Musica")
    other = folder(tmp_path / "Musica2")
    assert check_data(other, music).ok
    assert not carpetas.dentro_de(str(other), str(music))


@pytest.mark.skipif(WINDOWS, reason="crear enlaces pide permisos en Windows")
def test_un_enlace_no_salta_la_regla(tmp_path: Path):
    music = folder(tmp_path / "Musica", "a.mp3")
    (tmp_path / "enlace").symlink_to(music, target_is_directory=True)
    assert check_data(tmp_path / "enlace", music).code == "same_folder"


def test_nube_por_nombre_y_por_raiz_del_sistema(tmp_path: Path, monkeypatch):
    for name in ("OneDrive", "OneDrive - Empresa", "Dropbox", "google drive", "iCloudDrive", "MEGA", "pCloudDrive"):
        verdict = check_data(tmp_path / name / "MD-Time")
        assert verdict.ok and verdict.warnings == [carpetas.AVISO_NUBE], name
    assert check_data(tmp_path / "megas" / "datos").warnings == []
    root = folder(tmp_path / "raiz")
    assert check_data(root / "datos").warnings == []
    monkeypatch.setenv("OneDrive", str(root))
    assert check_data(root / "datos").warnings == [carpetas.AVISO_NUBE]


@pytest.mark.parametrize("path", [
    r"\\servidor\recurso\MD-Time", r"\\wsl$\Debian\home\x", r"\\wsl.localhost\Debian\home\x", "//servidor/recurso/x",
])
def test_red_y_wsl_se_rechazan(path: str):
    assert check_data(path).code == "network"
    assert check_music(path).code == "network"


@pytest.mark.parametrize("path", ["C:\\", "C:/", "c:", "/"])
def test_raiz_de_un_disco_se_rechaza(path: str):
    assert check_data(path).code == "drive_root"
    assert check_music(path).code == "drive_root"


@pytest.mark.parametrize("path", ["", "  ", "datos\\MD-Time", ".\\x", "Música"])
def test_ruta_relativa_o_vacia(path: str):
    assert check_data(path).code == "invalid_path"


def test_un_archivo_no_es_una_carpeta(tmp_path: Path):
    (tmp_path / "f").write_text("x", encoding="utf-8")
    assert check_data(tmp_path / "f").code == "not_a_folder"


@pytest.mark.skipif(not WINDOWS, reason="las unidades solo existen en Windows")
def test_unidad_inexistente():
    free = next((c for c in reversed(string.ascii_uppercase[3:]) if not os.path.exists(f"{c}:\\")), None)
    if free:
        assert check_data(f"{free}:\\datos").code == "missing_drive"


def test_carpetas_del_sistema(tmp_path: Path, monkeypatch):
    if WINDOWS:
        monkeypatch.setenv("ProgramFiles", str(tmp_path / "Archivos de programa"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        rejected = [tmp_path / "Archivos de programa" / "x", tmp_path / "local" / "MD-Time-App" / "datos"]
    else:
        rejected = [Path("/etc"), Path("/usr/share/md-time")]
    for path in rejected:
        assert check_data(path).code == "system_folder", path


def test_acepta_barras_comillas_acentos_y_espacios(tmp_path: Path):
    path = tmp_path / "Música ñandú O'Brien $x #y"
    written = '"' + (str(path).replace("\\", "/") if WINDOWS else str(path)) + '"'
    assert carpetas.ruta_completa(written) == str(path)
    assert check_data(written).ok


def test_musica_debe_existir_y_solo_se_consulta(tmp_path: Path):
    music = tmp_path / "Musica"
    assert check_music(music).code == "music_missing"
    folder(music, "a.mp3")
    before = snapshot(music)
    assert check_music(music).ok
    assert snapshot(music) == before


def test_el_par_junta_las_dos(tmp_path: Path):
    music = folder(tmp_path / "Musica")
    assert check_pair(music / "MD-Time", music).ok
    assert check_pair(tmp_path / "datos", tmp_path / "no-hay").code == "music_missing"
    assert check_pair(music, music).code == "same_folder"
    assert check_pair(tmp_path, music).code == "data_contains_music"


def test_find_libraries(tmp_path: Path):
    music = folder(tmp_path / "Musica", "musica.db")
    for name in ("Discos", "Otra", "MD-Time", ".oculta"):
        folder(music / name, *([] if name == "Discos" else ["musica.db"]))
    assert find_libraries(music) == [music / "MD-Time", music / "Otra", music]
    assert find_libraries(tmp_path / "no-hay") == []


def test_se_importa_sin_arrancar_la_app():
    code = "import sys, app.carpetas; print([m for m in ('app.main', 'app.api', 'fastapi') if m in sys.modules])"
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"
