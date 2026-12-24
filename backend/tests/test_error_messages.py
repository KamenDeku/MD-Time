"""Errores de descarga legibles: ANSI, clasificación y pausa anti-bots."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from app import downloads, jobs, safety
from app.db import Database, utc_now
from app.jobs import EventBus, JobManager
from app.safety import ApiError

RAW_BOT = (
    "\x1b[0;31mERROR:\x1b[0m [youtube] QWUJd13Bu88: "
    "Sign in to confirm you’re not a bot. Use --cookies-from-browser…"
)
BOT_TEXT = "YouTube pidió verificar que no eres un bot. Espera un rato y reintenta."
CLEAN_BOT = (
    "ERROR: [youtube] QWUJd13Bu88: Sign in to confirm you’re not a bot. "
    "Use --cookies-from-browser…"
)


@pytest.mark.parametrize("options", [downloads.analyze_options(), downloads.download_options(Path("."), 1, "audio")])
def test_opciones_de_yt_dlp_sin_color(options):
    assert options["no_color"] is True


@pytest.mark.parametrize(
    "text,kind,message,detail",
    [
        (RAW_BOT, "bot_check", BOT_TEXT, CLEAN_BOT),
        ("Video unavailable", "unavailable", "El video ya no está disponible.", "Video unavailable"),
        ("This video is private", "unavailable", "El video ya no está disponible.", "This video is private"),
        (
            "\x1b[0;31mERROR:\x1b[0m HTTP Error 403: Forbidden",
            "forbidden",
            "YouTube rechazó la descarga (403). Reintenta más tarde.",
            "ERROR: HTTP Error 403: Forbidden",
        ),
        (
            "\x1b[0;31mERROR:\x1b[0m Reempaquetado rechazado: No se pudo reempaquetar.",
            "other",
            "ERROR: Reempaquetado rechazado: No se pudo reempaquetar.",
            "ERROR: Reempaquetado rechazado: No se pudo reempaquetar.",
        ),
    ],
)
def test_clasifica_y_limpia_errores(text, kind, message, detail):
    assert safety.error_fields(text) == {
        "error_kind": kind,
        "error": message,
        "error_detail": detail,
    }


def test_shorten_for_error_quita_ansi():
    message = safety.shorten_for_error(DownloadError(RAW_BOT))
    assert "\x1b" not in message
    assert message == CLEAN_BOT


def test_errores_guardados_antiguos_se_limpian_y_clasifican_al_leer(tmp_path):
    db = Database(tmp_path / "errores.db")
    db.create_job(
        {
            "id": "viejo",
            "type": "download",
            "status": "failed",
            "params": "{}",
            "created_at": utc_now(),
        },
        [{"position": 1, "label": "Uno", "status": "failed"}],
    )
    item_id = db.list_items("viejo")[0]["id"]
    db.conn.execute("UPDATE job_items SET error = ? WHERE id = ?", (RAW_BOT, item_id))
    db.conn.commit()

    item = db.get_item(item_id)
    assert item["error_kind"] == "bot_check"
    assert item["error"] == BOT_TEXT
    assert item["error_detail"] == CLEAN_BOT
    assert "\x1b" not in item["error"]
    listed = db.list_items("viejo")[0]
    assert listed["error_kind"] == "bot_check"
    assert listed["error"] == BOT_TEXT
    assert listed["error_detail"] == CLEAN_BOT
    db.close()


class RecordingBus(EventBus):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, payload: dict) -> None:
        self.events.append((event, payload))


def test_aviso_anti_bots_pausa_creciente_con_tope(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "BOT_PAUSE_BASE", 0.01)
    monkeypatch.setattr(jobs, "BOT_PAUSE_MAX", 0.02)
    db = Database(tmp_path / "cola.db")
    db.create_job(
        {
            "id": "lote",
            "type": "download",
            "status": "queued",
            "params": json.dumps({"mode": "audio"}),
            "created_at": utc_now(),
        },
        [
            {"position": n, "label": f"Uno {n}", "source_url": f"https://example.com/{n}"}
            for n in range(1, 6)
        ],
    )

    def downloader(spec, report, cancel, find_existing):
        raise ApiError(502, "extractor_error", RAW_BOT)

    bus = RecordingBus()
    manager = JobManager(db, bus, tmp_path, downloader)
    manager._run_job("lote")

    job = db.get_job("lote")
    assert job["status"] == "failed" and job["failed"] == 5
    waiting = [
        payload for event, payload in bus.events
        if event == "item" and payload.get("stage") == "waiting"
    ]
    # 5 elementos: hay pausa antes de los 4 siguientes (0.01, 0.02, 0.02, 0.02).
    assert len(waiting) == 4
    assert [payload["message"] for payload in waiting] == [
        "YouTube pidió verificar que no eres un bot. Esperando 0.01 s antes de seguir.",
        "YouTube pidió verificar que no eres un bot. Esperando 0.02 s antes de seguir.",
        "YouTube pidió verificar que no eres un bot. Esperando 0.02 s antes de seguir.",
        "YouTube pidió verificar que no eres un bot. Esperando 0.02 s antes de seguir.",
    ]
    assert all(payload["status"] == "running" for payload in waiting)
    for item in db.list_items("lote"):
        assert item["status"] == "failed"
        assert item["error_kind"] == "bot_check"
        assert item["error"] == BOT_TEXT
        assert item["error_detail"] == CLEAN_BOT
    db.close()


def test_el_stderr_de_ffmpeg_llega_a_error_detail(tmp_path):
    db = Database(tmp_path / "detalle.db")
    db.create_job(
        {
            "id": "eac3",
            "type": "download",
            "status": "queued",
            "params": json.dumps({"mode": "audio"}),
            "created_at": utc_now(),
        },
        [{"position": 1, "label": "Aiue", "source_url": "https://example.com/a"}],
    )
    detail = "[ipod @ 0x55f0] Could not find tag for codec eac3 in stream #0"

    def downloader(spec, report, cancel, find_existing):
        raise safety.SafetyError("Reempaquetado rechazado: No se pudo reempaquetar el archivo.", detail)

    manager = JobManager(db, RecordingBus(), tmp_path, downloader)
    manager._run_job("eac3")

    item = db.list_items("eac3")[0]
    assert item["status"] == "failed"
    assert item["error"] == "Reempaquetado rechazado: No se pudo reempaquetar el archivo."
    assert item["error_detail"] == "Could not find tag for codec eac3 in stream #0"
