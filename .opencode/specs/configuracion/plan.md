# Plan: configuración fácil y README sencillo (aprobado el 2026-12-19)

Contrato: `spec.md`. Aprobado por el usuario.

## Orden y paralelo

| Fase | Qué entrega | Depende de |
|---|---|---|
| 0 | Base al día | aprobación |
| 1 | Cookies en el backend y Docker | 0 |
| 2 | Pantalla Ajustes con cookies | 1 |
| 3 | Comprobar carpetas | 1 y 2 |
| 4 | Instalador y scripts | 0; para probarlo entero, 1 |
| 5 | README, docs y limpieza de datos | textos de 2 y 4 |
| 6 | Verificación y prueba real | todas |

- **En paralelo, en worktrees separados:** 1 y 4. No comparten archivos: `compose.yaml` es solo de la 1. La limpieza de datos (5b) también puede ir aparte.
- **En serie:** 1 → 2 → 3, porque comparten `api.ts` y la pantalla.
- **Otra rama** cambia `LinkScreen.svelte`, `downloads.py` y `analyze` en `api.py`. Este plan **no toca** los dos primeros ni `analyze`. En `api.py` solo añade
  rutas y reglas del middleware. `downloads.py:167-168` sigue llamando a `temp_copy()` y `logger()` con la misma firma.
- Nadie levanta el compose real durante las fases 1 a 5. Con `name: md-time`, un worktree podría **reemplazar el contenedor del usuario**: toda prueba usa
  `docker compose -p md-time-prueba`, otro puerto y carpetas temporales.

Modelos: fases 1 y 4, `claude-sonnet-5-5` (seguridad y archivos del usuario); 2, 3 y 5, implementador gratuito; verificación, otro agente.

## Fase 0: base

Integrar `0af2c09` (bloqueo de cookies en Windows, cabeceras en errores y retirada de capturas). Cambia `cookies.py`, el middleware de `api.py`, sus pruebas y
`.gitignore`; empezar sin él garantiza conflictos. Listo cuando pasan las pruebas actuales.

## Fase 1: cookies en el backend

| Archivo | Cambio |
|---|---|
| `backend/tests/conftest.py`, `frontend/e2e/server.py` | **Primero:** `MUSICA_PRIVADO` siempre en una carpeta temporal, para no tocar nunca la real |
| `backend/app/config.py` | `private_dir()` según spec §3.2; comentario de la línea 46 |
| `backend/app/cookies.py` | Analizar, filtrar, guardar, quitar, elegir fuente, `source` y `can_save` |
| `backend/app/safety.py:238` | Mensaje «Agrega tus cookies en Ajustes.» |
| `backend/app/api.py` | `PUT` y `DELETE /cookies`; reglas propias en el middleware; `no-store` |
| `Dockerfile`, `compose.yaml` | Volumen, `name: md-time` y variables informativas de carpetas |
| `backend/tests/test_cookies.py`, `test_api.py` | Casos de abajo |
| `.github/workflows/ci.yml` | Prueba del volumen con el usuario del runner |
| `.opencode/specs/pwa-musica/contrato.md`, `generos-recomendaciones/spec.md` | API nueva; marcar como reemplazadas las líneas 34, 35 y 223 |

Detalles que no deben perderse:

- **Elegir fuente:** en cada `_stat`, si existe el archivo de la app (`lstat`), ese; si no, el de `MUSICA_COOKIES`. La firma incluye la ruta además de fecha y tamaño.
- **`temp_copy`:** fija la ruta y lee una sola vez. Si el archivo desapareció entre comprobar y abrir, `_with_cookies` de `downloads.py` fallaría y no se puede
  tocar: lanzar un error que `map_ytdlp_error` convierta en un mensaje limpio, y cubrirlo con una prueba.
- **`logger()`:** guarda la firma vigente; `mark_rejected(firma)` no hace nada si ya cambió.
- **Guardar:** un bloqueo por operación; temporal con `O_CREAT|O_EXCL` y `0600`; `fsync`; `os.replace`. En Windows, reintentar unas veces si el archivo está
  abierto. Borrar el temporal si algo falla y limpiar restos al arrancar, solo los que tengan el prefijo propio.
- **Tapar valores:** al reemplazar o quitar desde la app, los valores viejos pasan a un conjunto que dura hasta cerrar. No cambia lo que ya prueban los archivos externos.
- **Middleware:** una regla para `PUT /api/cookies` como la de portadas, con tipo exacto, 1 MiB y Origin obligatorio. `DELETE /api/cookies` también exige Origin.
- **Volumen y usuario:** en la imagen, `/config` con permiso `1777`; Docker copia ese permiso al crear el volumen vacío. La app crea dentro `privado/` en `0700` con
  su propio usuario, sea o no el 1000. Si luego cambia `UID`, `can_save` será `false` y la ayuda dirá cómo arreglarlo.

```yaml
name: md-time
services:
  app:
    volumes:
      - privado:/config          # además de los dos montajes actuales
    environment:
      MUSICA_PRIVADO: /config/privado
      MUSICA_DIR_ANFITRION: "${MUSICA_DIR:-./data}"
      MUSICA_LOCAL_ANFITRION: "${MUSICA_LOCAL:-./music-local}"
volumes:
  privado:
```

Pruebas: A1 a A7; BOM, CRLF y `#HttpOnly_`; `notyoutube.com` y `youtube.com.malo.example`; línea rota; valor con carácter de control; disco lleno simulado; enlace
simbólico en archivo y carpeta; dos subidas a la vez; quitar durante una descarga; rechazo tardío; `invalid`, `expired` y `rejected` sin pasar a `.env`.
CI: subir un archivo falso, recrear el contenedor, comprobar estado y permisos, y quitarlo.

Riesgos: el volumen quedó de root (se detecta en CI) y conflictos en `api.py` (zona pequeña).

## Fase 2: pantalla Ajustes

| Archivo | Cambio |
|---|---|
| `frontend/src/components/SettingsScreen.svelte` (nuevo) | Bloque de cookies, según spec §3.1 |
| `frontend/src/App.svelte` | Pestaña; `loadHealth` al volver de guardar; aviso con botón a Ajustes |
| `frontend/src/components/HealthBanner.svelte` | «Abrir Ajustes» en vez de «ver README» |
| `frontend/src/components/PixelIcon.svelte`, `frontend/src/app.css` | Icono de 16×16 y espacio para cinco pestañas |
| `frontend/src/lib/api.ts` | `source`, `can_save`, `saveCookies(file)` y `deleteCookies()` |
| `frontend/e2e/app.spec.ts` | Flujo completo con cookies falsas |

- El archivo se manda como cuerpo con `Content-Type: application/octet-stream` fijo, sin su nombre. Se rechaza por tamaño antes de enviar y se vacía el selector siempre.
- `<input type="file">` nativo con etiqueta; resultado en `role="status"`, error en `role="alert"`; `Dialog` para quitar.
- Ayuda plegable con los pasos de exportación, los mismos del README.

Pruebas: subir, reemplazar, quitar y error; botones desactivados durante la subida; nada en `localStorage`, IndexedDB ni Cache Storage; teclado; 360, 420 y 1440 px;
Firefox y Chromium. Riesgo: la cabecera estrecha ya está ajustada al píxel; la prueba de `app.spec.ts:336-343` debe seguir pasando.

## Fase 3: comprobar carpetas

Archivos: `backend/app/api.py` (`POST /folders/check`), `backend/tests/test_folders.py` (nuevo), `frontend/src/lib/api.ts`, `SettingsScreen.svelte`,
`LocalScreen.svelte:317-323` (quitar la mención de `MUSICA_LOCAL` y enlazar a Ajustes), contrato y e2e.

```json
{"docker": true, "folders": [
  {"key": "data",  "path": "C:/Users/TU-USUARIO/Music/MD-Time", "exists": true, "readable": true, "writable": true, "count": 12},
  {"key": "music", "path": "C:/Users/TU-USUARIO/Music", "exists": true, "readable": true, "writable": true, "count": 340}
]}
```

- `docker` es cierto si existe `MUSICA_DIR_ANFITRION`. Datos: temporal que se borra solo. Música: `os.access` y el recorrido actual `local.scan()`.
- `./data` se muestra como «carpeta `data` dentro de MD-Time».
- Se comprueba al abrir Ajustes y con el botón, nunca de forma periódica: el recorrido puede tardar.

Pruebas: A9, sin permiso, carpeta ausente, biblioteca vacía, límite de archivos y petición de otra web.

## Fase 4: instalador y scripts

| Archivo | Cambio |
|---|---|
| `Instalar.cmd` (nuevo) | Solo ASCII. Llama a `windows\Instalar.ps1` con `-ExecutionPolicy Bypass` para ese proceso; no cambia la política del equipo |
| `windows/Instalar.ps1` (nuevo) | Docker, carpetas, `.env`, `docker compose up -d --build`, accesos y abrir |
| `windows/Carpetas.ps1` (nuevo) | Funciones sin ventanas: clasificar carpetas y leer o escribir `.env` |
| `windows/Carpetas.Pruebas.ps1` (nuevo) | Pruebas sin dependencias, en carpetas temporales |
| `windows/MD-Time.ps1` | Recrear desde `C:\…`; mensaje «Abre `Instalar.cmd`» en vez de comandos de WSL; comentarios 3 y 136 |
| `start.sh` | `--configurar`; quitar comillas al leer `.env`; avisos de línea mala sin mostrar su contenido |
| `start.ps1` | Leer `.env` como UTF-8 y con las mismas reglas que `start.sh` (`export`, avisos por número de línea); comentario 36 |
| `.gitignore`, `.dockerignore` | `.env.*` |
| `frontend/public/offline.js:83`, `offline.html` | «otro programa»; qué hacer si no está instalado |
| `.github/workflows/ci.yml` | Windows: analizar la sintaxis de los `.ps1` y correr `Carpetas.Pruebas.ps1`. Linux: `bash -n` y casos de `--configurar` |

- `.env` se escribe en UTF-8 **sin BOM** con `[IO.File]`: `Set-Content -Encoding UTF8` de PowerShell 5.1 añade BOM y estropea la primera variable. Por lo mismo,
  `start.ps1:22` sin `-Encoding` lee mal hoy una ruta como `Música`.
- Rutas con `/`. Comprobar con `docker compose --env-file <temporal> config --format json` que el origen coincide; si no, no cambiar nada.
- Los archivos `.ps1` nuevos llevan BOM, como los actuales, para que PowerShell 5.1 lea los acentos.
- Antes de reemplazar: detectar **todos** los contenedores de MD-Time (`docker ps -a` con la etiqueta de Compose `service=app` más la señal propia: puerto 8765 y
  `MUSICA_DIR=/data`; `Get-ContenedoresMDTime` en `Carpetas.ps1`, `contenedores()` en `configurar.py`), leer sus etiquetas, enseñarlos y preguntar con «No» por
  defecto si alguno no es el de esta carpeta y proyecto. Con trabajos en curso en cualquiera, no seguir. El instalador construye primero, detiene después el
  anterior (sin borrarlo ni sus volúmenes; `Invoke-ReemplazoAntiguos`) y arranca; si el nuevo no arranca, lo vuelve a encender.
- Corrección 2 de la fase 4 (`.opencode/tasks/configuracion-fase-4-fix-2-informe.md`):
  - Linux: `contenedores()` devuelve `[]` (no hay, o Docker no está instalado) o `None` (no se pudo mirar) y el asistente pregunta con «No» por defecto en el segundo caso.
  - Windows, mismo proyecto `md-time` desde otra carpeta o WSL: Compose recrea el contenedor. `Get-PreguntaReemplazo` avisa de que será **sustituido** y cómo volver;
    `Save-ImagenAnterior` etiqueta su imagen `md-time-app:anterior` antes de construir; si `up` falla, `Invoke-ReemplazoAntiguos` reenciende lo que exista y, de lo
    que ya no exista, restaura la imagen y da los pasos con `Get-PasosVolver`. Pruebas con un Docker falso con estado (`Docker-Estado`).
  - `Instalar.ps1`: `$docker` era la misma variable que `$script:Docker` (PowerShell no distingue mayúsculas) y la pisaba; ahora es `$ejecutarDocker` y una prueba
    de análisis lo vigila. Puerto, aceptados, salida de docker y código de salida pasaron a funciones con prueba (`Get-PuertoInstalacion`, `Select-Aceptados`,
    `Invoke-DockerVisible`).
- Guardado de `.env`: todo o nada (`File.Replace` en Windows; temporal y `os.replace` en Linux). Si falla algún paso, `.env`, `.env.anterior` y las carpetas que creó
  el intento quedan como estaban; si no se pudo deshacer, el mensaje lo dice.
- `start.sh` y `start.ps1` leen `.env` con las mismas reglas (incluido `export`); la tabla común de casos es `scripts/env-casos.json`.
- En `MD-Time.ps1`, la rama de WSL queda igual. La nueva valida que sea `X:\…`, que exista y que los archivos de compose estén dentro; llama a `docker.exe` sin
  pasar por otra consola y con `MUSICA_PUERTO` en el entorno.
- Si el instalador falla al construir, `.env` ya es válido y se puede repetir. Mensaje: «No se pudo preparar MD-Time. Tus carpetas no cambiaron de contenido.»
- `Instalar-iconos.ps1` no cambia: se reutiliza.

Pruebas: A10 y A11; cancelar en cada paso; repetir sin cambios; conservar líneas ajenas; `O'Brien`, `Música`, `$`, `#` y espacios.
Riesgo principal: no hay PowerShell en WSL; lo automático corre en CI y lo visual se prueba en Windows en la fase 6.

Si la decisión 2 es «no»: se quitan `Instalar.cmd`, `Instalar.ps1` y `Carpetas*`. Se añade `.env.example` y el README usa pasos con comandos.

## Fase 5: README, docs y limpieza

### 5a. README (texto propuesto)

> # MD-Time
>
> MD-Time descarga audio o video desde un enlace, lo edita y lo guarda en tu computadora. Se usa en el navegador, pero todo queda en tu equipo.
>
> ## Qué necesitas
>
> - Windows 10 u 11.
> - [Docker Desktop](https://www.docker.com/products/docker-desktop/), instalado y abierto. Es el programa que hace funcionar MD-Time.
> - Internet y varios GB libres para la instalación.
>
> ¿Usas Linux o no quieres Docker? Mira [Otras formas de instalar](docs/instalacion-avanzada.md).
>
> ## Instalar
>
> 1. Instala Docker Desktop, ábrelo y espera a que diga que está en marcha.
> 2. En esta página pulsa **Code** y después **Download ZIP**.
> 3. Descomprime el ZIP en una carpeta que vayas a conservar, por ejemplo `C:\MD-Time`. No lo abras desde dentro del ZIP.
> 4. Haz doble clic en **`Instalar.cmd`**. Si Windows muestra un aviso, comprueba que lo descargaste de esta página y elige continuar.
> 5. Elige dónde guardar las descargas y dónde está tu música. Si no sabes, acepta lo que propone.
> 6. Espera. La primera vez puede tardar varios minutos. Al terminar, MD-Time se abre solo.
>
> Empiezas con todo vacío: nadie más ve tus datos ni tú los de otra persona.
>
> ## Iniciar y apagar
>
> - **Iniciar:** menú Inicio → **MD-Time**. Si el navegador pide permiso para abrirlo, acepta.
> - **Apagar:** botón ⏻ dentro de la app, o menú Inicio → **Detener MD-Time**.
>
> ## Actualizar
>
> 1. Descarga el ZIP nuevo y descomprímelo en la misma carpeta, aceptando reemplazar los archivos.
> 2. Abre `Instalar.cmd` y conserva tus carpetas. Tu biblioteca y tu música no se borran.
>
> ## Cookies de YouTube (opcional)
>
> Solo hacen falta si un video pide iniciar sesión. **Usa una cuenta secundaria:** el archivo permite entrar en ella y YouTube podría bloquearla.
>
> 1. Abre una ventana privada del navegador e inicia sesión en YouTube con esa cuenta.
> 2. Exporta las cookies de YouTube con una extensión que cree un archivo `cookies.txt` (formato Netscape). Después cierra la ventana.
> 3. En MD-Time abre **Ajustes → Cookies de YouTube → Elegir archivo**.
> 4. Cuando diga «Cookies activas», borra el archivo de tu carpeta Descargas.
>
> Para quitarlas, pulsa **Quitar** en el mismo sitio. MD-Time nunca muestra su contenido. [Más detalles](docs/cookies.md).
>
> ## Problemas comunes
>
> | Qué pasa | Qué hacer |
> |---|---|
> | «Docker no está instalado» o no responde | Abre Docker Desktop, espera un minuto y vuelve a intentarlo |
> | La biblioteca aparece vacía | Mira **Ajustes → Tus carpetas**. Si no es la tuya, abre `Instalar.cmd` y elige la de antes |
> | Quiero cambiar las carpetas | Abre `Instalar.cmd` otra vez. No borra ni mueve nada |
> | Un video pide iniciar sesión | Agrega tus cookies en Ajustes |
> | Las cookies caducaron | Exporta un archivo nuevo y pulsa **Reemplazar** |
> | El botón ⏻ no hace nada | Abre `Instalar.cmd` otra vez y acepta el permiso del navegador |
> | Se abre con otra dirección | Otro programa usaba la habitual. Usa la ventana que abre MD-Time |
>
> ## Quitar MD-Time
>
> 1. En Ajustes, quita las cookies. 2. Sigue los pasos de [docs/windows.md](docs/windows.md#quitar). Tu música y tus descargas no se borran.
>
> ## Más información
>
> [Otras instalaciones](docs/instalacion-avanzada.md) · [Windows](docs/windows.md) · [Cookies](docs/cookies.md) · [Desarrollo y API](docs/desarrollo.md)

En el paso 2 no se recomienda una extensión concreta: leen sesiones y pueden cambiar de dueño. `docs/cookies.md` explica cómo elegirla.

| Documento nuevo | Contenido que recibe |
|---|---|
| `docs/instalacion-avanzada.md` | Docker en Linux o WSL, sin Docker, `.env`, puertos, `UID`/`GID`, código 3, PWA y reconstrucción periódica |
| `docs/windows.md` | Cómo funcionan los accesos y ⏻, permisos del navegador, registro, arranque en frío y cómo quitar |
| `docs/cookies.md` | Dónde se guardan, riesgos sin adornos, `MUSICA_COOKIES`, modo `always`, overlay, `down -v` y cerrar sesiones |
| `docs/desarrollo.md` | Estructura de datos, API, pruebas y servidor de desarrollo |

Mover y resumir, no perder nada: comparar cada apartado del README viejo con su destino antes de borrarlo. Comprobar todos los enlaces y anclas.

### 5b. Datos personales

1. Aplicar la tabla de `spec.md` §7 a README, `AGENTS.md`, las dos pruebas y las tres specs.
2. Si la decisión 1 es «sí»: añadir `/.opencode/tasks/` a `.gitignore` y quitarla del índice con `git rm -r --cached`, **sin borrar los archivos locales**.
   Cuidado: al integrar ese commit, git sí los borra en los demás worktrees y en `main`. El coordinador guarda antes una copia fuera del repositorio y la restaura.
   `AGENTS.md` debe decir que los encargos ya no viajan por git y hay que entregarlos en el worktree de cada worker.
   Si es «no»: sustituir las rutas del anexo y resumir las líneas con datos de la biblioteca.
3. En `AGENTS.md`: regla para usar siempre `-p` con Docker en worktrees y para no escribir rutas reales.
4. Quitar de `spec.md` los patrones personales citados y su anexo cuando la limpieza esté verificada.

No se toca el historial de git.

## Fase 6: verificación y cierre

1. Agente distinto: A1 a A12, pruebas de backend, compilación, e2e y revisión de seguridad centrada en `PUT /api/cookies`.
2. Prueba real en Windows, **con permiso del usuario**, porque toca Docker: ZIP en `C:\` con espacios y acentos; instalar; apagar y encender con ⏻; ocupar el
   puerto 8780; cambiar de carpeta y volver; actualizar encima. Con cookies falsas y otra biblioteca.
3. El equipo del autor: comprobar que sigue viendo su biblioteca y, si las usa, sus cookies de `.env`. No necesita pasar por el instalador.
4. A13: alguien ajeno al proyecto sigue el README y se anota dónde duda.

## Riesgos generales

| Riesgo | Cómo se evita |
|---|---|
| El instalador cambia la biblioteca del autor | Pregunta si el contenedor viene de otra carpeta; nunca mueve ni borra |
| `name: md-time` hace que un worktree reemplace la app real | Regla de `-p`; aviso en `AGENTS.md` |
| `down -v` borra las cookies | Documentado; basta con volver a subirlas |
| Volver a una versión anterior | El archivo de la app se ignora y `MUSICA_COOKIES` sigue valiendo; la base de datos no cambia |
| Alguien usa su cuenta principal | Aviso fijo en pantalla y README |

Sin dependencias nuevas, sin cambios en la base de datos y sin migraciones.
