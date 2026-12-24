"""El ciclo de vida de MD-Time.exe: configuración, servidor, ventana y reinicios."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Iterable, Optional

from . import config as configuracion
from . import sistema
from .config import Config
from .servidor import Servidor, puerto_libre, trabajos_activos

registro = logging.getLogger("md-time")

PUERTOS = range(8780, 8790)
REVERTIDAS = "carpetas_revertidas"
_ESTABLE = 600  # tras 10 minutos en marcha, una caída vuelve a ser la primera
MENSAJE_CAIDA = "MD-Time se cerró de forma inesperada dos veces seguidas."
MENSAJE_EN_USO = "MD-Time ya está abierto con esta biblioteca."
MENSAJE_DATOS = (
    "No puedo escribir en la carpeta de descargas y biblioteca. "
    "Revisa que el disco esté conectado o elige otra carpeta."
)
MENSAJE_PUERTOS = (
    "No hay ningún puerto libre entre el 8780 y el 8789. Cierra otros programas y vuelve a abrir MD-Time."
)


class Supervisor:
    def __init__(
        self, *, base: Path, comando: list[str], web: Optional[Path], herramientas: Optional[Path],
        elegir: Optional[str], ui, ventana, puertos: Iterable[int] = PUERTOS,
        plazo_salud: float = 60, plazo_cierre: float = 10, intervalo: float = 0.3,
    ) -> None:
        self.base = base
        self.comando, self.web, self.herramientas, self.elegir = comando, web, herramientas, elegir
        self.ui = ui
        self.ventana = ventana  # None: sin ventana (pruebas del instalador)
        self.puertos = list(puertos)
        self.plazo_salud, self.plazo_cierre, self.intervalo = plazo_salud, plazo_cierre, intervalo
        self.ruta_config = base / "config.json"
        self.ruta_nueva = base / "config.nueva.json"
        self.ruta_instancia = base / "instancia.json"
        self._abierta = False

    def ejecutar(self) -> int:
        try:
            instancia = sistema.Instancia(self.base)
        except BlockingIOError:
            sistema.dar_orden(self.base, "mostrar")
            return 0
        try:
            for orden in sistema.ORDENES:
                sistema.tomar_orden(self.base, orden)
            return self._ciclo()
        finally:
            if self.ventana:
                self.ventana.cerrar()
            self.ruta_instancia.unlink(missing_ok=True)
            sistema.tomar_orden(self.base, "salir")
            instancia.soltar()

    def _ciclo(self) -> int:
        # Una nueva que quedó de un cierre a medias nunca llegó a comprobarse.
        self.ruta_nueva.unlink(missing_ok=True)
        actual = configuracion.cargar(self.ruta_config)
        if actual is None:
            actual = self._elegir_carpetas(None)
            if actual is None:
                return 0
        puerto = puerto_libre(self.puertos)
        if puerto is None:
            registro.error("sin puertos libres")
            self.ui.aviso(MENSAJE_PUERTOS)
            return 1

        prueba: Optional[Config] = None  # configuración nueva aún sin confirmar
        aviso: Optional[str] = None
        caidas = 0
        while True:
            servidor = Servidor(
                self.comando, puerto, prueba or actual, privado=self.base / "privado", web=self.web,
                ruta_config=self.ruta_config, herramientas=self.herramientas, elegir=self.elegir,
                aviso=aviso,
            )
            registro.info("servidor arrancado en el puerto %d", puerto)
            try:
                resultado = servidor.esperar_salud(
                    self.plazo_salud, lambda: sistema.hay_orden(self.base, "salir"))
                if resultado == "cancelado":
                    return 0
                if resultado == "ok":
                    if prueba:
                        os.replace(self.ruta_nueva, self.ruta_config)
                        actual, prueba = prueba, None
                    aviso = None
                    desde = time.monotonic()
                    resultado = self._vigilar(servidor)
                    if time.monotonic() - desde > _ESTABLE:
                        caidas = 0
            finally:
                servidor.terminar()
            registro.info("servidor terminado: %s", resultado)

            if resultado == 0:
                return 0
            if prueba:
                self.ruta_nueva.unlink(missing_ok=True)
                prueba, aviso = None, REVERTIDAS
            elif resultado == 75:
                prueba = configuracion.cargar(self.ruta_nueva)
                if prueba is None:
                    self.ruta_nueva.unlink(missing_ok=True)
                    aviso = REVERTIDAS
            elif resultado == 4:
                if not self.ui.aviso(servidor.en_uso or MENSAJE_EN_USO, "Reintentar"):
                    return 4
            elif resultado == 3:
                if not self.ui.aviso(MENSAJE_DATOS, "Elegir carpetas"):
                    return 3
                actual = self._elegir_carpetas(actual)
                if actual is None:
                    return 3
            else:
                caidas += 1
                if caidas > 1:
                    if not self.ui.aviso(MENSAJE_CAIDA, "Reintentar"):
                        return 1
                    caidas = 0

    def _elegir_carpetas(self, actual: Optional[Config]) -> Optional[Config]:
        elegida = self.ui.primer_uso(actual)
        if elegida is not None:
            configuracion.guardar(self.ruta_config, elegida)
        return elegida

    def _vigilar(self, servidor: Servidor):
        """Hasta que el servidor termine (devuelve su código) o haya que salir (0)."""
        configuracion.escribir_json(
            self.ruta_instancia, {"pid": os.getpid(), "port": int(servidor.url.rsplit(":", 1)[1])})
        if self.ventana and not self._abierta:
            self.ventana.abrir(servidor.url)
            self._abierta = True
        mirar_trabajos, sin_respuesta = 0.0, 0
        while True:
            codigo = servidor.codigo()
            if codigo is not None:
                return codigo
            if sistema.tomar_orden(self.base, "salir"):
                servidor.salir(self.plazo_cierre)
                return 0
            mostrar = sistema.tomar_orden(self.base, "mostrar")
            if self.ventana:
                abierta = self.ventana.abierta()
                if mostrar:
                    if abierta:
                        self.ventana.mostrar()
                    else:
                        self.ventana.abrir(servidor.url)
                elif abierta is False and time.monotonic() >= mirar_trabajos:
                    activos = trabajos_activos(servidor.url)
                    sin_respuesta = sin_respuesta + 1 if activos is None else 0
                    if activos is False or sin_respuesta >= 3:
                        servidor.salir(self.plazo_cierre)
                        return 0
                    mirar_trabajos = time.monotonic() + min(2.0, self.intervalo * 7)
            time.sleep(self.intervalo)
