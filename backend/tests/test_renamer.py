"""Analizar, aplicar y deshacer renombrados, y sus endpoints. Solo carpetas temporales."""

from __future__ import annotations

import os
import sqlite3

import pytest

from app.db import SCHEMA, Database

from conftest import wait_job


def make(folder, *names):
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())


def analyze(client) -> dict:
    response = client.post("/api/names/analyze", json={})
    assert response.status_code == 200, response.text
    return {f"{f['folder']}/{f['name']}.{f['ext']}".lstrip("/"): f for f in response.json()["files"]}


def apply(client, *choices) -> dict:
    body = {"files": [{"id": i, "name": n} for i, n in choices]}
    response = client.post("/api/names/apply", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def undo(client) -> dict:
    response = client.post("/api/names/undo", json={})
    assert response.status_code == 200, response.text
    return response.json()


def tree(folder) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_analizar_no_cambia_nada_y_avisa_de_choques(client, local_dir):
    make(local_dir, "Rola - KR Ex-aid.mp3", "a/Gavv.mp3", "a/Gavv - KR Gavv.mp3", "x - y.mp3")
    before = tree(local_dir)
    files = analyze(client)
    assert tree(local_dir) == before
    assert files["Rola - KR Ex-aid.mp3"]["proposed"] == "Rola - KR Ex-Aid"
    assert files["Rola - KR Ex-aid.mp3"]["status"] == "segura"
    assert files["a/Gavv.mp3"]["conflict"] is True
    assert files["x - y.mp3"]["status"] == "revisar"


@pytest.mark.parametrize("names", [
    ("X - KR Ex-aid", "X - KR Ex-Aid"),  # el otro ya se llama como la propuesta
    ("X - KR Ex-Aid", "X - KR Ex-aid"),
    ("X - KR EX-AID", "X - KR Ex-aid"),  # las dos propuestas coinciden
])
def test_choque_que_solo_difiere_en_mayusculas(client, local_dir, names):
    make(local_dir, *(f"{name}.mp3" for name in names))
    if len(list(local_dir.iterdir())) < 2:
        pytest.skip("el sistema de archivos no distingue mayúsculas")
    files = analyze(client)
    changing = [f for f in files.values() if f["changes"]]
    assert changing and all(f["conflict"] for f in changing)


def test_cambio_solo_de_mayusculas_no_es_choque(client, local_dir):
    make(local_dir, "X - KR Ex-aid.mp3")
    [entry] = analyze(client).values()
    assert entry["changes"] and not entry["conflict"]


def test_aplicar_conserva_extension_y_se_deshace(client, local_dir):
    make(local_dir, "sub/Rola - KR Ex-aid.MP3", "Gavv.opus")
    before = tree(local_dir)
    files = analyze(client)
    result = apply(client,
                   (files["sub/Rola - KR Ex-aid.MP3"]["id"], "Rola - KR Ex-Aid"),
                   (files["Gavv.opus"]["id"], "Gavv - KR Gavv"))
    assert [r["status"] for r in result["results"]] == ["renamed", "renamed"]
    assert sorted(tree(local_dir)) == ["Gavv - KR Gavv.opus", "sub/Rola - KR Ex-Aid.MP3"]
    assert client.get("/api/names/last").json()["undo"]["count"] == 2
    assert [r["status"] for r in undo(client)["results"]] == ["renamed", "renamed"]
    assert tree(local_dir) == before
    assert client.get("/api/names/last").json() == {"undo": None}


@pytest.mark.parametrize("name", ["Otro", "OTRO", "otro"])
def test_nunca_sobrescribe(client, local_dir, name):
    make(local_dir, "uno.mp3", "Otro.mp3")
    before = tree(local_dir)
    files = analyze(client)
    result = apply(client, (files["uno.mp3"]["id"], name))
    assert result["batch"] is None and result["results"][0]["status"] == "skipped"
    assert tree(local_dir) == before


def test_reporta_avance_de_analisis_aplicacion_y_deshacer(client, local_dir):
    make(local_dir, "Rola - KR Ex-aid.mp3", "Otra - KR Ex-aid.mp3")
    renamer = client.app.state.ctx.renamer
    progress: list[tuple[int, int]] = []
    analysis = renamer.analyze(lambda done, total: progress.append((done, total)))
    assert progress[0] == (0, 2)
    assert progress[-1] == (2, 2)

    choices = [(analysis["files"][0]["id"], "Rola - KR W")]
    progress.clear()
    result = renamer.apply(choices, lambda done, total: progress.append((done, total)))
    assert result["results"][0]["status"] == "renamed"
    assert progress == [(0, 1), (1, 1)]

    progress.clear()
    undone = renamer.undo(lambda done, total: progress.append((done, total)))
    assert undone["results"][0]["status"] == "renamed"
    assert progress == [(0, 1), (1, 1)]


def test_dos_al_mismo_nombre_solo_pasa_uno(client, local_dir):
    make(local_dir, "uno.mp3", "dos.mp3")
    files = analyze(client)
    result = apply(client, (files["uno.mp3"]["id"], "Igual"), (files["dos.mp3"]["id"], "IGUAL"))
    assert [r["status"] for r in result["results"]] == ["renamed", "skipped"]
    assert sorted(tree(local_dir).values()) == [b"dos.mp3", b"uno.mp3"]


def test_solo_mayusculas_y_nombres_peligrosos(client, local_dir):
    make(local_dir, "rola.mp3", "b.mp3")
    files = analyze(client)
    result = apply(client, (files["rola.mp3"]["id"], "Rola"), (files["b.mp3"]["id"], "../../fuera:?"))
    assert [r["status"] for r in result["results"]] == ["renamed", "renamed"]
    assert sorted(tree(local_dir)) == ["Rola.mp3", "fuera.mp3"]
    undo(client)
    assert sorted(tree(local_dir)) == ["b.mp3", "rola.mp3"]


def test_se_omite_lo_que_cambio_o_es_enlace(client, local_dir, tmp_path):
    make(local_dir, "a.mp3", "b.mp3", "c.mp3")
    files = analyze(client)
    (local_dir / "a.mp3").write_bytes(b"otra cosa mas larga")
    (local_dir / "b.mp3").unlink()
    os.symlink(tmp_path / "fuera.mp3", local_dir / "b.mp3")
    result = apply(client, (files["a.mp3"]["id"], "x"), (files["b.mp3"]["id"], "y"),
                   ("0" * 32, "z"), (files["c.mp3"]["id"], "n" * 260))
    assert [r["status"] for r in result["results"]] == ["skipped"] * 4


def test_deshacer_no_pisa_y_permite_reintentar(client, local_dir):
    make(local_dir, "a.mp3")
    files = analyze(client)
    apply(client, (files["a.mp3"]["id"], "nuevo"))
    (local_dir / "a.mp3").write_bytes(b"ocupado")
    assert undo(client)["results"][0]["status"] == "skipped"
    assert (local_dir / "a.mp3").read_bytes() == b"ocupado"
    (local_dir / "a.mp3").unlink()
    assert undo(client)["results"][0]["status"] == "renamed"
    assert (local_dir / "a.mp3").read_bytes() == b"a.mp3"


@pytest.mark.parametrize("state", ["sin_hacer", "hecho", "a_medias_enlace", "a_medias_temporal"])
def test_deshacer_un_lote_interrumpido(client, local_dir, state):
    """El registro existe pero quedó 'pendiente'."""
    make(local_dir, "a.mp3")
    stat = (local_dir / "a.mp3").stat()
    client.app.state.ctx.db.add_rename(
        batch="b", root=str(local_dir.resolve()), old_rel="a.mp3", new_rel="z.mp3",
        temp_name=".musica-t.mp3", size=stat.st_size, mtime_ns=stat.st_mtime_ns, created_at="t",
    )
    if state == "hecho":
        os.rename(local_dir / "a.mp3", local_dir / "z.mp3")
    elif state == "a_medias_enlace":
        os.link(local_dir / "a.mp3", local_dir / "z.mp3")
    elif state == "a_medias_temporal":
        os.rename(local_dir / "a.mp3", local_dir / ".musica-t.mp3")
    undo(client)
    assert tree(local_dir) == {"a.mp3": b"a.mp3"}
    assert client.get("/api/names/last").json() == {"undo": None}


def test_endpoints_de_reglas_y_propuesta(client):
    body = {"mode": "audio", "items": [{"url": "https://www.youtube.com/watch?v=a", "title": "A/B"}]}
    job = wait_job(client, client.post("/api/downloads", json=body).json()["job_id"])
    track = job["items"][0]["track_id"]

    def proposal(**extra):
        response = client.post("/api/names/propose", json={"tracks": [track], **extra})
        assert response.status_code == 200, response.text
        return response.json()["proposals"][0]

    assert proposal()["status"] == "revisar"
    assert proposal(playlist="Touhou")["proposed"] == "A B - Touhou"
    saved = client.post("/api/rules/channels", json={"channel": "Canal", "origin": "FMA"})
    assert saved.status_code == 200 and saved.json()["rules"]["canales"] == {"Canal": "FMA"}
    db = client.app.state.ctx.db
    db.conn.execute("UPDATE tracks SET channel = 'Canal'")  # el descargador falso no lo pone
    db.conn.commit()
    assert proposal()["status"] == "segura"
    bad = client.post("/api/rules/channels", json={"channel": "c", "origin": "a/b"})
    assert bad.status_code == 422

    data_dir = client.app.state.ctx.data_dir
    (data_dir / "reglas.json").write_text("{mal", encoding="utf-8")
    assert client.get("/api/rules").json()["warning"]
    assert client.put("/api/rules", json={}).status_code == 409
    assert client.post("/api/rules/channels", json={"channel": "c", "origin": "x"}).status_code == 409
    assert (data_dir / "reglas.json").read_text(encoding="utf-8") == "{mal"
    (data_dir / "reglas.json").unlink()
    assert client.put("/api/rules", json={"limpiar_titulo": True}).json()["rules"]["limpiar_titulo"]


def test_migracion_a_la_version_3(tmp_path):
    path = tmp_path / "musica.db"
    old = SCHEMA.replace("  description  TEXT,\n  tags         TEXT,\n", "")
    old = old[: old.index("CREATE TABLE IF NOT EXISTS renames")]
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " duration, title, created_at, channel)"
        " VALUES ('x','u','e','s','audio','original.mp3','mp3',1,'Vieja','t','Canal')"
    )
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    db = Database(path)
    track = db.get_track("x")
    assert (track["title"], track["channel"], track["description"], track["tags"]) == (
        "Vieja", "Canal", None, None)
    assert db.last_rename_batch() == []
    db.close()


def test_move_en_windows_destino_ocupado_es_skip(tmp_path, monkeypatch):
    """En Windows os.rename lanza FileExistsError: debe salir como Skip, no como OSError."""
    from app import renamer

    source, target = tmp_path / "a.wav", tmp_path / "b.wav"
    source.write_bytes(b"a")
    target.write_bytes(b"b")

    def fake_rename(src, dst):
        if os.path.exists(dst):
            raise FileExistsError(17, "File exists")
        raise PermissionError(13, "abierto")

    monkeypatch.setattr(renamer.os, "name", "nt")
    monkeypatch.setattr(renamer.os, "rename", fake_rename)
    with pytest.raises(renamer.Skip, match="Ya existe"):
        renamer._move(source, target)
    target.unlink()
    with pytest.raises(PermissionError):  # otros errores siguen como estaban
        renamer._move(source, target)
    assert source.read_bytes() == b"a"
