# Plan: cookies de YouTube, géneros/tags y recomendaciones (aprobado 2026-12-17)

Spec: `spec.md` (misma carpeta). Fecha: 2026-12-17. Preguntas de spec §12 resueltas según `.opencode/tasks/generos-recomendaciones-decisiones.md` (Q7: añadir `artist.getTopTracks`; Q10: excluir también la música local). Las fases son independientes salvo lo indicado y cada una
deja `pytest`, `npm run check`, `npm run build` y `npm run e2e` en verde. Cada fase la verifica copilot (modelo
predeterminado) sin editar código. Un solo worker a la vez (AGENTS.md); commit del coordinador al cerrar cada fase.

> **Cambio del 2026-12-18 (manda sobre lo demás):** se quita Last.fm y no se usa ninguna API externa. La fase 3 se
> revierte y desaparece (sin `lastfm.py`, sin key, sin `lastfm_cache` nueva, sin `lastfm` en `/api/integrations`).
> La fase 4 es síncrona y local: `POST /api/genres/fill` recalcula con `youtube_for_track` y lo guardado, sin red, hilo
> ni SSE. La fase 6 usa el Mix de YouTube (`list=RD<id>`) con yt-dlp, solo con link y sin encolar descargas. La fase 7
> no muestra avisos ni ajustes de Last.fm.

## Orden

1 → 2 → 3 → 4 → 5 → 6 → 7. La 1 (cookies) es independiente de 2–6 y puede ir al final si se prefiere.
Al terminar todo: revisión de seguridad con claude opus-5-5 (cookies, key, links externos).

## Fases

| # | Tarea | Agente / modelo | Listo cuando |
|---|-------|-----------------|--------------|
| 1 | Cookies: backend + estado + Docker + README | claude sonnet-5-5 (seguridad) | A2–A5 pasan con dobles; ruta/contenido nunca salen |
| 2 | Migración v8 y fuente YouTube de géneros (sin red) | opencode (gratis) | A1 y A7 pasan; v7→v8 sin pérdida |
| 3 | ~~Cliente Last.fm~~ (anulada el 2026-12-18) | — | — |
| 4 | Relleno de géneros solo con YouTube (`POST /api/genres/fill`, local) | opencode (gratis) | pruebas de relleno y v8 con `lastfm_cache` previa pasan |
| 5 | GENRE en exportaciones | opencode (gratis) | A8 pasa (ffprobe) |
| 6 | Recomendaciones (backend) desde el Mix de YouTube | claude sonnet-5-5 | A10 (parte API) pasa |
| 7 | UI: indicador, chips, editor, tanda, panel de recomendaciones | opencode (gratis); si falla 2 veces, sonnet | A10 en e2e; revisión `web-design-guidelines` sin fallos graves |

### Fase 1 — Cookies
- `backend/app/cookies.py` (nuevo): lectura de `MUSICA_COOKIES`, validación (Netscape, tamaño, cookies de sesión,
  vencimiento), estados, `temp_copy()`, `redact()`, `mark_rejected()`, limpieza de copias huérfanas al arrancar.
- `backend/app/downloads.py`: `use_cookies` en `analyze_url` y `download_item`; `logger` propio para avisos;
  `login_required` en `map_ytdlp_error`; redacción de todos los textos de yt-dlp.
- `backend/app/jobs.py`: reintento con cookies (modo `fallback`/`always`), redacción en `_fail_item` y logs.
- `backend/app/api.py`: `GET /api/integrations` (parte cookies); reintento en `analyze`.
- `backend/app/main.py`: inyectar `cookies` en `create_app`.
- `frontend/src/lib/api.ts`, `HealthBanner.svelte`: estado de cookies y mensaje de `login_required` (UI mínima;
  el resto de la UI va en la fase 7).
- `compose.cookies.yaml` (nuevo overlay, montaje `:ro` y `MUSICA_COOKIES=/run/secrets/youtube-cookies.txt`),
  `.dockerignore` (`cookies*.txt`), `start.sh`/`start.ps1` sin cambios (ya leen `.env`), README (cómo exportar
  desde Firefox en ventana privada, cuenta secundaria, riesgos), `contrato.md` §1/§4 (quitar "fuera de alcance").
- Pruebas `backend/tests/test_cookies.py`: archivos falsos en `tmp_path`; estados; hash/mtime del original tras un
  `YoutubeDL` real con `cookiefile` (sin red: solo abrir y cerrar); copias borradas; caplog y respuestas sin ruta,
  nombre ni valores; reintento con descargador falso; Windows sin chequeo de permisos.

### Fase 2 — Migración v8 y fuente YouTube
- `backend/app/db.py`: `SCHEMA_VERSION = 8`, columnas y tablas de spec §6, funciones de lectura/escritura de
  `track_tags`, `genres`, `lastfm_cache`, `recommendations`.
- `backend/app/genres_data.py` (nuevo): diccionario de géneros, sinónimos y basura.
- `backend/app/genres.py` (nuevo): normalizar, filtrar, combinar, elegir principales (funciones puras).
- `backend/app/downloads.py`/`jobs.py`: `source_meta` en `DownloadResult` y `_store_track`; géneros de YouTube al guardar.
- `backend/app/api.py`: `genres`, `tags`, `genre_source` en las pistas; `PATCH` con `genres`.
- Pruebas: `test_genres.py` (tablas de casos), migración desde una base v7 creada en la prueba, A7.

### Fase 3 — Cliente Last.fm (anulada el 2026-12-18)
Revertida: se eliminan `lastfm.py`, fixtures y pruebas; una base v8 con `lastfm_cache` sigue abriendo sin borrarla y
las nuevas ya no la crean. El `CHECK` de `track_tags.source` no cambia (obligaría a rehacer la tabla).

### Fase 4 — Relleno de géneros solo con YouTube
- `api.py`: `POST /api/genres/fill` `{track_ids?, force?}` síncrono, sin red: recalcula con `youtube_for_track` y lo
  guardado; por defecto solo pistas sin géneros, con `force` todas; nunca `genre_source = 'user'`; con `force`, si sale
  vacío no borra los géneros previos. Devuelve `{total, updated, without_genre}`.
- `db.py`: `set_track_genres_and_tags` atómico y `tracks_for_genres`; `SCHEMA_VERSION` sigue en 8.
- Pruebas en `test_genres.py`: relleno normal, `force`, `user` intacta, sin datos, ids inválidos, repetible, base v8
  con `lastfm_cache` previa y cero red; `test_safety.py` comprueba `block_external_sockets`; `conftest.py` sin
  `no_real_lastfm`.

### Fase 5 — GENRE en exportaciones
- `backend/app/media.py`: `genre` en la lista de claves de `-metadata`.
- `backend/app/exports.py`: añadir `genre` desde `tracks.genres` (formato según Q4) al metadata del export, sin pisar
  un `genre` que venga explícito en la petición.
- `api.py`: `ExportRequest.metadata` acepta `genre` (sanitizado).
- Pruebas `test_exports.py`: ffprobe de MP3, M4A, FLAC, Opus, MKV (y WAV si ffmpeg lo escribe); hash del original igual.

### Fase 6 — Recomendaciones (backend)
- `backend/app/recommend.py` (nuevo, cambio 2026-12-18): recomendaciones desde el Mix de YouTube (`list=RD<id>`) leído
  con yt-dlp; solo se muestran con su link, nunca se encolan descargas; límite de canciones por artista y exclusión de
  la biblioteca y de la música local.
- `api.py`: `POST/GET /api/recommendations`, `POST /api/recommendations/cancel`.
- Pruebas: exclusión (biblioteca y música local), motivo, ámbitos, caché, no existe ruta que encole descargas.
- Hecho (fase 6): `downloads.read_mix` (Mix con `extract_flat`, 25 entradas, tiempo máximo, sin cookies), `recommend.py`
  (semillas, puntaje, exclusiones, tanda con SSE `recommend`, caché 24 h en `recommendations`), `Database.recommend_tracks/
  job_track_ids/get_recommendation/save_recommendation`, `AppContext.recommender`, `create_app(mix_reader=...)`. Pruebas: `test_recommend.py`.

### Fase 7 — UI
- `frontend/src/lib/api.ts`: tipos y funciones nuevas.
- `HealthBanner.svelte` (o chip en `App.svelte`): cookies y Last.fm.
- `LibraryScreen.svelte`: chips y filtro de género, "Rellenar géneros" con `EnergyBar` y cancelar, aviso de
  privacidad la primera vez, "Recomendar parecidas".
- `EditorScreen.svelte`: campo de géneros (Q8).
- `QueueScreen.svelte`: mensaje de `login_required` y "Recomendar parecidas" por descarga.
- `components/RecommendationsDialog.svelte` (nuevo, sobre `Dialog.svelte`): lista, motivo, links seguros, estados vacíos.
- `app.css`: estilos Ex-Aid de chips y del panel.
- Pruebas: `npm run check`, e2e Playwright con API simulada (sin red): panel, links con `rel`, sin botón de descarga.
  Revisión con `web-design-guidelines` y `ui-ux-pro-max`.

## Archivos afectados (resumen)

Nuevos: `backend/app/{cookies,lastfm,genres,genres_data,enricher,recommend}.py`,
`backend/tests/{test_cookies,test_lastfm,test_genres,test_enricher,test_recommend}.py`,
`backend/tests/fixtures/lastfm/`, `frontend/src/components/RecommendationsDialog.svelte`, `compose.cookies.yaml`.
Cambian: `backend/app/{db,downloads,jobs,api,main,exports,media}.py`, `backend/tests/conftest.py`,
`frontend/src/lib/api.ts`, `frontend/src/components/{HealthBanner,LibraryScreen,EditorScreen,QueueScreen}.svelte`,
`frontend/src/app.css`, `compose.yaml` (`LASTFM_API_KEY: ${LASTFM_API_KEY:-}`), `.dockerignore`, `README.md`,
`.opencode/specs/pwa-musica/contrato.md` (nueva §16 con el contrato de spec §7).
Sin dependencias nuevas.

## Estrategia de pruebas
- Nada sale a internet en CI: dobles inyectados en `create_app` (`analyzer`, `downloader`, `lastfm`, `cookies`) y
  fixture que bloquea sockets no locales en las pruebas nuevas.
- Respuestas de Last.fm: JSON escritos a mano en `fixtures/` con la forma documentada (incluidos errores 6, 10, 29).
- Cookies: archivos Netscape falsos con valores aleatorios; se busca ese valor y la ruta en todas las salidas.
- Exportación: ffprobe real (ya está en CI en ubuntu y windows).
- UI: Playwright con rutas `/api` simuladas.

## Riesgos de implementación
- Redacción incompleta de rutas en mensajes de yt-dlp: probar con un error real de formato de cookies.
- `logger` propio de yt-dlp: no debe silenciar errores que hoy se clasifican.
- Diccionario de géneros: si es corto, muchas pistas quedan sin género; si es largo, entra ruido. Ajustable sin código.
- Modelos gratuitos: si fallan dos veces una fase, proponer subirla a sonnet (regla del plan anterior).
