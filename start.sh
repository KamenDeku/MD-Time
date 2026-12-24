#!/usr/bin/env bash
# Arranque en Linux (y WSL): crea el venv si falta, instala dependencias,
# compila el frontend y arranca el servidor en http://127.0.0.1:8780 (o el siguiente puerto libre hasta 8789).
# MUSICA_PORT fija el puerto (también en .env): se respeta y, si está ocupado, falla.
# ./start.sh --puerto      solo muestra el puerto que usaría y sale.
# ./start.sh --configurar  pregunta las carpetas de descargas y de música y las guarda en .env (no mueve ni borra nada).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV="$BACKEND/.venv"
PY="$VENV/bin/python"
REQ="$BACKEND/requirements.txt"
MARK="$VENV/.requirements-installed"

# Quita las comillas de un valor de .env como lo hace Docker: 'a b' (sin cambios dentro) o "a b" (con \" y $$).
quitar_comillas() {
  local v="$1"
  if [ "${#v}" -ge 2 ] && [ "${v:0:1}" = "'" ] && [ "${v: -1}" = "'" ]; then
    printf '%s' "${v:1:${#v}-2}"
  elif [ "${#v}" -ge 2 ] && [ "${v:0:1}" = '"' ] && [ "${v: -1}" = '"' ]; then
    v="${v:1:${#v}-2}"; v="${v//\\\"/\"}"; printf '%s' "${v//\$\$/\$}"
  else
    printf '%s' "$v"
  fi
}

# .env opcional: MUSICA_DIR y otras variables (ignorado por git, D1). Los valores pueden ir entre comillas.
# Una línea que no se puede leer se avisa por su número; nunca se muestra su contenido (puede ser una ruta o un dato privado).
if [ -f "$ROOT/.env" ]; then
  n=0
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    [ "$n" -eq 1 ] && line="${line#$'\xEF\xBB\xBF'}"   # BOM
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    case "$line" in
      ''|'#'*) continue ;;
      export[[:space:]]*) line="${line#export}"; line="${line#"${line%%[![:space:]]*}"}" ;;
    esac
    name="${line%%=*}"
    if [ "$name" = "$line" ] || ! [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      echo "Aviso: no se pudo leer la línea $n del .env (se omite)." >&2
      continue
    fi
    # UID, EUID y similares son de solo lectura en bash: asignarlas abortaría el script (también bajo «|| ...»).
    attrs="$(declare -p "$name" 2>/dev/null || true)"; attrs="${attrs#declare }"; attrs="${attrs%% *}"
    case "$attrs" in
      -*r*) echo "Aviso: la línea $n del .env usa un nombre que bash no permite cambiar (se omite)." >&2; continue ;;
    esac
    export "$name=$(quitar_comillas "${line#*=}")" 2>/dev/null || echo "Aviso: no se pudo leer la línea $n del .env (se omite)." >&2
  done < "$ROOT/.env"
fi

# Elegir las carpetas: asistente en la terminal. Escribe .env y sale; no arranca nada.
if [ "${1:-}" = "--configurar" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Falta Python 3. Instálalo y vuelve a ejecutar." >&2
    exit 1
  fi
  exec python3 -I "$ROOT/scripts/configurar.py" "$ROOT"
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Falta Python 3. Instálalo y vuelve a ejecutar." >&2
  exit 1
fi

# Puerto: el preferido es siempre 8780 (la PWA instalada está ligada a esa dirección); si otro programa
# lo usa, el siguiente libre hasta 8789. Se prueba escuchando de verdad.
puerto_libre() {
  python3 - "$1" <<'PY'
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # igual que uvicorn
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
PY
}

if [ -n "${MUSICA_PORT:-}" ]; then
  case "$MUSICA_PORT" in
    *[!0-9]*|'') echo "MUSICA_PORT no es un número entero: $MUSICA_PORT" >&2; exit 1 ;;
  esac
  if [ "$MUSICA_PORT" -lt 1 ] || [ "$MUSICA_PORT" -gt 65535 ]; then
    echo "MUSICA_PORT fuera de rango (1-65535): $MUSICA_PORT" >&2
    exit 1
  fi
  if ! puerto_libre "$MUSICA_PORT"; then
    echo "El puerto $MUSICA_PORT (MUSICA_PORT) está ocupado. Cierra el programa que lo usa o elige otro." >&2
    exit 1
  fi
else
  for p in 8780 8781 8782 8783 8784 8785 8786 8787 8788 8789; do
    if puerto_libre "$p"; then MUSICA_PORT="$p"; break; fi
  done
  if [ -z "${MUSICA_PORT:-}" ]; then
    echo "Los puertos 8780 a 8789 están ocupados. Cierra algún programa o fija MUSICA_PORT." >&2
    exit 1
  fi
  [ "$MUSICA_PORT" = 8780 ] || echo "Aviso: el 8780 está ocupado; uso el $MUSICA_PORT (la PWA instalada en 8780 no abrirá esta dirección)." >&2
fi
export MUSICA_PORT
if [ "${1:-}" = "--puerto" ]; then
  echo "$MUSICA_PORT"
  exit 0
fi

if [ ! -x "$PY" ]; then
  echo "Creando venv en backend/.venv ..."
  python3 -m venv "$VENV"
fi

if [ ! -f "$MARK" ] || [ "$REQ" -nt "$MARK" ]; then
  echo "Instalando dependencias del backend ..."
  "$PY" -m pip install --quiet -r "$REQ"
  touch "$MARK"
fi

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Falta Node.js y npm. Instálalos y vuelve a ejecutar." >&2
  exit 1
fi

if [ ! -d "$FRONTEND/node_modules" ]; then
  echo "Instalando dependencias del frontend ..."
  (cd "$FRONTEND" && npm ci)
fi

echo "Compilando frontend ..."
(cd "$FRONTEND" && npm run build)

if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  echo "Aviso: no se encontró ffmpeg o ffprobe en PATH; la edición de audio no funcionará." >&2
fi

echo "Datos en: ${MUSICA_DIR:-$HOME/Musica-app}"
echo "Música local (solo cambia si apruebas un renombrado): ${MUSICA_LOCAL:-$HOME/Music}"
echo "Arrancando en http://127.0.0.1:$MUSICA_PORT (Ctrl+C para detener)"
cd "$BACKEND"
exec "$PY" -m app
