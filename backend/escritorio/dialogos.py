"""Ventanas tkinter: primer uso, avisos y selector de carpetas.

tkinter se importa dentro de cada función: la lógica se prueba sin pantalla."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from . import sistema
from .config import Config

registro = logging.getLogger("md-time")

SIN_CANCIONES = (
    "Se creará una biblioteca nueva: empiezas sin canciones. "
    "Las que tuvieras antes siguen en su carpeta."
)


def _check_pair(data: Path, music: Path):
    from app.carpetas import check_pair

    return check_pair(data, music)


def _find_libraries(music: Path) -> list[Path]:
    from app.carpetas import find_libraries

    return find_libraries(music)


def proponer(musica: Path, buscar: Callable = _find_libraries) -> tuple[Path, bool]:
    """(carpeta de descargas propuesta, si es una biblioteca que ya existe)."""
    try:
        existentes = buscar(musica)
    except Exception as exc:  # solo es una propuesta: sin ella se sigue
        registro.warning("no pude buscar bibliotecas (%s)", type(exc).__name__)
        existentes = []
    return (existentes[0], True) if existentes else (musica / "MD-Time", False)


def evaluar(datos: str, musica: str, comprobar: Callable = _check_pair) -> tuple[bool, str]:
    """(si se puede empezar, texto para la persona)."""
    if not datos.strip() or not musica.strip():
        return False, "Elige las dos carpetas."
    try:
        v = comprobar(Path(datos), Path(musica))
    except Exception as exc:
        registro.error("no pude comprobar las carpetas (%s)", type(exc).__name__)
        return False, "No pude comprobar esas carpetas. Elige otras o vuelve a instalar MD-Time."
    if not v.ok:
        return False, v.message
    lineas = [v.message, *v.warnings] + ([] if v.library else [SIN_CANCIONES])
    return True, "\n\n".join(dict.fromkeys(t for t in lineas if t))


def _raiz(titulo: str):
    import tkinter

    root = tkinter.Tk()
    root.title(titulo)
    root.resizable(False, False)
    return root


def _al_frente(root) -> None:
    root.deiconify()
    root.attributes("-topmost", True)
    root.lift()
    root.focus_force()
    root.after(300, lambda: root.attributes("-topmost", False))


class Ui:
    """Las ventanas reales. Obedecen las órdenes de otra instancia mientras están abiertas."""

    def __init__(self, base: Path) -> None:
        self.base = base

    def _atender(self, root) -> None:
        if sistema.hay_orden(self.base, "salir"):
            root.destroy()
            return
        if sistema.tomar_orden(self.base, "mostrar"):
            _al_frente(root)
        root.after(300, self._atender, root)

    def aviso(self, mensaje: str, accion: Optional[str] = None) -> bool:
        """True solo si se pulsa el botón de acción."""
        from tkinter import ttk

        root = _raiz("MD-Time")
        elegido = []
        marco = ttk.Frame(root, padding=20)
        marco.grid()
        ttk.Label(marco, text=mensaje, wraplength=380, justify="left").grid(columnspan=2, pady=(0, 16))

        def elegir() -> None:
            elegido.append(True)
            root.destroy()

        if accion:
            ttk.Button(marco, text=accion, command=elegir).grid(row=1, column=0, padx=4)
        ttk.Button(marco, text="Cerrar", command=root.destroy).grid(row=1, column=1, padx=4)
        _al_frente(root)
        self._atender(root)
        root.mainloop()
        return bool(elegido)

    def primer_uso(self, actual: Optional[Config] = None) -> Optional[Config]:
        """Las dos carpetas. None si se cierra la ventana."""
        import tkinter
        from tkinter import ttk

        root = _raiz("MD-Time: tus carpetas")
        musica = tkinter.StringVar(value=str(actual.music_dir if actual else sistema.carpeta_musica()))
        if actual:
            propuesta, existe = actual.data_dir, False
        else:
            propuesta, existe = proponer(Path(musica.get()))
        datos = tkinter.StringVar(value=str(propuesta))
        automatica = [actual is None]  # la propuesta sigue a la música mientras no se toque
        aviso_existente = tkinter.StringVar(
            value="Encontré una biblioteca de MD-Time que ya tenías: se usará." if existe else "")
        texto = tkinter.StringVar()
        resultado: list[Config] = []

        marco = ttk.Frame(root, padding=20)
        marco.grid()
        ttk.Label(marco, text="Elige dónde guardar y dónde está tu música.").grid(
            row=0, columnspan=2, sticky="w")

        def revisar() -> None:
            ok, mensaje = evaluar(datos.get(), musica.get())
            texto.set(mensaje)
            empezar.state(["!disabled"] if ok else ["disabled"])

        def cambiar(variable) -> None:
            elegida = elegir_carpeta(variable.get(), root)
            if not elegida:
                return
            variable.set(str(Path(elegida)))
            if variable is datos:
                automatica[0] = False
                aviso_existente.set("")
            elif automatica[0]:
                nueva, hay = proponer(Path(elegida))
                datos.set(str(nueva))
                aviso_existente.set(
                    "Encontré una biblioteca de MD-Time que ya tenías: se usará." if hay else "")
            revisar()

        for fila, (titulo, variable) in enumerate(
            (("Descargas y biblioteca", datos), ("Tu música", musica))
        ):
            ttk.Label(marco, text=titulo).grid(row=fila * 2 + 1, column=0, sticky="w", pady=(12, 2))
            ttk.Entry(marco, textvariable=variable, width=58, state="readonly").grid(
                row=fila * 2 + 2, column=0, padx=(0, 8))
            ttk.Button(marco, text="Cambiar", command=lambda v=variable: cambiar(v)).grid(
                row=fila * 2 + 2, column=1)
        ttk.Label(marco, textvariable=aviso_existente, wraplength=440).grid(
            row=5, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(marco, textvariable=texto, wraplength=440, justify="left").grid(
            row=6, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(marco, text="MD-Time no mueve, copia ni borra tu música.").grid(
            row=7, columnspan=2, sticky="w", pady=(10, 12))

        def terminar() -> None:
            if evaluar(datos.get(), musica.get())[0]:
                resultado.append(Config(Path(datos.get()), Path(musica.get())))
                root.destroy()
            else:
                revisar()

        empezar = ttk.Button(marco, text="Empezar", command=terminar)
        empezar.grid(row=8, columnspan=2)
        revisar()
        _al_frente(root)
        self._atender(root)
        root.mainloop()
        return resultado[0] if resultado else None


class SinUi:
    """``--sin-ventana``: nada que responder; los avisos quedan en el registro."""

    def aviso(self, mensaje: str, accion: Optional[str] = None) -> bool:
        registro.error("aviso: %s", mensaje)
        return False

    def primer_uso(self, actual: Optional[Config] = None) -> None:
        registro.error("aviso: falta config.json")
        return None


def elegir_carpeta(inicial: str, padre=None) -> str:
    """Selector del sistema, siempre delante. Cadena vacía si se cancela."""
    from tkinter import filedialog

    root = padre
    if root is None:
        root = _raiz("MD-Time")
        root.withdraw()
        root.attributes("-topmost", True)
        root.focus_force()
    try:
        opciones = {"parent": root, "mustexist": False, "title": "Elige una carpeta"}
        if inicial and Path(inicial).is_dir():
            opciones["initialdir"] = inicial
        return filedialog.askdirectory(**opciones) or ""
    finally:
        if padre is None:
            root.destroy()
