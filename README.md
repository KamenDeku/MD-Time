# MD-Time

MD-Time descarga audio o video desde un enlace, lo edita y lo guarda en tu computadora. Se usa en una ventana o en el navegador, y todo queda en tu equipo.

## ¿Cuál elijo?

| Versión | Para quién | Qué necesita |
|---|---|---|
| **App de Windows (.exe)** | **Recomendada** en Windows 10 y 11 | Nada más: no necesita Docker, WSL ni Python |
| **Docker** | Linux, o Windows si ya usas Docker | [Docker Desktop](https://www.docker.com/products/docker-desktop/) abierto |
| **PWA** (app desde el navegador) | Quien usa la versión de Docker y quiere un icono propio | Docker. No es una descarga aparte: es la versión de Docker instalada como app desde Chrome, Edge o Brave |

La app de Windows ya abre su propia ventana, así que no necesita la PWA.

## App de Windows (.exe)

### Instalar

1. Abre la [página de versiones](https://github.com/KamenDeku/MD-Time/releases/latest) y descarga el archivo `MD-Time-Instalador-<versión>.exe`. Si todavía no aparece ninguno, usa la opción con Docker.
2. Ábrelo. Windows SmartScreen puede avisar porque el instalador **no está firmado**. Pulsa **«Más información»** → **«Ejecutar de todas formas»**.
3. Al abrirse MD-Time por primera vez, elige tus dos carpetas: la de descargas y biblioteca, y la de tu música.

### Usar

- **Abrir:** menú Inicio → **MD-Time**. Si también tienes la versión con Docker, esta se llama **MD-Time (app)**.
- **Apagar:** botón ⏻ (**Apagar MD-Time**) → **Apagar**.
- **Cambiar carpetas:** **Ajustes → Tus carpetas → Cambiar**. La app se reinicia y no mueve ni borra tu música.
- **Cookies:** mira [Cookies de YouTube](#cookies-de-youtube-opcional).
- **Buscar actualizaciones:** **Ajustes → Buscar actualizaciones**. Si hay una nueva, pulsa **Descargar**, abre el instalador nuevo encima del anterior y conservas tus carpetas y tu biblioteca.

### Desinstalar

1. Abre Configuración de Windows → **Aplicaciones** → **MD-Time** → **Desinstalar**.
2. Te pregunta si quieres borrar también la configuración y las cookies. Tú decides.

Tu música y tu biblioteca no se borran.

## Docker

Necesitas Docker Desktop instalado y abierto, internet y varios GB libres. En Linux mira [Otras formas de instalar](docs/instalacion-avanzada.md): con `./start.sh` (y `./start.sh --configurar` para elegir las carpetas) también funciona sin Docker.

### Instalar en Windows

1. En la página de GitHub pulsa **Code** → **Download ZIP** y descomprímelo en una carpeta que vayas a conservar, por ejemplo `C:\MD-Time`. No lo abras desde dentro del ZIP.
2. Haz doble clic en **`Instalar.cmd`**. Si Windows avisa, comprueba que lo descargaste de aquí y elige continuar.
3. Elige tus dos carpetas (**Sí**, o **Yes**, acepta lo que propone) y confirma.
4. Espera: la primera vez tarda varios minutos. MD-Time se abre solo.

- **Iniciar:** menú Inicio → **MD-Time**. **Apagar:** botón ⏻ o **Detener MD-Time**.
- **Cambiar carpetas:** abre `Instalar.cmd` otra vez.
- **Actualizar:** descomprime el ZIP nuevo en la misma carpeta, reemplazando, y abre `Instalar.cmd`.

### Instalar la PWA (opcional)

1. Con MD-Time abierto en Chrome, Edge o Brave, pulsa el icono **Instalar** de la barra de direcciones.
2. Confirma. MD-Time queda como una app con su propio icono.

Más detalles en [Instalar como aplicación (PWA)](docs/instalacion-avanzada.md#instalar-como-aplicación-pwa).

### Quitar la PWA

1. Abre la app instalada.
2. Pulsa el menú **«⋯»** de su ventana → **Desinstalar**.
3. Otra forma: abre `chrome://apps` (o `edge://apps`), clic derecho sobre MD-Time → **Quitar** o **Desinstalar**.

Quitar la PWA no apaga ni borra la versión de Docker.

### Desinstalar la versión de Docker

1. En la app, **Ajustes → Cookies de YouTube → Quitar** (si las habías puesto).
2. Quita los accesos del menú Inicio. En PowerShell de Windows:

   ```powershell
   powershell -NoProfile -ExecutionPolicy RemoteSigned -File "$env:LOCALAPPDATA\MD-Time\Instalar-iconos.ps1" -Quitar
   ```

3. Quita el contenedor. En la carpeta del proyecto: `docker compose -p md-time down`.
4. Si quieres, borra la carpeta del proyecto.

Tu música y tus descargas no se borran en ningún paso. Detalles en [docs/windows.md](docs/windows.md#quitar).

## Pasar de Docker a la app de Windows

1. **Cierra y desinstala la versión de Docker** y la PWA, con los pasos de arriba. Las dos versiones no pueden usar la misma biblioteca a la vez.
2. **Instala el `.exe`** (mira [Instalar](#instalar)).
3. **Elige las mismas dos carpetas** que usabas: verás tus canciones de siempre.
4. **Vuelve a cargar tus cookies** en **Ajustes**, si las usabas.

## Cookies de YouTube (opcional)

Solo hacen falta si un video pide iniciar sesión. **Usa una cuenta secundaria:** el archivo permite entrar en ella y YouTube podría bloquearla.

1. Abre una ventana privada del navegador e inicia sesión en YouTube con esa cuenta.
2. Exporta las cookies de YouTube con una extensión que cree un archivo `cookies.txt` (formato Netscape). Después cierra la ventana.
3. En MD-Time abre **Ajustes → Cookies de YouTube → Elegir archivo**.
4. Cuando diga «Activas», borra el archivo de tu carpeta Descargas.

Para quitarlas, pulsa **Quitar** en el mismo sitio. MD-Time nunca muestra su contenido. [Más detalles](docs/cookies.md).

## Dónde queda lo que exportas

Lo que exportas (desde Biblioteca, el editor o **Archivos → Volumen**) se guarda como un archivo nuevo en tu **carpeta de música**. Nunca reemplaza otro: si el nombre ya existe, MD-Time agrega ` (2)`, ` (3)`… En **Archivos** ves tu música y tus descargas juntas; cuando una descarga ya tiene su copia exportada, solo sale la copia. La original sigue en la Biblioteca.

## Problemas comunes

| Qué pasa | Qué hacer |
|---|---|
| La biblioteca aparece vacía | Mira **Ajustes → Tus carpetas**. Si no es la tuya, cambia a la de antes |
| «Tu biblioteca ya está abierta en la app de Windows» | Cierra la que no uses (la de Windows o la de Docker) y abre la otra |
| Exportar dice que no puede guardar en la carpeta de música | Revisa **Ajustes → Tus carpetas**: la carpeta debe existir y tener permiso de escritura |
| Un video pide iniciar sesión | Agrega tus cookies en Ajustes |
| Las cookies caducaron | Exporta un archivo nuevo y pulsa **Reemplazar** |
| Docker: «Docker Desktop no está instalado» o «no está en marcha» | Instálalo o ábrelo y abre `Instalar.cmd` otra vez |
| Docker: «Los puertos 8780 a 8789 están ocupados» | Cierra los programas que los usan y abre `Instalar.cmd` otra vez |
| Docker: el botón ⏻ no hace nada | Abre `Instalar.cmd` otra vez y acepta el permiso del navegador |
| Se abre con otra dirección | Otro programa usaba la habitual. Usa la ventana que abre MD-Time |

## Más información

[Otras instalaciones](docs/instalacion-avanzada.md) · [Windows](docs/windows.md) · [Cookies](docs/cookies.md) · [Desarrollo y API](docs/desarrollo.md)
