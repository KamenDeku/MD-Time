# Fase 8: nombres por reglas (APROBADO 2026-12-13)

## Objetivo
Proponer nombre y categoría de cada canción sin IA de pago, con los datos que da yt-dlp.
Ejemplos: "Rola - KR Ex-Aid", "Rola - Hololive Marine".

## Señales, de más a menos fiable
1. Canal (id y nombre).  2. Campos de música (track, artist) si existen.
3. Título.  4. Descripción y etiquetas (se guardan al descargar; migración v3).
5. Título de la playlist.

## Reglas (archivo reglas.json en MUSICA_DIR, editable desde la app)
Cada categoría: canales, palabras clave (también en japonés), lista de subnombres con alias
(riders, talentos) y plantilla. Vienen de inicio: Kamen Rider, Hololive, Super Sentai,
Vocaloid, Anime y "Otros". Gana la primera que coincide con la señal más fiable.
Limpieza del título: quita 【MV】, [Official], (cover), "- Topic" y similares.

## Flujo
- Cada propuesta lleva estado: segura (canal), probable (palabra clave) o por revisar.
- Vista previa editable antes de aplicar; en lote desde la biblioteca.
- "Recordar este canal como ..." agrega la regla.
- Exportar a exportados/<categoría>/. El original no cambia.

## Estilo observado en una biblioteca de referencia
- Formato: "Título - Origen". El origen es la franquicia o fuente, no una lista fija de categorías.
- Kamen Rider: "KR <rider>" (por ejemplo KR W, KR Den-O).
- El origen suele ser una serie, un juego o un grupo; las series de Super Sentai usan el nombre de la serie, con variantes.
- Variantes a unificar: mayúsculas y minúsculas distintas del mismo origen, erratas comunes
  y sufijos con ".wav" o ".mp4" pegado al nombre.
- El título se conserva casi como viene (【MV】, Cover): la limpieza debe ser opcional.

## Cambios al diseño por el estilo
- La plantilla es "{título} - {origen}".
- El diccionario inicial se aprende de los sufijos de la biblioteca del usuario (sin IA),
  con alias para las variantes. No se renombra nada existente sin pedirlo.

## Fases
| # | Tarea | Agente | Listo cuando |
|---|---|---|---|
| 8.1 | Motor de reglas y limpieza, con pruebas sobre títulos reales | sonnet | casos KR y Hololive pasan |
| 8.2 | Guardar descripción y etiquetas; endpoints | sonnet | migración sin perder datos |
| 8.3 | Pantalla de reglas, vista previa y aplicar en lote | opencode | e2e en Firefox |
| 8.4 | Verificación | copilot | sin bloqueos |

## Límites
- Si ni canal, título ni descripción nombran al rider, queda "por revisar".
- Las listas de riders y talentos se actualizan a mano.
- Lo ya descargado no tiene descripción: se puede volver a consultar (solo datos).

## Decisiones del usuario (2026-12-13)
- Hololive: "{título} - {integrante} Hololive". Varias: "Okayu, Fubuki Hololive".
  Sin integrante reconocida: "- Hololive". Aplica también a FUWAMOCO y ルイ.
- Anime con abreviatura: Fullmetal Alchemist = FMA, My Hero Academia = MHA.
- Videojuegos por franquicia: Megaman, Sonic. Sonic.exe sigue aparte.
- Corregir también los archivos existentes (mal nombrados o fuera de la regla).

## Corrección de la biblioteca existente (sustituye "el original no cambia" para esta función)
- Analiza la carpeta y muestra nombre actual y propuesto; no cambia nada hasta aprobar.
- Estados: segura, probable, por revisar. Solo las seguras vienen marcadas.
- Renombra en la misma carpeta, nunca sobrescribe (nombre repetido = aviso).
- Guarda registro para deshacer el lote completo.
- Docker: /musica está montada de solo lectura; hay que permitir escritura.
- Propuesto, sin confirmar: sin carpetas por origen; Super Sentai como "- Gozyuger".
