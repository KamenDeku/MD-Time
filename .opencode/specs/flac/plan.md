# Fase 10: convertir a FLAC y completar metadatos (APROBADO 2026-12-13)

## Punto de partida
La biblioteca de referencia tiene sobre todo WAV y MP3, y muy pocos M4A y MP4.

## Alcance propuesto
1. Buscar por nombre y filtrar por formato (WAV, MP3, M4A).
2. WAV -> FLAC (sin pérdida). MP3/M4A: se quedan en su formato y solo se les agregan
   metadatos y portada; convertirlos a FLAC es opcional y avisa que no mejora el audio.
3. Buscar portada y canal en YouTube (reusa identify): se muestran candidatos con miniatura
   y el usuario elige; nada se aplica solo. También se puede subir una imagen.
4. Metadatos: título, artista, álbum (origen, p. ej. KR W), artista del álbum (canal),
   comentario (enlace) y portada.
5. Seguridad: se escribe un archivo nuevo, se verifica (ffprobe; en FLAC, mismo audio
   decodificado) y el original se mueve a una carpeta de respaldo. Nunca se borra. Deshacer.
6. Por lotes, con porcentaje y cancelar. Subir el límite de 2000 archivos y excluir la
   carpeta de respaldo del recorrido.

## Reparto
Motor y endpoints: sonnet (toca originales). Pantalla: copilot. Verificación: agente distinto.

## Decisiones del usuario (mandan sobre lo anterior)
- WAV, MP3 y M4A pasan a FLAC. Los MP4 no se tocan.
- Sin carpeta de respaldo ni deshacer de la conversión: tiene los originales en su
  reproductor MP3. El original se elimina solo después de verificar el FLAC nuevo.
