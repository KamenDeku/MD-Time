"""Cookies de YouTube (cuenta secundaria) para analizar y descargar.

Hay dos orígenes, por orden de prioridad: el archivo que el usuario sube desde Ajustes (la app guarda
su propia copia filtrada, solo YouTube, en la carpeta privada) y el que él mismo apunta con
``MUSICA_COOKIES`` (la app nunca lo modifica ni lo borra). yt-dlp nunca recibe una ruta de esos
archivos sino una copia temporal 0600 que se borra al terminar (el guardado que hace yt-dlp al salir
cae sobre la copia). Ni el contenido, ni la ruta, ni el nombre del archivo salen en respuestas,
eventos o logs: todo texto que pueda citarlos pasa por :func:`redact`. No existe ninguna función que
devuelva el contenido.
"""

from __future__ import annotations

import http.cookiejar
import logging
import os
import re
import stat as stat_mod
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import quote

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

try:
    import msvcrt
except ImportError:  # pragma: no cover - Linux
    msvcrt = None

def _lock(fd: int, blocking: bool) -> bool:
    """Bloqueo exclusivo del descriptor (flock en Linux, msvcrt.locking en Windows)."""
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except OSError:
            return False
        return True
    if msvcrt is not None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    return True  # sin mecanismo: no hay nada que esperar (la limpieza no borra)


def _unlock(fd: int) -> None:
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        elif msvcrt is not None:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


MAX_BYTES = 1024 * 1024
APP_FILE = "youtube-cookies.txt"  # dentro de la carpeta privada
TMP_PREFIX = "guardando-"  # temporales propios de la carpeta privada
STORE_LOCK = ".guardar.lock"
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
HEADERS = ("# Netscape HTTP Cookie File", "# HTTP Cookie File")
SESSION_NAMES = {"SAPISID", "__Secure-3PAPISID", "LOGIN_INFO"}
COPY_PREFIX = "cookies-"
MODES = ("fallback", "always")

MESSAGES = {
    "unset": "Sin cookies configuradas.",
    "active": "Cookies de YouTube activas.",
    "invalid": "El archivo de cookies no se puede usar. Revisa el formato en Ajustes.",
    "expired": "Las cookies de YouTube caducaron. Exporta un cookies.txt nuevo.",
    "rejected": "Las cookies de YouTube fueron rechazadas. Exporta un cookies.txt nuevo.",
}
LOGIN_MISSING = "Este video pide iniciar sesión. Agrega tus cookies en Ajustes."
LOGIN_STALE = "Las cookies de YouTube caducaron o fueron rechazadas. Exporta un cookies.txt nuevo."

_REJECTED_RE = re.compile(
    r"cookies? (?:are|is) no longer valid|cookies? .{0,40}rotated|rotated .{0,40}cookies?",
    re.IGNORECASE,
)
_COPY_RE = re.compile(rf"\S*{COPY_PREFIX}[0-9a-f]{{32}}\.txt")
# Rutas y nombres que ya no deben aparecer en ningún texto (originales de este proceso).
_secrets: set[str] = set()
# Valores de las cookies, por archivo: solo en memoria; se reemplazan cuando el archivo cambia.
_values: dict[str, frozenset[str]] = {}
# Valores de archivos que la app reemplazó o quitó: se tapan hasta cerrar la app, porque una descarga
# en curso aún puede citarlos. No cambia lo que ya hacen los archivos externos.
_retired: set[str] = set()
MIN_VALUE = 8
SENSITIVE_MARKS = ("SID", "LOGIN_INFO", "YNID")  # SID cubre PSID, APISID, SAPISID, SIDCC, SIDTS
_secrets_lock = threading.Lock()
logger = logging.getLogger("musica.cookies")
_FRESH = object()
_IS_WINDOWS = os.name == "nt"
ORPHAN_MAX_AGE = 3600.0


def redact(text: object) -> str:
    """Quita la ruta y el nombre del archivo de cookies (y de sus copias) de un texto."""
    result = str(text if text is not None else "")
    with _secrets_lock:
        secrets = sorted(_secrets.union(_retired, *_values.values()), key=len, reverse=True)
    for secret in secrets:
        if secret in result:
            result = result.replace(secret, "<cookies>")
    return _COPY_RE.sub("<cookies>", result)


def _is_sensitive(name: str) -> bool:
    """Cookies de sesión/autenticación: su valor se redacta sea cual sea su longitud."""
    upper = name.upper()
    return any(mark in upper for mark in SENSITIVE_MARKS)


def _values_of(text: Optional[str]) -> set[str]:
    """Valores a tapar de un texto de cookies.

    Valores de cookies de sesión: siempre. Los demás: solo si miden >= MIN_VALUE
    (``1`` o ``TRUE`` no son secretos y taparlos rompería los mensajes)."""
    found: set[str] = set()
    for line in (text or "").splitlines():
        line = line.removeprefix("#HttpOnly_")
        if line.startswith("#"):
            continue
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) >= 7 and parts[6] and (
            _is_sensitive(parts[5]) or len(parts[6]) >= MIN_VALUE
        ):
            value = parts[6]
            found.add(value)
            found.add(quote(value, safe=""))
    return found


def _forget_values(key: str, text: Optional[str]) -> None:
    """Guarda en memoria los valores del archivo leído (sin texto, borra los anteriores)."""
    found = _values_of(text)
    with _secrets_lock:
        if found:
            _values[key] = frozenset(found)
        else:
            _values.pop(key, None)


def _remember(path: Path, with_name: bool = True) -> None:
    values = {str(path), path.name} if with_name else {str(path)}
    try:
        values.add(str(path.expanduser().resolve()))
    except (OSError, RuntimeError):
        pass
    with _secrets_lock:
        # Nombres demasiado cortos reemplazarían texto inocente.
        _secrets.update(value for value in values if len(value) >= 4)


def _read_nofollow(path: Path) -> Optional[bytes]:
    """Lee hasta MAX_BYTES + 1 sin seguir enlaces; ``None`` si no es un archivo normal."""
    fd = os.open(path, os.O_RDONLY | NOFOLLOW | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as handle:
        if not stat_mod.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return None
        return handle.read(MAX_BYTES + 1)


def _read_signed(source: str, path: Path) -> tuple[bytes, tuple]:
    """Una sola lectura: los bytes y la firma (origen, ruta, fecha, tamaño) de ESOS bytes.

    El archivo de la app no sigue enlaces. Lanza :class:`CookiesUnavailable` si no se puede leer."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | (NOFOLLOW if source == "app" else 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat_mod.S_ISREG(info.st_mode):
                raise CookiesUnavailable()
            data = handle.read(MAX_BYTES + 1)
    except OSError:
        raise CookiesUnavailable() from None
    if not data or len(data) > MAX_BYTES:
        raise CookiesUnavailable()
    return data, (source, str(path), info.st_mtime_ns, info.st_size)


def _load_jar(jar: http.cookiejar.MozillaCookieJar, data: bytes) -> None:
    """Carga un cookies.txt desde memoria con el analizador estándar (sin tocar el disco)."""
    import io

    text = data.decode("utf-8", errors="replace").lstrip("\ufeff")
    jar._really_load(io.StringIO(text), "<cookies>", True, True)  # type: ignore[attr-defined]


def _fsync_dir(directory: Path) -> None:
    if _IS_WINDOWS:
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class _Quiet:
    """Logger de yt-dlp: solo busca el aviso de cookies rechazadas y calla todo lo demás."""

    def __init__(self, owner: "Cookies", signature: object = None) -> None:
        self._owner = owner
        self._signature = signature

    def debug(self, message: object) -> None:
        pass

    info = debug

    def warning(self, message: object) -> None:
        if _REJECTED_RE.search(str(message)):
            self._owner.mark_rejected(self._signature)

    def error(self, message: object) -> None:
        self.warning(message)


class CookieError(Exception):
    """Archivo subido rechazado. ``code`` y ``message`` son fijos: nunca citan el contenido."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class CookiesUnavailable(RuntimeError):
    """Las cookies desaparecieron justo al empezar una descarga (mensaje limpio, sin rutas)."""

    def __init__(self) -> None:
        super().__init__("Las cookies ya no están disponibles. Agrega tus cookies en Ajustes.")


class NotSaved(Exception):
    """No se pudo escribir o borrar en la carpeta privada."""


UPLOAD_ERRORS = {
    "cookies_invalid": "El archivo no es un cookies.txt válido (formato Netscape).",
    "cookies_no_session": "El archivo no tiene una sesión de YouTube. Inicia sesión y vuelve a exportarlo.",
    "cookies_expired": "Las cookies de sesión de ese archivo ya vencieron. Exporta un archivo nuevo.",
    "invalid_request": "El archivo supera 1 MB.",
}


@dataclass(frozen=True)
class Parsed:
    data: bytes  # archivo nuevo, ya filtrado: solo YouTube
    ignored: int  # cookies de otros sitios descartadas en memoria


def _is_youtube(domain: str) -> bool:
    host = domain.lstrip(".").lower()
    return host == "youtube.com" or host.endswith(".youtube.com")


def _has_control(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


_EXPIRY_RE = re.compile(r"\d{1,12}")


def parse_upload(raw: bytes) -> Parsed:
    """Valida un cookies.txt subido y devuelve uno nuevo con solo las cookies de YouTube.

    El resto de sitios se descarta aquí, en memoria. Cualquier línea mal formada rechaza el archivo."""
    if not raw or len(raw) > MAX_BYTES:
        code = "invalid_request" if raw else "cookies_invalid"
        raise CookieError(code, UPLOAD_ERRORS[code])
    invalid = CookieError("cookies_invalid", UPLOAD_ERRORS["cookies_invalid"])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise invalid from None
    if "\0" in text:
        raise invalid
    lines = [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]
    content = [(n, line) for n, line in enumerate(lines) if line.strip()]
    if not content or content[0][1].rstrip() not in HEADERS:
        raise invalid
    kept: list[str] = []
    ignored = 0
    now = time.time()
    names: dict[str, bool] = {}  # nombre de sesión -> vigente
    for _, line in content[1:]:
        if line.startswith("#") and not line.startswith("#HttpOnly_"):
            if _has_control(line):
                raise invalid
            continue  # comentario
        body = line.removeprefix("#HttpOnly_")
        parts = body.split("\t")
        if len(parts) != 7 or _has_control("".join(parts)):
            raise invalid
        domain, subdomains, path, secure, expiry, name, _value = parts
        if (
            not domain or not name or subdomains not in ("TRUE", "FALSE") or secure not in ("TRUE", "FALSE")
            or not path.startswith("/") or not _EXPIRY_RE.fullmatch(expiry)
        ):
            raise invalid
        if not _is_youtube(domain):
            ignored += 1
            continue
        kept.append(line)
        if name in SESSION_NAMES:
            when = int(expiry)
            names[name] = names.get(name, False) or when == 0 or when > now
    if not names:
        raise CookieError("cookies_no_session", UPLOAD_ERRORS["cookies_no_session"])
    if not any(names.values()):
        raise CookieError("cookies_expired", UPLOAD_ERRORS["cookies_expired"])
    data = ("# Netscape HTTP Cookie File\n" + "\n".join(kept) + "\n").encode("utf-8")
    return Parsed(data, ignored)


class Cookies:
    """Estado de las cookies: validación, copia temporal y rechazo en uso real.

    ``store_dir`` es la carpeta privada donde la app guarda lo que sube el usuario; sin ella, la
    función de guardar está desactivada y solo vale ``MUSICA_COOKIES``."""

    def __init__(
        self,
        path: Optional[str | os.PathLike] = None,
        mode: Optional[str] = None,
        tmp_dir: Optional[Path] = None,
        store_dir: Optional[str | os.PathLike] = None,
    ) -> None:
        self._env_path = Path(path).expanduser() if path else None
        self._store_dir = Path(store_dir).expanduser() if store_dir else None
        self._app_path = self._store_dir / APP_FILE if self._store_dir else None
        self.mode = mode if mode in MODES else "fallback"
        self.tmp_dir = Path(tmp_dir) if tmp_dir else None
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._used = threading.local()
        self._signature: object = _FRESH
        self._source = "none"
        self._status = "unset"
        self._expires: Optional[str] = None
        self._rejected_signature: Optional[tuple] = None
        for known in (self._env_path, self._app_path):
            if known is not None:
                _remember(known)
        if self._store_dir is not None:
            _remember(self._store_dir, with_name=False)  # "privado" es una palabra normal
        self._refresh()

    @property
    def _path(self) -> Optional[Path]:
        """Ruta de ``MUSICA_COOKIES`` (solo para las pruebas)."""
        return self._env_path

    @classmethod
    def from_env(cls, tmp_dir: Optional[Path] = None) -> "Cookies":
        from .config import private_dir

        return cls(
            os.environ.get("MUSICA_COOKIES") or None,
            os.environ.get("MUSICA_COOKIES_MODE"),
            tmp_dir,
            store_dir=private_dir(),
        )

    # -- origen y estado ------------------------------------------------------
    def _select(self) -> tuple[str, Optional[Path]]:
        """Origen vigente: el archivo de la app si existe (``lstat``, sin seguir enlaces); si no, ``MUSICA_COOKIES``."""
        if self._app_path is not None:
            try:
                os.lstat(self._app_path)
                return "app", self._app_path
            except OSError:
                pass
        if self._env_path is not None:
            return "env", self._env_path
        return "none", None

    def _stat(self) -> tuple:
        source, path = self._select()
        if path is None:
            return ("none",)
        try:
            stat = os.lstat(path) if source == "app" else path.stat()
        except OSError:
            return (source, str(path), "missing")
        return (source, str(path), stat.st_mtime_ns, stat.st_size)

    def _refresh(self) -> None:
        with self._lock:
            signature = self._stat()
            if signature == self._signature:
                return
            self._signature = signature
            self._source = signature[0]
            self._status, self._expires = self._validate(self._source, self._select()[1])
            if self._status == "active" and self._rejected_signature == signature:
                self._status = "rejected"

    def _validate(self, source: str, path: Optional[Path]) -> tuple[str, Optional[str]]:
        if path is None:
            return "unset", None
        # La caché solo queda vacía si el archivo no existe, está vacío, supera el tamaño máximo
        # o no se puede leer; si se leyó, sus valores se conservan para redactarlos aunque el
        # estado sea invalid (mal formado o sin cookie de sesión).
        _forget_values(str(path), None)
        try:
            if source == "app":
                if not stat_mod.S_ISREG(os.lstat(path).st_mode):
                    return "invalid", None  # enlace u otra cosa: nunca se sigue
                data = _read_nofollow(path)
                if data is None:
                    return "invalid", None
            else:
                if not path.is_file():
                    return "invalid", None
                stat = path.stat()
                if stat.st_size > MAX_BYTES or stat.st_size == 0:
                    return "invalid", None
                if not _IS_WINDOWS and stat.st_mode & 0o077:
                    logger.warning("El archivo de cookies es legible por otros usuarios; usa chmod 600.")
                data = path.read_bytes()
            if len(data) > MAX_BYTES or not data:
                return "invalid", None
            _forget_values(str(path), data.decode("utf-8", errors="replace"))
            jar = http.cookiejar.MozillaCookieJar()
            _load_jar(jar, data)
        except (OSError, http.cookiejar.LoadError, ValueError):
            return "invalid", None
        now = time.time()
        session = [
            cookie for cookie in jar
            if cookie.name in SESSION_NAMES and _is_youtube(cookie.domain)
        ]
        if not session:
            return "invalid", None
        alive = [c for c in session if not c.expires or c.expires > now]
        if not alive:
            return "expired", None
        dates = [c.expires for c in alive if c.expires]
        try:
            expires = (
                datetime.fromtimestamp(min(dates), timezone.utc).strftime("%Y-%m-%d") if dates else None
            )
        except (OverflowError, OSError, ValueError):
            expires = None
        return "active", expires

    @property
    def status(self) -> str:
        self._refresh()
        return self._status

    @property
    def usable(self) -> bool:
        return self.status == "active"

    @property
    def source(self) -> str:
        self._refresh()
        return self._source

    @property
    def can_save(self) -> bool:
        """Se puede guardar si la carpeta privada existe (o se puede crear) y no es un enlace."""
        directory = self._store_dir
        if directory is None:
            return False
        try:
            probe = directory
            while True:
                try:
                    # La carpeta privada no puede ser un enlace; las de arriba sí (p. ej. ~/.config).
                    info = os.lstat(probe) if probe == directory else os.stat(probe)
                except FileNotFoundError:
                    if probe.parent == probe:
                        return False
                    probe = probe.parent
                    continue
                if stat_mod.S_ISLNK(info.st_mode) or not stat_mod.S_ISDIR(info.st_mode):
                    return False
                return os.access(probe, os.W_OK | os.X_OK)
        except OSError:
            return False

    def mark_rejected(self, signature: object = None) -> None:
        """YouTube rechazó las cookies en una petición real; se limpia si el archivo cambia.

        Con ``signature`` (la de la copia que usó la descarga) no hace nada si ya cambiaron: un aviso
        tardío de las cookies viejas no marca como rechazadas las nuevas."""
        with self._lock:
            if signature is not None and signature != self._signature:
                return
            if self._status == "active":
                self._status = "rejected"
                self._rejected_signature = self._signature

    def state(self) -> dict:
        status = self.status
        return {
            "status": status,
            "message": MESSAGES[status],
            "expires": self._expires if status in ("active", "rejected") else None,
            "mode": self.mode,
            "source": self._source,
            "can_save": self.can_save,
        }

    def login_message(self) -> str:
        """Mensaje de ``login_required`` según el estado."""
        return LOGIN_MISSING if self.status in ("unset", "invalid") else LOGIN_STALE

    def logger(self) -> _Quiet:
        """Logger de yt-dlp atado a la copia que se está usando (o a la vigente si no hay)."""
        signature = getattr(self._used, "signature", None)
        if signature is None:
            self._refresh()
            signature = self._signature
        return _Quiet(self, signature)

    # -- guardar y quitar -----------------------------------------------------
    @contextmanager
    def _store_locked(self) -> Iterator[Path]:
        """Un bloqueo por operación: entre hilos y entre procesos."""
        if self._store_dir is None or self._app_path is None:
            raise NotSaved()
        with self._save_lock:
            try:
                self._ensure_store()
                fd = os.open(self._store_dir / STORE_LOCK, os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600)
            except OSError:
                raise NotSaved() from None
            try:
                _lock(fd, blocking=True)
                yield self._store_dir
            finally:
                _unlock(fd)
                os.close(fd)

    def _ensure_store(self) -> None:
        directory = self._store_dir
        assert directory is not None
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = os.lstat(directory)
        if stat_mod.S_ISLNK(info.st_mode) or not stat_mod.S_ISDIR(info.st_mode):
            raise OSError("la carpeta privada no es una carpeta")
        if not _IS_WINDOWS and info.st_mode & 0o077 and info.st_uid == os.getuid():
            os.chmod(directory, 0o700)

    def _retire_current(self) -> None:
        """Antes de reemplazar o quitar: sus valores se siguen tapando hasta cerrar la app."""
        assert self._app_path is not None
        try:
            data = _read_nofollow(self._app_path)
        except OSError:
            data = None
        if data:
            with _secrets_lock:
                _retired.update(_values_of(data.decode("utf-8", errors="replace")))

    def save(self, raw: bytes) -> int:
        """Guarda un archivo subido (ya filtrado) y devuelve cuántas cookies de otros sitios se descartaron.

        Si algo falla se conserva el archivo anterior. Lanza :class:`CookieError` o :class:`NotSaved`."""
        parsed = parse_upload(raw)
        with self._store_locked() as directory:
            assert self._app_path is not None
            try:
                info = os.lstat(self._app_path)
                if stat_mod.S_ISLNK(info.st_mode):
                    raise NotSaved()  # nunca se escribe sobre un enlace
            except FileNotFoundError:
                pass
            except OSError:
                raise NotSaved() from None
            temp = directory / f"{TMP_PREFIX}{uuid.uuid4().hex}.tmp"
            try:
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as target:
                    target.write(parsed.data)
                    target.flush()
                    os.fsync(target.fileno())
                # Se valida lo que quedó en disco, no lo que se pensaba escribir.
                if self._validate_file(temp) != "active":
                    raise NotSaved()
                self._retire_current()
                self._replace(temp, self._app_path)
                _fsync_dir(directory)
            except NotSaved:
                raise
            except OSError:
                raise NotSaved() from None
            finally:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
        self._refresh()
        return parsed.ignored

    def _validate_file(self, path: Path) -> str:
        data = _read_nofollow(path)
        if not data or len(data) > MAX_BYTES:
            return "invalid"
        jar = http.cookiejar.MozillaCookieJar()
        try:
            _load_jar(jar, data)
        except (http.cookiejar.LoadError, ValueError, OSError):
            return "invalid"
        now = time.time()
        alive = [
            c for c in jar
            if c.name in SESSION_NAMES and _is_youtube(c.domain) and (not c.expires or c.expires > now)
        ]
        return "active" if alive else "invalid"

    @staticmethod
    def _replace(temp: Path, target: Path) -> None:
        # En Windows el reemplazo falla un instante si algo tiene el archivo abierto.
        for attempt in range(6):
            try:
                os.replace(temp, target)
                return
            except PermissionError:
                if not _IS_WINDOWS or attempt == 5:
                    raise
                time.sleep(0.1 * (attempt + 1))

    def remove(self) -> None:
        """Quita el archivo guardado por la app (nunca el de ``MUSICA_COOKIES``). Sin archivo, no hace nada."""
        if self._app_path is not None and os.path.lexists(self._app_path):
            with self._store_locked():
                self._retire_current()
                try:
                    self._app_path.unlink(missing_ok=True)
                    _fsync_dir(self._app_path.parent)
                except OSError:
                    raise NotSaved() from None
        self._refresh()

    # -- copia temporal -----------------------------------------------------
    @contextmanager
    def temp_copy(self) -> Iterator[Path]:
        """Copia 0600 del archivo, borrada al salir; yt-dlp solo ve la copia.

        Fija la ruta y lee una sola vez. Si el archivo desapareció, lanza :class:`CookiesUnavailable`."""
        if not self.usable:
            raise RuntimeError("Las cookies no están disponibles.")
        source, path = self._select()
        if path is None:
            raise CookiesUnavailable()
        # La firma sale de lo que se leyó: un aviso de rechazo tardío no afecta a un archivo nuevo.
        data, signature = _read_signed(source, path)
        directory = self.tmp_dir or Path(tempfile.gettempdir())
        directory.mkdir(parents=True, exist_ok=True)
        copy = directory / f"{COPY_PREFIX}{uuid.uuid4().hex}.txt"
        lock_path = copy.with_name(copy.name + ".lock")
        lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            _lock(lock_fd, blocking=True)
            fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as target:
                    target.write(data)
            except BaseException:
                copy.unlink(missing_ok=True)
                raise
            self._used.signature = signature
            yield copy
        finally:
            self._used.signature = None
            # Orden (Windows no borra archivos abiertos): copia, desbloqueo, cierre, bloqueo.
            copy.unlink(missing_ok=True)
            _unlock(lock_fd)
            os.close(lock_fd)
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass

    def cleanup_orphans(self) -> None:
        """Al arrancar: copias que dejó una caída (y temporales propios de la carpeta privada).

        Solo se borra lo que se logra bloquear: si no se puede comprobar que el dueño
        murió (otro proceso lo tiene bloqueado, o no hay mecanismo de bloqueo), se deja.
        """
        self._clean_store_temps()
        directories = []
        if self.tmp_dir is not None:
            directories.append((self.tmp_dir, False))
        directories.append((Path(tempfile.gettempdir()), True))
        for directory, old_only in directories:
            if not directory.is_dir():
                continue
            for stale in directory.glob(f"{COPY_PREFIX}*.txt"):
                self._remove_orphan(stale, old_only)
            # Bloqueos sueltos (caída entre crear el bloqueo y la copia).
            for lock_path in directory.glob(f"{COPY_PREFIX}*.txt.lock"):
                if not lock_path.with_suffix("").exists():
                    # Sin copia puede ser una instancia a medio crearla: solo si es vieja.
                    self._remove_orphan(lock_path.with_suffix(""), True)

    def _clean_store_temps(self) -> None:
        """Temporales a medias de un guardado que cayó: solo los del prefijo propio, bajo el bloqueo."""
        directory = self._store_dir
        try:
            if directory is None or directory.is_symlink() or not directory.is_dir():
                return
            if not any(directory.glob(f"{TMP_PREFIX}*.tmp")):
                return
            with self._store_locked():
                for temp in directory.glob(f"{TMP_PREFIX}*.tmp"):
                    if temp.is_file() and not temp.is_symlink():
                        temp.unlink(missing_ok=True)
        except (NotSaved, OSError):
            pass

    @staticmethod
    def _remove_orphan(stale: Path, old_only: bool) -> None:
        if fcntl is None and msvcrt is None:
            return
        lock_path = stale.with_name(stale.name + ".lock")
        try:
            lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return
        locked = False
        try:
            locked = _lock(lock_fd, blocking=False)
            if not locked:
                return
            if old_only:
                try:
                    age_of = stale if stale.exists() else lock_path
                    if time.time() - age_of.stat().st_mtime < ORPHAN_MAX_AGE:
                        return
                except OSError:
                    return
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                return
        finally:
            if locked:
                _unlock(lock_fd)
            os.close(lock_fd)
            if locked and not stale.exists():
                try:
                    lock_path.unlink(missing_ok=True)
                except OSError:
                    pass
