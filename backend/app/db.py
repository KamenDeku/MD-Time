"""SQLite con ``sqlite3`` de la biblioteca estándar (sin ORM).

Una sola conexión con ``check_same_thread=False`` y un candado: el hilo de
trabajos escribe y los hilos de la API leen. El esquema se crea con
``CREATE TABLE IF NOT EXISTS`` y ``PRAGMA user_version = SCHEMA_VERSION``.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from . import safety

SCHEMA_VERSION = 10
BACKUP_METADATA_TABLE = "_mdtime_backup_identity"
BACKUP_METADATA_MARKER = "mdtime-owned-backup-v1"

# Columnas añadidas después de la versión 1: se agregan sin tocar las filas.
ADDED_TRACK_COLUMNS = (
    "channel", "channel_url", "channel_avatar", "description", "tags",
    # v8: géneros y metadatos de la fuente (spec §6)
    "source_meta", "genres", "genre_source", "enriched_at",
)
ADDED_JOB_COLUMNS = (
    ("retry_of", "TEXT"),
    ("hidden", "INTEGER NOT NULL DEFAULT 0"),
)
ADDED_ITEM_COLUMNS = (
    ("dismissed", "INTEGER NOT NULL DEFAULT 0"),
    ("error_kind", "TEXT NOT NULL DEFAULT 'other'"),
    ("error_detail", "TEXT"),
    # v9: NULL = exportación antigua (en exportados/); 'musica' = en la carpeta de música
    ("output_in", "TEXT"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
  id           TEXT PRIMARY KEY,
  source_url   TEXT NOT NULL,
  extractor    TEXT NOT NULL,
  source_id    TEXT NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('video','audio')),
  file_name    TEXT NOT NULL,
  container    TEXT NOT NULL,
  vcodec       TEXT,
  acodec       TEXT,
  height       INTEGER,
  duration     REAL NOT NULL,
  title        TEXT NOT NULL,
  artist       TEXT,
  album        TEXT,
  has_cover    INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  channel      TEXT,
  channel_url  TEXT,
  channel_avatar TEXT,
  description  TEXT,
  tags         TEXT,
  source_meta  TEXT,
  genres       TEXT,
  genre_source TEXT,
  enriched_at  TEXT,
  UNIQUE (extractor, source_id, kind)
);

CREATE TABLE IF NOT EXISTS jobs (
  id          TEXT PRIMARY KEY,
  type        TEXT NOT NULL CHECK (type IN ('download','export')),
  status      TEXT NOT NULL,
  params      TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  finished_at TEXT,
  error       TEXT,
  retry_of    TEXT,
  hidden      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS job_items (
  id          INTEGER PRIMARY KEY,
  job_id      TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  position    INTEGER NOT NULL,
  label       TEXT NOT NULL,
  source_url  TEXT,
  track_id    TEXT REFERENCES tracks(id) ON DELETE SET NULL,
  format      TEXT,
  status      TEXT NOT NULL,
  progress    REAL NOT NULL DEFAULT 0,
  output_name TEXT,
  error       TEXT,
  error_kind  TEXT NOT NULL DEFAULT 'other',
  error_detail TEXT,
  dismissed   INTEGER NOT NULL DEFAULT 0,
  output_in   TEXT
);

-- v9: de qué descarga viene cada archivo exportado a la carpeta de música. ``rel`` sigue al archivo
-- cuando la app lo renombra o lo convierte a FLAC; si se borra la pista, se borra la fila.
CREATE TABLE IF NOT EXISTS music_exports (
  id         INTEGER PRIMARY KEY,
  track_id   TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  rel        TEXT NOT NULL,
  item_id    INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS music_exports_rel ON music_exports(rel);
CREATE INDEX IF NOT EXISTS music_exports_track ON music_exports(track_id);

-- v10: copias que MD-Time dejó en la carpeta de música al igualar el volumen de archivos propios.
-- ``rel`` sigue al archivo cuando la app lo renombra o lo convierte; nunca se borra el archivo.
CREATE TABLE IF NOT EXISTS local_copies (
  rel        TEXT PRIMARY KEY,
  item_id    INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS searches (
  query       TEXT PRIMARY KEY,
  results     TEXT NOT NULL,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS renames (
  id          INTEGER PRIMARY KEY,
  batch       TEXT NOT NULL,
  root        TEXT NOT NULL,
  old_rel     TEXT NOT NULL,
  new_rel     TEXT NOT NULL,
  temp_name   TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime_ns    INTEGER NOT NULL,
  status      TEXT NOT NULL DEFAULT 'pendiente',
  created_at  TEXT NOT NULL
);

-- El CHECK conserva 'lastfm_track' y 'lastfm_artist': cambiarlo obligaría a
-- rehacer la tabla, y una base v8 anterior puede tener filas con esas fuentes.
CREATE TABLE IF NOT EXISTS track_tags (
  track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  tag      TEXT NOT NULL,
  source   TEXT NOT NULL CHECK (source IN ('youtube','lastfm_track','lastfm_artist','user')),
  weight   REAL NOT NULL,
  is_genre INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (track_id, tag, source)
);

CREATE TABLE IF NOT EXISTS recommendations (
  scope      TEXT PRIMARY KEY,
  payload    TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""

# Columnas que la API/hilo pueden actualizar sin tocar el resto.
TRACK_FIELDS = (
    "source_url", "extractor", "source_id", "kind", "file_name", "container",
    "vcodec", "acodec", "height", "duration", "title", "artist", "album",
    "has_cover", "created_at", "channel", "channel_url", "channel_avatar",
    "description", "tags", "source_meta", "genres", "genre_source", "enriched_at",
)
ITEM_FIELDS = (
    "status", "progress", "track_id", "error", "error_kind", "error_detail",
    "output_name", "format", "output_in",
)
JOB_FIELDS = ("status", "finished_at", "error")

DEFAULT_SETTINGS = {"default_mode": "audio", "target_lufs": -14.0, "true_peak": -1.0}

SUMMARY_SQL = """
SELECT j.id, j.type, j.status, j.created_at, j.finished_at, j.error, j.params,
       j.retry_of, j.hidden,
       (SELECT COUNT(*) FROM job_items i WHERE i.job_id = j.id) AS total,
       (SELECT COUNT(*) FROM job_items i WHERE i.job_id = j.id
            AND i.status IN ('done', 'skipped')) AS done,
       (SELECT COUNT(*) FROM job_items i WHERE i.job_id = j.id
            AND i.status = 'failed') AS failed
FROM jobs j
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _posix_rel(rel: str) -> str:
    """Ruta relativa con ``/``: las antiguas de Windows traen ``\\``."""
    return rel.replace("\\", "/")


class Database:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        # Lo pone la app: ``True`` si otro MD-Time tomó la biblioteca (por ejemplo, tras suspender el PC).
        self.vigilar: Callable[[], bool] = lambda: False
        self._bloqueada = False

    # -- conexión -----------------------------------------------------------
    @property
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self.vigilar():
                self.bloquear()
            if self._conn is None:
                if self._bloqueada:
                    raise sqlite3.OperationalError("La biblioteca la usa otro MD-Time.")
                existing_file = self.path.is_file() and self.path.stat().st_size > 0
                self.path.parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                previous_version = conn.execute("PRAGMA user_version").fetchone()[0]
                if previous_version > SCHEMA_VERSION:
                    conn.close()
                    raise RuntimeError(
                        f"La base de datos es más nueva (v{previous_version}) que esta versión "
                        f"(v{SCHEMA_VERSION}); no se abrió ni se modificó."
                    )
                try:
                    if existing_file and previous_version < SCHEMA_VERSION:
                        self._backup_before_migration(conn, previous_version)
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA foreign_keys = ON")
                    conn.executescript(SCHEMA)
                    existing = {row["name"] for row in conn.execute("PRAGMA table_info(tracks)")}
                    for column in ADDED_TRACK_COLUMNS:
                        if column not in existing:
                            conn.execute(f"ALTER TABLE tracks ADD COLUMN {column} TEXT")
                    job_columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
                    for column, definition in ADDED_JOB_COLUMNS:
                        if column not in job_columns:
                            conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {definition}")
                    conn.execute("CREATE INDEX IF NOT EXISTS jobs_retry_of ON jobs(retry_of)")
                    item_columns = {row["name"] for row in conn.execute("PRAGMA table_info(job_items)")}
                    for column, definition in ADDED_ITEM_COLUMNS:
                        if column not in item_columns:
                            conn.execute(f"ALTER TABLE job_items ADD COLUMN {column} {definition}")
                    if previous_version < 7:
                        self._backfill_retry_of(conn)
                    if previous_version < 10:
                        self._backfill_local_copies(conn)
                    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    conn.commit()
                    if existing_file and previous_version < SCHEMA_VERSION:
                        self._prune_backups()
                except Exception:
                    conn.rollback()
                    conn.close()
                    raise
                self._conn = conn
            return self._conn

    def _backup_before_migration(self, conn: sqlite3.Connection, version: int) -> None:
        target: Optional[Path] = None
        file_identity: Optional[tuple[int, int]] = None
        try:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            backup_id = uuid.uuid4().hex
            target = self.path.with_name(
                f"{self.path.name}.backup-{stamp}-{backup_id}.sqlite"
            )
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                created = os.fstat(fd)
                file_identity = (created.st_dev, created.st_ino)
            finally:
                os.close(fd)
            backup = sqlite3.connect(target)
            try:
                conn.backup(backup)
                backup.execute(
                    f'CREATE TABLE "{BACKUP_METADATA_TABLE}" '
                    "(marker TEXT NOT NULL, backup_id TEXT NOT NULL)"
                )
                backup.execute(
                    f'INSERT INTO "{BACKUP_METADATA_TABLE}" VALUES (?, ?)',
                    (BACKUP_METADATA_MARKER, backup_id),
                )
                backup.commit()
            finally:
                backup.close()
        except Exception:
            if target is not None and file_identity is not None:
                try:
                    current = target.lstat()
                    if (
                        stat.S_ISREG(current.st_mode)
                        and current.st_nlink == 1
                        and (current.st_dev, current.st_ino) == file_identity
                    ):
                        target.unlink()
                except FileNotFoundError:
                    pass
            raise RuntimeError(
                f"No se pudo crear el respaldo de la base v{version}; no se migra la base."
            ) from None

    def _prune_backups(self) -> None:
        backups = []
        for path in self.path.parent.glob(f"{self.path.name}.backup-*.sqlite"):
            info = self._owned_backup_stat(path)
            if info is not None:
                backups.append((path, info))
        backups.sort(key=lambda backup: backup[1].st_mtime_ns)
        for old, original in backups[:-3]:
            try:
                current = old.lstat()
            except FileNotFoundError:
                continue
            if (
                stat.S_ISREG(current.st_mode)
                and current.st_nlink == 1
                and (current.st_dev, current.st_ino) == (original.st_dev, original.st_ino)
            ):
                old.unlink()

    @staticmethod
    def _owned_backup_stat(path: Path) -> Optional[os.stat_result]:
        try:
            info = path.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return None

        backup_id = path.stem.rsplit("-", 1)[-1]
        try:
            if uuid.UUID(hex=backup_id).hex != backup_id:
                return None
        except ValueError:
            return None

        try:
            backup = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
            try:
                row = backup.execute(
                    f'SELECT backup_id FROM "{BACKUP_METADATA_TABLE}" WHERE marker = ?',
                    (BACKUP_METADATA_MARKER,),
                ).fetchone()
            finally:
                backup.close()
        except (OSError, sqlite3.Error):
            return None
        if row is None or row[0] != backup_id:
            return None
        return info

    @staticmethod
    def _backfill_local_copies(conn: sqlite3.Connection) -> None:
        """Anota las copias que ya dejaron las exportaciones de archivos propios (solo al migrar a v10)."""
        rows = conn.execute(
            "SELECT i.id, i.output_name, j.params, j.created_at FROM job_items i"
            " JOIN jobs j ON j.id = i.job_id"
            " WHERE j.type = 'export' AND i.output_in = 'musica' AND i.status = 'done'"
            " AND i.output_name IS NOT NULL AND i.output_name != ''"
        ).fetchall()
        for row in rows:
            try:
                params = json.loads(row["params"])
            except (TypeError, ValueError):
                continue
            if not isinstance(params, dict) or not params.get("local") or params.get("flac"):
                continue
            conn.execute(
                "INSERT OR IGNORE INTO local_copies (rel, item_id, created_at) VALUES (?, ?, ?)",
                (_posix_rel(row["output_name"]), row["id"], row["created_at"]),
            )

    @staticmethod
    def _backfill_retry_of(conn: sqlite3.Connection) -> None:
        """Deduce el origen de los reintentos que ya existían (solo al migrar a v7).

        Un reintento copia elementos descartados de su origen: mismo tipo, mismos
        parámetros salvo la lista, y cada elemento coincide por URL (o etiqueta).
        Si no cuadra con un origen anterior, el trabajo se queda suelto.
        """

        def base_params(raw: str) -> dict:
            try:
                params = json.loads(raw)
            except (TypeError, ValueError):
                return {}
            if not isinstance(params, dict):
                return {}
            params = {k: v for k, v in params.items() if k not in ("items", "files")}
            params.setdefault("mode", "audio")
            return params

        jobs = conn.execute(
            "SELECT id, type, params, created_at, retry_of FROM jobs ORDER BY created_at, rowid"
        ).fetchall()
        keys: dict[str, set] = {}
        dismissed: dict[str, set] = {}
        for row in conn.execute(
            "SELECT job_id, COALESCE(source_url, label) AS key, status, dismissed FROM job_items"
        ):
            keys.setdefault(row["job_id"], set()).add(row["key"])
            if row["status"] == "failed" and row["dismissed"]:
                dismissed.setdefault(row["job_id"], set()).add(row["key"])
        roots: dict[str, Optional[str]] = {}
        earlier: list[sqlite3.Row] = []
        for job in jobs:
            roots[job["id"]] = job["retry_of"]
            wanted = keys.get(job["id"])
            if job["retry_of"] is None and wanted:
                own = base_params(job["params"])
                for source in reversed(earlier):
                    if (
                        source["type"] == job["type"]
                        and wanted <= dismissed.get(source["id"], set())
                        and base_params(source["params"]) == own
                    ):
                        roots[job["id"]] = roots.get(source["id"]) or source["id"]
                        conn.execute(
                            "UPDATE jobs SET retry_of = ? WHERE id = ?",
                            (roots[job["id"]], job["id"]),
                        )
                        break
            earlier.append(job)

    def bloquear(self) -> None:
        """Deja la base sin escrituras, tampoco el volcado del WAL al cerrar."""
        with self._lock:
            self._bloqueada = True
            if self._conn is None:
                return
            self._conn.rollback()
            self._conn.execute("PRAGMA query_only = ON")
            self._conn.execute("PRAGMA wal_autocheckpoint = 0")
            if hasattr(self._conn, "setconfig"):  # Python 3.12 o superior
                self._conn.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # -- trabajos -----------------------------------------------------------
    def recover_interrupted(self) -> None:
        now = utc_now()
        with self._lock:
            conn = self.conn
            conn.execute(
                "UPDATE jobs SET status = 'failed', error = 'interrumpido', finished_at = ?"
                " WHERE status IN ('queued', 'running')",
                (now,),
            )
            conn.execute(
                "UPDATE job_items SET status = 'failed', error = 'interrumpido'"
                " WHERE status IN ('queued', 'running')",
            )
            conn.commit()

    def add_skipped_item(self, job_id: str, label: str, error: str) -> None:
        """Un aviso dentro del informe de un trabajo ya creado."""
        with self._lock:
            self.conn.execute(
                "INSERT INTO job_items (job_id, position, label, status, error)"
                " SELECT ?, COALESCE(MAX(position), 0) + 1, ?, 'skipped', ?"
                " FROM job_items WHERE job_id = ?",
                (job_id, label, error, job_id),
            )
            self.conn.commit()

    def _insert_job(self, conn: sqlite3.Connection, job: dict, items: Iterable[dict]) -> None:
        conn.execute(
            "INSERT INTO jobs (id, type, status, params, created_at, retry_of)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job["id"], job["type"], job["status"], job["params"], job["created_at"],
             job.get("retry_of")),
        )
        conn.executemany(
            "INSERT INTO job_items (job_id, position, label, source_url, status,"
            " track_id, format) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (job["id"], item["position"], item["label"], item.get("source_url"),
                 item.get("status", "queued"), item.get("track_id"), item.get("format"))
                for item in items
            ],
        )

    def create_job(self, job: dict, items: Iterable[dict]) -> None:
        with self._lock:
            conn = self.conn
            self._insert_job(conn, job, items)
            conn.commit()

    def create_retry_job(
        self, job: dict, items: Iterable[dict], source_job_id: str, item_ids: Iterable[int]
    ) -> bool:
        """Crea el trabajo y descarta los errores de origen en una sola transacción.

        Devuelve False sin marcar ni crear nada si algún elemento ya estaba
        descartado o dejó de tener error (dos reintentos a la vez).
        """
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return False
        marks = ", ".join("?" for _ in ids)
        with self._lock:
            conn = self.conn
            try:
                cursor = conn.execute(
                    "UPDATE job_items SET dismissed = 1"
                    f" WHERE job_id = ? AND status = 'failed' AND dismissed = 0"
                    f" AND id IN ({marks})",
                    (source_job_id, *ids),
                )
                if cursor.rowcount != len(ids):
                    conn.rollback()
                    return False
                origin = conn.execute(
                    "SELECT retry_of FROM jobs WHERE id = ?", (source_job_id,)
                ).fetchone()
                job = {**job, "retry_of": (origin["retry_of"] if origin else None) or source_job_id}
                self._insert_job(conn, job, items)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return True

    def get_job(self, job_id: str) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute(SUMMARY_SQL + " WHERE j.id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                SUMMARY_SQL + " ORDER BY j.created_at DESC, j.rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_job_groups(self, limit: int = 50) -> list[dict]:
        """Un trabajo por descarga original, con sus reintentos y totales combinados.

        Un elemento que falló en el origen y salió bien en un reintento cuenta como
        listo: cada elemento de un reintento sustituye a uno fallido del anterior.
        """
        with self._lock:
            roots = self.conn.execute(
                SUMMARY_SQL + " WHERE j.retry_of IS NULL AND j.hidden = 0"
                " ORDER BY j.created_at DESC, j.rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            ids = [row["id"] for row in roots]
            children: dict[str, list[dict]] = {}
            if ids:
                marks = ", ".join("?" for _ in ids)
                for row in self.conn.execute(
                    SUMMARY_SQL + f" WHERE j.retry_of IN ({marks})"
                    " ORDER BY j.created_at ASC, j.rowid ASC",
                    ids,
                ):
                    children.setdefault(row["retry_of"], []).append(dict(row))
        groups = []
        for row in roots:
            root = dict(row)
            retries = children.get(root["id"], [])
            family = [root, *retries]
            replaced = sum(job["total"] for job in retries)
            root["own_status"] = root["status"]
            root["retries"] = retries
            root["done"] = sum(job["done"] for job in family)
            root["failed"] = max(sum(job["failed"] for job in family) - replaced, 0)
            if retries:
                statuses = {job["status"] for job in family}
                if "running" in statuses:
                    root["status"] = "running"
                elif "queued" in statuses:
                    root["status"] = "queued"
                elif retries[-1]["status"] == "cancelled":
                    root["status"] = "cancelled"
                elif root["done"] > 0 or root["failed"] == 0:
                    root["status"] = "done"
                else:
                    root["status"] = "failed"
                finished = [job["finished_at"] for job in family]
                root["finished_at"] = (
                    None if root["status"] in ("queued", "running") or None in finished
                    else max(finished)
                )
            groups.append(root)
        return groups

    def family_ids(self, job_id: str) -> Optional[list[dict]]:
        """El trabajo raíz y sus reintentos (resuelve desde cualquiera de ellos)."""
        with self._lock:
            row = self.conn.execute(
                "SELECT COALESCE(retry_of, id) AS root FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            rows = self.conn.execute(
                "SELECT id, status, created_at FROM jobs WHERE id = ? OR retry_of = ?",
                (row["root"], row["root"]),
            ).fetchall()
        return [dict(item) for item in rows]

    def hide_jobs(self, job_ids: Iterable[str]) -> int:
        """Quita trabajos terminados de la lista. No toca pistas, archivos ni elementos."""
        ids = list(job_ids)
        if not ids:
            return 0
        marks = ", ".join("?" for _ in ids)
        with self._lock:
            cursor = self.conn.execute(
                f"UPDATE jobs SET hidden = 1 WHERE id IN ({marks})"
                " AND status NOT IN ('queued', 'running')",
                ids,
            )
            self.conn.commit()
            return cursor.rowcount

    def hideable_roots(self, after: Optional[str], before: Optional[str]) -> list[str]:
        """Raíces visibles cuya familia entera ya terminó, creadas en [after, before)."""
        query = (
            "SELECT j.id FROM jobs j WHERE j.retry_of IS NULL AND j.hidden = 0"
            " AND j.status NOT IN ('queued', 'running')"
            " AND NOT EXISTS (SELECT 1 FROM jobs r WHERE r.retry_of = j.id"
            " AND r.status IN ('queued', 'running'))"
        )
        args: list[str] = []
        if after:
            query += " AND j.created_at >= ?"
            args.append(after)
        if before:
            query += " AND j.created_at < ?"
            args.append(before)
        with self._lock:
            return [row["id"] for row in self.conn.execute(query, args)]

    def active_jobs(self) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                SUMMARY_SQL + " WHERE j.status IN ('queued', 'running')"
                " ORDER BY j.created_at ASC, j.rowid ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def update_job(self, job_id: str, **fields: Any) -> None:
        values = {key: value for key, value in fields.items() if key in JOB_FIELDS}
        if not values:
            return
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock:
            self.conn.execute(
                f"UPDATE jobs SET {assignments} WHERE id = ?",
                (*values.values(), job_id),
            )
            self.conn.commit()

    def _clean_item(self, row: sqlite3.Row) -> dict:
        """Limpia ANSI y traduce causas comunes también en errores ya guardados."""
        item = dict(row)
        error = item.get("error")
        if error is not None:
            error = safety.clean_error_text(error)
        detail = item.get("error_detail")
        if detail is not None:
            detail = safety.clean_error_text(detail)
        kind = item.get("error_kind") if item.get("error_kind") in safety.ERROR_KINDS else "other"
        if error and kind == "other":
            fields = safety.error_fields(error)
            kind = fields["error_kind"]
            error = fields["error"]
            detail = detail or fields["error_detail"]
        item["error"] = error
        item["error_detail"] = detail
        item["error_kind"] = kind
        return item

    def list_items(self, job_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT i.id, i.job_id, i.position, i.label, i.source_url, i.status,"
                " i.progress, i.track_id, i.format, i.output_name, i.error, i.error_kind,"
                " i.error_detail, i.dismissed, i.output_in, t.channel, t.channel_url, t.channel_avatar"
                " FROM job_items i LEFT JOIN tracks t ON t.id = i.track_id"
                " WHERE i.job_id = ? ORDER BY i.position",
                (job_id,),
            ).fetchall()
        return [self._clean_item(row) for row in rows]

    def get_item(self, item_id: int) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute(
                "SELECT id, job_id, position, label, source_url, status, progress,"
                " track_id, format, output_name, error, error_kind, error_detail, dismissed, output_in"
                " FROM job_items WHERE id = ?",
                (item_id,),
            ).fetchone()
        return self._clean_item(row) if row else None

    def update_item(self, item_id: int, **fields: Any) -> None:
        values = {key: value for key, value in fields.items() if key in ITEM_FIELDS}
        if not values:
            return
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock:
            self.conn.execute(
                f"UPDATE job_items SET {assignments} WHERE id = ?",
                (*values.values(), item_id),
            )
            self.conn.commit()

    def cancel_pending_items(self, job_id: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE job_items SET status = 'cancelled'"
                " WHERE job_id = ? AND status IN ('queued', 'running')",
                (job_id,),
            )
            self.conn.commit()

    def dismiss_items(self, job_id: str, item_ids: Iterable[int]) -> int:
        """Marca errores como vistos: dejan de salir en la lista; nada se borra."""
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return 0
        marks = ", ".join("?" for _ in ids)
        with self._lock:
            cursor = self.conn.execute(
                "UPDATE job_items SET dismissed = 1"
                f" WHERE job_id = ? AND status = 'failed' AND id IN ({marks})",
                (job_id, *ids),
            )
            self.conn.commit()
            return cursor.rowcount

    # -- búsquedas guardadas --------------------------------------------------
    def get_search(self, query: str) -> Optional[list]:
        with self._lock:
            row = self.conn.execute("SELECT results FROM searches WHERE query = ?", (query,)).fetchone()
        return json.loads(row["results"]) if row else None

    def save_search(self, query: str, results: list) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO searches (query, results, created_at) VALUES (?, ?, ?)",
                (query, json.dumps(results, ensure_ascii=False), utc_now()),
            )
            self.conn.commit()

    # -- recomendaciones (fase 6) -------------------------------------------
    def recommend_tracks(self, track_ids: Optional[Iterable[str]] = None) -> list[dict]:
        """Pistas con lo necesario para recomendar, de la más nueva a la más vieja."""
        sql = ("SELECT id, extractor, source_id, kind, title, artist, channel, source_meta, created_at"
               " FROM tracks")
        params: list[Any] = []
        if track_ids is not None:
            ids = list(track_ids)
            sql += f" WHERE id IN ({','.join('?' * len(ids))})"
            params = ids
        with self._lock:
            rows = self.conn.execute(sql + " ORDER BY created_at DESC, rowid DESC", params).fetchall()
        return [dict(row) for row in rows]

    def job_track_ids(self, job_id: str) -> list[str]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT DISTINCT track_id FROM job_items WHERE job_id = ? AND track_id IS NOT NULL",
                (job_id,),
            ).fetchall()
        return [row["track_id"] for row in rows]

    def get_recommendation(self, scope: str) -> Optional[tuple[dict, str]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT payload, created_at FROM recommendations WHERE scope = ?", (scope,)
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload"])
        except ValueError:
            return None
        return (payload, row["created_at"]) if isinstance(payload, dict) else None

    def save_recommendation(self, scope: str, payload: dict, created_at: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO recommendations (scope, payload, created_at) VALUES (?, ?, ?)",
                (scope, json.dumps(payload, ensure_ascii=False), created_at),
            )
            self.conn.commit()

    # -- ajustes ------------------------------------------------------------
    def get_settings(self) -> dict:
        with self._lock:
            rows = self.conn.execute("SELECT key, value FROM settings").fetchall()
        stored = {row["key"]: json.loads(row["value"]) for row in rows}
        return {key: stored.get(key, default) for key, default in DEFAULT_SETTINGS.items()}

    def set_settings(self, values: dict) -> None:
        with self._lock:
            self.conn.executemany(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                [(key, json.dumps(value)) for key, value in values.items()],
            )
            self.conn.commit()

    # -- pistas -------------------------------------------------------------
    def create_track(self, track: dict) -> None:
        columns = ", ".join(TRACK_FIELDS)
        marks = ", ".join("?" for _ in TRACK_FIELDS)
        with self._lock:
            self.conn.execute(
                f"INSERT INTO tracks (id, {columns}) VALUES (?, {marks})",
                (track["id"], *[track.get(name) for name in TRACK_FIELDS]),
            )
            self.conn.commit()

    def get_track(self, track_id: str) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return dict(row) if row else None

    def find_track(self, extractor: str, source_id: str, kind: str) -> Optional[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM tracks WHERE extractor = ? AND source_id = ? AND kind = ?",
                (extractor, source_id, kind),
            ).fetchone()
        return row["id"] if row else None

    def list_tracks(self, q: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
        clauses: list[str] = []
        params: list[Any] = []
        if q:
            clauses.append("(title LIKE ? COLLATE NOCASE OR artist LIKE ? COLLATE NOCASE"
                           " OR album LIKE ? COLLATE NOCASE)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, title, artist, album, kind, duration, container, height,"
                " has_cover, created_at, channel, channel_url, channel_avatar,"
                " genres, genre_source, file_name"
                " FROM tracks" + where +
                " ORDER BY created_at DESC, rowid DESC",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def update_track(self, track_id: str, **fields: Any) -> None:
        allowed = {
            "title", "artist", "album", "has_cover",
            "source_meta", "genres", "genre_source", "enriched_at",
        }
        values = {key: value for key, value in fields.items() if key in allowed}
        if not values:
            return
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock:
            self.conn.execute(
                f"UPDATE tracks SET {assignments} WHERE id = ?",
                (*values.values(), track_id),
            )
            self.conn.commit()

    def channel_avatar(self, channel_url: str) -> Optional[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT channel_avatar FROM tracks"
                " WHERE channel_url = ? AND channel_avatar IS NOT NULL LIMIT 1",
                (channel_url,),
            ).fetchone()
        return row["channel_avatar"] if row else None

    def set_channel_avatar(self, channel_url: str, avatar: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE tracks SET channel_avatar = ? WHERE channel_url = ?",
                (avatar, channel_url),
            )
            self.conn.commit()

    def delete_track(self, track_id: str) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            self.conn.commit()

    # -- exportaciones a la carpeta de música (v9) ---------------------------
    def add_music_export(self, track_id: str, rel: str, item_id: Optional[int]) -> None:
        """Anota que ``rel`` viene de la descarga ``track_id``. Un nombre liberado y vuelto a usar
        pertenece solo a su último dueño."""
        with self._lock:
            self.conn.execute("DELETE FROM music_exports WHERE rel = ?", (rel,))
            self.conn.execute(
                "INSERT INTO music_exports (track_id, rel, item_id, created_at) VALUES (?, ?, ?, ?)",
                (track_id, rel, item_id, utc_now()),
            )
            self.conn.commit()

    def move_music_export(self, old_rel: str, new_rel: str) -> None:
        """La app renombró o convirtió el archivo: el rastro (de descarga o de copia) lo sigue."""
        old_rel, new_rel = _posix_rel(old_rel), _posix_rel(new_rel)
        with self._lock:
            if self.conn.execute("SELECT 1 FROM music_exports WHERE rel = ?", (old_rel,)).fetchone():
                self.conn.execute("DELETE FROM music_exports WHERE rel = ?", (new_rel,))
                self.conn.execute("UPDATE music_exports SET rel = ? WHERE rel = ?", (new_rel, old_rel))
            if self.conn.execute("SELECT 1 FROM local_copies WHERE rel = ?", (old_rel,)).fetchone():
                self.conn.execute("DELETE FROM local_copies WHERE rel = ?", (new_rel,))
                self.conn.execute("UPDATE local_copies SET rel = ? WHERE rel = ?", (new_rel, old_rel))
            self.conn.commit()

    def add_local_copy(self, rel: str, item_id: Optional[int]) -> None:
        """Anota que ``rel`` es una copia hecha por MD-Time de un archivo propio."""
        rel = _posix_rel(rel)
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO local_copies (rel, item_id, created_at) VALUES (?, ?, ?)",
                (rel, item_id, utc_now()),
            )
            self.conn.commit()

    def copy_rels(self) -> set[str]:
        """Rutas (relativas a la música) que son copias: exportaciones de descargas o de archivos propios."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT rel FROM music_exports UNION SELECT rel FROM local_copies"
            ).fetchall()
        return {row["rel"] for row in rows}

    def exported_rels(self) -> dict[str, set[str]]:
        """Para cada pista, las rutas (relativas a la música) de sus exportaciones."""
        with self._lock:
            rows = self.conn.execute("SELECT track_id, rel FROM music_exports").fetchall()
        found: dict[str, set[str]] = {}
        for row in rows:
            found.setdefault(row["track_id"], set()).add(row["rel"])
        return found

    def export_rel_for_item(self, item_id: int) -> Optional[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT rel FROM music_exports WHERE item_id = ? ORDER BY id DESC LIMIT 1", (item_id,)
            ).fetchone()
        return row["rel"] if row else None

    # -- géneros y tags -----------------------------------------------------
    def get_track_genres(self, track_id: str) -> list[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT genres FROM tracks WHERE id = ?", (track_id,)
            ).fetchone()
        if row is None or not row["genres"]:
            return []
        try:
            value = json.loads(row["genres"])
        except (TypeError, ValueError):
            return []
        return [str(item) for item in value] if isinstance(value, list) else []

    def set_track_genres(
        self, track_id: str, genres: Optional[Iterable[str]], source: Optional[str]
    ) -> None:
        payload = json.dumps(list(genres), ensure_ascii=False) if genres else None
        with self._lock:
            self.conn.execute(
                "UPDATE tracks SET genres = ?, genre_source = ? WHERE id = ?",
                (payload, source, track_id),
            )
            self.conn.commit()

    def get_track_tags(self, track_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT tag, source, weight, is_genre FROM track_tags WHERE track_id = ?"
                " ORDER BY weight DESC, is_genre DESC, tag ASC, source ASC",
                (track_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def tags_for_tracks(self, track_ids: Iterable[str]) -> dict[str, list[dict]]:
        ids = list(dict.fromkeys(track_ids))
        result: dict[str, list[dict]] = {}
        if not ids:
            return result
        marks = ", ".join("?" for _ in ids)
        with self._lock:
            rows = self.conn.execute(
                "SELECT track_id, tag, source, weight, is_genre FROM track_tags"
                f" WHERE track_id IN ({marks}) ORDER BY weight DESC, is_genre DESC, tag ASC",
                ids,
            ).fetchall()
        for row in rows:
            item = dict(row)
            result.setdefault(item.pop("track_id"), []).append(item)
        return result

    def set_track_tags(self, track_id: str, rows: Iterable[dict]) -> None:
        """Reemplaza los tags de una pista. Cada fila: tag, source, weight, is_genre."""
        values = self._tag_values(track_id, rows)
        with self._lock:
            conn = self.conn
            conn.execute("DELETE FROM track_tags WHERE track_id = ?", (track_id,))
            conn.executemany(
                "INSERT OR REPLACE INTO track_tags"
                " (track_id, tag, source, weight, is_genre) VALUES (?, ?, ?, ?, ?)",
                values,
            )
            conn.commit()

    @staticmethod
    def _tag_values(track_id: str, rows: Iterable[dict]) -> list[tuple]:
        # lastfm_*: solo filas heredadas de una v8 anterior; el CHECK no cambia.
        return [
            (
                track_id, str(row["tag"]), str(row["source"]),
                min(max(float(row["weight"]), 0.0), 1.0), int(bool(row["is_genre"])),
            )
            for row in rows
            if row["source"] in ("youtube", "lastfm_track", "lastfm_artist", "user")
        ]

    def set_track_genres_and_tags(
        self,
        track_id: str,
        genres: Optional[Iterable[str]],
        source: Optional[str],
        rows: Iterable[dict],
        *,
        only_if_not_user: bool = False,
    ) -> bool:
        """Géneros, fuente y tags de una pista en una sola transacción.

        Devuelve True si escribió. No escribe si nada cambió. Con
        ``only_if_not_user`` tampoco escribe si la pista ya no existe o su
        ``genre_source`` es ``"user"`` (pudo cambiar tras leerla).
        """
        payload = json.dumps(list(genres), ensure_ascii=False) if genres else None
        values = self._tag_values(track_id, rows)
        with self._lock:
            conn = self.conn
            row = conn.execute(
                "SELECT genres, genre_source FROM tracks WHERE id = ?", (track_id,)
            ).fetchone()
            if row is None or (only_if_not_user and row["genre_source"] == "user"):
                return False
            current = sorted(
                (r["tag"], r["source"], r["weight"], r["is_genre"])
                for r in conn.execute(
                    "SELECT tag, source, weight, is_genre FROM track_tags"
                    " WHERE track_id = ?",
                    (track_id,),
                )
            )
            if (
                row["genres"] == payload
                and row["genre_source"] == source
                and current == sorted(value[1:] for value in values)
            ):
                return False
            try:
                conn.execute(
                    "UPDATE tracks SET genres = ?, genre_source = ? WHERE id = ?",
                    (payload, source, track_id),
                )
                conn.execute("DELETE FROM track_tags WHERE track_id = ?", (track_id,))
                conn.executemany(
                    "INSERT OR REPLACE INTO track_tags"
                    " (track_id, tag, source, weight, is_genre) VALUES (?, ?, ?, ?, ?)",
                    values,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return True

    def tracks_for_genres(self, force: bool = False) -> list[dict]:
        """Pistas que puede tocar el relleno: nunca ``genre_source = 'user'``.

        Sin ``force``, solo las que no tienen géneros guardados.
        """
        sql = "SELECT * FROM tracks WHERE COALESCE(genre_source, '') != 'user'"
        if not force:
            sql += " AND (genres IS NULL OR genres IN ('', '[]'))"
        with self._lock:
            rows = self.conn.execute(sql + " ORDER BY created_at, rowid").fetchall()
        return [dict(row) for row in rows]

    def recent_applied_rels(self, limit: int = 400) -> list[str]:
        """Rutas relativas de nombres ya aplicados (renombrados ``hecho`` y exportaciones), las más
        recientes primero. Solo lectura: lo usa la muestra de estilo de las sugerencias con IA."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT rel FROM (SELECT new_rel AS rel, created_at, id FROM renames WHERE status = 'hecho'"
                " UNION ALL SELECT rel, created_at, id FROM music_exports)"
                " ORDER BY created_at DESC, id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [row["rel"] for row in rows]

    # -- renombrados ----------------------------------------------------------
    def add_rename(self, **row: Any) -> int:
        """Se confirma en disco antes de que el archivo cambie de nombre."""
        with self._lock:
            cursor = self.conn.execute(
                f"INSERT INTO renames ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                tuple(row.values()),
            )
            self.conn.commit()
            return cursor.lastrowid

    def set_rename_status(self, rename_id: int, status: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE renames SET status = ? WHERE id = ?", (status, rename_id))
            self.conn.commit()

    def last_rename_batch(self) -> list[dict]:
        """Lo que queda por deshacer del último lote, del último al primero."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM renames WHERE status IN ('pendiente', 'hecho') AND batch ="
                " (SELECT batch FROM renames WHERE status IN ('pendiente', 'hecho')"
                "  ORDER BY id DESC LIMIT 1) ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]
