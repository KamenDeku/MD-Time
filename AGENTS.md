# Proyecto MD-Time

Reglas compartidas por Claude Code, OpenCode y Copilot CLI.
Editar este archivo al definir el proyecto.

## Stack

PWA local (Windows y Linux). Backend Python + FastAPI + yt-dlp + ffmpeg; frontend Svelte + TypeScript + Vite.
Spec y plan: `.opencode/specs/pwa-musica/`.

## Roles (orquestación con Orca)

| Rol         | Agente Orca (`--agent`) | Puede editar código |
| ----------- | ----------------------- | ------------------- |
| coordinator | el chat donde hablas    | no                  |
| planner     | claude                  | no                  |
| implementer | opencode                | sí                  |
| verifier    | copilot                 | no                  |

Modelos al lanzar workers (preferencia del usuario):

- planner: modelo inteligente (`--model claude-opus-5-5`).
- implementer: gratuito (OpenCode). Si el plan es complejo, proponer al usuario `claude` con `--model claude-sonnet-5-5`.
- verifier: modelo de bajo costo (el predeterminado de Copilot).
- Tareas simples sueltas: `opencode`, o `claude` con `--model claude-haiku-5-5`.

Cambiar la tabla para repartir los roles de otra forma.
Las instrucciones de cada rol están en `.opencode/agents/sdd-*.md`
(única fuente; `.claude/agents` y `.github/agents` solo apuntan a ellas).

## Flujo SDD

coordinator -> planner -> aprobación del usuario -> implementer -> verifier -> entrega.

- No implementar sin aprobación explícita del usuario.
- Specs aprobadas: `.opencode/specs/<feature>/spec.md` y `plan.md`.
- Specs de tareas para workers: `.opencode/tasks/`.
  No se versionan (están en `.gitignore`): el coordinador las copia al worktree de cada worker y guarda los informes.
  No usar `git add -f` con ellas.
- Un solo worker a la vez sobre esta carpeta.
- Repositorio: https://github.com/KamenDeku/MD-Time. El coordinador hace commit y push
  al cerrar cada fase verificada (autorizado 2026-12-12). Los workers no hacen commit ni push.
- Commits y PR sin `Co-Authored-By` ni menciones de herramientas de IA.
- Docker en un worktree o en pruebas: usar siempre `docker compose -p <otro-nombre>`. `compose.yaml` fija
  `name: md-time`; sin `-p`, un worktree reemplazaría la app real.
- No escribir en archivos versionados rutas reales de carpetas personales, nombres de usuario ni datos de la
  biblioteca de nadie: usar `<usuario>`, `TU-USUARIO` o rutas genéricas.

## Si eres un worker

Si tu prompt trae Task ID y Dispatch ID, sigue ese preámbulo y adopta el rol
que indique la tarea. No eres el coordinador y no lanzas otros workers.
Los roles que no editan código pueden escribir su informe en `.opencode/tasks/`.

<!-- prefs-usuario-begin -->
## Entorno
- WSL2 con Debian 13. Los agentes corren en WSL.
- La app Orca corre en Windows y está conectada a WSL. Perfil de Windows: `/mnt/c/Users/<usuario>`.
- Plugins y ajustes de la app: usar el CLI de Windows
  `/mnt/c/Users/<usuario>/AppData/Local/Programs/orca/resources/bin/orca.exe --environment local`.
  El `orca` de WSL no tiene servicio de plugins.

## Uso de modelos
- Tareas simples (búsquedas, ediciones pequeñas, comandos, formato): modelos gratuitos o de bajo costo.
- Modelos caros e inteligentes: reservarlos para planes, arquitectura y decisiones difíciles.
- En OpenCode usar solo modelos gratuitos.
<!-- prefs-usuario-end -->

<!-- prefs-delegacion-begin -->
## Delegación entre agentes (autorizado por el usuario)
- Puedes abrir otras terminales y delegar trabajo a otros agentes y modelos con Orca, en modo auto o equivalente.
- Sin preguntar: leer y modificar archivos dentro de la carpeta actual.
- Preguntar antes: descargar algo de internet, o cualquier acción peligrosa o destructiva.
- Al delegar, pasar estas mismas reglas en la tarea y elegir el modelo según la dificultad.
<!-- prefs-delegacion-end -->

## Skills (usar cuando convenga)
- Interfaz: `apple-design` (gestos, arrastre, animación), `ui-ux-pro-max` y `web-design-guidelines`
  (revisión de diseño y accesibilidad). Respetar el estilo Ex-Aid del proyecto.
- Fallos: `systematic-debugging` antes de proponer un arreglo.
- Medios en el navegador (Mediabunny): `remotion-multimedia`, solo si la tarea lo pide.
