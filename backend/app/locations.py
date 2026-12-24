"""Resolución segura y apertura del explorador de archivos."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Optional


Runner = Callable[..., subprocess.CompletedProcess]


def _wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def open_in_folder(
    path: Path,
    *,
    runner: Runner = subprocess.run,
    system: Optional[str] = None,
    wsl: Optional[bool] = None,
) -> bool:
    """Abre un archivo seleccionado o la carpeta que lo contiene, sin shell."""
    target = str(path)
    if system is None:
        system = platform.system()
    if wsl is None:
        wsl = _wsl()
    try:
        if system == "Windows" or wsl:
            if wsl:
                converted = runner(
                    ["wslpath", "-w", target],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                target = converted.stdout.strip()
            command: list[str] | str = ["explorer.exe", "/select,", target]
            if not wsl and "," in target and not any(c.isspace() for c in target):
                # Sin espacios no se entrecomillaría y el Explorador partiría la ruta por la coma.
                command = f'explorer.exe /select,"{target}"'
            runner(command, stdin=subprocess.DEVNULL)
        elif system == "Linux":
            runner(["xdg-open", str(path.parent)], stdin=subprocess.DEVNULL, check=True)
        else:
            return False
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def executable_available(system: Optional[str] = None) -> bool:
    """Indica si el entorno tiene un lanzador de escritorio utilizable."""
    system = system or platform.system()
    if system == "Windows" or _wsl():
        return shutil.which("explorer.exe") is not None or _wsl()
    return system == "Linux" and shutil.which("xdg-open") is not None
