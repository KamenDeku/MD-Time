# Spec: configuración fácil y README sencillo (aprobada el 2026-12-19)

Base revisada: rama `configuracion`, commit `42c3772`. Cómo se hace y en qué orden: `plan.md`.

## 1. Problema

- Las cookies solo se ponen a mano: editar `.env`, una ruta y, en Docker, un segundo archivo de compose.
- Las carpetas solo se eligen editando `.env`. En Docker, si faltan, `docker compose up` falla.
- El README mezcla instalar, puertos, registro de Windows y API. Alguien sin experiencia no sabe por dónde empezar.
- El repositorio publica rutas y datos del equipo del autor en documentos internos.

**Nada personal llega hoy a la app de otra persona:** la biblioteca, los favoritos, las reglas propias, `.env` y las cookies no están
versionados. Quien clona empieza vacío. Lo que sobra está en documentos y en dos pruebas (§7).

## 2. Objetivos y límites

Objetivos: elegir el archivo de cookies desde la app y guardarlo de forma privada; ver y comprobar las carpetas; elegirlas al instalar
sin editar archivos; README para alguien sin experiencia; repositorio sin datos del autor.

Fuera de alcance: iniciar sesión en YouTube dentro de la app, leer cookies del navegador, cifrar el archivo, cambiar carpetas desde la
app, mover o unir bibliotecas, editar otras variables de `.env` y un instalador `.exe`.

## 3. Cookies

### 3.1 Qué ve el usuario

Pestaña nueva **Ajustes**, con dos bloques: «Cookies de YouTube» y «Tus carpetas».

| Estado | Texto | Botones |
|---|---|---|
| Sin cookies | «No hay cookies. Solo hacen falta para videos que piden iniciar sesión.» | Elegir archivo |
| Activas | «Cookies activas. Vencen el 1 mar 2027.» (sin fecha si no la hay) | Reemplazar, Quitar |
| Vencidas, rechazadas o ilegibles | «Estas cookies ya no sirven. Exporta un archivo nuevo.» | Reemplazar, Quitar |
| Vienen de `.env` | «Se usa el archivo configurado en tu equipo (`.env`). Si eliges otro aquí, se usará el nuevo.» | Elegir archivo |
| No se puede guardar | «MD-Time no puede guardar cookies en este equipo.» y enlace a la ayuda | ninguno |

- Aviso fijo: «Este archivo permite entrar en esa cuenta de YouTube. Usa una cuenta secundaria y no lo compartas.»
- Nunca se muestran cuenta, nombres de cookies, valores, nombre del archivo ni ruta.
- Al guardar: «Cookies guardadas. Ya puedes reintentar la descarga.» Si el archivo traía otros sitios: «Se descartaron 214 cookies de
  otros sitios.» No se reinicia nada.
- «Quitar» pide confirmación. Si hay un archivo en `.env`, avisa: «Volverá a usarse el archivo de `.env`.»
- Quitar no cierra la sesión en YouTube. La confirmación lo dice: «Si alguien pudo copiar el archivo, cierra la sesión desde tu cuenta.»
- Los errores de «inicia sesión» dejan de citar `MUSICA_COOKIES` y dicen «Agrega tus cookies en Ajustes.» El aviso superior lleva ahí.

### 3.2 Dónde se guarda

| Forma de uso | Lugar |
|---|---|
| Docker | Volumen propio `privado`, montado en `/config`; archivo `/config/privado/youtube-cookies.txt` |
| Linux o WSL sin Docker | `$XDG_CONFIG_HOME/md-time/privado/` o `~/.config/md-time/privado/` |
| Windows sin Docker | `%LOCALAPPDATA%\MD-Time\privado\` |

- Nunca en la carpeta de datos ni en la de música: en Windows ahí no se aplica `0600` y puede haber copias en la nube.
- `MUSICA_PRIVADO` cambia el lugar; lo usan Docker y las pruebas, no hace falta documentarlo para el usuario.
- Carpeta `0700`, archivo `0600`. En Windows valen los permisos de `%LOCALAPPDATA%` (tu usuario, el sistema y los administradores).
- `docker compose down` y reconstruir conservan el volumen. `docker compose down -v` o borrar los datos de Docker Desktop lo eliminan.
- Si el lugar no se puede usar, la app arranca igual y solo desactiva esta función.

### 3.3 Qué se acepta

1. Cuerpo de 1 a 1 048 576 bytes, texto UTF-8 (con o sin BOM, saltos de Windows o Linux) y sin caracteres nulos.
2. Primera línea con contenido: `# Netscape HTTP Cookie File` o `# HTTP Cookie File`.
3. Cada cookie: 7 campos con tabulador, banderas `TRUE`/`FALSE`, ruta que empieza por `/`, vencimiento numérico, sin caracteres de control.
   Se admite `#HttpOnly_`.
4. **Solo se guardan** `youtube.com` y sus subdominios, comparando el dominio exacto o terminado en `.youtube.com`. El resto se descarta en
   memoria y nunca llega al disco. Filtrar es mejor que rechazar: muchas extensiones exportan todos los sitios.
5. Tiene que haber una cookie de sesión vigente (`SAPISID`, `__Secure-3PAPISID` o `LOGIN_INFO`).

Si algo falla, **se conserva el archivo anterior**. La app escribe un archivo nuevo ya filtrado, no una copia del recibido. Lo escribe en un
temporal `0600` de la misma carpeta, lo valida, lo sincroniza y lo cambia de una vez con `os.replace`. Rechaza enlaces simbólicos.

Fallo existente que se corrige: `cookies.py` usa `endswith("youtube.com")`, que también acepta `notyoutube.com`.

### 3.4 Si ya hay `MUSICA_COOKIES`

Orden: **1) el archivo guardado desde la app; 2) `MUSICA_COOKIES`; 3) ninguno.** Manda lo último que el usuario hizo en pantalla.

- La app nunca modifica ni borra el archivo de `MUSICA_COOKIES`.
- Un archivo de la app vencido o rechazado no pasa en silencio al de `.env`: se avisa. Solo «Quitar» vuelve a `.env`.
- `MUSICA_COOKIES_MODE` y `compose.cookies.yaml` siguen funcionando. Quien ya los usa no tiene que hacer nada.

### 3.5 API

| Petición | Respuesta |
|---|---|
| `GET /api/integrations` | Lo de hoy más `source`: `none`, `app` o `env`, y `can_save`: `true` o `false` |
| `PUT /api/cookies` con `application/octet-stream` | `200 {"cookies": {…}, "ignored": 214}` |
| `DELETE /api/cookies` | `200 {"cookies": {…}}`, también si no había nada |

Errores `422`: `cookies_invalid`, `cookies_no_session`, `cookies_expired` e `invalid_request` (tamaño). `500 cookies_not_saved` si falla el disco.
Los mensajes son fijos: nunca citan una línea, un dominio ni la ruta. Las tres respuestas llevan `Cache-Control: no-store`.

Se envían bytes y no JSON porque el manejador de errores de validación devuelve `exc.errors()`, que puede incluir lo recibido.
`text/plain` y `multipart` quedan prohibidos: otra web podría enviarlos sin consulta previa del navegador.

### 3.6 Uso sin reiniciar

- Cada descarga usa una copia temporal. Si se quitan o reemplazan durante una descarga, esa termina con su copia y la siguiente usa lo nuevo.
- Si el archivo desaparece justo al empezar, se trata como «sin cookies», no como error interno.
- Un aviso de rechazo que llega de una descarga con las cookies viejas **no** marca como rechazadas las nuevas.
- Los valores reemplazados siguen tapándose en los mensajes hasta cerrar la app, porque una descarga en curso aún puede citarlos.

## 4. Seguridad: qué cambia

**Antes:** la app solo leía un archivo ajeno y ninguna ruta de la API recibía cookies. La spec `generos-recomendaciones` lo prohibía
(líneas 34, 35 y 223). **Ahora:** la API puede recibirlas y la app guarda su propia copia. Es un cambio real: hay una entrada nueva y una copia
más de una sesión de Google. Se acepta porque evita editar archivos y la salida sigue cerrada: **no existe ninguna ruta que devuelva el contenido.**

| Amenaza | Defensa | Qué queda |
|---|---|---|
| Otra web intenta ponerlas o quitarlas | `TrustedHost`; `Sec-Fetch-Site`; en PUT y DELETE, Origin propio **obligatorio** (`Sec-Fetch-Site: same-origin` no lo sustituye; solo admite el `Origin: null` de Firefox si va con esa cabecera); tipo que exige consulta previa; sin CORS | Nada conocido |
| Otra web intenta leerlas | No hay lectura; `Cross-Origin-Resource-Policy`; `no-store` | Nada conocido |
| Otro programa de tu equipo | No puede leerlas por la API | Puede fingir el Origin y cambiarlas o quitarlas. Si corre con tu usuario o usa Docker, puede leer el archivo. Igual que antes |
| Registros y errores | No se registra el cuerpo; mensajes fijos; `redact` cubre ruta, nombre y valores | Nada conocido |
| Service worker y caché | `sw.js` no toca `/api`; `no-store`; la interfaz no usa `localStorage` ni IndexedDB y vacía el selector al terminar | El archivo exportado sigue en Descargas: la app recuerda borrarlo |
| Fallo en ffmpeg o yt-dlp | Contenedor sin privilegios; solo se guarda YouTube | Podría leer las cookies, como hoy con el overlay, y ahora también cambiarlas |
| Copias en la nube | Fuera de datos y música | Una copia completa del equipo las incluye |

No se cifra: la clave tendría que estar junto al archivo y daría una falsa seguridad. Se dice así en la documentación.

## 5. Carpetas

### 5.1 Qué puede hacer la app

Docker conecta las carpetas **antes** de arrancar la app. **Desde dentro no se pueden cambiar**, y no habrá un botón que lo prometa.

«Tus carpetas» muestra, para descargas y música: ruta real, si existe, si se puede leer, si se puede escribir y cuántas pistas o archivos hay.

- Botón «Volver a comprobar». En datos se escribe y borra un temporal; en música **no se escribe nada**, solo se consulta el permiso.
- «Cambiar carpetas» explica los pasos: en Windows con Docker, «Abre `Instalar.cmd` otra vez»; en Linux, `./start.sh --configurar`.
- En Docker la ruta real llega por dos variables informativas de `compose.yaml`. Se muestran como texto y nunca se usan para abrir archivos.
- API: `POST /api/folders/check` con `{}`. No recibe rutas. Solo hay una comprobación a la vez: otra petición no espera y recibe `409 folders_busy`; la pantalla lo muestra como aviso (no como avería) con «Volver a comprobar».

### 5.2 Elegirlas al instalar (Windows con Docker)

`Instalar.cmd`, en la raíz, se abre con doble clic. También sirve para actualizar y para cambiar carpetas.

1. Comprueba Docker Desktop. Si falta, muestra la página oficial y termina; no descarga programas.
2. Pregunta dos carpetas con el selector de Windows. Propone `Música\MD-Time` para descargas y `Música` para tu música.
3. Comprueba, muestra un resumen y pide confirmación.
4. Escribe `.env`, construye y arranca con Docker, instala los accesos del menú Inicio y abre la app.

En Linux, `./start.sh --configurar` hace las dos preguntas en la terminal y escribe el mismo `.env`. Sin configurar, `start.sh` conserva sus valores actuales.

### 5.3 No perder ni mezclar bibliotecas

- El asistente **nunca** mueve, copia, une ni borra música o bibliotecas. Solo cambia a qué carpeta apunta `.env`.

| Carpeta de descargas elegida | Qué hace |
|---|---|
| No existe o está vacía | La crea si falta: biblioteca nueva |
| Tiene `musica.db` | «Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.» |
| Tiene otras cosas | No la usa directamente; propone la subcarpeta `MD-Time` |
| Es la de música, o contiene a la de música | La rechaza |
| Está dentro de la de música | La acepta; la app ya omite sus carpetas internas |
| OneDrive u otra nube | Avisa y recomienda otra |
| Red, `\\wsl$` o raíz de un disco | La rechaza |

- Si cambia una biblioteca existente: «Tu biblioteca actual (RUTA) no se borra, pero dejarás de verla hasta que vuelvas a elegirla.» «No» es la opción por defecto.
- No cambia carpetas con descargas o conversiones en curso en **cualquier** MD-Time de Docker.
- **Otros MD-Time en Docker.** Busca todos los contenedores de MD-Time, en marcha o parados y con el nombre que tengan (`md-time-app-1`, `md-time-main-app-1`…):
  etiqueta de Compose «servicio `app`» más la señal propia de la imagen (puerto 8765 y `MUSICA_DIR=/data`), así otro proyecto con un servicio `app`
  (por ejemplo `nihon-time-app-1`) ni se detecta ni se toca. Si alguno no es el de esta carpeta y este proyecto, los enseña todos y pregunta con «No» por defecto.
  Dos MD-Time no pueden usar la misma biblioteca a la vez: si el usuario acepta, en Windows el instalador **detiene** el anterior (no lo borra, ni sus
  volúmenes) justo antes de arrancar el nuevo y, si el nuevo no arranca, lo vuelve a encender (y dice si no pudo). En Linux, `--configurar` solo escribe `.env`:
  al acabar indica los `docker stop` y `docker start` que hacen lo mismo a mano.
  **No se pudo mirar Docker** (`ps` o `inspect` fallan, tardan o devuelven algo roto) no es lo mismo que «no hay contenedores»: en Windows y en Linux
  pregunta antes de seguir, con «No» por defecto. Docker no instalado en Linux es un uso válido sin Docker y ahí no pregunta.
  **Mismo proyecto de Compose desde otra carpeta o desde WSL** (el caso del autor: ambos son `md-time`). Compose **recrea** ese contenedor al arrancar el nuevo,
  así que su `docker start` puede no existir ya. La pregunta lo dice: ese MD-Time será **sustituido**, su biblioteca y su música no se borran, y cómo volver a
  usarlo (su carpeta y los pasos para Windows o para la distro de WSL); no promete reencenderlo. Antes de construir, el instalador conserva su imagen como
  `md-time-app:anterior` (la construcción reutiliza el nombre `md-time-app`); si no puede, lo dice y pregunta con «No» por defecto. Si el arranque falla: si el
  contenedor antiguo sigue existiendo, lo reenciende; si ya no existe, vuelve a poner su imagen con el nombre original y da los pasos exactos para su carpeta; si no
  se puede comprobar o restaurar, lo dice tal cual (nunca «quedó como estaba» si no es verdad). Un proyecto con otro nombre sigue como antes. Nunca `rm`, `down` ni
  borrar imágenes o volúmenes.
- Si no hay `.env`, pero sí `data/musica.db`, propone esa biblioteca: así no desaparece al actualizar desde una versión anterior.
- Guarda una copia `.env.anterior`, conserva las demás líneas y cambia el archivo de una vez (en Windows, `File.Replace` hace la copia y el cambio en el mismo paso).
  **Todo o nada:** si falla cualquier paso (archivo bloqueado, permisos, disco lleno), `.env` y `.env.anterior` quedan como estaban, sin temporales, y la carpeta
  de descargas que creó este intento se quita solo si sigue vacía (junto con los padres que creó; nunca de forma recursiva). Si ni eso se puede deshacer, el
  mensaje lo dice y nombra lo que quedó; «No se cambió nada» solo se dice cuando es verdad. Antes, comprueba con `docker compose config` que Docker
  entiende exactamente las rutas elegidas, incluidos acentos, espacios, `$`, `#` y apóstrofos.

## 6. Primera vez

1. Descarga el ZIP, lo descomprime y abre `Instalar.cmd`. Acepta las carpetas propuestas.
2. Se abre MD-Time en **Link**, vacío: sin biblioteca, cola, favoritos, reglas propias ni cookies.
3. No sale ningún aviso de cookies: son opcionales. Archivos muestra la música de **esa** persona.

Dos obstáculos encontrados, incluidos en el plan:

- **Nombre del contenedor.** Los scripts buscan `md-time-app-1`, pero Docker toma el nombre de la carpeta. Un ZIP crea `MD-Time-main` y el botón ⏻ no lo
  encontraría. Se fija `name: md-time` en `compose.yaml`; para el autor el nombre no cambia.
- **Proyecto en una carpeta de Windows.** Si el puerto cambia, `MD-Time.ps1` solo sabe recrear el contenedor desde WSL. Debe admitir también `C:\…`.

## 7. Datos personales en archivos versionados

| Archivo:línea | Qué hay | Propuesta |
|---|---|---|
| `README.md:125,160` | Ruta con el usuario de Windows | Se va al reescribirlo; ejemplos con `TU-USUARIO` |
| `AGENTS.md:52,54` | Ruta del usuario de Windows | `/mnt/c/Users/<usuario>`; la real ya está en la configuración global privada |
| `backend/tests/test_locations.py:33`, `test_safety.py:309` | Usuario real de Windows | `C:\Users\usuario` |
| `.opencode/specs/pwa-musica/contrato.md:485` | Ruta real de datos | Quitar la línea |
| `.opencode/specs/reglas-nombre/plan.md:24-35` | Tamaño y gustos de la biblioteca real | Resumir sin cifras ni «mi_musica» |
| `.opencode/specs/flac/plan.md:3-4` | Archivos por formato y espacio libre en C: | Quitar |
| `.opencode/tasks/` | Rutas, carpeta de cookies, nombres y tamaño de la biblioteca | Ya no se versionan |
| `.opencode/tasks/generos-capturas/*.png` | 9 capturas; miré las 4 de escritorio y solo tienen datos de prueba | Ya se quitan en `0af2c09`, pendiente de integrar |

Revisado y limpio: `compose*.yaml`, `Dockerfile`, `windows/`, `start.*`, el frontend y sus iconos. `catalog.py` trae nombres públicos de
series y juegos; son reglas de fábrica útiles para todos. Se conservan `KamenDeku/MD-Time` y las rutas genéricas.

**Historial de git, solo informativo:** esas rutas, las capturas y el correo del autor en sus commits seguirán visibles en versiones antiguas.
La revisión previa no encontró cookies, `.env` ni claves en él. Aquí no se propone reescribirlo. Para commits futuros se puede usar el correo privado de GitHub.

## 8. README

Textos completos en `plan.md`, fase 5. Orden: qué es; qué necesitas; instalar (Windows con Docker); iniciar y apagar; actualizar; cookies; problemas comunes;
quitar; Linux y sin Docker; más información. Sin la palabra «Anki» y sin explicar puertos, registro ni API.

Lo técnico pasa a `docs/instalacion-avanzada.md`, `docs/windows.md`, `docs/cookies.md` y `docs/desarrollo.md`.

«Anki» pasa a «otro programa» en `compose.yaml:6`, `start.ps1:36`, `windows/MD-Time.ps1:3,136`, `frontend/public/offline.js:83` y
`backend/app/config.py:46`. Los informes antiguos no se reescriben por esto.

## 9. Criterios de aceptación

- A1. Subir un archivo válido deja el estado «activas» sin reiniciar; la siguiente descarga puede usarlo.
- A2. Un archivo con YouTube y otros sitios guarda solo YouTube: ningún valor ajeno aparece en disco, respuestas ni registros.
- A3. Un archivo inválido, vencido, vacío, de más de 1 MiB o de `notyoutube.com` se rechaza y el anterior queda idéntico.
- A4. Ningún endpoint, evento, registro o error contiene un valor, el nombre del archivo ni su ruta.
- A5. PUT y DELETE sin Origin (también con `Sec-Fetch-Site: same-origin`), con Origin ajeno, con `Origin: null` sin `Sec-Fetch-Site: same-origin` o desde otra web: `403`. Con `Origin: null` y `same-origin`: pasa. El tipo se compara completo: `application/octet-stream-x` → `415`. `text/plain`, JSON y multipart en PUT: `415`.
- A6. En Linux: carpeta `0700` y archivo `0600`, también con un usuario de Docker distinto de 1000. Sobrevive a recrear el contenedor.
- A7. El archivo de `MUSICA_COOKIES` conserva hash y fecha tras subir, reemplazar y quitar.
- A8. Ajustes se usa con teclado y a 360 px de ancho sin desbordar.
- A9. Comprobar carpetas no escribe en la de música y distingue «no existe» de «sin permiso».
- A10. Cada fila de §5.3 tiene prueba; cancelar el asistente no cambia nada.
- A11. Instalar desde un ZIP en `C:\` con acentos y espacios en la ruta funciona, incluido el botón ⏻.
- A12. `git grep -iE '<usuario de Windows>|<usuario de Linux>'` no da resultados fuera de esta spec; `git grep -i ankiconnect` tampoco.
- A13. Alguien que no conoce el proyecto instala y abre MD-Time solo con el README.

## 10. Sin comprobar

- No ejecuté la app, Docker ni PowerShell: era una tarea de lectura. La creación del volumen, las comillas de `.env` y `Instalar.cmd` hay que probarlas de verdad.
- No miré `.env`, cookies reales ni la biblioteca real.
- El texto exacto del aviso de Windows al abrir un `.cmd` descargado se confirma en la fase 6.

## 11. Decisiones del usuario (2026-12-19)

1. Las notas internas (`.opencode/tasks`) dejan de publicarse: **sí**, ya hecho.
2. Instalador de doble clic para Windows: **sí**.
