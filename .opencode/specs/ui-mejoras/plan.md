# Plan: mejoras de interfaz y renombrado (borrador para hablar)

Estado: BORRADOR v2 (respuestas del usuario incluidas), sin aprobar. No implementar todavía.
Revisado en vivo con el navegador de Orca (http://127.0.0.1:8765, ancho ~620 px).
Fecha: 2026-12-14.

## Revisión de diseño (resumen)

| Hallazgo | Gravedad | Propuesta |
| --- | --- | --- |
| La cabecera muestra dos marcas: el logo de píxeles «MÚSICA» y el texto «MD-Time», que además se parte en dos líneas («MD-» / «Time»). | Media | Una sola marca: «MD-Time» con las letras de píxeles. |
| La barra de avance de arriba es magenta sobre una franja magenta y verde: casi no se ve cuánto avanza. | Media | Fondo morado y avance en celdas verdes por encima. |
| En Cola, los errores quedan dentro de cada trabajo y hay que abrirlo para verlos. Visto en vivo: una descarga con 47 errores sale con el chip verde «Terminado» y sin botón de reintentar. | Alta | Bloque «Con errores» arriba, siempre visible; chip «Terminado con errores» en ámbar. |
| En Ordenar nombres, «Aplicar N» y el contador están en la barra de la lista: al bajar se pierden. | Alta | Barra de acciones fija bajo la cabecera. |
| Archivos: el submenú (Volumen, FLAC, Nombres, Reglas) se va al hacer scroll. | Baja | Submenú fijo. |
| Renombrar pide varios pasos (analizar, filtrar, marcar, confirmar) y el formato «título - origen» está fijo. | Alta | Formato propio y aplicar a los elegidos en un paso. |
| En Link no se puede elegir el nombre antes de descargar. | Alta | Nombre editable por canción y el mismo formato. |

Lo que funciona bien: la consola fija de Link (DownloadDock), la barra de energía por celdas, el
deshacer del último lote y los estados con chip de color.

## Cambios

### 1. Marca: solo «MD-Time» en letras de píxeles
- `PixelLogo.svelte`: cambiar los glifos de «MÚSICA» por «MD-TIME» (misma rejilla 5x7, misma
  sombra magenta y relleno blanco). Ajustar el `viewBox` al nuevo ancho.
- Quitar el `<span class="brand-name">MD-Time</span>` duplicado; el SVG lleva `role="img"` y
  `aria-label="MD-Time"`.
- En móvil (<520px) el logo de píxeles sigue visible a menor tamaño en vez de esconderse.

### 2. Barra de arriba: morado Genm con puntos verdes (solo estética)
- Paleta de Kamen Rider Genm como colores nuevos en `app.css`, junto a los de Ex-Aid:
  `--genm` morado (`#6a2bd9`), `--genm-dark` (`#2a1247`), `--genm-light` (`#a77bff`).
  El magenta de Ex-Aid sigue siendo el acento de botones; Genm se usa en la franja de la cabecera.
- `.app-header::after`: fondo morado Genm liso y puntos verdes (`--ok`) por encima, decorativos.
- Se quita el indicador de scroll (`.scroll-progress`): los puntos no indican nada.

### 3. Lo importante, fijo y a la vista
- Cola: resumen fijo bajo la cabecera con «N en curso · N con error» que lleva a cada bloque.
- Ordenar nombres: barra fija con contador de marcados, formato elegido y «Renombrar N».
- Archivos: submenú fijo bajo la cabecera.
- Todo lo fijo usa `position: sticky; top: var(--header-h)` y respeta `--dock-h`.

### 4. Cola: errores aparte, arriba
- Nuevo bloque «Con errores» encima de la lista: una fila por canción fallida de todos los
  trabajos, con el mensaje de error, el trabajo de origen y botones «Reintentar» (por canción y
  «Reintentar todas») y «Quitar de la lista».
- Para tenerlas, la pantalla carga el detalle de los trabajos con `failed > 0` al abrirse.
- Debajo: «En curso» y luego «Terminados», como ahora.
- Backend: comprobar si hay reintento por elemento; si solo existe por trabajo, añadir
  `POST /jobs/{id}/retry` con lista de `item_ids`.

### 5. Formato de nombres propio (compartido por Link y Nombres)
- Nueva regla `formato` en las reglas del servidor, p. ej. `{titulo} - {origen}`.
- Variables: `{titulo}`, `{origen}`, `{canal}`, `{artista}`, `{n}` (número de pista en la
  lista), `{playlist}`. Si una variable sale vacía, se quita con su separador.
- Se edita en Reglas, con vista previa en vivo sobre un ejemplo.
- `naming.Engine.propose` arma el nombre con el formato en vez del fijo.

### Flujo común de renombrado (Link y Ordenar nombres)
Pulsar → todo se renombra en automático → revisar y corregir → pulsar «Aplicar».
1. Botón «Poner nombres»: rellena de golpe el nombre de todas las canciones marcadas con el
   formato `{titulo} - {origen}` (el que esté en Reglas).
2. Cada nombre queda en un campo editable, con chip Segura / Probable / Por revisar y los
   conflictos resaltados. Las «Por revisar» salen primero.
3. Se corrige a mano lo que esté mal («Restablecer» por fila deshace la corrección).
4. «Aplicar» guarda los nombres. Nada cambia antes de pulsarlo.

### 6. Ordenar nombres con ese flujo
- «Analizar carpeta» pasa a «Poner nombres» y deja la lista en modo revisión.
- «Aplicar N» en la barra fija; sin diálogo extra, con aviso de «Deshacer» (el lote ya se puede
  deshacer).
- Selección rápida: «Marcar seguras», «Marcar lo filtrado», marcar rango con Mayús+clic.

### 7. Link con ese flujo, antes de descargar
- Tras analizar el link, «Poner nombres» rellena el nombre de todas las marcadas.
- Cada fila muestra el título original y debajo el nombre editable; «Restablecer» por fila.
- «Aplicar» fija los nombres; «Descargar» usa esos nombres (si no se pulsó «Poner nombres», se
  descarga con el nombre de siempre).
- `DownloadItem` gana `name`; el backend lo sanea (`safety.sanitize_file_name`) y lo usa como
  título de la pista en la biblioteca. La biblioteca guarda cada pista internamente como
  `original.ext`; el nombre del archivo sale del título al exportar (decisión 2026-12-15).
- La propuesta inicial sale del motor de nombres usando los datos que Link ya tiene (título,
  canal, playlist); nuevo endpoint `POST /names/preview` que recibe esos datos sin `track_id`.

## Orden de trabajo
1. Fase A (solo frontend, fácil): puntos 1, 2 y 3.
2. Fase B: punto 4 (Cola).
3. Fase C: punto 5 (formato en backend + Reglas).
4. Fase D: puntos 6 y 7, que dependen de C.

Cada fase: implementer (OpenCode, modelo gratuito; para C y D proponer Sonnet) → verifier
(Copilot) → pruebas e2e de Playwright → commit.

## Decisiones del usuario (2026-12-14)
1. Marca en mayúsculas: «MD-TIME».
2. Morado: paleta de Kamen Rider Genm (el resto sigue con Ex-Aid).
3. Puntos verdes de arriba: solo estética.
4. Formato por defecto: `{titulo} - {origen}`.
5. Renombrado: un botón lo cambia todo en automático, se revisa y corrige, y luego «Aplicar».

## Verificación
- Capturas antes/después con el navegador de Orca (`orca screenshot`) en Link, Cola y Nombres,
  a ~620 px y a escritorio.
- Pruebas e2e de Playwright existentes + nuevas para el flujo de renombrado.

## Fase E (aprobada 2026-12-15)

### E1. Cola sin tarjetas repetidas
Problema: cada reintento crea una tarjeta nueva («Descarga · 1 archivo» varias veces) y los
chips no coinciden («Con errores» naranja si fallan todos, «Terminado con errores» amarillo si
fallan algunos).
- Backend: `jobs.retry_of` (id del trabajo de origen, con migración). El reintento sigue siendo
  un trabajo aparte por dentro, pero la API lo devuelve agrupado bajo su origen.
- Cola: una sola tarjeta por descarga; sus reintentos van dentro («Reintentos: 2») y los números
  se combinan (p. ej. «487 de 488 listos»: lo que salió bien en el reintento cuenta como listo).
- Trabajos agrupados por día («Hoy», «Ayer», «13 dic 2026»), plegables; abierto solo «Hoy».
- Un solo chip con texto claro: «Terminado», «Terminado con N errores», «Falló», «Cancelado»,
  «En curso», «En espera».
- Botón «Quitar de la lista» por trabajo terminado y «Limpiar terminados» (por día y global):
  oculta el historial, no borra canciones ni archivos (columna `jobs.hidden`). Pide confirmar
  solo el global.

### E2. Biblioteca: seleccionar todo
- Casilla «Seleccionar todo» arriba de la lista (marca lo que pasa la búsqueda y el filtro, no
  solo lo que se ve en pantalla), con estado intermedio y contador «N de M marcadas».
- «Quitar selección».
- Con eso, «Exportar» y «Proponer nombres» funcionan de golpe con todas. Si son muchas, avisar
  y procesar por tandas (límite del servidor `MAX_JOB_ITEMS`).
- Barra de acciones de la selección fija al bajar (como en Ordenar nombres).

### E3. Etiquetas y tooltips
- Todos los botones y chips con `title` (tooltip) y, donde el texto no basta, `aria-label`
  claros que digan qué pasa al pulsar. Ej.: «Mostrar en carpeta» → «Abre la carpeta donde está
  este archivo»; «Renombrar» vs «Editar» explicados; chips de estado con su significado.
- Repasar textos confusos («Ver elementos», «Actualizar», «Proponer nombres») con la skill
  ux-copy.
- Revisión de todas las pantallas en el navegador de Orca al terminar.

Orden: E1 (Sonnet: backend + migración), E2 y E3 (OpenCode).

Decisión del coordinador (2026-12-15, hallazgo MAJOR-1 de la verificación de E1): al migrar a
v7, un trabajo antiguo cuyos elementos son todos errores descartados de un trabajo anterior del
mismo tipo y con los mismos ajustes se enlaza como su reintento. Los datos v6 no guardan una señal
mejor y, en la práctica, esa descarga es un reintento de lo que falló. Se acepta. Solo afecta al
historial ya existente; desde v7 `retry_of` se guarda al reintentar.
