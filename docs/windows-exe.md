# MD-Time para Windows como .exe

Instalador de doble clic: sin Docker, WSL, Python ni código. El diseño y el contrato entre el
supervisor y el servidor están en `.opencode/specs/windows-exe/spec.md`.

## Construirlo

Lo hace el flujo `.github/workflows/windows-exe.yml` (a mano o al subir una rama `exe-*`), que deja
el instalador y su SHA-256 como artefacto. No publica versiones.

A mano, en Windows x64 con Python 3.13, Node 22 e Inno Setup 6, desde la raíz:

```powershell
cd frontend; npm ci; npm run build; cd ..
python -m pip install -r backend/requirements-exe.txt
python paquete/bajar_herramientas.py
pyinstaller paquete/md-time.spec --distpath dist/app --workpath dist/trabajo --noconfirm
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /DVersion=1.0.3 paquete\md-time.iss
```

La versión sale de `backend/escritorio/__init__.py`.

### Actualizar ffmpeg o node

Cambia versión y URL en `paquete/herramientas.json`, pon `"sha256": null` y ejecuta
`python paquete/bajar_herramientas.py --anotar`. Compara el hash que muestra con el que publica el
proyecto (`.sha256` junto a la release de GyanD/codexffmpeg; `SHASUMS256.txt` en nodejs.org) antes
de escribirlo. Sin hash, o si no coincide, no se empaqueta.

## Qué hay dentro

Se instala por usuario, sin administrador, en `%LOCALAPPDATA%\Programs\MD-Time`:

| Pieza | Qué es |
| --- | --- |
| `MD-Time.exe` | Supervisor, sin consola (`backend/escritorio/`) |
| `md-time-server.exe` | El mismo servidor que en Docker, oculto |
| `herramientas\` | ffmpeg, ffprobe y node |
| `licencias\` | Licencias y enlaces al código fuente |
| `_internal\` | Python, yt-dlp, la página (`web\`) y tkinter |

Los datos propios están en `%LOCALAPPDATA%\MD-Time-App`: `config.json`, `privado\` (cookies),
`ventana\` (perfil de Edge) y `registros\md-time.log`. El registro rota y solo guarda eventos del
supervisor y la forma de los errores del servidor, sin mensajes ni rutas.

## Cómo se comporta

- La ventana es Microsoft Edge en modo aplicación. Al cerrarla, MD-Time termina lo que esté en
  curso y sale.
- Sin Edge se abre el navegador predeterminado. No se puede saber si se cerró la pestaña: MD-Time
  sigue abierto hasta pulsar el botón ⏻.
- Un segundo clic en el icono trae delante la ventana, o la vuelve a abrir.
- Instalar encima o desinstalar cierra MD-Time primero (y pregunta si hay trabajos en curso).
- Si ya existe un acceso «MD-Time» que no es suyo (la versión con Docker), se llama «MD-Time (app)».
- «Buscar actualizaciones» (Ajustes) consulta GitHub solo al pulsarlo; no descarga ni ejecuta nada.
- Desinstalar nunca toca la música ni la biblioteca. Pregunta, con «No» por defecto, si borrar la
  configuración y las cookies.

## Pruebas

- `backend/tests/test_escritorio*.py`: el supervisor con un servidor falso y procesos reales.
  Valen en Linux y Windows.
- `paquete/probar.ps1`: instala de verdad, con solo Windows en el `PATH`, y usa, actualiza y
  desinstala. Solo en CI.
