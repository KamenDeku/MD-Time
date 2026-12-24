"""Trabajos: cancelación en cola, recuperación al arrancar y bus de eventos."""

from __future__ import annotations

import json
from pathlib import Path

from app.db import Database, utc_now
from app.jobs import EventBus, JobManager


def _job(db: Database, job_id: str = "job1", status: str = "queued") -> None:
    db.create_job(
        {
            "id": job_id,
            "type": "download",
            "status": status,
            "params": json.dumps({"mode": "audio"}),
            "created_at": utc_now(),
        },
        [
            {"position": 1, "label": "Uno", "source_url": "https://example.com/a"},
            {"position": 2, "label": "Dos", "source_url": "https://example.com/b"},
        ],
    )


def test_cancelar_trabajo_en_cola_lo_marca_cancelled(tmp_path):
    db = Database(tmp_path / "musica.db")
    manager = JobManager(db, EventBus(), tmp_path, lambda *args: None)
    _job(db)

    assert manager.cancel("job1") == {"status": "cancelling"}
    job = db.get_job("job1")
    assert job["status"] == "cancelled"
    assert job["finished_at"]
    assert {item["status"] for item in db.list_items("job1")} == {"cancelled"}


def test_cancelar_trabajo_terminado_da_conflicto(tmp_path):
    from app.safety import ApiError

    db = Database(tmp_path / "musica.db")
    manager = JobManager(db, EventBus(), tmp_path, lambda *args: None)
    _job(db, status="done")
    try:
        manager.cancel("job1")
    except ApiError as error:
        assert error.status_code == 409
        assert error.code == "conflict"
    else:
        raise AssertionError("Se esperaba conflicto")


def test_al_arrancar_los_trabajos_interrumpidos_quedan_failed(tmp_path):
    db = Database(tmp_path / "musica.db")
    _job(db, status="running")
    db.recover_interrupted()
    job = db.get_job("job1")
    assert job["status"] == "failed"
    assert job["error"] == "interrumpido"
    assert {item["status"] for item in db.list_items("job1")} == {"failed"}


def test_el_bus_no_falla_sin_suscriptores():
    bus = EventBus()
    bus.publish("job", {"job_id": "x"})
