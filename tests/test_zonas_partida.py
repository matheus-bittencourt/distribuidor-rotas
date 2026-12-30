"""Zonas sem entregador, ponto de partida por zona e rota a pé que acaba na última entrega."""
import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import main, zonestore
from test_pedestrian import INSIDE, OUTSIDE, _job_with
from test_zone_groups import LESTE, NORTE, _codes, _solve

client = TestClient(main.app)
PONTO = {"lat": -30.0300, "lon": -51.1900}
ZONA_ANTIGA = {"name": "X", "poly": [[-30, -51], [-30, -50.9], [-30.1, -50.9]]}     # sem o campo "active"


def _xy(p):
    return (p["lat"], p["lon"])


def test_rota_a_pe_acaba_na_ultima_entrega():
    res = _solve(_job_with(INSIDE + OUTSIDE), [{"name": "Leste a pé", "polygon": LESTE, "profile": "pe", "drivers": [1],
                                                 "start": PONTO}])
    for d in [d for d in res["drivers"] if d["mode"] == "pe"]:
        last = d["stops"][-1]
        assert _xy(d["end"]) == (last["lat"], last["lon"]) and d["last_leg_min"] == 0
        dest = parse_qs(urlparse(d["links"][-1]["url"]).query)["destination"][0]
        assert dest == f"{last['lat']:.6f},{last['lon']:.6f}"
        assert d["links"][-1]["last"] == d["count"] and not any(x["ends_at_depot"] for x in d["links"])


def test_zona_sem_entregador_vira_uma_rota():
    res = _solve(_job_with(OUTSIDE), [{"name": "Leste", "polygon": LESTE}])
    r = res["drivers"][3]
    assert (r["label"], r["group"], r["unassigned"], r["index"]) == ("Leste", "Leste", True, 3)
    assert _codes(r) == {"B0", "B1"} and _xy(r["end"]) == _xy(res["depot"]) and _xy(r["start"]) == _xy(res["depot"])
    assert res["zones"][0]["unassigned"] and res["zones"][0]["deliveries"] == 2
    assert [d["index"] for d in res["drivers"]] == list(range(len(res["drivers"])))


def test_exigir_entregador_continua_como_antes():
    jid = _job_with(OUTSIDE)
    assert _solve(jid, [{"name": "Leste", "polygon": LESTE}], require_drivers=True).status_code == 400


def test_sem_nenhum_entregador_sobra_vai_para_fora_das_zonas():
    res = _solve(_job_with(OUTSIDE), [{"name": "Leste", "polygon": LESTE}], drivers=[])
    assert [d["label"] for d in res["drivers"]] == ["Leste", "Fora das zonas"]
    assert _codes(res["drivers"][1]) == {"B2", "B3"} and res["drivers"][1]["unassigned"]


def test_sem_entregadores_e_sem_zonas():
    res = _solve(_job_with(OUTSIDE), [], drivers=[])
    assert [d["label"] for d in res["drivers"]] == ["Fora das zonas"] and res["drivers"][0]["deliveries"] == 4


def test_zona_vazia_sem_entregador_so_avisa():
    vazia = [[-30.20, -51.12], [-30.20, -51.11], [-30.19, -51.11], [-30.19, -51.12]]
    res = _solve(_job_with(OUTSIDE), [{"name": "Vazia", "polygon": vazia}])
    assert len(res["drivers"]) == 3 and any("Vazia" in w for w in res["zone_warnings"])
    assert res["zones"][0]["drivers"] == []


def test_zona_a_pe_sem_entregador_e_caminhante_por_ultimo():
    res = _solve(_job_with(INSIDE + OUTSIDE), [{"name": "Norte a pé", "polygon": NORTE, "profile": "pe", "start": PONTO}])
    zona, centro = res["drivers"][3], res["drivers"][4]
    assert zona["mode"] == "pe" and zona["unassigned"] and _xy(zona["start"]) == (-30.03, -51.19)
    assert centro["label"] == "A pé (Centro)" and centro["index"] == 4 and not centro["unassigned"]


def test_mover_parada_para_rota_sem_entregador():
    jid = _job_with(OUTSIDE)
    res = _solve(jid, [{"name": "Leste", "polygon": LESTE}])
    src = next(d for d in res["drivers"][:3] if d["stops"])
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": src["stops"][0]["id"], "to": 3, "preview": False})
    assert r.status_code == 200, r.text
    after = client.get(f"/api/jobs/{jid}/result").json()
    assert after["drivers"][3]["deliveries"] == 3 and after["drivers"][3]["unassigned"]
    assert after["zones"][0]["deliveries"] == 2      # só as da zona
    assert (after["drivers"][3]["zone_deliveries"], after["drivers"][3]["rest_deliveries"]) == (2, 1)


def test_moto_parte_do_ponto_da_zona_se_nao_sai_de_casa():
    casa = {"lat": -30.05, "lon": -51.20}
    res = _solve(_job_with(OUTSIDE), [{"name": "Leste", "polygon": LESTE, "drivers": [0, 1], "start": PONTO}],
                 drivers=[{"label": "A"}, {"label": "B", "start": casa}, {"label": "C"}])
    a, b, c = res["drivers"]
    assert _xy(a["start"]) == (-30.03, -51.19) and _xy(b["start"]) == (-30.05, -51.20)
    assert _xy(c["start"]) == _xy(res["depot"])
    assert _xy(a["end"]) == _xy(b["end"]) == _xy(res["depot"])


def test_rota_sem_entregador_parte_do_ponto_da_zona():
    res = _solve(_job_with(OUTSIDE), [{"name": "Leste", "polygon": LESTE, "start": PONTO}])
    assert _xy(res["drivers"][3]["start"]) == (-30.03, -51.19)


def test_zonas_salvas_antigas_abrem_e_campos_novos_voltam():
    zonestore.PATH.write_text('{"zones":[{"name":"X","poly":[[-30,-51],[-30,-50.9],[-30.1,-50.9]]}]}', encoding="utf-8")
    got = client.get("/api/zonas").json()
    assert got["zones"][0]["start_lat"] is None and got["require"] is False and got["centro"]["start"] == ""
    got["zones"][0].update(start="Rua A, 1", start_lat=-30.01, start_lon=-50.95)
    assert got["centro"]["name"] == ""      # arquivo de antes do nome do entregador a pé
    got["require"], got["centro"] = True, {"start": "Praça B", "start_lat": -30.03, "start_lon": -51.23, "name": "Duda"}
    assert client.put("/api/zonas", json=got).status_code == 200
    assert client.get("/api/zonas").json() == got


def test_previa_da_divisao_antes_de_calcular():
    jid = _job_with(OUTSIDE)
    body = {"depot": {"address": ""}, "drivers": [], "zones": [{"name": "Leste", "polygon": LESTE}]}
    got = client.post(f"/api/jobs/{jid}/previa", json=body).json()
    assert got == {"zones": [{"name": "Leste", "deliveries": 2, "couriers": 0}], "centro": 0, "outside": 2, "free_couriers": 0}
    body["drivers"] = [{"label": "A"}]
    assert client.post(f"/api/jobs/{jid}/previa", json=body).json()["free_couriers"] == 1


def test_quem_leva_da_nome_a_rota_e_sobrevive_a_mover():
    jid = _job_with(OUTSIDE)
    res = _solve(jid, [{"name": "Leste", "polygon": LESTE}])
    r = client.post(f"/api/jobs/{jid}/quem", json={"driver": 3, "name": "  Duda  Lima "}).json()
    assert (r["label"], r["route_name"], r["unassigned"], r["group"], r["route"]) == ("Duda Lima", "Leste", False, "Leste", "D")
    src = next(d for d in res["drivers"][:3] if d["stops"])
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": src["stops"][0]["id"], "to": 3, "preview": False}).status_code == 200
    after = client.get(f"/api/jobs/{jid}/result").json()["drivers"][3]
    assert (after["label"], after["route_name"], after["unassigned"], after["assignable"]) == ("Duda Lima", "Leste", False, True)
    back = client.post(f"/api/jobs/{jid}/quem", json={"driver": 3, "name": ""}).json()
    assert (back["label"], back["unassigned"]) == ("Leste", True)
    assert client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": "X"}).status_code == 200
    assert client.post(f"/api/jobs/{jid}/quem", json={"driver": 99, "name": "X"}).status_code == 404


def test_sobra_sem_ninguem_e_marcada():
    res = _solve(_job_with(OUTSIDE), [{"name": "Leste", "polygon": LESTE}], drivers=[])
    assert [(d["leftover"], d["assignable"]) for d in res["drivers"]] == [(False, True), (True, True)]
    assert res["route_max_hours"] == 10


@pytest.mark.parametrize("use, ativa", [(True, True), (False, False)])
def test_arquivo_antigo_converte_use(use, ativa):
    zonestore.PATH.write_text(json.dumps({"use": use, "zones": [ZONA_ANTIGA]}), encoding="utf-8")
    d = zonestore.load()
    assert d.use is True and [z.active for z in d.zones] == [ativa]


@pytest.mark.parametrize("use, ativa", [(True, True), (False, False)])
def test_put_da_tela_antiga_converte_use(use, ativa):
    assert client.put("/api/zonas", json={"use": use, "zones": [ZONA_ANTIGA]}).status_code == 200
    salvo = json.loads(zonestore.PATH.read_text(encoding="utf-8"))
    assert salvo["use"] is True and [z["active"] for z in salvo["zones"]] == [ativa]


def test_use_falso_sem_zonas():
    assert client.put("/api/zonas", json={"use": False, "zones": []}).json() == {"saved": 0}
    got = client.get("/api/zonas").json()
    assert got["use"] is True and got["zones"] == []


def test_zona_desmarcada_continua_salva():
    client.put("/api/zonas", json={"zones": [{**ZONA_ANTIGA, "active": False}]})
    assert client.get("/api/zonas").json()["zones"][0]["active"] is False


def test_arquivo_que_nao_e_objeto_abre_vazio():
    zonestore.PATH.write_text("[1, 2]", encoding="utf-8")
    assert zonestore.load() == zonestore.SavedZones()
