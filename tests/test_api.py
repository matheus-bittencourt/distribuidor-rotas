import time

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
CSV = ("ENDEREÇO;NOME;COD_RASTREIO\nRua dos Andradas, 100;Ana;B1\nRua Inexistente do Teste, 5;Bia;B2\n").encode()


def _job():
    r = client.post("/api/upload", files={"file": ("l.csv", CSV, "text/csv")})
    jid = r.json()["job_id"]
    for _ in range(50):
        j = client.get(f"/api/jobs/{jid}").json()
        if j["state"] in ("revisao", "erro"):
            return jid, j
        time.sleep(0.1)
    raise AssertionError("ingestão não terminou")


def test_discard_and_restore_roundtrip():
    jid, j = _job()
    assert j["counts"] == {"ok": 1, "revisar": 1}
    sid = j["review"][0]["id"]
    assert client.patch(f"/api/jobs/{jid}/stops/{sid}", json={"discard": True}).json()["status"] == "descartado"
    assert client.get(f"/api/jobs/{jid}").json()["review"] == []
    back = client.patch(f"/api/jobs/{jid}/stops/{sid}", json={"restore": True}).json()
    assert back["status"] == "revisar"
    assert [s["id"] for s in client.get(f"/api/jobs/{jid}").json()["review"]] == [sid]


def test_balance_by_is_validated_and_km_reaches_result():
    jid, _ = _job()
    bad = client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "balance_by": "peso"})
    assert bad.status_code == 422
    ok = client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}, {"label": "B"}],
                                                     "balance_by": "km", "time_limit": 5})
    assert ok.status_code == 200
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    res = client.get(f"/api/jobs/{jid}/result").json()
    assert res["balance_by"] == "km" and all("km" in d for d in res["drivers"])
    assert "distancia_trecho_km" in client.get(f"/api/jobs/{jid}/export.csv").text


def test_same_address_deliveries_become_one_stop():
    csv = ("ENDEREÇO;NOME;COD_RASTREIO\n"
           "Rua dos Andradas, 100, Bloco A, apto 11;Ana;B1\n"
           "Rua dos Andradas, 100, Bloco B, apto 22;Bia;B2\n"
           "Rua dos Andradas, 100, apto 33;Cris;B3\n"
           "Avenida Ipiranga, 5000;Davi;B4\n").encode()
    jid = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid}").json()["state"] == "revisao":
            break
        time.sleep(0.1)
    client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "time_limit": 5})
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    res = client.get(f"/api/jobs/{jid}/result").json()
    assert (res["deliveries"], res["visits"]) == (4, 2)
    stops = res["drivers"][0]["stops"]
    assert sorted(s["n_deliveries"] for s in stops) == [1, 3]
    multi = next(s for s in stops if s["n_deliveries"] == 3)
    assert [x["code"] for x in multi["deliveries"]] and {x["name"] for x in multi["deliveries"]} == {"Ana", "Bia", "Cris"}
    assert len(res["drivers"][0]["links"][0]["url"].split("waypoints=")) <= 2  # sem ponto repetido nos links
    lines = [l for l in client.get(f"/api/jobs/{jid}/export.csv").text.splitlines() if l and not l.startswith("﻿entregador")]
    assert len(lines) == 4  # uma linha por entrega


def test_ui_files_are_revalidated_not_cached():
    for path in ("/", "/static/app.js", "/static/style.css"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def _solve_total(jid, **extra):
    body = {"depot": {"address": ""}, "drivers": [{"label": "A"}], "time_limit": 5, "service_seconds": 120, **extra}
    client.post(f"/api/jobs/{jid}/solve", json=body)
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    return client.get(f"/api/jobs/{jid}/result").json()


def test_tolerance_is_added_per_delivery():
    csv = ("ENDEREÇO;NOME;COD_RASTREIO\n"
           "Rua dos Andradas, 100, apto 1;Ana;T1\n"
           "Rua dos Andradas, 100, apto 2;Bia;T2\n"      # mesma parada: 2 entregas
           "Avenida Ipiranga, 5000;Davi;T3\n").encode()   # outra parada: 1 entrega
    jid = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid}").json()["state"] == "revisao":
            break
        time.sleep(0.1)
    base = _solve_total(jid, tolerance_seconds=0)
    ten = _solve_total(jid, tolerance_seconds=600)
    assert (base["tolerance_seconds"], ten["tolerance_seconds"]) == (0, 600)
    # 3 entregas x 10 min a mais na rota (a ordem das paradas não muda com 2 pontos)
    assert ten["drivers"][0]["total_min"] - base["drivers"][0]["total_min"] == 30
    # o padrão do servidor é 1 min por entrega
    assert client.get("/api/config").json()["delivery_tolerance_seconds"] == 60
    default = _solve_total(jid)
    assert default["tolerance_seconds"] == 60 and default["drivers"][0]["total_min"] - base["drivers"][0]["total_min"] == 3


def test_km_tolerance_is_accepted_and_reported():
    csv = ("ENDEREÇO;NOME;COD_RASTREIO\nRua dos Andradas, 100;Ana;K1\nAvenida Ipiranga, 5000;Davi;K2\n"
           "Rua Sarmento Leite, 200;Eva;K3\nAvenida Protásio Alves, 900;Zé;K4\n").encode()
    jid = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid}").json()["state"] == "revisao":
            break
        time.sleep(0.1)
    assert client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "km_tolerance": 2}).status_code == 422
    res = _solve_total(jid, km_tolerance=0.3)
    assert res["km_tolerance"] == 0.3
    # padrão do app: ±15%; null explícito pede para igualar os km
    assert client.get("/api/config").json()["km_tolerance"] == 0.15
    assert _solve_total(jid)["km_tolerance"] == 0.15
    assert _solve_total(jid, km_tolerance=None)["km_tolerance"] is None


# ------------------------------------------------------------------ endereço de outra cidade e localizador fora do ar

FORA = "fora de Porto Alegre (Canoas): entregas só na capital"


def _patch(jid, sid, status=200, **body):
    r = client.patch(f"/api/jobs/{jid}/stops/{sid}", json=body)
    assert r.status_code == status, r.text
    return r.json()


def _upload(csv):
    jid = client.post("/api/upload", files={"file": ("l.csv", csv.encode(), "text/csv")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("revisao", "erro"):
            return jid
        time.sleep(0.1)
    raise AssertionError("ingestão não terminou")


def test_outra_cidade_digitada_na_revisao_fica_na_revisao():
    jid, j = _job()
    sid = j["review"][0]["id"]
    s = _patch(jid, sid, address="Rua Exemplo, 10, Canoas/RS")
    assert (s["status"], s["reason"], s["lat"], s["address"]) == ("revisar", FORA, None, "Rua Exemplo, 10, Canoas/RS")
    client.post(f"/api/jobs/{jid}/regeocode")
    (s,) = client.get(f"/api/jobs/{jid}").json()["review"]
    assert (s["reason"], s["lat"]) == (FORA, None)
    assert _patch(jid, sid, address="Rua Exemplo, 10, Porto Alegre/RS")["status"] == "ok"     # cidade corrigida


def test_entrega_ja_localizada_sai_do_mapa_com_endereco_de_outra_cidade():
    jid, _ = _job()
    assert _patch(jid, 0, address="Rua Exemplo, 10 - Canoas")["lat"] is None
    assert _patch(jid, 0, address="Rua Exemplo, 10")["status"] == "ok"
    assert _patch(jid, 0, address="Rua Canoas, 5")["status"] == "ok"        # nome de rua, não cidade


def test_localizar_de_novo_mantem_na_revisao_a_de_outra_cidade():
    jid = _upload("ENDEREÇO;NOME;COD_RASTREIO\nRua dos Andradas, 100;Ana;B1\nRua A, 10, Canoas/RS;Bia;B2\n")
    antes = client.get(f"/api/jobs/{jid}").json()["review"]
    assert [s["reason"] for s in antes] == [FORA]
    client.post(f"/api/jobs/{jid}/regeocode")
    assert client.get(f"/api/jobs/{jid}").json()["review"] == antes
    s = _patch(jid, 1, coords="-30.0346, -51.2177")
    assert (s["status"], s["precision"]) == ("ok", "manual")                # coordenadas coladas continuam valendo


def _sem_localizador(monkeypatch):
    from app import geocode

    def falha():
        raise RuntimeError("mapa offline não instalado")
    monkeypatch.setattr(geocode, "make_geocoder", falha)


def test_sem_localizador_a_entrega_volta_a_ser_o_que_era(monkeypatch):
    jid, _ = _job()
    antes = client.get(f"/api/jobs/{jid}/stops").json()
    _sem_localizador(monkeypatch)
    for s in antes:                                     # uma localizada e uma na revisão
        erro = _patch(jid, s["id"], 503, name="Outro", address="Rua Exemplo, 10")["detail"]
        assert "localizador" in erro and "mapa offline não instalado" in erro
    assert client.get(f"/api/jobs/{jid}/stops").json() == antes


def test_localizar_de_novo_sem_localizador_explica_o_erro(monkeypatch):
    jid, _ = _job()
    antes = client.get(f"/api/jobs/{jid}/stops").json()
    _sem_localizador(monkeypatch)
    r = client.post(f"/api/jobs/{jid}/regeocode")
    assert r.status_code == 503 and "mapa offline não instalado" in r.json()["detail"]
    assert client.get(f"/api/jobs/{jid}/stops").json() == antes
