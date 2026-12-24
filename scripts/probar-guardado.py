#!/usr/bin/env python3
"""Pruebas del guardado de `scripts/configurar.py` (M-1): si falla cualquier paso, .env, .env.anterior y las carpetas quedan como estaban.

Lo llama scripts/probar-configurar.sh. Solo trabaja en una carpeta temporal propia; no usa Docker ni toca nada real.
Imprime una línea «ok …» o «FALLA … -> motivo» por prueba y sale con 1 si alguna falla.
"""
import builtins
import contextlib
import errno
import io
import os
import shutil
import stat
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import configurar as c  # noqa: E402

BASE = tempfile.mkdtemp(prefix="mdtime-guardado.")
N = 0
FALLOS = 0
TOTAL = 0
ES_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def prueba(nombre, f):
    global TOTAL, FALLOS
    TOTAL += 1
    try:
        f()
        print(f"  ok   {nombre}")
    except AssertionError as e:
        FALLOS += 1
        print(f"  FALLA {nombre} -> {e}")
    except Exception as e:  # noqa: BLE001
        FALLOS += 1
        print(f"  FALLA {nombre} -> {type(e).__name__}: {e}")
    finally:
        c.PASO_HOOK = None


def nuevo(env="MUSICA_DIR='/viejo'\nOTRA=1\n", anterior="de antes\n"):
    global N
    N += 1
    raiz = os.path.join(BASE, str(N), "proyecto")
    os.makedirs(raiz)
    if env is not None:
        with open(os.path.join(raiz, ".env"), "w") as f:
            f.write(env)
    if anterior is not None:
        with open(os.path.join(raiz, ".env.anterior"), "w") as f:
            f.write(anterior)
    return raiz


def leer(ruta):
    try:
        with open(ruta, "rb") as f:
            return f.read()
    except (FileNotFoundError, IsADirectoryError):
        return None


def estado(raiz):
    return (leer(os.path.join(raiz, ".env")), leer(os.path.join(raiz, ".env.anterior")))


def sin_temporales(raiz):
    sobran = [n for n in os.listdir(raiz) if n.startswith(".env.nuevo-")]
    assert not sobran, f"quedaron temporales: {sobran}"


def falla_en(paso, error=None):
    def hook(p):
        if p == paso:
            raise error or OSError(errno.EIO, "fallo simulado en " + p)
    return hook


TEXTO = "MUSICA_DIR='/nuevo'\nOTRA=1\n"

print("Guardado atómico (M-1): .env y .env.anterior")
for paso in ("escribir-temporal", "leer-actual", "reemplazar", "despues-de-reemplazar"):
    for variante, con_env, con_ant in (("con .env y .env.anterior", True, True), ("con .env sin .env.anterior", True, False), ("sin .env", False, False)):
        def t(paso=paso, con_env=con_env, con_ant=con_ant):
            raiz = nuevo("MUSICA_DIR='/viejo'\nOTRA=1\n" if con_env else None, "de antes\n" if con_ant else None)
            antes = estado(raiz)
            c.PASO_HOOK = falla_en(paso)
            try:
                c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
            except OSError:
                pass
            else:
                raise AssertionError("no falló")
            assert estado(raiz) == antes, "cambió .env o .env.anterior"
            sin_temporales(raiz)
        prueba(f"fallo en el paso «{paso}» ({variante}): todo queda como estaba", t)


def t_anterior_directorio():
    raiz = nuevo()
    os.remove(os.path.join(raiz, ".env.anterior"))
    os.makedirs(os.path.join(raiz, ".env.anterior", "dentro"))   # un .env.anterior que no se puede reemplazar de verdad
    antes = leer(os.path.join(raiz, ".env"))
    try:
        c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
    except OSError:
        pass
    else:
        raise AssertionError("no falló")
    assert leer(os.path.join(raiz, ".env")) == antes, "cambió .env"
    assert os.path.isdir(os.path.join(raiz, ".env.anterior", "dentro")), "tocó lo que había en .env.anterior"
    sin_temporales(raiz)
prueba("un .env.anterior que no se puede reemplazar (real): falla y .env queda igual", t_anterior_directorio)


def t_disco_lleno():
    raiz = nuevo()
    antes = estado(raiz)
    original = os.fsync
    def lleno(fd):
        raise OSError(errno.ENOSPC, "No space left on device")
    os.fsync = lleno
    try:
        try:
            c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
        except OSError as e:
            assert e.errno == errno.ENOSPC
        else:
            raise AssertionError("no falló")
    finally:
        os.fsync = original
    assert estado(raiz) == antes
    sin_temporales(raiz)
prueba("disco lleno al volcar el temporal: el temporal se quita y todo queda igual", t_disco_lleno)


def t_carpeta_solo_lectura():
    if ES_ROOT:
        print("  (omitida: como root los permisos no impiden escribir)")
        return
    raiz = nuevo()
    antes = estado(raiz)
    os.chmod(raiz, 0o555)
    try:
        try:
            c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
        except OSError:
            pass
        else:
            raise AssertionError("no falló")
    finally:
        os.chmod(raiz, 0o755)
    assert estado(raiz) == antes
    sin_temporales(raiz)
prueba("carpeta del proyecto sin permiso de escritura (real): falla y todo queda igual", t_carpeta_solo_lectura)


def t_ok():
    raiz = nuevo()
    orig = leer(os.path.join(raiz, ".env"))
    c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
    assert leer(os.path.join(raiz, ".env")) == TEXTO.encode()
    assert leer(os.path.join(raiz, ".env.anterior")) == orig, ".env.anterior no es el .env de antes"
    sin_temporales(raiz)
prueba("sin fallos: .env.anterior es el .env de antes y .env el nuevo", t_ok)


def t_modo():
    raiz = nuevo()
    os.chmod(os.path.join(raiz, ".env"), 0o600)
    c.guardar_env(os.path.join(raiz, ".env"), TEXTO)
    for n in (".env", ".env.anterior"):
        assert stat.S_IMODE(os.stat(os.path.join(raiz, n)).st_mode) == 0o600, f"{n} perdió el permiso 600"
prueba("se conserva el permiso del .env (600) en .env y .env.anterior", t_modo)

print("Asistente completo: la carpeta de descargas que creó este intento se quita si no se pudo guardar")


def asistente(raiz, datos, musica, respuestas=None):
    """Corre c.asistente con respuestas fijas y sin Docker. Devuelve (código, salida)."""
    resp = list(respuestas if respuestas is not None else [datos, musica, "s"])
    original_input, original_cont, original_val = builtins.input, c.contenedores, c.validar_compose
    builtins.input = lambda *_: resp.pop(0)
    c.contenedores = lambda: []
    c.validar_compose = lambda *a: None
    salida = io.StringIO()
    try:
        with contextlib.redirect_stdout(salida):
            rc = c.asistente(raiz)
    finally:
        builtins.input, c.contenedores, c.validar_compose = original_input, original_cont, original_val
    return rc, salida.getvalue()


def escenario(env="MUSICA_DIR='/viejo'\nOTRA=1\n"):
    raiz = nuevo(env, "de antes\n" if env else None)
    musica = os.path.join(os.path.dirname(raiz), "Música")
    os.makedirs(musica)
    with open(os.path.join(musica, "a.mp3"), "w") as f:
        f.write("x")
    return raiz, musica, os.path.join(os.path.dirname(raiz), "Descargas", "MD-Time")


for paso in ("crear-carpeta", "prueba-escritura", "guardar-env", "escribir-temporal", "leer-actual", "reemplazar", "despues-de-reemplazar"):
    def t(paso=paso):
        raiz, musica, datos = escenario()
        antes = estado(raiz)
        c.PASO_HOOK = falla_en(paso)
        rc, out = asistente(raiz, datos, musica)
        assert rc == 1, f"código {rc}"
        assert "No se cambió nada" in out, out
        assert not os.path.exists(datos), "quedó la carpeta de descargas"
        assert not os.path.exists(os.path.dirname(datos)), "quedó el padre que creó este intento"
        assert estado(raiz) == antes
        sin_temporales(raiz)
        assert os.listdir(musica) == ["a.mp3"], "la música cambió"
    prueba(f"asistente: fallo en «{paso}» -> sin carpeta nueva ni padres, .env y .env.anterior iguales, y dice la verdad", t)


def t_anterior_real():
    raiz, musica, datos = escenario()
    os.remove(os.path.join(raiz, ".env.anterior"))
    os.makedirs(os.path.join(raiz, ".env.anterior", "dentro"))
    antes = leer(os.path.join(raiz, ".env"))
    rc, out = asistente(raiz, datos, musica)
    assert rc == 1 and "No se cambió nada" in out, out
    assert leer(os.path.join(raiz, ".env")) == antes
    assert not os.path.exists(os.path.dirname(datos)), "quedó la carpeta que creó este intento"
prueba("asistente: un .env.anterior imposible de reemplazar (real) -> Error, nada cambia, no deja la carpeta", t_anterior_real)


def t_padre_sin_permiso():
    if ES_ROOT:
        print("  (omitida: como root los permisos no impiden escribir)")
        return
    raiz, musica, _ = escenario()
    padre = os.path.join(os.path.dirname(raiz), "SoloLectura")
    os.makedirs(padre)
    os.chmod(padre, 0o555)
    antes = estado(raiz)
    try:
        rc, out = asistente(raiz, os.path.join(padre, "a", "MD-Time"), musica)
    finally:
        os.chmod(padre, 0o755)
    assert rc == 1 and "No pude guardar" in out and "No se cambió nada" in out, out
    assert os.listdir(padre) == [], "quedó algo en la carpeta sin permiso"
    assert estado(raiz) == antes
prueba("asistente: no puede crear la carpeta (real, sin permiso) -> Error y nada cambia", t_padre_sin_permiso)


def t_padres_existentes():
    raiz, musica, _ = escenario()
    padre = os.path.join(os.path.dirname(raiz), "Descargas")
    os.makedirs(padre)
    with open(os.path.join(padre, "mio.txt"), "w") as f:
        f.write("x")
    c.PASO_HOOK = falla_en("guardar-env")
    rc, out = asistente(raiz, os.path.join(padre, "a", "b", "MD-Time"), musica)
    assert rc == 1 and "No se cambió nada" in out, out
    assert os.path.isfile(os.path.join(padre, "mio.txt")), "borró un archivo del usuario"
    assert not os.path.exists(os.path.join(padre, "a")), "quedó una carpeta que creó este intento"
prueba("asistente: solo quita lo que creó; los padres que ya existían y sus archivos se quedan", t_padres_existentes)


def t_existente_vacia():
    raiz, musica, datos = escenario()
    os.makedirs(datos)
    c.PASO_HOOK = falla_en("guardar-env")
    rc, out = asistente(raiz, datos, musica)
    assert rc == 1 and os.path.isdir(datos), "borró la carpeta que ya existía"
prueba("asistente: una carpeta de descargas que ya existía (vacía) no se borra", t_existente_vacia)


def t_con_archivo():
    raiz, musica, datos = escenario()
    def hook(p):
        if p == "guardar-env":
            with open(os.path.join(datos, "aparecio.txt"), "w") as f:
                f.write("x")
            raise OSError(errno.EIO, "fallo simulado")
    c.PASO_HOOK = hook
    rc, out = asistente(raiz, datos, musica)
    assert rc == 1
    assert os.path.isfile(os.path.join(datos, "aparecio.txt")), "borró un archivo que no era suyo"
    assert "No se cambió nada" not in out, "dijo «No se cambió nada» y no es verdad"
    assert datos in out, "no dice qué carpeta quedó"
prueba("asistente: si la carpeta creada ya tiene un archivo no la borra y NO dice «No se cambió nada»", t_con_archivo)


def t_no_puede_deshacer():
    if ES_ROOT:
        print("  (omitida: como root los permisos no impiden escribir)")
        return
    raiz, musica, datos = escenario()
    def hook(p):
        if p == "despues-de-reemplazar":
            os.chmod(raiz, 0o555)   # el deshacer ya no podrá escribir en la carpeta
            raise OSError(errno.EIO, "fallo simulado")
    c.PASO_HOOK = hook
    try:
        rc, out = asistente(raiz, datos, musica)
    finally:
        os.chmod(raiz, 0o755)
    assert rc == 1
    assert "No se cambió nada" not in out, "dijo «No se cambió nada» y no es verdad"
    assert ".env" in out and "No pude" in out, out
prueba("asistente: si no puede deshacer el .env lo dice (nunca «No se cambió nada»)", t_no_puede_deshacer)

shutil.rmtree(BASE, ignore_errors=True)
print()
print(f"{TOTAL - FALLOS} de {TOTAL} bien")
sys.exit(1 if FALLOS else 0)
