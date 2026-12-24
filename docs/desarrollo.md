# Desarrollo, datos y API

Para quien quiere entender o cambiar el código. La instalación está en el [README](../README.md) y en
[otras formas de instalar](instalacion-avanzada.md).

Contenido: [Qué hace la app](#qué-hace-la-app) · [Estructura de la carpeta de datos](#estructura-de-la-carpeta-de-datos) ·
[API](#api) · [Pruebas y servidor de desarrollo](#pruebas-y-servidor-de-desarrollo)

## Qué hace la app

### Link: videos y playlists

- Analiza un video o una playlist y descarga audio o video. El video queda fijo a 720p (480p si no hay).
- **Playlists largas (hasta 5000 canciones).** El análisis devuelve la lista **por bloques de 500**. La pantalla muestra el
  primero y un botón **Cargar más canciones** pide el siguiente (`POST /api/analyze` con `playlist: true` y `start`, el
  índice desde 1 del primer elemento del bloque). Se admiten hasta 5000 por lista, el máximo que admite YouTube;
  al llegar a ese tope la respuesta lo avisa (`limit_reached`). Si marcas más de 500, los trabajos se envían de 500 en 500,
  en orden.
- En un link con `watch?v=..&list=..` la pantalla pregunta si quieres el video o la lista.
- Las descargas pasan por las validaciones de seguridad: solo http/https públicos, nada ejecutable, sin directos ni
  proxy, `ffprobe` debe reconocer el archivo, se reempaqueta con ffmpeg y se guarda con permisos `0644`.

### Ajustes

Pestaña con dos bloques:

- **Cookies de YouTube:** elegir, reemplazar y quitar el archivo (ver [cookies.md](cookies.md)).
- **Tus carpetas:** ruta real, si existe, si se puede leer, si se puede escribir y cuántas pistas o archivos hay, para
  descargas y música. **Volver a comprobar** escribe y borra un temporal en la carpeta de datos; en la de música no
  escribe nada. Desde la app no se pueden cambiar (salvo en la [app de Windows](#modo-escritorio-y-biblioteca-en-uso)): se eligen con `Instalar.cmd` (Windows con Docker) o
  `./start.sh --configurar` (Linux). En Docker la ruta real llega por `MUSICA_DIR_ANFITRION` y `MUSICA_LOCAL_ANFITRION`,
  que solo se muestran como texto.

### Géneros y tags

- Al descargar se guardan los datos de YouTube (`track`, `artist`, `album`, `release_year`, `genre`/`genres`,
  `categories`, capados) en `tracks.source_meta`. Los géneros se calculan solo con esos datos: no hay ninguna API externa.
- Un tag es **género** solo si está en un diccionario curado (`backend/app/genres_data.py`). Se guardan hasta 3 géneros
  principales y hasta 10 tags (décadas, idioma, ánimo, país).
- Se pueden editar en el editor de la pista; lo editado por el usuario no lo pisa ninguna tanda.
- Los exportados desde la biblioteca llevan `GENRE`. Nunca se toca un original.
- `POST /api/genres/fill` recalcula en local con lo ya guardado, sin red.

### Recomendaciones

**Recomendar parecidas** (en Biblioteca y en la cola) saca canciones parecidas del Mix de YouTube (`list=RD<id>`) leído con
yt-dlp. Solo se muestran con su link de escucha: no crean trabajos ni descargan.

### Archivos: tu música y tus descargas

Muestra juntas tu música propia y las descargas de la Biblioteca (marca «Descargada» y filtro Todo / Mi música /
Descargadas), y mide e iguala el volumen de las dos. La app mira la carpeta `~/Music` (en Windows, tu carpeta Música) y
sus subcarpetas. Para usar otra, `MUSICA_LOCAL` en `.env`.

- **Lo exportado va a la carpeta de música**, ya no a `exportados/`. Lo editado desde Biblioteca o el editor queda en su
  raíz, con su nombre, portada, género y demás etiquetas. Las copias de volumen de un archivo propio quedan junto al
  original (misma subcarpeta). **Nunca se reemplaza un archivo**: si el nombre existe, se agrega ` (2)`, ` (3)`…
  Los originales no se modifican y no se copia nada solo: únicamente lo que tú exportas.
- **Sin repetidos**: si una descarga ya tiene una versión exportada que sigue en la carpeta de música, en Archivos sale
  solo la exportada (la original sigue en Biblioteca). Si borras la exportada, la descarga vuelve a salir. La app lo sabe
  por la tabla `music_exports` (base v9), que sigue al archivo si lo renombras o lo conviertes a FLAC desde la app.
- **Entrega segura**: se copia a un temporal oculto (`.mdtime-<32 hex>.exp`) dentro de la carpeta final, porque en Docker
  `/data` y `/musica` pueden ser montajes distintos, y se publica de forma atómica sin pisar nada (enlace duro;
  `renameat2` si no hay enlaces; reserva `O_EXCL` como último recurso). Si falla o se cancela no queda nada a medias, y
  al arrancar se borran solo los temporales propios. Sin espacio, o sin carpeta o permiso de escritura, la Cola lo dice y
  manda a Ajustes; nunca se guarda en otro sitio.
- Lo que ya hubiera en `exportados/` no se mueve ni se borra; «Mostrar en carpeta» de esas exportaciones sigue funcionando.
- Corregir nombres y convertir a FLAC solo actúan sobre la carpeta de música, nunca sobre las descargas.
- Puedes conservar el formato o elegir otro. Para igualar el volumen el audio se recodifica; el video se copia sin tocar
  si el contenedor lo permite.
- Se guarda la primera pista de video y la primera de audio: no los subtítulos ni otros idiomas. WAV y WebM salen sin portada.
- No se siguen enlaces simbólicos ni se muestran archivos ocultos. Se listan hasta 2000 archivos.
- **Corregir nombres sí renombra tus archivos** («Título - Origen»), solo los que apruebes, en su misma carpeta, sin
  sobrescribir nunca y con opción de deshacer el último lote. Las reglas propias van en `reglas.json`, dentro de la
  carpeta de datos. Por eso en Docker `/musica` se monta con permiso de escritura.
- En WSL, `~/Music` está dentro de Linux: para tu carpeta de Windows usa la ruta `/mnt/c/...`.

## Estructura de la carpeta de datos

```
musica.db                 SQLite con pistas y trabajos
biblioteca/<id>/          una carpeta por pista: original.*, cover.jpg
exportados/               exportaciones antiguas (las nuevas van a la carpeta de música)
tmp/<trabajo>/            descarga en curso; se borra al terminar
reglas.json               reglas propias para corregir nombres
```

Las cookies no están aquí: viven aparte (ver [cookies.md](cookies.md#dónde-se-guardan)).

## API

Base: `http://127.0.0.1:8780/api` (el puerto que uses; ver [Puerto](instalacion-avanzada.md#puerto)).

**Descargas y trabajos**

- `POST /analyze` — analiza un video o una playlist (por bloques, ver arriba).
- `POST /downloads` — crea un trabajo; video fijo a 720p (480p si no hay).
- `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/hide`,
  `POST /jobs/{id}/dismiss`, `POST /jobs/hide-finished`.
- `GET /events` — progreso por SSE.
- `POST /exports` — exporta pistas (recorte, metadatos, volumen) a la carpeta de música; video máximo 720p.

**Biblioteca**

- `GET /tracks`, `GET/PATCH/DELETE /tracks/{id}`, `/tracks/{id}/media` (con `Range`), `/peaks` (onda del editor) y
  `GET/PUT/DELETE /tracks/{id}/cover` (JPG, PNG o WebP de hasta 5 MB).
- `POST /channels/avatar` — logo del canal, bajo demanda.
- `POST /genres/fill` — recalcula géneros y tags con los datos guardados.
- `POST/GET /recommendations` y `POST /recommendations/cancel` — música parecida (solo lectura).

**Tu música y nombres**

- `GET /files` — Archivos: música propia y descargas juntas (`source`: `local` o `download`).
- `POST /tracks/{id}/loudness` — mide una descarga.
- `GET /local`, `POST /local/{id}/loudness`, `POST /local/exports`, `GET /local/{id}/media`, `GET /local/{id}/peaks`.
- `GET/PUT /rules`, `POST /rules/{preview,channels,origins,entries}`, `GET /rules/suggestions`,
  `POST /rules/suggestions/ignore` — reglas de nombre.
- `POST /names/{propose,preview,analyze,apply,undo}`, `GET /names/last`, `POST/GET /names/identify` y
  `POST /names/identify/cancel` — nombres por reglas.
- `/flac/*` — convertir a FLAC y completar metadatos (`GET /flac/files`, `POST /flac/search`, `POST /flac/candidates`,
  `PUT /flac/cover`, `POST /flac/jobs`).
- `POST /locations/open` — abre una carpeta conocida.

**Ajustes**

- `GET/PATCH /settings` — modo por defecto y volumen objetivo.
- `GET /integrations` — estado de las cookies (`source`: `none`, `app` o `env`; `can_save`) y demás integraciones.
- `PUT /cookies` (cuerpo `application/octet-stream`, 1 a 1 048 576 bytes) y `DELETE /cookies`. Respuestas `200`; errores
  `422` (`cookies_invalid`, `cookies_no_session`, `cookies_expired`, `invalid_request`) y `500 cookies_not_saved`, con
  mensajes fijos. Exigen `Origin` propio. No hay ninguna ruta que devuelva el contenido. Llevan `Cache-Control: no-store`.
- `POST /folders/check` con `{}` — comprueba las carpetas. No recibe rutas. Con otra comprobación en marcha responde `409 folders_busy` sin esperar.

**Otros**

- `GET/POST /favoritos`, `DELETE /favoritos/{index}` — accesos rápidos compartidos por todos los navegadores.
- `GET /health` — versiones de yt-dlp, ffmpeg, Node, ejs y el runtime JavaScript.

## Modo escritorio y biblioteca en uso

La app de Windows (.exe) arranca el mismo servidor (`python -m app`) con `MUSICA_ESCRITORIO=1`. Sin esa variable nada de
esto se activa: Docker y Linux funcionan como siempre. El contrato completo con el supervisor está en
`.opencode/specs/windows-exe/spec.md`.

- **Variables:** `MUSICA_WEB` (frontend compilado; manda sobre `frontend/dist` en cualquier modo), `MUSICA_CONFIG`,
  `MUSICA_ELEGIR` (ejecutable del selector de carpetas) y `MUSICA_AVISO`.
- **API:** `GET /api/desktop` (responde siempre), `POST /api/desktop/folders/pick`, `POST /api/desktop/folders/apply` y
  `POST /api/desktop/quit` (404 fuera de escritorio; exigen `Origin` propio). Ninguna recibe rutas.
- **Códigos de salida:** 0 salir, 3 carpeta de datos no válida, 4 biblioteca en uso, 75 reiniciar con
  `config.nueva.json`; cualquier otro es una caída.
- **Biblioteca en uso (todos los modos):** `.md-time-en-uso.json` en la carpeta de datos, renovado cada 10 s y borrado al
  salir. Si al arrancar hay uno, se observa hasta 25 s: si cambia, se sale con código 4; si no, era de un cierre de
  golpe y se toma. Por eso, después de una caída, el siguiente arranque tarda hasta 25 s.
- Las reglas de carpetas están en `backend/app/carpetas.py`, con los casos de `windows/Carpetas.Pruebas.ps1`.

## Pruebas y servidor de desarrollo

- Backend: `backend/` (FastAPI). Pruebas: `cd backend && .venv/bin/python -m pytest`.
- Frontend: `frontend/` (Svelte + Vite). Con el backend corriendo, `npm run dev` en `frontend/` abre el servidor de
  desarrollo en http://127.0.0.1:5173 y reenvía `/api`.
- Pruebas de navegador (Firefox y Chromium): en `frontend/`, una vez `npx playwright install firefox chromium` y después
  `npm run e2e`. Arrancan su propio servidor en el puerto 8799 con descargas falsas y datos temporales.
- Asistente de carpetas de Linux: `scripts/probar-configurar.sh`.
- El venv de Linux no sirve en Windows y al revés: cada sistema crea el suyo en `backend/.venv`.
- **Docker en un worktree o en pruebas:** usa siempre `docker compose -p <otro-nombre>`; sin `-p` se reemplazaría la app real.
