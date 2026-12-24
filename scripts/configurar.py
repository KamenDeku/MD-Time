#!/usr/bin/env python3
"""Asistente de carpetas para Linux y WSL: `./start.sh --configurar`.

Pregunta dos carpetas (descargas y música) en la terminal y escribe el mismo `.env` que el instalador de Windows.
Nunca mueve, copia, une ni borra música o bibliotecas: solo cambia a qué carpeta apunta `.env`.
Cancelar (Ctrl+C, fin de entrada o `salir`) en cualquier paso antes de la confirmación final no cambia nada.
Solo biblioteca estándar. Variables para pruebas: MDTIME_DOCKER (comando de docker).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from pathlib import PurePosixPath

NUBE = [re.compile(p, re.I) for p in (r"^OneDrive", r"^Dropbox$", r"^Google ?Drive", r"^iCloud", r"^MEGA$", r"^pCloud")]
SALIR = {"salir", "q", "quit", "exit"}
PASO_HOOK = None  # solo pruebas: se llama con el nombre de cada paso del guardado; si lanza, ese paso falla


class Cancelado(Exception):
    pass


# ---------- Entrada y salida ----------

def preguntar(texto: str, defecto: str = "") -> str:
    sufijo = f" [{defecto}]" if defecto else ""
    try:
        r = input(f"{texto}{sufijo}: ")
    except (EOFError, KeyboardInterrupt):
        print()
        raise Cancelado()
    r = r.strip()
    if r.lower() in SALIR:
        raise Cancelado()
    return r or defecto


def si_no(texto: str) -> bool:
    """El «No» es el valor por defecto: solo `s` o `si` cuentan como sí."""
    try:
        r = input(f"{texto} [s/N]: ")
    except (EOFError, KeyboardInterrupt):
        print()
        raise Cancelado()
    return r.strip().lower() in ("s", "si", "sí", "y", "yes")


def aviso(texto: str) -> None:
    print(texto)


# ---------- Rutas ----------

def normalizar(ruta: str):
    r = ruta.strip().strip('"').strip("'")
    if r == "~" or r.startswith("~/"):
        r = os.path.expanduser(r)
    if not r.startswith("/"):
        return None
    return os.path.normpath(r)  # quita «..», «.» y barras repetidas (conserva «//» inicial, que es de red); no resuelve enlaces


def dentro(hijo: str, padre: str) -> bool:
    return hijo != padre and (padre == "/" or hijo.startswith(padre.rstrip("/") + "/"))


def en_red(ruta: str) -> bool:
    """Mejor esfuerzo: sistemas de archivos de red conocidos."""
    try:
        mejor, tipo = "", ""
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as f:
            for linea in f:
                partes = linea.split()
                if len(partes) < 3:
                    continue
                punto = partes[1].replace("\\040", " ")
                if (ruta == punto or ruta.startswith(punto.rstrip("/") + "/")) and len(punto) >= len(mejor):
                    mejor, tipo = punto, partes[2]
        return tipo in ("nfs", "nfs4", "cifs", "smb3", "smbfs", "sshfs", "fuse.sshfs", "afs", "9p") and not ruta.startswith("/mnt/")
    except OSError:
        return False


def rechazo_comun(ruta):
    if ruta is None:
        return "Escribe una ruta completa, que empiece por /, por ejemplo /home/tu-usuario/Music."
    if ruta == "/" or re.fullmatch(r"/mnt/[a-zA-Z]", ruta):
        return "No uses la raíz de un disco. Elige una carpeta dentro de él."
    if ruta.startswith("//") or en_red(ruta):
        return "No puedo usar una carpeta de red. Elige una carpeta de este equipo."
    return None


def en_nube(ruta: str, raices=()) -> bool:
    for r in raices:
        if r and (ruta == r or dentro(ruta, r)):
            return True
    return any(p.search(seg) for seg in PurePosixPath(ruta).parts for p in NUBE)


def clase(estado, ruta, mensaje, **extra):
    d = {"estado": estado, "ruta": ruta, "mensaje": mensaje, "nube": False, "propuesta": None, "propuesta_estado": None, "propuesta_mensaje": None}
    d.update(extra)
    return d


def clasificar_datos(ruta_in, musica=None, con_propuesta=True):
    """Tabla de la spec §5.3. Estados: nueva, existente, subcarpeta, rechazada. No crea ni cambia nada."""
    ruta = normalizar(ruta_in)
    r = rechazo_comun(ruta)
    if r:
        return clase("rechazada", ruta, r)
    m = normalizar(musica) if musica else None
    if m:
        if ruta == m:
            return clase("rechazada", ruta, "Esa es la carpeta de tu música. Las descargas necesitan su propia carpeta.")
        if dentro(m, ruta):
            return clase("rechazada", ruta, "Esa carpeta contiene a la de tu música. Elige una carpeta aparte o una dentro de la música.")
    if os.path.exists(ruta) and not os.path.isdir(ruta):
        return clase("rechazada", ruta, "Eso es un archivo, no una carpeta.")
    nube = en_nube(ruta)
    if not os.path.isdir(ruta):
        c = clase("nueva", ruta, "Se creará una biblioteca nueva en esta carpeta.")
    else:
        try:
            contenido = os.listdir(ruta)
        except OSError:
            return clase("rechazada", ruta, "No puedo leer esa carpeta. Elige otra.")
        if not contenido:
            c = clase("nueva", ruta, "Carpeta vacía: se usará para una biblioteca nueva.")
        elif os.path.isfile(os.path.join(ruta, "musica.db")):
            c = clase("existente", ruta, "Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.")
        else:
            c = clase("subcarpeta", ruta, "Esa carpeta ya tiene otros archivos, así que MD-Time no la usará directamente.")
            if con_propuesta:
                cs = clasificar_datos(os.path.join(ruta, "MD-Time"), musica, con_propuesta=False)
                if cs["estado"] == "subcarpeta":
                    cs = clase("rechazada", cs["ruta"], "La subcarpeta MD-Time ya existe y tiene otros archivos que no son de MD-Time.")
                c.update(propuesta=cs["ruta"], propuesta_estado=cs["estado"], propuesta_mensaje=cs["mensaje"])
    c["nube"] = nube
    return c


def clasificar_musica(ruta_in):
    ruta = normalizar(ruta_in)
    r = rechazo_comun(ruta)
    if r:
        return clase("rechazada", ruta, r)
    if not os.path.isdir(ruta):
        return clase("rechazada", ruta, "Esa carpeta no existe. Elige la carpeta donde tienes tu música.")
    if not os.access(ruta, os.R_OK | os.X_OK):
        return clase("rechazada", ruta, "No tengo permiso para leer esa carpeta. Elige otra.")
    return clase("existente", ruta, "Se usará para buscar tu música.")


# ---------- .env ----------

LINEA_ENV = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=(.*)$")


def a_valor_env(valor: str) -> str:
    """Comillas simples (sin interpolar); si lleva «'», comillas dobles con «$$» y «\\\"». Mismas reglas que el instalador de Windows."""
    if re.search(r"[\r\n\x00]", valor):
        raise ValueError("El valor tiene caracteres de control.")
    v = valor.replace("\\", "/")
    if "'" not in v:
        return f"'{v}'"
    return '"' + v.replace('"', '\\"').replace("$", "$$") + '"'


def de_valor_env(crudo: str) -> str:
    t = crudo.strip()
    if len(t) >= 2 and t[0] == "'" and t[-1] == "'":
        return t[1:-1]
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return t[1:-1].replace('\\"', '"').replace("$$", "$")
    return re.sub(r"\s+#.*$", "", t).strip()


def leer_env(ruta: str) -> str:
    with open(ruta, encoding="utf-8-sig", newline="") as f:  # quita un BOM si lo hubiera
        return f.read()


def valores_env(ruta: str) -> dict:
    r = {}
    if os.path.isfile(ruta):
        for linea in re.split(r"\r?\n", leer_env(ruta)):
            m = LINEA_ENV.match(linea)
            if m:
                r[m.group(1)] = de_valor_env(m.group(2))
    return r


def texto_env_nuevo(ruta: str, valores: dict) -> str:
    texto = leer_env(ruta) if os.path.isfile(ruta) else ""
    eol = "\r\n" if "\r\n" in texto else "\n"
    lineas = re.split(r"\r?\n", texto) if texto else []
    if lineas and lineas[-1] == "":
        lineas.pop()
    hechas, salida = set(), []
    for l in lineas:
        m = LINEA_ENV.match(l)
        if m and m.group(1) in valores:
            k = m.group(1)
            if k in hechas:
                continue  # una repetición mandaría sobre la nueva
            hechas.add(k)
            salida.append(f"{k}={a_valor_env(valores[k])}")
        else:
            salida.append(l)
    for k, v in valores.items():
        if k not in hechas:
            salida.append(f"{k}={a_valor_env(v)}")
    return eol.join(salida) + eol


def paso(nombre: str) -> None:
    if PASO_HOOK:
        PASO_HOOK(nombre)


def _leer_bytes(ruta: str):
    """Los bytes del archivo, o None si no existe."""
    if not os.path.isfile(ruta):
        return None
    with open(ruta, "rb") as f:
        return f.read()


def _escribir_atomico(destino: str, datos: bytes, modo=None) -> None:
    """Escribe en un temporal de la misma carpeta y lo pone en su sitio de una vez. El temporal no sobrevive a un fallo."""
    tmp = os.path.join(os.path.dirname(os.path.abspath(destino)), ".env.nuevo-" + uuid.uuid4().hex)
    try:
        with open(tmp, "wb") as f:
            f.write(datos)
            f.flush()
            os.fsync(f.fileno())
        if modo is not None:
            os.chmod(tmp, modo)
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _restaurar(ruta: str, existia: bool, datos, modo):
    """Deja un archivo como estaba (con sus bytes, o sin existir). Devuelve un texto si no pudo, o None."""
    try:
        hay = os.path.isfile(ruta)
        if existia:
            if hay and _leer_bytes(ruta) == datos:
                return None
            _escribir_atomico(ruta, datos, modo)
        elif hay:
            os.unlink(ruta)
        return None
    except OSError as e:
        return f"No pude dejar {os.path.basename(ruta)} como estaba ({e.strerror or e})."


def guardar_env(ruta: str, texto: str) -> None:
    """Pone el .env nuevo y la copia .env.anterior (UTF-8 sin BOM), cada uno de una vez (os.replace).
    Si falla algo, .env, .env.anterior y los temporales quedan como estaban y se lanza el error; si ni eso se pudo,
    el error lleva en `.restos` lo que quedó sin deshacer."""
    carpeta = os.path.dirname(os.path.abspath(ruta))
    anterior = os.path.join(carpeta, ".env.anterior")
    tmp = os.path.join(carpeta, ".env.nuevo-" + uuid.uuid4().hex)
    aplicando = False
    existia = ant_existia = False
    orig = ant_orig = modo = ant_modo = None
    try:
        paso("escribir-temporal")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        paso("leer-actual")
        orig = _leer_bytes(ruta)
        existia = orig is not None
        ant_orig = _leer_bytes(anterior)
        ant_existia = ant_orig is not None
        if existia:
            modo = os.stat(ruta).st_mode & 0o777
            os.chmod(tmp, modo)
        if ant_existia:
            ant_modo = os.stat(anterior).st_mode & 0o777
        paso("reemplazar")
        aplicando = True  # desde aquí pudo cambiar algo
        if existia:
            _escribir_atomico(anterior, orig, modo)
        os.replace(tmp, ruta)
        paso("despues-de-reemplazar")
    except BaseException as e:
        restos = []
        if aplicando:
            for r, ex, d, m in ((ruta, existia, orig, modo), (anterior, ant_existia, ant_orig, ant_modo)):
                t = _restaurar(r, ex, d, m)
                if t:
                    restos.append(t)
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                restos.append(f"No pude quitar el temporal {os.path.basename(tmp)}.")
        if restos:
            try:
                e.restos = " ".join(restos)
            except Exception:  # noqa: BLE001
                pass
        raise


def crear_con_rastro(ruta: str, creadas: list) -> None:
    """Crea la carpeta y los padres que falten; anota en `creadas` cada una que crea esta llamada, de fuera adentro."""
    faltan, p = [], ruta
    while not os.path.isdir(p):
        faltan.append(p)
        padre = os.path.dirname(p)
        if padre == p:
            break
        p = padre
    for f in reversed(faltan):
        os.mkdir(f)
        creadas.append(f)


def quitar_creadas(creadas: list):
    """Quita las carpetas que creó esta ejecución, de dentro afuera, solo si siguen vacías (nunca recursivo).
    Devuelve un texto con lo que no pudo quitar, o None."""
    for p in reversed(creadas):
        if not os.path.isdir(p):
            continue
        try:
            if os.listdir(p):
                return f"La carpeta {p} ya tiene archivos y no la quité."
            os.rmdir(p)
        except OSError as e:
            return f"No pude quitar la carpeta {p} ({e.strerror or e})."
    return None


# ---------- Docker (opcional) ----------

def docker_cmd():
    return os.environ.get("MDTIME_DOCKER", "docker")


def entorno_limpio():
    """Sin variables MUSICA_*, UID ni GID del shell: mandarían sobre el archivo que se quiere comprobar."""
    return {k: v for k, v in os.environ.items() if not (k.startswith("MUSICA_") or k in ("UID", "GID"))}


def validar_compose(raiz: str, env_tmp: str, datos: str, musica: str):
    """None si Docker entiende exactamente las rutas (o si no hay Docker: no se puede comprobar); si no, un texto de error."""
    try:
        r = subprocess.run(
            [docker_cmd(), "compose", "--project-directory", raiz, "--env-file", env_tmp, "-f", os.path.join(raiz, "compose.yaml"),
             "config", "--format", "json"],
            capture_output=True, text=True, timeout=60, env=entorno_limpio())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        aviso("Aviso: no encuentro Docker (o no respondió); no pude comprobar las rutas con «docker compose config».")
        return None
    if r.returncode != 0:
        primera = next((l.strip() for l in r.stderr.splitlines() if l.strip()), "(sin mensaje)")[:300]
        return f"Docker no aceptó esas carpetas: {primera}"
    try:
        vols = json.loads(r.stdout)["services"]["app"]["volumes"]
    except (ValueError, KeyError, TypeError):
        return "No entendí lo que Docker devolvió."
    for destino, esperado in (("/data", datos), ("/musica", musica)):
        v = [x for x in vols if x.get("target") == destino]
        if len(v) != 1:
            return f"Docker no conectó la carpeta {destino}."
        # «docker compose config» escribe cada «$» como «$$» en su salida: se deshace antes de comparar.
        if v[0].get("source", "").replace("$$", "$").rstrip("/") != esperado.rstrip("/"):
            return f"Docker entiende otra ruta para {destino}; no cambio nada."
    return None


def proyecto_compose(raiz: str) -> str:
    """Nombre de proyecto que Compose le da a esta carpeta (su nombre en minúsculas, sin caracteres raros)."""
    return re.sub(r"[^-_a-z0-9]", "", os.path.basename(os.path.normpath(raiz)).lower())


def es_md_time(ci: dict) -> bool:
    """Etiqueta de Compose «servicio app» más la señal propia de la imagen: el puerto 8765 y MUSICA_DIR=/data (el Dockerfile los pone
    en todas sus versiones). Otro proyecto con un servicio «app» no cumple lo segundo."""
    cfg = ci.get("Config") or {}
    if (cfg.get("Labels") or {}).get("com.docker.compose.service") != "app":
        return False
    return "MUSICA_DIR=/data" in (cfg.get("Env") or []) and "8765/tcp" in (cfg.get("ExposedPorts") or {})


def contenedores():
    """Todos los MD-Time de Docker, en marcha o parados y con el nombre que tengan (md-time-app-1, md-time-main-app-1...).
    Cada uno: dict con id, nombre, proyecto, carpeta, corre y puerto. Solo lee.
    Devuelve [] si no hay ninguno o si Docker no está instalado (uso válido sin Docker) y None si no se pudo mirar
    (Docker no responde, tarda, falla o devuelve algo que no se entiende): ahí hay que preguntar, no seguir como si no hubiera nada."""
    try:
        r = subprocess.run([docker_cmd(), "ps", "-a", "-q", "--no-trunc", "--filter", "label=com.docker.compose.service=app"],
                           capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return None
        ids = r.stdout.split()
        if not ids:
            return []
        r = subprocess.run([docker_cmd(), "inspect", *ids], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return None
        datos = json.loads(r.stdout)
    except FileNotFoundError:
        return []
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(datos, list) or not all(isinstance(x, dict) for x in datos):
        return None
    try:
        lista = []
        for ci in datos:
            if not es_md_time(ci):
                continue
            etiquetas = ci["Config"]["Labels"]
            enlaces = (ci.get("NetworkSettings") or {}).get("Ports", {}).get("8765/tcp") or []
            puerto = next((str(b.get("HostPort")) for b in enlaces if b.get("HostIp") == "127.0.0.1" and b.get("HostPort")), "")
            lista.append({"id": ci.get("Id", ""), "nombre": str(ci.get("Name", "")).lstrip("/"),
                          "proyecto": etiquetas.get("com.docker.compose.project", ""),
                          "carpeta": etiquetas.get("com.docker.compose.project.working_dir", ""),
                          "corre": bool((ci.get("State") or {}).get("Running")), "puerto": puerto})
    except (AttributeError, KeyError, TypeError):
        return None   # JSON con otra forma de la esperada: no se entiende
    return lista


def trabajos_en_curso(puerto: str) -> int:
    """Descargas y conversiones en curso; -1 si no se pudo mirar."""
    if not puerto:
        return -1
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(puerto)}/api/jobs?limit=50", timeout=4) as r:
            jobs = json.loads(r.read().decode("utf-8"))
        n = 0
        for j in jobs:
            n += j.get("status") in ("running", "queued")
            n += sum(1 for x in (j.get("retries") or []) if x.get("status") in ("running", "queued"))
        return n
    except Exception:
        return -1


# ---------- Asistente ----------

def asistente(raiz: str) -> int:
    env_path = os.path.join(raiz, ".env")
    actual = valores_env(env_path)
    datos_act = actual.get("MUSICA_DIR")
    musica_act = actual.get("MUSICA_LOCAL")
    data_local = os.path.join(raiz, "data")
    if not datos_act and os.path.isfile(os.path.join(data_local, "musica.db")):
        datos_act = data_local  # sin .env, la biblioteca de «data» es la que se ve hoy

    print("Configurar las carpetas de MD-Time")
    print("(Escribe «salir» o pulsa Ctrl+C para cancelar sin cambiar nada.)\n")

    cts = contenedores()
    if cts is None:
        if not si_no("No pude comprobar si ya hay un MD-Time en Docker. Si lo hay y está haciendo descargas o conversiones, se interrumpirán.\n¿Continuar de todos modos?"):
            raise Cancelado()
        cts = []
    con_trabajos, sin_mirar = [], []
    for ct in (x for x in cts if x["corre"]):
        n = trabajos_en_curso(ct["puerto"])
        if n > 0:
            con_trabajos.append((ct["nombre"], n))
        elif n < 0:
            sin_mirar.append(ct["nombre"])
    if con_trabajos:
        total = sum(n for _, n in con_trabajos)
        detalle = "; ".join(f"{nombre}: {n}" for nombre, n in con_trabajos)
        aviso(f"Hay {total} descargas o conversiones en curso ({detalle}). Si sigues se interrumpirían.\nEspera a que terminen y vuelve a ejecutar ./start.sh --configurar.")
        print("No se cambió nada.")
        return 1
    if sin_mirar and not si_no(f"No pude comprobar si hay descargas o conversiones en curso en {', '.join(sin_mirar)}. Si las hay, se interrumpirán.\n¿Continuar de todos modos?"):
        raise Cancelado()
    antiguos = [ct for ct in cts if not (ct["carpeta"] and os.path.normpath(ct["carpeta"]) == os.path.normpath(raiz))]
    proyecto = proyecto_compose(raiz)
    sustituidos = [ct for ct in antiguos if ct["proyecto"] == proyecto]
    if antiguos:
        print("\nYa hay un MD-Time en Docker que no es el de esta instalación:\n")
        for ct in antiguos:
            print(f"  - {ct['nombre']}, {'en marcha' if ct['corre'] else 'parado'}, instalado desde: {ct['carpeta'] or 'carpeta desconocida'}")
        print(f"\nEsta carpeta: {raiz}\n")
        texto = ("Dos MD-Time no pueden usar la misma biblioteca a la vez. Si sigues, el anterior se detendrá justo antes de arrancar el nuevo (si el nuevo\n"
                 "no arranca, se intenta volver a encender). No se borra: ni él ni sus datos. Tu música y tus bibliotecas tampoco, pero dejarás de ver la biblioteca\n"
                 "de la instalación anterior hasta que elijas su carpeta.")
        if sustituidos:
            nombres = ", ".join(f"{ct['nombre']} (desde {ct['carpeta'] or 'carpeta desconocida'})" for ct in sustituidos)
            texto += (f"\n\nOjo: {nombres} usa el mismo nombre de proyecto de Compose que esta carpeta ({proyecto}). Si sigues, ese MD-Time será sustituido: Docker lo recreará\n"
                      "al arrancar el nuevo y puede que ya no se pueda reencender. Su biblioteca y su música no se borran. Para volver a usarlo, ejecuta\n"
                      "«docker compose up -d --build» en la carpeta de la que vino.")
        if not si_no(texto + "\n¿Continuar?"):
            raise Cancelado()
    detener = [ct for ct in antiguos if ct["corre"]]

    home = os.path.expanduser("~")
    prop_datos = datos_act or os.path.join(home, "Musica-app")
    prop_musica = musica_act or os.path.join(home, "Music")
    ini_datos, ini_musica = prop_datos, prop_musica
    while True:
        datos = None
        while not datos:
            sel = preguntar("Carpeta para las descargas y tu biblioteca de MD-Time", ini_datos)
            cl = clasificar_datos(sel, None)
            if cl["estado"] == "rechazada":
                aviso(cl["mensaje"]); ini_datos = sel; continue
            if cl["estado"] == "subcarpeta":
                if cl["propuesta_estado"] == "rechazada":
                    aviso(f"{cl['mensaje']}\n{cl['propuesta_mensaje']}"); ini_datos = sel; continue
                if not si_no(f"{cl['mensaje']}\n¿Usar en su lugar la subcarpeta {cl['propuesta']}?"):
                    ini_datos = sel; continue
                cl = clasificar_datos(cl["propuesta"], None, con_propuesta=False)
                if cl["estado"] == "rechazada":
                    aviso(cl["mensaje"]); continue
            if cl["nube"] and not si_no("Esa carpeta está en OneDrive u otra nube. Los programas de sincronización pueden bloquear o duplicar archivos "
                                        "de la base de datos; se recomienda otra.\n¿Usarla de todos modos?"):
                ini_datos = sel; continue
            if cl["estado"] == "existente":
                aviso(cl["mensaje"])
            datos, clase_datos = cl["ruta"], cl
        musica = None
        while not musica:
            sel = preguntar("Carpeta donde está tu música (solo se lee; no se escribe nada)", ini_musica)
            cm = clasificar_musica(sel)
            if cm["estado"] == "rechazada":
                aviso(cm["mensaje"]); ini_musica = sel; continue
            musica = cm["ruta"]
        cruce = clasificar_datos(datos, musica, con_propuesta=False)
        if cruce["estado"] == "rechazada":
            aviso(cruce["mensaje"]); ini_datos, ini_musica = datos, musica; continue
        break

    cambia_datos = bool(datos_act) and normalizar(datos_act) != datos
    cambia_musica = bool(musica_act) and normalizar(musica_act) != musica
    if os.path.isfile(env_path) and datos_act and musica_act and not cambia_datos and not cambia_musica:
        print("Las carpetas ya eran esas. No se cambió nada.")
        return 0

    estado = "biblioteca existente, se usa tal como está" if clase_datos["estado"] == "existente" else "biblioteca nueva"
    resumen = f"\nDescargas: {datos} ({estado})\nMúsica:    {musica}\n\nMD-Time no mueve, copia ni borra tu música."
    if cambia_datos and os.path.isdir(normalizar(datos_act) or datos_act):
        resumen += f"\n\nTu biblioteca actual ({normalizar(datos_act) or datos_act}) no se borra, pero dejarás de verla hasta que vuelvas a elegirla."
    print(resumen)
    if not si_no("\n¿Guardar estas carpetas?"):
        raise Cancelado()

    valores = {"MUSICA_DIR": datos, "MUSICA_LOCAL": musica}
    texto = texto_env_nuevo(env_path, valores)
    tmp_env = os.path.join(tempfile.gettempdir(), "mdtime-env-" + uuid.uuid4().hex + ".tmp")
    try:
        with open(tmp_env, "w", encoding="utf-8", newline="") as f:
            f.write(texto)
        problema = validar_compose(raiz, tmp_env, datos, musica)
    finally:
        if os.path.exists(tmp_env):
            os.unlink(tmp_env)
    if problema:
        print(f"{problema} No se cambió nada.")
        return 1
    # Desde aquí, si algo falla se deshace todo: .env y .env.anterior como estaban y se quitan las carpetas que creó este intento (si siguen vacías).
    creadas, prueba = [], None
    try:
        paso("crear-carpeta")
        crear_con_rastro(datos, creadas)
        paso("prueba-escritura")
        prueba = os.path.join(datos, ".md-time-prueba-" + uuid.uuid4().hex)
        with open(prueba, "w") as f:
            f.write("x")
        os.unlink(prueba)
        prueba = None
        paso("guardar-env")
        guardar_env(env_path, texto)
    except BaseException as e:  # noqa: BLE001  (también Ctrl+C: se deshace antes de salir)
        restos = [e.restos] if getattr(e, "restos", None) else []
        if prueba and os.path.exists(prueba):
            try:
                os.unlink(prueba)
            except OSError:
                restos.append(f"No pude quitar el archivo de prueba {prueba}.")
        t = quitar_creadas(creadas)
        if t:
            restos.append(t)
        if isinstance(e, KeyboardInterrupt) and not restos:
            print()
            raise Cancelado()
        detalle = getattr(e, "strerror", None) or str(e) or type(e).__name__
        if restos:
            print(f"No pude guardar las carpetas: {detalle}\n\nNo pude deshacerlo todo: {' '.join(restos)}")
        else:
            print(f"No pude guardar las carpetas: {detalle}\n\nNo se cambió nada.")
        if not isinstance(e, Exception) and not isinstance(e, KeyboardInterrupt):
            raise
        return 1
    print("\nCarpetas guardadas en .env.")
    if detener:
        print("\nAntes de arrancar el MD-Time de esta carpeta, detén el anterior (no lo borres; sus datos quedan):")
        for ct in detener:
            print(f"  docker stop {ct['nombre']}")
        reencender = [ct for ct in detener if ct not in sustituidos]
        if reencender:
            print("Si el nuevo no arranca, vuelve a encender el anterior:")
            for ct in reencender:
                print(f"  docker start {ct['nombre']}")
    if sustituidos:
        print(f"\nOjo: {', '.join(ct['nombre'] for ct in sustituidos)} tiene el mismo nombre de proyecto ({proyecto}): al arrancar, Docker lo va a sustituir y quizá no se pueda reencender.")
        print("Su biblioteca y su música no se borran. Para volver a usarlo: «docker compose up -d --build» en la carpeta de la que vino:")
        for ct in sustituidos:
            print(f"  {ct['carpeta'] or '(carpeta desconocida)'}")
    print("Con Docker, aplica el cambio con: docker compose up -d --build   (sin Docker, ./start.sh las usa al arrancar).")
    return 0


def main(argv) -> int:
    raiz = os.path.abspath(argv[1]) if len(argv) > 1 else os.getcwd()
    try:
        return asistente(raiz)
    except Cancelado:
        print("Cancelado. No se cambió nada.")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
