"""Listas largas: análisis por bloques de 500 y descargas repetidas (sin red, sin esperas)."""

from __future__ import annotations

import pytest
import yt_dlp
from fastapi.testclient import TestClient
from yt_dlp.extractor.common import InfoExtractor

from app import downloads, safety
from app.main import create_app
from app.safety import ApiError

LIST_URL = "https://www.youtube.com/playlist?list=PLlarga"
BASE_YDL = yt_dlp.YoutubeDL


class FakeListIE(InfoExtractor):
    """Extractor falso con el generador perezoso de yt-dlp: cuenta lo que recorre."""

    IE_NAME = "fakelist"
    _VALID_URL = r"fakelist:(?P<id>.+)"
    pulled: list[int] = []
    size = 0
    with_total = True
    private: set[int] = set()

    def _real_extract(self, url):
        cls = type(self)

        def generate():
            for i in range(1, cls.size + 1):
                cls.pulled.append(i)
                if i in cls.private:
                    yield {"_type": "url", "id": f"p{i}", "title": "[Private video]", "url": None}
                else:
                    yield {
                        "_type": "url", "id": f"v{i}", "title": f"Canción {i}", "ie_key": "Youtube",
                        "url": f"https://www.youtube.com/watch?v=v{i:09d}",
                    }

        info = {"_type": "playlist", "id": "pl", "title": "Larga", "entries": generate()}
        if cls.with_total:
            info["playlist_count"] = cls.size
        return info


class FakeListYDL(BASE_YDL):
    def __init__(self, options):
        super().__init__(options)
        self._ies = {"FakeList": FakeListIE}
        self._ies_instances = {"FakeList": FakeListIE(self)}

    def extract_info(self, url, download=False, **kwargs):
        return super().extract_info("fakelist:x", download, ie_key="FakeList")


@pytest.fixture
def lista(monkeypatch):
    monkeypatch.setattr(downloads.yt_dlp, "YoutubeDL", FakeListYDL)
    FakeListIE.pulled = []
    FakeListIE.with_total = True
    FakeListIE.private = set()

    def configure(size: int, total: bool = True, private=()):
        FakeListIE.size = size
        FakeListIE.with_total = total
        FakeListIE.private = set(private)
        FakeListIE.pulled = []
        return FakeListIE

    return configure


def read_all(**kwargs) -> list[dict]:
    blocks, start = [], None
    while True:
        block = downloads.analyze_url(LIST_URL, True, start=start, **kwargs)
        blocks.append(block)
        if not block["has_more"]:
            return blocks
        start = block["start"] + block["count"]


SIZES = [0, 1, 499, 500, 501, 1000, 1001, 5000]


@pytest.mark.parametrize("with_total", [True, False])
@pytest.mark.parametrize("size", SIZES)
def test_la_lista_se_lee_por_bloques_sin_perder_ni_repetir(lista, size, with_total):
    lista(size, total=with_total)
    blocks = read_all()
    indices = [entry["index"] for block in blocks for entry in block["entries"]]
    assert indices == list(range(1, size + 1))
    assert all(block["count"] <= 500 for block in blocks)
    assert len(blocks) == max(1, -(-size // 500))
    last = blocks[-1]
    assert last["has_more"] is False and last["limit_reached"] is False
    assert last["total"] == size  # con total o sin él, al acabar se sabe
    assert [block["start"] for block in blocks] == [1 + 500 * n for n in range(len(blocks))]


@pytest.mark.parametrize("size", [499, 500, 501])
def test_sin_start_es_el_primer_bloque_de_siempre(lista, size):
    lista(size)
    body = downloads.analyze_url(LIST_URL, True)
    assert body["count"] == min(size, 500) and body["start"] == 1
    assert body["truncated"] is (size > 500)
    assert body["has_more"] is (size > 500)
    assert body["entries"][0]["index"] == 1


def test_total_desconocido_a_mitad_no_inventa_total(lista):
    lista(1234, total=False)
    first = downloads.analyze_url(LIST_URL, True)
    assert first["total"] is None and first["has_more"] is True
    second = downloads.analyze_url(LIST_URL, True, start=501)
    assert second["total"] is None and second["has_more"] is True
    third = downloads.analyze_url(LIST_URL, True, start=1001)
    assert third["total"] == 1234 and third["count"] == 234 and third["has_more"] is False


def test_justo_500_o_1000_sin_total_no_ofrece_un_bloque_vacio(lista):
    lista(1000, total=False)
    second = downloads.analyze_url(LIST_URL, True, start=501)
    assert second["count"] == 500 and second["has_more"] is False and second["total"] == 1000


def test_el_bloque_n_vuelve_a_recorrer_los_anteriores_pero_no_mas_alla(lista):
    # Hallazgo sobre yt-dlp 2026.12.12: no salta a la mitad, recorre desde el principio.
    ie = lista(1234)
    downloads.analyze_url(LIST_URL, True)
    assert len(ie.pulled) == 501  # el bloque más uno para saber si quedan más
    ie.pulled.clear()
    downloads.analyze_url(LIST_URL, True, start=501)
    assert len(ie.pulled) == 1001
    ie.pulled.clear()
    downloads.analyze_url(LIST_URL, True, start=1001)
    assert len(ie.pulled) == 1234


def test_privados_conservan_su_indice_y_no_se_pueden_marcar(lista):
    lista(1000, private={3, 501, 1000})
    blocks = read_all()
    entries = [entry for block in blocks for entry in block["entries"]]
    assert [e["index"] for e in entries if not e["available"]] == [3, 501, 1000]
    assert len(entries) == 1000


def test_tope_de_5000_con_mensaje(lista):
    lista(5600)
    blocks = read_all()
    assert sum(block["count"] for block in blocks) == 5000
    last = blocks[-1]
    assert last["limit_reached"] is True and last["has_more"] is False
    assert last["max_items"] == 5000 and last["total"] == 5600 and last["truncated"] is True
    with pytest.raises(ApiError) as caught:
        downloads.analyze_url(LIST_URL, True, start=5001)
    assert caught.value.code == "playlist_limit"
    assert "5000" in caught.value.message


def test_lista_de_exactamente_5000_no_marca_tope(lista):
    lista(5000, total=False)
    last = read_all()[-1]
    assert last["limit_reached"] is False and last["total"] == 5000


def test_start_mas_alla_del_final_es_un_bloque_vacio(lista):
    lista(10)
    body = downloads.analyze_url(LIST_URL, True, start=600)
    assert body["count"] == 0 and body["entries"] == [] and body["has_more"] is False


@pytest.mark.parametrize("start", [0, -1, True, "2", 1.5])
def test_start_invalido(lista, start):
    lista(10)
    with pytest.raises(ApiError) as caught:
        downloads.analyze_url(LIST_URL, True, start=start)
    assert caught.value.code == "invalid_range"


def test_start_sin_lista_se_rechaza(lista):
    lista(10)
    with pytest.raises(ApiError):
        downloads.analyze_url(LIST_URL, False, start=2)


def test_las_opciones_del_bloque_son_las_de_siempre_mas_el_rango(lista, monkeypatch):
    seen = []

    class Spy(FakeListYDL):
        def __init__(self, options):
            seen.append(options)
            super().__init__(options)

    monkeypatch.setattr(downloads.yt_dlp, "YoutubeDL", Spy)
    lista(10)
    downloads.analyze_url(LIST_URL, True, start=501)
    options = seen[0]
    assert options["playlist_items"] == "501:1001"
    assert "playlistend" not in options
    assert options["extract_flat"] == "in_playlist" and options["proxy"] == ""
    assert options["skip_download"] is True and options["noplaylist"] is False


# -- API ----------------------------------------------------------------------

@pytest.fixture
def api(tmp_path):
    calls: list[tuple] = []

    def analyzer(url, playlist, find_existing, **kwargs):
        calls.append((playlist, kwargs))
        return {"kind": "playlist", "title": "L", "count": 0, "entries": [], "truncated": False}

    app = create_app(dist_dir=None, data_dir=tmp_path, analyzer=analyzer)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        yield client, calls


def test_api_sin_start_llama_como_siempre(api):
    client, calls = api
    assert client.post("/api/analyze", json={"url": LIST_URL, "playlist": True}).status_code == 200
    assert calls == [(True, {})]


def test_api_con_start_lo_pasa(api):
    client, calls = api
    assert client.post("/api/analyze", json={"url": LIST_URL, "playlist": True, "start": 501}).status_code == 200
    assert calls == [(True, {"start": 501})]


@pytest.mark.parametrize("start", [0, -5, "x", 1.5, [1]])
def test_api_start_invalido_es_422(api, start):
    client, calls = api
    response = client.post("/api/analyze", json={"url": LIST_URL, "playlist": True, "start": start})
    assert response.status_code == 422 and calls == []


def test_api_start_pasado_el_tope_dice_el_maximo(api):
    client, calls = api
    response = client.post("/api/analyze", json={"url": LIST_URL, "playlist": True, "start": 5001})
    error = response.json()["error"]
    assert response.status_code == 422 and error["code"] == "playlist_limit"
    assert str(safety.MAX_PLAYLIST_ITEMS) in error["message"] and calls == []


def test_api_start_sin_lista_es_422(api):
    client, calls = api
    response = client.post("/api/analyze", json={"url": LIST_URL, "start": 2})
    assert response.status_code == 422 and calls == []


# -- descargas repetidas ---------------------------------------------------------

def test_request_id_repetido_devuelve_el_mismo_trabajo(client):
    body = {"mode": "audio", "request_id": "lote-0001", "items": [{"url": "https://www.youtube.com/watch?v=a1"}]}
    first = client.post("/api/downloads", json=body)
    second = client.post("/api/downloads", json=body)
    assert first.status_code == 202 and second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    jobs = client.get("/api/jobs").json()
    assert [job["id"] for job in jobs].count(first.json()["job_id"]) == 1
    other = client.post("/api/downloads", json={**body, "request_id": "lote-0002"})
    assert other.json()["job_id"] != first.json()["job_id"]


def test_request_id_con_error_de_validacion_no_se_recuerda(client):
    bad = {"mode": "audio", "request_id": "lote-0003", "items": [{"url": "file:///etc/passwd"}]}
    assert client.post("/api/downloads", json=bad).status_code == 422
    good = {**bad, "items": [{"url": "https://www.youtube.com/watch?v=a1"}]}
    assert client.post("/api/downloads", json=good).status_code == 202


@pytest.mark.parametrize("request_id", ["corto", "con espacios en medio", "x" * 65, "a/b/c/d/e/f"])
def test_request_id_invalido(client, request_id):
    body = {"mode": "audio", "request_id": request_id, "items": [{"url": "https://www.youtube.com/watch?v=a1"}]}
    assert client.post("/api/downloads", json=body).status_code == 422


def test_sin_request_id_cada_peticion_es_un_trabajo(client):
    body = {"mode": "audio", "items": [{"url": "https://www.youtube.com/watch?v=a1"}]}
    assert client.post("/api/downloads", json=body).json()["job_id"] != client.post("/api/downloads", json=body).json()["job_id"]


# -- la misma clave solo vale para el mismo contenido ------------------------------

A1 = "https://www.youtube.com/watch?v=a1"
B2 = "https://www.youtube.com/watch?v=b2"


def _lote(**changes):
    body = {"mode": "audio", "request_id": "lote-0010", "items": [{"url": A1, "title": "A", "name": "uno"}, {"url": B2, "title": "B"}]}
    body.update(changes)
    return body


def _conflicto(client, first_body, second_body):
    first = client.post("/api/downloads", json=first_body)
    assert first.status_code == 202
    second = client.post("/api/downloads", json=second_body)
    assert second.status_code == 409
    error = second.json()["error"]
    assert error["code"] == "request_conflict"
    assert "clave" in error["message"] and "No se creó nada" in error["message"]
    assert [job["id"] for job in client.get("/api/jobs").json()].count(first.json()["job_id"]) == 1
    assert len(client.get("/api/jobs").json()) == 1  # la segunda no creó trabajo


def test_misma_clave_con_otro_modo_es_conflicto(client):
    _conflicto(client, _lote(), _lote(mode="video"))


def test_misma_clave_con_otro_nombre_es_conflicto(client):
    _conflicto(client, _lote(), _lote(items=[{"url": A1, "title": "A", "name": "otro"}, {"url": B2, "title": "B"}]))


def test_misma_clave_con_otro_orden_es_conflicto(client):
    _conflicto(client, _lote(), _lote(items=[{"url": B2, "title": "B"}, {"url": A1, "title": "A", "name": "uno"}]))


def test_misma_clave_con_el_mismo_contenido_es_el_mismo_trabajo(client):
    first = client.post("/api/downloads", json=_lote())
    second = client.post("/api/downloads", json=_lote())
    assert first.status_code == 202 and second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    assert len(client.get("/api/jobs").json()) == 1


def test_misma_clave_con_trabajo_borrado_crea_uno_nuevo(client):
    first = client.post("/api/downloads", json=_lote())
    job_id = first.json()["job_id"]
    ctx = client.app.state.ctx
    with ctx.db._lock:
        ctx.db.conn.execute("DELETE FROM job_items WHERE job_id = ?", (job_id,))
        ctx.db.conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        ctx.db.conn.commit()
    assert ctx.db.get_job(job_id) is None
    again = client.post("/api/downloads", json=_lote())
    assert again.status_code == 202
    assert again.json()["job_id"] != job_id
