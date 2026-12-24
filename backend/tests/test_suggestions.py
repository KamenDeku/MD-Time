"""Ver todas las reglas y sugerir reglas nuevas. Solo carpetas temporales."""

from __future__ import annotations

from itertools import product

from app import naming, suggestions
from app.naming import Entry, Rules

OUTCOME = ["Uno (Outcome Memories)", "dos - OUTCOME.MEMORIES", "tres [outcome-memories]"]
SINGERS = [
    "Yukine Chris", "Kazanari Tsubasa", "Maria Cadenzavna Eve", "Tsukuyomi Shirabe",
    "Akatsuki Kirika",
]


def suggest(stems, rules=None) -> dict:
    return {s["nombre"]: s for s in suggestions.suggest(stems, rules or Rules())}


def test_agrupa_variantes_en_una_sola():
    found = suggest([*OUTCOME, "ｏｕｔｃｏｍｅ　ｍｅｍｏｒｉｅｓ cuatro", "Outcome Memories - cinco.wav"])
    assert list(found) == ["Outcome Memories"]  # ni "Outcome" ni "Memories" sueltas
    one = found["Outcome Memories"]
    assert one["archivos"] == 5 and one["grupo"] == "origenes" and len(one["ejemplos"]) == 3
    assert set(one["alias"]) == {
        "OUTCOME.MEMORIES", "outcome-memories", "outcome memories",  # la última, de ancho completo
    }


def test_un_titulo_puede_empezar_por_the_o_no():
    stems = [f"{n} [No Straight Roads]" for n in ("uno", "dos", "tres")]
    assert list(suggest(stems)) == ["No Straight Roads"]


def test_minimo_tres_archivos():
    assert suggest(OUTCOME[:2]) == {}


def test_ignora_genericas_numeros_y_lo_que_ya_cubre_una_regla():
    stems = [
        f"{word} OP ED full remix cover feat official lyrics 歌ってみた 2024 {n}"
        for n, word in enumerate(["Alfa", "Beta", "Gama"])
    ]
    assert suggest(stems) == {}
    covered = ["Sonic.exe", "SONIC.exe", "Sonic", "Touhou", "Undertale", "Friday Night Funkin'",
               "KR W", "Kamen Rider Black", "Gozyuger", "Marine Hololive"]
    assert suggest([f"{n} - {name}" for name in covered for n in ("a1", "b2", "c3")]) == {}


def test_las_reglas_del_usuario_tambien_cubren():
    assert suggest(OUTCOME, Rules(origenes=[Entry(nombre="Outcome Memories")])) == {}
    assert suggest(OUTCOME, Rules(canales={"canal": "Outcome Memories"})) == {}


def test_grupo_segun_lo_que_la_acompana():
    stems = [f"{n} - KR Nuevote" for n in ("uno", "dos", "tres")]
    assert suggest(stems)["Nuevote"]["grupo"] == "riders"


def test_ignoradas_no_vuelven_con_ninguna_escritura():
    assert suggest(OUTCOME, Rules(ignoradas=["OutcomeMemories"])) == {}


def test_limite_y_orden_por_archivos():
    stems = [f"{n} - palabra{chr(97 + i // 26)}{chr(97 + i % 26)}x" for i in range(60) for n in "abc"]
    stems += [f"{n} - Zeppelin" for n in "abcd"]
    found = suggestions.suggest(stems, Rules())
    assert len(found) == suggestions.MAX_SUGGESTIONS
    assert found[0]["nombre"] == "Zeppelin"


def test_reglas_json_viejo_se_lee_sin_ignoradas(tmp_path):
    (tmp_path / "reglas.json").write_text('{"version": 1, "origenes": []}', encoding="utf-8")
    assert naming.load_rules(tmp_path) == (Rules(), None)


def test_listado_marca_fabrica_y_tuyas(client):
    body = client.get("/api/rules").json()
    before = {group: len(rows) for group, rows in body["entries"].items()}
    assert all(row["fabrica"] and not row["propias"] for row in body["entries"]["origenes"])
    body = client.put("/api/rules", json={**body["rules"], "origenes": [
        {"nombre": "Sonic.exe", "alias": ["Sonic ejecutable"]},
        {"nombre": "Outcome Memories", "alias": []},
    ]}).json()
    rows = {row["nombre"]: row for row in body["entries"]["origenes"]}
    assert rows["Sonic.exe"] == {
        "nombre": "Sonic.exe", "alias": ["Sonic exe"], "fabrica": True, "propias": [0],
    }
    assert rows["Outcome Memories"] == {
        "nombre": "Outcome Memories", "alias": [], "fabrica": False, "propias": [1],
    }
    assert len(body["entries"]["origenes"]) == before["origenes"] + 1


def test_api_sugerir_ignorar_y_aceptar(client, local_dir):
    for stem in [*OUTCOME, *(f"{n} - zumbador" for n in "abc")]:
        (local_dir / f"{stem}.mp3").write_bytes(b"x")

    def names() -> list[str]:
        response = client.get("/api/rules/suggestions")
        assert response.status_code == 200, response.text
        return [s["nombre"] for s in response.json()["suggestions"]]

    assert names() == ["Outcome Memories", "zumbador"]
    body = client.post("/api/rules/suggestions/ignore", json={"nombre": "zumbador"}).json()
    assert body["rules"]["ignoradas"] == ["zumbador"]
    assert names() == ["Outcome Memories"]

    added = client.post("/api/rules/entries", json={
        "group": "origenes", "nombre": "Outcome Memories",
        "alias": ["OUTCOME.MEMORIES", "outcome-memories"],
    })
    assert added.status_code == 200, added.text
    assert added.json()["rules"]["ignoradas"] == ["zumbador"]
    assert names() == []
    files = client.post("/api/names/analyze", json={}).json()["files"]
    assert {f["origin"] for f in files if f["name"] in OUTCOME} == {"Outcome Memories"}

    bad = client.post("/api/rules/entries", json={"group": "origenes", "nombre": "a/b"})
    assert bad.status_code in (400, 422)


def test_api_no_pisa_un_reglas_json_con_errores(client):
    data_dir = client.get("/api/settings").json()["data_dir"]
    (naming.Path(data_dir) / "reglas.json").write_text("{", encoding="utf-8")
    assert client.post("/api/rules/suggestions/ignore", json={"nombre": "x"}).status_code == 409
    response = client.post("/api/rules/entries", json={"group": "origenes", "nombre": "x"})
    assert response.status_code == 409


def carpeta_real() -> list[str]:
    """Imita los nombres que en la carpeta del usuario daban ruido."""
    unique = (f"Qz{a}{b}{c}" for a, b, c in product("bcdfgklmnp", repeat=3))

    def times(count: int, template: str, **values: str) -> list[str]:
        return [template.format(t=next(unique), **values) for _ in range(count)]

    stems = times(6, "A-One - One-Way {t} (Touhou Eurobeat) - Touhou")
    stems += times(6, "(Outcome Memories OST) Cracked {t} [Song Ver.] - Sonic.exe")
    stems += times(4, "{t} - Steven Universe")
    stems += times(6, "Crush {t} [The Best Of Crush]")
    stems += times(3, "Emi Jones - {t}")
    stems += times(3, "{t} 【鷹嶺】")
    for name in SINGERS:
        stems += times(3, "{t} - {name}", name=name)
    stems += [t for a, b in zip(SINGERS, SINGERS[1:]) for t in times(1, "{t} - {a} & {b}", a=a, b=b)]
    for word in (
        "One Time All Love Man World What but Last Hero Metal Life Adventure Ride Form Blood "
        "Death More OUT Over Power Back Feel"
    ).split():
        stems += times(3, "{t} {word} {t} - KR Build", word=word)
    for tag in (
        "Mashup", "50th Anniversary", "Season 2 Insert Song", "Character Song", "covered", "Live",
        "Epic Ver", "Latino", "French", "Eurobeat",
    ):
        stems += times(3, "{t} {tag} ({tag}) - KR Build", tag=tag)
    stems += times(3, "Be The One ({t} Mix) - KR Build")
    stems += times(3, "Double-Action {t} Form - KR Den-O")
    stems += times(3, "{t} on The Stage - KR Gaim")
    return stems


def test_carpeta_real_salen_las_utiles_y_no_el_ruido():
    found = suggest(carpeta_real())
    group = next(s for s in found.values() if s["posible_origen"])
    assert set(group["alias"]) == set(SINGERS) and group["regla"] is None
    assert found.pop(group["nombre"]) == group
    assert set(found) == {
        "A-One", "Outcome Memories", "Steven Universe", "The Best Of Crush", "Emi Jones", "鷹嶺",
    }
    assert (found["鷹嶺"]["regla"], found["鷹嶺"]["grupo"]) == ("Lui", "hololive")


def test_personas_con_el_mismo_origen_van_a_esa_regla():
    stems = [f"{t} - {name} - Symphogear" for name in SINGERS[:2] for t in ("a1", "b2", "c3")]
    (one,) = suggestions.suggest(stems, Rules())
    assert (one["regla"], one["grupo"], one["posible_origen"]) == ("Symphogear", "origenes", True)
    assert set(one["alias"]) == set(SINGERS[:2])


def test_api_ignorar_un_posible_origen(client, local_dir):
    for name in SINGERS[:2]:
        (local_dir / f"uno - {name} & {SINGERS[2]}.mp3").write_bytes(b"x")
        for stem in ("dos", "tres"):
            (local_dir / f"{stem} - {name}.mp3").write_bytes(b"x")
    (local_dir / f"cuatro - {SINGERS[2]}.mp3").write_bytes(b"x")
    (one,) = client.get("/api/rules/suggestions").json()["suggestions"]
    assert one["posible_origen"] and one["archivos"] == 7
    body = client.post(
        "/api/rules/suggestions/ignore", json={"nombre": one["nombre"], "alias": one["alias"]}
    ).json()
    assert sorted(body["rules"]["ignoradas"]) == sorted(SINGERS[:3])
    assert client.get("/api/rules/suggestions").json()["suggestions"] == []


def test_una_palabra_suelta_solo_en_posicion_de_origen():
    assert suggest([f"{t} Zumbador {t}" for t in ("a1", "b2", "c3")]) == {}
    assert suggest([f"{t} - Tiempo" for t in ("a1", "b2", "c3")]) == {}
    assert list(suggest([f"{t} - Zumbador" for t in ("a1", "b2", "c3")])) == ["Zumbador"]
