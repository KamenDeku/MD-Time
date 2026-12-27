# Contrato: API y modelo de datos (aprobado 2026-12-12; la §11 manda sobre lo anterior)

Base: `http://127.0.0.1:8765/api`. Todo es JSON (UTF-8), salvo los archivos de medios y el SSE.
Las cookies de YouTube (opcionales: se suben desde Ajustes o con `MUSICA_COOKIES`) se describen en §4 (`/api/integrations`, `/api/cookies`, `login_required`) y en `.opencode/specs/generos-recomendaciones/spec.md`. Los archivos locales de la PC están en §12.

## 1. Arquitectura del backend (lo mínimo)

- Un proceso FastAPI. Un solo **hilo de trabajos** (`threading.Thread` + `queue.Queue`) ejecuta
  los trabajos de uno en uno, y los elementos de cada trabajo en orden. Sin Celery, Redis ni colas externas.
- El estado vive en SQLite (`sqlite3` de la librería estándar, sin ORM). El hilo escribe y la API lee.
- El hilo publica los eventos en un bus en memoria. Cada cliente SSE tiene su `asyncio.Queue`, y el hilo
  le pasa los eventos con `loop.call_soon_threadsafe`.
- Para el SSE se usa `fastapi.sse.EventSourceResponse`, que ya trae FastAPI 0.168. No hacen falta dependencias nuevas.
- yt-dlp se usa como librería (`yt_dlp.YoutubeDL`) y ffmpeg como subproceso, con una lista de
  argumentos (nunca `shell=True`) y `-nostdin`.
- Al arrancar, los trabajos que quedaron en estado `queued` o `running` pasan a `failed`, con el error `"interrumpido"`.

Archivos nuevos que se esperan (los decide quien implemente): `app/db.py`, `app/jobs.py` (hilo y bus),
`app/downloads.py`, `app/media.py` (ffmpeg), `app/safety.py` (URL, rutas y nombres), `app/api.py`.

## 2. Carpetas en disco

Hay una raíz de datos. Por defecto es `Path.home() / "Musica-app"`, y se cambia con la variable de entorno `MUSICA_DIR`.
Se construye con `pathlib`, así que sirve igual en Windows y en Linux. La API no permite cambiar carpetas:
no hay ningún endpoint que reciba rutas.

```
<raíz>/
  musica.db                    SQLite
  biblioteca/<track_id>/       una carpeta por pista, con nombre = id (no se usa el título)
    original.<ext>             archivo tal como lo bajó yt-dlp; nunca se modifica
    cover.jpg                  miniatura convertida a JPG (si hay)
    cover-user.jpg             portada que sube el usuario (fase 5)
    peaks.json                 onda precalculada (fase 5, se genera al pedirla)
  exportados/                  exportaciones antiguas (hasta v8); las nuevas van a la carpeta de música
  tmp/<job_id>/                trabajo en curso (.part, intermedios); se borra al terminar
```

- `tmp/` vive dentro de la raíz, así que mover el resultado a `biblioteca/` es un `os.replace` atómico dentro del mismo disco. Lo exportado va a la carpeta de música (`MUSICA_LOCAL`), que puede ser otro montaje: se copia a un temporal oculto `.mdtime-<32 hex>.exp` de la carpeta final y se publica sin pisar (`musicout.py`).
- En WSL, `Path.home()` es el home de Linux. Para ver los archivos desde Windows se usa `\\wsl$\...`, o bien se define
  `MUSICA_DIR=/mnt/c/Users/<usuario>/Music/musica` (es más lento, pero el Explorador de Windows lo ve directo).

## 3. Modelo de datos (SQLite)

```sql
CREATE TABLE tracks (
  id           TEXT PRIMARY KEY,          -- uuid4 hex
  source_url   TEXT NOT NULL,             -- webpage_url de yt-dlp
  extractor    TEXT NOT NULL,             -- 'youtube', 'soundcloud', ...
  source_id    TEXT NOT NULL,             -- id del sitio
  kind         TEXT NOT NULL CHECK (kind IN ('video','audio')),
  file_name    TEXT NOT NULL,             -- 'original.webm' (relativo a biblioteca/<id>/)
  container    TEXT NOT NULL,             -- 'mp4','mkv','webm','m4a','opus'...
  vcodec       TEXT,                      -- NULL si es audio
  acodec       TEXT,
  height       INTEGER,
  duration     REAL NOT NULL,             -- segundos
  title        TEXT NOT NULL,             -- metadatos editables
  artist       TEXT,
  album        TEXT,
  has_cover    INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,             -- ISO 8601 UTC
  channel      TEXT, channel_url TEXT, channel_avatar TEXT,  -- v2
  description  TEXT, tags TEXT,           -- v3: crudas de yt-dlp
  source_meta  TEXT,                      -- v8: JSON track/artist/album/release_year/genres/categories
  genres       TEXT,                      -- v8: JSON ["indie rock", ...] principales (máx. 3)
  genre_source TEXT,                      -- v8: NULL | 'auto' | 'user'
  enriched_at  TEXT,                      -- v8: reservado (se conserva; sin uso tras quitar Last.fm)
  UNIQUE (extractor, source_id, kind)
);

CREATE TABLE jobs (
  id          TEXT PRIMARY KEY,
  type        TEXT NOT NULL CHECK (type IN ('download','export')),
  status      TEXT NOT NULL,              -- queued|running|done|failed|cancelled
  params      TEXT NOT NULL,              -- JSON de la petición, ya validada
  created_at  TEXT NOT NULL,
  finished_at TEXT,
  error       TEXT,
  retry_of    TEXT,                       -- v7: id del trabajo raíz del que es reintento
  hidden      INTEGER NOT NULL DEFAULT 0  -- v7: 1 = quitado de la lista (solo historial)
);

CREATE TABLE job_items (
  id          INTEGER PRIMARY KEY,
  job_id      TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  position    INTEGER NOT NULL,           -- orden dentro del trabajo
  label       TEXT NOT NULL,              -- título que se muestra
  source_url  TEXT,                       -- descarga: URL del elemento
  track_id    TEXT REFERENCES tracks(id), -- descarga: pista creada; exportación: pista de origen
  format      TEXT,                       -- exportación: 'mp3', 'mp4', ...
  status      TEXT NOT NULL,              -- queued|running|done|skipped|failed|cancelled
  progress    REAL NOT NULL DEFAULT 0,    -- de 0 a 1
  output_name TEXT,                       -- exportación: ruta final (v9: relativa a la carpeta de música si output_in = 'musica'; si es NULL, en exportados/)
  error       TEXT,                       -- mensaje corto en español (sin ANSI)
  error_kind  TEXT NOT NULL DEFAULT 'other', -- bot_check|login_required|unavailable|forbidden|other
  error_detail TEXT,                      -- mensaje original limpio, plegado en «Detalles»
  dismissed   INTEGER NOT NULL DEFAULT 0  -- 1: el error ya se vio, no sale en «Con errores»
);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- valores JSON

CREATE TABLE track_tags (                -- v8: tags normalizados (máx. 10) y géneros
  track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  tag      TEXT NOT NULL,
  -- El CHECK conserva lastfm_track/lastfm_artist (filas heredadas): cambiarlo rehace la tabla.
  source   TEXT NOT NULL CHECK (source IN ('youtube','lastfm_track','lastfm_artist','user')),
  weight   REAL NOT NULL,                -- 0..1
  is_genre INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (track_id, tag, source)
);

CREATE TABLE recommendations (           -- v8: último resultado por ámbito (fase 6)
  scope TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL
);
```

- Duplicados: si ya existe `(extractor, source_id, kind)`, el elemento queda en `skipped` con su `track_id` y no se descarga otra vez.
- Cada pista guarda un solo archivo. Si se baja otra vez en otra calidad, el original no se reemplaza
  (para eso hay que borrar la pista; ver la decisión D4).
- El esquema se crea con `CREATE TABLE IF NOT EXISTS` al arrancar. `PRAGMA user_version = 8`: la versión 7 agrega `jobs.retry_of` y `jobs.hidden` (ver «Trabajos»); la versión 8 agrega las columnas `source_meta`, `genres`, `genre_source`, `enriched_at` de `tracks` y las tablas `track_tags` y `recommendations`, sin tocar las filas; una base v8 anterior que ya tenga `lastfm_cache` la conserva sin cambios (las nuevas no la crean); la versión 2 agrega `channel`, `channel_url` y `channel_avatar`
  (TEXT, pueden ser NULL) a `tracks` con `ALTER TABLE`, sin tocar las filas; la versión 5 agrega `dismissed` a `job_items` igual; la versión 6 agrega `error_kind` y `error_detail`.
- Los mensajes de error se guardan sin códigos ANSI y los antiguos se limpian/clasifican al leerlos. Las causas comunes se traducen a un mensaje corto:
  `bot_check` (verificación anti-bots de YouTube), `login_required` (el video pide iniciar sesión: edad, privado con acceso, miembros), `unavailable` (video no disponible/privado/eliminado) y `forbidden` (HTTP 403); el resto queda como `other`.

## 4. Endpoints

### Errores (formato común)

```json
{ "error": { "code": "invalid_url", "message": "Solo se aceptan links http o https." } }
```

| HTTP | code | cuándo |
|------|------|--------|
| 400 | `bad_host` | la respuesta de TrustedHostMiddleware, que ya existe (texto plano) |
| 403 | `bad_origin` | petición que cambia datos con un `Origin` ajeno (§7) |
| 415 | `bad_content_type` | POST, PUT o PATCH sin `application/json` (la subida de portada exige `image/*`), aunque el cuerpo vaya vacío (p. ej. `cancel`) |
| 411 | `length_required` | POST, PUT o PATCH con `Transfer-Encoding` (cuerpo sin `Content-Length`) |
| 422 | `invalid_request` | el cuerpo no cumple el esquema; `details` trae la lista de Pydantic |
| 422 | `invalid_url` | la URL no pasa la validación (§7) |
| 422 | `unsupported_url` | yt-dlp no reconoce la URL o el sitio exige DRM |
| 404 | `not_found` | la pista o el trabajo no existe |
| 409 | `conflict` | p. ej., exportar video desde una pista de audio, o cancelar un trabajo ya terminado |
| 502 | `extractor_error` | yt-dlp falló al analizar (red, sitio caído, video privado); `message` trae el motivo, recortado |

### Salud
`GET /health` (existe). Se le agrega `"js_runtime": "node 26.13.1" | null` y `"ejs": "0.9.0" | null` (§9).

### Analizar link
`POST /analyze`
```json
{ "url": "https://www.youtube.com/playlist?list=PL..." }
```
Respuesta 200 si es un video:
```json
{
  "kind": "video",
  "url": "https://www.youtube.com/watch?v=abc",
  "title": "Canción", "uploader": "Canal", "duration": 215.0,
  "channel_url": "https://www.youtube.com/channel/UC...", "channel_avatar": null,
  "thumbnail": "https://i.ytimg.com/...",
  "existing": { "video": null, "audio": "3f2a..." }
}
```
Si es una playlist:
```json
{
  "kind": "playlist",
  "title": "Mi lista", "uploader": "Canal", "channel_url": null, "channel_avatar": null,
  "count": 3, "truncated": false,
  "entries": [
    { "index": 1, "url": "https://www.youtube.com/watch?v=a1", "title": "Uno", "duration": 200.0,
      "thumbnail": "https://i.ytimg.com/...", "channel": "Canal", "channel_url": "https://www.youtube.com/channel/UC...",
      "available": true, "existing": { "video": null, "audio": null } },
    { "index": 2, "url": "https://www.youtube.com/watch?v=a2", "title": "[Private video]", "duration": null,
      "thumbnail": null, "channel": null, "channel_url": null,
      "available": false, "existing": { "video": null, "audio": null } }
  ]
}
```
- La playlist se analiza con `extract_flat: "in_playlist"` (rápido, sin abrir cada video) y se devuelve **por bloques de
  hasta 500** (§16). Sin `start`, es el primer bloque; si hay más, `truncated: true`.
- La calidad de video es fija (§10).
- Las imágenes de `analyze` (`thumbnail` y `channel_avatar`) son URL externas `http(s)` o `null` que el navegador
  carga directamente. Son solo una vista previa; no se guardan.
- `uploader` es el nombre del canal. En cada entrada de una lista, `thumbnail` es la miniatura más pequeña de al menos 120 px.
- `analyze` nunca consulta el canal aparte: `channel_avatar` solo viene si el link ya era un canal. Cada entrada de una
  lista trae `channel` y `channel_url` (o `null`); si el link es un canal, sus videos heredan los del canal.
- Si la URL es un video dentro de una lista (`watch?v=..&list=..`), se analiza solo el video (`noplaylist: true`).
  Para bajar la lista se pega el link de la playlist (ver la decisión D6).

### Avatar del canal
`POST /channels/avatar` `{ "url": "<channel_url>" }` → `{ "avatar": "https://..." | null }`
- La URL se valida como en §7 y la consulta usa netguard: solo los datos del canal (`playlist_items: "0"`), 6 s de espera de red.
- Caché por canal (memoria; los fallos no se repiten en 10 min) y, como máximo, 3 consultas a la vez. El resultado se
  guarda en las pistas con esa `channel_url`, que también sirven de caché entre reinicios.
- El navegador lo pide solo para las filas visibles, una vez por canal y con 3 peticiones a la vez.

### Descargar
`POST /downloads` → 202
```json
{
  "mode": "audio",                 // "audio" | "video"
  "items": [
    { "url": "https://www.youtube.com/watch?v=a1", "title": "Uno" },
    { "url": "https://www.youtube.com/watch?v=a3", "title": "Tres" }
  ]
}
```
```json
{ "job_id": "9c1e...", "status": "queued" }
```
- El cliente manda los elementos que eligió en las casillas, de 1 a 500. Cada `url` se valida otra vez en el servidor (§7).
- Cada elemento se procesa con su propia llamada a `YoutubeDL.download([url])`. Así, si uno falla, queda
  en `failed` con su mensaje y el trabajo sigue con el siguiente.
- Estado final del trabajo: `done` si al menos uno terminó en `done` o `skipped`; `failed` si fallaron todos;
  `cancelled` si se canceló.
- Para reintentar no hace falta reenviar la petición original: `POST /jobs/{id}/retry` la reconstruye en el servidor.
  El trabajo nuevo guarda `retry_of` = el raíz (el origen de su origen si ya era un reintento). Al migrar a v7 los
  reintentos antiguos se enlazan si cuadran (mismo tipo y parámetros, y todos sus elementos coinciden por URL o etiqueta
  con errores descartados de un trabajo anterior); si no, quedan sueltos.

### Trabajos (descargas y exportaciones)
- `GET /jobs?limit=50` → `[{ id, type, status, created_at, finished_at, total, done, failed, retry_of, retries }]`, del más
  reciente al más antiguo. Devuelve **un trabajo por descarga original** (los que tienen `retry_of` nulo y `hidden = 0`);
  `limit` cuenta trabajos raíz. `retries` lista los reintentos (de más antiguo a más reciente, sin anidar, con
  `retry_of` = id del raíz aunque se reintente un reintento), cada uno con sus propios `status/total/done/failed`.
  Los números del raíz son **combinados**: `total` = elementos del raíz; `done` = listos de toda la familia;
  `failed` = fallidos de la familia menos los elementos de los reintentos (cada elemento de un reintento sustituye a
  un error ya descartado del anterior); un error que salió bien en un reintento cuenta como listo. `status` combinado:
  `running`/`queued` si algún trabajo de la familia sigue activo; si no, `cancelled` si el último reintento se canceló,
  `done` si hay algo listo o no quedan errores, `failed` en otro caso. `finished_at` es el más tardío de la familia.
- `GET /jobs/{id}` (raíz o reintento, también ocultos) → `{ id, type, status, created_at, finished_at, total, done, failed,
  retry_of, retries: [] }` con los números **propios** de ese trabajo, más `items: [{ id, position, label, status, progress, track_id, format, output_name, error, error_kind, error_detail, dismissed }]`.
- `POST /jobs/{id}/cancel` → 202 `{ "status": "cancelling" }`. Si el trabajo ya terminó, devuelve 409.
  - Si el trabajo está `queued`, pasa directo a `cancelled`.
  - Si está `running`, se activa una bandera. El *progress hook* de yt-dlp lanza `yt_dlp.utils.DownloadCancelled`;
    en una exportación se hace `proc.terminate()` sobre ffmpeg. El elemento en curso y los pendientes quedan en `cancelled`,
    los que ya estaban en `done` se conservan y se borra `tmp/<job_id>/`.
- `POST /jobs/{id}/retry` → 202 `{ "job_id", "status": "queued" }`. Cuerpo opcional
  `{ "item_ids": [..] }`; si falta, todos los `failed`. Crea un trabajo nuevo del mismo tipo con esos elementos,
  tomando los datos de `jobs.params` y de `job_items` (`source_url`, `track_id`, `format`, `position`), sin subir de
  `MAX_JOB_ITEMS` ni saltarse la validación de URL. Vale para descargas, exportaciones de biblioteca y exportaciones
  locales; los lotes de FLAC y portadas devuelven 409. Un id de otro trabajo o sin error, 422.
- `POST /jobs/{id}/hide` → `{ "hidden": n }` (n = trabajos de la familia ocultados). Pone `hidden = 1` al raíz y a sus
  reintentos (el id puede ser el de cualquiera). 404 si no existe; **409** si algún trabajo de la familia sigue
  `queued`/`running`. Solo oculta historial: nunca borra pistas, archivos ni elementos.
- `POST /jobs/hide-finished` con `{ "before"?: ISO, "after"?: ISO }` → `{ "hidden": n }` (n = tarjetas ocultadas).
  Oculta los trabajos raíz ya terminados (y sus reintentos) con `after <= created_at < before`; sin fechas, todos.
  La UI usa ambas fechas para limpiar un día. Una familia con algún trabajo en curso no se oculta. Fecha inválida, 422.
- `POST /jobs/{id}/dismiss` → `{ "dismissed": n }` con `{ "item_ids": [..] }`. Marca esos errores como vistos
  (`dismissed = 1`) para que salgan del bloque «Con errores»; no borra ni cambia el estado del trabajo. Ids que no
  sean errores de ese trabajo, 422.

### Eventos de progreso (SSE)
`GET /events`: un solo flujo global, `text/event-stream`. El cliente filtra por `job_id`.

```
event: job
data: {"job_id":"9c1e","type":"download","status":"running","total":3,"done":1,"failed":0}

event: item
data: {"job_id":"9c1e","item_id":12,"position":2,"status":"running","stage":"downloading",
       "progress":0.42,"downloaded_bytes":4200000,"total_bytes":10000000,"speed":1250000,"eta":5}

event: item
data: {"job_id":"9c1e","item_id":12,"position":2,"status":"failed",
       "error":"El video ya no está disponible.","error_kind":"unavailable","error_detail":"Video unavailable"}

event: item
data: {"job_id":"9c1e","item_id":13,"position":3,"status":"done","track_id":"3f2a..."}
```
- `stage`: `waiting` (pausa antes de la siguiente descarga tras un aviso anti-bots, con `message`), `downloading`, `processing` (ffmpeg, merge o extracción en descarga), `measuring` (primera pasada de LUFS) o `encoding`.
- Tras un fallo `bot_check`, el hilo del trabajo espera una pausa creciente con tope (5 s, 10 s, 20 s, 40 s, 60 s, 60 s…) antes de la siguiente descarga; un éxito la reinicia. La pausa en sí no usa cookies.
- **Cookies (opcional).** Origen, por orden: 1) el archivo que el usuario subió desde Ajustes (la app guarda su propia copia, solo YouTube, en la carpeta privada: Docker `/config/privado/youtube-cookies.txt`, volumen `privado`; Linux `$XDG_CONFIG_HOME/md-time/privado/` o `~/.config/md-time/privado/`; Windows `%LOCALAPPDATA%\MD-Time\privado\`; `MUSICA_PRIVADO` lo cambia); 2) `MUSICA_COOKIES` (ruta de un `cookies.txt` Netscape de una cuenta secundaria), que la app nunca modifica ni borra. Un archivo de la app vencido o rechazado no pasa en silencio al de `MUSICA_COOKIES`: solo «Quitar» vuelve a él. Con cookies activas un `login_required` o `bot_check` se reintenta **una vez** con cookies (`MUSICA_COOKIES_MODE=always` las usa desde el primer intento). yt-dlp recibe solo una copia temporal 0600 en `tmp/cookies-<uuid>.txt`, borrada al terminar; el original nunca se modifica. Solo analizar y descargar las usan (no la búsqueda de «Poner nombres» ni los avatares). Ni la ruta, ni el nombre, ni el contenido salen en respuestas, eventos ni logs.
- `GET /api/integrations` → `{"cookies": {"status": "unset|active|invalid|expired|rejected", "message": "…", "expires": "AAAA-MM-DD"|null, "mode": "fallback|always", "source": "none|app|env", "can_save": true|false}}`. Sin rutas ni valores. `rejected` aparece cuando YouTube avisa que las cookies ya no valen y se limpia al cambiar el archivo. `can_save` es `false` si la carpeta privada no se puede usar (la app arranca igual).
- `PUT /api/cookies` con `Content-Type: application/octet-stream` (cuerpo = el `cookies.txt`, 1 a 1 048 576 bytes, sin nombre de archivo) → `200 {"cookies": {…}, "ignored": N}`. Solo se guardan `youtube.com` y sus subdominios (dominio exacto o terminado en `.youtube.com`); el resto se descarta en memoria y `ignored` cuenta cuántas. Exige una cookie de sesión vigente (`SAPISID`, `__Secure-3PAPISID` o `LOGIN_INFO`). Se escribe un archivo nuevo (temporal 0600 → validación → `os.replace`); si algo falla se conserva el anterior. Errores `422`: `cookies_invalid`, `cookies_no_session`, `cookies_expired`, `invalid_request` (más de 1 MiB); `500 cookies_not_saved` si falla el disco. Con otro tipo (`text/plain`, JSON, multipart) → `415`. Mensajes fijos: nunca citan una línea, un dominio ni una ruta.
- `DELETE /api/cookies` → `200 {"cookies": {…}}`, también si no había nada. Solo borra el archivo de la app, nunca el de `MUSICA_COOKIES`.
- `PUT` y `DELETE /api/cookies` exigen siempre un `Origin` propio: sin él, con otro o con `Origin: null` sin más, `403 bad_origin`; `Sec-Fetch-Site: same-origin` nunca lo sustituye. Única excepción: `Origin: null` **junto con** `Sec-Fetch-Site: same-origin` (Firefox lo manda desde la propia app y una web ajena no puede falsificar esa cabecera). El tipo de contenido se compara completo (lo anterior a `;`, sin distinguir mayúsculas): `application/octet-stream-x` → `415`; igual para portadas y JSON. Esas dos rutas y `GET /api/integrations` responden con `Cache-Control: no-store`. **No existe ninguna ruta que devuelva el contenido de las cookies.** Diseño y amenazas: `.opencode/specs/configuracion/spec.md` §3 y §4.
- `POST /api/folders/check` con `{}` (no recibe rutas; cualquier campo → `422`) → `200 {"docker": bool, "folders": [{"key": "data"|"music", "path": str|null, "exists", "readable", "writable", "count": int|null, "truncated"}]}`. `docker` es cierto si existe `MUSICA_DIR_ANFITRION`; `path` sale de `MUSICA_DIR_ANFITRION` y `MUSICA_LOCAL_ANFITRION` (solo texto, nunca se abre) o, sin Docker, es la ruta real. Datos: crea y borra un temporal; música: solo consulta el permiso y recorre como `GET /api/local`, sin escribir. Una comprobación a la vez: si ya hay otra en marcha no se espera y responde `409 folders_busy` («Ya se están comprobando tus carpetas. Espera un momento y vuelve a intentarlo.»); el candado se suelta siempre. Mismas defensas que el resto de POST y `Cache-Control: no-store`.
- `POST /api/analyze` responde `403 login_required` si el video pide sesión y no hubo cookies que lo resolvieran (mensaje según el estado: configurarlas o exportar unas nuevas).
- `progress` en una descarga sale de `downloaded_bytes / (total_bytes or total_bytes_estimate)`. En ffmpeg sale de `-progress pipe:1`
  (`out_time_us` dividido entre la duración del recorte). Si no se conoce, se envía `null` (barra indeterminada).
- Se envía como máximo un evento `item` de progreso cada 250 ms por elemento. Los cambios de estado se envían siempre.
- Al conectarse, el cliente recibe primero un `job` por cada trabajo activo (estado actual). Cada 15 s se manda un comentario
  `: ping` para mantener la conexión. No se usa `Last-Event-ID`: si se reconecta, el cliente vuelve a pedir `GET /jobs/{id}`.

### Biblioteca
- `GET /tracks?q=texto&kind=audio` → `[{ id, title, artist, album, kind, duration, container, height, has_cover, created_at,
  channel, channel_url, channel_avatar, genres, tags, genre_source }]`. Los tres del canal pueden ser `null` (pistas anteriores);
  `genres` son los principales (máx. 3, normalizados), `tags` los normalizados del resto (máx. 10, sin fuente) y
  `genre_source` es `null`, `"auto"` o `"user"`. `GET /jobs/{id}` trae los mismos campos del canal, tomados de su pista.
- `GET /tracks/{id}` → lo mismo, más `vcodec`, `acodec`, `source_url` y `has_user_cover`.
- `PATCH /tracks/{id}` → `{ "title": "...", "artist": "...", "album": "...", "genres": ["..."] | null }` (todos opcionales).
  Una lista de `genres` (máx. 5, cada uno ≤ 40 caracteres, normalizado) deja `genre_source = "user"`; `null` lo vuelve a `"auto"`
  y recalcula los géneros con lo guardado de la pista (`source_meta` y `tags`, mismas exclusiones que al descargar); sin datos quedan
  vacíos. Conserva los tags de fuentes distintas de `youtube` (p. ej. `user`). Valores inválidos o más de 5 → 422 `invalid_request`. Solo cambia la base de datos;
  el archivo original no se toca.
- `POST /genres/fill` `{ "track_ids": [...] | null, "force": false }` → 200 `{ "total": ..., "updated": ..., "without_genre": ... }`.
  Síncrono y local: recalcula géneros y tags con `youtube_for_track` y lo guardado (`source_meta`, `tags`, título, artista,
  álbum, canal), sin red. Sin `track_ids`, por defecto solo pistas sin géneros; con `force`, todas; nunca toca
  `genre_source = "user"`. Con `force`, si el cálculo sale vacío no borra los géneros previos. Géneros y tags se guardan
  de forma atómica; no escribe si la pista se volvió `user` o desapareció durante el cálculo (no cuenta en `updated`)
  ni si géneros y tags no cambiaron. `total` = pistas procesadas, `updated` = cuántas cambiaron géneros o tags, `without_genre` = cuántas
  quedaron sin géneros. Ids mal formados o inexistentes → 404 `not_found`; cuerpo inválido o campo de más → 422.
### Recomendaciones (fase 6, solo YouTube)
Música parecida a una pista, a una descarga o a toda la biblioteca. Solo se **muestra** con un link para escucharla: no crea
trabajos, no encola ni descarga nada. Sale del Mix de YouTube (`watch?v=<id>&list=RD<id>`) leído con yt-dlp (`extract_flat`,
máx. 25 entradas, tiempo máximo, sin cookies, dentro de `netguard`); sin API ni key.
- `POST /recommendations` `{ "scope": "track"|"job"|"library", "id": "..."|null, "refresh": false }` → 202 con el estado, o 200 con el
  resultado si hay uno completo de menos de 24 h y `refresh` es falso. 404 si la pista o el trabajo no existen; 422 `no_seeds` si no hay
  ninguna pista de YouTube de la que partir; 422 si `library` trae `id`; 409 `conflict` si ya hay una tanda en marcha.
- `GET /recommendations?scope=&id=` → estado de esa tanda si corre; si no, lo último guardado (24 h) o `{"status": "idle"}`.
  `POST /recommendations/cancel` → 202 con el estado.
- Estado: `{ operation_id, scope, id, status: idle|running|done|cancelled|limited|failed, done, total, progress, message, created_at,
  items: [{ kind: "track", title, artist, reason, seed: {title, artist}, score, youtube_url, duration }] }`. SSE `recommend` con el mismo cuerpo.
- Semillas: la pista, o hasta 20 de un trabajo/la biblioteca (variadas por artista; solo pistas de YouTube); una lectura por semilla con
  pausa de ≥ 1 s. Puntaje: cuántas semillas la recomiendan y en qué posición. Se excluyen las semillas, lo que ya está en la biblioteca y
  en la música local (por id de video y por artista+título plegados, sin «(Official Video)» y similares), duplicados, privados, en directo y
  duraciones fuera de 30 s–20 min. Máx. 2 por artista y 30 en total. `youtube_url` la arma la app con el id validado.
- Si YouTube limita o pide sesión, la tanda termina en `limited` con lo ya leído; si fallan algunas semillas, `done` con `message`.
  Un resultado `limited` o `failed` se guarda pero no se sirve como caché completa. Lo cancelado no se guarda.

- `DELETE /tracks/{id}` → 204. Borra la fila y la carpeta `biblioteca/<id>/`; no toca `exportados/` (ver la decisión D4).
- `GET /tracks/{id}/media` → el original, con soporte de `Range` (`FileResponse`) para `<audio>`, `<video>` y wavesurfer.
- `GET /tracks/{id}/cover` → JPG (si hay `cover-user.jpg`, se sirve esa) o 404.
- `PUT /tracks/{id}/cover` (fase 5): el cuerpo son los bytes de la imagen (`Content-Type: image/jpeg`, `image/png` o
  `image/webp`; sin multipart, para no sumar dependencias). Hasta 5 MB y 4096×4096, validada por sus bytes mágicos y
  convertida con ffmpeg a `cover-user.jpg` de 1000 px como máximo. `DELETE /tracks/{id}/cover` quita la del usuario.
  Ambos devuelven el detalle de la pista. `GET .../cover` responde con `Cache-Control: no-cache`.
- `GET /tracks/{id}/peaks` (fase 5) → `{ "duration": 215.0, "peaks": [0.01, 0.4, ...] }`, unas 2000 muestras. ffmpeg decodifica
  a PCM mono de 8 kHz por `pipe:1` y se toma el máximo de cada bloque. Se guarda en `peaks.json`. Así wavesurfer no tiene que decodificar videos largos.
  Los valores van de 0 a 1. Si ffmpeg no puede leer el audio, 409 `conflict`.

### Exportar
`POST /exports` → 202 `{ "job_id": "...", "status": "queued" }`
```json
{
  "tracks": [
    {
      "track_id": "3f2a...",
      "trim": { "start": 12.5, "end": 190.0 },            // opcional; en segundos, 0 ≤ start < end ≤ duration
      "metadata": { "title": "Uno", "artist": "X", "album": "Y", "genre": "J-Pop; R&B" },  // opcional; si falta, usa la de la pista (genre, de tracks.genres)
      "file_name": "X - Uno"                               // opcional; sin extensión; se sanea
    }
  ],
  "formats": ["mp3", "flac", "mp4"],
  "loudness": { "enabled": true, "target_lufs": -14.0, "true_peak": -1.0 },
  "cover": true
}
```
- `formats`: `mp3`, `m4a`, `opus`, `ogg`, `flac`, `wav`, `mp4`, `mkv`, `webm`; como máximo 500 parejas (pista, formato).
  Sin `loudness` (o con `enabled: false`) no se toca el volumen. `cover` es `true` si se omite.
  En `metadata`, cada campo que falte toma el de la pista. `genre` sale de `tracks.genres`: los géneros unidos con `"; "` en formato Título (p. ej. `J-Pop; R&B; EDM`); sin géneros no se escribe ninguno, y un `genre` explícito en la petición gana. Los tags no se escriben en el archivo.
- Un elemento por cada pareja (pista, formato). Pedir un formato de video para una pista `audio` devuelve 409 antes de crear el trabajo.
- `target_lufs` va de -30 a -5 y `true_peak` de -9 a 0. Los valores por defecto salen de `settings` (`-14` y `-1`).
- Nombre de salida: `file_name`, o `"<artista> - <título>"` (o solo `<título>`) saneado (§7), más la extensión. Si el nombre ya
  existe, se agrega ` (2)`, ` (3)`, etc. Se escribe en `tmp/` y después se copia a la carpeta de música y se publica sin pisar nada (`musicout.publish`). v9: tabla `music_exports(track_id, rel, item_id)` registra de qué descarga viene cada archivo; `GET /files` lista música propia y descargas, y oculta la descarga mientras exista su exportada.
- Varias pistas en una sola petición sirve para exportar en lote (por ejemplo, igualar el volumen de toda la biblioteca a MP3).

### Ajustes
- `GET /settings` → `{ "data_dir": "C:\\Users\\...\\Musica-app", "default_mode": "audio", "target_lufs": -14.0, "true_peak": -1.0 }`.
- `PATCH /settings` → solo cambia `default_mode`, `target_lufs` y `true_peak`, y devuelve lo mismo que el GET. `data_dir` es de solo lectura.

## 5. Descarga: opciones de yt-dlp

Opciones comunes, fijadas en el servidor (el cliente nunca manda opciones de yt-dlp):
```python
{
  "outtmpl": {"default": str(tmp / f"{item_id}.%(ext)s")},   # nombre por id, nunca por título
  "noplaylist": True, "quiet": True, "no_color": True, "noprogress": True,
  "progress_hooks": [hook], "postprocessor_hooks": [pp_hook],
  "js_runtimes": {"node": {}},                                 # §9
  "writethumbnail": True, "postprocessors": [],                # la miniatura la convierte el servidor
  "postprocessor_args": {"ffmpeg_i": [...]},                   # whitelists de protocolo y demuxer (§11)
  "proxy": "", "extract_flat": "in_playlist", "playlist_items": "1",
  "hls_prefer_native": True, "skip_unavailable_fragments": False, "concurrent_fragment_downloads": 1,
  "retries": 3, "fragment_retries": 3,
  "max_filesize": 8 * 1024**3,
}
```
| modo | format (solo protocolos http, https, m3u8 y dash) | después |
|------|--------|---------|
| audio | `ba/b` | el servidor extrae el audio **sin recodificar** (`-map 0:a:0 -c copy`): `.opus`, `.m4a`, `.mp3`, `.ogg` o `.flac` según el códec |
| video | `bv*+ba/b` con `format_sort: ["res:720",...]` (§10) | merge sin recodificar, `merge_output_format: "mp4/mkv"` |

- Antes de bajar se rechazan playlists, directos y duraciones de más de 12 h, y se exige espacio libre
  (2 GiB más el tamaño estimado). Durante la descarga se corta al pasar de 8 GiB, haya o no `Content-Length`.
  El elemento se baja con el mismo `info` que se validó. Al arrancar se vacía `tmp/`.
- La descarga nunca recodifica; solo une las pistas o cambia el contenedor. Al terminar, `ffprobe` (o el `info_dict`) llena `container`,
  `vcodec`, `acodec`, `height` y `duration`, y el archivo se mueve a `biblioteca/<track_id>/original.<ext>`.
- Metadatos iniciales: `title`; `artist` = `artist` o `creator`, y si no hay, `uploader` o `channel`; `album` = `album` o NULL.
- El navegador reproduce MP4 (H.264/AV1/VP9), WebM y Opus. MKV funciona en Chrome y Edge, pero no está garantizado (ver la decisión D3).

## 6. Exportación (fase 3)

Regla de la spec: **una sola codificación desde el original**. Cada formato se genera por separado desde `original.*`.

### Qué se copia y qué se recodifica
| situación | audio | video |
|-----------|-------|-------|
| solo cambian metadatos o portada, mismo códec y el contenedor lo admite | copia (`-c:a copy`) | copia (`-c:v copy`) |
| volumen LUFS activado | se recodifica | copia, si no hay recorte y el contenedor admite el códec |
| hay recorte | se recodifica (corte exacto) | **se recodifica** (corte exacto; ver la decisión D2) |
| el contenedor de destino no admite el códec de origen | se recodifica | se recodifica |

Contenedor de destino → códecs que se pueden copiar:
- `mp4`: video h264, hevc, av1 o vp9; audio aac, mp3 u opus.
- `mkv`: cualquiera.
- `webm`: video vp8, vp9 o av1; audio opus o vorbis.
- `m4a`: aac. `opus`: opus. `ogg`: vorbis u opus. `mp3`: mp3. `flac`: flac. `wav`: pcm.

### Códecs al recodificar (con ffmpeg 7.1)
| formato | audio | video |
|---------|-------|-------|
| mp3 | `libmp3lame -q:a 0` (V0) | – |
| m4a | `aac -b:a 256k` | – |
| opus | `libopus -b:a 160k`, `-ar 48000` | – |
| ogg | `libvorbis -q:a 6` | – |
| flac | `flac -compression_level 5` | – |
| wav | `pcm_s16le` | – |
| mp4 | `aac -b:a 192k` | `libx264 -crf 20 -preset medium -pix_fmt yuv420p`, `-movflags +faststart` |
| mkv | `aac -b:a 192k` | `libx264 -crf 20 -preset medium` |
| webm | `libopus -b:a 160k` | `libvpx-vp9 -crf 32 -b:v 0 -row-mt 1` (lento) |

### Recorte
`-ss <start> -to <end>` como opciones de entrada, con decimales (milisegundos). Como siempre se recodifica cuando hay recorte, el corte es exacto.

### Volumen (LUFS en dos pasadas)
1. Medición sobre el tramo recortado: `-af loudnorm=I=<T>:TP=<TP>:LRA=11:print_format=json -f null -`. Se lee el JSON de stderr
   (`input_i`, `input_tp`, `input_lra`, `input_thresh`, `target_offset`). Se mide una sola vez por pista y recorte, y se reutiliza para todos los formatos.
2. Codificación: `loudnorm=I=..:TP=..:LRA=11:measured_I=..:measured_TP=..:measured_LRA=..:measured_thresh=..:offset=..:linear=true`,
   y después `aresample=<frecuencia de origen>` (opus: 48000). loudnorm sube la salida a 192 kHz, así que esto es obligatorio.
- Criterio de la fase 3: si se vuelve a medir la salida, debe dar `target ± 1 LU`.

### Metadatos y portada
- `-map_metadata -1 -map_chapters -1` (se quita lo heredado) y `-metadata title=.. artist=.. album=..`. Cada valor va como su propio
  elemento de la lista de argumentos.
- Portada (si `cover` y la pista tiene una): mp3, m4a, mp4 y flac llevan un segundo input `-map 1 -c:v mjpeg -disposition:v:0 attached_pic`.
  En mkv va como adjunto (`-attach cover.jpg -metadata:s:t mimetype=image/jpeg`). En opus y ogg se agrega después con `mutagen`
  (`METADATA_BLOCK_PICTURE`); `mutagen` ya viene con `yt-dlp[default]`. wav y webm van sin portada.

## 7. Seguridad

- **Host**: `TrustedHostMiddleware` con `localhost` y `127.0.0.1` (ya existe), y el servidor escucha solo en `127.0.0.1`.
- **Origin (CSRF)**: Host no basta, porque una página web abierta en el navegador puede hacer un POST a `127.0.0.1:8765`.
  Para POST, PUT, PATCH y DELETE: si el encabezado `Origin` existe y no está en `{http://127.0.0.1:8765, http://localhost:8765,
  http://127.0.0.1:5173, http://localhost:5173}` → 403. Además, el cuerpo tiene que ser `application/json` (salvo la subida de portada, que va como
  `image/jpeg|png|webp` y además exige el Origin). No se agrega `CORSMiddleware`. Se acepta además cualquier petición con `Sec-Fetch-Site: same-origin`.
- **URL** (`analyze`, y cada elemento de `downloads`): `urllib.parse.urlsplit`, esquema `http` o `https`, host presente, como máximo 2048
  caracteres y sin usuario ni contraseña. Se rechaza un host que sea `localhost` o una IP literal de loopback, privada, link-local o
  reservada (`ipaddress`), incluidas las formas numéricas alternativas y `localhost.`. La URL se pasa a yt-dlp como dato, nunca en una línea de comandos.
- **Al conectar** (`app/netguard.py`): todo lo que yt-dlp conecte (redirecciones, DNS y fragmentos incluidos) tiene que ir a una IP
  pública, y no puede lanzar programas con URLs de red. Solo afecta al hilo de yt-dlp. Por eso no se usan proxies ni `curl_cffi`.
- **Frontend**: de yt-dlp solo pasan URLs `http(s)`, y el HTML se sirve con `Content-Security-Policy`.
- **Rutas**: la API nunca recibe rutas, solo ids. Cada ruta se arma como `root / "biblioteca" / track_id / file_name`, con
  `track_id` validado como hex de 32 caracteres. Antes de abrir o borrar se comprueba `resolved.is_relative_to(root.resolve())`.
- **Nombres de archivo** (exportados): normalizar a NFC y quitar caracteres de control y `<>:"/\|?*`. Los espacios y puntos del final se quitan.
  Si el nombre (sin extensión) es reservado en Windows (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), se le antepone `_`.
  Como máximo 120 caracteres y 200 bytes UTF-8. También se quitan los caracteres de formato
  (bidi) y son reservados `COM¹²³` y `LPT¹²³`. Si queda vacío, se usa `"sin titulo"`. La misma regla en Windows y en Linux.
- **Metadatos**: como máximo 300 caracteres, sin caracteres de control.
- **Tamaños**: cuerpo JSON de 1 MB como máximo, portada de 5 MB como máximo y 500 elementos por trabajo como máximo.
- **Subprocesos**: lista de argumentos, `-nostdin`, sin shell. Las entradas de ffmpeg son siempre rutas del servidor.

## 8. Fases que usan cada parte

- Fase 2: §2, §3, `analyze`, `downloads`, `jobs`, `events`, `tracks` (GET, PATCH, DELETE, media, cover), §5, §7 y §9.
- Fase 3: `exports` y §6. Fase 4: UI sobre lo de la fase 2. Fase 5: `peaks`, `PUT cover` y la UI del editor.

## 9. yt-dlp actual y YouTube

Revisado en el venv: `yt-dlp 2026.12.12`, `yt-dlp-ejs 0.9.0` (incluido en `yt-dlp[default]`) y `mutagen`.
- Para YouTube, yt-dlp necesita un **motor JavaScript externo** que resuelva los retos de firma y `n`. Sin motor,
  se pierden formatos o falla la descarga.
- Solo **Deno** está activado por defecto. Para usar **Node** hay que pasar `js_runtimes={"node": {}}`. Si también
  está Deno, igual se usa Node porque Deno no está en el dict. Se puede dar una ruta: `{"node": {"path": "..."}}`.
- Versión mínima de Node: **22.0.0** (`NodeJsRuntime.MIN_SUPPORTED_VERSION`). En WSL está `v26.13.1`; en Windows falta comprobarlo.
- Los scripts de resolución vienen en el paquete `yt-dlp-ejs`, que debe coincidir con la versión que fija `yt-dlp[default]`. No hace falta
  `remote_components` (que descargaría código de GitHub o npm); se deja vacío.
- ffmpeg y ffprobe son necesarios para unir video y audio y para convertir la miniatura. `/health` debe avisar si no están.
- `/health` agrega `js_runtime` (se obtiene de `NodeJsRuntime` o ejecutando `node --version`, marcando si es menor que 22) y `ejs`
  (`importlib.metadata.version("yt-dlp-ejs")`). La UI muestra una advertencia si falta alguno.
- Cuando YouTube cambie, la solución es actualizar `yt-dlp[default]` en `requirements.txt` (así sube también `yt-dlp-ejs`).

## 10. Decisiones confirmadas
- D1: por defecto `~/Musica-app`; `MUSICA_DIR` lo cambia. `start.sh` y `start.ps1` leen un `.env` opcional (ignorado por git).
- D2: corte exacto. D3: priorizar MP4 (H.264 + AAC). D4: se puede borrar, con confirmación.
- D5: duplicado se omite. D6: en `watch?v=..&list=..` la UI pregunta video o lista
  (`analyze` acepta `"playlist": true`). D7: una descarga a la vez. D8: calidad fija.
- **Calidad de video fija: 720p; si no hay, 480p.** No hay selector: se quitan `quality`,
  `default_quality` y la elección de `heights`. `format: "bv*+ba/b"`,
  `format_sort: ["res:720","vcodec:h264","acodec:aac"]` (sin 720 toma 480 o menor; si solo hay
  calidades mayores, la más baja). La exportación de video no supera 720p.

## 11. Protección contra archivos maliciosos (obligatoria, fase 2)
Ningún archivo entra a `biblioteca/` sin pasar esto, todo sobre `tmp/`:
1. Extensión final en lista permitida (mp4, mkv, webm, m4a, mp3, opus, ogg, flac, wav; miniatura jpg/png/webp).
   Nada ejecutable. En yt-dlp no se usan `exec`, descargadores externos, `remote_components`,
   archivos de configuración ni plugins externos (`YTDLP_NO_PLUGINS=1`).
2. `ffprobe` (con `-format_whitelist`) debe reconocer el contenedor que corresponde a la extensión, con al menos una pista de audio (y video en modo video).
   Si es playlist HLS/DASH suelta, HTML, texto o ejecutable: se borra y el elemento queda `failed`.
3. Se reempaqueta con ffmpeg sin recodificar (`-map 0:V:0 -map 0:a:0 -map_metadata -1 -map_chapters -1`):
   se descartan adjuntos, subtítulos y pistas de datos.
4. Todo ffmpeg/ffprobe sobre archivos usa `-protocol_whitelist file,pipe`.
5. La miniatura (máximo 4096×4096) se vuelve a codificar a JPG de hasta 1280 px de ancho; si falla, se descarta.
6. Archivos sin permiso de ejecución (0644), tamaño máximo 8 GiB y duración máxima 12 h.
7. Se mantiene `yt-dlp` actualizado; la validación de URL de §7 rechaza `file:`, localhost e IP privadas.
No es un antivirus. En carpetas de Windows, Defender analiza además los archivos.

## 12. Música local (fase 6)

Carpeta fijada en el servidor: `MUSICA_LOCAL`, por defecto `~/Music`. La API solo recibe ids
(`sha256` de la ruta relativa, 32 hex). Los originales solo se leen (en Docker, montaje `:ro`).

- **Recorrido**: subcarpetas hasta 16 niveles, como máximo 2000 archivos y 20 000 entradas
  (`truncated: true` si se corta). Extensiones de §11.1 (audio y video). Se saltan los ocultos,
  **todos** los enlaces simbólicos y junctions, y `biblioteca/`, `exportados/` y `tmp/` de cualquier
  carpeta que tenga `musica.db`. La ruta se vuelve a comprobar al medir y al exportar.
- `GET /local` → `{ "folder": "...", "exists": true, "truncated": false, "files": [{ "id", "name",
  "folder", "ext", "size" }] }`. `folder` de cada archivo es relativo (vacío en la raíz).
- `POST /local/{id}/loudness` `{}` → `{ "lufs": -18.3 }` (`null` si es silencio). Una medición a la
  vez, en caché mientras el archivo no cambie. 404 si no existe; 409 si no se puede leer.
- `POST /local/exports` → 202 `{ "job_id", "status" }`
  `{ "files": ["id", ...], "format": "keep", "target_lufs": -14 }`. De 1 a 500 ids (la UI manda
  varios trabajos si hay más). `format`: `keep` o uno de §4. `target_lufs` y el pico salen de
  `settings` si faltan. Es un trabajo `export` de la cola: mismo progreso, cancelación y errores
  por elemento. `label` es la ruta relativa y `output_name` la ruta dentro de la carpeta de música.
- **Archivos no confiables**: cada uno pasa `inspect_media` (§11.2) y todo ffmpeg/ffprobe usa las
  listas de protocolos y demuxers de §11. La portada incrustada se recodifica a JPG.
- **Salida**: junto al original (`<subcarpetas>/<nombre>.<ext>` de la carpeta de música, las mismas que ya existen y sin seguir enlaces) y sin pisar nada: ` (2)`, ` (3)`…
  Se conservan etiquetas, capítulos y portada (no en WAV ni WebM). Volumen en dos pasadas (§6);
  el audio se recodifica (ALAC sigue sin pérdida). El video no se reduce a 720p: se copia si el
  formato no cambia o el contenedor lo admite. Solo la primera pista de video y de audio.

## 13. Formato de nombres (reglas)

`reglas.json` y `GET`/`PUT /rules` llevan `formato` (por defecto `"{titulo} - {origen}"`).

- **Variables**: `{titulo}`, `{origen}`, `{canal}`, `{artista}`, `{playlist}`, `{n}` (número de
  pista con dos cifras; hoy ningún endpoint lo conoce y sale vacío).
- **Validación** (se recortan los espacios de los extremos): máximo 120 caracteres; `{titulo}`
  obligatorio; sin variables desconocidas ni llaves sueltas; fuera de las variables no se admiten
  `<>:"/\|?*`, caracteres de control o invisibles, ni punto al principio o al final. Cualquier
  separador vale. Un `formato` no válido da 422 en `PUT /rules`; en el archivo, aviso y
  reglas de fábrica sin sobrescribirlo.
- **Variable vacía**: se quita con su separador; un paréntesis o corchete cuyas variables estén
  todas vacías se quita entero. La marca de copia (` (1)`) queda al final.
- **Sin repetidos**: si el título ya lleva junto a su lugar el origen (o un alias seguro), el canal
  o el artista que el formato va a poner, se quita antes de armar el nombre.
- `POST /rules/preview` `{ "formato": "..." }` → `{ "error": null, "examples": [{ "label", "name" }] }`.
  Con formato no válido, `error` trae el motivo y `examples` va vacío. Si no hay nada entre dos
  variables, añade `warning` (aviso, no impide guardar). No guarda nada.
- `POST /names/propose` y `POST /names/analyze` devuelven los nombres con ese formato.

## 14. Ver todas las reglas y sugerencias

`reglas.json` lleva además `ignoradas` (lista de nombres, por defecto vacía: los archivos viejos se
leen igual). `GET`/`PUT /rules` la incluyen.

- `GET /rules` (y toda respuesta con las reglas) trae `rules`, `warning` y `entries`, que sustituye
  a `known`: por cada grupo (`riders`, `sentai`, `hololive`, `origenes`) la lista completa de
  `{ "nombre", "alias", "fabrica", "propias" }`. `alias` son los de fábrica; `propias`, las
  posiciones en `rules[grupo]` de lo que puso el usuario (`fabrica: false` = regla suya).
- `GET /rules/suggestions` → `{ "suggestions": [{ "nombre", "alias", "grupo", "regla",
  "posible_origen", "archivos", "ejemplos" }] }`. Lee los nombres de la carpeta de música (no cambia
  nada). Frases de 1 a 4 palabras que ninguna regla reconoce ni está en `ignoradas`, presentes en 3
  archivos o más. Mayúsculas, puntos, guiones, espacios y ancho completo cuentan como la misma. Se
  descartan las genéricas (incluidos géneros y versiones) y los números. Máximo 50; hasta 3
  `ejemplos`.
  - Pesa dónde sale: como origen (tras el último « - » o entre paréntesis o corchetes) más que como
    tramo entero, y esto más que en medio del título. Se ordenan por ese peso, no solo por `archivos`.
  - Una palabra sola solo se sugiere si no es corriente en inglés o español y va como origen en el
    80 % de sus archivos. Una frase de palabras corrientes, como origen en el 60 %.
  - `regla` (o `null`): regla existente a la que añadir estos alias (p. ej. un apellido de Hololive).
  - `posible_origen`: varios nombres de persona que salen juntos (en una lista o con el mismo origen
    conocido); `alias` los trae todos y `nombre` es solo el primero: el origen lo escribe el usuario.
- `POST /rules/suggestions/ignore` `{ "nombre", "alias"? }` → los añade a `ignoradas`; responde las
  reglas.
- `POST /rules/entries` `{ "group", "nombre", "alias" }` → añade una regla al final del grupo;
  responde las reglas. Con `reglas.json` erróneo, estas dos dan 409 y no lo tocan.

## 15. Poner nombres antes de descargar (UI fase D)

- `POST /names/preview` `{ "items": [{ "title", "channel"?, "channel_url"?, "artist"?, "playlist"?, "n"? }] }`
  (1 a 500; `extra="forbid"`; texto máx. 300 caracteres, URL máx. 2048, `n` 1–100000, sin `track_id`)
  → `{ "warning", "previews": [{ "proposed", "origin", "status", "reason" }] }`, uno por elemento y
  en el mismo orden. Usa `naming.Engine` y el `formato` de Reglas; `proposed` va saneado con
  `safety.sanitize_file_name`. `n` llena `{n}` (dos cifras). No guarda nada.
- `POST /downloads`: cada elemento admite `name` (máx. 300). Se sanea con `sanitize_file_name`
  (120 caracteres); vacío o con caracteres de control → 422. Si viene, es el título de la pista en
  la biblioteca y la etiqueta del elemento en la Cola; se guarda en `jobs.params` y
  `POST /jobs/{id}/retry` lo conserva. Sin `name`, todo como antes.
- Link pide la propuesta de lo marcado («Poner nombres»), se revisa y corrige, y «Aplicar nombres»
  fija lo escrito; «Descargar» envía `name` en cada elemento con nombre aplicado.

## 16. Listas de más de 500 canciones

### Analizar por bloques
`POST /analyze` `{ "url", "playlist": true, "start"?: 501 }`
- `start` (opcional, entero ≥ 1, solo con `playlist: true`) es el **índice real** (desde 1) del primer elemento del
  bloque. Sin él, todo igual que antes: el primer bloque de 500. Con `playlist: false` → 422 `invalid_range`.
- Respuesta: la de §«Analizar link» más `start`, `total` (`playlist_count` del sitio, o `null` si no lo da; al llegar al
  final de una lista sin total se rellena con el real), `has_more` (hay otro bloque), `limit_reached` y `max_items`
  (5000). `count` es el tamaño **del bloque**; `index` de cada entrada es el real en la lista (`start`, `start+1`…),
  así que el siguiente bloque empieza en `start + count`. `truncated` queda como `has_more || limit_reached`.
- Tope: 5000 canciones por lista (`safety.MAX_PLAYLIST_ITEMS`; YouTube no admite más). `start` > 5000 → 422
  `playlist_limit` («Se alcanzó el máximo de 5000 canciones por lista.»); `start` < 1 o no entero → 422
  `invalid_request`. Si la lista sigue pasado el 5000, el último bloque trae `limit_reached: true` y `has_more: false`.
- Cómo lo hace (comprobado con yt-dlp 2026.12.12): `playlist_items: "S:E"` (1-based, ambos incluidos) en lugar de
  `playlistend`. Se pide un elemento más que el bloque (`E = último + 1`) y se descarta: si llega, `has_more` es cierto
  aunque la lista no diga su total; si no llega, la lista se acabó. Pasado el final devuelve 0 elementos.
- **Coste:** yt-dlp no salta a la mitad: para llegar al elemento *S* recorre los *S−1* anteriores (en YouTube, sus
  páginas de ~100, sin extraerlos) y los descarta. Cada bloque lee, por tanto, la lista otra vez desde el principio:
  5000 canciones son 10 análisis que recorren 500, 1000… 5000 elementos. No hay caché entre bloques.
- Mismas protecciones que siempre: netguard, `extract_flat`, proxy vacío, cookies temporales y reintento con cookies, y
  `channel`/`channel_url` por entrada. No hay límite de tiempo total del análisis: solo el de red de yt-dlp por conexión.
- La interfaz pide un bloque cada vez («Cargar más canciones»), o todos seguidos («Cargar todas», cancelable). Junta los
  bloques sin repetir (por índice o por link, por si la lista cambió) y los marcados siguen siendo «lo cargado».

### Descargar más de 500
`POST /downloads` sigue admitiendo 1–500 elementos (`MAX_JOB_ITEMS`); más es 422. La interfaz divide lo marcado en
trabajos de hasta 500, en orden, y los envía uno tras otro (se detiene en el primer fallo para que el orden de la cola
se conserve).
- `request_id` (opcional, `[A-Za-z0-9_-]{8,64}`): repetir la misma clave devuelve el trabajo ya creado
  (`{ "job_id", "status" }` con su estado actual) en lugar de otro. Se guarda en memoria (últimas 256; se pierde al
  reiniciar) y solo si la creación salió bien. Sin `request_id`, cada petición crea un trabajo.
  Con la misma clave pero otro contenido (otro `mode`, otro `name` o `title`, u otro orden de `items`) devuelve
  **409** `request_conflict` y no crea nada; la huella (sha256 de `mode` e `items` en orden) se guarda con el trabajo.
  Si el trabajo guardado ya no existe y el contenido es el mismo, se crea uno nuevo.
- Reintento: la interfaz recuerda qué trabajos se crearon y vuelve a enviar **solo los que faltan**, con la misma clave;
  un corte de red cuya respuesta se perdió no duplica el trabajo. La app no tiene tope de trabajos en cola (un hilo los
  ejecuta uno a uno, en orden); 5000 canciones son 10 trabajos. El espacio en disco se comprueba por elemento al
  descargarlo (`MIN_FREE_BYTES`, 2 GiB libres más lo esperado), no al crear los trabajos: si se acaba, fallan los
  elementos siguientes.

## 17. Sugerencias de nombre con IA (fase 10, opcional)

Apagada por omisión; solo corre cuando el usuario pulsa «Sugerir con IA». Diseño: `.opencode/specs/sugerencias-ia-nombres/`.
La elección vive en `ia.json` de la carpeta privada (nunca en el repo ni en la carpeta de datos).

- `GET /api/ai` → `{"enabled", "provider", "model", "style_examples", "warning": null|texto, "windows": bool,
  "providers": [{"id", "label", "installed": true|false|null, "version", "reason"}]}`. `installed` es `null` y `reason`
  «sin comprobar» hasta que alguien pulse «Comprobar»: el GET **no** lanza ningún proceso. Solo si `windows` es `true`
  trae además `runner` (`auto|native|wsl`), `wsl_distro` y `wsl_distros` (la última lista guardada en memoria; el GET no
  llama a `wsl.exe`). `Cache-Control: no-store`.
- `PUT /api/ai` `{"enabled"?, "provider"?, "model"?, "style_examples"?, "runner"?, "wsl_distro"?}` (JSON, ≤ 64 KiB) →
  `200` con el mismo cuerpo que el GET. Proveedor registrado (`claude`, `copilot`), modelo `^[A-Za-z0-9._:-]{0,64}$`,
  distro `^[A-Za-z0-9._-]{1,64}$` o vacía. Inválido → `422 invalid_request`; disco → `500 ai_not_saved`.
- `POST /api/ai/check` `{}` → `200` como el GET, tras volver a comprobar los proveedores (y, en Windows, volver a listar
  las distros con `wsl.exe -l -q`). Es la única forma de refrescar ese estado.
- `POST /api/names/ai` `{"tracks": [ids]}` (Biblioteca) o `{"files": [ids]}` (Nombres), uno solo de los dos, 1 a 40.
  `202` con el estado y trabajo en segundo plano. Errores: `409 ai_disabled` (apagada), `409 ai_unavailable` (CLI no
  instalado, sin distro, versión no compatible; el mensaje dice el motivo y no se lanza nada), `409 conflict` (ya hay una
  operación en marcha, o los archivos ya no están analizados), `404` (pista inexistente).
- `GET /api/names/ai` → estado `{"operation_id", "status": "idle|running|done|cancelled|failed", "done", "total", "ok",
  "progress", "provider", "message", "results": [{"id", "ai_name": texto|null, "ai_error": null|"timeout"|"invalid"|
  "not_found"|"failed"|"empty", "detail", "provider"}]}`. Las tandas son de 10 y `done` sube por tanda; `id` es el id real
  de la pista o del archivo (se reconstruye en el backend; a la IA solo llegan claves locales «1», «2»…).
- `POST /api/names/ai/cancel` `{}` → `202` con el estado; se nota entre tandas (la tanda en curso termina o vence a los 90 s).
- SSE: evento `ai-names` con el mismo cuerpo que el estado.
- Origin propio obligatorio (como `PUT /api/cookies`, `403 bad_origin`) en `PUT /api/ai`, `POST /api/ai/check`,
  `POST /api/names/ai` y `POST /api/names/ai/cancel`; cuerpo máximo 64 KiB.
- A la IA nunca se mandan rutas, ids reales, URLs, descripción de YouTube, cookies, `MUSICA_*` ni datos del equipo
  (lista blanca: título, canal, artista, hasta 15 etiquetas, propuesta de reglas y, si está activado, hasta 10 nombres
  de la biblioteca como ejemplo de estilo). Un nombre sugerido que no cumple las reglas es `ai_error: "invalid"` y no se corrige.
