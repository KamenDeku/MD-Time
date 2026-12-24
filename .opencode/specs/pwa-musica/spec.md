# Spec: PWA de música (aprobado 2026-12-12)

## Objetivo
App local en el navegador para bajar video o audio de un link (video o playlist), editarlo,
exportarlo en varios formatos e igualar el volumen de descargas y archivos propios.

## Funciones
1. Pegar un link: muestra el video o la lista de la playlist, con casillas para elegir.
2. Descargar video o solo audio (con elección de calidad de video), con progreso y error por canción (una falla no detiene la lista).
3. Biblioteca: canciones descargadas (archivos de una carpeta propia: etapa posterior).
4. Editor: nombre, artista, álbum, portada; onda de audio con inicio y fin; escuchar el recorte.
5. Exportar video (MP4, MKV, WebM) o audio (MP3, M4A, Opus, OGG, FLAC, WAV). Uno o varios.
   Recorte y volumen aplican también al video.
6. Igualar volumen (LUFS), una canción o una carpeta completa. Objetivo -14 LUFS, ajustable.

## Plataformas
PC con Windows y con Linux (incluido WSL). Sin celular por ahora.

## Prioridad
Primero la descarga de video (audio). El usuario aún no tiene música local.

## Reglas
- Los originales nunca se modifican; todo sale a una carpeta de exportación.
- Recorte, volumen y formato se aplican en una sola codificación desde el original.
- Servidor solo en 127.0.0.1, validando el encabezado Host; rutas limitadas a las
  carpetas configuradas; solo links http/https.

## Fuera de alcance (v1)
- Sitios con DRM (Spotify, Apple Music, etc.): yt-dlp no los descarga.
- Uso desde el celular, cuentas de usuario, publicar en internet.
- Editor multipista o efectos.
