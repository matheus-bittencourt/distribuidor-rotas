"""Zonas de risco: entregas que ficam fora dos roteiros. O app não traz nenhuma zona pronta; aqui as ruas
são sorteadas de uma lista qualquer de nomes, só para exercitar a regra."""
import io
import random
import time
from datetime import date, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import jobs, riskzones
from app.main import app
from app.models import Stop
from app.router import LocalRouter
from test_offline import _graph

client = TestClient(app)
RNG = random.Random(20261217)
STREETS = RNG.sample(["Rua das Acácias", "Avenida dos Ipês", "Rua do Mirante", "Travessa da Figueira",
                      "Rua Coronel Prates", "Avenida Brasil Novo", "Rua Doze de Outubro", "Rua Lagoa Azul"], 4)
BAIRRO = RNG.choice(["Vila Nova", "Partenon", "Cristal", "Sarandi"])


def _stop(i, query, lat=None, lon=None, status="ok"):
    return Stop(id=i, name=f"P{i}", address=query, query=query, status=status, lat=lat, lon=lon)


def _square(lat, lon, half_m):
    dlat = half_m / 111_320
    dlon = half_m / (111_320 * np.cos(np.radians(lat)))
    return [(lat - dlat, lon - dlon), (lat - dlat, lon + dlon), (lat + dlat, lon + dlon), (lat + dlat, lon - dlon)]


def _area(lat, lon, half_m, **kw):
    return riskzones.RiskZone(name=kw.pop("name", "Área"), kind="area", poly=_square(lat, lon, half_m), **kw)


def _rua(street, **kw):
    return riskzones.RiskZone(kind="rua", street=street, **kw)


# ------------------------------------------------------------------ nada pronto

def test_app_nao_traz_zona_de_risco_pronta():
    assert riskzones.load().zones == []
    assert client.get("/api/zonas-risco").json() == {"zones": [], "border_m": 75.0}


# ------------------------------------------------------------------ áreas desenhadas

def test_dentro_da_area_sai_do_dia_e_perto_da_linha_vai_para_revisar():
    lat, lon = -30.06, -51.20
    z = [_area(lat, lon, 300, name="Morro")]
    assert riskzones.check(_stop(1, "x", lat, lon), z)[0] == "risco"
    # 30 m para dentro da linha: a posição pode estar errada, quem decide é o operador
    near_in = lat + (300 - 30) / 111_320
    assert riskzones.check(_stop(2, "x", near_in, lon), z)[0] == "revisar"
    # 50 m para fora também
    near_out = lat + (300 + 50) / 111_320
    assert riskzones.check(_stop(3, "x", near_out, lon), z)[0] == "revisar"
    far = lat + (300 + 200) / 111_320
    assert riskzones.check(_stop(4, "x", far, lon), z) is None
    assert riskzones.check(_stop(5, "x"), z) is None       # sem posição, a área não decide


def test_dentro_de_uma_zona_vence_a_divisa_de_outra():
    lat, lon = -30.06, -51.20
    big = _area(lat, lon, 400, name="Grande")
    other = _area(lat + 450 / 111_320, lon, 60, name="Vizinha")   # a entrega fica a ~50 m dela
    kind, name, _ = riskzones.check(_stop(1, "x", lat + 400 / 111_320 - 300 / 111_320, lon), [other, big])
    assert (kind, name) == ("risco", "Grande")


# ------------------------------------------------------------------ ruas

def test_rua_inteira_e_trechos():
    a, b = STREETS[0], STREETS[1]
    whole = [_rua(a, name="A")]
    assert riskzones.check(_stop(1, f"{a}, 10"), whole)[0] == "risco"
    assert riskzones.check(_stop(2, f"{a}"), whole)[0] == "risco"           # sem número, a rua inteira vale
    assert riskzones.check(_stop(3, f"{b}, 10"), whole) is None

    part = [_rua(b, num_from=100, num_to=300, side="par")]
    assert riskzones.check(_stop(4, f"{b}, 200"), part)[0] == "risco"
    assert riskzones.check(_stop(5, f"{b}, 201"), part) is None              # lado ímpar fica
    assert riskzones.check(_stop(6, f"{b}, 400"), part) is None              # fora da faixa
    assert riskzones.check(_stop(7, f"{b}"), part)[0] == "revisar"           # sem número: decide o operador


def test_rua_com_bairro_so_vale_naquele_bairro():
    s = STREETS[2]
    z = [_rua(s, bairro=BAIRRO)]
    assert riskzones.check(_stop(1, f"{s}, 50, {BAIRRO}, Porto Alegre"), z)[0] == "risco"
    assert riskzones.check(_stop(2, f"{s}, 50, Centro, Porto Alegre"), z) is None


def test_validacao_da_zona():
    with pytest.raises(ValueError):
        riskzones.RiskZone(kind="area", poly=[(-30, -51), (-30, -51.1)])
    with pytest.raises(ValueError):
        riskzones.RiskZone(kind="rua", street="")
    with pytest.raises(ValueError):
        _rua(STREETS[0], num_from=300, num_to=100)


def test_zona_vencida_ou_desligada_nao_vale():
    hoje = date(2026, 12, 17)
    data = riskzones.RiskZones(zones=[_rua(STREETS[0], until=hoje - timedelta(days=1)),
                                      _rua(STREETS[1], until=hoje),
                                      _rua(STREETS[2], active=False),
                                      _rua(STREETS[3])])
    assert [z.street for z in riskzones.in_force(data, hoje)] == [STREETS[1], STREETS[3]]


# ------------------------------------------------------------------ decisões da revisão

def test_incluir_vale_so_para_a_entrega_e_sobrevive_a_nova_conferencia():
    s1, s2 = _stop(1, f"{STREETS[0]}, 10"), _stop(2, f"{STREETS[0]}, 12")
    zones = [_rua(STREETS[0])]
    assert riskzones.apply([s1, s2], zones) == {"risco": 2, "revisar": 0}
    riskzones.pick(s1, riskzones.PICK_IN)
    riskzones.apply([s1, s2], zones)
    assert (s1.status, s2.status) == ("ok", "risco")
    # zona apagada: quem a regra tinha tirado volta; a decisão do operador continua
    riskzones.apply([s1, s2], [])
    assert (s1.status, s2.status, s2.risk) == ("ok", "ok", "")
    riskzones.forget(s1)
    riskzones.apply([s1], zones)
    assert s1.status == "risco"


def test_nao_mexe_em_descartadas_nem_em_revisao_de_endereco():
    s = _stop(1, f"{STREETS[0]}, 10", status="descartado")
    r = _stop(2, f"{STREETS[0]}, 12", status="revisar")
    r.reason = "endereço não encontrado"
    riskzones.apply([s, r], [_rua(STREETS[0])])
    assert (s.status, r.status, r.reason) == ("descartado", "revisar", "endereço não encontrado")


# ------------------------------------------------------------------ pela API

def _csv(*rows):
    return ("ENDEREÇO;NOME;COD_RASTREIO\n" + "".join(f"{r}\n" for r in rows)).encode()


def _ingest(csv):
    jid = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(100):
        j = client.get(f"/api/jobs/{jid}").json()
        if j["state"] in ("revisao", "erro"):
            return jid, j
        time.sleep(0.1)
    raise AssertionError(j)


def test_api_salva_aplica_e_deixa_incluir_so_hoje():
    risky, ok = f"{STREETS[0]}, 10", f"{STREETS[1]}, 20"
    zone = {"name": "Teste", "kind": "rua", "street": STREETS[0]}
    assert client.put("/api/zonas-risco", json={"zones": [zone]}).status_code == 200
    saved = client.get("/api/zonas-risco").json()["zones"]
    assert len(saved) == 1 and saved[0]["street"] == STREETS[0] and saved[0]["expired"] is False
    assert riskzones.PATH.exists()

    jid, j = _ingest(_csv(f"{risky};Ana;R1", f"{ok};Bia;R2"))
    assert [s["name"] for s in j["risk"]] == ["Ana"] and j["counts"]["risco"] == 1
    assert j["review"] == [] and j["counts"].get("ok") == 1

    sid = j["risk"][0]["id"]
    assert client.patch(f"/api/jobs/{jid}/stops/{sid}", json={"risk": "incluir"}).json()["status"] == "ok"
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["risk"] == [] and [s["name"] for s in j["risk_included"]] == ["Ana"]
    # mudar as zonas reconfere a lista, mas a inclusão de hoje fica
    assert client.post(f"/api/jobs/{jid}/risco").status_code == 200
    assert client.get(f"/api/jobs/{jid}").json()["risk_included"][0]["name"] == "Ana"
    assert client.patch(f"/api/jobs/{jid}/stops/{sid}", json={"risk": "excluir"}).json()["status"] == "risco"

    # uma lista nova não lembra a decisão de ontem
    _, j2 = _ingest(_csv(f"{risky};Ana;R1"))
    assert [s["name"] for s in j2["risk"]] == ["Ana"]


def test_api_rejeita_zona_invalida():
    r = client.put("/api/zonas-risco", json={"zones": [{"kind": "area", "poly": [[-30, -51]]}]})
    assert r.status_code == 422 and not riskzones.PATH.exists()


def test_area_desenhada_depois_de_abrir_a_lista_com_divisa_na_revisao():
    jid, j = _ingest(_csv(f"{STREETS[2]}, 30;Ana;R1", f"{STREETS[3]}, 40;Bia;R2"))
    ana, bia = jobs.get(jid).stops
    assert j["risk"] == [] and j["review"] == []
    poly_in = _square(ana.lat, ana.lon, 200)
    poly_b = _square(bia.lat - (200 - 20) / 111_320, bia.lon, 200)   # Bia fica 20 m para dentro da linha
    client.put("/api/zonas-risco", json={"zones": [{"name": "Morro", "kind": "area", "poly": poly_in},
                                                   {"name": "Beira", "kind": "area", "poly": poly_b}]})
    assert client.post(f"/api/jobs/{jid}/risco").status_code == 200    # a tela pede a nova conferência
    j = client.get(f"/api/jobs/{jid}").json()
    assert [s["name"] for s in j["risk"]] == ["Ana"]
    assert [(s["name"], s["risk"]) for s in j["review"]] == [("Bia", "Beira")]
    assert client.patch(f"/api/jobs/{jid}/stops/{bia.id}", json={"risk": "excluir"}).json()["status"] == "risco"
    assert client.get(f"/api/jobs/{jid}").json()["counts"]["risco"] == 2


def test_incluir_sem_posicao_nao_entra():
    client.put("/api/zonas-risco", json={"zones": [{"kind": "rua", "street": STREETS[0]}]})
    jid, j = _ingest(_csv(f"{STREETS[0]}, 10;Ana;R1"))
    s = jobs.get(jid).stops[0]
    s.lat = s.lon = None
    assert client.patch(f"/api/jobs/{jid}/stops/{s.id}", json={"risk": "incluir"}).status_code == 400


def test_calculo_deixa_zona_de_risco_fora_e_conta_no_resultado():
    client.put("/api/zonas-risco", json={"zones": [{"kind": "rua", "street": STREETS[0]}]})
    jid, _ = _ingest(_csv(f"{STREETS[0]}, 10;Ana;R1", f"{STREETS[1]}, 20;Bia;R2", f"{STREETS[2]}, 30;Cris;R3"))
    client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "time_limit": 5})
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    res = client.get(f"/api/jobs/{jid}/result").json()
    assert res["deliveries"] == 2
    names = {d["name"] for st in res["drivers"][0]["stops"] for d in st["deliveries"]}
    assert names == {"Bia", "Cris"}
    assert res["risk"]["out"] == 1 and res["risk"]["areas"] == 0 and res["risk"]["avoided"] is False


# ------------------------------------------------------------------ PDF das de fora

def test_pdf_de_fora_tem_grupo_proprio_para_zona_de_risco(monkeypatch):
    import test_fora

    jid = test_fora._job(monkeypatch)
    stops = jobs.get(jid).stops
    client.patch(f"/api/jobs/{jid}/stops/{stops[0].id}", json={"discard": True})
    riskzones.pick(stops[1], riskzones.PICK_OUT)
    assert client.get(f"/api/jobs/{jid}").json()["left_out"] == {"descartado": 1, "risco": 1, "revisar": 0, "nao_lidas": 0, "sem_pdf": 0}
    pages = PdfReader(io.BytesIO(client.get(f"/api/jobs/{jid}/paginas.pdf?fora=1").content)).pages
    texts = [p.extract_text() for p in pages]
    assert any("DESCARTADAS (1)" in t for t in texts) and any("ZONA DE RISCO (1)" in t for t in texts)


# ------------------------------------------------------------------ desvio no cálculo por ruas

def test_cálculo_por_ruas_desvia_da_area_e_tira_a_penalidade(tmp_path):
    _graph(tmp_path)
    r = LocalRouter(tmp_path)
    pts = np.array([[-30.03, -51.23], [-30.03, -51.2092]])
    around_b = [np.array(_square(-30.03, -51.2196, 100))]
    T, D, ok = r.matrix(pts, avoid=around_b)
    assert ok.all()
    # A->C: o caminho rápido passa por B, dentro da área; o atalho (mais lento) não
    assert T[0, 1] == pytest.approx(400, abs=1) and D[0, 1] == pytest.approx(1500, abs=1)
    # C->A só existe por B: continua possível, com o tempo e o km de verdade (sem a penalidade)
    assert T[1, 0] == pytest.approx(200, abs=1) and D[1, 0] == pytest.approx(2000, abs=1)
    # sem área, nada muda
    T0, D0, _ = r.matrix(pts)
    assert T0[0, 1] == pytest.approx(200, abs=1)
    assert r.paths([[(-30.03, -51.23), (-30.03, -51.2092)]], avoid=around_b)[0]
