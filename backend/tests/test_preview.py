"""Nombres propuestos para Link y nombre elegido al descargar (UI fase D)."""

from __future__ import annotations

from conftest import wait_job


def _preview(client, items):
    return client.post("/api/names/preview", json={"items": items})


def test_preview_devuelve_un_nombre_por_elemento(client):
    response = _preview(client, [
        {"title": "Eternal Blaze", "channel": "Canal", "playlist": "Mi lista", "n": 3},
        {"title": "Otra / canción: x"},
    ])
    assert response.status_code == 200, response.text
    previews = response.json()["previews"]
    assert len(previews) == 2
    for preview in previews:
        assert set(preview) == {"proposed", "origin", "status", "reason"}
        assert preview["proposed"]
        assert "/" not in preview["proposed"] and ":" not in preview["proposed"]


def test_preview_usa_n_en_el_formato(client):
    rules = client.get("/api/rules").json()["rules"]
    saved = client.put("/api/rules", json={**rules, "formato": "{n}. {titulo} - {origen}"})
    assert saved.status_code == 200, saved.text
    previews = _preview(client, [{"title": "Song - KR W", "n": 7}]).json()["previews"]
    assert previews[0]["proposed"].startswith("07")


def test_preview_rechaza_campos_y_tamanos(client):
    assert _preview(client, [{"title": "x", "track_id": "abc"}]).status_code == 422
    assert _preview(client, []).status_code == 422
    assert _preview(client, [{"title": "x" * 5000}]).status_code == 422
    assert _preview(client, [{"title": "x"}] * 2001).status_code == 422


def _download(client, items):
    response = client.post("/api/downloads", json={"mode": "audio", "items": items})
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"])


def test_nombre_se_sanea_y_llega_a_la_biblioteca(client):
    job = _download(client, [
        {"url": "https://example.com/a", "title": "Original", "name": "Mi: nombre/raro"},
        {"url": "https://example.com/b", "title": "Sin nombre"},
    ])
    assert job["done"] == 2
    items = sorted(job["items"], key=lambda item: item["position"])
    assert items[0]["label"] == "Mi nombreraro"
    titles = {client.get(f"/api/tracks/{item['track_id']}").json()["title"] for item in items}
    assert titles == {"Mi nombreraro", "Sin nombre"}


def test_nombre_invalido(client):
    for name in ("   ", "a\x00b"):
        response = client.post("/api/downloads", json={
            "mode": "audio", "items": [{"url": "https://example.com/a", "name": name}],
        })
        assert response.status_code == 422, response.text
    long = client.post("/api/downloads", json={
        "mode": "audio", "items": [{"url": "https://example.com/a", "name": "x" * 301}],
    })
    assert long.status_code == 422


def test_reintento_conserva_el_nombre(client):
    job = _download(client, [
        {"url": "https://example.com/fail", "title": "T", "name": "Nombre elegido"},
    ])
    assert job["failed"] == 1
    retry = client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert retry.status_code == 202
    retried = wait_job(client, retry.json()["job_id"])
    assert retried["items"][0]["label"] == "Nombre elegido"
    params_job = client.get(f"/api/jobs/{retried['id']}").json()
    assert params_job["items"][0]["label"] == "Nombre elegido"
