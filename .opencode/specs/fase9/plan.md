# Fase 9: volumen visual, carpeta, progreso y nombres con búsqueda (APROBADO 2026-12-13)

## 9.1 Barra de desplazamiento y "Mostrar en carpeta" (copilot)
- Barra en el navbar: vacía arriba, llena al llegar al final de la página.
- Botón "Mostrar en carpeta" en descargas, biblioteca, exportados, archivos propios y
  renombrados. El servidor recibe solo ids y abre el explorador (Windows/WSL:
  `explorer.exe /select`; Linux: `xdg-open`), sin shell. En Docker no se puede: muestra la ruta.

## 9.2 Porcentaje de avance (copilot)
- Descargas ya muestran porcentaje: revisar que se vea en todas las vistas.
- Falta en: conversión/exportación, igualar volumen, analizar y aplicar renombrados
  (pasan a tareas con avance por SSE, "N de M" y porcentaje).

## 9.3 Volumen con onda (copilot)
- Onda del audio en el editor y en el archivo propio elegido.
- Línea de volumen que se arrastra, con campo numérico (dB) sincronizado; la onda y la
  escucha previa cambian al momento. Aviso si va a saturar.
- Dos modos: manual (dB) o automático (igualar a LUFS, como hoy). Originales intactos.

## 9.4 Identificar en YouTube y quitar repetidos (sonnet, toca renombrado)
- Buscar en YouTube (yt-dlp, solo datos, sin descargar) los "por revisar" o los que se elijan.
  Se envía solo el nombre del archivo. Con pausa entre búsquedas, cancelar, y resultados
  guardados para no repetir.
- El origen se deduce de título/canal de varios resultados ("X Opening", "X OST"). Siempre
  es sugerencia con enlace al resultado; nunca se marca ni aplica sola.
- Repetidos en el título: quitar solo segmentos o corchetes que repiten el origen
  (【hololive】, "- Sonic - Sonic"). Si es parte de un nombre ("Fate Stay Night ... - Fate",
  "Sonic Adventure 2 ... - Sonic") no se toca. Vista previa y deshacer como hoy.

## 9.5 Verificación
Agente distinto del que implementó; pytest, check, build, Playwright y CI.

## Medido el 2026-12-13
- 12 "por revisar" al azar: 10 con resultados útiles en YouTube, 2 sin resultados; ~1 s cada uno.
  El motor actual solo saca el origen de 3 de los 12: hace falta la deducción por varios resultados.
- 202 nombres repiten el origen dentro del título; muchos son parte legítima del nombre.
