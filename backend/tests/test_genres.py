"""Fase 2: géneros de YouTube, migración v8 y PATCH de géneros (G1, G4–G7, A1, A7)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import downloads, genres, genres_data
from app.db import SCHEMA, SCHEMA_VERSION, Database
from app.jobs import DownloadResult
from app.main import create_app
from app.safety import MediaInfo

from conftest import fake_analyzer, wait_job, write_tiny_wav

VIDEO = "https://www.youtube.com/watch?v=vid1"


# -- diccionario -------------------------------------------------------------

def test_diccionario_curado_sin_duplicados_ni_entradas_sucias():
    names = genres_data.GENRES
    assert len(names) >= 280  # ~300 entradas curadas (G5)
    assert len(set(names)) == len(names)
    assert all(genres.normalize(name) == name for name in names)
    assert all(genres_data.ALIASES[a] in genres_data.GENRES for a in genres_data.ALIASES)
    assert all(genres.normalize(alias) == alias for alias in genres_data.ALIASES)
    assert all(genres.normalize(junk) == junk for junk in genres_data.JUNK)
    # Los géneros que pidió el usuario para su música están en el diccionario.
    for wanted in (
        "j-pop", "j-rock", "anime", "vocaloid", "city pop", "eurobeat",
        "power metal", "symphonic metal", "tokusatsu", "electronic",
    ):
        assert wanted in genres.GENRE_LOOKUP


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Indie   Rock ", "indie rock"),
        ("ＨＩＰＨＯＰ", "hiphop"),
        ("rock\r\n", "rock"),
        ("(Synth-Pop)!", "synth-pop"),
        ("R&B", "r&b"),
        ("-hip-hop-", "hip-hop"),
        ("日本語", "日本語"),
        ("", ""),
        (None, ""),
        (123, ""),
    ],
)
def test_normalizar(raw, expected):
    assert genres.normalize(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HipHop", "hip hop"),
        ("hip-hop", "hip hop"),
        ("Hip Hop", "hip hop"),
        ("rnb", "r&b"),
        ("RnB", "r&b"),
        ("DNB", "drum and bass"),
        ("drum & bass", "drum and bass"),
        ("JPop", "j-pop"),
        ("j pop", "j-pop"),
        ("J-Rock", "j-rock"),
        ("citypop", "city pop"),
        ("Anison", "anime"),
        ("Euro Beat", "eurobeat"),
        ("Synthpop", "synth-pop"),
        ("shoegazing", "shoegaze"),
        ("Prog Metal", "progressive metal"),
        ("Vocaloid", "vocaloid"),
        ("Rock'n'Roll", "rock and roll"),
        ("OST", "soundtrack"),
        ("norteno", "norteño"),
    ],
)
def test_sinonimos(raw, expected):
    assert genres.canonical(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("シティポップ", "city pop"),
        ("ボカロ", "vocaloid"),
        ("ユーロビート", "eurobeat"),
        ("アニソン", "anime"),
        ("特撮", "tokusatsu"),
        ("Ｊ－ＰＯＰ", "j-pop"),
        ("ｒｎｂ", "r&b"),
    ],
)
def test_unicode_y_japones(raw, expected):
    assert genres.canonical(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "Music", "video", "official", "Official Video", "lyrics", "audio",
        "HD", "VEVO", "Seen Live", "favorites", "Awesome", "banger",
        "remix", "N/A", "https://youtu.be/abc", "www.ejemplo.com",
        "a", "x" * 41, "  ", "",
    ],
)
def test_basura_y_limites(raw):
    assert genres.clean_tag(raw) is None
    assert genres.canonical(raw) is None


def test_limites_de_longitud():
    assert genres.clean_tag("ab") == "ab"
    assert genres.clean_tag("a" * 40) == "a" * 40
    assert genres.clean_tag("a" * 41) is None
    assert genres.clean_tag("x\x00y") is None  # control
    assert genres.normalize("東 京") == "東 京"


def test_nombres_del_artista_canal_album_y_titulo_se_filtran():
    exclude = ["Canal", "Kamen Rider", "Álbum X", "Canción (Official Video)"]
    assert genres.clean_tag("Canal", exclude) is None
    assert genres.clean_tag("canal", exclude) is None
    assert genres.clean_tag("kamen rider", exclude) is None
    assert genres.clean_tag("album x", exclude) is None
    assert genres.clean_tag("canción (official video)", exclude) is None
    assert genres.clean_tag("rock", exclude) == "rock"


def test_combinar_sin_datos():
    result = genres.combine()
    assert result.genres == () and result.tags == () and result.rows == ()
    assert genres.combine(genres.youtube_candidates((), ())).genres == ()


def test_youtube_genero_pesa_mas_que_tag_y_todo_es_genero():
    candidates = genres.youtube_candidates(
        ["J-Pop", "Rock"], ["official video", "anime", "2010s", "indie rock"]
    )
    result = genres.combine(candidates, exclude=["Canal"])
    assert result.genres == ("j-pop", "rock", "anime")
    assert "official video" not in {row.tag for row in result.rows}
    assert "2010s" in result.tags
    by_tag = {row.tag: row for row in result.rows}
    assert (by_tag["j-pop"].source, by_tag["j-pop"].weight) == ("youtube", 1.0)
    assert (by_tag["anime"].source, by_tag["anime"].weight) == ("youtube", 0.3)
    assert by_tag["anime"].is_genre == 1
    assert by_tag["2010s"].is_genre == 0
    assert all(row.weight <= 1.0 for row in result.rows)


def test_generos_principales_maximo_tres_y_tags_maximo_diez():
    many_genres = ["rock", "jazz", "blues", "soul", "funk", "metal"]
    result = genres.combine(genres.youtube_candidates(many_genres, []))
    assert len(result.genres) == 3
    assert result.genres == ("rock", "jazz", "blues")

    many_tags = [f"tag{i:02d} x" for i in range(15)]
    result = genres.combine(genres.youtube_candidates([], many_tags))
    assert result.genres == ()
    assert len(result.tags) == genres.MAX_TAGS
    assert result.tags[0] == "tag00 x"


def test_peso_por_debajo_del_umbral_no_es_genero():
    result = genres.combine([("rock", "youtube_tag", 0.1)])
    assert result.genres == () and "rock" in result.tags


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["  Indie   Rock ", "HipHop"], ["indie rock", "hiphop"]),
        (["j-pop", "j-pop"], ["j-pop"]),
        ([], []),
        (["uno", "dos", "tres", "cuatro", "cinco"], ["uno", "dos", "tres", "cuatro", "cinco"]),
    ],
)
def test_sanitize_user_genres(values, expected):
    assert genres.sanitize_user_genres(values) == expected


@pytest.mark.parametrize(
    "values",
    [
        ["a" * 41],
        [""],
        ["   "],
        ["uno", "dos", "tres", "cuatro", "cinco", "seis"],
        ["x\x00y"],
        ["ok", 3],
        "rock",
    ],
)
def test_sanitize_user_genres_rechaza_invalidos(values):
    with pytest.raises(ValueError):
        genres.sanitize_user_genres(values)


# -- source_meta de yt-dlp ----------------------------------------------------

def test_source_meta_capa_y_extrae_los_campos():
    meta = downloads.source_meta_of(
        {
            "track": "  Canción  ",
            "artist": "Artista YouTube Music",
            "uploader": "Canal",
            "album": "Álbum",
            "release_year": "2021",
            "genre": "J-Pop",
            "categories": ["Music", "Entertainment"],
            "unknown": "se descarta",
        }
    )
    assert meta == {
        "track": "Canción",
        "artist": "Artista YouTube Music",
        "album": "Álbum",
        "release_year": 2021,
        "genres": ["J-Pop"],
        "categories": ["Music", "Entertainment"],
    }
    assert downloads.source_meta_of({}) == {}


def test_source_meta_limita_listas_y_texto():
    meta = downloads.source_meta_of(
        {
            "genres": ["g" * 400] + [f"genero {i}" for i in range(20)],
            "categories": "Music",
            "release_year": 1500,
        }
    )
    assert len(meta["genres"]) == downloads.MAX_SOURCE_ITEMS
    assert len(meta["genres"][0]) == 300
    assert meta["categories"] == ["Music"]
    assert "release_year" not in meta
    assert "artist" not in meta and "track" not in meta


# -- A7: géneros de YouTube al guardar la pista -----------------------------

def _genre_client(tmp_path: Path, source_meta: dict, tags: tuple[str, ...], title: str):
    data_dir = tmp_path / "datos"

    def fake_downloader(spec, report, cancel, find_existing):
        tmp_dir = data_dir / "tmp" / spec.job_id
        media_path = write_tiny_wav(tmp_dir / f"{spec.item_id}.wav")
        return DownloadResult(
            kind=spec.mode,
            extractor="youtube",
            source_id=spec.title or spec.url,
            source_url=spec.url,
            title=spec.title or title,
            artist="Canal",
            album="Álbum",
            channel="Canal",
            channel_url="https://www.youtube.com/channel/UC1",
            tags=tags,
            source_meta=source_meta,
            media=MediaInfo(
                container="wav", vcodec=None, acodec="pcm_s16le", height=None,
                duration=0.2, path=media_path,
            ),
        )

    app = create_app(
        dist_dir=None, data_dir=data_dir, analyzer=fake_analyzer, downloader=fake_downloader
    )
    return TestClient(app, base_url="http://127.0.0.1:8765")


def test_a7_generos_y_tags_de_youtube_al_guardar(tmp_path):
    with _genre_client(
        tmp_path,
        {"track": "Ignorado", "genres": ["J-Pop", "Official Video"]},
        ("official video", "2010s", "Canal", "Tokyo", "Tokyo Night", "indie rock"),
        "Tokyo",
    ) as client:
        response = client.post(
            "/api/downloads",
            json={"mode": "audio", "items": [{"url": VIDEO, "title": "Tokyo"}]},
        )
        assert response.status_code == 202, response.text
        job = wait_job(client, response.json()["job_id"])
        assert job["status"] == "done", job
        track_id = job["items"][0]["track_id"]

        detail = client.get(f"/api/tracks/{track_id}").json()
        assert detail["genres"] == ["j-pop", "indie rock"]  # "Official Video" es basura
        assert detail["genre_source"] == "auto"
        assert "2010s" in detail["tags"]
        assert "tokyo night" in detail["tags"]
        # El nombre del canal y del título y la basura no llegan a tags; los géneros no se repiten.
        assert "canal" not in detail["tags"] and "tokyo" not in detail["tags"]
        assert "official video" not in detail["tags"]
        assert "indie rock" not in detail["tags"]
        assert not set(detail["tags"]) & set(detail["genres"])

        row = client.app.state.ctx.db.get_track(track_id)
        meta = json.loads(row["source_meta"])
        assert meta["genres"] == ["J-Pop", "Official Video"]
        stored = client.app.state.ctx.db.get_track_tags(track_id)
        assert any(tag["tag"] == "j-pop" and tag["is_genre"] == 1 for tag in stored)
        assert all(tag["source"] == "youtube" for tag in stored)

        listed = client.get("/api/tracks").json()[0]
        assert listed["genres"] == detail["genres"]
        assert listed["tags"] == detail["tags"]
        assert listed["genre_source"] == "auto"


def test_a7_sin_generos_de_youtube_no_inventa(tmp_path):
    with _genre_client(tmp_path, {}, ("official video", "lyrics", "favorites"), "Uno") as client:
        response = client.post(
            "/api/downloads",
            json={"mode": "audio", "items": [{"url": VIDEO, "title": "Uno"}]},
        )
        job = wait_job(client, response.json()["job_id"])
        detail = client.get(f"/api/tracks/{job['items'][0]['track_id']}").json()
        assert detail["genres"] == []
        assert detail["tags"] == []
        assert detail["genre_source"] == "auto"


def test_a7_fallo_al_calcular_generos_no_falla_la_descarga(tmp_path, monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("secreto")

    monkeypatch.setattr(genres, "combine", boom)
    with _genre_client(
        tmp_path, {"genres": ["J-Pop"]}, ("indie rock",), "Tokyo"
    ) as client:
        response = client.post(
            "/api/downloads",
            json={"mode": "audio", "items": [{"url": VIDEO, "title": "Tokyo"}]},
        )
        job = wait_job(client, response.json()["job_id"])
        assert job["status"] == "done", job
        assert job["items"][0]["status"] == "done"
        track_id = job["items"][0]["track_id"]
        detail = client.get(f"/api/tracks/{track_id}").json()
        assert detail["genres"] == []
        assert detail["genre_source"] == "auto"
        row = client.app.state.ctx.db.get_track(track_id)
        assert json.loads(row["source_meta"]) == {"genres": ["J-Pop"]}
        assert client.app.state.ctx.db.conn.execute(
            "SELECT COUNT(*) FROM tracks"
        ).fetchone()[0] == 1
        assert "RuntimeError" in caplog.text and track_id in caplog.text
        assert "secreto" not in caplog.text


def test_a7_fallo_al_guardar_tags_no_falla_la_descarga(tmp_path, monkeypatch):
    with _genre_client(
        tmp_path, {"genres": ["J-Pop"]}, ("indie rock",), "Tokyo"
    ) as client:
        db = client.app.state.ctx.db

        def boom(*args, **kwargs):
            raise RuntimeError("fallo de tags")

        monkeypatch.setattr(db, "set_track_tags", boom)
        response = client.post(
            "/api/downloads",
            json={"mode": "audio", "items": [{"url": VIDEO, "title": "Tokyo"}]},
        )
        job = wait_job(client, response.json()["job_id"])
        assert job["status"] == "done", job
        assert job["items"][0]["status"] == "done"
        track_id = job["items"][0]["track_id"]
        detail = client.get(f"/api/tracks/{track_id}").json()
        assert detail["genres"] == ["j-pop", "indie rock"]
        assert detail["genre_source"] == "auto"
        assert db.conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 1


# -- PATCH de géneros ---------------------------------------------------------

def _new_track(client: TestClient) -> str:
    response = client.post(
        "/api/downloads",
        json={"mode": "audio", "items": [{"url": VIDEO, "title": "Uno"}]},
    )
    job = wait_job(client, response.json()["job_id"])
    return job["items"][0]["track_id"]


def test_patch_lista_deja_genre_source_user(client):
    track_id = _new_track(client)
    response = client.patch(
        f"/api/tracks/{track_id}",
        json={"genres": ["  Indie   Rock ", "HipHop", "indie rock"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["genres"] == ["indie rock", "hiphop"]
    assert body["genre_source"] == "user"
    listed = client.get("/api/tracks").json()[0]
    assert listed["genres"] == ["indie rock", "hiphop"]


def test_patch_null_recalcula_generos_de_youtube(tmp_path):
    with _genre_client(
        tmp_path,
        {"genres": ["J-Pop", "Official Video"]},
        ("indie rock", "Tokyo"),
        "Tokyo",
    ) as client:
        response = client.post(
            "/api/downloads",
            json={"mode": "audio", "items": [{"url": VIDEO, "title": "Tokyo"}]},
        )
        job = wait_job(client, response.json()["job_id"])
        track_id = job["items"][0]["track_id"]
        db = client.app.state.ctx.db
        db.set_track_tags(
            track_id,
            db.get_track_tags(track_id)
            + [{"tag": "shoegaze", "source": "user", "weight": 0.8, "is_genre": 1}],
        )
        body = client.patch(
            f"/api/tracks/{track_id}", json={"genres": ["rock", "jazz"]}
        ).json()
        assert body["genres"] == ["rock", "jazz"]
        assert body["genre_source"] == "user"

        response = client.patch(f"/api/tracks/{track_id}", json={"genres": None})
        assert response.status_code == 200
        body = response.json()
        assert body["genres"] == ["j-pop", "indie rock"]
        assert body["genre_source"] == "auto"
        stored = db.get_track_tags(track_id)
        assert any(tag["tag"] == "shoegaze" and tag["source"] == "user" for tag in stored)
        assert any(tag["tag"] == "j-pop" and tag["source"] == "youtube" for tag in stored)


def test_patch_null_sin_datos_deja_generos_vacios(client):
    track_id = _new_track(client)
    assert client.patch(
        f"/api/tracks/{track_id}", json={"genres": ["rock", "jazz"]}
    ).json()["genre_source"] == "user"
    response = client.patch(f"/api/tracks/{track_id}", json={"genres": None})
    assert response.status_code == 200
    body = response.json()
    assert body["genres"] == []
    assert body["genre_source"] == "auto"


@pytest.mark.parametrize(
    "genres_value",
    [
        ["a" * 41],
        [""],
        [123],
        ["uno", "dos", "tres", "cuatro", "cinco", "seis"],
        "rock",
    ],
)
def test_patch_generos_invalidos(client, genres_value):
    track_id = _new_track(client)
    before = client.get(f"/api/tracks/{track_id}").json()
    response = client.patch(f"/api/tracks/{track_id}", json={"genres": genres_value})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    after = client.get(f"/api/tracks/{track_id}").json()
    assert (after["genres"], after["genre_source"]) == (before["genres"], before["genre_source"])
    assert after["genre_source"] == "auto"


def test_patch_no_incluir_genres_no_cambia_la_fuente(client):
    track_id = _new_track(client)
    client.patch(f"/api/tracks/{track_id}", json={"genres": ["rock"]})
    body = client.patch(f"/api/tracks/{track_id}", json={"title": "Otro"}).json()
    assert body["genres"] == ["rock"] and body["genre_source"] == "user"


# -- migración v7 → v8 --------------------------------------------------------

def _v7_schema() -> str:
    old = re.sub(
        r"\nCREATE TABLE IF NOT EXISTS (?:track_tags|recommendations) \(.*?\n\);\n",
        "\n",
        SCHEMA,
        flags=re.S,
    )
    for fragment in (
        "  source_meta  TEXT,\n",
        "  genres       TEXT,\n",
        "  genre_source TEXT,\n",
        "  enriched_at  TEXT,\n",
    ):
        assert fragment in old
        old = old.replace(fragment, "")
    assert "track_tags" not in old and "source_meta" not in old
    return old


def _snapshot(conn: sqlite3.Connection, tables: dict[str, list[str]]) -> dict:
    return {
        table: [tuple(row) for row in conn.execute(
            f"SELECT {', '.join(columns)} FROM {table} ORDER BY rowid"
        )]
        for table, columns in tables.items()
    }


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_migracion_v7_a_v8_conserva_las_filas_y_es_repetible(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.executescript(_v7_schema())
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " vcodec, acodec, height, duration, title, artist, album, has_cover, created_at,"
        " channel, channel_url, channel_avatar, description, tags)"
        " VALUES ('t1','https://www.youtube.com/watch?v=a','youtube','a','audio','original.mp3',"
        " 'mp3',NULL,'mp3',NULL,200.0,'Canción','Artista','Álbum',1,'2026-01-01T00:00:00Z',"
        " 'Canal','https://www.youtube.com/channel/UC1',NULL,'Descripción','[\"rock\"]')"
    )
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " duration, title, has_cover, created_at)"
        " VALUES ('t2','https://example.com/b','soundcloud','b','audio','original.opus',"
        " 'opus',10.0,'Vieja',0,'2026-01-02T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO jobs (id, type, status, params, created_at, finished_at, error, retry_of, hidden)"
        " VALUES ('j1','download','done','{\"mode\":\"audio\",\"items\":[]}',"
        " '2026-01-01T00:00:00Z','2026-01-01T00:00:05Z',NULL,NULL,0)"
    )
    conn.execute(
        "INSERT INTO job_items (job_id, position, label, source_url, track_id, status, progress)"
        " VALUES ('j1',1,'Canción','https://www.youtube.com/watch?v=a','t1','done',1.0)"
    )
    conn.execute("INSERT INTO settings (key, value) VALUES ('default_mode', '\"audio\"')")
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    tables = {
        table: _columns(conn, table)
        for table in ("tracks", "jobs", "job_items", "settings")
    }
    before = _snapshot(conn, tables)
    conn.close()

    for attempt in range(2):
        db = Database(path)
        assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 10
        assert _snapshot(
            db.conn, {table: columns for table, columns in tables.items()}
        ) == before

        old = db.get_track("t1")
        assert old["title"] == "Canción" and old["tags"] == '["rock"]'
        assert old["description"] == "Descripción" and old["has_cover"] == 1
        for column in ("source_meta", "genres", "genre_source", "enriched_at"):
            assert old[column] is None
        assert db.get_track("t2")["genres"] is None and db.get_track("t2")["channel"] is None
        assert db.get_track_genres("t1") == []
        assert db.get_track_tags("t1") == []
        assert len(db.list_tracks()) == 2
        tables_present = {
            row["name"]
            for row in db.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"track_tags", "recommendations"} <= tables_present
        assert "lastfm_cache" not in tables_present  # fase 4: ya no se crea
        db.close()

    # El intento 2 no cambió la versión ni volvió a tocar filas.
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 10
    assert _snapshot(conn, tables) == before
    conn.close()


def test_migracion_v6_a_v8_actualiza_sin_perder_datos(tmp_path):
    path = tmp_path / "v6.db"
    conn = sqlite3.connect(path)
    old = _v7_schema().replace(
        "  error       TEXT,\n  retry_of    TEXT,\n  hidden      INTEGER NOT NULL DEFAULT 0\n",
        "  error       TEXT\n",
    )
    assert "retry_of" not in old.split("CREATE INDEX")[0].split("CREATE TABLE IF NOT EXISTS jobs")[1].split(");")[0]
    conn.executescript(old)
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " duration, title, has_cover, created_at)"
        " VALUES ('t1','u','e','s','audio','original.mp3','mp3',1.0,'Vieja',0,'t')"
    )
    conn.execute("PRAGMA user_version = 6")
    conn.commit()
    conn.close()

    db = Database(path)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == 10
    track = db.get_track("t1")
    assert track["title"] == "Vieja" and track["genres"] is None
    assert db.conn.execute("PRAGMA table_info(track_tags)").fetchall()
    db.close()


def test_migracion_crea_respaldo_consistente_y_conserva_tres(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    conn.close()

    db = Database(path)
    db.conn
    db.close()
    backups = sorted(tmp_path.glob("musica.db.backup-*.sqlite"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 7
    backup.close()


def test_migracion_poda_respaldo_propios_sin_borrar_ajenos_ni_enlaces(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    db = Database(path)
    own_backups = []
    for index in range(4):
        before = set(tmp_path.glob("musica.db.backup-*.sqlite"))
        db._backup_before_migration(conn, 7)
        created = set(tmp_path.glob("musica.db.backup-*.sqlite")) - before
        assert len(created) == 1
        backup = next(iter(created))
        own_backups.append(backup)
        os.utime(backup, (index + 100, index + 100))
    conn.close()

    legacy = tmp_path / "musica.db.backup-legacy.sqlite"
    unrelated = tmp_path / "musica.db.backup-unrelated.sqlite"
    for foreign in (legacy, unrelated):
        conn = sqlite3.connect(foreign)
        conn.execute("PRAGMA user_version = 7")
        conn.commit()
        conn.close()
    text_backup = tmp_path / "musica.db.backup-not-sqlite.sqlite"
    text_backup.write_text("no borrar")
    target = tmp_path / "unrelated-target.txt"
    target.write_text("no borrar el destino del enlace")
    symlink = tmp_path / "musica.db.backup-link.sqlite"
    symlink.symlink_to(target)
    for index, foreign in enumerate((legacy, unrelated, text_backup, target)):
        os.utime(foreign, (index + 1, index + 1))
    before_migration = set(tmp_path.glob("musica.db.backup-*.sqlite"))

    db.conn
    db.close()
    migration_backup = set(tmp_path.glob("musica.db.backup-*.sqlite")) - before_migration
    assert len(migration_backup) == 1
    migration_backup = next(iter(migration_backup))
    assert all(backup.exists() for backup in (legacy, unrelated, text_backup))
    assert symlink.is_symlink()
    assert target.exists()
    assert not own_backups[0].exists()
    assert not own_backups[1].exists()
    assert own_backups[2].exists()
    assert own_backups[3].exists()
    assert sum(backup.exists() for backup in (*own_backups, migration_backup)) == 3
    backup_conn = sqlite3.connect(migration_backup)
    identity = backup_conn.execute(
        "SELECT backup_id FROM _mdtime_backup_identity"
    ).fetchone()[0]
    backup_conn.close()
    assert identity == migration_backup.stem.rsplit("-", 1)[-1]


def test_fallo_del_respaldo_detiene_la_migracion(tmp_path, monkeypatch):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    conn.close()
    monkeypatch.setattr(
        Database,
        "_backup_before_migration",
        lambda *_args: (_ for _ in ()).throw(
            RuntimeError("No se pudo crear el respaldo; no se migra la base.")
        ),
    )

    with pytest.raises(RuntimeError, match="no se migra"):
        Database(path).conn
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
    conn.close()


def test_base_mas_nueva_no_se_abre_ni_se_modifica(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="más nueva"):
        Database(path).conn
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION + 1
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall() == []
    conn.close()


def test_db_track_tags_y_genres_ida_y_vuelta(tmp_path):
    db = Database(tmp_path / "musica.db")
    db.create_track(
        {
            "id": "a" * 32, "source_url": "u", "extractor": "youtube", "source_id": "s",
            "kind": "audio", "file_name": "original.wav", "container": "wav",
            "duration": 1.0, "title": "T", "has_cover": 0, "created_at": "t",
        }
    )
    rows = [
        {"tag": "j-pop", "source": "youtube", "weight": 1.0, "is_genre": 1},
        {"tag": "2010s", "source": "youtube", "weight": 0.3, "is_genre": 0},
        {"tag": "basura", "source": "invalido", "weight": 1.0, "is_genre": 0},
    ]
    db.set_track_tags("a" * 32, rows)
    stored = db.get_track_tags("a" * 32)
    assert [(r["tag"], r["source"], r["is_genre"]) for r in stored] == [
        ("j-pop", "youtube", 1), ("2010s", "youtube", 0),
    ]
    db.set_track_tags("a" * 32, rows[:1])
    assert [r["tag"] for r in db.get_track_tags("a" * 32)] == ["j-pop"]
    assert db.tags_for_tracks(["a" * 32, "b" * 32])["a" * 32][0]["tag"] == "j-pop"

    db.set_track_genres("a" * 32, ["j-pop", "anime"], "auto")
    assert db.get_track_genres("a" * 32) == ["j-pop", "anime"]
    assert db.get_track("a" * 32)["genre_source"] == "auto"
    db.set_track_genres("a" * 32, None, "user")
    assert db.get_track_genres("a" * 32) == []
    assert db.get_track("a" * 32)["genre_source"] == "user"
    db.close()


# -- fase 4: relleno de géneros solo con YouTube --------------------------------

def _add_track(
    client: TestClient,
    track_id: str,
    *,
    genres: str | None = None,
    genre_source: str | None = "auto",
    source_meta: dict | None = None,
    tags: tuple[str, ...] = (),
) -> str:
    client.app.state.ctx.db.create_track(
        {
            "id": track_id,
            "source_url": f"https://www.youtube.com/watch?v={track_id[:8]}",
            "extractor": "youtube",
            "source_id": track_id,
            "kind": "audio",
            "file_name": "original.wav",
            "container": "wav",
            "duration": 1.0,
            "title": "Tokyo",
            "artist": "Canal",
            "album": "Álbum",
            "has_cover": 0,
            "created_at": "2026-01-01T00:00:00Z",
            "channel": "Canal",
            "tags": json.dumps(tags, ensure_ascii=False) if tags else None,
            "source_meta": json.dumps(source_meta, ensure_ascii=False) if source_meta else None,
            "genres": genres,
            "genre_source": genre_source,
        }
    )
    return track_id


def test_fill_rellena_solo_las_pistas_sin_generos(client):
    t1 = _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]}, tags=("indie rock",))
    t2 = _add_track(client, "b" * 32, genres='["rock"]', source_meta={"genres": ["Jazz"]})
    response = client.post("/api/genres/fill", json={})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 1, "updated": 1, "without_genre": 0}
    assert client.get(f"/api/tracks/{t1}").json()["genres"] == ["j-pop", "indie rock"]
    assert client.get(f"/api/tracks/{t2}").json()["genres"] == ["rock"]
    tags = client.app.state.ctx.db.get_track_tags(t1)
    assert {tag["tag"] for tag in tags} == {"j-pop", "indie rock"}
    assert all(tag["source"] == "youtube" for tag in tags)


def test_fill_con_force_recalcula_pero_respeta_usuario_y_vacio(client):
    t1 = _add_track(client, "a" * 32, genres='["rock"]', source_meta={"genres": ["J-Pop"]})
    t2 = _add_track(client, "b" * 32, genres='["jazz"]')  # sin datos: no se borra
    t3 = _add_track(
        client, "c" * 32, genres='["rock"]', genre_source="user",
        source_meta={"genres": ["J-Pop"]},
    )
    response = client.post("/api/genres/fill", json={"force": True})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 2, "updated": 1, "without_genre": 0}
    assert client.get(f"/api/tracks/{t1}").json()["genres"] == ["j-pop"]
    t2_body = client.get(f"/api/tracks/{t2}").json()
    assert t2_body["genres"] == ["jazz"] and t2_body["genre_source"] == "auto"
    t3_body = client.get(f"/api/tracks/{t3}").json()
    assert t3_body["genres"] == ["rock"] and t3_body["genre_source"] == "user"


def test_fill_pista_del_usuario_intacta(client):
    user = _add_track(
        client, "c" * 32, genres='["rock"]', genre_source="user",
        source_meta={"genres": ["J-Pop"]},
    )
    response = client.post("/api/genres/fill", json={"track_ids": [user], "force": True})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 0, "updated": 0, "without_genre": 0}
    body = client.get(f"/api/tracks/{user}").json()
    assert body["genres"] == ["rock"] and body["genre_source"] == "user"


def test_fill_pista_sin_datos_queda_vacia(client):
    empty = _add_track(client, "a" * 32, genre_source=None, genres=None)
    response = client.post("/api/genres/fill", json={"track_ids": [empty]})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 1, "updated": 0, "without_genre": 1}
    body = client.get(f"/api/tracks/{empty}").json()
    assert body["genres"] == [] and body["genre_source"] == "auto"


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"track_ids": ["no-es-un-id"]}, 404),
        ({"track_ids": ["f" * 32]}, 404),
        ({"track_ids": "a" * 32}, 422),
        ({"track_ids": ["a" * 32], "extra": 1}, 422),
        ({"force": "sí"}, 422),
        ("lista", 422),
    ],
)
def test_fill_valida_ids_y_cuerpo(client, payload, status):
    before = _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]})
    response = client.post("/api/genres/fill", json=payload)
    assert response.status_code == status, response.text
    assert client.get(f"/api/tracks/{before}").json()["genres"] == []


def test_fill_repetible_sin_cambios(client):
    _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]}, tags=("2010s",))
    first = client.post("/api/genres/fill", json={})
    assert first.status_code == 200
    assert first.json() == {"total": 1, "updated": 1, "without_genre": 0}
    second = client.post("/api/genres/fill", json={})
    assert second.json() == {"total": 0, "updated": 0, "without_genre": 0}
    forced = client.post("/api/genres/fill", json={"force": True})
    assert forced.json() == {"total": 1, "updated": 0, "without_genre": 0}


def test_fill_cero_intentos_de_red(client, monkeypatch):
    import urllib.request

    def boom(*args, **kwargs):
        raise AssertionError("llamada de red inesperada")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]}, tags=("indie rock",))
    response = client.post("/api/genres/fill", json={})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 1, "updated": 1, "without_genre": 0}


def test_fill_guardado_atomico_de_generos_y_tags(tmp_path):
    db = Database(tmp_path / "musica.db")
    db.create_track(
        {
            "id": "a" * 32, "source_url": "u", "extractor": "youtube", "source_id": "s",
            "kind": "audio", "file_name": "original.wav", "container": "wav",
            "duration": 1.0, "title": "T", "has_cover": 0, "created_at": "t",
            "genres": '["rock"]', "genre_source": "auto",
        }
    )
    db.set_track_tags(
        "a" * 32, [{"tag": "rock", "source": "youtube", "weight": 1.0, "is_genre": 1}]
    )
    rows = [{"tag": "j-pop", "source": "youtube", "weight": 1.0, "is_genre": 1}]
    db.conn.execute(
        "CREATE TRIGGER falla_tags BEFORE DELETE ON track_tags"
        " BEGIN SELECT RAISE(ABORT, 'fallo al borrar tags'); END"
    )
    db.conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        db.set_track_genres_and_tags("a" * 32, ["j-pop"], "auto", rows)
    # No se quedó a medias: ni géneros ni tags cambiaron.
    assert db.get_track_genres("a" * 32) == ["rock"]
    assert [t["tag"] for t in db.get_track_tags("a" * 32)] == ["rock"]
    db.close()


def test_fill_base_v8_con_lastfm_cache_previa(tmp_path):
    path = tmp_path / "datos" / "musica.db"
    db = Database(path)
    tables = {
        row["name"]
        for row in db.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert "lastfm_cache" not in tables  # las bases nuevas ya no la crean
    db.conn.execute(
        "CREATE TABLE lastfm_cache (key TEXT PRIMARY KEY, status TEXT NOT NULL,"
        " payload TEXT NOT NULL, fetched_at TEXT NOT NULL, expires_at TEXT NOT NULL)"
    )
    db.conn.execute(
        "INSERT INTO lastfm_cache VALUES ('vieja', 'ok', '{}',"
        " '2026-01-01T00:00:00Z', '2099-01-01T00:00:00Z')"
    )
    db.conn.commit()
    db.create_track(
        {
            "id": "a" * 32, "source_url": "u", "extractor": "youtube", "source_id": "s",
            "kind": "audio", "file_name": "original.wav", "container": "wav",
            "duration": 1.0, "title": "Tokyo", "artist": "Canal", "album": "Álbum",
            "has_cover": 0, "created_at": "t", "channel": "Canal",
            "source_meta": '{"genres": ["J-Pop"]}', "genre_source": "auto",
        }
    )
    db.close()

    app = create_app(dist_dir=None, data_dir=tmp_path / "datos", analyzer=fake_analyzer)
    with TestClient(app, base_url="http://127.0.0.1:8765") as http:
        response = http.post("/api/genres/fill", json={})
        assert response.status_code == 200, response.text
        assert response.json() == {"total": 1, "updated": 1, "without_genre": 0}
        detail = http.get(f"/api/tracks/{'a' * 32}").json()
        assert detail["genres"] == ["j-pop"]
        conn = app.state.ctx.db.conn
        assert conn.execute("SELECT COUNT(*) FROM lastfm_cache").fetchone()[0] == 1


def test_fill_no_pisa_si_la_pista_cambia_o_desaparece_al_guardar(client, monkeypatch):
    db = client.app.state.ctx.db
    edited = _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]})
    deleted = _add_track(client, "b" * 32, source_meta={"genres": ["J-Pop"]})
    original = genres.youtube_for_track
    calls: list[int] = []

    def racing(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            db.set_track_genres(edited, ["rock"], "user")  # edición entre lectura y guardado
        else:
            db.delete_track(deleted)
        return original(**kwargs)

    monkeypatch.setattr(genres, "youtube_for_track", racing)
    response = client.post("/api/genres/fill", json={})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 2, "updated": 0, "without_genre": 0}
    body = client.get(f"/api/tracks/{edited}").json()
    assert body["genres"] == ["rock"] and body["genre_source"] == "user"
    assert db.get_track(deleted) is None


def test_fill_no_escribe_si_no_cambia_nada(client):
    _add_track(client, "a" * 32, source_meta={"genres": ["J-Pop"]}, tags=("2010s",))
    first = client.post("/api/genres/fill", json={})
    assert first.json() == {"total": 1, "updated": 1, "without_genre": 0}
    conn = client.app.state.ctx.db.conn
    changes = conn.total_changes
    forced = client.post("/api/genres/fill", json={"force": True})
    assert forced.json() == {"total": 1, "updated": 0, "without_genre": 0}
    assert conn.total_changes == changes  # sin UPDATE/DELETE/INSERT
