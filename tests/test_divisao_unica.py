"""Cálculo único: zonas de moto com presentes e o restante são divididos juntos; a zona não perde entregas."""
import re
from dataclasses import replace

import numpy as np
from fastapi.testclient import TestClient

from app import main, zonegroups
from test_pedestrian import _job_with
from test_zone_groups import LESTE, NORTE, SOBREPOSTA, _codes, _solve

client = TestClient(main.app)
A, B = {"label": "A"}, {"label": "B"}
DUAS_NO_LESTE = [(-30.0262, -51.2062), (-30.0500, -51.1800)]                                   # B0 e B1
TRINTA_FORA = [(-30.0250 - 0.006 * i, -51.1600 + 0.008 * j) for i in range(6) for j in range(5)]
LESTE_CODES = {"B0", "B1"}
TODOS = {f"B{i}" for i in range(5)}
CINCO = DUAS_NO_LESTE + TRINTA_FORA[:3]


def leste(**kw):
    return {"name": "Leste", "polygon": LESTE, **kw}


def _moto(res):
    return [d for d in res["drivers"] if d["mode"] == "moto"]


def test_entrega_da_zona_nunca_sai_dela_e_a_leve_recebe_restante():
    res = _solve(_job_with(DUAS_NO_LESTE + TRINTA_FORA), [leste(drivers=[0])], drivers=[A, B])
    a, b = res["drivers"][:2]
    assert LESTE_CODES <= _codes(a) and not LESTE_CODES & _codes(b)
    assert a["zone_deliveries"] == 2 and a["rest_deliveries"] > 0 and a["balanced"] and b["balanced"]
    assert res["zones"][0]["deliveries"] == 2
    assert a["group"] == "Leste" and not b["group"] and (b["zone_deliveries"], b["rest_deliveries"]) == (0, b["deliveries"])


def test_todos_da_zona_faltaram():
    res = _solve(_job_with(CINCO), [leste(drivers=[], absent=True)], drivers=[A])
    assert _codes(res["drivers"][0]) == TODOS and len(res["drivers"]) == 1 and res["zones"] == []
    assert res["zone_warnings"] == ['Zona "Leste": ninguém veio; 2 entregas foram para o restante.']


def test_aviso_de_ausente_no_singular():
    res = _solve(_job_with(CINCO[1:]), [leste(drivers=[], absent=True)], drivers=[A])
    assert res["zone_warnings"] == ['Zona "Leste": ninguém veio; 1 entrega foi para o restante.']


def test_ausente_com_entregadores_na_lista_vale_como_presente():
    res = _solve(_job_with(CINCO), [leste(drivers=[0], absent=True)], drivers=[A, B])
    assert LESTE_CODES <= _codes(res["drivers"][0]) and len(res["zones"]) == 1


def test_ausente_nao_bloqueia_com_exigir_mas_zona_sem_nomes_bloqueia():
    jid = _job_with(CINCO)
    assert "drivers" in _solve(jid, [leste(drivers=[], absent=True)], drivers=[A], require_drivers=True)
    assert _solve(jid, [leste(drivers=[])], drivers=[A], require_drivers=True).status_code == 400


def test_exigir_aceita_restante_com_moto_so_em_zona():
    res = _solve(_job_with(CINCO), [leste(drivers=[0])], drivers=[A], require_drivers=True)
    assert _codes(res["drivers"][0]) == TODOS and len(res["drivers"]) == 1


def test_zona_sem_nomes_continua_rota_propria():
    res = _solve(_job_with(CINCO), [leste(drivers=[])], drivers=[A])
    d = next(x for x in res["drivers"] if x["group"] == "Leste")
    assert d["unassigned"] and not d["balanced"] and (d["zone_deliveries"], d["rest_deliveries"]) == (2, 0)
    assert res["drivers"][0]["balanced"]


def test_ausente_sobreposta_passa_para_a_proxima_zona():
    zonas = [{"name": "Primeira", "polygon": SOBREPOSTA, "drivers": [], "absent": True},
             leste(drivers=[0], start={"lat": -30.03, "lon": -51.19, "address": "Rua da Zona, 1"})]
    res = _solve(_job_with(CINCO), zonas, drivers=[A, B])
    d = next(x for x in res["drivers"] if "B0" in _codes(x))
    assert d["group"] == "Leste" and res["zones"][0]["name"] == "Leste" and res["zones"][0]["deliveries"] == 2
    assert d["start"] == {"lat": -30.03, "lon": -51.19, "address": "Rua da Zona, 1"}   # o ponto é o da zona certa
    assert not res["zone_warnings"]                              # nada dela ficou no restante


def test_zona_a_pe_nao_recebe_restante():
    res = _solve(_job_with(CINCO), [leste(drivers=[0], profile="pe")], drivers=[A, B])
    a, b = res["drivers"]
    assert a["mode"] == "pe" and a["rest_deliveries"] == 0 and a["zone_deliveries"] == 2 and not a["balanced"]
    assert b["balanced"] and b["rest_deliveries"] == 3


def test_zona_a_pe_ausente_vai_para_moto():
    res = _solve(_job_with(CINCO), [leste(drivers=[], profile="pe", absent=True)], drivers=[A])
    assert all(d["mode"] == "moto" for d in res["drivers"] if LESTE_CODES & _codes(d))
    assert _codes(res["drivers"][0]) == TODOS


def test_sem_moto_presente_vira_fora_das_zonas():
    res = _solve(_job_with(CINCO), [leste(drivers=[0], profile="pe")], drivers=[A])
    sobra = [d for d in res["drivers"] if d["leftover"]]
    assert len(sobra) == 1 and _codes(sobra[0]) == TODOS - LESTE_CODES and not sobra[0]["balanced"]
    assert (sobra[0]["zone_deliveries"], sobra[0]["rest_deliveries"]) == (0, 3)
    assert res["out_of_band"] == []


def test_mover_atualiza_zona_e_restante():
    jid = _job_with(DUAS_NO_LESTE + TRINTA_FORA[:10])
    res = _solve(jid, [leste(drivers=[0])], drivers=[A, B])
    a, b = res["drivers"]
    stop = next(x["id"] for s in a["stops"] for x in s["deliveries"] if x["code"] == "B0")
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 1, "preview": False})
    assert r.status_code == 200, r.text
    after = client.get(f"/api/jobs/{jid}/result").json()
    na, nb = after["drivers"]
    assert after["zones"][0]["deliveries"] == 2
    assert nb["zone_deliveries"] == 0 and nb["rest_deliveries"] == b["rest_deliveries"] + 1
    assert (na["zone_deliveries"], na["rest_deliveries"]) == (1, a["rest_deliveries"])
    assert na["balanced"] and nb["balanced"] and after["out_of_band"] == _fora_da_faixa(after)


def _fora_da_faixa(res):
    motos = [d for d in res["drivers"] if d["balanced"] and d["deliveries"]]
    media = sum(d["km"] for d in motos) / len(motos)
    return [d["route"] for d in motos if abs(d["km"] - media) > res["km_tolerance"] * media]


def test_rotas_fora_da_faixa_de_km():
    longe = (-30.2000, -51.0500)
    zonas = [leste(drivers=[0]), {"name": "Longe", "drivers": [1],
                                  "polygon": [[-30.21, -51.06], [-30.21, -51.04], [-30.19, -51.04], [-30.19, -51.06]]}]
    jid = _job_with([DUAS_NO_LESTE[0], longe])
    res = _solve(jid, zonas, drivers=[A, B])
    assert res["out_of_band"] == ["B"]          # a zona distante, sozinha, não entra na média
    assert _solve(jid, zonas, drivers=[A, B], km_tolerance=None)["out_of_band"] == []


def _rotas(*linhas):
    """(km, entregas da zona, do restante) de cada rota da divisão única."""
    return [{"route": "ABCDEF"[i], "km": km, "zone_deliveries": z, "rest_deliveries": r, "deliveries": z + r,
             "balanced": True} for i, (km, z, r) in enumerate(linhas)]


def test_zona_distante_nao_puxa_a_media_das_outras():
    rotas = _rotas((89.4, 20, 0), (18.6, 0, 10), (19.4, 0, 10), (20.6, 0, 10))
    assert main._out_of_band(rotas, 0.15) == ["A"]


def test_duas_zonas_distantes_nao_se_escondem_na_media():
    rotas = _rotas((90.0, 5, 0), (20.0, 0, 10), (88.0, 5, 0), (20.0, 0, 10), (20.0, 0, 10))
    assert main._out_of_band(rotas, 0.15) == ["A", "C"]


def test_so_rotas_de_zona_nao_esvaziam_a_media():
    assert main._out_of_band(_rotas((100.0, 5, 0), (50.0, 5, 0), (10.0, 5, 0)), 0.15) == ["A", "B"]


def test_entregadores_intercalados_com_zona_sem_nomes():
    norte = [(-30.0150, -51.1500), (-30.0160, -51.1400)]
    sul = [(-30.0800, -51.2000), (-30.0850, -51.1900)]
    jid = _job_with(DUAS_NO_LESTE + norte + sul + TRINTA_FORA[:6])      # B0-1 Leste, B2-3 Norte, B4-5 Sul
    zonas = [{"name": "Sul", "polygon": [[-30.09, -51.21], [-30.09, -51.18], [-30.07, -51.18], [-30.07, -51.21]]},
             leste(drivers=[1]),
             {"name": "Norte", "polygon": NORTE, "profile": "pe", "drivers": [2]}]
    res = _solve(jid, zonas, drivers=[A, B, {"label": "C"}, {"label": "D"}])
    a, b, c, d, s = res["drivers"]
    assert LESTE_CODES <= _codes(b) and not LESTE_CODES & (_codes(a) | _codes(d))
    assert _codes(c) == {"B2", "B3"} and c["mode"] == "pe"
    assert _codes(s) == {"B4", "B5"} and s["label"] == "Sul" and s["unassigned"]
    assert [x["balanced"] for x in res["drivers"]] == [True, True, False, True, False]
    assert sorted(x for r in res["drivers"] for x in _codes(r)) == sorted(f"B{i}" for i in range(12))


def _mover(jid, stop, to):
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": to, "preview": False})
    assert r.status_code == 200, r.text
    return client.get(f"/api/jobs/{jid}/result").json()


def _contas(res):
    return [(d["zone_deliveries"], d["rest_deliveries"]) for d in res["drivers"]]


def test_ultima_entrega_da_zona_sai_e_volta():
    jid = _job_with(DUAS_NO_LESTE[:1] + TRINTA_FORA[:6])
    res = _solve(jid, [leste(drivers=[0])], drivers=[A, B])
    stop = next(x["id"] for s in res["drivers"][0]["stops"] for x in s["deliveries"] if x["code"] == "B0")
    (za, ra), (zb, rb) = _contas(res)
    fora = _mover(jid, stop, 1)
    assert _contas(fora) == [(0, ra), (zb, rb + 1)] and fora["zones"][0]["deliveries"] == 1
    assert fora["drivers"][0]["group"] == "Leste"
    volta = _mover(jid, stop, 0)
    assert _contas(volta) == [(za, ra), (zb, rb)] and volta["zones"][0]["deliveries"] == 1


def test_fora_da_faixa_depois_de_quem_leva_e_mover():
    longe = [[-30.21, -51.06], [-30.21, -51.04], [-30.19, -51.04], [-30.19, -51.06]]
    jid = _job_with([(-30.2000, -51.0500), TRINTA_FORA[0]])
    res = _solve(jid, [{"name": "Longe", "polygon": longe, "drivers": [0]}], drivers=[A, B])
    assert res["out_of_band"] == ["A"]
    assert client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": "Duda"}).status_code == 200
    after = _mover(jid, res["drivers"][0]["stops"][0]["deliveries"][0]["id"], 1)
    assert after["out_of_band"] == [] and after["drivers"][0]["label"] == "Duda"      # só B tem entregas


def test_zona_pesada_avisa():
    vinte = [(-30.0250 - 0.0015 * i, -51.1900) for i in range(20)]
    res = _solve(_job_with(vinte + TRINTA_FORA[:3]), [leste(drivers=[0])], drivers=[A, B])
    assert res["drivers"][1]["deliveries"] == 3 and "outros entregadores" in res["zones"][0]["warning"]


def test_zona_pesada_sem_outra_moto_nao_avisa():
    res = _solve(_job_with(CINCO), [leste(drivers=[0])], drivers=[A])
    assert res["zones"][0]["warning"] == ""


def test_aviso_de_zona_pesada_acompanha_o_mover():
    vinte = [(-30.0250 - 0.0015 * i, -51.1900) for i in range(20)]
    jid = _job_with(vinte + TRINTA_FORA[:3])
    res = _solve(jid, [leste(drivers=[0])], drivers=[A, B])
    aviso = res["zones"][0]["warning"]
    assert re.search(r"levam até \d+,\d h, bem mais que as \d+,\d h médias", aviso), aviso
    movidas = []
    for stop in [x["id"] for s in res["drivers"][0]["stops"] for x in s["deliveries"]]:
        res = _mover(jid, stop, 1)
        movidas.append(stop)
        if not res["zones"][0]["warning"]:
            break
    assert res["zones"][0]["warning"] == "" and len(movidas) < 20
    for stop in reversed(movidas):
        res = _mover(jid, stop, 0)
    assert "outros entregadores" in res["zones"][0]["warning"]


def test_aviso_de_zona_a_pe_nao_muda_ao_mover(monkeypatch):
    monkeypatch.setattr(main, "SETTINGS", replace(main.SETTINGS, pedestrian_max_hours=0.1))
    jid = _job_with(CINCO)
    res = _solve(jid, [leste(drivers=[0], profile="pe")], drivers=[A, B, {"label": "C"}])
    aviso = res["zones"][0]["warning"]
    assert re.fullmatch(r"A rota mais longa a pé leva cerca de \d+,\d h, acima de 0,1 h\. "
                        r"Coloque mais entregadores nesta zona\.", aviso), aviso
    origem, destino = (1, 2) if res["drivers"][1]["stops"] else (2, 1)
    after = _mover(jid, res["drivers"][origem]["stops"][0]["deliveries"][0]["id"], destino)
    assert after["zones"][0]["warning"] == aviso


def test_zona_pesada_so_quando_a_rota_mais_longa_e_so_da_zona():
    zona = zonegroups.ZoneSpec("Leste", np.array(LESTE), "moto", [0], None, 0.0, 0.0, "")

    def rotas(restante):
        return [{"index": 0, "total_min": 600, "stops": [1], "balanced": True, "rest_deliveries": restante},
                {"index": 1, "total_min": 200, "stops": [1], "balanced": True, "rest_deliveries": 9}]

    assert "bem mais que" in main._zone_warning(zona, True, rotas(0))
    assert main._zone_warning(zona, True, rotas(1)) == ""      # a carga a mais é do restante


def test_previa_divisa_e_lado_aceitam_zona_ausente():
    jid = _job_with(CINCO)
    body = {"depot": {"address": ""}, "drivers": [A], "zones": [leste(drivers=[], absent=True)],
            "side_rules": [{"key": "rua teste", "parity": "par", "pair": ["Leste", ""], "to": "Leste"}]}
    got = client.post(f"/api/jobs/{jid}/previa", json=body)
    assert got.json() == {"zones": [], "centro": 0, "outside": 5, "free_couriers": 1}
    assert client.post(f"/api/jobs/{jid}/divisa", json=body).json() == {"rows": []}
    res = _solve(jid, body["zones"], drivers=[A], parity=True, side_rules=body["side_rules"])
    assert _codes(res["drivers"][0]) == TODOS
