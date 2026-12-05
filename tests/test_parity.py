"""Lados par e ímpar nas divisas: cada lado da rua vai inteiro para o destino em que está mais "para dentro"."""
import numpy as np
from fastapi.testclient import TestClient

from app import main, parity, zonegroups
from app.localgeo import LocalGeocoder
from test_pedestrian import INSIDE, _job_with
from test_zone_groups import _solve

client = TestClient(main.app)

# duas zonas encostadas na longitude -51.1900; a rua corre norte-sul sobre a divisa
OESTE = [[-30.06, -51.21], [-30.06, -51.19], [-30.02, -51.19], [-30.02, -51.21]]
LESTE = [[-30.06, -51.19], [-30.06, -51.17], [-30.02, -51.17], [-30.02, -51.19]]
M = 1 / 96300      # um metro em graus de longitude nesta latitude


def spec(name, poly, m=60.0):
    return zonegroups.ZoneSpec(name, np.array(poly), parity_m=m)


def run(points, queries, specs, reliable=None, rules=(), builtin=None):
    xy = np.array(points, dtype=float)
    labels, _ = zonegroups.assign(xy, np.array(builtin or [False] * len(xy)), specs)
    infos = [(parity.side_of(q), True if reliable is None else reliable[i], 1) for i, q in enumerate(queries)]
    new, rows = parity.review(xy, infos, specs, labels, rules)
    return labels.tolist(), new.tolist(), rows


# pares do lado oeste (um deles caiu 10 m para leste); ímpares do lado leste (um caiu 10 m para oeste)
RUA = [(-30.030, -51.19 - 25 * M), (-30.032, -51.19 - 30 * M), (-30.034, -51.19 + 10 * M),
       (-30.031, -51.19 + 25 * M), (-30.033, -51.19 + 30 * M), (-30.035, -51.19 - 10 * M)]
QUERIES = [f"Rua da Divisa, {n}, Porto Alegre, RS" for n in (100, 120, 140, 101, 121, 141)]


def test_cada_lado_vai_inteiro_para_uma_zona():
    antes, depois, rows = run(RUA, QUERIES, [spec("Oeste", OESTE), spec("Leste", LESTE)])
    assert antes == [0, 0, 1, 1, 1, 0] and depois == [0, 0, 0, 1, 1, 1]
    assert {(r["parity"], r["to"], r["deliveries"], r["auto"], r["estimated"]) for r in rows} == {
        ("par", "Oeste", 3, True, False), ("impar", "Leste", 3, True, False)}


def test_posicao_estimada_e_marcada_e_confiaveis_mandam():
    _, depois, rows = run(RUA, QUERIES, [spec("Oeste", OESTE), spec("Leste", LESTE)],
                          reliable=[False, False, True, False, False, False])
    par = next(r for r in rows if r["parity"] == "par")
    impar = next(r for r in rows if r["parity"] == "impar")
    assert par["to"] == "Leste" and not par["estimated"] and depois[:3] == [1, 1, 1]
    assert impar["estimated"]


def test_regra_salva_vence_e_regra_de_zona_que_nao_existe_e_ignorada():
    key = parity.side_of(QUERIES[0])[0]
    zonas = [spec("Oeste", OESTE), spec("Leste", LESTE)]
    _, depois, rows = run(RUA, QUERIES, zonas, rules=[{"key": key, "parity": "par", "pair": ["Leste", "Oeste"], "to": "Leste"}])
    assert depois[:3] == [1, 1, 1] and not next(r for r in rows if r["parity"] == "par")["auto"]
    _, depois, rows = run(RUA, QUERIES, zonas, rules=[{"key": key, "parity": "par", "pair": ["Sumida", "Oeste"], "to": "Sumida"}])
    assert depois[:3] == [0, 0, 0] and all(r["auto"] for r in rows)


def test_divisa_com_fora_das_zonas():
    _, depois, rows = run(RUA, QUERIES, [spec("Oeste", OESTE)])
    assert depois == [0, 0, 0, -1, -1, -1]
    assert {tuple(r["pair"]) for r in rows} == {("Oeste", "")}


def test_fora_da_margem_sem_numero_centro_e_desligado_nao_mudam():
    longe = [(-30.030, -51.19 - 300 * M), (-30.031, -51.19 + 300 * M)]
    antes, depois, rows = run(longe, QUERIES[:2], [spec("Oeste", OESTE), spec("Leste", LESTE)])
    assert antes == depois and rows == []
    antes, depois, rows = run(RUA, ["Rua da Divisa, Porto Alegre, RS"] * 6, [spec("Oeste", OESTE), spec("Leste", LESTE)])
    assert antes == depois and rows == []
    antes, depois, rows = run(RUA, QUERIES, [spec("Oeste", OESTE), spec("Leste", LESTE)], builtin=[True] * 6)
    assert antes == depois and rows == []
    antes, depois, rows = run(RUA, QUERIES, [spec("Oeste", OESTE, 0), spec("Leste", LESTE, 0)])
    assert antes == depois and rows == []


def test_lado_da_rua():
    assert parity.side_of("Rua X, 123, Bairro, Porto Alegre, RS")[2] == "impar"
    assert parity.side_of("Rua dos Andradas 1000, Porto Alegre")[2] == "par"
    assert parity.side_of("Acesso 2, Porto Alegre, RS") is None
    assert parity.side_of("Rua sem número, Porto Alegre, RS") is None


def _rua(nums):
    return {"a": [[n, -30.0 - n / 1e5, -51.0 - (n % 2) / 1e3] for n in nums], "ctr": [-30.0, -51.0]}


def test_localizador_prefere_o_mesmo_lado():
    s = _rua([100, 111, 120])
    assert LocalGeocoder._locate(s, 100)[2:] == ("exato", "numero")
    lat, lon, precision, side = LocalGeocoder._locate(s, 110)
    assert (precision, side, lon) == ("exato", "lado", -51.0) and round(lat, 6) == -30.0011
    assert LocalGeocoder._locate(_rua([101, 121]), 110)[2:] == ("exato", "estimada")
    assert LocalGeocoder._locate(_rua([]), 110)[2:] == ("aproximado", "estimada")


def test_calculo_e_conferencia_pela_api():
    jid = _job_with(RUA)
    job = main._job(jid)
    for s, q in zip(job.stops, QUERIES):
        s.query = q
    zonas = [{"name": "Oeste", "polygon": OESTE}, {"name": "Leste", "polygon": LESTE}]
    body = {"depot": {"address": ""}, "drivers": [], "zones": zonas, "parity": True}
    rows = client.post(f"/api/jobs/{jid}/divisa", json=body).json()["rows"]
    assert {(r["parity"], r["to"]) for r in rows} == {("par", "Oeste"), ("impar", "Leste")}
    res = _solve(jid, zonas, drivers=[], parity=True)
    by = {d["label"]: {x["code"] for s in d["stops"] for x in s["deliveries"]} for d in res["drivers"]}
    assert by == {"Oeste": {"B0", "B1", "B2"}, "Leste": {"B3", "B4", "B5"}} and len(res["sides"]) == 2
    res = _solve(jid, zonas, drivers=[])                                   # desligado: só o polígono
    assert res["sides"] == [] and {x["code"] for s in res["drivers"][0]["stops"] for x in s["deliveries"]} == {"B0", "B1", "B5"}


def test_regras_ficam_salvas():
    got = client.get("/api/zonas").json()
    assert got["parity"] is False and got["rules"] == []
    got["zones"] = [{"name": "Oeste", "poly": OESTE}]
    got["parity"], got["rules"] = True, [{"key": "rua da divisa", "parity": "par", "pair": ["Oeste", ""], "to": ""}]
    assert client.put("/api/zonas", json=got).status_code == 200
    back = client.get("/api/zonas").json()
    assert back["zones"][0]["parity_m"] == 60 and back["rules"] == got["rules"] and back["parity"]
