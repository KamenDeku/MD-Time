"""Llamadas propias de Windows (ctypes y registro). Solo se importa con ``os.name == "nt"``."""

from __future__ import annotations

import ctypes
import os
import subprocess
import uuid
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Optional

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)

ERROR_ALREADY_EXISTS = 183
_KILL_ON_JOB_CLOSE = 0x2000
_INFO_ACCOUNTING = 1
_INFO_PIDS = 3
_INFO_EXTENDED_LIMIT = 9
_WM_CLOSE = 0x0010
_SW_RESTORE = 9
_MAX_PIDS = 512

kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
kernel32.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID]
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]

_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


class _BasicLimit(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("times", ctypes.c_int64 * 4), ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD), ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _PidList(ctypes.Structure):
    _fields_ = [
        ("assigned", wintypes.DWORD), ("count", wintypes.DWORD),
        ("pids", ctypes.c_size_t * _MAX_PIDS),
    ]


class Mutex:
    def __init__(self, nombre: str) -> None:
        self.handle = kernel32.CreateMutexW(None, False, nombre)
        error = ctypes.get_last_error()
        if not self.handle or error == ERROR_ALREADY_EXISTS:
            self.cerrar()
            raise BlockingIOError(nombre)

    def cerrar(self) -> None:
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


class Job:
    """Todo lo que esté dentro muere al cerrar el Job (también si el supervisor cae)."""

    def __init__(self, proceso: subprocess.Popen) -> None:
        self.handle = kernel32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            self.handle, _INFO_EXTENDED_LIMIT, ctypes.byref(info), ctypes.sizeof(info)
        ) or not kernel32.AssignProcessToJobObject(self.handle, int(proceso._handle)):
            error = ctypes.get_last_error()
            proceso.kill()
            self.cerrar()
            raise ctypes.WinError(error)

    def activos(self) -> int:
        info = _Accounting()
        if not self.handle or not kernel32.QueryInformationJobObject(
            self.handle, _INFO_ACCOUNTING, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            return 0
        return info.ActiveProcesses

    def pids(self) -> set[int]:
        info = _PidList()
        if not self.handle or not kernel32.QueryInformationJobObject(
            self.handle, _INFO_PIDS, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            return set()
        return set(info.pids[: info.count])

    def cerrar(self) -> None:
        if self.handle:
            kernel32.TerminateJobObject(self.handle, 1)
            kernel32.CloseHandle(self.handle)
            self.handle = None


def ventanas(pids: set[int]) -> list[int]:
    """Ventanas visibles (también minimizadas) de esos procesos."""
    encontradas: list[int] = []

    def mirar(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            encontradas.append(hwnd)
        return True

    user32.EnumWindows(_ENUM(mirar), 0)
    return encontradas


def traer_al_frente(hwnds: list[int]) -> None:
    for hwnd in hwnds:
        user32.ShowWindow(hwnd, _SW_RESTORE)
        user32.SetForegroundWindow(hwnd)


def pedir_cierre(hwnds: list[int]) -> None:
    for hwnd in hwnds:
        user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)


def ceder_primer_plano() -> None:
    """El segundo clic tiene permiso para ponerse delante: se lo pasa al que ya corre."""
    user32.AllowSetForegroundWindow(-1)


def carpeta_musica() -> Optional[Path]:
    """FOLDERID_Music: la Música real del usuario, aunque la haya movido."""
    guid = (ctypes.c_byte * 16).from_buffer_copy(
        uuid.UUID("4BD8D571-6D19-48D3-BE97-422220080E43").bytes_le)
    ruta = ctypes.c_wchar_p()
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    resultado = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ruta))
    try:
        return Path(ruta.value) if resultado == 0 and ruta.value else None
    finally:
        ole32.CoTaskMemFree(ruta)


def buscar_edge() -> Optional[str]:
    clave = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
    for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            ruta = winreg.QueryValue(raiz, clave).strip('"')
        except OSError:
            continue
        if os.path.isfile(ruta):
            return ruta
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            ruta = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.isfile(ruta):
                return ruta
    return None
