"""«Buscar actualizaciones» de la app de Windows: una consulta fija a GitHub, solo cuando se pulsa el botón.

No descarga ni ejecuta nada y no identifica a nadie. El enlace se construye aquí con la etiqueta ya validada:
nunca se copia una dirección de la respuesta.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Optional
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .safety import ApiError

CONSULTA = "https://api.github.com/repos/KamenDeku/MD-Time/releases/latest"
PAGINA = "https://github.com/KamenDeku/MD-Time/releases/tag/"
VERSIONES = "https://github.com/KamenDeku/MD-Time/releases"  # enlace fijo cuando no se pudo comprobar
ESPERA = 10.0  # cada operación de red
PLAZO = 15.0  # en total
MAXIMO = 1024 * 1024
_ETIQUETA = re.compile(r"v?(\d{1,6}(?:\.\d{1,6}){0,3})", re.ASCII)

logger = logging.getLogger("uvicorn.error")


class _SinRedirecciones(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def abrir(peticion: Request, timeout: float):
    """El transporte real; las pruebas lo sustituyen."""
    return build_opener(_SinRedirecciones).open(peticion, timeout=timeout)


def numeros(etiqueta: object) -> Optional[tuple[int, ...]]:
    """``v1.10.0`` → ``(1, 10, 0, 0)``; ``None`` si no es una versión numérica."""
    hallado = _ETIQUETA.fullmatch(etiqueta) if isinstance(etiqueta, str) else None
    if not hallado:
        return None
    partes = [int(n) for n in hallado[1].split(".")]
    return tuple(partes + [0] * (4 - len(partes)))


class _NoEncontrada(Exception):
    """GitHub contestó 404: repositorio privado, sin versiones o que ya no existe. No se sabe cuál."""


def _fallo(mensaje: str) -> ApiError:
    return ApiError(502, "update_unavailable", mensaje)


def _leer() -> Optional[dict]:
    """La última versión publicada, o ``None`` si la última es un borrador o una prueba. 404: ``_NoEncontrada``."""
    peticion = Request(CONSULTA, headers={"User-Agent": "md-time", "Accept": "application/vnd.github+json"})
    fin = time.monotonic() + PLAZO
    try:
        with abrir(peticion, ESPERA) as respuesta:
            cuerpo = bytearray()
            while trozo := respuesta.read1(65536):
                cuerpo += trozo
                if len(cuerpo) > MAXIMO or time.monotonic() > fin:
                    raise _fallo("GitHub respondió algo que no se pudo leer. Inténtalo más tarde.")
        datos = json.loads(cuerpo)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise _NoEncontrada from None
        if exc.code in (403, 429):
            raise _fallo("GitHub no admite más consultas por ahora. Inténtalo dentro de una hora.") from None
        raise _fallo("GitHub no pudo responder. Inténtalo más tarde.") from None
    except (ApiError, _NoEncontrada):
        raise
    except ValueError:
        raise _fallo("GitHub respondió algo que no se pudo leer. Inténtalo más tarde.") from None
    except Exception as exc:  # sin red, DNS, certificados, conexión cortada…
        logger.warning("No pude buscar actualizaciones: %s", type(exc).__name__)
        raise _fallo("No se pudo conectar. Revisa tu internet e inténtalo otra vez.") from None
    if not isinstance(datos, dict):
        raise _fallo("GitHub respondió algo que no se pudo leer. Inténtalo más tarde.")
    return None if datos.get("draft") or datos.get("prerelease") else datos


def _comparar(actual: str) -> dict:
    try:
        datos = _leer()
    except _NoEncontrada:
        # Un 404 no prueba que no haya versiones (puede ser un repositorio privado): se manda a mirarlas.
        return {"newer": False, "message": "No se pudo comprobar. Revisa las versiones en GitHub.", "url": VERSIONES}
    if datos is None:
        return {"newer": False, "message": "Todavía no hay versiones publicadas."}
    etiqueta = datos.get("tag_name")
    nueva = numeros(etiqueta)
    if nueva is None:
        raise _fallo("No se pudo leer el número de la última versión. Inténtalo más tarde.")
    if nueva <= (numeros(actual) or ()):
        return {"newer": False, "message": "Ya tienes la última versión."}
    version = etiqueta.removeprefix("v")
    return {"newer": True, "message": f"Hay una versión nueva: {version}", "url": PAGINA + etiqueta}


async def buscar(actual: str) -> dict:
    """En un hilo aparte: la app sigue respondiendo mientras tanto."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_comparar, actual), PLAZO)
    except (asyncio.TimeoutError, TimeoutError):
        raise _fallo("GitHub tarda demasiado en responder. Inténtalo más tarde.") from None
