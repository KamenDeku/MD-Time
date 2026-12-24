#!/usr/bin/env bash
# Pruebas de `./start.sh --configurar` y de la lectura de .env. Solo usan carpetas temporales propias.
# No tocan .env, cookies ni bibliotecas reales, no arrancan la app y no levantan nada con Docker:
# el «docker» de las pruebas es un falso que solo reenvía «docker compose config» (que no se conecta a ningún contenedor).
# Uso: scripts/probar-configurar.sh   (sale con código 1 si algo falla)
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
REAL_DOCKER="$(command -v docker || true)"
BASE="$(mktemp -d "${TMPDIR:-/tmp}/mdtime-configurar.XXXXXX")"
PIDS=()
cleanup() {
  for p in "${PIDS[@]:-}"; do [ -n "$p" ] && kill "$p" 2>/dev/null; done
  case "$BASE" in */mdtime-configurar.*) rm -rf "$BASE" ;; esac
}
trap cleanup EXIT

TOTAL=0; FALLOS=0
ok()   { TOTAL=$((TOTAL + 1)); echo "  ok   $1"; }
falla() { TOTAL=$((TOTAL + 1)); FALLOS=$((FALLOS + 1)); echo "  FALLA $1 -> $2"; }
chk()  { # chk "nombre" "condición en bash"
  if eval "$2"; then ok "$1"; else falla "$1" "no se cumple: $2"; fi
}
n=0
nuevo() { # crea un proyecto de prueba y deja su ruta en $P
  n=$((n + 1)); D="$BASE/$n"; P="$D/proyecto"; mkdir -p "$P/scripts" "$D/bin"
  cp "$REPO/start.sh" "$REPO/compose.yaml" "$P/"; cp "$REPO/scripts/configurar.py" "$P/scripts/"
  # Un Dockerfile vacío por si compose lo mira; nunca se construye.
  : > "$P/Dockerfile"
  cat > "$D/bin/docker" <<DOCKER
#!/usr/bin/env bash
echo "\$*" >> "$D/docker.log"
case "\$1" in
  ps) # solo vale con «-a» (también los parados) y el filtro de etiquetas de Compose
    if [ -n "\${FAKE_PS_FAIL:-}" ]; then echo "Cannot connect to the Docker daemon" >&2; exit 1; fi
    case " \$* " in *" -a "*) ;; *) exit 2 ;; esac
    case " \$* " in *"label=com.docker.compose.service=app"*) ;; *) exit 2 ;; esac
    if [ -n "\${FAKE_PS:-}" ] && [ -f "\$FAKE_PS" ]; then cat "\$FAKE_PS"; fi; exit 0 ;;
  inspect) if [ -n "\${FAKE_INSPECT:-}" ] && [ -f "\$FAKE_INSPECT" ]; then cat "\$FAKE_INSPECT"; exit 0; fi; exit 1 ;;
  compose)
    if [ -n "\${FAKE_COMPOSE_FAIL:-}" ]; then echo "error: simulado" >&2; exit 1; fi
    if [ -n "\${FAKE_COMPOSE_JSON:-}" ]; then cat "\$FAKE_COMPOSE_JSON"; exit 0; fi
    exec "$REAL_DOCKER" "\$@" ;;
esac
exit 1
DOCKER
  chmod +x "$D/bin/docker"
  MUS="$D/Música O'Brien"; mkdir -p "$MUS"; : > "$MUS/a.mp3"; echo x > "$MUS/b.flac"
  DAT="$D/Descargas/MD-Time"
}
cts() { # cts "nombre|proyecto|carpeta|corre(true/false)|puerto|servicio|propio(1/0)" ...  -> $D/ps y $D/inspect (FAKE_PS, FAKE_INSPECT)
  python3 -I - "$D" "$@" <<'PY'
import json, sys
d = sys.argv[1]; out = []
for spec in sys.argv[2:]:
    nombre, proyecto, carpeta, corre, puerto, servicio, propio = spec.split("|")
    env = ["PATH=/usr/bin"] + (["MUSICA_DIR=/data", "MUSICA_HOST=0.0.0.0"] if propio == "1" else [])
    ports = {"8765/tcp": [{"HostIp": "127.0.0.1", "HostPort": puerto}]} if corre == "true" and puerto else {}
    out.append({"Id": "id" + nombre, "Name": "/" + nombre, "State": {"Running": corre == "true"},
                "Config": {"Env": env, "ExposedPorts": {"8765/tcp": {}} if propio == "1" else {},
                           "Labels": {"com.docker.compose.service": servicio, "com.docker.compose.project": proyecto,
                                      "com.docker.compose.project.working_dir": carpeta}},
                "NetworkSettings": {"Ports": ports}})
open(d + "/inspect", "w").write(json.dumps(out))
open(d + "/ps", "w").write("".join(o["Id"] + "\n" for o in out if o["Config"]["Labels"]["com.docker.compose.service"] == "app"))
PY
}
conf() { # conf "respuestas separadas por \n"  -> salida en $OUT, código en $RC
  OUT="$(printf "$1" | MDTIME_DOCKER="$D/bin/docker" "$P/start.sh" --configurar 2>&1)"; RC=$?
}
hashdir() { (cd "$1" 2>/dev/null && find . -mindepth 0 -print0 | sort -z | xargs -0 -r sha256sum 2>/dev/null | sha256sum) || echo AUSENTE; }
hashf() { [ -f "$1" ] && sha256sum "$1" | cut -d' ' -f1 || echo AUSENTE; }

echo "Sintaxis"
if bash -n "$REPO/start.sh"; then ok "bash -n start.sh"; else falla "bash -n start.sh" "error de sintaxis"; fi
if bash -n "$REPO/scripts/probar-configurar.sh"; then ok "bash -n probar-configurar.sh"; else falla "bash -n probar-configurar.sh" "error"; fi
if python3 -I -m py_compile "$REPO/scripts/configurar.py"; then ok "py_compile configurar.py"; else falla "py_compile" "error"; fi
find "$REPO/scripts" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null

echo "Carpetas: una fila de la tabla de la spec §5.3 por prueba"
nuevo; hm="$(hashdir "$MUS")"
conf "$DAT\n$MUS\ns\n"
chk "no existe -> la crea (biblioteca nueva) tras confirmar" '[ $RC -eq 0 ] && [ -d "$DAT" ] && grep -q "biblioteca nueva" <<<"$OUT"'
chk "escribe .env con las dos carpetas entre comillas, sin tocar la música" '[ "$(hashdir "$MUS")" = "$hm" ] && grep -qx "MUSICA_DIR='"'$DAT'"'" "$P/.env" || grep -q "^MUSICA_DIR=\"" "$P/.env"'
chk "no deja .env.anterior si no había .env, ni temporales" '[ ! -e "$P/.env.anterior" ] && [ -z "$(ls -A "$P" | grep "^.env.nuevo-")" ]'
chk ".env sin BOM" '[ "$(head -c3 "$P/.env" | od -An -tx1 | tr -d " ")" != "efbbbf" ]'

nuevo; mkdir -p "$DAT"
conf "$DAT\n$MUS\ns\n"
chk "vacía -> se usa" '[ $RC -eq 0 ] && grep -q "Carpeta vacía" <<<"$OUT" || grep -q "biblioteca nueva" <<<"$OUT"'

nuevo; mkdir -p "$DAT"; : > "$DAT/musica.db"; echo x > "$DAT/otra.txt"; hb="$(hashdir "$DAT")"
conf "$DAT\n$MUS\ns\n"
chk "con musica.db -> «Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.»" '[ $RC -eq 0 ] && grep -q "Aquí ya hay una biblioteca de MD-Time. Se usará tal como está." <<<"$OUT"'
chk "con musica.db -> la biblioteca queda idéntica" '[ "$(hashdir "$DAT")" = "$hb" ]'

nuevo; mkdir -p "$D/Fotos"; echo x > "$D/Fotos/f.jpg"; ho="$(hashdir "$D/Fotos")"
conf "$D/Fotos\nn\nsalir\n"
chk "otras cosas -> propone la subcarpeta MD-Time; «n» vuelve a pedir; salir no cambia nada" '[ $RC -eq 1 ] && grep -q "subcarpeta $D/Fotos/MD-Time" <<<"$OUT" && [ ! -e "$P/.env" ] && [ "$(hashdir "$D/Fotos")" = "$ho" ]'
conf "$D/Fotos\ns\n$MUS\ns\n"
chk "otras cosas + «s» -> usa Fotos/MD-Time y no toca lo demás" '[ $RC -eq 0 ] && [ -d "$D/Fotos/MD-Time" ] && [ "$(ls -A "$D/Fotos" | LC_ALL=C sort | tr "\n" " ")" = "MD-Time f.jpg " ] && [ "$(sha256sum < "$D/Fotos/f.jpg")" = "$(echo x | sha256sum)" ]'

nuevo; mkdir -p "$D/Fotos/MD-Time"; echo x > "$D/Fotos/MD-Time/y.txt"; echo x > "$D/Fotos/f.jpg"
conf "$D/Fotos\nsalir\n"
chk "otras cosas y MD-Time ya ocupada -> propuesta rechazada" '[ $RC -eq 1 ] && grep -q "ya existe y tiene otros archivos" <<<"$OUT"'

nuevo
conf "$MUS\nsalir\n"
conf "$D\n$DAT\nsalir\n"
chk "es la de música -> rechazada al cruzarla" '[ ! -e "$P/.env" ]'
mkdir -p "$D/vacia"; conf "$D/vacia\n$D/vacia\nsalir\n"
chk "descargas = música -> «Esa es la carpeta de tu música»" 'grep -q "Esa es la carpeta de tu música" <<<"$OUT" && [ ! -e "$P/.env" ]'
mkdir -p "$D/vacia2/Musica"; : > "$D/vacia2/musica.db"; conf "$D/vacia2\n$D/vacia2/Musica\nsalir\n"
chk "contiene a la de música -> rechazada" 'grep -q "contiene a la de tu música" <<<"$OUT" && [ ! -e "$P/.env" ]'
conf "$MUS/MD-Time\n$MUS\ns\n"
chk "dentro de la de música -> aceptada" '[ $RC -eq 0 ] && [ -d "$MUS/MD-Time" ] && grep -q "MD-Time" "$P/.env"'

nuevo; mkdir -p "$D/OneDrive/x"
conf "$D/OneDrive/x\n\nsalir\n"
chk "OneDrive -> avisa y «No» (Enter) por defecto vuelve a pedir" 'grep -q "OneDrive u otra nube" <<<"$OUT" && [ ! -e "$P/.env" ]'
conf "$D/OneDrive/x\ns\n$MUS\ns\n"
chk "OneDrive -> «s» la usa de todos modos" '[ $RC -eq 0 ] && [ -d "$D/OneDrive/x" ]'

nuevo
conf "/\nsalir\n"; chk "raíz «/» -> rechazada" 'grep -q "raíz de un disco" <<<"$OUT" && [ ! -e "$P/.env" ]'
conf "/mnt/c\nsalir\n"; chk "raíz de un disco de Windows (/mnt/c) -> rechazada" 'grep -q "raíz de un disco" <<<"$OUT"'
conf "//servidor/recurso\nsalir\n"; chk "red (//servidor) -> rechazada" 'grep -q "carpeta de red" <<<"$OUT"'
conf "relativa/x\nsalir\n"; chk "ruta relativa -> rechazada" 'grep -q "ruta completa" <<<"$OUT"'
conf "$DAT\n$D/no-existe\nsalir\n"; chk "música que no existe -> rechazada" 'grep -q "no existe" <<<"$OUT" && [ ! -e "$P/.env" ]'
: > "$D/archivo"; conf "$D/archivo\nsalir\n"; chk "un archivo -> rechazado" 'grep -q "archivo, no una carpeta" <<<"$OUT"'

echo "Cancelar no cambia nada (A10)"
for con in sin con; do
  nuevo; hm="$(hashdir "$MUS")"
  if [ "$con" = con ]; then printf "UID=1000\nMUSICA_DIR='/viejo'\n" > "$P/.env"; fi
  he="$(hashf "$P/.env")"
  verifica() { [ "$(hashf "$P/.env")" = "$he" ] && [ ! -e "$P/.env.anterior" ] && [ ! -d "$D/Descargas" ] && [ "$(hashdir "$MUS")" = "$hm" ]; }
  conf ""
  chk "($con .env) entrada vacía/cerrada al elegir descargas" 'verifica && [ $RC -eq 1 ]'
  conf "$DAT\n"
  chk "($con .env) cerrar al elegir música" 'verifica && [ $RC -eq 1 ]'
  conf "$DAT\nsalir\n"
  chk "($con .env) «salir» al elegir música" 'verifica && [ $RC -eq 1 ]'
  conf "$DAT\n$MUS\nn\n"
  chk "($con .env) «n» en la confirmación" 'verifica && [ $RC -eq 1 ]'
  conf "$DAT\n$MUS\n\n"
  chk "($con .env) Enter en la confirmación = No" 'verifica && [ $RC -eq 1 ]'
  conf "$DAT\n$MUS\n"
  chk "($con .env) cerrar la entrada en la confirmación = No" 'verifica && [ $RC -eq 1 ]'
done

echo "Biblioteca existente, otras líneas y repetir"
nuevo; mkdir -p "$D/Vieja"; : > "$D/Vieja/musica.db"; hv="$(hashdir "$D/Vieja")"
printf "# mi config\nUID=1000\n\nMUSICA_DIR='%s'\nMUSICA_COOKIES=/x/cookies.txt\n" "$D/Vieja" > "$P/.env"; orig="$(cat "$P/.env")"; he="$(hashf "$P/.env")"
conf "$DAT\n$MUS\n\n"
chk "cambiar una biblioteca existente: avisa «no se borra… dejarás de verla…» y «No» por defecto" 'grep -q "Tu biblioteca actual ($D/Vieja) no se borra, pero dejarás de verla hasta que vuelvas a elegirla." <<<"$OUT" && [ "$(hashf "$P/.env")" = "$he" ]'
conf "$DAT\n$MUS\ns\n"
chk "al confirmar: conserva las demás líneas y comentarios" 'grep -qx "# mi config" "$P/.env" && grep -qx "UID=1000" "$P/.env" && grep -qx "MUSICA_COOKIES=/x/cookies.txt" "$P/.env" && grep -q "^MUSICA_LOCAL=" "$P/.env"'
chk ".env.anterior es el .env de antes, byte a byte" '[ "$(cat "$P/.env.anterior")" = "$orig" ]'
chk "la biblioteca vieja no se toca" '[ "$(hashdir "$D/Vieja")" = "$hv" ]'
h2="$(hashf "$P/.env")"
conf "$DAT\n$MUS\n"
chk "repetir con las mismas carpetas -> «ya eran esas», .env idéntico, sin preguntar más" '[ $RC -eq 0 ] && grep -q "ya eran esas" <<<"$OUT" && [ "$(hashf "$P/.env")" = "$h2" ]'

nuevo; mkdir -p "$P/data"; : > "$P/data/musica.db"
conf "$DAT\n$MUS\n\n"
chk "sin .env pero con data/musica.db: la propone y avisa si se cambia" 'grep -q "\[$P/data\]" <<<"$OUT" && grep -q "Tu biblioteca actual ($P/data) no se borra" <<<"$OUT" && [ ! -e "$P/.env" ]'

echo "Nombres difíciles (O'Brien, Música, \$, #, espacios) con docker compose config real"
if [ -n "$REAL_DOCKER" ] && "$REAL_DOCKER" compose version >/dev/null 2>&1; then
  nuevo; DAT2="$D/Descargas ñ \$x #y O'Brien \"q\"/MD-Time"
  conf "$DAT2\n$MUS\ns\n"
  chk "se guarda y Docker entiende exactamente las rutas" '[ $RC -eq 0 ] && [ -d "$DAT2" ] && ! grep -q "no cambio nada" <<<"$OUT"'
  chk ".env con comillas dobles y «\$\$» cuando la ruta tiene «'»" 'grep -q "^MUSICA_DIR=\"" "$P/.env" && grep -q "\$\$x" "$P/.env"'
  # lo que lee start.sh debe ser la ruta original
  sed -n '/^quitar_comillas()/,/^# Elegir las carpetas/p' "$P/start.sh" > "$D/cargador.sh"
  got="$(ROOT="$P" bash -c 'unset MUSICA_DIR MUSICA_LOCAL; . "$1"; printf "%s|%s" "$MUSICA_DIR" "$MUSICA_LOCAL"' _ "$D/cargador.sh" 2>&1)"
  chk "start.sh lee del .env exactamente las mismas rutas" '[ "$got" = "$DAT2|$MUS" ]'
  nuevo; DAT3="$D/Música #1 \$HOME/MD-Time"
  conf "$DAT3\n$MUS\ns\n"
  chk "sin comilla simple: comillas simples, «\$» y «#» literales" '[ $RC -eq 0 ] && grep -q "^MUSICA_DIR='"'"'" "$P/.env"'
  sed -n '/^quitar_comillas()/,/^# Elegir las carpetas/p' "$P/start.sh" > "$D/cargador.sh"
  got="$(ROOT="$P" bash -c 'unset MUSICA_DIR MUSICA_LOCAL; . "$1"; printf "%s" "$MUSICA_DIR"' _ "$D/cargador.sh" 2>&1)"
  chk "start.sh lee la ruta con «\$HOME» y «#» sin expandirla" '[ "$got" = "$DAT3" ]'
else
  echo "  (sin «docker compose»: se omiten las pruebas con Docker real)"
fi

echo "Docker falso: validación, contenedor de otra carpeta y trabajos en curso"
nuevo; he="$(hashf "$P/.env")"
FAKE_COMPOSE_FAIL=1 conf "$DAT\n$MUS\ns\n"
chk "Docker rechaza las rutas -> no cambia nada" '[ $RC -eq 1 ] && grep -q "Docker no aceptó esas carpetas" <<<"$OUT" && [ ! -e "$P/.env" ] && [ ! -d "$D/Descargas" ]'
echo '{"services":{"app":{"volumes":[{"target":"/data","source":"/otra/ruta"},{"target":"/musica","source":"/m"}]}}}' > "$D/otra.json"
FAKE_COMPOSE_JSON="$D/otra.json" conf "$DAT\n$MUS\ns\n"
chk "Docker entiende otra ruta -> no cambia nada" '[ $RC -eq 1 ] && grep -q "otra ruta para /data" <<<"$OUT" && [ ! -e "$P/.env" ] && [ ! -d "$D/Descargas" ]'
OUT="$(printf "$DAT\n$MUS\ns\n" | MDTIME_DOCKER="$D/no-existe" "$P/start.sh" --configurar 2>&1)"; RC=$?
chk "sin Docker: avisa que no pudo comprobar y guarda igual" '[ $RC -eq 0 ] && grep -q "no pude comprobar las rutas" <<<"$OUT" && [ -f "$P/.env" ]'

echo "Guardado atómico (M-1): scripts/probar-guardado.py"
while IFS= read -r l; do
  case "$l" in
    "  ok "*) ok "${l#  ok   }" ;;
    "  FALLA "*) TOTAL=$((TOTAL + 1)); FALLOS=$((FALLOS + 1)); echo "$l" ;;
    "  (omitida"*) echo "$l" ;;
  esac
done < <(python3 -I "$REPO/scripts/probar-guardado.py" 2>&1; [ $? -eq 0 ] || echo "  FALLA probar-guardado.py -> terminó con error")

echo "Contenedores de MD-Time (M-2): cualquier nombre, en marcha o parados, sin confundir otros proyectos"
nuevo; cts "md-time-app-1|md-time|/home/otro/MD-Time|false||app|1"; hm="$(hashdir "$MUS")"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "\n$DAT\n$MUS\ns\n"
chk "MD-Time de otra carpeta: enseña ambas y «No» (Enter) no cambia nada" '[ $RC -eq 1 ] && grep -q "/home/otro/MD-Time" <<<"$OUT" && grep -q "Esta carpeta: *$P" <<<"$OUT" && [ ! -e "$P/.env" ] && [ ! -d "$D/Descargas" ] && [ "$(hashdir "$MUS")" = "$hm" ]'
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "s\n$DAT\n$MUS\ns\n"
chk "MD-Time de otra carpeta: «s» continúa" '[ $RC -eq 0 ] && [ -f "$P/.env" ]'
cts "md-time-app-1|md-time|$P|false||app|1"; rm -f "$P/.env"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "$DAT\n$MUS\ns\n"
chk "MD-Time de esta misma carpeta: no pregunta por reemplazarlo" '[ $RC -eq 0 ] && ! grep -q "Continuar" <<<"$OUT"'

nuevo; cts "md-time-main-app-1|md-time-main|/home/yo/MD-Time-main|false||app|1" "viejo-app-1|viejo|/home/yo/viejo|true|8799|app|1"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "s\n\n"   # el en marcha no responde: «s» a seguir sin saber los trabajos; Enter = No a reemplazar
chk "contenedores con otro nombre (parado y en marcha): los enseña todos y pregunta; Enter = No" '[ $RC -eq 1 ] && grep -q "md-time-main-app-1" <<<"$OUT" && grep -q "viejo-app-1" <<<"$OUT" && grep -q "/home/yo/MD-Time-main" <<<"$OUT" && grep -q "en marcha" <<<"$OUT" && grep -q "parado" <<<"$OUT" && grep -q "se detendrá" <<<"$OUT" && [ ! -e "$P/.env" ]'
: > "$D/docker.log"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "s\ns\n$DAT\n$MUS\ns\n"
chk "«s»: guarda y explica que hay que detener los anteriores en marcha antes de arrancar el nuevo" '[ $RC -eq 0 ] && [ -f "$P/.env" ] && grep -q "docker stop viejo-app-1" <<<"$OUT" && ! grep -q "docker stop md-time-main-app-1" <<<"$OUT" && grep -q "docker start viejo-app-1" <<<"$OUT"'
chk "nunca detiene, arranca ni borra nada por su cuenta" '! grep -E "^(stop|start|rm|kill|restart|volume|container rm|compose up)" "$D/docker.log"'

nuevo; cts "nihon-time-app-1|nihon-time|/home/yo/nihon-time|true|8000|app|0" "otro-web-1|otro|/x|true|9000|web|1"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "$DAT\n$MUS\ns\n"
chk "nihon-time-app-1 (servicio «app» de otro proyecto) no se confunde: no pregunta y no se toca" '[ $RC -eq 0 ] && ! grep -q "nihon" <<<"$OUT" && ! grep -q "Continuar" <<<"$OUT" && ! grep -E "^(stop|start|rm|kill|restart)" "$D/docker.log"'

nuevo
cat > "$D/jobs.py" <<'PY'
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps([{"status": "running", "retries": []}, {"status": "done", "retries": [{"status": "queued"}]}]).encode())
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H)
print(s.server_address[1], flush=True)
s.serve_forever()
PY
python3 -I "$D/jobs.py" > "$D/port" & PIDS+=($!); for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$D/port" ] && break; sleep 0.3; done
cts "md-time-app-1|md-time|$P|true|1|app|1"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "\n$DAT\n$MUS\ns\n"
chk "contenedor en marcha sin poder mirar los trabajos: pregunta y «No» por defecto" '[ $RC -eq 1 ] && grep -q "No pude comprobar" <<<"$OUT" && [ ! -e "$P/.env" ]'
cts "md-time-app-1|md-time|$P|true|1|app|1" "md-time-main-app-1|md-time-main|/home/yo/b|true|$(cat "$D/port")|app|1"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "$DAT\n$MUS\ns\n"
chk "con descargas en curso (2) en CUALQUIERA de los contenedores: no sigue y no cambia nada" '[ $RC -eq 1 ] && grep -q "Hay 2 descargas o conversiones en curso" <<<"$OUT" && grep -q "md-time-main-app-1" <<<"$OUT" && [ ! -e "$P/.env" ] && [ ! -d "$D/Descargas" ]'

echo "Docker que no se puede mirar (MAJOR-1): distinto de «no hay contenedores» y de «no hay Docker»"
nuevo; hm="$(hashdir "$MUS")"
FAKE_PS_FAIL=1 conf "\n$DAT\n$MUS\ns\n"
chk "«docker ps» falla: pregunta «No pude comprobar» y «No» (Enter) no cambia nada" '[ $RC -eq 1 ] && grep -q "No pude comprobar si ya hay un MD-Time en Docker" <<<"$OUT" && [ ! -e "$P/.env" ] && [ ! -d "$D/Descargas" ] && [ "$(hashdir "$MUS")" = "$hm" ]'
FAKE_PS_FAIL=1 conf "s\n$DAT\n$MUS\ns\n"
chk "«docker ps» falla: «s» continúa y guarda" '[ $RC -eq 0 ] && [ -f "$P/.env" ]'
nuevo; cts "md-time-app-1|md-time|/otra|true|8780|app|1"; rm -f "$D/inspect"   # ps da un id, pero inspect falla (sin archivo)
FAKE_PS="$D/ps" conf "\n$DAT\n$MUS\ns\n"
chk "«docker inspect» falla: pregunta y «No» por defecto" '[ $RC -eq 1 ] && grep -q "No pude comprobar si ya hay un MD-Time en Docker" <<<"$OUT" && [ ! -e "$P/.env" ]'
echo "esto no es json" > "$D/inspect"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "\n$DAT\n$MUS\ns\n"
chk "«docker inspect» devuelve algo roto: pregunta y «No» por defecto" '[ $RC -eq 1 ] && grep -q "No pude comprobar" <<<"$OUT" && [ ! -e "$P/.env" ]'
echo '{"no":"una lista"}' > "$D/inspect"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "\n$DAT\n$MUS\ns\n"
chk "«docker inspect» devuelve JSON que no es una lista: pregunta" '[ $RC -eq 1 ] && grep -q "No pude comprobar" <<<"$OUT" && [ ! -e "$P/.env" ]'
echo '[1, "dos"]' > "$D/inspect"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "\n$DAT\n$MUS\ns\n"
chk "«docker inspect» devuelve una lista de cosas que no son contenedores: pregunta" '[ $RC -eq 1 ] && grep -q "No pude comprobar" <<<"$OUT" && [ ! -e "$P/.env" ]'
nuevo
conf "$DAT\n$MUS\ns\n"
chk "sin contenedores (ps vacío): no pregunta nada" '[ $RC -eq 0 ] && ! grep -q "No pude comprobar" <<<"$OUT" && [ -f "$P/.env" ]'
nuevo
OUT="$(printf "$DAT\n$MUS\ns\n" | MDTIME_DOCKER="$D/no-existe" "$P/start.sh" --configurar 2>&1)"; RC=$?
chk "Docker no instalado: uso válido sin Docker, no pregunta por contenedores" '[ $RC -eq 0 ] && ! grep -q "No pude comprobar si ya hay" <<<"$OUT" && [ -f "$P/.env" ]'
python3 -I - "$REPO/scripts" <<'PY' > "$BASE/timeouts.txt" 2>&1
import subprocess, sys
sys.path.insert(0, sys.argv[1])
import configurar
def con(exc):
    def run(*a, **k): raise exc
    subprocess.run = run
    return configurar.contenedores()
real = subprocess.run
r1 = con(subprocess.TimeoutExpired("docker", 20)); subprocess.run = real
r2 = con(FileNotFoundError()); subprocess.run = real
r3 = con(PermissionError()); subprocess.run = real
print("timeout=%r sindocker=%r permiso=%r" % (r1, r2, r3))
PY
chk "tarda demasiado = no se pudo mirar (None); sin docker instalado = []; sin permiso para ejecutarlo = None" 'grep -qx "timeout=None sindocker=\[\] permiso=None" "$BASE/timeouts.txt"'
find "$REPO/scripts" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null

echo "Linux: mismo nombre de proyecto de Compose desde otra carpeta (MAJOR-2): se sustituye, no se promete reencender"
nuevo; cts "md-time-app-1|proyecto|/home/otro/proyecto|true|1|app|1" "md-time-main-app-1|md-time-main|/home/yo/b|false||app|1"
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "s\n\n"   # el en marcha no responde: «s» a seguir; Enter = No a reemplazar
chk "misma clave de proyecto: avisa que será sustituido, que su biblioteca y música no se borran y cómo volver; «No» por defecto" '[ $RC -eq 1 ] && grep -q "sustituido" <<<"$OUT" && grep -q "no se borran" <<<"$OUT" && grep -q "/home/otro/proyecto" <<<"$OUT" && [ ! -e "$P/.env" ]'
FAKE_PS="$D/ps" FAKE_INSPECT="$D/inspect" conf "s\ns\n$DAT\n$MUS\ns\n"
chk "no promete reencender el sustituido (sin «docker start md-time-app-1»), pero sí al otro proyecto" '[ $RC -eq 0 ] && ! grep -q "docker start md-time-app-1" <<<"$OUT" && grep -q "sustituir" <<<"$OUT" && grep -q "/home/otro/proyecto" <<<"$OUT"'

echo "start.sh: lectura de .env"
nuevo
printf '\xEF\xBB\xBFMUSICA_DIR='"'"'/a b/Música'"'"'\r\nMUSICA_LOCAL="/O'"'"'Brien $$x"\nexport OTRA=1\n# comentario\n\nUID=1000\nsin_igual SECRETO-DE-LA-LINEA\nMALA CLAVE=SECRETO-DE-VALOR\nSIN_COMILLAS=/x y/z\n' > "$P/.env"
sed -n '/^quitar_comillas()/,/^# Elegir las carpetas/p' "$P/start.sh" > "$D/cargador.sh"
got="$(ROOT="$P" bash -c 'unset MUSICA_DIR MUSICA_LOCAL OTRA SIN_COMILLAS; . "$1" 2>"$2"; printf "%s|%s|%s|%s" "$MUSICA_DIR" "$MUSICA_LOCAL" "$OTRA" "$SIN_COMILLAS"' _ "$D/cargador.sh" "$D/avisos" 2>&1)"
chk "comillas simples y dobles, BOM, CRLF, export y valores sin comillas" '[ "$got" = "/a b/Música|/O'"'"'Brien \$x|1|/x y/z" ]'
chk "las líneas malas se avisan por número, sin mostrar su contenido" '[ "$(grep -c "no se pudo leer la línea" "$D/avisos")" -eq 2 ] && ! grep -q SECRETO "$D/avisos"'
chk "avisa la línea 7 (sin «=») y la 8 (clave inválida)" 'grep -q "línea 7 del .env (se omite)" "$D/avisos" && grep -q "línea 8 del .env (se omite)" "$D/avisos"'
OUT="$(cd "$P" && env -u MUSICA_PORT ./start.sh --puerto 2>/dev/null)"; RC=$?
chk "start.sh --puerto sigue funcionando con ese .env: imprime un puerto" '[ $RC -eq 0 ] && [[ "$OUT" =~ ^87[89][0-9]$ ]]'
chk "UID del .env no aborta start.sh (aviso, no error)" 'grep -q "línea 6 del .env usa un nombre que bash no permite cambiar" "$D/avisos"'
chk "--configurar no crea venv ni toca nada fuera de .env" '[ ! -d "$P/backend" ] && [ ! -d "$P/frontend" ]'

echo "start.sh: lectura de .env con la tabla común (scripts/env-casos.json, la misma que usa start.ps1)"
nuevo
sed -n '/^quitar_comillas()/,/^# Elegir las carpetas/p' "$P/start.sh" > "$D/cargador.sh"
cat > "$D/arnes.sh" <<'ARNES'
cargador="$1"; sal="$2"; shift 2
for n in "$@"; do unset "$n"; done
. "$cargador" 2>"$sal"
for n in "$@"; do [ -n "${!n:-}" ] && printf '%s=%s\n' "$n" "${!n}"; done
exit 0
ARNES
python3 -I - "$REPO/scripts/env-casos.json" "$D/casos" <<'PY'
import json, os, re, sys
d = json.load(open(sys.argv[1], encoding="utf-8")); out = sys.argv[2]; os.makedirs(out)
valido = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
for i, c in enumerate(d["casos"]):
    base = os.path.join(out, "%03d" % i)
    os.makedirs(base + ".root")
    open(base + ".root/.env", "wb").write(c["env"].encode("utf-8"))
    open(base + ".nombre", "w", encoding="utf-8").write(c["nombre"])
    open(base + ".esperado", "w", encoding="utf-8").write("".join(f"{k}={v}\n" for k, v in c["esperado"].items() if v != ""))
    open(base + ".vars", "w", encoding="utf-8").write("".join(k + "\n" for k in list(c["esperado"]) + c.get("ausentes", []) if valido.match(k)))
    open(base + ".avisos", "w").write("".join(f"{n}\n" for n in sorted(c["avisos"])))
PY
for raiz in "$D"/casos/*.root; do
  b="${raiz%.root}"; nombre="$(cat "$b.nombre")"; mapfile -t vars < "$b.vars"
  got="$(ROOT="$raiz" bash "$D/arnes.sh" "$D/cargador.sh" "$b.sal" "${vars[@]}" | LC_ALL=C sort)"
  want="$(LC_ALL=C sort "$b.esperado")"
  lineas="$(grep -o 'línea [0-9]*' "$b.sal" | grep -o '[0-9]*' | sort -n)"
  chk "tabla común: $nombre" '[ "$got" = "$want" ] && [ "$lineas" = "$(cat "$b.avisos")" ] && ! grep -q SECRETO "$b.sal"'
done

echo
if [ "$FALLOS" -gt 0 ]; then echo "FALLARON $FALLOS de $TOTAL"; exit 1; fi
echo "Todas las pruebas pasaron ($TOTAL)."
