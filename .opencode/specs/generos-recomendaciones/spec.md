# Spec: cookies de YouTube, géneros/tags y recomendaciones (aprobado 2026-12-17)

Fecha: 2026-12-17. Base: `pwa-musica` (spec, plan y contrato aprobados el 2026-12-12) y el código de `main` (ccd139c).
El plan por fases está en `plan.md`. Las preguntas de §12 quedaron resueltas el 2026-12-17: se aceptaron las recomendaciones ➡️, salvo Q7 y Q10 (ver cada una).

> **Cambio del 2026-12-18 (manda sobre lo demás):** se quita Last.fm y no se usa ninguna otra API externa.
> Los géneros salen solo de YouTube (`genres.youtube_for_track`), sin key, sin caché externa y sin estado `lastfm`.
> La fase 4 (`POST /api/genres/fill`) recalcula en local con lo guardado, de forma síncrona, sin red, sin hilo ni SSE.
> La fase 6 saca las recomendaciones del Mix de YouTube (`list=RD<id>`) leído con yt-dlp, solo con su link y sin encolar
> descargas. La fase 7 no tiene avisos ni ajustes de Last.fm. Las menciones a Last.fm de abajo quedan anuladas.
> Fase 6 implementada: `POST/GET /api/recommendations` y `POST /api/recommendations/cancel` (ver contrato, «Recomendaciones»). Los
> resultados llevan `youtube_url` (link de escucha construido por la app) y `duration`; sin `lastfm_url`, `shared_tags` ni `lastfm_missing`;
> una pista sin semillas de YouTube da 422 `no_seeds`.

## 1. Problema

1. Las playlists privadas y los videos que piden sesión (edad, privados compartidos, verificación anti-bots) fallan:
   la app no usa cookies (contrato §1: "Fuera de alcance por ahora: cookies"; §4: el `bot_check` "no usa cookies ni
   inicio de sesión").
2. Las canciones no tienen género. Hoy `tracks.tags` guarda las etiquetas crudas de YouTube (hasta `MAX_TAGS`) y
   `description`, pero nada las normaliza, no hay GENRE en los archivos exportados y las pistas viejas pueden no tenerlas.
3. No hay forma de descubrir música parecida a la que el usuario ya bajó.

## 2. Objetivos y no-objetivos

Objetivos
- O1. Usar un `cookies.txt` (Netscape, cuenta secundaria) en analizar y descargar, sin exponerlo jamás.
- O2. Géneros principales y tags normalizados por canción, a partir de YouTube (única fuente).
- O3. Escribir GENRE en lo que se exporta desde la biblioteca; nunca tocar un original.
- O4. Rellenar géneros de lo ya descargado en local con los datos guardados (síncrono, sin red).
- O5. Recomendaciones de solo lectura para una pista, una descarga (trabajo) o toda la biblioteca.

No-objetivos
- Iniciar sesión en YouTube desde la app o leer cookies directo del navegador (`--cookies-from-browser`).
  ~~Subir el archivo de cookies por la API~~ **Reemplazado por `configuracion/spec.md` §3 y §4**: ahora la API sí recibe
  el archivo (`PUT /api/cookies`) y guarda su copia filtrada; sigue sin existir ninguna ruta que devuelva su contenido.
- Escribir en Last.fm (scrobbling, love, auth de usuario). Solo métodos de lectura con API key.
- Enviar recomendaciones a descargas o a la cola, o buscar el video exacto en YouTube para cada recomendación.
- Géneros para la pestaña Archivos (música local) y reescribir archivos ya exportados.
- Usar cookies en la búsqueda de "Poner nombres" (`search_youtube`) ni en el avatar del canal.

## 3. Requisitos funcionales

### Cookies (C)
- C1. `MUSICA_COOKIES` en `.env` (ruta del host; por ejemplo `~/.config/md-time/youtube-cookies.txt`). Sin variable:
  la app funciona como hoy.
- C2. Al arrancar y cuando cambia el archivo (mtime/tamaño), el backend valida: existe, es archivo regular, ≤ 1 MiB,
  formato Netscape legible con `http.cookiejar.MozillaCookieJar`, tiene cookies de `.youtube.com` de sesión
  (`SAPISID`/`__Secure-3PAPISID` o `LOGIN_INFO`) y no están vencidas por fecha.
- C3. Estados: `unset` (sin configurar), `active`, `invalid` (no se puede leer o mal formato o sin cookies de sesión),
  `expired` (vencidas por fecha) y `rejected` (YouTube las rechazó en una petición real; se limpia cuando cambia el archivo).
- C4. yt-dlp nunca recibe la ruta del usuario: cada `YoutubeDL` que usa cookies recibe una **copia temporal**
  (`<raíz>/tmp/cookies-<uuid>.txt`, permisos 0600), que se borra en `finally`. Así, el guardado que hace yt-dlp al
  salir cae sobre la copia y el original no cambia (y en Docker el original va montado `:ro`). Al arrancar se borran
  copias huérfanas `tmp/cookies-*.txt`.
- C5. Uso: solo en `analyze` y en la descarga (`download_item`). Modo ➡️ "solo si hace falta": primero sin cookies;
  si falla con `login_required` o `bot_check` y las cookies están `active`, se reintenta una vez con cookies
  (ver Q1). Las playlists privadas (`list=` que no responde sin sesión) siguen el mismo camino.
- C6. Nuevo `error_kind = login_required` (privado, edad, miembros, "Sign in"). Mensaje corto según el estado:
  sin cookies → "Este video pide iniciar sesión. Configura MUSICA_COOKIES (ver README)."; con cookies rechazadas o
  vencidas → "Las cookies de YouTube caducaron o fueron rechazadas. Exporta un cookies.txt nuevo.".
- C7. La detección de `rejected` usa un `logger` propio de yt-dlp (hoy `quiet` + `no_warnings`) que solo mira el
  texto de los avisos ("cookies are no longer valid", "rotated") y nunca los reenvía a nuestros logs.
- C8. UI: indicador en la barra de salud (o ajustes) con los 4 estados + `unset`, texto de ayuda y fecha de
  vencimiento más próxima (solo la fecha). Nunca muestra la ruta ni el nombre del archivo.

### Géneros y tags (G)
- G1. Fuente YouTube, sin red extra: al descargar se guardan además `track`, `artist`, `album`, `release_year`,
  `genre`/`genres` (SoundCloud y otros) y `categories` de `info` (capados) en `tracks.source_meta`.
- G2. Sin Last.fm (cambio 2026-12-18): no hay key, ni cliente, ni caché externa; solo datos de YouTube.
- G3. Consulta con el mejor par artista/título: campos de YouTube Music (`artist`+`track`) > artista/título editados
  por el usuario en la pista > título limpiado con el motor de `naming` (quita "(Official Video)", etc.).
- G4. Combinar: normalizar (NFKC, minúsculas, espacios, sinónimos: hip-hop/hiphop → hip hop, rnb → r&b...),
  filtrar basura (lista fija: music, video, official, lyrics, audio, hd, vevo, seen live, favorites, awesome...;
  nombres del artista, canal, álbum y título; URLs; < 2 o > 40 caracteres; tags de Last.fm con peso < 10),
  ponderar (track Last.fm 1.0, artista Last.fm 0.6, `genre` de YouTube 1.0, tags de YouTube 0.3, `categories` se ignora).
- G5. Un tag es **género** solo si está en un diccionario curado de géneros (`genres_data.py`, ~300 entradas).
  Géneros principales: hasta 3 con peso ≥ umbral. Tags: hasta 10 del resto (décadas, idioma, ánimo, país).
- G6. Se guarda en SQLite (§6). Si el usuario edita los géneros (editor), `genre_source = 'user'` y ninguna tanda los pisa.
- G7. Descargas nuevas: los géneros y tags de YouTube se calculan al guardar la pista.
- G8. Rellenar géneros (`POST /api/genres/fill`, cambio 2026-12-18): recalcula con `youtube_for_track` y lo guardado.
  Síncrono, sin red, sin hilo ni SSE. Por defecto solo pistas sin géneros; con `force`, todas; nunca `genre_source = 'user'`.
  Géneros y tags se guardan de forma atómica. Con `force`, si el cálculo sale vacío no se borran los géneros previos.
  Devuelve `{total, updated, without_genre}`.
- G9. Exportar desde la biblioteca escribe `genre` = géneros principales unidos con "; " ➡️ (Q4), en todos los
  formatos que ffmpeg admite (MP3 TCON, M4A/MP4 ©gen, FLAC/Ogg/Opus GENRE, MKV/WebM GENRE, WAV IGNR).
  Los tags no se escriben ➡️ (Q5). Exportar sigue siendo una codificación nueva a `exportados/`.

### Recomendaciones (R)
- R1. Ámbitos: una pista, un trabajo de descarga (incluye las playlists bajadas) y toda la biblioteca ➡️ (Q6).
- R2. Requiere Last.fm. Sin key, la pantalla explica cómo configurarla y no hace llamadas.
- R3. Semillas: la pista; en un trabajo o la biblioteca, hasta 20 semillas (artistas más repetidos, una pista
  por artista). Por semilla: `track.getSimilar` (limit 30); si no da nada, `artist.getSimilar` (limit 10).
- R4. Puntaje: suma de `match` × peso de la semilla; desempate por tags en común (con `track.getTopTags` solo de los
  30 mejores candidatos, en caché).
- R5. Excluir lo que ya tiene: artista+título plegados (`naming.fold`) que coinciden con una pista de la biblioteca
  (también por `source_meta.track`), y las semillas mismas.
- R6. Cada resultado muestra solo: título (o artista, si viene de `artist.getSimilar`), artista, motivo
  ("Parecida a «X» de Y", "Comparte: indie rock, shoegaze") y dos links: Last.fm (URL de la respuesta, solo host
  `last.fm`/`www.last.fm`) y búsqueda de YouTube construida por la app
  (`https://www.youtube.com/results?search_query=<artista título>`). Sin botón de descargar ni de encolar.
- R7. Se calcula como tanda en segundo plano (SSE `recommend`), cancelable; el resultado del último cálculo por
  ámbito se guarda 24 h y se puede "Actualizar".

## 4. Requisitos no funcionales

- NF1 Privacidad cookies: ni contenido ni ruta en respuestas, SSE, logs, `error`/`error_detail`, excepciones
  mostradas o archivos servidos. Los mensajes de yt-dlp se limpian reemplazando las rutas del original y de la copia.
- NF2 Privacidad Last.fm: solo salen artista, título (o artista) y la API key, por HTTPS a `ws.audioscrobbler.com`.
  Nunca rutas, nombres de archivo, nombre de usuario ni la lista completa de la biblioteca en una petición.
  La key nunca se devuelve ni se registra (las URLs con `api_key` se redactan antes de cualquier log o error).
- NF3 Red: el cliente de Last.fm usa `urllib`, timeout 10 s, sin redirecciones a otro host, respuesta ≤ 1 MiB, JSON
  validado y capado (textos ≤ 300, listas ≤ 100), dentro de `netguard.guard()`. User-Agent genérico `MD-Time/<versión>`
  (sin datos personales).
- NF4 Límites: ≤ 4 req/s a Last.fm, un solo hilo; caché obligatoria; backoff ante 29 y 5xx.
- NF5 Sin dependencias nuevas (stdlib + lo que ya trae `yt-dlp[default]`, incluido mutagen).
- NF6 Multiplataforma (Windows y Linux) y Docker con `cap_drop: ALL`, usuario 1000, puerto solo en 127.0.0.1.
- NF7 Las pruebas no llaman a YouTube ni a Last.fm reales.
- NF8 UI en español, estilo Ex-Aid, accesible (roles, foco, contraste), tooltips como el resto de la app.

## 5. Criterios de aceptación

- A1. Sin `MUSICA_COOKIES` ni `LASTFM_API_KEY`, todas las pruebas actuales pasan y la app se comporta igual.
- A2. Con un cookies.txt de prueba, tras analizar y descargar (yt-dlp falso o real sin red), el hash y el mtime del
  original no cambian y no queda ninguna `tmp/cookies-*.txt`.
- A3. Ninguna respuesta de la API, evento SSE ni línea de log (caplog) contiene el valor de una cookie, la ruta del
  archivo ni la API key, incluso con un archivo inválido, vencido o un error de yt-dlp que cite la ruta.
  Regla de valores: los de cookies de sesión/autenticación (nombre que contiene `SID`, `LOGIN_INFO` o `YNID`:
  SID, PSID, APISID, SAPISID, SIDCC, SIDTS…) se redactan **siempre**, sin importar la longitud; los demás, solo si
  miden ≥ 8 caracteres (valores como `1` o `TRUE` no son secretos y taparlos rompería los mensajes). Los valores solo
  viven en memoria y se descartan al cambiar, vaciarse o desaparecer el archivo. Mientras el archivo exista y se haya podido leer, sus valores se conservan aunque el estado sea `invalid` (mal formado o sin cookie de sesión); la caché solo se vacía si el archivo no existe, está vacío, supera el tamaño máximo o no se puede leer.
- A4. `GET /api/integrations` devuelve el estado correcto para: sin variable, archivo inexistente, formato inválido,
  sin cookies de sesión, vencidas y válidas; y `rejected` tras simular el aviso de yt-dlp.
- A5. Un `login_required` sin cookies muestra el mensaje que pide configurarlas; con cookies activas se reintenta una
  vez con cookies (prueba con descargador falso).
- A6. Con respuestas de Last.fm grabadas, una pista "Artista - Canción (Official Video)" queda con géneros esperados,
  sin "music", "video" ni el nombre del artista.
- A7. Sin key, una pista con `genre` de YouTube o tags que estén en el diccionario recibe esos géneros.
- A8. Un MP3, M4A, FLAC, Opus y MKV exportados tienen GENRE (ffprobe); el original sigue igual (hash).
- A9. La tanda de relleno: progreso por SSE, cancelar, se detiene con el error 29 y conserva lo hecho; repetirla no
  vuelve a llamar a Last.fm para lo que está en caché; no pisa géneros `user`.
- A10. Recomendaciones de una pista, un trabajo y la biblioteca: excluyen lo que ya tiene, muestran motivo y los dos
  links con `rel="noopener noreferrer"`, y no existe acción para descargar o encolar.
- A11. Links de Last.fm con otro host o esquema se descartan (prueba con respuesta manipulada).

## 6. Arquitectura y datos

### Módulos nuevos (backend/app)
- `cookies.py`: `CookieStatus` (lectura de `MUSICA_COOKIES`, validación, estado en memoria con mtime/tamaño),
  `temp_copy(tmp_root)` (context manager: copia 0600 y borra), `redact(text)` (quita rutas), `mark_rejected()`.
- `lastfm.py`: cliente de lectura (`top_tags_track`, `top_tags_artist`, `similar_track`, `similar_artist`,
  `track_info`), caché SQLite, errores tipados (`LastfmLimited`, `LastfmAuthError`, `LastfmNotFound`), transporte
  inyectable para pruebas.
- `genres.py`: normalización, sinónimos, basura, combinación y elección de principales (puro, sin red).
- `genres_data.py`: diccionario de géneros, sinónimos y lista de basura (datos, fácil de ampliar).
- `enricher.py`: tanda de géneros (patrón de `identify.Identifier`: hilo, estado, cancelar, SSE `genres`).
- `recommend.py`: semillas, consultas, puntaje, exclusión; tanda con SSE `recommend`.

### Cambios
- `downloads.py`: `_base_options()` no cambia; `analyze_url` y `download_item` aceptan `use_cookies` y, si vale,
  abren `cookies.temp_copy()` y pasan `cookiefile`; `logger` propio para avisos; `map_ytdlp_error` añade
  `login_required` y pasa los textos por `cookies.redact`; `DownloadResult` lleva `source_meta`.
- `jobs.py`: reintento con cookies (C5); `_store_track` guarda `source_meta` y los géneros de YouTube; al terminar
  un trabajo de descarga avisa al enriquecedor.
- `api.py`: endpoints §7; `analyze` con reintento con cookies; `TrackPatch` acepta `genres`.
- `exports.py` / `media.py`: `genre` en el metadata del export y en la lista de claves de `media.export`.
- `health.py`: sin cambios en `/api/health` (la info nueva va en `/api/integrations`).
- `db.py`: migración v8.
- `main.py`: `create_app(..., lastfm=None, cookies=None)` para inyectar dobles.

### Modelo de datos (PRAGMA user_version = 8)

```sql
-- tracks: columnas nuevas con ALTER TABLE ADD COLUMN, sin tocar filas
ALTER TABLE tracks ADD COLUMN source_meta  TEXT;  -- JSON: track, artist, album, release_year, genres, categories
ALTER TABLE tracks ADD COLUMN genres       TEXT;  -- JSON: ["indie rock", "shoegaze"] (principales, en orden)
ALTER TABLE tracks ADD COLUMN genre_source TEXT;  -- NULL | 'auto' | 'user'
ALTER TABLE tracks ADD COLUMN enriched_at  TEXT;  -- ISO UTC del último enriquecimiento con Last.fm (NULL = pendiente)

CREATE TABLE IF NOT EXISTS track_tags (
  track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  tag      TEXT NOT NULL,                 -- normalizado
  source   TEXT NOT NULL CHECK (source IN ('youtube','lastfm_track','lastfm_artist','user')),
  weight   REAL NOT NULL,                 -- 0..1
  is_genre INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (track_id, tag, source)
);

CREATE TABLE IF NOT EXISTS lastfm_cache (
  key        TEXT PRIMARY KEY,            -- método + parámetros plegados (sin api_key)
  status     TEXT NOT NULL,               -- 'ok' | 'not_found'
  payload    TEXT NOT NULL,               -- JSON ya validado y recortado
  fetched_at TEXT NOT NULL,
  expires_at TEXT NOT NULL                -- tags: 30 días; similares: 7 días; not_found: 7 días
);

CREATE TABLE IF NOT EXISTS recommendations (
  scope      TEXT PRIMARY KEY,            -- 'track:<id>' | 'job:<id>' | 'library'
  payload    TEXT NOT NULL,               -- JSON de la respuesta
  created_at TEXT NOT NULL
);
```
`tracks.tags` (crudas de YouTube) se conserva. Las pistas anteriores a v8 quedan con `genres` NULL y se rellenan
con la tanda. La migración no llama a la red.

## 7. Contrato de la API (adiciones; mismo formato de errores, mismas reglas de Origin/Content-Type)

- `GET /api/integrations` →
  `{"cookies": {"status": "unset|active|invalid|expired|rejected", "message": "...", "expires": "2027-03-01" | null,
  "mode": "fallback|always"}, "lastfm": {"status": "unset|configured|invalid|limited"}}`. Sin rutas ni keys.
- `GET /api/tracks` y `GET /api/tracks/{id}`: añaden `genres: string[]`, `tags: string[]` (normalizados, sin
  fuente) y `genre_source`. `PATCH /api/tracks/{id}` acepta `genres: string[] | null` (≤ 5, cada uno ≤ 40,
  sanitizado; `null` vuelve a `auto`).
- `POST /api/genres/fill` `{"track_ids": [...] | null, "force": false}` → 200 síncrono `{total, updated, without_genre}`,
  sin red ni SSE (cambio 2026-12-18); mismas validaciones de ids que el resto de la API. Se eliminan los estados y
  eventos de Last.fm (202, 409, cancelar, `genres`, `lastfm_missing`).
- `POST /api/recommendations` `{"scope": "track"|"job"|"library", "id": "..."|null, "refresh": false}` → 202 estado,
  o 200 con el resultado si está en caché y `refresh` es falso. 422 `lastfm_missing`; 404 si el id no existe.
- `GET /api/recommendations?scope=&id=` → `{"status", "progress", "items": [{"kind": "track"|"artist", "title",
  "artist", "reason", "shared_tags": [], "seed": {"title", "artist"}, "score", "lastfm_url", "youtube_url"}],
  "created_at"}`. `POST /api/recommendations/cancel`.
- SSE: eventos nuevos `genres` y `recommend` con el mismo cuerpo que los GET de estado.
- `error_kind` admite `login_required`.
- Ningún endpoint recibe rutas ni la key. ~~Ni contenido de cookies~~ **Reemplazado por `configuracion/spec.md` §3 y §4**:
  `PUT /api/cookies` recibe el archivo; ningún endpoint lo devuelve.

## 8. UI (estilo Ex-Aid)

- Barra de salud (`HealthBanner`) o un chip en la cabecera: "Cookies: activas / caducadas / inválidas / sin
  configurar" y "Last.fm: activo / sin key", con tooltip de ayuda y link a la sección del README.
- Cola: el error `login_required` usa el mensaje de C6 y una acción "Cómo configurar cookies" (abre ayuda, no sube nada).
- Biblioteca: chips de género en cada tarjeta, filtro por género, botón "Rellenar géneros" con barra de energía
  (`EnergyBar`) para el progreso y "Cancelar"; acción "Recomendar parecidas" en la selección y en la tarjeta.
- Editor: campo "Géneros" (chips editables, máx. 5) y "Tags" de solo lectura; marca "editado por ti" si `user`.
- Cola: en cada tarjeta de descarga terminada, "Recomendar parecidas" (ámbito `job`).
- Panel "Recomendaciones" (diálogo o pantalla lateral con `Dialog.svelte`): lista con título, artista, motivo y los
  links "Escuchar en YouTube" y "Ver en Last.fm" (`target="_blank" rel="noopener noreferrer"`, URL pasada por
  `safeHttpUrl`). Estados vacíos: sin key, sin resultados, límite alcanzado.

## 9. Seguridad (revisión de diseño con `security-review`)

Datos sensibles: el cookies.txt (equivale a una sesión de Google de la cuenta secundaria) y la API key.
- S1 Exposición por la API/estáticos: no hay endpoint que lea rutas; el archivo vive fuera de `MUSICA_DIR` y del
  repo; `StaticFiles` solo sirve `frontend/dist`. Regla: ningún payload incluye la ruta (ni el nombre).
- S2 Exposición por errores/logs: yt-dlp cita la ruta de `cookiefile` en errores de formato; `error_detail` guarda el
  mensaje original → todo texto de yt-dlp pasa por `cookies.redact`. `logger.exception` de `jobs.py` puede llevar
  la excepción: se redacta en `_fail_item` y en el manejador de excepciones del hilo. La key va en la query de
  Last.fm: `HTTPError`/`URLError` se convierten a errores propios sin URL.
- S3 Escritura del original: `cookiefile` siempre es la copia; en Docker `:ro`. Prueba de hash (A2).
- S4 Copias temporales: 0600, nombre aleatorio, dentro de `<raíz>/tmp`, borradas en `finally` y al arrancar. En
  Windows heredan los permisos de la carpeta del usuario (aceptado).
- S5 Permisos del original: aviso (no bloqueo) si en Linux es legible por grupo/otros.
- S6 Inyección/SSRF: las URLs de Last.fm son fijas (constante) y los parámetros van con `urlencode`; los links de
  respuesta solo se aceptan con esquema https y host de Last.fm; el link de YouTube lo arma la app. Sin redirección
  a otros hosts. Dentro de `netguard.guard()`.
- S7 XSS: Svelte escapa; no usar `{@html}` con datos de Last.fm (la `wiki`/`bio` de getInfo trae HTML: no se guarda).
- S8 CSRF: los POST nuevos pasan por el middleware de Origin y Content-Type existente.
- S9 Deserialización: solo `json.loads` con tamaño máximo; nada de pickle.
- S10 Docker: `LASTFM_API_KEY` por `environment` queda visible en `docker inspect` (aceptado en uso local; alternativa
  `secrets:` en Q9). Las cookies por un overlay `compose.cookies.yaml` con montaje `:ro` en `/run/secrets/youtube-cookies.txt`.
- S11 `.gitignore` ya tiene `cookies*.txt`; añadir lo mismo a `.dockerignore` (hoy no lo tiene: un `cookies.txt` en la
  raíz entraría al contexto de build, aunque el Dockerfile no lo copie).

No hay código todavía: no hay hallazgos de alta confianza; lo anterior son requisitos que el verificador debe comprobar.

## 10. Riesgos

- Baneo o bloqueo de la cuenta secundaria: YouTube puede marcarla por uso automatizado. Mitigación: modo "solo si
  hace falta", pausa existente tras `bot_check`, nunca cookies en búsquedas/avatares, aviso en README de usar una
  cuenta desechable.
- Rotación de cookies: si se exportan desde una ventana normal abierta, YouTube las invalida pronto. README: exportar
  desde una ventana privada y cerrarla. La app no guarda las rotadas (no escribe el original).
- Clientes de YouTube: con cookies yt-dlp usa otros clientes; algunos formatos pueden cambiar o pedir PO token.
- Last.fm: tags ruidosos o vacíos en música poco conocida; límites (error 29); la key puede suspenderse (26).
  Términos de Last.fm: respetar caché y atribución (link "Ver en Last.fm").
- Privacidad: Last.fm ve la IP del equipo y los artistas/títulos consultados (no la biblioteca completa de golpe,
  pero sí, a lo largo de la tanda, casi todos sus títulos). Se avisa en la UI antes de la primera tanda.
- Emparejamiento: títulos de YouTube mal limpiados dan tags de otra canción; mitigado con `autocorrect` y
  prioridad de campos de YouTube Music.
- Migración v8: columnas nuevas nulas; sin pérdida. Volver a una versión vieja ignora las columnas.

## 11. Supuestos

- La cuenta y el archivo de cookies los gestiona el usuario; la app solo lee.
- "Una playlist" = el trabajo de descarga que la bajó (la app no guarda playlists como entidad).
- No se reescriben exportaciones anteriores; GENRE aparece en las nuevas.
- El diccionario de géneros lo escribe el implementador a partir de una lista general (sin descargar nada).

## 12. Preguntas (resueltas el 2026-12-17: se aceptan las recomendaciones ➡️, salvo Q7 y Q10)

❓ **Q1 - Cuándo usar cookies**: ¿Solo si hace falta (primero sin cookies y, si pide sesión o hay `bot_check`,
reintento con cookies), en vez de usarlas siempre? Siempre es más simple y evita un intento fallido, pero expone más
la cuenta.
➡️ Solo si hace falta; con un ajuste "siempre" en `.env` (`MUSICA_COOKIES_MODE=always`).

❓ **Q2 - Botón "Probar cookies"**: ¿Omitirlo? Comprobar de verdad exige una petición autenticada (p. ej. la lista
"Ver más tarde") que usa la cuenta sin necesidad.
➡️ Omitirlo; el estado `rejected` se detecta en el uso real.

❓ **Q3 - Rellenar con YouTube lo viejo**: ¿La tanda NO vuelve a consultar YouTube para pistas viejas sin tags
(solo usa lo guardado + Last.fm)?
➡️ No consultar YouTube; menos riesgo de bloqueo.

❓ **Q4 - Formato de GENRE**: ¿Varios géneros unidos con "; " (p. ej. "Indie Rock; Shoegaze")? Alternativa: solo el
primero (máxima compatibilidad con reproductores viejos).
➡️ Varios con "; ", en formato Título.

❓ **Q5 - Tags en el archivo**: ¿No escribir tags (solo GENRE) en el archivo exportado? Los formatos no tienen un campo
estándar y el `comment` ya lo usa el canal.
➡️ No escribirlos; quedan en SQLite y en la UI.

❓ **Q6 - Ámbito "playlist"**: ¿Basta con "trabajo de descarga" (la playlist bajada) más pista y biblioteca, sin
recomendar desde un link de playlist pegado que no se descargó?
➡️ Sí.

❓ **Q7 - Recomendar artistas**: ¿Mostrar también artistas parecidos (de `artist.getSimilar`) cuando no hay pistas
similares? Para dar canciones de esos artistas haría falta `artist.getTopTracks`, que no está en la lista pedida.
➡️ **Decisión del usuario (cambia):** mostrar artistas parecidos **y** sus canciones populares con
`artist.getTopTracks` (solo lectura, con caché).

❓ **Q8 - Editar géneros**: ¿Añadir en el editor un campo de géneros editable que la tanda respeta?
➡️ Sí (máx. 5).

❓ **Q9 - Key en Docker**: ¿Pasar `LASTFM_API_KEY` como variable de entorno (visible en `docker inspect`) en lugar de
`secrets:`?
➡️ Variable de entorno; es local y es una key de solo lectura.

❓ **Q10 - Excluir también la música local**: ¿Excluir de las recomendaciones solo lo de la biblioteca (no lo de la
pestaña Archivos)?
➡️ **Decisión del usuario (cambia):** excluir lo que ya está en la biblioteca **y** en la música local (Archivos).

❓ **Q11 - Enriquecimiento automático**: ¿Consultar Last.fm automáticamente tras cada descarga (si hay key)?
➡️ Sí, en segundo plano y con la misma caché y pausas.
