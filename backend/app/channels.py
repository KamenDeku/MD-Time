"""Avatares de canal bajo demanda: caché por canal y pocas consultas a la vez.

El análisis nunca los espera: el navegador los pide solo para las filas visibles.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

CONCURRENCY = 3
WAIT_SECONDS = 8.0
RETRY_SECONDS = 600.0  # un canal que falló no se vuelve a consultar antes


class AvatarCache:
    def __init__(
        self,
        fetch: Callable[[str], Optional[str]],
        store: Callable[[str, str], None],
        limit: int = CONCURRENCY,
        wait: float = WAIT_SECONDS,
    ) -> None:
        self._fetch = fetch
        self._store = store
        self._wait = wait
        self._slots = threading.BoundedSemaphore(limit)
        self._lock = threading.Lock()
        self._found: dict[str, str] = {}
        self._failed: dict[str, float] = {}
        self._pending: dict[str, threading.Event] = {}

    def peek(self, url: str) -> Optional[str]:
        with self._lock:
            return self._found.get(url)

    def get(self, url: str) -> Optional[str]:
        with self._lock:
            if url in self._found:
                return self._found[url]
            if time.monotonic() - self._failed.get(url, -RETRY_SECONDS) < RETRY_SECONDS:
                return None
            done = self._pending.get(url)
            if done is None:  # las peticiones repetidas del mismo canal comparten la consulta
                done = self._pending[url] = threading.Event()
                threading.Thread(target=self._work, args=(url, done), daemon=True).start()
        done.wait(self._wait)
        return self.peek(url)

    def _work(self, url: str, done: threading.Event) -> None:
        avatar = None
        try:
            with self._slots:
                avatar = self._fetch(url)
            if avatar:
                self._store(url, avatar)
        except Exception:  # es un adorno: sin avatar se muestra el respaldo
            pass
        finally:
            with self._lock:
                if avatar:
                    self._found[url] = avatar
                else:
                    self._failed[url] = time.monotonic()
                self._pending.pop(url, None)
            done.set()
