# Plan: sugerencias de nombre con IA opcional (PROPUESTA rev. 2, 2026-12-25, sin aprobar)

Contrato: `spec.md`. Amplía la Fase 8 (`reglas-nombre/plan.md`) sin cambiar su premisa por omisión:
la IA está apagada, solo corre cuando el usuario la pide y nunca aplica nada sola.

## Fases
| # | Tarea | Agente/modelo | Listo cuando |
|---|---|---|---|
| 10.1 | Núcleo: `ai_names.py` (contrato, proveedores Claude y Copilot, subproceso, validación), `ia.json` en la carpeta privada, pruebas con proveedor falso | claude `--model claude-sonnet-5-5` | pytest pasa sin ningún CLI instalado; banderas reales anotadas |
| 10.1b | Windows por WSL: `WslRunner` (`wsl.exe` de ruta fija, `-e`, script fijo, distro elegida), listar distros, `runner`/`wsl_distro` en `ia.json` | claude `--model claude-sonnet-5-5` (mismo worker, en serie) | pruebas de argv y decodificación pasan en Linux; prueba real en Windows anotada para 10.6 |
| 10.2 | API: `GET/PUT /api/ai`, `POST /api/names/ai` en segundo plano con SSE y cancelar; regla de Origin en el middleware | claude `--model claude-sonnet-5-5` (mismo worker, en serie) | pruebas de API y de middleware pasan |
| 10.3 | Ajustes: sección «Sugerencias con IA» | opencode (gratuito) | e2e en Firefox con backend falso |
| 10.4 | Biblioteca y Nombres: botón «Sugerir con IA» y campo marcado (color + chip + `aria-describedby`) | opencode (gratuito) | e2e en Firefox; axe sin fallos nuevos |
| 10.5 | Verificación | copilot (predeterminado) | sin bloqueos; revisa también la lista de «nunca se manda» |
| 10.6 | Prueba real con `claude` y `copilot` del usuario | usuario | lista de abajo hecha |

- En serie: 10.1 → 10.1b → 10.2 → 10.3 → 10.4 (comparten `api.ts`, `api.py` y pantallas). Un solo worker a
  la vez sobre esta carpeta, como pide `AGENTS.md`.
- 10.1, 10.1b y 10.2 van a sonnet porque tocan subprocesos, datos que salen del equipo y el middleware.
  Si el usuario prefiere ahorrar, 10.2 puede ir a opencode con 10.1 ya revisada.

## 10.1 Núcleo

| Archivo | Cambio |
|---|---|
| `backend/app/ai_names.py` (nuevo) | `AiInput`, `AiResult`, `Style`, `Provider`, `PROVIDERS`, `ClaudeProvider`, `CopilotProvider`, `build_inputs()`, `style_examples()`, `validate_name()`, `run_cli()` |
| `backend/app/db.py` | consulta de solo lectura: stems recientes de `renames` (`hecho`, `new_rel`) y `music_exports.rel`; sin migración |
| `backend/app/config.py` | `ai_config_path()` = `private_dir() / "ia.json"`; leer/guardar como `cookies.py` (`0600`, `fsync`, `os.replace`) |
| `.gitignore` | `ia.json` |
| `backend/tests/test_ai_names.py` (nuevo) | casos de abajo |

**Paso 0, antes de escribir código:** comprobar con `--help` de las versiones instaladas las banderas
no interactivas y anotarlas en un comentario del módulo. Punto de partida (verificado por el planner
con Claude Code 2.1.x y Copilot CLI 1.0.x, confirmar):

- Claude: `claude -p --output-format json --tools "" --no-session-persistence --strict-mcp-config`
  `[--model <m>]`, instrucción fija en `--append-system-prompt`, datos por stdin. **No** usar `--bare`:
  se salta la lectura del llavero y puede romper el inicio de sesión por suscripción.
- Copilot: `copilot -p "<instrucción fija>" -s --no-ask-user --no-auto-update --stream off`
  y sin herramientas (`--available-tools` vacío o `--excluded-tools`; ver si exige `--model`),
  datos por stdin («piped stdin is context» con `-p`).
- Si una bandera no existe en la versión instalada, el proveedor lo detecta en `available()` (código
  de `--help`/`--version`) y se muestra «versión no compatible», sin intentar otra forma.

`run_cli(argv, stdin, timeout)`:
- `Popen` con lista, sin `shell=True`; `cwd` = `tempfile.TemporaryDirectory()` vacía; `stdin` JSON;
  `env` = copia sin claves `MUSICA_*`; `start_new_session=True` en Linux y
  `CREATE_NEW_PROCESS_GROUP` en Windows para matar el grupo entero.
- Lee stdout/stderr en hilos con tope de 64 KiB cada uno; al pasarlo, mata y devuelve `invalid`.
- Tiempo límite 90 s por tanda; `FileNotFoundError` → `not_found`; código ≠ 0 → `failed` (con un
  texto corto si stderr dice que falta iniciar sesión, sin copiar stderr al usuario).
- En Windows nativo (`runner = native`), ejecutable que no sea `.exe` → `not_found` con motivo
  «instalación no compatible». El camino normal en Windows es WSL (10.1b).
- `run_cli` trabaja con **bytes** (stdin UTF-8, stdout decodificado como UTF-8 con `errors="replace"`
  y validado después), para que 10.1b lo reutilice tal cual.

`style_examples(db, engine)` (spec §1, muestra de estilo): candidatos más recientes de `renames`
`hecho` y `music_exports`, solo el stem sin carpeta ni extensión; se queda con los que
`engine.propose(Signals(title=stem))` da `segura` con origen; pasa `validate_name()`; sin repetir,
como mucho 2 por origen, máximo `STYLE_EXAMPLES_MAX = 10`. Devuelve solo `tuple[str, ...]`.

`validate_name(texto, regla)`: reglas de spec §4; nada de «arreglar» la respuesta.

Pruebas (todas sin CLI real; los proveedores reales se prueban con un ejecutable falso escrito en
`tmp_path`, un script Python lanzado vía `sys.executable`):
- La entrada armada no contiene la ruta de datos, de música, ni ids, ni URLs, ni la descripción
  (se busca la cadena en el stdin capturado), y respeta el tope de etiquetas.
- Muestra de estilo: con 30 renombrados en la base salen ≤ 10; los «probable»/«revisar» no salen;
  no aparece ninguna carpeta, extensión, id, canal ni fecha en el stdin; con `style_examples = false`
  la lista va vacía; base sin renombrados → solo plantilla.
- `cwd` del hijo es una carpeta vacía distinta del repo; `MUSICA_*` no llega al hijo.
- Tiempo agotado (script que duerme) → `timeout` y el proceso ya no existe.
- Salida enorme, JSON roto, `key` desconocida, nombre con `/`, `..`, salto de línea, URL, vacío,
  > 200 caracteres → `invalid` para esa fila, las demás siguen.
- `ia.json` ausente, roto, con proveedor desconocido → apagado; se guarda con `0600` (Linux).
- Ningún `shell=True` en el módulo (prueba que lee el código fuente, como guarda simple).

## 10.1b Windows por WSL (spec §4b)

En el equipo Windows del usuario los CLIs están dentro de WSL (Debian), no como `.exe`. Este punto
va aparte porque cambia cómo se lanza el proceso y no se puede probar de verdad en Linux.

| Archivo | Cambio |
|---|---|
| `backend/app/ai_names.py` | `WSL_EXE` (`%SystemRoot%\System32\wsl.exe`), `WSL_SCRIPT` (constante), `list_wsl_distros()`, `wsl_argv(distro, cli, flags)`, elección de `runner` (`auto`/`native`/`wsl`); `available()` por WSL |
| `backend/app/config.py` | `runner` y `wsl_distro` en `ia.json`, validados |
| `backend/tests/test_ai_names.py` | casos de abajo |

- **Paso 0 de 10.1b**, en el equipo Windows del usuario (lo corre el usuario, el agente da los
  comandos): `wsl.exe -l -q`, `echo {"a":1} | wsl.exe -d <distro> -e /bin/sh -lc "cat"` y
  `wsl.exe -d <distro> -e /bin/sh -lc "command -v claude; command -v copilot; command -v timeout"`.
  Confirma: nombre exacto de la distro, que stdin cruza con EOF y sin cambiar saltos de línea, y que
  el `PATH` de `sh -l` encuentra los dos CLIs. Si `sh -l` no los encuentra (p. ej. `PATH` solo en
  `.bashrc`), probar `bash -lc`/`bash -ic` y anotar cuál; el script sigue siendo constante.
- `list_wsl_distros()`: `wsl.exe -l -q` con 10 s de límite; decodifica UTF-16LE (quita BOM y `\0`);
  si la salida no lo es, prueba UTF-8; devuelve nombres válidos por la expresión regular.
- `wsl_argv()` arma siempre
  `[WSL_EXE, "-d", distro, "-e", "/bin/sh", "-lc", WSL_SCRIPT, "md-time", cli, *flags]`.
  La distro debe estar en la lista del momento; el modelo, ya validado, va como argumento suelto.
- Códigos: 97 → `failed` («no pude preparar la carpeta en WSL»), 98 → `not_found`
  («No encuentro claude dentro de <distro>»), 124 (de `timeout`) → `timeout`; códigos propios de
  `wsl.exe` (distro inexistente, WSL apagado) → `not_found` con su motivo; stderr de `wsl.exe` se
  decodifica como UTF-16LE solo para reconocer el caso, nunca se muestra crudo.
- Matar al pasarse de tiempo: `CREATE_NEW_PROCESS_GROUP` + `kill()` a `wsl.exe`; el `timeout` de
  Linux (85 s) asegura que el CLI no quede vivo dentro de la distro.

Pruebas (en Linux, sin WSL real):
- `wsl_argv()` exacto: `-e` presente, nunca `--` sin `-e`, el script es la constante, ningún dato
  de entrada en argv, distro y modelo como elementos sueltos.
- Distro fuera de la lista o con caracteres raros → error sin lanzar nada.
- Decodificación de `wsl.exe -l -q` con una muestra UTF-16LE con BOM y `\0`, y con una vacía.
- `WSL_EXE` sale de `SystemRoot` (con `monkeypatch`), no del `PATH`.
- `runner = auto`: `.exe` nativo encontrado → nativo; si no → WSL.
- Un `wsl.exe` falso (script en `tmp_path`, lanzado vía `sys.executable`) que devuelve 98, 124 y una
  salida válida, para comprobar el mapeo de códigos y que stdin llega entero.
- El `WSL_SCRIPT` en sí se prueba en Linux con `/bin/sh -lc WSL_SCRIPT md-time <cli falso>`: crea y
  borra la carpeta temporal, 98 si el CLI no existe, corta con `timeout`.

## 10.2 API

| Archivo | Cambio |
|---|---|
| `backend/app/api.py` | rutas de spec §4; `AppContext(ai_provider_factory=...)` para inyectar el falso; `name_report` reutilizado para sacar el nombre del archivo en Nombres |
| `backend/app/ai_names.py` | `AiRunner` con la misma forma que `identify.Identifier` (`state`, `start`, `cancel`, evento SSE `ai-names`) |
| `frontend/e2e/server.py` | proveedor falso con respuestas fijas y uno que falla |
| `backend/tests/test_api.py` | casos de abajo |
| `.opencode/specs/pwa-musica/contrato.md` | API nueva |

- Biblioteca: entrada desde la pista (título, canal, artista, etiquetas; **sin** descripción) más la
  propuesta de `naming.Engine`. Nombres: solo el nombre del archivo sin carpeta ni extensión
  (lo mismo que ya se manda a YouTube en 9.4) más la propuesta de reglas.
- Una muestra de estilo por operación (`style_examples()`), igual para todas sus tandas.
- `GET /api/ai` incluye en Windows `runner`, `wsl_distro` y `wsl_distros` (lista detectada);
  `POST /api/ai/check` vuelve a comprobar `available()` (con Origin propio).
- Resultado por fila: `{id, ai_name | null, ai_error | null, provider}`. El id real se reconstruye
  en el backend a partir de la `key` local.
- Middleware: `PUT /api/ai` y `POST /api/names/ai` exigen Origin propio (como cookies), cuerpo
  pequeño (`application/json`, 64 KiB).

Pruebas: apagado → 409; proveedor no instalado → error claro sin lanzar nada; una tanda con
filas buenas y malas; cancelar a mitad; segunda operación mientras corre → 409; sin Origin → 403.

## 10.3 Ajustes
`SettingsScreen.svelte` (sección nueva tras «Tus carpetas»), `api.ts` (`getAi`, `putAi`).
Interruptor, radio de proveedor con estado, campo de modelo opcional, casilla «Mandar hasta 10
nombres de mi biblioteca como ejemplo» (con el texto exacto de qué se manda), «Qué se envía» y
«Gasta la cuota de tu suscripción». En Docker: «No disponible en Docker».
Solo en Windows (lo dice `GET /api/ai`): «Dónde están instaladas» (automático / Windows / WSL),
selector de distro (o campo de texto si no se pudo listar) y botón «Comprobar».
e2e: encender, elegir proveedor, recargar y ver que se mantiene; proveedor no instalado deshabilitado;
apagar la muestra de estilo y ver que se guarda; con el backend falso en modo «Windows», elegir distro.

## 10.4 Biblioteca y Nombres
`LibraryScreen.svelte` (lista `ul.names`, hoy líneas 633-655, y botón junto a «Proponer nombres»,
línea ~785), `NamesScreen.svelte` (fila `li.row`, `input` en la línea ~619 y chips de `p.meta`),
`app.css` (token `--ai` y clase `.input-ai`), `lib/api.ts`, `lib/queue.svelte.ts` (estado de la
operación, como `identify`).

- Estado por fila `aiNames[id] = {name, provider}`; el valor del campo es
  `typed ?? aiName ?? propuesta de reglas`. La clase `input-ai` y el chip solo salen si el valor
  mostrado es el de la IA.
- En Nombres, una sugerencia de IA no se marca para aplicar (igual que «Sugerencia de YouTube»).
- Revisar con las skills `ui-ux-pro-max` y `web-design-guidelines`; respetar el estilo Ex-Aid.

e2e: «Sugerir con IA» con backend falso → campo con clase `input-ai`, chip «IA · …» y
`aria-describedby`; escribir quita la marca; «Restablecer» vuelve a la regla; fila fallida muestra el
aviso y conserva la regla; IA apagada → no hay botón.

## 10.5 Verificación
Agente distinto (copilot): pytest, `npm run check`, build, Playwright y CI. Además: `grep` de
`shell=True`, de rutas reales y de `ia.json` en lo versionado; confirmar que ningún archivo de
configuración personal entra en el commit.

## 10.6 Prueba manual del usuario
1. Ajustes: encender, elegir Claude Code; ver «instalado» y versión. Revisar el texto de la
   muestra de estilo.
2. Biblioteca: marcar 5 pistas «por revisar», «Proponer nombres» y luego «Sugerir con IA».
   Ver el color y el chip; corregir uno a mano; exportar.
3. Repetir con Copilot.
4. Cerrar sesión en uno de los CLIs (o quitarlo del `PATH`) y ver el mensaje claro.
5. Nombres: «Poner nombres», «Sugerir con IA» en 3 archivos; comprobar que no se marcan solos.
6. `git status` en el repo: no aparece `ia.json` ni nada nuevo fuera del código.
7. Windows (app de escritorio, CLIs en WSL): Ajustes muestra la distro; elegirla, «Comprobar»,
   ver versión de `claude` y `copilot`; repetir el paso 2. Cancelar una tanda a mitad y comprobar
   en WSL (`ps aux | grep claude`) que no queda ningún proceso ni carpeta `/tmp/tmp.*` nueva.

## Riesgos
- **Las banderas de los CLIs cambian** entre versiones: se aíslan en cada proveedor y
  `available()` avisa «versión no compatible» en vez de fallar raro.
- **Inyección de prompt** en títulos o etiquetas: sin herramientas, carpeta vacía y validación
  estricta de la salida; lo peor es una sugerencia mala que el usuario ve marcada como IA.
- **Coste y cuota**: cada tanda gasta la suscripción del usuario (Copilot cuenta «premium
  requests»). Tope de 40 por operación y aviso en Ajustes.
- **Lentitud**: 10-60 s por tanda; por eso va en segundo plano con avance y cancelar.
- **Windows y WSL**: no se puede probar de verdad en CI (los runners de Windows no traen una
  distro con los CLIs). Se cubre con pruebas de argv y un `wsl.exe` falso, más el paso 0 de 10.1b y
  el paso 7 de 10.6 en el equipo del usuario. Riesgos concretos: `PATH` de `sh -l` sin los CLIs,
  primer arranque lento de la distro (límite propio de 20 s en `available()`), y que matar
  `wsl.exe` no mate el proceso de Linux (lo cubre `timeout` dentro).
- **Muestra de estilo**: manda hasta 10 nombres reales de la biblioteca; decisión del usuario, con
  casilla para apagarla y tope fijo en el código.
- **`.cmd` nativos en Windows** siguen rechazados; con WSL no hacen falta.
- **`api.py` y las dos pantallas son grandes**: cambios en zonas pequeñas, en serie.
