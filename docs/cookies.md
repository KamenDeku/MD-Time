# Cookies de YouTube

Son opcionales. Sirven para videos que piden sesión (edad, privados compartidos contigo, verificación anti-bots). Sin
ellas la app funciona igual.

**Usa una cuenta secundaria.** El archivo de cookies equivale a una sesión de esa cuenta: quien lo tenga puede entrar
en ella, y YouTube puede marcar o bloquear una cuenta usada con herramientas automáticas.

## Poner las cookies desde la app

1. Abre una **ventana privada** del navegador, inicia sesión con la cuenta secundaria y abre
   `youtube.com/robots.txt` en esa misma pestaña (así YouTube no rota las cookies).
2. Exporta las cookies de YouTube con una extensión que cree un archivo `cookies.txt` en formato Netscape. La extensión
   debe tener permiso para ventanas privadas. Después **cierra la ventana privada**.
3. En MD-Time abre **Ajustes → Cookies de YouTube → Elegir archivo**.
4. Cuando diga «Cookies activas», borra el archivo de tu carpeta Descargas.

Para cambiarlas pulsa **Reemplazar**; para quitarlas, **Quitar**. Se usan sin reiniciar: la siguiente descarga ya las
usa.

### Elegir una extensión

README no recomienda una extensión concreta porque estas extensiones leen tus sesiones y pueden cambiar de dueño.
Antes de instalar una:

- Prefiere una de código abierto, con muchos usuarios y actualizaciones recientes.
- Comprueba que pide permiso solo para exportar cookies, y que el archivo sale en formato Netscape (la primera línea es
  `# Netscape HTTP Cookie File`).
- Actívala solo en la ventana privada y desinstálala cuando termines.

## Qué se guarda y qué no

- MD-Time **solo guarda las cookies de `youtube.com`** y sus subdominios. Si el archivo trae otros sitios, se descartan
  en memoria y nunca llegan al disco («Se descartaron 214 cookies de otros sitios»).
- Tiene que haber una cookie de sesión vigente (`SAPISID`, `__Secure-3PAPISID` o `LOGIN_INFO`).
- Límite: 1 MiB, texto UTF-8, primera línea `# Netscape HTTP Cookie File` o `# HTTP Cookie File`.
- Si algo falla, **se conserva el archivo anterior**. Los mensajes de error nunca citan una línea, un dominio ni una ruta.
- Nunca se muestran la cuenta, los nombres de las cookies, los valores, el nombre del archivo ni su ruta, y no existe
  ninguna ruta de la API que devuelva el contenido.
- No se cifra: la clave tendría que estar junto al archivo y daría una falsa seguridad.
- Quitar las cookies de MD-Time **no cierra la sesión en YouTube**. Si alguien pudo copiar el archivo, cierra la sesión
  desde tu cuenta de Google.

## Dónde se guardan

| Forma de uso | Lugar |
|---|---|
| Docker | Volumen propio `privado`, montado en `/config`; archivo `/config/privado/youtube-cookies.txt` |
| Linux o WSL sin Docker | `$XDG_CONFIG_HOME/md-time/privado/` o `~/.config/md-time/privado/` |
| Windows sin Docker | `%LOCALAPPDATA%\MD-Time\privado\` |

- Nunca en la carpeta de descargas ni en la de música: en Windows ahí no se aplica `0600` y puede haber copias en la nube.
- Carpeta `0700`, archivo `0600`. En Windows valen los permisos de `%LOCALAPPDATA%` (tu usuario, el sistema y los
  administradores).
- **Actualizar, reconstruir o `docker compose down` conservan las cookies.** El volumen sigue ahí.
- **`docker compose down -v` las borra**, igual que borrar los datos de Docker Desktop. No pasa nada grave: basta con
  volver a subir el archivo desde Ajustes.
- Si el lugar no se puede usar, la app arranca igual y solo desactiva esta función (Ajustes dice «MD-Time no puede
  guardar cookies en este equipo»).
- Una copia completa de tu equipo (o de tu perfil de Windows o del volumen de Docker) incluye las cookies.

## Si ya usabas `MUSICA_COOKIES`

Sigue funcionando; no tienes que hacer nada. El orden es: **1) el archivo guardado desde la app; 2) `MUSICA_COOKIES`;
3) ninguno.** Manda lo último que hiciste en pantalla.

- La app nunca modifica ni borra el archivo de `MUSICA_COOKIES`.
- Un archivo de la app vencido o rechazado no pasa en silencio al de `.env`: se avisa. Solo **Quitar** vuelve a `.env`.
- `MUSICA_COOKIES_MODE=always` las usa desde el primer intento; por defecto (`fallback`) solo se usan si YouTube pide
  sesión.
- Ruta del archivo: fuera del proyecto y de la carpeta de datos, por ejemplo `~/.config/md-time/youtube-cookies.txt`, con
  `chmod 600`. Nunca lo subas a Git (`*cookies*.txt` ya está en `.gitignore` y `.dockerignore`).
- En `.env`: `MUSICA_COOKIES=/home/tu-usuario/.config/md-time/youtube-cookies.txt` y vuelve a arrancar.
- Con Docker, añade el overlay `compose.cookies.yaml` (monta el archivo de solo lectura en el contenedor):

  ```sh
  docker compose -f compose.yaml -f compose.cookies.yaml up -d --build
  ```

## Si dejan de servir

Si el archivo no es válido, está vencido o YouTube lo rechaza, la app muestra un aviso (nunca la ruta ni el contenido):
«Estas cookies ya no sirven. Exporta un archivo nuevo.» Pulsa **Reemplazar**. Si usas `MUSICA_COOKIES`, basta con
exportar un archivo nuevo en la misma ruta: se vuelve a leer solo. La app no modifica ese archivo: yt-dlp trabaja con una
copia temporal que se borra al terminar.

Si alguna descarga ya estaba en curso al reemplazar o quitar, termina con las cookies que tenía y la siguiente usa las nuevas.

## Seguridad (resumen)

- La API acepta el archivo con `PUT /api/cookies` (tipo `application/octet-stream`) y lo quita con `DELETE /api/cookies`.
  Ambas exigen un `Origin` propio, para que otra web no pueda ponerlas ni quitarlas. No existe lectura.
- No se registra el cuerpo y los valores se tapan en los mensajes de error.
- Un programa que corra en tu equipo con tu usuario podría leer el archivo, igual que antes con `MUSICA_COOKIES`.
