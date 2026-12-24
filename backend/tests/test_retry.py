"""Reintento y descarte de errores por elemento (§ UI fase B)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from conftest import wait_job


def _download(client, *urls: str) -> dict:
    response = client.post(
        "/api/downloads",
        json={
            "mode": "audio",
            "items": [
                {"url": url, "title": f"Título {n}"} for n, url in enumerate(urls, start=1)
            ],
        },
    )
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"])


def test_reintento_sin_cuerpo_copia_solo_los_fallidos(client):
    job = _download(client, "https://example.com/fail", "https://example.com/bien")
    assert job["total"] == 2
    assert job["failed"] == 1
    failed = next(item for item in job["items"] if item["status"] == "failed")
    assert failed["dismissed"] is False

    response = client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert response.status_code == 202, response.text
    new_id = response.json()["job_id"]
    assert new_id != job["id"]

    retried = wait_job(client, new_id)
    assert retried["total"] == 1
    assert retried["items"][0]["label"] == failed["label"]
    # La URL se conserva: el mismo fallo se repite, sin la petición original.
    assert retried["items"][0]["status"] == "failed"


def test_reintento_con_item_ids_solo_de_ese_trabajo(client):
    job = _download(
        client,
        "https://example.com/fail-a",
        "https://example.com/fail-b",
        "https://example.com/bien",
    )
    failed = [item for item in job["items"] if item["status"] == "failed"]
    assert len(failed) == 2

    response = client.post(
        f"/api/jobs/{job['id']}/retry", json={"item_ids": [failed[0]["id"]]}
    )
    assert response.status_code == 202
    retried = wait_job(client, response.json()["job_id"])
    assert retried["total"] == 1
    assert retried["items"][0]["label"] == failed[0]["label"]

    # Un elemento correcto o de otro trabajo no se puede reintentar.
    ok = next(item for item in job["items"] if item["status"] != "failed")
    for item_ids in ([ok["id"]], [failed[0]["id"], 999999]):
        invalid = client.post(f"/api/jobs/{job['id']}/retry", json={"item_ids": item_ids})
        assert invalid.status_code == 422, invalid.text
        assert invalid.json()["error"]["code"] == "invalid_request"

    missing = client.post("/api/jobs/no-existe/retry", json={})
    assert missing.status_code == 404


def test_trabajo_sin_errores_no_se_reintenta(client):
    job = _download(client, "https://example.com/bien")
    assert job["failed"] == 0
    response = client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_reintentar_dos_veces_crea_un_solo_trabajo(client):
    job = _download(client, "https://example.com/fail", "https://example.com/bien")
    failed = next(item for item in job["items"] if item["status"] == "failed")

    first = client.post(f"/api/jobs/{job['id']}/retry", json={"item_ids": [failed["id"]]})
    assert first.status_code == 202, first.text
    second = client.post(f"/api/jobs/{job['id']}/retry", json={"item_ids": [failed["id"]]})
    assert second.status_code == 422, second.text
    # Sin cuerpo tampoco se repite: el único error ya se descartó.
    third = client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert third.status_code == 422, third.text

    detail = client.get(f"/api/jobs/{job['id']}").json()
    seen = next(item for item in detail["items"] if item["id"] == failed["id"])
    assert seen["dismissed"] is True
    assert seen["status"] == "failed"
    listing = client.get("/api/jobs").json()
    assert len(listing) == 1  # una tarjeta: el original con su reintento dentro
    assert len(listing[0]["retries"]) == 1


def test_dos_reintentos_a_la_vez_crean_un_solo_trabajo(client):
    job = _download(client, "https://example.com/fail")
    failed = next(item for item in job["items"] if item["status"] == "failed")

    def retry() -> int:
        return client.post(
            f"/api/jobs/{job['id']}/retry", json={"item_ids": [failed["id"]]}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(lambda _: retry(), range(2)))
    # La comprobación y el marcado van en la misma transacción: solo una gana.
    assert codes[0] == 202, codes
    assert codes[1] in (409, 422), codes
    [listing] = client.get("/api/jobs").json()
    assert len(listing["retries"]) == 1


def test_create_retry_job_no_duplica_en_carrera(tmp_path):
    from app.db import Database

    db = Database(tmp_path / "cola.sqlite")
    db.create_job(
        {
            "id": "origen", "type": "download", "status": "failed",
            "params": "{}", "created_at": "2026-01-01T00:00:00Z",
        },
        [{
            "position": 1, "label": "uno", "source_url": "https://example.com/fail",
            "status": "failed",
        }],
    )
    item_id = db.list_items("origen")[0]["id"]

    def attempt(n: int) -> bool:
        return db.create_retry_job(
            {
                "id": f"nuevo-{n}", "type": "download", "status": "queued",
                "params": "{}", "created_at": "2026-01-01T00:00:01Z",
            },
            [{
                "position": 1, "label": "uno",
                "source_url": "https://example.com/fail", "status": "queued",
            }],
            "origen",
            [item_id],
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    db.close()
    # Comprobación y marcado van en la misma transacción: solo una gana.
    assert sorted(results) == [False, True]
    assert db.list_items("origen")[0]["dismissed"] == 1


def test_descartar_marca_los_errores_sin_borrarlos(client):
    job = _download(client, "https://example.com/fail", "https://example.com/bien")
    failed = next(item for item in job["items"] if item["status"] == "failed")
    ok = next(item for item in job["items"] if item["status"] != "failed")

    response = client.post(
        f"/api/jobs/{job['id']}/dismiss", json={"item_ids": [failed["id"]]}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"dismissed": 1}

    detail = client.get(f"/api/jobs/{job['id']}").json()
    seen = next(item for item in detail["items"] if item["id"] == failed["id"])
    assert seen["dismissed"] is True
    assert seen["status"] == "failed"
    assert seen["error"]
    assert detail["failed"] == 1  # el trabajo no cambia de estado

    # Solo se descartan errores de ese trabajo.
    assert (
        client.post(f"/api/jobs/{job['id']}/dismiss", json={"item_ids": [ok["id"]]}).status_code
        == 422
    )
    assert (
        client.post("/api/jobs/no-existe/dismiss", json={"item_ids": [failed["id"]]}).status_code
        == 404
    )


def test_reintento_de_exportacion_local(client, local_dir: Path):
    (local_dir / "rota.mp3").write_bytes(b"no soy audio")
    listing = client.get("/api/local").json()
    ident = next(file["id"] for file in listing["files"] if file["name"] == "rota.mp3")
    response = client.post(
        "/api/local/exports",
        json={"files": [ident], "format": "keep", "mode": "manual", "gain_db": -6},
    )
    job = wait_job(client, response.json()["job_id"])
    assert job["failed"] == 1

    retried = wait_job(client, client.post(f"/api/jobs/{job['id']}/retry", json={}).json()["job_id"])
    assert retried["total"] == 1
    assert retried["items"][0]["label"] == "rota.mp3"
    assert retried["items"][0]["format"] == "mp3"


def test_reintento_de_exportacion_de_biblioteca(client):
    job = _download(client, "https://example.com/uno")
    track = client.get("/api/tracks").json()[0]
    data_dir = Path(client.get("/api/settings").json()["data_dir"])
    # El archivo se pierde: la exportación falla y el reintento conserva el formato.
    for child in (data_dir / "biblioteca" / track["id"]).iterdir():
        child.unlink()

    response = client.post(
        "/api/exports",
        json={"tracks": [{"track_id": track["id"]}], "formats": ["mp3"], "cover": False},
    )
    export_job = wait_job(client, response.json()["job_id"])
    assert export_job["failed"] == 1

    new_id = client.post(f"/api/jobs/{export_job['id']}/retry", json={}).json()["job_id"]
    assert new_id != export_job["id"]
    retried = client.get(f"/api/jobs/{new_id}").json()
    assert retried["type"] == "export"
    assert retried["total"] == 1
    assert retried["items"][0]["track_id"] == track["id"]
    assert retried["items"][0]["format"] == "mp3"
    assert retried["items"][0]["label"] == export_job["items"][0]["label"]
