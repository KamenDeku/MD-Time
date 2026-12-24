import pytest
from fastapi.testclient import TestClient

from app import safety
from app.main import create_app


@pytest.mark.parametrize("name", ["tmp", "biblioteca", "exportados"])
def test_no_arranca_ni_borra_si_una_carpeta_es_un_enlace(tmp_path, monkeypatch, name):
    outside = tmp_path / "fuera"
    outside.mkdir()
    (outside / "ajeno.txt").write_text("x", encoding="utf-8")
    data = tmp_path / "datos"
    data.mkdir()
    try:
        (data / name).symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("sin permiso para crear enlaces")
    monkeypatch.setenv("MUSICA_DIR", str(data))
    with pytest.raises(RuntimeError), TestClient(create_app(dist_dir=None)):
        pass
    assert (outside / "ajeno.txt").exists()


def test_las_url_locales_no_llegan_al_navegador():
    assert safety.http_url("https://i.ytimg.com/a.jpg")
    for url in ("http://127.0.0.1/a.jpg", "http://192.168.1.1/a.jpg", "http://localhost./a", "http://2130706433/"):
        assert safety.http_url(url) is None
