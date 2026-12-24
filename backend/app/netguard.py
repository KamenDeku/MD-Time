"""Filtro de red para yt-dlp (H2): la dirección se comprueba al conectar.

Validar solo el texto de la URL no basta: una redirección, un DNS que apunta a la
LAN o un fragmento HLS/DASH llevan la petición a otro sitio. Un *audit hook* de
Python ve la dirección real de cada ``connect``, y solo actúa en el hilo que está
dentro de ``guard()``. El servidor local, sus clientes y el resto del proceso no
se ven afectados.

Los programas externos abren sus propias conexiones (el hook no las ve), así que
dentro de ``guard()`` tampoco se lanza ninguno que reciba una URL de red.
"""

from __future__ import annotations

import ipaddress
import re
import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

BLOCKED_MARK = "conexión bloqueada"

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NETWORK_ARG = re.compile(
    r"""(?:^|[\s"'])(?:https?|ftps?|rtmp[a-z]*|rtsps?|rtp|srtp|mms[a-z]*|tcp|udp|tls):""",
    re.IGNORECASE,
)
_DOWNLOADERS = {"rtmpdump", "mplayer", "mpv", "aria2c", "curl", "wget", "axel", "http"}

_state = threading.local()


class BlockedAddress(OSError):
    """Hereda de OSError para que yt-dlp la trate como un fallo de red."""

    def __init__(self) -> None:
        super().__init__(f"{BLOCKED_MARK}: dirección local o privada")


def is_public_ip(value: str) -> bool:
    """True solo para una IP literal enrutable en internet."""
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False  # un nombre: se habría resuelto sin pasar por el filtro
    if ip.version == 6:
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded is None and ip in _NAT64:
            embedded = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            ip = embedded
    return ip.is_global and not ip.is_multicast


def address_allowed(host: str, port: int) -> bool:
    """Política de conexión. Las pruebas la sustituyen para usar servidores locales."""
    return is_public_ip(host)


def _check_command(command: Any) -> None:
    if isinstance(command, (str, bytes)):  # Windows entrega la línea completa
        args = [command]
    else:
        args = list(command or [])
    args = [a.decode("utf-8", "replace") if isinstance(a, bytes) else str(a) for a in args]
    if not args:
        return
    name = re.split(r"[\\/]", args[0].split(" ")[0].strip('"'))[-1].lower()
    if name.removesuffix(".exe") in _DOWNLOADERS or any(_NETWORK_ARG.search(a) for a in args):
        raise BlockedAddress()


def _audit(event: str, args: tuple) -> None:
    if not getattr(_state, "depth", 0):
        return
    if event in ("socket.connect", "socket.sendto"):
        address = args[1]
        if isinstance(address, tuple) and not address_allowed(str(address[0]), address[1]):
            raise BlockedAddress()
    elif event == "subprocess.Popen":
        _check_command(args[1])


# No se puede quitar, por eso se registra una sola vez y queda inerte fuera de guard().
sys.addaudithook(_audit)


@contextmanager
def guard() -> Iterator[None]:
    """Todo lo que se conecte desde este hilo, dentro del bloque, queda filtrado."""
    _state.depth = getattr(_state, "depth", 0) + 1
    try:
        yield
    finally:
        _state.depth -= 1
