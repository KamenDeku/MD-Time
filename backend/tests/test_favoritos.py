"""Accesos rápidos persistidos en favoritos.json."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


URL = "https://www.youtube.com/watch?v=favorito"


def test_guardar_y_quitar_favorito(client):
    created = client.post("/api/favoritos", json={"nombre": "Mi video", "url": URL})
    assert created.status_code == 201
    assert created.json()["favoritos"] == [{"nombre": "Mi video", "url": URL}]

    removed = client.delete("/api/favoritos/0")
    assert removed.status_code == 200
    assert removed.json()["favoritos"] == []


def test_favorito_rechaza_url_local_y_no_http(client):
    for url in ("http://127.0.0.1/x", "http://localhost/x", "file:///tmp/x"):
        response = client.post("/api/favoritos", json={"nombre": "No", "url": url})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_url"


def test_favoritos_aplica_limites(client):
    for index in range(100):
        response = client.post(
            "/api/favoritos", json={"nombre": f"Favorito {index}", "url": f"{URL}&n={index}"}
        )
        assert response.status_code == 201
    response = client.post("/api/favoritos", json={"nombre": "Demasiado", "url": URL})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"

    response = client.post("/api/favoritos", json={"nombre": "x" * 121, "url": URL})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_favoritos_invalidos_avisan_y_no_sobrescriben(tmp_path: Path):
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    path = data_dir / "favoritos.json"
    original = "{mal json"
    path.write_text(original, encoding="utf-8")
    app = create_app(dist_dir=None, data_dir=data_dir)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        response = client.get("/api/favoritos")
        assert response.status_code == 200
        assert "tiene un error" in response.json()["warning"]
        response = client.post("/api/favoritos", json={"nombre": "No", "url": URL})
        assert response.status_code == 409
    assert path.read_text(encoding="utf-8") == original


def test_favoritos_rechaza_origin_ajeno(client):
    response = client.post(
        "/api/favoritos",
        headers={"Origin": "https://evil.example"},
        json={"nombre": "No", "url": URL},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "bad_origin"
