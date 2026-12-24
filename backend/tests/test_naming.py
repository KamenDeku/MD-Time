"""Motor de nombres por reglas y reglas.json."""

from __future__ import annotations

import json

import pytest

from app import naming
from app.naming import PROBABLE, REVIEW, SURE, Engine, Rules, Signals


def propose(title: str, rules: Rules | None = None, learned=(), **signals):
    return Engine(rules, learned).propose(Signals(title=title, **signals))


@pytest.mark.parametrize("title, expected", [
    # Kamen Rider
    ("Rola - KR Ex-aid", "Rola - KR Ex-Aid"),
    ("Rola - Kamen Rider Gavv", "Rola - KR Gavv"),
    ("Rola - Masked Rider Aguito", "Rola - KR Agito"),
    ("Rola - 仮面ライダーダブル", "Rola - KR W"),
    ("Kamen Rider Build OP Be The One", "Kamen Rider Build OP Be The One - KR Build"),
    ("仮面ライダードライブ SURPRISE", "仮面ライダードライブ SURPRISE - KR Drive"),
    ("Kamen Rider Black RX theme", "Kamen Rider Black RX theme - KR Black RX"),
    ("Kamen Rider Black Sun ED", "Kamen Rider Black Sun ED - KR Black Sun"),
    ("Kamen Rider Dragon Knight intro", "Kamen Rider Dragon Knight intro - KR Dragon Knight"),
    ("Kamen Rider J OST", "Kamen Rider J OST - KR J"),
    ("Climax Jump Den-O", "Climax Jump Den-O - KR Den-O"),
    ("Kamen Rider Gavv - Got Boost", "Got Boost - KR Gavv"),
    ("Rola - KR W.wav", "Rola - KR W"),
    ("Rola - KR W (2)", "Rola - KR W (2)"),
    # Super Sentai
    ("Rola - ゴジュウジャー", "Rola - Gozyuger"),
    ("Rola - Lupin vs Pat ranger", "Rola - Lupin vs Patranger"),
    ("Rola - Lupinranger VS Patranger", "Rola - Lupin vs Patranger"),
    ("Rola - Sentia King Ohger", "Rola - King-Ohger"),
    # Palabras genéricas: pasan al título, nunca son el origen
    ("Rola - Gozyuger OP", "Rola OP - Gozyuger"),
    ("Rola - KR W ED 2", "Rola ED 2 - KR W"),
    ("Rola - KR Gavv - Full", "Rola Full - KR Gavv"),
    ("Accel World - Infinite Burst - OP", "Infinite Burst OP - Accel World"),
    # Kobo
    ("Rola - Marine＆Kobo", "Rola - Marine, Kobo Hololive"),
    ("Rola Marine＆Kobo", "Rola Marine＆Kobo - Marine, Kobo Hololive"),
    ("Rola / 宝鐘マリン＆こぼ・かなえる", "Rola 宝鐘マリン＆こぼ・かなえる - Marine, Kobo Hololive"),
    ("Rola Marine × こぼ", "Rola Marine × こぼ - Marine, Kobo Hololive"),
    # Animes, series y juegos
    ("Silhouette Naruto Shippuden", "Silhouette Naruto Shippuden - Naruto"),
    ("Gurenge 鬼滅の刃", "Gurenge 鬼滅の刃 - Demon Slayer"),
    ("Rola - Kimetsu no Yaiba", "Rola - Demon Slayer"),
    ("Bleach OP 1", "Bleach OP 1 - Bleach"),
    ("Bleach - Asterisk", "Asterisk - Bleach"),
    ("Last Surprise Persona 5", "Last Surprise Persona 5 - Persona"),
    ("Hikaru 【One Piece】", "Hikaru - One Piece"),
    ("Rola - Overlord", "Rola - Overlord"),
    ("Pokémon theme", "Pokémon theme - Pokemon"),
    ("Cha-La Dragon Ball Z", "Cha-La Dragon Ball Z - Dragon Ball"),
    ("Rola - Boomboomger.mp4", "Rola - Boonboomger"),
    ("No.1 Sentai Gozyuger OP", "No.1 Sentai Gozyuger OP - Gozyuger"),
    # Hololive
    ("Rola - FUWAMOCO", "Rola - FUWAMOCO Hololive"),
    ("Rola - ルイ hololive", "Rola - Lui Hololive"),
    ("Rola - Hololive Marine", "Rola - Marine Hololive"),
    ("Rola - Okayu, Fubuki Hololive", "Rola - Okayu, Fubuki Hololive"),
    ("Rola - Nekomata Okayu × Shirakami Fubuki hololive", "Rola - Okayu, Fubuki Hololive"),
    ("Mococo cover", "Mococo cover - FUWAMOCO Hololive"),
    ("Ahoy!! / 宝鐘マリン", "Ahoy!! 宝鐘マリン - Marine Hololive"),
    ("【hololive】Song Noel", "Song Noel - Hololive"),
    ("【hololive】Song / Noel", "Song Noel - Noel Hololive"),
    # Anime, juegos y otros
    ("Again - Fullmetal Alchemist", "Again - FMA"),
    ("Peace Sign My Hero Academia", "Peace Sign My Hero Academia - MHA"),
    ("Rockman 2 Wily Stage", "Rockman 2 Wily Stage - Megaman"),
    ("Live and Learn Sonic Adventure", "Live and Learn Sonic Adventure - Sonic"),
    ("Triple Trouble Sonic.exe", "Triple Trouble Sonic.exe - Sonic.exe"),
    ("Rola - Dandadan.wav", "Rola - Dandadan"),
    ("Rola - indie cross", "Rola - INDIE CROSS"),
    ("Bad Apple 東方Project", "Bad Apple 東方Project - Touhou"),
])
def test_casos(title, expected):
    assert propose(title).name == expected


def test_varias_integrantes_en_orden():
    result = propose("Rola Nekomata Okayu × Shirakami Fubuki")
    assert result.origin == "Okayu, Fubuki Hololive"


@pytest.mark.parametrize("title", [
    "Drive my car",
    "Black Amazon X Japan",
    "J-pop mix W",
    "Surprise Drive",
    "Marine Blue Ocean",
    "Luna - Sora",
    "YOASOBI - Idol",
    "Supersonic",
    "Kamen Rider medley",
    "Kamen Rider x Kamen Rider medley",
    "Song - W",
    "東方神起 Rising Sun",
    "Bleach my soul",
    "Persona Non Grata",
    "One piece of me",
    "Overlord of darkness",
    "My fate",
    "Sora & Luna",
    "涙がこぼれる",
    "Unravel - Cover",
    "Rola - Instrumental",
    "Song - Sonic Frontiers",
])
def test_falsos_positivos_no_se_tocan(title):
    result = propose(title)
    assert (result.name, result.status, result.changes) == (title, REVIEW, False)


def test_nombre_corto_con_contexto_no_cuenta_si_no_va_pegado():
    result = propose("Drive my car", tags=("Kamen Rider", "anisong"))
    assert result.status == REVIEW


def test_conforme_no_cambia():
    for title in ("Rola - KR Gavv", "Rola - Symphogear", "Rola - Hololive", "Rola - KR Nuevo"):
        result = propose(title)
        assert (result.name, result.status, result.changes) == (title, SURE, False)


def test_el_canal_manda_y_da_seguridad():
    result = propose("Ahoy", channel="Marine Ch. 宝鐘マリン")
    assert (result.name, result.status) == ("Ahoy - Marine Hololive", SURE)
    result = propose("Idol / cover", channel="hololive ホロライブ - VTuber Group")
    assert result.origin == "Hololive"
    result = propose("Bad Apple 東方Project", channel="Pekora Ch. 兎田ぺこら")
    assert result.origin == "Pekora Hololive"


def test_descripcion_y_playlist():
    result = propose("EXCITE", description="Opening de 仮面ライダーエグゼイド")
    assert (result.name, result.status) == ("EXCITE - KR Ex-Aid", PROBABLE)
    assert propose("EXCITE", playlist="Symphogear").origin == "Symphogear"


def test_sufijos_repetidos_se_aprenden_y_unifican():
    stems = ["a - Umamusume", "b - Umamusume", "c - UMAMUSUME", "d - umamusume.wav"]
    assert propose(stems[2], learned=stems).name == "c - Umamusume"
    assert propose(stems[3], learned=stems).name == "d - Umamusume"
    assert propose("a - Umamusume", learned=stems).changes is False
    assert propose("e - Otro", learned=stems).status == REVIEW


def test_limpieza_opcional():
    title = "【MV】Ahoy (Official Video)"
    assert propose(title, channel="宝鐘マリン").name == f"{title} - Marine Hololive"
    rules = Rules(limpiar_titulo=True)
    assert propose(title, rules, channel="宝鐘マリン").name == "Ahoy - Marine Hololive"


def test_reglas_propias():
    rules = Rules.model_validate({
        "canales": {"Mi Canal": "Gozyuger", "https://youtube.com/@x": "Touhou"},
        "origenes": [{"nombre": "Uma Musume", "alias": ["ウマ娘"]}],
        "sentai": [{"nombre": "Lupin vs Pat ranger", "alias": ["Lupinranger VS Patranger"]}],
    })
    assert propose("a", rules, channel="mi canal").origin == "Gozyuger"
    assert propose("a", rules, channel="z", channel_url="https://youtube.com/@x").origin == "Touhou"
    assert propose("a ウマ娘", rules).origin == "Uma Musume"
    assert propose("a - Lupinranger", rules).origin == "Lupin vs Pat ranger"


def test_reglas_con_error_se_avisa_y_no_se_pisan(tmp_path):
    path = tmp_path / "reglas.json"
    for bad in ("{", '{"otra": 1}', '{"riders": [{"nombre": ""}]}', "[" * 100_000):
        path.write_text(bad, encoding="utf-8")
        rules, warning = naming.load_rules(tmp_path)
        assert rules == Rules() and "reglas.json" in warning
        with pytest.raises(naming.RulesError):
            naming.save_rules(tmp_path, Rules(limpiar_titulo=True))
        assert path.read_text(encoding="utf-8") == bad


def test_reglas_se_guardan_y_se_leen(tmp_path):
    naming.save_rules(tmp_path, Rules(canales={"c": "FMA"}))
    assert json.loads((tmp_path / "reglas.json").read_text(encoding="utf-8"))["canales"] == {"c": "FMA"}
    assert naming.load_rules(tmp_path) == (Rules(canales={"c": "FMA"}), None)


@pytest.mark.parametrize("word", [
    "Op", "OP", "ED", "Opening", "Ending", "Cover", "Full", "Lyric Video", "Official", "OST",
    "Instrumental", "MP3_128K",
])
def test_palabras_genericas_no_se_aprenden(word):
    stems = [f"a - {word}", f"b - {word}", f"c - {word}"]
    assert naming.learn(stems) == {}
    assert propose(stems[0], learned=stems).status == REVIEW


@pytest.mark.parametrize("suffix", [
    "Donbrothers", "Don Brothers", "Avataro Sentai Don Brothers", "Avataro Sentai Donbrothers",
])
def test_variantes_de_donbrothers_dan_el_mismo_origen(suffix):
    assert propose(f"Rola - {suffix}").origin == "Donbrothers"
