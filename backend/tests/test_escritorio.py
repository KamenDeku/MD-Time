"""Supervisor de escritorio (MD-Time.exe) con procesos reales y un servidor falso."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from escritorio import __main__ as entrada
from escritorio import config, dialogos, servidor, sistema, ventana
from escritorio.supervisor import Supervisor

FALSO = Path(__file__).with_name("test_escritorio_falso_servidor.py")
PLAZO = 20


def esperar(condicion, plazo: float = PLAZO, texto: str = "la condición"):
    fin = time.monotonic() + plazo
    while time.monotonic() < fin:
        valor = condicion()
        if valor:
            return valor
        time.sleep(0.05)
    raise AssertionError(f"no se cumplió {texto}")


def puertos_libres(n: int = 3) -> list[int]:
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


class VentanaFalsa:
    def __init__(self) -> None:
        self.abierta_ahora = False
        self.urls: list[str] = []
        self.mostrada = 0
        self.cerrada = 0
        self.conocida = True  # False: navegador predeterminado, no se sabe si se cerró

    def abrir(self, url: str) -> None:
        self.urls.append(url)
        self.abierta_ahora = True

    def abierta(self):
        return self.abierta_ahora if self.conocida else None

    def mostrar(self) -> None:
        self.mostrada += 1

    def cerrar(self) -> None:
        self.cerrada += 1
        self.abierta_ahora = False


class UiFalsa:
    def __init__(self) -> None:
        self.avisos: list[str] = []
        self.respuestas: list[bool] = []
        self.primeros: list = []
        self.eleccion = None

    def aviso(self, mensaje, accion=None, **_) -> bool:
        self.avisos.append(mensaje)
        return self.respuestas.pop(0) if self.respuestas else False

    def primer_uso(self, actual=None, **_):
        self.primeros.append(actual)
        return self.eleccion


class Montaje:
    def __init__(self, tmp: Path) -> None:
        self.base = tmp / "MD-Time-App"
        self.datos = tmp / "datos con ñ"
        self.musica = tmp / "música"
        self.datos.mkdir()
        self.musica.mkdir()
        self.ui = UiFalsa()
        self.ventana = VentanaFalsa()
        self.puertos = puertos_libres()
        self.sup = None
        self.hilo = None
        self.salida = []

    def guardar(self, datos=None, musica=None) -> None:
        config.guardar(self.base / "config.json", config.Config(datos or self.datos, musica or self.musica))

    def arrancar(self, **extra) -> Supervisor:
        opciones = dict(
            base=self.base, comando=[sys.executable, str(FALSO)], web=FALSO.parent,
            herramientas=self.base.parent / "herramientas", elegir="selector", ui=self.ui,
            ventana=self.ventana, puertos=self.puertos, plazo_salud=10, plazo_cierre=3, intervalo=0.05,
        )
        opciones.update(extra)
        self.sup = Supervisor(**opciones)
        self.hilo = threading.Thread(target=lambda: self.salida.append(self.sup.ejecutar()), daemon=True)
        self.hilo.start()
        return self.sup

    def arranques(self, datos=None) -> list[dict]:
        log = (datos or self.datos) / "arranques.jsonl"
        if not log.is_file():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    @property
    def url(self) -> str:
        return self.ventana.urls[0]

    def listo(self) -> None:
        esperar(lambda: self.ventana.urls, texto="que se abra la ventana")

    def post(self, ruta: str, cuerpo: dict) -> None:
        pedido = urllib.request.Request(self.url + ruta, json.dumps(cuerpo).encode(), method="POST")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(pedido, timeout=5):
            pass

    def termina(self) -> int:
        self.hilo.join(PLAZO)
        assert not self.hilo.is_alive(), "el supervisor no terminó"
        return self.salida[0]


@pytest.fixture
def m(tmp_path):
    montaje = Montaje(tmp_path)
    yield montaje
    if montaje.hilo and montaje.hilo.is_alive():
        sistema.dar_orden(montaje.base, "salir")
        montaje.hilo.join(PLAZO)


def vivo(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True,
                             errors="replace")
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# ---------- Configuración ----------

def test_config_ida_y_vuelta_y_atomica(tmp_path):
    ruta = tmp_path / "a" / "config.json"
    config.guardar(ruta, config.Config(tmp_path / "d ñ", tmp_path / "m"))
    assert json.loads(ruta.read_text(encoding="utf-8"))["version"] == 1
    assert config.cargar(ruta) == config.Config(tmp_path / "d ñ", tmp_path / "m")
    assert list(ruta.parent.iterdir()) == [ruta]


@pytest.mark.parametrize("texto", [
    "", "no es json", "[]", '{"version": 2, "data_dir": "/a", "music_dir": "/b"}',
    '{"version": 1, "data_dir": "relativa", "music_dir": "/b"}', '{"version": 1, "data_dir": "/a"}',
])
def test_config_no_valida(tmp_path, texto):
    ruta = tmp_path / "config.json"
    ruta.write_text(texto, encoding="utf-8")
    assert config.cargar(ruta) is None


def test_config_admite_bom(tmp_path):
    ruta = tmp_path / "config.json"
    ruta.write_text(
        json.dumps({"version": 1, "data_dir": str(tmp_path), "music_dir": str(tmp_path)}),
        encoding="utf-8-sig",
    )
    assert config.cargar(ruta) is not None


# ---------- Arranque y cierre ----------

def test_contrato_de_variables_y_salida_con_0(m, monkeypatch):
    monkeypatch.setenv("MUSICA_HOST", "0.0.0.0")
    monkeypatch.setenv("MUSICA_AVISO", "viejo")
    m.guardar()
    m.arrancar()
    m.listo()
    env = m.arranques()[0]["env"]
    port = int(env["MUSICA_PORT"])
    assert port in m.puertos and m.url == f"http://127.0.0.1:{port}"
    assert env["MUSICA_ESCRITORIO"] == "1"
    assert env["MUSICA_DIR"] == str(m.datos)
    assert env["MUSICA_LOCAL"] == str(m.musica)
    assert env["MUSICA_PRIVADO"] == str(m.base / "privado")
    assert env["MUSICA_CONFIG"] == str(m.base / "config.json")
    assert env["MUSICA_WEB"] == str(FALSO.parent)
    assert env["MUSICA_ELEGIR"] == "selector"
    assert "MUSICA_AVISO" not in env and "MUSICA_HOST" not in env
    assert env["PATH"].split(os.pathsep)[0] == str(m.base.parent / "herramientas")
    m.post("/_prueba/salir", {"codigo": 0})
    assert m.termina() == 0
    assert m.ventana.cerrada and not (m.base / "instancia.json").exists()


def test_puerto_ocupado_usa_el_siguiente(m):
    with socket.socket() as ocupado:
        ocupado.bind(("127.0.0.1", m.puertos[0]))
        ocupado.listen()
        m.guardar()
        m.arrancar()
        m.listo()
    assert m.url.endswith(f":{m.puertos[1]}")


def test_sin_puertos_libres(m):
    with socket.socket() as ocupado:
        ocupado.bind(("127.0.0.1", m.puertos[0]))
        ocupado.listen()
        m.guardar()
        m.arrancar(puertos=m.puertos[:1])
        assert m.termina() == 1
    assert "puerto" in m.ui.avisos[0].lower()


def test_instancia_unica_y_segundo_clic(m):
    m.guardar()
    m.arrancar()
    m.listo()
    segundo = Supervisor(base=m.base, comando=["no-existe"], web=None, herramientas=None, elegir=None,
                         ui=UiFalsa(), ventana=VentanaFalsa())
    assert segundo.ejecutar() == 0
    esperar(lambda: m.ventana.mostrada, texto="que se muestre la ventana")
    assert len(m.arranques()) == 1
    # Con la ventana cerrada (quedan trabajos), el segundo clic la vuelve a abrir.
    (m.datos / "trabajos.json").write_text('[{"status": "running", "retries": []}]')
    m.ventana.abierta_ahora = False
    assert segundo.ejecutar() == 0
    esperar(lambda: len(m.ventana.urls) == 2, texto="que se reabra la ventana")


@pytest.mark.parametrize("trabajos", [
    [{"status": "queued", "retries": []}],
    [{"status": "done", "retries": [{"status": "running", "retries": []}]}],
])
def test_cerrar_la_ventana_con_trabajos_espera(m, trabajos):
    m.guardar()
    m.arrancar()
    m.listo()
    (m.datos / "trabajos.json").write_text(json.dumps(trabajos))
    m.ventana.abierta_ahora = False
    time.sleep(1)
    assert m.hilo.is_alive() and not (m.datos / "quit").exists()
    (m.datos / "trabajos.json").write_text('[{"status": "done", "retries": []}]')
    assert m.termina() == 0
    assert (m.datos / "quit").exists()


def test_cerrar_la_ventana_sin_trabajos_sale_y_no_quedan_procesos(m):
    m.guardar()
    m.arrancar()
    m.listo()
    pid = m.arranques()[0]["pid"]
    m.ventana.abierta_ahora = False
    assert m.termina() == 0
    assert (m.datos / "quit").exists()
    esperar(lambda: not vivo(pid), texto="que muera el servidor")


def test_quit_ignorado_se_mata_el_proceso(m):
    (m.datos / "falso.json").write_text('{"ignora_quit": true}')
    m.guardar()
    m.arrancar(plazo_cierre=1)
    m.listo()
    pid = m.arranques()[0]["pid"]
    m.ventana.abierta_ahora = False
    assert m.termina() == 0
    esperar(lambda: not vivo(pid), texto="que muera el servidor")


def test_navegador_predeterminado_no_sale_solo(m):
    m.ventana.conocida = False
    m.guardar()
    m.arrancar()
    m.listo()
    m.ventana.abierta_ahora = False
    time.sleep(0.7)
    assert m.hilo.is_alive()


# ---------- Códigos de salida ----------

def test_75_adopta_la_configuracion_nueva(m, tmp_path):
    otra = tmp_path / "otra biblioteca"
    m.guardar()
    m.arrancar()
    m.listo()
    m.post("/_prueba/cambiar", {"data_dir": str(otra), "music_dir": str(m.musica)})
    esperar(lambda: config.cargar(m.base / "config.json").data_dir == otra, texto="la promoción")
    assert not (m.base / "config.nueva.json").exists()
    env = m.arranques(otra)[0]["env"]
    assert env["MUSICA_PORT"] == m.url.rsplit(":", 1)[1] and "MUSICA_AVISO" not in env
    assert len(m.ventana.urls) == 1  # la página se recarga sola


@pytest.mark.parametrize("fallo", [4, 3, 1, "colgado"])
def test_75_con_configuracion_que_no_arranca_vuelve_atras(m, tmp_path, fallo):
    mala = tmp_path / "mala"
    mala.mkdir()
    (mala / "falso.json").write_text(json.dumps({"al_arrancar": fallo}))
    m.guardar()
    m.arrancar(plazo_salud=3)
    m.listo()
    m.post("/_prueba/cambiar", {"data_dir": str(mala), "music_dir": str(m.musica)})
    esperar(lambda: len(m.arranques()) == 2, texto="la vuelta atrás")
    assert m.arranques()[1]["env"]["MUSICA_AVISO"] == "carpetas_revertidas"
    assert config.cargar(m.base / "config.json").data_dir == m.datos
    esperar(lambda: not (m.base / "config.nueva.json").exists(), texto="borrar la nueva")
    assert len(m.arranques(mala)) == 1 and not m.ui.avisos


def test_75_sin_configuracion_nueva_sigue_con_la_anterior(m):
    m.guardar()
    m.arrancar()
    m.listo()
    m.post("/_prueba/salir", {"codigo": 75})
    esperar(lambda: len(m.arranques()) == 2, texto="el reinicio")
    assert m.arranques()[1]["env"]["MUSICA_AVISO"] == "carpetas_revertidas"


def test_nueva_olvidada_de_antes_se_borra(m, tmp_path):
    m.guardar()
    config.guardar(m.base / "config.nueva.json", config.Config(tmp_path / "x", m.musica))
    m.arrancar()
    m.listo()
    assert m.arranques() and not (m.base / "config.nueva.json").exists()


def test_4_avisa_con_el_mensaje_del_servidor(m):
    (m.datos / "falso.json").write_text('{"al_arrancar": 4}')
    m.guardar()
    m.arrancar()
    assert m.termina() == 4
    assert m.ui.avisos == ["MD-Time ya está abierto con esta biblioteca (en Docker)"]
    assert not m.ventana.urls


def test_3_deja_elegir_otras_carpetas(m, tmp_path):
    (m.datos / "falso.json").write_text('{"al_arrancar": 3}')
    buena = tmp_path / "buena"
    m.ui.respuestas = [True]
    m.ui.eleccion = config.Config(buena, m.musica)
    m.guardar()
    m.arrancar()
    m.listo()
    assert m.ui.primeros == [config.Config(m.datos, m.musica)]
    assert config.cargar(m.base / "config.json").data_dir == buena


def test_caida_un_reintento_y_luego_mensaje_sin_datos_en_el_registro(m):
    (m.datos / "falso.json").write_text('{"al_arrancar": 1}')
    m.guardar()
    entrada.preparar_registro(m.base)
    m.arrancar()
    assert m.termina() == 1
    assert len(m.arranques()) == 2 and len(m.ui.avisos) == 1
    registro = (m.base / "registros" / "md-time.log").read_text(encoding="utf-8")
    assert "ValueError" in registro and "db.py" in registro
    for privado in ("Cancion Secreta", "/ruta/privada", str(m.datos), str(m.musica)):
        assert privado not in registro


def test_caida_en_marcha_reinicia_una_vez(m):
    m.guardar()
    m.arrancar()
    m.listo()
    m.post("/_prueba/salir", {"codigo": 9})
    esperar(lambda: len(m.arranques()) == 2, texto="el reintento")
    assert not m.ui.avisos


# ---------- Primer uso ----------

def test_primer_uso_guarda_y_arranca(m):
    m.ui.eleccion = config.Config(m.datos, m.musica)
    m.arrancar()
    m.listo()
    assert m.ui.primeros == [None]
    assert config.cargar(m.base / "config.json") == m.ui.eleccion


def test_primer_uso_cancelado_no_arranca(m):
    m.arrancar()
    assert m.termina() == 0
    assert not m.arranques() and not (m.base / "config.json").exists()


def veredicto(ok=True, message="", warnings=(), library=False):
    return SimpleNamespace(ok=ok, code="x", message=message, warnings=list(warnings), library=library)


def test_propuesta_usa_la_biblioteca_existente(tmp_path):
    vieja = tmp_path / "Music" / "MiBiblioteca"
    assert dialogos.proponer(tmp_path / "Music", lambda _: [vieja]) == (vieja, True)
    assert dialogos.proponer(tmp_path / "Music", lambda _: []) == (tmp_path / "Music" / "MD-Time", False)

    def falla(_):
        raise OSError("sin permiso")

    assert dialogos.proponer(tmp_path / "Music", falla)[1] is False


def test_evaluar_las_carpetas(tmp_path):
    ok, texto = dialogos.evaluar("/d", "/m", lambda d, mu: veredicto(library=False, warnings=["Está en la nube."]))
    assert ok and "sin canciones" in texto and "Está en la nube." in texto
    ok, texto = dialogos.evaluar("/d", "/m", lambda d, mu: veredicto(library=True))
    assert ok and "sin canciones" not in texto
    assert dialogos.evaluar("/d", "/m", lambda d, mu: veredicto(False, "Es un disco de red.")) == (
        False, "Es un disco de red.")
    assert dialogos.evaluar("", "/m", lambda d, mu: veredicto())[0] is False

    def sin_parte_a(d, mu):
        raise ImportError("app.carpetas")

    assert dialogos.evaluar("/d", "/m", sin_parte_a)[0] is False


# ---------- Orden de cerrar (instalador) y selector ----------

def test_cerrar_sin_nada_abierto(tmp_path):
    assert entrada.main(["--cerrar"], base=tmp_path / "b") == 0


def test_cerrar_con_orden_y_con_trabajos(m):
    m.guardar()
    m.arrancar()
    m.listo()
    (m.datos / "trabajos.json").write_text('[{"status": "running", "retries": []}]')
    assert entrada.main(["--cerrar"], base=m.base) == 2
    assert m.hilo.is_alive()
    assert entrada.main(["--cerrar", "--forzar"], base=m.base) == 0
    assert m.termina() == 0
    assert (m.datos / "quit").exists()


def test_cerrar_mientras_arranca(m):
    (m.datos / "falso.json").write_text('{"al_arrancar": "colgado"}')
    m.guardar()
    m.arrancar(plazo_salud=60)
    esperar(m.arranques, texto="el arranque")
    assert entrada.main(["--cerrar"], base=m.base) == 0
    assert m.termina() == 0


@pytest.mark.parametrize("elegida", ["/una/carpeta ñ", ""])
def test_elegir_carpeta_escribe_el_json(tmp_path, monkeypatch, elegida):
    pedidas = []
    monkeypatch.setattr(dialogos, "elegir_carpeta", lambda inicial: pedidas.append(inicial) or elegida)
    salida = tmp_path / "salida.json"
    assert entrada.main(["--elegir-carpeta", "/inicio", str(salida)], base=tmp_path) == 0
    assert pedidas == ["/inicio"]
    esperada = str(Path(elegida)) if elegida else None  # en Windows, con «\»
    assert json.loads(salida.read_text(encoding="utf-8")) == {"path": esperada}


# ---------- Sistema y ventana ----------

def test_cerrar_el_grupo_mata_tambien_a_los_nietos(tmp_path):
    marca = tmp_path / "nieto"
    hijo = (
        "import subprocess,sys,time,pathlib;"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"pathlib.Path(r'{marca}').write_text(str(p.pid));time.sleep(60)"
    )
    grupo = sistema.Grupo([sys.executable, "-c", hijo])
    nieto = int(esperar(lambda: marca.is_file() and marca.read_text(), texto="el nieto"))
    grupo.cerrar()
    esperar(lambda: not vivo(nieto) or zombi(nieto), texto="que muera el nieto")
    assert grupo.proceso.poll() is not None


def zombi(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[1].startswith("Z")
    except OSError:
        return False


@pytest.mark.skipif(os.name != "nt", reason="Job Object de Windows")
def test_los_hijos_mueren_si_matan_al_supervisor(tmp_path):
    marca = tmp_path / "hijo"
    padre = (
        "import sys,time,pathlib;from escritorio import sistema;"
        "g=sistema.Grupo([sys.executable,'-c','import time;time.sleep(60)']);"
        f"pathlib.Path(r'{marca}').write_text(str(g.proceso.pid));time.sleep(60)"
    )
    proceso = subprocess.Popen([sys.executable, "-c", padre], cwd=Path(__file__).parents[1])
    hijo = int(esperar(lambda: marca.is_file() and marca.read_text(), texto="el hijo"))
    proceso.kill()
    proceso.wait(10)
    esperar(lambda: not vivo(hijo), texto="que muera el hijo")


def test_argumentos_de_edge(tmp_path):
    args = ventana.argumentos_edge("msedge.exe", "http://127.0.0.1:8780", tmp_path / "v")
    assert args[0] == "msedge.exe"
    assert "--app=http://127.0.0.1:8780" in args and f"--user-data-dir={tmp_path / 'v'}" in args
    assert "--no-first-run" in args


def test_ventana_de_edge_con_un_proceso_real(tmp_path, monkeypatch):
    monkeypatch.setattr(ventana, "argumentos_edge",
                        lambda *a: [sys.executable, "-c", "import time;time.sleep(60)"])
    v = ventana.Ventana(tmp_path, edge="msedge.exe")
    v.abrir("http://127.0.0.1:8780")
    assert v.abierta() is True
    v.cerrar()
    assert v.abierta() is False


def test_sin_edge_usa_el_navegador(tmp_path, monkeypatch):
    urls = []
    monkeypatch.setattr(ventana.webbrowser, "open", urls.append)
    v = ventana.Ventana(tmp_path, edge=None)
    v.abrir("http://127.0.0.1:8780")
    assert urls == ["http://127.0.0.1:8780"] and v.abierta() is None


def test_filtro_del_registro():
    assert servidor.filtrar('INFO: 127.0.0.1 - "GET /api/tracks/abc HTTP/1.1" 200') is None
    assert servidor.filtrar("[download] Destination: Mi Cancion.m4a") is None
    assert servidor.filtrar("yt_dlp.utils.DownloadError: https://youtu.be/x") == "yt_dlp.utils.DownloadError"
    assert servidor.filtrar('  File "C:\\Users\\alguien\\app\\api.py", line 3, in f') == "  api.py:3 en f"
