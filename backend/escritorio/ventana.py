"""La ventana: Microsoft Edge en modo aplicación con perfil propio, o el navegador predeterminado."""

from __future__ import annotations

import logging
import time
import webbrowser
from pathlib import Path
from typing import Optional

from . import sistema

registro = logging.getLogger("md-time")
_SIN_VENTANAS = 3  # miradas seguidas sin ventana antes de darla por cerrada


def argumentos_edge(edge: str, url: str, perfil: Path) -> list[str]:
    return [
        edge, f"--app={url}", f"--user-data-dir={perfil}", "--no-first-run",
        "--no-default-browser-check", "--disable-background-mode",
    ]


class Ventana:
    def __init__(self, perfil: Path, edge: Optional[str]) -> None:
        self.perfil = perfil
        self.edge = edge
        self._grupos: list[sistema.Grupo] = []
        self._vista = False
        self._faltas = 0

    def abrir(self, url: str) -> None:
        self._vista, self._faltas = False, 0
        if self.edge:
            try:
                # Con Edge ya abierto en este perfil, el nuevo proceso le pasa la ventana y termina.
                self._grupos = [g for g in self._grupos if g.vivo()]
                self._grupos.append(sistema.Grupo(argumentos_edge(self.edge, url, self.perfil)))
                return
            except OSError as exc:
                registro.warning("no pude abrir Edge (%s)", type(exc).__name__)
                self.edge = None
        webbrowser.open(url)

    def _hwnds(self) -> list[int]:
        if not sistema.ES_WINDOWS:
            return []
        pids = set().union(*(g.pids() for g in self._grupos)) if self._grupos else set()
        return sistema.windows.ventanas(pids)

    def abierta(self) -> Optional[bool]:
        """None con el navegador predeterminado: no hay forma de saberlo."""
        if not self.edge:
            return None
        if not any(g.vivo() for g in self._grupos):
            return False
        # Edge puede seguir vivo sin ventanas.
        if self._hwnds():
            self._vista, self._faltas = True, 0
        elif self._vista:
            self._faltas += 1
        return self._faltas < _SIN_VENTANAS

    def mostrar(self) -> None:
        if sistema.ES_WINDOWS:
            sistema.windows.traer_al_frente(self._hwnds())

    def cerrar(self) -> None:
        if sistema.ES_WINDOWS and self._hwnds():
            sistema.windows.pedir_cierre(self._hwnds())
            fin = time.monotonic() + 3
            while self._hwnds() and time.monotonic() < fin:
                time.sleep(0.1)
        for grupo in self._grupos:
            grupo.cerrar()
        self._grupos = []
