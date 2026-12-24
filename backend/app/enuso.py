"""Biblioteca en uso: un latido en la carpeta de datos para que no la abran dos MD-Time a la vez.

Los bloqueos del sistema no valen entre Windows y Docker (ni en carpetas montadas), así que se decide por el
contenido de ``.md-time-en-uso.json``: ``{id, tipo, latido}``, con ``latido`` creciente cada 10 s. No se
compara ninguna hora (los relojes pueden no coincidir): al arrancar, si hay una marca ajena, se observa
hasta 25 s; si cambia, ese MD-Time está vivo; si no, se cerró de golpe y se toma la biblioteca.

Si el equipo se suspende, los relojes dan un salto: quien observa vuelve a empezar la espera (solo cuenta el
tiempo despierto) y el dueño comprueba su marca antes de seguir tocando la biblioteca.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from .carpetas import MARCA as NOMBRE

INTERVALO = 10.0
ESPERA = 25.0
TRAMO = 1.0  # cada cuánto mira el dueño si el equipo estuvo dormido
SALTO_MINIMO = 2.0  # entre dos muestras al observar; menos es un disco lento
EXIT_EN_USO = 4
_DONDE = {
    "docker": " (en Docker)",
    "escritorio": " (en la app de Windows)",
    "local": " (arrancado desde la carpeta del código)",
}
_ILEGIBLE = object()  # existe pero ahora no se puede leer: esa muestra no dice nada
_REINTENTOS = 5  # Windows niega renombrar o reemplazar mientras otro lee el archivo

# El registro de uvicorn ya tiene manejador; antes de que arranque, Python usa el de reserva (stderr).
logger = logging.getLogger("uvicorn.error")


class EnUso(Exception):
    """Otro MD-Time está usando esta biblioteca."""

    def __init__(self, tipo: Optional[str] = None) -> None:
        self.tipo = tipo
        super().__init__(
            f"MD-Time ya está abierto con esta biblioteca{_DONDE.get(tipo or '', '')}. "
            "Ciérralo allí y vuelve a intentarlo."
        )


def tipo_actual() -> str:
    if os.environ.get("MUSICA_ESCRITORIO") == "1":
        return "escritorio"
    if os.environ.get("MUSICA_DIR_ANFITRION") or os.path.exists("/.dockerenv"):
        return "docker"
    return "local"


def _campos(contenido: object) -> dict:
    if not isinstance(contenido, bytes):
        return {}
    try:
        datos = json.loads(contenido.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _tipo(*contenidos: object) -> Optional[str]:
    for contenido in contenidos:
        tipo = _campos(contenido).get("tipo")
        if isinstance(tipo, str):
            return tipo
    return None


class Latido:
    """Toma la biblioteca (``acquire``), la renueva en un hilo y la suelta (``release``)."""

    def __init__(
        self,
        data_dir: Path,
        tipo: Optional[str] = None,
        *,
        intervalo: float = INTERVALO,
        espera: float = ESPERA,
        pausa: float = 0.5,
        on_lost: Optional[Callable[[], None]] = None,
        reloj: Optional[Callable[[], float]] = None,
        pared: Optional[Callable[[], float]] = None,
        dormir: Optional[Callable[[float], None]] = None,
    ) -> None:
        self.path = Path(data_dir) / NOMBRE
        self.tipo = tipo or tipo_actual()
        self.id = uuid.uuid4().hex
        self.on_lost = on_lost
        self.lost = False
        self._intervalo = intervalo
        self._espera = espera
        self._pausa = pausa
        self._latido = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._avisado = False
        self._reloj = reloj or (lambda: time.monotonic())
        self._pared = pared or (lambda: time.time())
        self._dormir = dormir or (lambda segundos: time.sleep(segundos))
        self._visto = (0.0, 0.0)  # (monotónico, pared) de la última vez que la marca era la propia
        self._candado = threading.Lock()

    # -- tomar --------------------------------------------------------------
    def acquire(self) -> None:
        """``EnUso`` si otro está vivo; ``OSError`` si no se puede escribir en la carpeta."""
        while True:
            visto = self._leer()
            if visto is None:
                if self._crear():
                    break
                continue  # otro la creó en este instante: se observa
            if self._observar(visto) and self._relevar(visto):
                break
        self._anotar()
        self._thread = threading.Thread(target=self._latir, name="musica-en-uso", daemon=True)
        self._thread.start()

    def _observar(self, visto: object) -> bool:
        """``True`` si la marca no cambió en ``espera`` segundos; ``False`` si desapareció."""
        logger.warning(
            "Hay una marca de otro MD-Time en la carpeta de datos; espero hasta %g s para saber si sigue abierto.",
            self._espera,
        )
        falta = self._espera
        antes = self._reloj(), self._pared()
        salto = max(4 * self._pausa, SALTO_MINIMO)
        while True:
            self._dormir(max(0.0, min(self._pausa, falta)))
            ahora = self._leer()
            if ahora is None:
                return False
            if ahora is not _ILEGIBLE:
                if visto is _ILEGIBLE:
                    visto = ahora
                elif ahora != visto:
                    raise EnUso(_tipo(ahora, visto))
            despues = self._reloj(), self._pared()
            pasado = despues[0] - antes[0]
            if max(pasado, despues[1] - antes[1]) > salto:
                falta = self._espera  # el equipo durmió: el otro no tuvo tiempo de latir
            else:
                falta -= min(pasado, 2 * self._pausa)
            antes = despues
            if falta <= 0:
                return True

    def _relevar(self, visto: object) -> bool:
        """Quita la marca muerta y pone la propia. Apartarla con ``rename`` deja ganar a uno solo."""
        aparte = self.path.with_name(f"{NOMBRE}.{self.id}.vieja")
        try:
            self._reintentar(lambda: os.rename(self.path, aparte))
        except FileNotFoundError:
            return False
        movido = self._leer(aparte)
        if isinstance(visto, bytes) and movido != visto:  # otro la cambió justo ahora: se le devuelve
            try:
                if not self.path.exists():
                    os.rename(aparte, self.path)
                else:
                    os.unlink(aparte)
            except OSError:
                pass
            raise EnUso(_tipo(movido, visto))
        try:
            os.unlink(aparte)
        except OSError:
            pass
        if not self._crear():
            return False
        logger.warning("Esa marca era de un MD-Time que se cerró de golpe: se toma la biblioteca.")
        return True

    # -- latir y soltar -----------------------------------------------------
    def _latir(self) -> None:
        while not self._stop.wait(min(TRAMO, self._intervalo)):
            if self.lost:
                return
            if self._reloj() - self._visto[0] < self._intervalo and not self.hubo_salto():
                continue
            try:
                self.renovar()
            except OSError as exc:
                if not self._avisado:
                    logger.warning("No pude renovar la marca de biblioteca en uso (%s).", exc.strerror or exc)
                    self._avisado = True

    def _anotar(self) -> None:
        self._visto = self._reloj(), self._pared()

    def hubo_salto(self) -> bool:
        """El equipo pudo estar dormido desde la última comprobación. Solo mira los relojes."""
        monotonico, pared = self._visto
        return max(self._reloj() - monotonico, self._pared() - pared) > 2 * self._intervalo

    def vigente(self) -> bool:
        """``True`` si consta que la biblioteca sigue siendo nuestra. Solo lee el disco tras un salto."""
        if not self.lost and self.hubo_salto():
            try:
                self.renovar()
            except OSError:
                pass  # no se pudo escribir; si la lectura confirmó la marca, sigue siendo nuestra
        return not self.lost and not self.hubo_salto()

    def perdida(self) -> bool:
        self.vigente()
        return self.lost

    def renovar(self) -> None:
        """Un latido. Si la marca es de otro, no se escribe nada más y se avisa a ``on_lost``."""
        with self._candado:
            recien_perdida = self._renovar()
        # Fuera del candado: «on_lost» toma los de la base de datos.
        if recien_perdida and self.on_lost is not None:
            self.on_lost()

    def _renovar(self) -> bool:
        if self.lost:
            return False
        actual = self._leer()
        if actual is _ILEGIBLE:
            return False
        if actual is None:
            if self._crear():
                self._anotar()
            return False
        otro = _campos(actual).get("id")
        if otro and otro != self.id:
            self.lost = True
            logger.error("Otro MD-Time tomó esta biblioteca%s: se cierra este.", _DONDE.get(_tipo(actual) or "", ""))
            return True
        self._anotar()
        temporal = self.path.with_name(f"{NOMBRE}.{self.id}.tmp")
        try:
            temporal.write_bytes(self._contenido())
            self._reintentar(lambda: os.replace(temporal, self.path))
        finally:
            temporal.unlink(missing_ok=True)
        self._avisado = False
        return False

    def release(self) -> None:
        """Para de latir y borra la marca si es la propia. Se puede llamar más de una vez."""
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
        if _campos(self._leer()).get("id") == self.id:
            try:
                self._reintentar(lambda: os.unlink(self.path))
            except OSError as exc:
                logger.warning("No pude quitar la marca de biblioteca en uso (%s).", exc.strerror or exc)

    # -- archivo ------------------------------------------------------------
    def _contenido(self) -> bytes:
        self._latido += 1
        return json.dumps({"id": self.id, "tipo": self.tipo, "latido": self._latido}).encode("utf-8")

    def _leer(self, path: Optional[Path] = None) -> object:
        try:
            return (path or self.path).read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            return _ILEGIBLE

    def _crear(self) -> bool:
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        except FileExistsError:
            return False
        with os.fdopen(fd, "wb") as handle:
            handle.write(self._contenido())
        return True

    @staticmethod
    def _reintentar(accion: Callable[[], None]) -> None:
        for intento in range(_REINTENTOS):
            try:
                return accion()
            except PermissionError:
                if intento == _REINTENTOS - 1:
                    raise
                time.sleep(0.1)
