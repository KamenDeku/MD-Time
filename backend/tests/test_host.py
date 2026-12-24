import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.mark.parametrize(
    "host",
    ["evil.example", "192.168.1.10:8765", "localhost.evil.example", "0.0.0.0:8765"],
)
def test_rechaza_host_distinto_de_localhost(host):
    client = TestClient(create_app(dist_dir=None), base_url=f"http://{host}")
    response = client.get("/api/health")
    assert response.status_code == 400


def test_rechaza_host_ajeno_tambien_en_la_raiz(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><p>ok</p>", encoding="utf-8")
    client = TestClient(create_app(dist_dir=tmp_path), base_url="http://evil.example")
    assert client.get("/").status_code == 400


# -- puertos: Docker publica en otro puerto que el interno (8780 -> 8765) ----

@pytest.mark.parametrize("port", [8765, 8780, 8789, 5173, 80])
def test_host_local_vale_con_cualquier_puerto(port):
    client = TestClient(create_app(dist_dir=None), base_url=f"http://127.0.0.1:{port}")
    assert client.get("/api/health").status_code == 200
    client = TestClient(create_app(dist_dir=None), base_url=f"http://localhost:{port}")
    assert client.get("/api/health").status_code == 200


def test_origin_acepta_solo_los_puertos_de_md_time():
    from app.config import allowed_origins

    assert allowed_origins(8765) == {
        "http://127.0.0.1:8765", "http://localhost:8765",
        "http://127.0.0.1:5173", "http://localhost:5173",
    }
    con_publico = allowed_origins(8765, 8780)
    assert con_publico == {
        "http://127.0.0.1:8780", "http://localhost:8780",
        "http://127.0.0.1:5173", "http://localhost:5173",
    }
    assert not any(o.endswith(":8765") for o in con_publico)
    assert not any(not o.startswith(("http://127.0.0.1:", "http://localhost:")) for o in con_publico)


def test_origin_del_puerto_publicado_pasa_y_otro_puerto_no(monkeypatch):
    from app import api
    from app.config import allowed_origins

    monkeypatch.setattr(api, "ALLOWED_ORIGINS", allowed_origins(8765, 8780))
    client = TestClient(create_app(dist_dir=None), base_url="http://127.0.0.1:8780")
    body = {"otro": 1}  # cuerpo inválido: si pasa el Origin da 422, sin red
    ajeno = client.post("/api/analyze", json=body, headers={"Origin": "http://127.0.0.1:8785"})
    assert ajeno.status_code == 403 and ajeno.json()["error"]["code"] == "bad_origin"
    otro_host = client.post("/api/analyze", json=body, headers={"Origin": "http://evil.example:8780"})
    assert otro_host.status_code == 403
    interno = client.post("/api/analyze", json=body, headers={"Origin": "http://127.0.0.1:8765"})
    assert interno.status_code == 403 and interno.json()["error"]["code"] == "bad_origin"
    propio = client.post("/api/analyze", json=body, headers={"Origin": "http://127.0.0.1:8780"})
    assert propio.status_code == 422


@pytest.mark.parametrize("valor,ok", [("8780", 8780), ("", None), ("0", "x"), ("70000", "x"), ("abc", "x")])
def test_puerto_publico_validado(monkeypatch, valor, ok):
    from app.config import public_port_from_env

    monkeypatch.setenv("MUSICA_PUERTO_PUBLICO", valor)
    if ok == "x":
        with pytest.raises(SystemExit):
            public_port_from_env()
    else:
        assert public_port_from_env() == ok
