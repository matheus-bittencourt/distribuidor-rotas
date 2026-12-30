"""Cálculo único: zonas de moto com presentes e o restante são divididos juntos; a zona não perde entregas."""
from fastapi.testclient import TestClient

from app import main
from test_pedestrian import _job_with
from test_zone_groups import LESTE, SOBREPOSTA, _codes, _solve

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
    assert res["out_of_band"] == ["A", "B"] == _fora_da_faixa(res)
    assert _solve(jid, zonas, drivers=[A, B], km_tolerance=None)["out_of_band"] == []


def test_zona_pesada_avisa():
    vinte = [(-30.0250 - 0.0015 * i, -51.1900) for i in range(20)]
    res = _solve(_job_with(vinte + TRINTA_FORA[:3]), [leste(drivers=[0])], drivers=[A, B])
    assert res["drivers"][1]["deliveries"] == 3 and "outros entregadores" in res["zones"][0]["warning"]


def test_zona_pesada_sem_outra_moto_nao_avisa():
    res = _solve(_job_with(CINCO), [leste(drivers=[0])], drivers=[A])
    assert res["zones"][0]["warning"] == ""


def test_previa_divisa_e_lado_aceitam_zona_ausente():
    jid = _job_with(CINCO)
    body = {"depot": {"address": ""}, "drivers": [A], "zones": [leste(drivers=[], absent=True)],
            "side_rules": [{"key": "rua teste", "parity": "par", "pair": ["Leste", ""], "to": "Leste"}]}
    got = client.post(f"/api/jobs/{jid}/previa", json=body)
    assert got.json() == {"zones": [], "centro": 0, "outside": 5, "free_couriers": 1}
    assert client.post(f"/api/jobs/{jid}/divisa", json=body).json() == {"rows": []}
    res = _solve(jid, body["zones"], drivers=[A], parity=True, side_rules=body["side_rules"])
    assert _codes(res["drivers"][0]) == TODOS
