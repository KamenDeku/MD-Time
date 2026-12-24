from fastapi.testclient import TestClient

from app.main import create_app


def test_sirve_index_del_frontend_si_existe(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><p>hola</p>", encoding="utf-8")
    client = TestClient(create_app(dist_dir=tmp_path), base_url="http://localhost:8765")

    response = client.get("/")
    assert response.status_code == 200
    assert "hola" in response.text
    # La API sigue teniendo prioridad sobre el montaje estático.
    assert client.get("/api/health").json()["status"] == "ok"


def test_sin_frontend_compilado_la_raiz_no_existe(tmp_path):
    client = TestClient(create_app(dist_dir=tmp_path / "no-existe"), base_url="http://localhost:8765")
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_frontend_se_revalida_siempre(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><p>hola</p>", encoding="utf-8")
    client = TestClient(create_app(dist_dir=tmp_path), base_url="http://localhost:8765")

    assert client.get("/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/api/health").headers
