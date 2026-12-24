# Otras formas de instalar

Esta página es para Linux, WSL, para quien no quiere Docker y para quien necesita ajustar algo a mano.
Si usas Windows con Docker Desktop, te basta el [README](../README.md).

Contenido: [Docker en Linux o WSL](#con-docker-linux-wsl-o-windows-a-mano) · [Sin Docker](#sin-docker) ·
[Elegir las carpetas](#elegir-las-carpetas) · [Puerto](#puerto) · [Instalar como aplicación (PWA)](#instalar-como-aplicación-pwa) ·
[Actualizar y reconstruir](#actualizar-y-reconstruir)

## Con Docker (Linux, WSL o Windows a mano)

Solo necesitas Docker (en Windows, Docker Desktop abierto). Desde la carpeta del proyecto:

```sh
./start.sh --configurar          # una vez: elige las carpetas (escribe .env)
docker compose up -d --build     # arrancar o actualizar
docker compose down              # detener
```

Abre http://127.0.0.1:8780 (o el puerto que muestre el arranque; ver [Puerto](#puerto)).

- Lo descargado queda en `./data`, o en la carpeta que pongas en `.env` (`MUSICA_DIR`). Tu música se monta, con
  escritura (para corregir nombres), desde `./music-local`, o desde `MUSICA_LOCAL`.
- **Docker no crea esas carpetas por ti.** Así nunca se llena una carpeta que no es la tuya. Antes del primer arranque
  usa `./start.sh --configurar` o crea `./data` y `./music-local` (`mkdir data music-local`). Si faltan,
  `docker compose up` falla diciendo que la ruta no existe.
- Si al arrancar la app no puede escribir en la carpeta de datos, sale con **código 3** y un aviso en español en el
  registro (`docker compose logs`). Suele ser un tema de permisos de la carpeta.
- Si tu usuario no es el 1000 (`id -u`), agrega `UID=` y `GID=` en `.env`.
- `compose.yaml` fija `name: md-time`, así el contenedor se llama siempre `md-time-app-1`, aunque la carpeta tenga
  otro nombre (por ejemplo, la de un ZIP).
- **Otra copia del proyecto (un worktree, una prueba):** usa siempre `docker compose -p <otro-nombre> ...`. Sin `-p`,
  Compose reemplazaría la app real, porque el proyecto se llama igual.
- Las cookies de YouTube desde Ajustes se guardan en un volumen propio de Docker. Más en [cookies.md](cookies.md).
- A mano, con otro puerto: `MUSICA_PUERTO=8785 docker compose up -d --no-build`.

En Windows, el acceso **MD-Time**, el botón ⏻ y los permisos del navegador se explican en [windows.md](windows.md).

## Sin Docker

Requisitos:

- **Python 3.11 o superior** (probado con 3.13).
- **Node.js 22 o superior** con npm. yt-dlp lo usa como motor JavaScript para YouTube;
  `/api/health` avisa si falta o es viejo.
- **ffmpeg y ffprobe** en el PATH. Sin ellos no se puede descargar ni editar.
  - Linux / WSL: `sudo apt install ffmpeg`
  - Windows: `winget install Gyan.FFmpeg` (o descárgalo y agrégalo al PATH).

Cómo arrancar. Linux o WSL:

```sh
./start.sh
```

Windows (PowerShell):

```powershell
.\start.ps1
```

El script crea `backend/.venv`, instala las dependencias, compila el frontend y arranca el servidor. Abre en el
navegador la dirección que muestra al final (normalmente **http://127.0.0.1:8780**). Para detenerlo, pulsa `Ctrl+C`
en la terminal.

- El servidor solo escucha en `127.0.0.1`. No está pensado para exponerse a la red.
- El venv de Linux no sirve en Windows y al revés: cada sistema crea el suyo en `backend/.venv`.

## Elegir las carpetas

MD-Time usa dos carpetas: la de **descargas y biblioteca** (por defecto `~/Musica-app`; con Docker, `./data`) y la de
**tu música** (por defecto `~/Music`; con Docker, `./music-local`).

- Lo más fácil: `./start.sh --configurar` (Linux o WSL). Hace las dos preguntas en la terminal y escribe `.env`.
  Nunca mueve, copia, une ni borra música o bibliotecas; solo cambia a qué carpeta apunta `.env`. En Windows con
  Docker lo hace `Instalar.cmd`.
- A mano: crea un archivo `.env` en la raíz del proyecto (está en `.gitignore`):

  ```sh
  MUSICA_DIR=/home/tu-usuario/Música/MD-Time
  MUSICA_LOCAL=/home/tu-usuario/Música
  ```

  `start.sh` y `start.ps1` leen ese archivo al arrancar, y Docker Compose también. Los valores pueden ir entre
  comillas simples o dobles. También puedes exportar las variables a mano.
- En WSL, `~/Musica-app` y `~/Music` están dentro de Linux. Para verlas desde el Explorador de Windows usa `\\wsl$\...`,
  o define carpetas de Windows con rutas `/mnt/c/Users/TU-USUARIO/...`.
- En Docker las rutas de Windows se escriben así: `MUSICA_DIR=C:\Users\TU-USUARIO\Music\musica`.
- Ajustes (pestaña de la app) muestra las dos carpetas y las comprueba, pero no las cambia: se eligen antes de abrir
  la app.
- Con la app abierta, si cambias `.env`, vuelve a arrancar.

## Puerto

MD-Time prefiere **127.0.0.1:8780**. Se dejó de usar el 8765 porque otro programa de Windows escucha ahí y MD-Time
no arrancaba. El 8780 queda lejos de los puertos que ya usan otros programas y así la PWA instalada casi siempre
conserva la misma dirección.

Si el 8780 también está ocupado, se usa **el siguiente libre hasta el 8789**; cada arranque vuelve a empezar por el
8780. Si los diez están ocupados, da un error claro.

- `start.sh` y `start.ps1` hacen la búsqueda y muestran la dirección real. `./start.sh --puerto` (o
  `.\start.ps1 -Puerto`) solo imprime el puerto que usarían.
- Con `MUSICA_PORT=<n>` (en `.env` o en el entorno) se fija el puerto: se respeta y, si está ocupado, falla en vez de
  buscar otro.
- Con Docker, `compose.yaml` publica `127.0.0.1:${MUSICA_PUERTO:-8780}:8765`. Dentro del contenedor sigue siendo el
  8765. En Windows, el acceso **MD-Time** elige el puerto libre (ver [windows.md](windows.md#puerto-ocupado)).
- **PWA ya instalada en 8765 u 8766:** la app instalada está ligada a su dirección. Instálala de nuevo desde
  `http://127.0.0.1:8780` (y desinstala la vieja). Si MD-Time acabó en otro puerto, esa PWA no la abrirá: usa la
  ventana que abre `MD-Time.ps1`.

## Instalar como aplicación (PWA)

Con el servidor arrancado, abre **http://127.0.0.1:8780** en Edge o Chrome (Windows o Linux):

- Edge: menú `…` → **Aplicaciones** → **Instalar este sitio como una aplicación**.
- Chrome: icono de instalar en la barra de direcciones, o menú `⋮` →
  **Transmitir, guardar y compartir** → **Instalar página como aplicación**.

**La PWA no arranca el servidor**: es solo la ventana de la app. Antes de abrirla ejecuta `./start.sh`, `.\start.ps1` o
`docker compose up -d` (en Windows con Docker, el botón ⏻ de la pantalla de apagado lo hace por ti). Si está apagado verás
una página que lo indica, con un botón **Reintentar**.

Instálala siempre desde la misma dirección: para el navegador, `localhost` y `127.0.0.1` son aplicaciones distintas.

## Actualizar y reconstruir

- Baja los cambios y vuelve a arrancar: `start.sh` y `start.ps1` recompilan; con Docker,
  `docker compose up -d --build`. En Windows con Docker basta con abrir `Instalar.cmd` otra vez.
- Después recarga con `F5` o cierra y abre la app. La app no se recarga sola, para no interrumpir una edición. No hace
  falta reinstalar la PWA; si el nombre o el icono no cambian, el navegador puede tardar en refrescarlos (o desinstálala
  y vuelve a instalar).
- **Periódicamente**, reconstruye desde cero con `docker compose build --pull --no-cache` para renovar la imagen base
  y ffmpeg. Hazlo también después de actualizar yt-dlp; luego arranca normalmente con `docker compose up -d`.
- Una actualización o `docker compose down` conserva tus cookies de YouTube; `docker compose down -v` las borra
  (ver [cookies.md](cookies.md#dónde-se-guardan)).
