"""Arranque: python -m app  (escucha solo en 127.0.0.1:8765).

Códigos de salida: 0 salir, 3 carpeta de datos no válida, 4 biblioteca en uso, 75 reiniciar con la
configuración nueva (solo escritorio); cualquier otro es una caída. Las importaciones son normales (nada de
«app.main:app» por texto) para que el empaquetado las encuentre.
"""

import os
import signal
import sys

import uvicorn

from . import enuso
from .config import EXIT_DATA_DIR, check_data_dir
from .main import HOST, PORT, app, default_data_dir

EXIT_CRASH = 1


def _serve() -> int:
    desktop = os.environ.get("MUSICA_ESCRITORIO") == "1"
    if desktop:  # redirigida a un archivo, la consola de Windows no sabe escribir cualquier nombre
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
    # Antes de uvicorn: un fallo aquí sale con un aviso corto, sin traza.
    data_dir = default_data_dir()
    check_data_dir(data_dir)

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=os.environ.get("MUSICA_HOST", HOST),
            port=PORT,
            log_level="info",
            # /api/events (SSE) no termina nunca: sin límite, uvicorn espera conexiones
            # abiertas y el cierre de la app no corre; Docker acaba matándolo (137).
            timeout_graceful_shutdown=3,
        )
    )
    exit_code = [0]

    def request_exit(code: int) -> None:
        exit_code[0] = code
        server.should_exit = True

    ctx = app.state.ctx
    ctx.request_exit = request_exit
    latido = enuso.Latido(data_dir, on_lost=ctx.library_lost)
    # Mientras se espera a una marca ajena no hay nada abierto: «docker stop» sale sin más.
    previous = signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        latido.acquire()
    except enuso.EnUso as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return enuso.EXIT_EN_USO
    except OSError as exc:
        print(f"ERROR: no puedo escribir en la carpeta de datos ({exc.strerror or exc}).", file=sys.stderr)
        return EXIT_DATA_DIR
    finally:
        signal.signal(signal.SIGTERM, previous)

    ctx.latido = latido
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    except SystemExit as exc:
        # Uvicorn sale con 3 si no puede escuchar; en escritorio el 3 significa otra cosa.
        return EXIT_CRASH if desktop else exc.code
    finally:
        latido.release()
    if not server.started:
        return EXIT_CRASH if desktop else EXIT_DATA_DIR
    return exit_code[0]


def main() -> None:
    sys.exit(_serve())


if __name__ == "__main__":
    main()
