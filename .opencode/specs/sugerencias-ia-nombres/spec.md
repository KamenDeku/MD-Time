# Sugerencias de nombre con IA opcional (PROPUESTA rev. 2, 2026-12-25, sin aprobar)

## Por qué
El motor de reglas (Fase 8) deja muchos nombres «por revisar» cuando el canal, el título y las
etiquetas no dicen el origen. El usuario quiere poder pedir una segunda opinión a una IA que **ya
tiene instalada en su equipo** (hoy `claude` y `copilot`), sin meter claves de pago nuevas en el
proyecto.

## Relación con la Fase 8 (premisa «sin IA de pago»)
Es una ampliación deliberada y **opt-in**, no un cambio de rumbo:
- Apagada por omisión. Con la IA apagada la app se comporta exactamente como hoy.
- Nunca automática: solo corre cuando el usuario pulsa «Sugerir con IA» sobre pistas o archivos
  concretos. No se usa al descargar, al analizar, ni en «Proponer nombres» por su cuenta.
- El proyecto no paga ni guarda credenciales: usa la sesión que el usuario ya tiene en su CLI.
- El motor de reglas sigue siendo la base. La IA solo **complementa**: si falla o no está, queda la
  propuesta por reglas.
- Lo que se sugiere nunca se aplica solo: es un campo editable que el usuario revisa.

## Qué se construye

### 1. Proveedor conectable
Contrato (Python, `backend/app/ai_names.py`):

```python
@dataclass(frozen=True)
class AiInput:          # una pista o archivo; nada más sale del equipo
    key: str            # índice local "1", "2"...; nunca el id real ni una ruta
    title: str          # título de YouTube o nombre del archivo sin carpeta ni extensión
    channel: str = ""   # nombre del canal (sin URL)
    artist: str = ""
    tags: tuple[str, ...] = ()   # como mucho 15, cada una ≤ 40 caracteres
    rule_name: str = ""          # lo que propuso el motor de reglas
    rule_origin: str = ""

class Provider(Protocol):
    id: str                       # "claude", "copilot"...
    label: str                    # "Claude Code", "GitHub Copilot CLI"
    def available(self) -> Availability: ...           # instalado, versión, motivo si no
    def suggest(self, items: list[AiInput], style: Style, deadline: float) -> list[AiResult]: ...

@dataclass(frozen=True)
class AiResult:
    key: str
    name: Optional[str]           # None si no hay sugerencia válida
    error: Optional[str]          # código: "timeout", "invalid", "not_found", "failed", "empty"
```

- La descripción de YouTube **no** se manda (confirmado por el usuario, 2026-12-25).
- `Style` lleva la plantilla del usuario (`{título} - {origen}`) y una **muestra de estilo**:

```python
@dataclass(frozen=True)
class Style:
    template: str                  # p. ej. "{título} - {origen}"
    examples: tuple[str, ...] = () # hasta 10 nombres finales de la biblioteca del usuario
```

  **Muestra de estilo (decisión consciente del usuario, 2026-12-25).** El usuario quiere mandar unos
  pocos nombres reales de su propia biblioteca, ya bien puestos, para que la IA copie su formato
  (p. ej. «KR W», «Okayu, Fubuki Hololive»). Reglas:
  - Como mucho **10** nombres por operación (constante `STYLE_EXAMPLES_MAX = 10`), los mismos para
    todas las tandas de esa operación.
  - Solo el **texto del nombre final**, sin carpeta ni extensión. Ningún otro dato de esas pistas:
    ni id, ni canal, ni fecha, ni ruta, ni etiquetas.
  - De dónde salen: nombres ya aplicados por la app, es decir `renames` con estado `hecho`
    (`new_rel`) y `music_exports.rel`. Se toma el nombre del archivo (stem), sin carpetas.
  - Solo cuentan los que el motor de reglas reconoce hoy: `Engine.propose(Signals(title=stem))`
    da un origen y estado `segura` (no `probable` ni `revisar`). Así la muestra refleja las reglas
    del usuario y no nombres sueltos.
  - Cada ejemplo pasa además por `validate_name()` (sin URLs, sin saltos de línea, ≤ 200 caracteres).
  - Se eligen los más recientes, sin repetir, y a ser posible de orígenes distintos (como mucho 2 por
    origen) para que la muestra sea variada.
  - Si no hay ninguno válido, se manda solo la plantilla.
  - Se puede apagar en Ajustes («Mandar hasta 10 nombres de mi biblioteca como ejemplo»), encendido
    por omisión cuando se enciende la IA, porque es lo que pidió el usuario. El texto de Ajustes dice
    exactamente qué se manda.
- Registro de proveedores: un diccionario `PROVIDERS` en el módulo. Agregar otro (p. ej. un modelo
  local con `ollama`) es escribir una clase y registrarla; la API y la pantalla los listan solos.
- Las pruebas inyectan un proveedor falso (`FakeProvider`) por `AppContext`, como ya se hace con
  `analyzer`.

### 2. Qué NUNCA se manda a la IA
- Rutas de archivos o carpetas (ni la de datos, ni la de música, ni subcarpetas de `NamesScreen`).
- Ids internos de pista o archivo, URLs del video o del canal, la descripción de YouTube.
- De la muestra de estilo, nada que no sea el nombre final (ver §1).
- Cookies, contenido de la carpeta privada, `config.json`, variables `MUSICA_*`.
- Nombre de usuario del sistema, nombre del equipo, otros archivos de la biblioteca.
- Más de lo necesario: la entrada se arma con una lista blanca de campos (la de arriba), no
  quitando cosas de un objeto grande.

El proceso hijo arranca en una **carpeta temporal vacía** (para que el CLI no lea `AGENTS.md`,
`CLAUDE.md` ni archivos del proyecto) y con las herramientas del agente desactivadas, así no puede
leer ni ejecutar nada aunque un título traiga instrucciones (inyección de prompt).

### 3. Elección del usuario: solo en este equipo
- Archivo `ia.json` en la **carpeta privada** (`config.private_dir()`, la misma de las cookies:
  `~/.config/md-time/privado` en Linux, `%LOCALAPPDATA%\MD-Time\privado` en Windows,
  `MUSICA_PRIVADO` en Docker y pruebas). Fuera del repo, de la carpeta de datos y de la de música.
- Contenido:
  `{"version": 1, "enabled": false, "provider": "claude", "model": "", "style_examples": true,
  "runner": "auto", "wsl_distro": ""}`.
  - `model` vacío = el predeterminado del CLI.
  - `style_examples`: mandar la muestra de estilo (§1).
  - `runner` (solo Windows): `"auto"`, `"native"` o `"wsl"` (§4b). En Linux se ignora.
  - `wsl_distro`: nombre de la distro de WSL elegida en Ajustes; vacío = sin elegir.
- Se escribe igual que las cookies: temporal `0600`, `fsync`, `os.replace`.
- Si falta o está roto: IA apagada y aviso en Ajustes; nunca un error que tumbe la app.
- Además se añade `ia.json` a `.gitignore` por si alguien apunta `MUSICA_PRIVADO` dentro del repo.
- No se copia a worktrees, ni a workers, ni a Docker, ni a la exportación/limpieza de datos.

### 4. Backend
- `GET /api/ai` → `{enabled, provider, model, providers: [{id, label, installed, version, reason}]}`.
- `PUT /api/ai` → guarda `enabled`, `provider`, `model` (validados: proveedor registrado, modelo
  `^[A-Za-z0-9._:-]{0,64}$`). Exige Origin propio, como `PUT /api/cookies`.
- `POST /api/names/ai` → `{tracks: [ids]}` (Biblioteca) o `{files: [ids]}` (Nombres), máximo 40.
  Responde 202 y corre en segundo plano, una operación a la vez, con avance por SSE («N de M»),
  cancelar y estado (`GET /api/names/ai`, `POST /api/names/ai/cancel`), igual que `identify`.
  Con la IA apagada: 409 `ai_disabled`.
- Invocación: `subprocess.Popen([ruta_absoluta, *argumentos_fijos])`, **sin `shell=True`**.
  Los datos van por **stdin** en JSON; el argv solo lleva banderas fijas y la instrucción fija.
  - Linux: ruta del ejecutable con `shutil.which` al pedir el estado.
  - Windows: ver §4b (WSL). Un `.cmd`/`.bat` nativo se sigue rechazando: pasar argumentos a
    `cmd.exe` no es seguro.
  - Entorno: copia del del usuario **sin** `MUSICA_*` (los CLIs necesitan `HOME`/`PATH` para su
    sesión). En WSL tampoco se toca `WSLENV`, así ninguna variable de Windows cruza.
  - Tandas de hasta 10 por llamada. Límite 90 s por llamada; al pasarse se mata el proceso
    (y su grupo). Salida leída hasta 64 KiB; si pasa, se descarta y la tanda queda `invalid`.
- Formato esperado: un objeto JSON `{"items": [{"key": "1", "name": "..."}]}`. Para Claude con
  `--output-format json` se lee el campo de texto del resultado y dentro se busca ese objeto.
- Validación de cada nombre: texto, 1-200 caracteres tras recortar, sin saltos de línea ni
  caracteres de control, sin `/`, `\`, `..`, `http`, ni extensiones de audio pegadas; debe quedar
  igual tras `safety.sanitize_file_name` (salvo espacios). Si no cumple: `name = None`,
  `error = "invalid"`. **Nunca** se corrige ni se inventa un nombre a partir de una respuesta rara.
- Errores claros y no fatales: CLI no instalado, sin sesión iniciada (salida de error reconocible o
  código ≠ 0), tiempo agotado, respuesta no válida. El resto de la tanda sigue; las reglas no se tocan.
- Registro: se guardan código de error y duración, **no** el prompt ni la respuesta.

### 4b. Windows: los CLIs viven dentro de WSL
En el equipo Windows del usuario `claude` y `copilot` **no** están instalados como `.exe` ni en el
`PATH` de Windows: están dentro de WSL (distro Debian). Por eso, en Windows el proceso que se lanza
es `wsl.exe` y el CLI corre en Linux.

- **Ejecutable:** ruta fija `%SystemRoot%\System32\wsl.exe` (de la variable `SystemRoot`, con
  `C:\Windows` de respaldo). No se busca `wsl.exe` en el `PATH`.
- **Modo (`runner`):** `auto` usa un `.exe` nativo si `shutil.which` lo encuentra y si no WSL;
  `native` solo nativo; `wsl` solo WSL. Para el usuario de hoy, `auto` acaba en WSL.
- **Distro:** nunca se asume «Debian».
  - Ajustes la lista con `wsl.exe -l -q`. Esa salida viene en **UTF-16LE** con BOM y `\0`: se
    decodifica así y se limpian líneas vacías.
  - El usuario la elige de la lista (o la escribe si la lista falla). Se valida con
    `^[A-Za-z0-9._-]{1,64}$` y que esté en la lista del momento al usarla.
  - Si hay una sola distro y `wsl_distro` está vacío, se propone esa, pero el usuario la confirma
    en Ajustes. No se lanza nada en una distro que no eligió.
- **Llamada:** argv fijo, siempre con `--exec` (`-e`), que **no** pasa por la shell de Linux. Con
  `wsl.exe -d D -- cmd …` sí se pasaría por `bash -c` y los argumentos se volverían a interpretar.

  ```python
  [WSL_EXE, "-d", distro, "-e", "/bin/sh", "-lc", WSL_SCRIPT, "md-time", cli, *banderas_fijas]
  ```

  `WSL_SCRIPT` es una constante del código, nunca armada con datos:

  ```sh
  d=$(mktemp -d) || exit 97
  trap 'rm -rf "$d"' EXIT
  cd "$d" || exit 97
  if ! command -v "$1" >/dev/null 2>&1; then
    for b in "$HOME"/.nvm/versions/node/*/bin "$HOME/.volta/bin" "$HOME/.npm-global/bin"; do
      if [ -x "$b/$1" ]; then PATH="$b:$PATH"; export PATH; break; fi
    done
  fi
  command -v "$1" >/dev/null 2>&1 || exit 98
  CLAUDE_CODE_DISABLE_CLAUDE_MDS=1; export CLAUDE_CODE_DISABLE_CLAUDE_MDS
  timeout -k 5 85 "$@"
  ```

  - `sh -l` carga el perfil del usuario (`~/.profile`), que añade `~/.local/bin` al `PATH`. No
    carga nvm: nvm se inicia desde `~/.bashrc`, que no se lee sin terminal, y `nvm.sh` no funciona
    en `dash`. Por eso, si el CLI no aparece, se busca en las carpetas de nvm, volta y
    `~/.npm-global` y se antepone la primera que lo tenga (su `node` está al lado).
  - Los argumentos (`cli`, banderas, `--model <m>`) llegan como `"$@"` posicionales, sin
    interpolar; el modelo ya está validado con su expresión regular.
  - La **carpeta de trabajo vacía es de Linux** (`mktemp -d` dentro de la distro) y se borra al
    terminar. El `cwd` del lado de Windows es otra carpeta temporal vacía, por si acaso.
  - `timeout` de coreutils, dentro de Linux, corta el CLI aunque matar `wsl.exe` no llegue a
    matar el proceso de Linux. El tope de 90 s del lado de Windows sigue como red final.
  - Códigos propios: 97 = no se pudo crear la carpeta, 98 = CLI no encontrado en la distro
    (`not_found`, «No encuentro claude dentro de Debian»).
- **Datos:** siguen yendo por **stdin**, en UTF-8. `wsl.exe` pasa stdin/stdout del proceso de Linux
  tal cual, como bytes (`echo x | wsl.exe -e cat` funciona). Se escriben y leen bytes, no texto,
  para no depender de la página de códigos de Windows. Los mensajes de error **del propio**
  `wsl.exe` (distro inexistente, WSL apagado) salen en UTF-16LE por stderr: se reconocen por código
  de salida y no se muestran crudos. *Riesgo a confirmar en el equipo Windows (10.1b):* que stdin se
  cierre bien (EOF) al cruzar y que no haya conversión de saltos de línea.
- **`available()` en WSL:** comprueba que existe `wsl.exe`, que la distro está en `wsl.exe -l -q` y
  corre `WSL_SCRIPT` con `<cli> --version` (sin datos). Devuelve versión o el motivo: «WSL no
  instalado», «distro no encontrada», «claude no está en Debian», «versión no compatible».
  El primer arranque de una distro puede tardar: `available()` tiene su propio límite de 20 s y el
  resultado se guarda en memoria hasta que el usuario pulse «Comprobar» otra vez.

### 5. Frontend
- **Ajustes**: sección nueva «Sugerencias con IA» (después de «Tus carpetas»): interruptor
  (apagado por omisión), lista de proveedores con estado (instalado / no encontrado / en Docker no
  disponible), campo opcional de modelo, casilla «Mandar hasta 10 nombres de mi biblioteca como
  ejemplo», texto de qué se envía y qué no, y aviso de que gasta la cuota de la suscripción del
  usuario.
  - Solo en Windows: «Dónde están instaladas» (automático / Windows / WSL), selector de distro de WSL
    (lista de `wsl.exe -l -q`, o campo de texto si no se pudo listar) y botón «Comprobar».
- **Biblioteca** (lista de nombres de Exportar) y **Nombres** (filas): botón «Sugerir con IA» al lado
  de «Proponer nombres»/«Poner nombres», solo visible con la IA encendida, sobre lo marcado
  (o lo que tiene propuesta). En Nombres no marca nada para aplicar.
- **Campo marcado como IA** cuando el valor actual vino de la IA:
  - Borde y fondo de otro color (token nuevo `--ai` en `app.css`, dentro de la paleta Ex-Aid,
    contraste ≥ 3:1 del borde contra el fondo y texto ≥ 4.5:1).
  - Además, no solo color: chip con ícono y texto «IA · <proveedor>» junto al campo, y
    `aria-describedby` con «Sugerido por IA (Claude Code), revísalo».
  - Sigue siendo el mismo `<input>` editable. Si el usuario escribe, el valor pasa a ser suyo y la
    marca se quita; «Restablecer» vuelve a la propuesta por reglas. *(Asunción: el usuario no lo
    decidió; se toma lo más simple, sin estado «IA, editado».)*
  - Si la IA falló para esa fila: chip de aviso («La IA no dio nombre: queda el de reglas») y el
    campo queda como estaba.

### 6. Docker
Los CLIs no están en la imagen y no se agregan. En Docker los proveedores aparecen como
«no disponible en Docker» y el botón no se muestra.

## Fuera de alcance
- Claves de API, cuentas o modelos de pago integrados en el proyecto.
- Usar la IA en descargas, en `identify` (Fase 9.4) o en el análisis automático.
- Aprender reglas a partir de lo que diga la IA.
