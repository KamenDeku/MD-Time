"""Cola agrupada: reintentos bajo su origen, totales combinados y ocultar historial (fase E1)."""

from __future__ import annotations

import json
import sqlite3

from app.db import SCHEMA, SCHEMA_VERSION, Database
from conftest import wait_job


def _job(db: Database, job_id: str, created: str, statuses: list[str], status: str = "done") -> None:
    db.create_job(
        {"id": job_id, "type": "download", "status": status,
         "params": json.dumps({"mode": "audio", "items": []}), "created_at": created},
        [
            {"position": n, "label": f"p{n}", "source_url": f"https://example.com/{n}",
             "status": item_status}
            for n, item_status in enumerate(statuses, start=1)
        ],
    )


def _retry(db: Database, source: str, new_id: str, created: str, status: str = "done") -> None:
    failed = [i for i in db.list_items(source) if i["status"] == "failed" and not i["dismissed"]]
    assert db.create_retry_job(
        {"id": new_id, "type": "download", "status": status,
         "params": json.dumps({"mode": "audio", "items": []}), "created_at": created},
        [
            {"position": n, "label": i["label"], "source_url": i["source_url"], "status": "queued"}
            for n, i in enumerate(failed, start=1)
        ],
        source,
        [i["id"] for i in failed],
    )


def test_migracion_desde_v6_agrega_columnas_y_deduce_reintentos(tmp_path):
    path = tmp_path / "v6.db"
    old = SCHEMA.replace(",\n  retry_of    TEXT,\n  hidden      INTEGER NOT NULL DEFAULT 0", "")
    assert old != SCHEMA
    conn = sqlite3.connect(path)
    conn.executescript(old)
    params = json.dumps({"mode": "audio", "items": []})
    conn.executemany(
        "INSERT INTO jobs (id, type, status, params, created_at) VALUES (?, 'download', 'done', ?, ?)",
        [("raiz", params, "2026-12-10T10:00:00Z"), ("r1", params, "2026-12-10T10:05:00Z"),
         ("r2", params, "2026-12-10T10:10:00Z"), ("suelto", params, "2026-12-11T10:00:00Z")],
    )
    conn.executemany(
        "INSERT INTO job_items (job_id, position, label, source_url, status, dismissed)"
        " VALUES (?, 1, ?, ?, ?, ?)",
        [("raiz", "a", "https://x/a", "failed", 1), ("r1", "a", "https://x/a", "failed", 1),
         ("r2", "a", "https://x/a", "done", 0), ("suelto", "z", "https://x/z", "done", 0)],
    )
    conn.execute("PRAGMA user_version = 6")
    conn.commit()
    conn.close()

    for _ in range(2):  # abrir dos veces no cambia nada
        db = Database(path)
        columns = {row["name"] for row in db.conn.execute("PRAGMA table_info(jobs)")}
        assert {"retry_of", "hidden"} <= columns
        assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        origins = {row["id"]: row["retry_of"] for row in db.conn.execute("SELECT id, retry_of FROM jobs")}
        assert origins == {"raiz": None, "r1": "raiz", "r2": "raiz", "suelto": None}
        assert db.conn.execute("SELECT COUNT(*) FROM job_items").fetchone()[0] == 4
        groups = db.list_job_groups()
        assert [g["id"] for g in groups] == ["suelto", "raiz"]
        db.close()


def test_totales_combinados_cuentan_lo_reintentado_como_listo(tmp_path):
    db = Database(tmp_path / "g.db")
    _job(db, "o", "2026-12-15T10:00:00Z", ["done", "failed", "failed"])
    _retry(db, "o", "r1", "2026-12-15T10:05:00Z")
    first = db.list_items("r1")
    db.update_item(first[0]["id"], status="done")
    db.update_item(first[1]["id"], status="failed")
    db.update_job("r1", status="done")
    _retry(db, "r1", "r2", "2026-12-15T10:10:00Z")  # reintento de un reintento
    db.update_item(db.list_items("r2")[0]["id"], status="done")

    [group] = db.list_job_groups()
    assert group["id"] == "o"
    assert [r["id"] for r in group["retries"]] == ["r1", "r2"]
    assert all(r["retry_of"] == "o" for r in group["retries"])  # siempre el raíz
    assert (group["total"], group["done"], group["failed"]) == (3, 3, 0)
    assert group["status"] == "done"
    db.close()


def test_estado_combinado_con_errores_en_curso_y_cancelado(tmp_path):
    db = Database(tmp_path / "g.db")
    _job(db, "o", "2026-12-15T10:00:00Z", ["failed", "failed"], status="failed")
    _retry(db, "o", "r1", "2026-12-15T10:05:00Z", status="running")
    [group] = db.list_job_groups()
    assert group["status"] == "running" and group["finished_at"] is None

    db.update_job("r1", status="failed", finished_at="2026-12-15T10:06:00Z")
    db.update_item(db.list_items("r1")[0]["id"], status="failed")
    db.update_item(db.list_items("r1")[1]["id"], status="failed")
    [group] = db.list_job_groups()
    assert group["status"] == "failed" and group["failed"] == 2 and group["done"] == 0

    db.update_job("r1", status="cancelled")
    assert db.list_job_groups()[0]["status"] == "cancelled"
    db.close()


def test_api_lista_una_tarjeta_por_raiz_y_detalle_del_reintento(client):
    response = client.post(
        "/api/downloads",
        json={"mode": "audio", "items": [{"url": "https://example.com/fail"}]},
    )
    job = wait_job(client, response.json()["job_id"])
    retry_id = client.post(f"/api/jobs/{job['id']}/retry", json={}).json()["job_id"]
    wait_job(client, retry_id)

    [group] = client.get("/api/jobs").json()
    assert group["id"] == job["id"] and group["retry_of"] is None
    assert [r["id"] for r in group["retries"]] == [retry_id]
    assert group["total"] == 1 and group["failed"] == 1  # el mismo error, sin duplicar
    detail = client.get(f"/api/jobs/{retry_id}").json()
    assert detail["retry_of"] == job["id"] and len(detail["items"]) == 1


def test_ocultar_trabajo_quita_familia_y_no_borra_nada(client):
    ok = wait_job(client, client.post(
        "/api/downloads", json={"mode": "audio", "items": [{"url": "https://example.com/bien"}]}
    ).json()["job_id"])
    bad = wait_job(client, client.post(
        "/api/downloads", json={"mode": "audio", "items": [{"url": "https://example.com/fail"}]}
    ).json()["job_id"])
    retry_id = client.post(f"/api/jobs/{bad['id']}/retry", json={}).json()["job_id"]
    wait_job(client, retry_id)
    tracks = client.get("/api/tracks").json()

    response = client.post(f"/api/jobs/{retry_id}/hide", json={})  # desde el reintento oculta la familia
    assert response.status_code == 200 and response.json() == {"hidden": 2}
    assert [g["id"] for g in client.get("/api/jobs").json()] == [ok["id"]]
    assert client.get(f"/api/jobs/{bad['id']}").status_code == 200  # el historial sigue en la BD
    assert len(client.get(f"/api/jobs/{bad['id']}").json()["items"]) == 1
    assert client.get("/api/tracks").json() == tracks
    assert client.post("/api/jobs/no-existe/hide", json={}).status_code == 404


def test_ocultar_trabajo_en_curso_da_409(client):
    created = client.post(
        "/api/downloads", json={"mode": "audio", "items": [{"url": "https://example.com/slow"}]}
    ).json()["job_id"]
    response = client.post(f"/api/jobs/{created}/hide", json={})
    assert response.status_code == 409, response.text
    assert [g["id"] for g in client.get("/api/jobs").json()] == [created]
    client.post(f"/api/jobs/{created}/cancel", json={})
    wait_job(client, created)


def test_limpiar_terminados_por_dia_y_global(client):
    ids = []
    for url in ("https://example.com/a", "https://example.com/b"):
        ids.append(wait_job(client, client.post(
            "/api/downloads", json={"mode": "audio", "items": [{"url": url}]}
        ).json()["job_id"])["id"])
    slow = client.post(
        "/api/downloads", json={"mode": "audio", "items": [{"url": "https://example.com/slow"}]}
    ).json()["job_id"]

    # Un día sin trabajos no oculta nada.
    empty = client.post(
        "/api/jobs/hide-finished",
        json={"after": "2000-01-01T00:00:00Z", "before": "2000-01-02T00:00:00Z"},
    )
    assert empty.json() == {"hidden": 0}
    assert client.post("/api/jobs/hide-finished", json={"before": "no es fecha"}).status_code == 422

    done = client.post("/api/jobs/hide-finished", json={})
    assert done.status_code == 200 and done.json() == {"hidden": 2}
    assert [g["id"] for g in client.get("/api/jobs").json()] == [slow]  # el que sigue en curso se queda
    assert len(client.get("/api/tracks").json()) == 2
    client.post(f"/api/jobs/{slow}/cancel", json={})
    wait_job(client, slow)
