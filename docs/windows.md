# MD-Time en Windows (con Docker)

Cómo funciona por dentro lo que instala `Instalar.cmd`. Si solo quieres instalar, mira el [README](../README.md). Para la app de Windows (.exe) sin Docker, mira [Windows .exe](windows-exe.md).

Contenido: [Qué hace Instalar.cmd](#qué-hace-instalarcmd) · [Tus carpetas y tus bibliotecas](#tus-carpetas-y-tus-bibliotecas) ·
[Accesos y botón ⏻](#accesos-y-botón-) · [Aviso del navegador](#aviso-del-navegador-la-primera-vez) ·
[Arranque en frío](#arranque-en-frío) · [Puerto ocupado](#puerto-ocupado) · [Registro](#registro) ·
[Actualizar](#actualizar) · [Instalar a mano](#instalar-a-mano) · [Quitar](#quitar)

## Qué hace Instalar.cmd

`Instalar.cmd` está en la raíz y se abre con doble clic. Sirve para instalar, para actualizar y para cambiar de
carpetas. Usa `-ExecutionPolicy Bypass` solo en ese proceso: no cambia la política de ejecución del equipo.

1. **Docker Desktop.** Comprueba que esté instalado, en marcha y con «docker compose». Si falta, abre la página oficial y
   termina; nunca descarga programas.
2. **Carpetas.** Pregunta dos carpetas: las descargas y la biblioteca de MD-Time (propone `Música\MD-Time`) y tu música
   (propone `Música`). Cada pregunta tiene **Sí** (usar la propuesta), **No** (elegir otra con el selector de Windows)
   y **Cancelar** (salir sin cambiar nada). Después enseña un resumen y pide confirmar.
3. **Construir y arrancar.** Escribe `.env`, construye la imagen y arranca el contenedor con `docker compose`.
   La primera vez tarda varios minutos. Si el puerto 8780 está ocupado usa el siguiente libre hasta el 8789.
4. **Accesos.** Instala los accesos del menú Inicio y abre MD-Time.

Si algo falla, el mensaje dice qué pasó y no deja nada a medias: `.env` queda como estaba.

## Tus carpetas y tus bibliotecas

El instalador **nunca** mueve, copia, une ni borra música o bibliotecas. Solo cambia a qué carpeta apunta `.env`.

| Carpeta de descargas elegida | Qué hace |
|---|---|
| No existe o está vacía | La crea si falta: biblioteca nueva |
| Tiene `musica.db` | «Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.» |
| Tiene otras cosas | No la usa directamente; propone la subcarpeta `MD-Time` |
| Es la de música, o contiene a la de música | La rechaza |
| Está dentro de la de música | La acepta; la app ya omite sus carpetas internas |
| OneDrive u otra nube | Avisa y recomienda otra |
| Red, `\\wsl$` o raíz de un disco | La rechaza |

- Si cambias una biblioteca existente: «Tu biblioteca actual (RUTA) no se borra, pero dejarás de verla hasta que vuelvas
  a elegirla.» «No» es la opción por defecto.
- No cambia carpetas si hay descargas o conversiones en curso en cualquier MD-Time de Docker.
- Si no hay `.env` pero sí `data\musica.db`, propone esa biblioteca: así no desaparece al actualizar desde una versión
  anterior.
- Guarda una copia `.env.anterior`, conserva las demás líneas y cambia el archivo de una vez. Si falla un paso, `.env`
  y `.env.anterior` quedan como estaban. Antes comprueba con `docker compose config` que Docker entiende las rutas
  elegidas (acentos, espacios, `$`, `#` y apóstrofos).
- **Otros MD-Time en Docker.** Si encuentra otro contenedor de MD-Time (en marcha o parado, con el nombre que tenga),
  te lo enseña y pregunta, con «No» por defecto. Dos MD-Time no pueden usar la misma biblioteca a la vez. Si aceptas,
  el anterior se **detiene** (no se borra, ni sus volúmenes) justo antes de arrancar el nuevo, y si el nuevo no
  arranca, se vuelve a encender. Otro proyecto que también tenga un servicio `app` no se toca.
- Si el otro MD-Time es del mismo proyecto de Compose (`md-time`) pero de otra carpeta o de WSL, Compose lo **recrea**
  al arrancar el nuevo. La pregunta lo dice, y antes de construir el instalador conserva su imagen como
  `md-time-app:anterior`. Su biblioteca y su música no se borran.
- Si no se pudo mirar Docker, el instalador pregunta antes de seguir, con «No» por defecto.

Cambiar de carpetas es repetir `Instalar.cmd`. Desde dentro de la app no se pueden cambiar: Docker conecta las carpetas
antes de arrancarla. La pestaña **Ajustes → Tus carpetas** solo las muestra y las comprueba.

## Accesos y botón ⏻

Con Docker en Windows, MD-Time se enciende y se apaga con un botón ⏻, «como una computadora». El instalador crea el
contenedor la primera vez; después los accesos solo lo encienden y lo apagan.

- **Encender:** abre la PWA o la dirección de MD-Time con el servidor apagado: sale la pantalla «MD-Time está apagado»
  con un botón ⏻ grande. Púlsalo: enciende Docker Desktop si hace falta, arranca el contenedor y la página entra sola
  (espera hasta 4 minutos; si a los 20 s no hay señales, te dice qué revisar).
- **Apagar:** en la app, el botón ⏻ al final de la navegación pide confirmación (avisa si hay descargas o conversiones
  en curso y cuántas), detiene MD-Time y pasa a la pantalla de encendido. Docker Desktop solo se apaga si lo encendió
  MD-Time y no queda otro contenedor.
- **Usar sin la app:** doble clic en **MD-Time** (enciende y abre la ventana) o en **Detener MD-Time** (menú Inicio).
- Los accesos se crean sin administrador, en tu usuario: dos enlaces (`mdtime-encender:` y `mdtime-apagar:`, sin
  parámetros: nada de lo que traiga un enlace llega al script) y dos accesos del menú Inicio, **MD-Time** y **Detener
  MD-Time**. Si ya existe uno con ese nombre (por ejemplo, la PWA instalada) usa «MD-Time (Docker)». Se puede repetir; los
  accesos que una versión anterior dejó en el escritorio se quitan.
- Los scripts se copian a `%LOCALAPPDATA%\MD-Time` y se ejecutan desde ahí.
- Fuera de Windows los botones ⏻ no aparecen y la pantalla de apagado es la de siempre (`./start.sh`, `.\start.ps1`).

## Aviso del navegador (la primera vez)

Edge o Chrome preguntan «¿Abrir MD-Time?» (o el nombre del enlace). Marca «Permitir siempre que mdtime-encender /
mdtime-apagar abran este tipo de enlaces» y acepta. Si no aparece nada, MD-Time no se enciende: comprueba que corriste
el instalador.

Para volver a recibir el aviso, en Edge entra en `edge://settings/content/handlers` y en Chrome en
`chrome://settings/handlers` (o *Configuración → Privacidad → Configuración de sitios → Controladores de protocolo*), y
borra la regla.

## Arranque en frío

Docker recién encendido: si el contenedor sale nada más arrancar (Windows aún no conectó tus carpetas), `MD-Time.ps1`
lo detecta (mira cada 3 s), muestra «Esperando a que Windows conecte tus carpetas…» y repite `docker start` hasta 90 s en
total. Si sigue saliendo, avisa con el código de salida. Los avisos de error salen delante de las demás ventanas y no
bloquean otro clic en ⏻.

## Puerto ocupado

MD-Time prefiere el puerto 8780 y, si está ocupado, usa el siguiente libre hasta el 8789 (más en
[instalacion-avanzada.md](instalacion-avanzada.md#puerto)).

- `MD-Time.ps1` (acceso **MD-Time** o botón ⏻) elige el puerto libre. Si no es el que tenía el contenedor, lo vuelve a
  crear con `docker compose up -d --no-build --pull never --force-recreate` (nunca construye ni descarga; tus datos y tu
  música no cambian). Si el proyecto está en una carpeta de Windows lo hace desde ahí; si está en WSL, desde WSL con la
  misma distro, carpeta y archivos de compose.
- Si Docker dice que el puerto está ocupado, prueba el siguiente.
- Guarda el último puerto en `%LOCALAPPDATA%\MD-Time\ultimo-puerto.txt`.
- Si el puerto cambió, la ventana de MD-Time se abre sola en la dirección nueva (la página de «apagado» estaba en otra).
- La PWA instalada está ligada a su dirección: si MD-Time acabó en otro puerto, esa PWA no la abrirá. Usa la ventana que
  abre **MD-Time**.

## Registro

`%LOCALAPPDATA%\MD-Time\md-time.log`. Tiene tamaño limitado y no guarda datos personales.

## Actualizar

1. Descarga el ZIP nuevo y descomprímelo en la misma carpeta, aceptando reemplazar los archivos.
2. Abre `Instalar.cmd` y conserva tus carpetas. Reconstruye la imagen y vuelve a instalar los accesos.

Los botones ⏻ no reconstruyen nada: tras actualizar el código hay que pasar otra vez por `Instalar.cmd`, o ejecutar
`docker compose up -d --build` desde la carpeta del proyecto. Tu biblioteca y tu música no se borran. Una actualización
conserva también las cookies de YouTube (ver [cookies.md](cookies.md#dónde-se-guardan)).

## Instalar a mano

Solo si no quieres usar `Instalar.cmd` (por ejemplo, el contenedor ya existe desde WSL con
`docker compose up -d --build`). Windows no ejecuta scripts desde `\\wsl$` con `RemoteSigned`, así que primero se copian
los archivos a `%LOCALAPPDATA%\MD-Time` y se ejecutan ahí. Desde WSL, en la carpeta del proyecto:

```sh
D="$(wslpath "$(cmd.exe /c 'echo %LOCALAPPDATA%' 2>/dev/null | tr -d '\r')")/MD-Time"; mkdir -p "$D" && cp windows/*.ps1 frontend/public/favicon.ico "$D"/
```

y luego, en PowerShell de Windows:

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "$env:LOCALAPPDATA\MD-Time\Instalar-iconos.ps1"
```

Si actualizas los scripts de `windows/`, repite la copia y el instalador.

## Quitar

1. En la app, **Ajustes → Cookies de YouTube → Quitar** (si las habías puesto).
2. Quita los accesos y los enlaces, en PowerShell de Windows:

   ```powershell
   powershell -NoProfile -ExecutionPolicy RemoteSigned -File "$env:LOCALAPPDATA\MD-Time\Instalar-iconos.ps1" -Quitar
   ```

   Borra solo lo que creó: los accesos del menú Inicio, las dos claves de `HKCU\Software\Classes` (solo si llevan su
   marca), los archivos copiados que no hayan cambiado (si alguno cambió o no consta como suyo, lo deja y avisa) y
   `ultimo-puerto.txt`. La carpeta de datos, el registro y el archivo de Docker no se tocan.
3. Para quitar también el contenedor, en la carpeta del proyecto: `docker compose -p md-time down`. Eso **conserva** el
   volumen de cookies; `down -v` lo borra. Después puedes borrar la carpeta del proyecto.

Tu música y tus descargas no se borran en ningún paso: viven en las carpetas que elegiste.
