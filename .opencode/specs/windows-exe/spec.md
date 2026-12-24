# MD-Time para Windows como .exe (aprobado 2026-12-20)

Instalador de doble clic, sin Docker, WSL, Python ni código. Las carpetas se cambian desde Ajustes.
Docker y Linux siguen funcionando igual: todo lo nuevo solo se activa con `MUSICA_ESCRITORIO=1`.

## Piezas
- `MD-Time.exe` (sin consola): **supervisor**. Instancia única, configuración, primer uso, ventana, reinicios.
- `md-time-server.exe` (consola, lanzado oculto con `CREATE_NO_WINDOW` para que ffmpeg y node no abran ventanas): `python -m app`.
- `herramientas\`: ffmpeg, ffprobe y node; el supervisor la pone primera en el `PATH` del servidor.
- PyInstaller en modo carpeta (no un solo archivo) e Inno Setup por usuario, sin administrador, en `%LOCALAPPDATA%\Programs\MD-Time`.
- Datos propios en `%LOCALAPPDATA%\MD-Time-App\`: `config.json`, `privado\` (cookies), `ventana\` (perfil de Edge), registros.
  No usar `%LOCALAPPDATA%\MD-Time`: es de los iconos de la versión con Docker.

## Contrato supervisor ↔ servidor
Variables que recibe el servidor: `MUSICA_ESCRITORIO=1`, `MUSICA_DIR`, `MUSICA_LOCAL`, `MUSICA_PRIVADO`, `MUSICA_PORT`,
`MUSICA_WEB` (carpeta con `index.html`), `MUSICA_CONFIG` (ruta de `config.json`), `MUSICA_ELEGIR` (ejecutable del selector),
`MUSICA_AVISO` (opcional: `carpetas_revertidas`).

- `config.json`: `{"version": 1, "data_dir": "...", "music_dir": "..."}`, UTF-8, escritura atómica.
- Cambio de carpeta: el servidor escribe `config.nueva.json` (mismo formato, misma carpeta) y termina con **código 75**.
  El supervisor arranca con ella; si responde `/api/health` en 60 s, sustituye a `config.json`; si no, la borra, vuelve a la
  anterior y pone `MUSICA_AVISO=carpetas_revertidas`. Mismo puerto siempre: la página espera y se recarga sola.
- Salir: **código 0**. Código 3: carpeta de datos no válida (como hoy). Código 4: biblioteca en uso. Otro: caída; un reintento y, si se repite, mensaje.
- Selector: `<MUSICA_ELEGIR> --elegir-carpeta <inicial> <salida.json>`; escribe `{"path": "..."}` o `{"path": null}` si se cancela.

## Biblioteca en uso (evita dañar SQLite)
Archivo `.md-time-en-uso.json` en la carpeta de datos: `{id, tipo: "docker"|"escritorio"|"local", latido}`, renovado cada 10 s y borrado al salir.
Los bloqueos del sistema no valen entre Windows y Docker: se decide por el latido. Al arrancar, si existe uno ajeno, se observa hasta 25 s:
si cambia, está vivo → código 4 y mensaje «MD-Time ya está abierto con esta biblioteca (en Docker)»; si no cambia, era de una caída y se toma.
Vale para **todas** las formas de arrancar. Si el nuestro aparece sustituido por otro id, dejar de escribir y salir.

## API (solo en modo escritorio; si no, 404)
- `GET /api/desktop` → `{"desktop": true, "version": "1.0.0", "notice": null|"carpetas_revertidas"}`. Fuera de escritorio: `{"desktop": false, "version": ...}` (esta sí responde siempre).
- `POST /api/desktop/folders/pick` `{"key": "data"|"music"}` → abre el selector del sistema y devuelve
  `{"cancelled": true}` o `{"proposal": "<id>", "path": "...", "ok": bool, "message": ..., "warnings": [...], "library": bool, "count": n|null}`. Una a la vez (409).
- `POST /api/desktop/folders/apply` `{"proposal": "<id>"}` → 409 si hay trabajos activos; vuelve a comprobar; escribe la nueva configuración y reinicia (202).
- `POST /api/desktop/quit` → 202 y termina con 0.
Origin obligatorio y propio en los tres POST (como las cookies). **La API nunca acepta rutas.** Las propuestas caducan (10 min) y sirven una vez.

## Reglas de carpetas
Las mismas que `windows/Carpetas.ps1` (red, nube, raíz de disco, carpetas del sistema, una dentro de otra, misma carpeta, biblioteca existente), en Python: `backend/app/carpetas.py`.
`check_pair(data: Path, music: Path) -> Verdict(ok, code, message, warnings, library)`; `find_libraries(music: Path) -> list[Path]`.
Nunca se mueve, copia ni borra música. Biblioteca nueva vacía: aviso claro de que se empieza sin canciones y de que las de antes siguen en su carpeta.
