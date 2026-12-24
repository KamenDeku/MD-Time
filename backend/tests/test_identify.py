"""Identificar en YouTube (con un buscador falso, sin red) y quitar repetidos."""

from __future__ import annotations

import time

import pytest

from app import downloads, identify, naming

from test_renamer import analyze, make


def hit(title, channel="Canal", url="https://www.youtube.com/watch?v=abc"):
    return {"title": title, "channel": channel, "url": url}


# Casos reales de referencia (resultados inventados con la forma habitual de YouTube).
CASES = {
    "Witchblade OP 1": (
        [hit("Witchblade Opening - XTC"), hit("Witchblade OP 1 Creditless"), hit("Otra cosa")],
        "Witchblade",
    ),
    "Rumble Garanndoll OP": (
        [hit("TV Anime Rumble Garanndoll Opening - Rumble Garanndoll"),
         hit("Song (From \"Rumble Garanndoll\")"),
         hit("Rumble Garanndoll OP Full")],
        "Rumble Garanndoll",
    ),
    "Traitor's Requiem": (
        [hit("JoJo's Bizarre Adventure: Golden Wind OP 2 - Traitor's Requiem"),
         hit("Traitor's Requiem - JoJo Part 5 Opening"),
         hit("Traitors Requiem (Full)", "Daisuke Hasegawa - Topic")],
        "JoJo",
    ),
    "Kamen Rider Dragon Knight": (
        [hit("Kamen Rider Dragon Knight Opening"), hit("Kamen Rider Dragon Knight Theme Song")],
        "KR Dragon Knight",
    ),
    "Junko's Theme": (
        [hit("Touhou 15 - Junko's Theme - Pure Furies"), hit("Junko's Theme | Touhou 15 LoLK OST")],
        "Touhou",
    ),
}


@pytest.mark.parametrize("stem", CASES)
def test_casos_de_referencia(stem):
    results, expected = CASES[stem]
    guess = identify.deduce(naming.Engine(), identify.clean_query(stem), results)
    assert guess is not None and guess.origin == expected
    assert guess.url.startswith("https://www.youtube.com/")


@pytest.mark.parametrize("query,results", [
    # Un solo resultado sin "(From X)".
    ("Luz de luna", [hit("Saga Nueva Opening - Luz de luna")]),
    # Resultados que no se parecen al archivo.
    ("Luz de luna", [hit("Saga Nueva Opening"), hit("Saga Nueva OP 2")]),
    # Palabras genéricas.
    ("Luz de luna", [hit("Anime Opening - Luz de luna"), hit("Full Opening - Luz de luna")]),
    # El título de la canción no es su origen.
    ("Luz de luna", [hit("Luz de luna Theme"), hit("Luz de luna OST")]),
    # Empate.
    ("Luz de luna", [hit("Alfa Opening - Luz de luna"), hit("Alfa OP - Luz de luna"),
                     hit("Beta Opening - Luz de luna"), hit("Beta OP - Luz de luna")]),
    # El canal es el artista.
    ("Luz de luna", [hit("Los Gatos - Theme - Luz de luna", "Los Gatos"),
                     hit("Los Gatos Theme: Luz de luna", "Los Gatos")]),
    ("Luz de luna", []),
])
def test_mejor_sin_sugerencia(query, results):
    assert identify.deduce(naming.Engine(), query, results) is None


def test_from_es_senal_fuerte_y_japones():
    engine = naming.Engine()
    one = [hit("Luz de luna (From \"Saga Nueva\")")]
    assert identify.deduce(engine, "Luz de luna", one).origin == "Saga Nueva"
    japanese = [hit("TVアニメ「星の歌」OP 夜明け"), hit("星の歌 主題歌 夜明け")]
    assert identify.deduce(engine, "夜明け", japanese).origin == "星の歌"


def test_solo_enlaces_publicos():
    for url in ("javascript:alert(1)", "http://127.0.0.1/x", "file:///etc/passwd", None):
        results = [hit("Luz (From \"Saga Nueva\")", url=url)]
        assert identify.deduce(naming.Engine(), "Luz", results).url is None


@pytest.mark.parametrize("stem,query", [
    ("01 - Luz_de_luna.mp3 (2)", "Luz de luna"),
    ("Luz de luna [dQw4w9WgXcQ]", "Luz de luna"),
    ("Luz https://example.com/a?b=c", "Luz"),
    ("01", ""),
    ("audio", ""),
])
def test_consulta_limpia(stem, query):
    assert identify.clean_query(stem) == query


# -- repetidos ----------------------------------------------------------------

@pytest.mark.parametrize("title,origin,expected", [
    ("Canción 【hololive】", "Gura Hololive", "Canción"),
    ("【ホロライブ】 Canción", "Hololive", "Canción"),
    ("Green Hill - Sonic", "Sonic", "Green Hill"),
    ("Green Hill [Sonic] (Sonic)", "Sonic", "Green Hill"),
    ("Sonic - Green Hill", "Sonic", "Green Hill"),
    ("Luz - Alfa - Alfa", "Beta", "Luz - Alfa - Alfa"),  # no es el origen
    ("Got Boost (Kamen Rider Gavv)", "KR Gavv", "Got Boost"),
    ("Song - KR", "KR Faiz", "Song"),
    ("『Lost Woods 【Zelda】』", "Zelda", "『Lost Woods』"),
    # Alias más largos que el origen y corchetes unidos a otra cosa.
    ("Last Stardust (Fate Stay Night) - French Cover【Lyrae】", "Fate",
     "Last Stardust (Fate Stay Night) - French Cover【Lyrae】"),
    ("Again - Fullmetal Alchemist", "FMA", "Again - Fullmetal Alchemist"),
    ("【仮面ライダー555】&【ZETKI】コラボ", "KR Faiz", "【仮面ライダー555】&【ZETKI】コラボ"),
    # Parte de un nombre: no se toca.
    ("Fate Stay Night Ending 1", "Fate", "Fate Stay Night Ending 1"),
    ("Sonic Adventure 2 City Escape", "Sonic", "Sonic Adventure 2 City Escape"),
    ("Canción (Sonic Version)", "Sonic", "Canción (Sonic Version)"),
    ("Canción 「Sonic」", "Sonic", "Canción 「Sonic」"),
    # Nunca queda vacío ni solo "OP".
    ("Sonic", "Sonic", "Sonic"),
    ("【Sonic】", "Sonic", "【Sonic】"),
    ("Sonic - OP", "Sonic", "Sonic - OP"),
])
def test_repetidos(title, origin, expected):
    assert naming.Engine().dedupe(title, origin) == expected


@pytest.mark.parametrize("name", [
    "Sonic Adventure 2 - Sonic",
    "Sonic Adventure 2 City Escape - Sonic",
    "Fate Stay Night Ending 1 - Fate",
    "Last Stardust (Fate Stay Night) - French Cover【Lyrae】 - Fate",
])
def test_nombres_que_quedan_intactos(name):
    proposal = naming.Engine().propose(naming.Signals(title=name))
    assert (proposal.name, proposal.changes) == (name, False)


@pytest.mark.parametrize("name,expected", [
    ("【仮面ライダー555】&【ZETKI】20周年コラボ - KR", "【仮面ライダー555】&【ZETKI】20周年コラボ - KR Faiz"),
    ("Faiz no uta - Kamen Rider", "Faiz no uta - KR Faiz"),
    ("Faiz no uta - KR - KR Faiz", "Faiz no uta - KR Faiz"),
])
def test_kr_generico_no_se_duplica(name, expected):
    # Aunque "- KR" se repita en la carpeta, no se aprende como origen.
    engine = naming.Engine(learned=["a - KR", "b - KR"])
    assert engine.propose(naming.Signals(title=name)).name == expected


def test_repetidos_en_la_propuesta_y_opcion_para_desactivar():
    signals = naming.Signals(title="Ruta - Sonic - Sonic")
    proposal = naming.Engine().propose(signals)
    assert (proposal.name, proposal.status) == ("Ruta - Sonic", naming.PROBABLE)
    off = naming.Engine(naming.Rules(quitar_repetidos=False)).propose(signals)
    assert off.name == "Ruta - Sonic - Sonic"


def test_sugerir_sustituye_el_origen_anterior():
    engine = naming.Engine()
    assert engine.suggest("Rola - KR Ex-aid (2)", "Saga Nueva") == "Rola - Saga Nueva (2)"
    assert engine.suggest("Rola - Alguien", "Saga Nueva") == "Rola - Alguien - Saga Nueva"


# -- búsquedas en segundo plano -----------------------------------------------

class Fake:
    def __init__(self):
        self.queries = []
        self.error = None
        self.delay = 0.0

    def __call__(self, query):
        self.queries.append(query)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return [hit(f"{query} (From \"Saga Nueva\")")]


@pytest.fixture
def fake(client):
    fake = Fake()
    ctx = client.app.state.ctx
    ctx.searcher = fake
    ctx.identifier.pause = 0.01
    return fake


def start(client, ids):
    response = client.post("/api/names/identify", json={"ids": ids})
    assert response.status_code == 202, response.text
    return response.json()


def finish(client) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = client.get("/api/names/identify").json()
        if state["status"] != "running":
            return state
        time.sleep(0.01)
    raise AssertionError("no terminó")


def test_identifica_sugiere_y_guarda(client, local_dir, fake):
    make(local_dir, "sub/Luz de luna.mp3")
    [entry] = analyze(client).values()
    assert entry["status"] == "revisar" and not entry["searched"]
    start(client, [entry["id"]])
    state = finish(client)
    assert (state["status"], state["done"], state["found"], state["progress"]) == ("done", 1, 1, 1.0)
    assert fake.queries == ["Luz de luna"]  # nunca la carpeta
    [entry] = analyze(client).values()
    assert entry["proposed"] == "Luz de luna - Saga Nueva"
    assert (entry["status"], entry["searched"]) == ("probable", True)
    assert entry["link"] == "https://www.youtube.com/watch?v=abc"
    start(client, [entry["id"]])
    finish(client)
    assert len(fake.queries) == 1  # de la caché


def test_marcados_que_no_son_por_revisar(client, local_dir, fake):
    make(local_dir, "Rola - KR Ex-aid.mp3")
    [entry] = analyze(client).values()
    assert entry["status"] == "segura"
    start(client, [entry["id"]])
    finish(client)
    [entry] = analyze(client).values()
    assert (entry["origin"], entry["status"]) == ("Saga Nueva", "probable")


def test_cancelar(client, local_dir, fake):
    make(local_dir, *(f"Luz {word}.mp3" for word in ("roja", "azul", "verde")))
    ids = [f["id"] for f in analyze(client).values()]
    client.app.state.ctx.identifier.pause = 30  # la cancelación corta la pausa
    start(client, ids)
    assert client.post("/api/names/identify", json={"ids": ids}).status_code == 409
    while not fake.queries:
        time.sleep(0.01)
    client.post("/api/names/identify/cancel", json={})
    assert finish(client)["status"] == "cancelled"
    assert len(fake.queries) == 1


@pytest.mark.parametrize("error,status,calls", [
    (identify.RateLimited(), "limited", 1),
    (OSError("sin red"), "failed", identify.MAX_FAILURES),
])
def test_parar_por_limite_o_fallos(client, local_dir, fake, error, status, calls):
    make(local_dir, *(f"Luz {word}.mp3" for word in ("roja", "azul", "verde", "gris")))
    fake.error = error
    start(client, [f["id"] for f in analyze(client).values()])
    state = finish(client)
    assert (state["status"], len(fake.queries)) == (status, calls)
    assert state["message"]
    assert not any(f["searched"] for f in analyze(client).values())  # los fallos no se guardan


def test_limites_de_la_peticion(client, local_dir, fake):
    assert client.post("/api/names/identify", json={"ids": []}).status_code == 422
    assert client.post("/api/names/identify", json={"ids": ["a"] * 501}).status_code == 422
    assert client.post("/api/names/identify", json={"ids": ["desconocido"]}).status_code == 409
    assert fake.queries == []


def test_recordar_origen(client, local_dir):
    response = client.post("/api/rules/origins", json={"origin": "Saga Nueva"})
    assert response.status_code == 200, response.text
    client.post("/api/rules/origins", json={"origin": "saga nueva"})
    assert len(response.json()["rules"]["origenes"]) == 1
    make(local_dir, "Saga Nueva Opening.mp3")
    [entry] = analyze(client).values()
    assert entry["proposed"] == "Saga Nueva Opening - Saga Nueva"
    assert client.post("/api/rules/origins", json={"origin": "a/b"}).status_code == 422


@pytest.mark.parametrize("message", ["HTTP Error 429: Too Many Requests", "Sign in to confirm you're not a bot"])
def test_youtube_limita(monkeypatch, message):
    class Broken:
        def extract_info(self, *args, **kwargs):
            raise downloads.DownloadError(message)

    from contextlib import contextmanager

    @contextmanager
    def fake_ydl(options):
        assert options["skip_download"] and options["extract_flat"]
        yield Broken()

    monkeypatch.setattr(downloads, "_youtube_dl", fake_ydl)
    with pytest.raises(identify.RateLimited):
        downloads.search_youtube("algo")
