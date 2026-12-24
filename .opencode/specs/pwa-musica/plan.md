# Plan: PWA de música (aprobado 2026-12-12)

## Arquitectura
Navegador -> http://localhost:8765 -> servidor local (Windows o Linux) -> yt-dlp + ffmpeg
El navegador no puede ejecutar yt-dlp: por eso hay servidor local.

- Backend: Python, FastAPI, yt-dlp como librería, ffmpeg, SQLite, progreso por SSE.
- Frontend: Svelte + TypeScript + Vite, wavesurfer.js (onda y recorte), manifest + service worker.
- Multiplataforma: rutas con pathlib, sin comandos de shell, `start.sh` y `start.ps1`,
  y CI de GitHub Actions en ubuntu y windows.
- El backend sirve el frontend compilado: un solo comando para arrancar.
- El yt-dlp del sistema (2025.04.30) está viejo: usar el actual en un venv (`yt-dlp[default]`)
  con Node como motor de JavaScript.

## Fases
| # | Tarea | Agente / modelo | Listo cuando |
|---|-------|-----------------|--------------|
| 0 | git init, estructura, dependencias, AGENTS.md (stack) | claude haiku-5-5 | arranca una página y /api/health |
| 1 | Contrato de la API y modelo de datos | claude opus-5-5 | contrato escrito y aprobado |
| 2 | Analizar link, elegir video o audio, descargar, progreso | opencode (gratis) | baja un video y 3 de una playlist |
| 3 | Motor de medios: recorte, LUFS en dos pasadas, formatos de video y audio | claude sonnet-5-5 | pruebas: LUFS a ±1, duración correcta |
| 4 | UI de link y biblioteca | opencode (gratis) | flujo completo desde el navegador |
| 5 | Editor con onda y recorte | claude sonnet-5-5 | recortar, renombrar y exportar |
| 6 | (Pospuesta) Archivos de la PC y normalización por lote | opencode (gratis) | carpeta procesada, originales intactos |
| 7 | PWA instalable, script de arranque, README | opencode (gratis) | se instala desde Edge/Chrome |

Cada fase: la verifica copilot (modelo predeterminado) sin editar código.
Al final: revisión de seguridad (rutas, links, Host) con claude opus-5-5.

## Orden y paralelo
0 -> 1 -> (2 y 3) -> (4 y 5) -> 7. La 6 queda para cuando haya música local.
Repositorio: github.com/KamenDeku/MD-Time (rama main).
Los pares van en paralelo, cada uno en su worktree de Orca. Esto cambia la regla
"un solo worker a la vez" de AGENTS.md y requiere commits por fase.

## Riesgos
- Modelos gratuitos: si fallan dos veces una tarea, proponer subirla a sonnet.
- Sitios cambian: actualizar yt-dlp cuando falle una descarga.
- Volumen: con picos altos, loudnorm comprime un poco la dinámica.
- Playlists privadas necesitan cookies del navegador (fuera de v1).
