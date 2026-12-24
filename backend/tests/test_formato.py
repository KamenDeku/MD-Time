"""Formato de nombres propio: armado, lectura de nombres que ya lo cumplen y API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import naming
from app.naming import DEFAULT_FORMAT, REVIEW, SURE, Engine, Rules, Signals, format_name

VALUES = {"titulo": "Song", "origen": "KR W", "canal": "", "artista": "", "playlist": "", "n": ""}


def engine(formato: str, **rules) -> Engine:
    return Engine(Rules(formato=formato, **rules))


@pytest.mark.parametrize("formato, extra, expected", [
    ("{titulo} - {origen}", {}, "Song - KR W"),
    ("{titulo} - {canal} - {origen}", {}, "Song - KR W"),
    ("{canal} - {titulo} - {origen}", {}, "Song - KR W"),
    ("{titulo} - {origen} - {canal}", {}, "Song - KR W"),
    ("{titulo} ({canal}) - {origen}", {}, "Song - KR W"),
    ("{titulo} [{canal}]", {}, "Song"),
    ("{titulo} [{origen}, {canal}]", {}, "Song [KR W]"),
    ("{titulo} [{canal}, {origen}]", {}, "Song [KR W]"),
    ("{titulo} ({canal} - {artista})", {}, "Song"),
    ("{n}. {titulo} - {origen}", {}, "Song - KR W"),
    ("{n}. {titulo} - {origen}", {"n": "07"}, "07. Song - KR W"),
    ("{n} {titulo}", {}, "Song"),
    ("{titulo} (pista {n})", {}, "Song"),
    ("{titulo} feat. {artista} - {origen}", {}, "Song - KR W"),
    ("{titulo} feat. {artista} - {origen}", {"artista": "Ana"}, "Song feat. Ana - KR W"),
    ("{titulo} {canal} {origen}", {}, "Song KR W"),
    ("{titulo}_{canal}_{origen}", {}, "Song_KR W"),
    ("{playlist}, {titulo}, {canal}", {}, "Song"),
    ("【{origen}】{titulo}", {}, "【KR W】Song"),
    ("{titulo} - {canal}", {"canal": "A/B: C"}, "Song - A B - C"),
])
def test_variables_vacias_se_quitan_con_su_separador(formato, extra, expected):
    assert format_name(formato, {**VALUES, **extra}) == expected


def test_los_valores_no_se_tocan():
    title = "Re - Uno  (x) {canal}"
    assert format_name("{titulo} - {origen}", {**VALUES, "titulo": title}) == f"{title} - KR W"


@pytest.mark.parametrize("formato", [
    "", "{origen}", "{titulo} {nada}", "{titulo} {", "{titulo}/{origen}", "{titulo}\\{origen}",
    "{titulo}: {origen}", "{titulo} | {origen}", "{titulo}?", "{titulo}\n", ".{titulo}", "{titulo}.",
    "{titulo}\u202e", "{titulo}" + "a" * 120,
])
def test_formatos_no_validos(formato):
    # Un salto de línea al final se recorta antes de guardar, así que ese sí vale.
    if formato == "{titulo}\n":
        assert Rules(formato=formato).formato == "{titulo}"
        return
    assert naming.format_preview(formato)["error"]
    with pytest.raises(ValueError):
        Rules(formato=formato)


def test_formato_se_guarda_y_uno_malo_no_pisa_el_archivo(tmp_path):
    naming.save_rules(tmp_path, Rules(formato="{origen} - {titulo}"))
    assert naming.load_rules(tmp_path)[0].formato == "{origen} - {titulo}"
    (tmp_path / "reglas.json").write_text('{"formato": "{origen}"}', encoding="utf-8")
    rules, warning = naming.load_rules(tmp_path)
    assert rules.formato == DEFAULT_FORMAT and "formato" in warning
    with pytest.raises(naming.RulesError):
        naming.save_rules(tmp_path, Rules())


def test_propuesta_usa_las_senales():
    signals = Signals(title="Song - KR W", channel="Toei", artist="Ana", playlist="Mix", n=3)
    proposal = engine("{n}. {titulo} ({canal}, {artista}) [{playlist}] - {origen}").propose(signals)
    assert proposal.name == "03. Song (Toei, Ana) [Mix] - KR W"


@pytest.mark.parametrize("formato, name", [
    ("{origen} - {titulo}", "KR W - Song"),
    ("{origen} - {titulo}", "KR W - Uno - Dos"),
    ("{origen} - {titulo}", "KR W - Song (1)"),
    ("{titulo} ({origen})", "Song (KR W)"),
    ("[{origen}] {titulo}", "[Okayu, Fubuki Hololive] Song"),
    ("{titulo} [{origen}]", "Song [Hololive]"),
    ("{titulo} · {origen}", "Uno - Dos · KR W"),
    ("{titulo} - {canal} - {origen}", "Song - KR W"),
    ("{titulo} - {canal} - {origen}", "Song - Toei - KR W"),
    ("{titulo} - {origen} - {canal}", "Song - KR W - Toei"),
    ("{titulo} - {origen} ({canal})", "Song - KR W (Toei)"),
    ("{titulo} - {origen} ({canal})", "Song - KR W"),
    ("{n}. {titulo} - {origen}", "07. Song - KR W"),
    ("{n}. {titulo} - {origen}", "Song - KR W"),
    ("{titulo} - {origen} {n}", "Song - KR W 07"),
    ("{titulo}_{origen}", "Climax Jump Den-O_KR Den-O"),
    ("{n}. {titulo}", "07. Song"),
    ("{titulo} - {canal}", "Song - Toei"),
])
def test_un_nombre_que_ya_cumple_el_formato_es_conforme(formato, name):
    proposal = engine(formato).propose(Signals(title=name))
    assert (proposal.name, proposal.status, proposal.changes) == (name, SURE, False)
    assert proposal.reason == "ya conforme"


@pytest.mark.parametrize("formato, name, expected", [
    ("{origen} - {titulo}", "Song - KR W", "KR W - Song"),
    ("{titulo} ({origen})", "Song - KR Ex-aid", "Song (KR Ex-Aid)"),
    ("{origen} - {titulo}", "kr ex-aid - Song", "KR Ex-Aid - Song"),
    ("{origen} - {titulo}", "Song - KR W (2)", "KR W - Song (2)"),
    ("{titulo} - {canal} - {origen}", "Uno - Dos - KR Ex-aid", "Uno - Dos - KR Ex-Aid"),
    ("{n}. {titulo}", "Song - KR W", "Song"),
    ("{titulo} - {canal}", "Song - KR W", "Song"),
])
def test_otro_formato_se_propone_una_sola_vez(formato, name, expected):
    first = engine(formato).propose(Signals(title=name))
    assert (first.name, first.changes) == (expected, True)
    if "{origen}" in formato:
        again = engine(formato).propose(Signals(title=first.name))
        assert (again.name, again.changes) == (expected, False)


def test_origen_de_canal_propio_se_lee_en_el_nombre():
    rules = {"canales": {"c": "Mi Serie"}}
    proposal = engine("{origen} - {titulo}", **rules).propose(Signals(title="Mi Serie - Song"))
    assert not proposal.changes


def test_sin_origen_reconocido_no_cambia():
    for formato in ("{origen} - {titulo}", "{n}. {titulo}"):
        proposal = engine(formato).propose(Signals(title="Algo suelto"))
        assert proposal.status == REVIEW or not proposal.changes
        assert proposal.name == "Algo suelto"


@pytest.mark.parametrize("formato, current, expected", [
    ("{origen} - {titulo}", "KR W - Song", "KR Build - Song"),
    ("{origen} - {titulo}", "Song", "KR Build - Song"),
    ("{titulo} - {origen}", "Song - KR W", "Song - KR Build"),
])
def test_sugerencia_usa_el_formato(formato, current, expected):
    assert engine(formato).suggest(current, "KR Build") == expected


def test_api_formato(tmp_path):
    from app.main import create_app

    client = TestClient(create_app(data_dir=tmp_path), base_url="http://127.0.0.1:8765")
    preview = client.post("/api/rules/preview", json={"formato": "{n}. {titulo} - {origen}"}).json()
    assert preview["error"] is None
    assert [e["name"] for e in preview["examples"]][1:] == [
        "Ahoy!! - Marine Hololive", "07. Be The One - KR Build",
    ]
    bad = client.post("/api/rules/preview", json={"formato": "{origen}"}).json()
    assert bad == {"error": "El formato necesita {titulo}.", "examples": []}

    rules = client.get("/api/rules").json()["rules"]
    assert rules["formato"] == DEFAULT_FORMAT
    assert client.put("/api/rules", json={**rules, "formato": "{origen}"}).status_code == 422
    saved = client.put("/api/rules", json={**rules, "formato": "{origen} - {titulo}"}).json()
    assert saved["rules"]["formato"] == "{origen} - {titulo}"


@pytest.mark.parametrize("formato", [
    "{origen} - {titulo}", "{titulo} ({origen})", "[{origen}] {titulo}", "{titulo}_{origen}",
    "{titulo}, {origen}", "{n}. {titulo} · {origen}", "{titulo} - {canal} - {origen}",
])
@pytest.mark.parametrize("title", [
    "Rola - KR Ex-aid", "Climax Jump Den-O", "Kamen Rider Build OP Be The One", "Rola - KR W - OP",
    "Kamen Rider Gavv - Got Boost", "Rola - Marine", "Rola - Okayu, Fubuki Hololive",
    "Rola - Hololive", "Gozyuger OP", "Rola - Sonic", "KR W - Song",
])
def test_proponer_dos_veces_no_vuelve_a_cambiar(formato, title):
    first = engine(formato).propose(Signals(title=title))
    second = engine(formato).propose(Signals(title=first.name))
    assert second.name == first.name


SIMPLE = ["{titulo} {origen}", "{titulo}-{origen}", "{titulo} x {origen}"]
OTHERS = ["{origen} {titulo}", "{origen}-{titulo}", "{titulo} - {canal} {origen}", "{titulo}{origen}"]


@pytest.mark.parametrize("formato", SIMPLE + OTHERS)
@pytest.mark.parametrize("title", [
    "Song - KR W", "Two Words - KR Ex-aid", "Climax Jump Den-O", "Kamen Rider Build OP Be The One",
    "Rola - Okayu, Fubuki Hololive", "Rola Box - Sonic", "Show - KR W",
])
def test_separador_debil_no_repite_el_origen(formato, title):
    first = engine(formato).propose(Signals(title=title, channel="Toei"))
    second = engine(formato).propose(Signals(title=first.name, channel="Toei"))
    assert (second.name, second.changes, second.reason) == (first.name, False, "ya conforme")
    assert first.name.count(first.origin) == 1


@pytest.mark.parametrize("formato, name", [
    ("{titulo} {origen}", "Two Words KR W"),
    ("{titulo}-{origen}", "Two Words-KR Den-O"),
    ("{titulo} x {origen}", "Two Words x KR W"),
    ("{origen} {titulo}", "KR W Two Words"),
    ("{titulo} - {canal} {origen}", "Two Words - Toei KR W"),
    ("{titulo}{origen}", "SongKR W"),
])
def test_separador_debil_nombre_conforme(formato, name):
    proposal = engine(formato).propose(Signals(title=name, channel="Toei"))
    assert (proposal.name, proposal.changes, proposal.reason) == (name, False, "ya conforme")


@pytest.mark.parametrize("formato, name, expected", [
    ("{titulo} {origen}", "Song Kamen Rider W - KR W", "Song KR W"),
    ("{titulo} x {origen}", "Song x KR W - KR W", "Song x KR W"),
    ("{titulo} {canal} {origen}", "Song Toei - KR W", "Song Toei KR W"),
    ("{titulo} {origen}", "Song - KR W", "Song KR W"),
    ("{artista} {titulo} {origen}", "Ana Song - KR W", "Ana Song KR W"),
])
def test_quita_del_titulo_lo_que_el_formato_vuelve_a_poner(formato, name, expected):
    signals = Signals(title=name, channel="Toei", artist="Ana")
    assert engine(formato).propose(signals).name == expected


def test_aviso_solo_si_no_hay_nada_entre_variables(tmp_path):
    for formato in SIMPLE:
        preview = naming.format_preview(formato)
        assert preview["error"] is None and "warning" not in preview
    preview = naming.format_preview("{titulo}{origen}")
    assert preview["error"] is None and preview["warning"] and preview["examples"]
