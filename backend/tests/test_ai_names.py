"""Sugerencias de nombre con IA (10.1): sin ningún CLI real; los CLIs son ejecutables falsos en tmp_path."""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from app import ai_names, config, naming
from app.ai_names import AiInput, AiResult, Style
from app.db import Database

FAKE_SCRIPT = r'''#!{python}
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
mode = open(os.path.join(here, "mode")).read().strip()
args = sys.argv[1:]
if args == ["--version"]:
    print("9.9.9 (Fake)"); sys.exit(0)
if args == ["--help"]:
    print(open(os.path.join(here, "help")).read()); sys.exit(0)
data = sys.stdin.buffer.read()
if "-p" in args and "INPUT JSON:\n" in args[args.index("-p") + 1]:
    data = args[args.index("-p") + 1].split("INPUT JSON:\n", 1)[1].encode("utf-8")
json.dump({{"stdin": data.decode("utf-8"), "cwd": os.getcwd(), "args": args,
          "env": sorted(k for k in os.environ if k.upper().startswith("MUSICA_")),
          "listing": os.listdir(".")}}, open(os.path.join(here, "capture.json"), "w"))
payload = json.loads(data)
_print = print
def print(text):
    _print(json.dumps({{"result": text, "is_error": False}}) if "--output-format" in args else text)
if mode == "sleep":
    open(os.path.join(here, "pid"), "w").write(str(os.getpid())); time.sleep(60)
elif mode == "huge":
    sys.stdout.write("x" * 200000)
elif mode == "broken":
    print("no es json {{")
elif mode == "fail":
    sys.stderr.write("Please run /login to authenticate"); sys.exit(1)
elif mode == "mixed":
    items = [{{"key": "1", "name": "Bueno - KR W"}}, {{"key": "2", "name": "a/b"}},
             {{"key": "3", "name": "x" * 300}}, {{"key": "99", "name": "Fantasma"}}]
    print(json.dumps({{"items": items}}))
else:
    print(json.dumps({{"items": [{{"key": i["key"], "name": i["title"] + " - Origen"}} for i in payload["items"]]}}))
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Ejecutable falso; devuelve (ruta, set_mode, capture).

    Es un script con ``#!`` (y el WSL falso ejecuta ``/bin/sh``): solo corre en POSIX. En Windows
    ``run_cli`` solo lanza ``.exe`` a propósito, así que estas pruebas se saltan allí."""
    if os.name == "nt":
        pytest.skip("CLI falso con #!: solo POSIX")
    exe = tmp_path / "fakecli"
    exe.write_text(FAKE_SCRIPT.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def set_mode(mode: str) -> None:
        (tmp_path / "mode").write_text(mode)

    set_mode("ok")
    (tmp_path / "help").write_text(" ".join(
        set(ai_names.ClaudeProvider.required_flags) | set(ai_names.CopilotProvider.required_flags)
    ))
    monkeypatch.setattr(ai_names.CliProvider, "executable", lambda self: str(exe))

    def capture() -> dict:
        return json.loads((tmp_path / "capture.json").read_text())

    return exe, set_mode, capture


def sample_items(n: int = 2) -> list[AiInput]:
    return ai_names.build_inputs([{"title": f"Canción {i}", "channel": "Canal", "tags": ["rock"]} for i in range(n)])


# -- entrada ------------------------------------------------------------------------------------------
def test_build_inputs_lista_blanca_y_topes():
    entries = [{
        "id": "SECRETO-ID", "url": "https://youtu.be/x", "description": "DESCRIPCION", "path": "/home/yo/musica/a.mp3",
        "title": "T", "channel": "C", "artist": "A", "tags": [f"tag{i}" for i in range(40)] + ["x" * 100],
        "rule_name": "R", "rule_origin": "O",
    }]
    [item] = ai_names.build_inputs(entries)
    assert item.key == "1" and len(item.tags) == ai_names.MAX_TAGS
    assert all(len(t) <= ai_names.MAX_TAG_CHARS for t in item.tags)
    blob = ai_names._payload([item], Style("{título}")).decode()
    for secret in ("SECRETO-ID", "youtu.be", "DESCRIPCION", "/home/yo"):
        assert secret not in blob


def test_stdin_no_lleva_rutas_ni_ids_ni_urls(fake, tmp_path, monkeypatch):
    _, _, capture = fake
    monkeypatch.setenv("MUSICA_DIR", "/ruta/secreta/datos")
    provider = ai_names.ClaudeProvider()
    items = ai_names.build_inputs([{"id": "ID-REAL", "url": "https://x.y/z", "description": "DESC", "title": "Tema"}])
    out = provider.suggest(items, Style("{título} - {origen}", ("A - KR W",)), time.monotonic() + 30)
    assert out == [AiResult("1", "Tema - Origen", None)]
    stdin = capture()["stdin"]
    for secret in ("ID-REAL", "https://", "DESC", "/ruta/secreta", str(tmp_path), "deku"):
        assert secret not in stdin
    assert json.loads(stdin)["style_examples"] == ["A - KR W"]


@pytest.mark.parametrize("cls", [ai_names.ClaudeProvider, ai_names.CopilotProvider])
def test_ambos_proveedores_mismos_datos_sin_secretos(fake, cls, monkeypatch):
    _, _, capture = fake
    monkeypatch.setenv("MUSICA_DIR", "/ruta/secreta")
    items = ai_names.build_inputs([{"id": "ID-REAL", "path": "/ruta/secreta/a.mp3", "title": "Tema"}])
    [r] = cls().suggest(items, Style("{título}", ("Uno - KR W",)), time.monotonic() + 30)
    assert r.name == "Tema - Origen"
    seen = capture()
    assert "/ruta/secreta" not in json.dumps(seen) and "ID-REAL" not in json.dumps(seen)
    assert json.loads(seen["stdin"])["items"][0]["key"] == "1"


def test_claude_datos_por_stdin_y_copilot_en_el_prompt():
    payload = b'{"items": []}'
    assert payload.decode() not in " ".join(ai_names.ClaudeProvider().flags(payload))
    assert payload.decode() in ai_names.CopilotProvider().flags(payload)[1]
    assert ai_names.ClaudeProvider.data_on_stdin and not ai_names.CopilotProvider.data_on_stdin


def test_hijo_en_carpeta_vacia_sin_musica_env(fake, monkeypatch):
    _, _, capture = fake
    monkeypatch.setenv("MUSICA_PRIVADO", "/algo")
    ai_names.ClaudeProvider().suggest(sample_items(1), Style("t"), time.monotonic() + 30)
    seen = capture()
    assert seen["env"] == []
    assert seen["listing"] == []
    assert Path(seen["cwd"]).resolve() != Path.cwd().resolve()
    assert not Path(seen["cwd"]).exists()  # se borra al terminar


# -- subproceso --------------------------------------------------------------------------------------
def test_timeout_mata_el_proceso(fake, tmp_path):
    _, set_mode, _ = fake
    set_mode("sleep")
    started = time.monotonic()
    out = ai_names.ClaudeProvider().suggest(sample_items(1), Style("t"), time.monotonic() + 1.5)
    assert out[0].error == "timeout" and time.monotonic() - started < 15
    pid = int((tmp_path / "pid").read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_deadline_ya_vencido_no_lanza_nada(fake, tmp_path):
    out = ai_names.ClaudeProvider().suggest(sample_items(1), Style("t"), time.monotonic() - 1)
    assert out[0].error == "timeout" and not (tmp_path / "capture.json").exists()


def test_salida_enorme_es_invalid(fake):
    _, set_mode, _ = fake
    set_mode("huge")
    out = ai_names.CopilotProvider().suggest(sample_items(2), Style("t"), time.monotonic() + 30)
    assert [r.error for r in out] == ["invalid", "invalid"]


def test_json_roto_es_invalid(fake):
    _, set_mode, _ = fake
    set_mode("broken")
    out = ai_names.CopilotProvider().suggest(sample_items(1), Style("t"), time.monotonic() + 30)
    assert out[0].error == "invalid"


def test_codigo_distinto_de_cero_y_sin_sesion(fake):
    _, set_mode, _ = fake
    set_mode("fail")
    [r] = ai_names.CopilotProvider().suggest(sample_items(1), Style("t"), time.monotonic() + 30)
    assert r.error == "failed" and r.detail == ai_names.LOGIN_DETAIL and r.name is None


def test_cli_no_instalado(monkeypatch):
    monkeypatch.setattr(ai_names, "_is_windows", lambda: False)  # camino nativo (en Windows iría a WSL)
    monkeypatch.setattr(ai_names.CliProvider, "executable", lambda self: None)
    p = ai_names.ClaudeProvider()
    assert p.suggest(sample_items(2), Style("t"), time.monotonic() + 5)[0].error == "not_found"
    assert p.available() == ai_names.Availability(False, "", "no encontrado")
    out = ai_names.run_cli(["/no/existe/nada"], b"")
    assert out.error == "not_found"


def test_filas_malas_no_tumban_las_buenas(fake):
    _, set_mode, _ = fake
    set_mode("mixed")
    out = ai_names.ClaudeProvider().suggest(sample_items(4), Style("t"), time.monotonic() + 30)
    assert [(r.key, r.name, r.error) for r in out] == [
        ("1", "Bueno - KR W", None), ("2", None, "invalid"), ("3", None, "invalid"), ("4", None, "empty"),
    ]


def test_tandas_de_diez(fake):
    out = ai_names.ClaudeProvider().suggest(sample_items(25), Style("t"), time.monotonic() + 60)
    assert len(out) == 25 and all(r.error is None for r in out)


def test_available_con_cli_falso(fake):
    p = ai_names.ClaudeProvider()
    assert p.available() == ai_names.Availability(True, "9.9.9", "")
    exe, _, _ = fake
    (exe.parent / "help").write_text("--output-format")
    assert p.available().reason == "versión no compatible"


def test_banderas_de_los_proveedores():
    claude = ai_names.ClaudeProvider("opus").flags()
    assert "--tools" in claude and claude[claude.index("--tools") + 1] == "" and claude[-2:] == ["--model", "opus"]
    assert "--bare" not in claude
    copilot = ai_names.CopilotProvider().flags()
    assert "--available-tools=" in copilot and "--model" not in copilot
    assert set(ai_names.PROVIDERS) == {"claude", "copilot"}


def test_sin_shell_true_en_el_codigo():
    assert "shell=True" not in Path(ai_names.__file__).read_text()


# -- validate_name ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    "", "   ", "a/b", "a\\b", "uno..dos", "nombre\ncon salto", "ver http://x.com", "https://x", "tema.mp3", "tema.FLAC",
    "x" * 201, "tab\taqui", "nombre?", "con:dos", "termina.", None, 5, ["a"],
])
def test_validate_rechaza(bad):
    assert ai_names.validate_name(bad) is None


@pytest.mark.parametrize("good", ["Okayu, Fubuki Hololive", "  Tema - KR W ", "日本語 - 仮面ライダー", "x" * 120])
def test_validate_acepta_sin_corregir(good):
    assert ai_names.validate_name(good) == good.strip()


# -- muestra de estilo -------------------------------------------------------------------------------------
@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "t.sqlite")
    database.conn.execute("PRAGMA foreign_keys = OFF")
    return database


def add(db, new_rel, status="hecho", n=[0]):
    n[0] += 1
    db.add_rename(batch="b", root="musica", old_rel="viejo.mp3", new_rel=new_rel, temp_name="t",
                  size=1, mtime_ns=1, status=status, created_at=f"2026-01-01T00:00:{n[0]:02d}")


def test_style_examples_filtra_y_limita(db):
    engine = naming.Engine()
    for i in range(30):
        add(db, f"carpeta/privada/Tema {i} - KR Build.mp3")  # mismo origen: solo 2
    for origin in ("KR W", "KR Zero-One", "Hololive", "Gotchard", "KR Ghost", "KR Decade", "KR Fourze", "KR Kabuto", "KR Den-O", "KR Kuuga"):
        add(db, f"Canción {origin} - {origin}.flac")
    add(db, "Cosa rara.mp3")  # revisar
    add(db, "Pendiente - KR Build 2.mp3", status="pendiente")
    db.conn.execute("INSERT INTO music_exports (track_id, rel, item_id, created_at) VALUES ('t', 'sub/Aria - Hololive.opus', 1, '2026-01-02')")
    db.conn.commit()
    out = ai_names.style_examples(db, engine)
    assert 0 < len(out) <= ai_names.STYLE_EXAMPLES_MAX
    assert len(set(out)) == len(out)
    assert all("/" not in o and not o.endswith((".mp3", ".flac", ".opus")) for o in out)
    assert "Cosa rara" not in out and not any("Pendiente" in o for o in out)
    assert sum(1 for o in out if o.endswith("KR Build")) <= ai_names.STYLE_PER_ORIGIN
    for o in out:  # solo reconocidos como «segura»
        p = engine.propose(naming.Signals(title=o))
        assert p.status == naming.SURE and p.origin


def test_style_examples_base_vacia(db):
    assert ai_names.style_examples(db, naming.Engine()) == ()


def test_style_examples_descarta_nombres_invalidos(db):
    add(db, "Con http - KR Build.mp3")
    assert ai_names.style_examples(db, naming.Engine()) == ()


def test_muestra_en_stdin_solo_nombres(fake, db):
    _, _, capture = fake
    add(db, "carpeta/Aria - Hololive.mp3")
    style = Style("{título} - {origen}", ai_names.style_examples(db, naming.Engine()))
    ai_names.ClaudeProvider().suggest(sample_items(1), style, time.monotonic() + 30)
    data = json.loads(capture()["stdin"])
    assert data["style_examples"] == ["Aria - Hololive"]
    assert "carpeta" not in capture()["stdin"] and ".mp3" not in capture()["stdin"]


# -- ia.json ----------------------------------------------------------------------------------------------
@pytest.fixture
def privado(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICA_PRIVADO", str(tmp_path / "priv"))
    return tmp_path / "priv"


def test_ia_json_ausente_roto_o_desconocido_queda_apagado(privado):
    ids = list(ai_names.PROVIDERS)
    cfg, warn = config.load_ai_config(ids)
    assert cfg["enabled"] is False and warn is None
    privado.mkdir()
    for content in ("{roto", '{"enabled": true, "provider": "gpt"}', '{"enabled": "si"}', "[]", '{"model": "a b"}',
                    '{"runner": "x"}', '{"wsl_distro": "../x"}'):
        (privado / "ia.json").write_text(content)
        cfg, warn = config.load_ai_config(ids)
        assert cfg["enabled"] is False and warn


def test_ia_json_guardado_0600_y_relectura(privado):
    ids = list(ai_names.PROVIDERS)
    saved = config.save_ai_config({"enabled": True, "provider": "copilot", "model": "gpt-5.6:x"}, ids)
    path = config.ai_config_path()
    assert path == privado / "ia.json"
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert config.load_ai_config(ids) == (saved, None)
    assert list(privado.glob("guardando-*")) == []
    with pytest.raises(ValueError):
        config.save_ai_config({"provider": "otro"}, ids)


def test_ia_json_en_gitignore():
    root = Path(__file__).resolve().parents[2]
    assert "ia.json" in (root / ".gitignore").read_text().splitlines()


# -- Windows por WSL (10.1b) -----------------------------------------------------------------------------------
UTF16_LIST = b"\xff\xfe" + "Debian\r\nUbuntu-22.04\r\n\r\n".encode("utf-16-le")

FAKE_WSL = r'''#!{python}
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
mode = open(os.path.join(here, "wslmode")).read().strip()
args = sys.argv[1:]
open(os.path.join(here, "wslargs.txt"), "w").write("\0".join(args))
if args == ["-l", "-q"]:
    sys.stdout.buffer.write(open(os.path.join(here, "wsllist"), "rb").read()); sys.exit(0)
if mode in ("98", "97", "124", "137"):
    sys.exit(int(mode))
if mode == "ownerr":
    sys.stderr.buffer.write("Distribución inexistente".encode("utf-16-le")); sys.exit(1)
rest = args[args.index("-e") + 1:]
os.execv(rest[0], rest)  # /bin/sh -lc WSL_SCRIPT md-time cli ...: el script real, en Linux
'''


@pytest.fixture
def wsl(tmp_path, monkeypatch, fake):
    exe = tmp_path / "wsl.exe"
    exe.write_text(FAKE_WSL.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "wslmode").write_text("pass")
    (tmp_path / "wsllist").write_bytes(UTF16_LIST)
    monkeypatch.setattr(ai_names, "wsl_exe", lambda: str(exe))
    monkeypatch.setattr(ai_names, "_is_windows", lambda: True)
    monkeypatch.setattr(ai_names, "_distros_cache", None)
    fake_cli = fake[0]

    def provider(cls=ai_names.ClaudeProvider, **kw):
        p = cls(**{"runner": "wsl", "wsl_distro": "Debian", **kw})
        p.cli = str(fake_cli)  # command -v acepta ruta absoluta
        return p

    def set_wsl_mode(mode: str) -> None:
        (tmp_path / "wslmode").write_text(mode)

    def wsl_args() -> list[str]:
        return (tmp_path / "wslargs.txt").read_text().split("\0")

    return provider, set_wsl_mode, wsl_args


def test_wsl_exe_sale_de_systemroot(monkeypatch):
    monkeypatch.setenv("SystemRoot", "D:\\Win")
    assert ai_names.wsl_exe() == "D:\\Win\\System32\\wsl.exe"
    monkeypatch.delenv("SystemRoot")
    assert ai_names.wsl_exe() == "C:\\Windows\\System32\\wsl.exe"
    monkeypatch.setenv("PATH", "/otra/ruta")
    assert ai_names.wsl_exe().endswith("System32\\wsl.exe")


def test_wsl_argv_exacto():
    argv = ai_names.wsl_argv("Debian", "claude", ["-p", "--tools", "", "--model", "opus"], ["Debian"])
    assert argv == [ai_names.wsl_exe(), "-d", "Debian", "-e", "/bin/sh", "-lc", ai_names.WSL_SCRIPT,
                    "md-time", "claude", "-p", "--tools", "", "--model", "opus"]
    assert argv.index("-e") < argv.index("-lc") and "--" not in argv


def test_wsl_argv_copilot_conserva_el_prompt_tal_cual():
    payload = '{"items": [{"key": "1", "title": "Cañón \\"x\\"\\n2"}]}'.encode()
    flags = ai_names.CopilotProvider().flags(payload)
    argv = ai_names.wsl_argv("Debian", "copilot", flags, ["Debian"])
    assert argv[-len(flags):] == flags and payload.decode() in argv[-len(flags) + 1]
    assert argv[:9].count(ai_names.WSL_SCRIPT) == 1 and argv.count(ai_names.WSL_SCRIPT) == 1


@pytest.mark.parametrize("bad", ["", "Deb ian", "a;b", "../x", "x" * 65, "Otra"])
def test_wsl_argv_distro_invalida(bad):
    with pytest.raises(ai_names.WslError):
        ai_names.wsl_argv(bad, "claude", [], ["Debian"])


def test_decodifica_lista_utf16_con_bom():
    assert ai_names.parse_wsl_list(UTF16_LIST) == ["Debian", "Ubuntu-22.04"]
    assert ai_names.parse_wsl_list("Debian\n\nmal nombre\n".encode()) == ["Debian"]
    assert ai_names.parse_wsl_list(b"") == []
    assert ai_names.parse_wsl_list(b"\xff\xfe") == []


def test_list_wsl_distros_con_wsl_falso(wsl, tmp_path):
    assert ai_names.list_wsl_distros() == ["Debian", "Ubuntu-22.04"]
    assert (tmp_path / "wslargs.txt").read_text() == "-l\0-q"
    (tmp_path / "wsllist").write_bytes(b"")
    assert ai_names.list_wsl_distros() == []


def test_wsl_script_real_en_sh_lc(fake, tmp_path):
    import subprocess

    exe, set_mode, capture = fake
    r = subprocess.run(["/bin/sh", "-lc", ai_names.WSL_SCRIPT, "md-time", str(exe), "--version"],
                       capture_output=True, timeout=30)
    assert r.returncode == 0 and b"9.9.9" in r.stdout
    r = subprocess.run(["/bin/sh", "-lc", ai_names.WSL_SCRIPT, "md-time", "no-existe-xyz"], capture_output=True, timeout=30)
    assert r.returncode == 98
    # corre en una carpeta vacía de Linux que se borra, con la variable que evita CLAUDE.md
    subprocess.run(["/bin/sh", "-lc", ai_names.WSL_SCRIPT, "md-time", str(exe)], input=b'{"items": []}', capture_output=True, timeout=30)
    seen = capture()
    assert seen["listing"] == [] and not Path(seen["cwd"]).exists()
    r = subprocess.run(["/bin/sh", "-lc", ai_names.WSL_SCRIPT, "md-time", "sh", "-c", "echo $CLAUDE_CODE_DISABLE_CLAUDE_MDS"],
                       capture_output=True, timeout=30)
    assert r.stdout.strip() == b"1"


@pytest.mark.skipif(os.name == "nt", reason="ejecuta /bin/sh de Linux")
def test_wsl_script_encuentra_clis_de_nvm(tmp_path):
    """``sh -l`` no carga nvm: el script busca el CLI en las carpetas de nvm y antepone esa carpeta."""
    import subprocess

    bin_dir = tmp_path / ".nvm" / "versions" / "node" / "v99.0.0" / "bin"
    bin_dir.mkdir(parents=True)
    cli = bin_dir / "cli-de-nvm-xyz"
    cli.write_text("#!/bin/sh\necho \"ok $PATH\"\n")
    cli.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    r = subprocess.run(["/bin/sh", "-c", ai_names.WSL_SCRIPT, "md-time", "cli-de-nvm-xyz"],
                       capture_output=True, timeout=30, env=env)
    assert r.returncode == 0 and r.stdout.startswith(f"ok {bin_dir}:".encode())
    cli.unlink()
    r = subprocess.run(["/bin/sh", "-c", ai_names.WSL_SCRIPT, "md-time", "cli-de-nvm-xyz"],
                       capture_output=True, timeout=30, env=env)
    assert r.returncode == 98


@pytest.mark.skipif(os.name == "nt", reason="ejecuta /bin/sh y timeout de Linux")
def test_wsl_script_corta_con_timeout_de_linux(tmp_path):
    import subprocess

    script = ai_names.WSL_SCRIPT.replace("timeout -k 5 85", "timeout -k 1 1")
    r = subprocess.run(["/bin/sh", "-lc", script, "md-time", "sleep", "30"], capture_output=True, timeout=30)
    assert r.returncode == 124


def test_wsl_extremo_a_extremo_claude_y_copilot(wsl, fake):
    provider, _, wsl_args = wsl
    _, _, capture = fake
    for cls in (ai_names.ClaudeProvider, ai_names.CopilotProvider):
        [r] = provider(cls).suggest(sample_items(1), Style("{título}"), time.monotonic() + 30)
        assert r == AiResult("1", "Canción 0 - Origen", None)
        args = wsl_args()
        assert args[:6] == ["-d", "Debian", "-e", "/bin/sh", "-lc", ai_names.WSL_SCRIPT]
        assert json.loads(capture()["stdin"])["items"][0]["title"] == "Canción 0"


@pytest.mark.parametrize("code,error", [("98", "not_found"), ("97", "failed"), ("124", "timeout"), ("137", "timeout"), ("ownerr", "not_found")])
def test_wsl_mapeo_de_codigos(wsl, code, error):
    provider, set_wsl_mode, _ = wsl
    set_wsl_mode(code)
    [r] = provider().suggest(sample_items(1), Style("t"), time.monotonic() + 30)
    assert (r.name, r.error) == (None, error)


def test_wsl_distro_fuera_de_lista_no_lanza_nada(wsl, tmp_path):
    provider, _, _ = wsl
    ai_names.list_wsl_distros()
    (tmp_path / "wslargs.txt").unlink(missing_ok=True)
    [r] = provider(wsl_distro="Otra").suggest(sample_items(1), Style("t"), time.monotonic() + 30)
    assert r.error == "not_found" and not (tmp_path / "wslargs.txt").exists()


def test_available_por_wsl(wsl, tmp_path):
    provider, set_wsl_mode, _ = wsl
    assert provider().available() == ai_names.Availability(True, "9.9.9", "")
    assert provider(wsl_distro="Otra").available().reason == "distro no encontrada"
    assert provider(wsl_distro="").available().reason == "distro no encontrada"
    set_wsl_mode("98")
    assert provider().available().reason.endswith("no está en Debian")
    p = provider()
    (tmp_path / "wsl.exe").unlink()
    assert p.available().reason == "WSL no instalado"


def test_runner_auto_nativo_o_wsl(wsl, monkeypatch):
    provider, _, _ = wsl
    p = provider(runner="auto")
    monkeypatch.setattr(ai_names.CliProvider, "executable", lambda self: "C:\\bin\\claude.exe")
    assert p.mode() == "native" and p.launch_argv(["--x"]) == ["C:\\bin\\claude.exe", "--x"]
    monkeypatch.setattr(ai_names.CliProvider, "executable", lambda self: None)
    assert p.mode() == "wsl" and p.launch_argv(["--x"])[1:3] == ["-d", "Debian"]
    assert provider(runner="native").launch_argv(["--x"]) is None
    monkeypatch.setattr(ai_names.CliProvider, "executable", lambda self: "C:\\bin\\claude.exe")
    assert provider(runner="wsl").mode() == "wsl"


def test_en_linux_el_runner_se_ignora(monkeypatch):
    monkeypatch.setattr(ai_names, "_is_windows", lambda: False)
    assert ai_names.ClaudeProvider(runner="wsl", wsl_distro="Debian").mode() == "native"


def test_ejecutable_nativo_que_no_es_exe_se_rechaza_en_windows(monkeypatch):
    monkeypatch.setattr(ai_names, "_is_windows", lambda: True)
    monkeypatch.setattr(ai_names.shutil, "which", lambda cli: "C:\\npm\\claude.cmd")
    assert ai_names.ClaudeProvider(runner="native").executable() is None
    assert ai_names.run_cli(["C:\\npm\\claude.cmd"], b"").error == "not_found"


def test_claude_no_carga_claude_md_del_usuario(fake):
    _, _, _ = fake
    assert ai_names.child_env()["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_ia_json_runner_y_distro(privado):
    ids = list(ai_names.PROVIDERS)
    saved = config.save_ai_config({"runner": "wsl", "wsl_distro": "Debian"}, ids)
    assert config.load_ai_config(ids) == (saved, None) and saved["runner"] == "wsl"
    assert ai_names.make_provider("claude", "", saved["runner"], saved["wsl_distro"]).wsl_distro == "Debian"
