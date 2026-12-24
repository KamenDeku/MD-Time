# Convertir a FLAC y completar metadatos

Comportamiento (las decisiones del usuario están en `plan.md`):

- WAV, MP3 y M4A pasan a FLAC en la misma carpeta y con el mismo nombre. MP4 no se toca.
- Un FLAC existente se actualiza (metadatos y portada) sin recodificar.
- El original se elimina solo tras verificar el FLAC: ffprobe, duración y PCM idéntico.
- Con pérdida (MP3/AAC) la referencia es el PCM de 16 bits; sin pérdida, comparación exacta.
- Nunca se pisa un `.flac`; ante cualquier duda el archivo se omite con motivo.
- Portadas y canal salen de YouTube o de una imagen subida; el usuario elige.

Contrato de la API: `.opencode/tasks/fase10-backend-informe.md`.
