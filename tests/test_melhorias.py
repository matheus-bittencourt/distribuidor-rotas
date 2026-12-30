"""Melhorias do dia: trânsito esperado (fator no tempo de deslocamento das motos)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_pedestrian import OUTSIDE, _job_with  # noqa: E402
from test_zone_groups import _solve  # noqa: E402


def test_transito_aumenta_so_o_tempo_de_deslocamento():
    jid = _job_with(OUTSIDE)
    base = _solve(jid, [])
    slow = _solve(jid, [], traffic=1.4)
    assert base["traffic"] == 1.0 and slow["traffic"] == 1.4
    b, s = base["drivers"], slow["drivers"]
    assert sum(d["travel_min"] for d in s) > sum(d["travel_min"] for d in b) * 1.2     # o deslocamento cresce
    assert sum(d["km"] for d in s) == sum(d["km"] for d in b)                          # os km não mudam
    assert sum(d["deliveries"] for d in s) == sum(d["deliveries"] for d in b)          # nem as paradas


def test_transito_fora_da_faixa_e_recusado():
    from test_zone_groups import client

    jid = _job_with(OUTSIDE)
    for bad in (0.5, 3):
        r = client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "traffic": bad})
        assert r.status_code == 422


# ---- mover parada entre entregadores (antes de enviar)
from test_pedestrian import INSIDE  # noqa: E402
from test_zone_groups import LESTE, client  # noqa: E402

PONTOS = OUTSIDE + [(-30.0100, -51.1500), (-30.0600, -51.1900), (-30.0700, -51.2000), (-30.0350, -51.1600)]


def _ids(res):
    return [x["id"] for d in res["drivers"] for s in d["stops"] for x in s["deliveries"]]


def test_mover_parada_previa_nao_muda_nada_e_aplicar_troca_so_as_duas_rotas():
    jid = _job_with(PONTOS)
    res = _solve(jid, [], drivers=[{"label": "A"}, {"label": "B"}, {"label": "C"}])
    a, b, c = res["drivers"][:3]
    stop = a["stops"][0]["deliveries"][0]["id"]
    pv = client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 1, "preview": True}).json()
    assert pv["preview"] and (pv["from"], pv["to"]) == (0, 1)
    assert pv["after"]["from"]["deliveries"] == pv["before"]["from"]["deliveries"] - 1
    assert pv["after"]["to"]["deliveries"] == pv["before"]["to"]["deliveries"] + 1
    assert client.get(f"/api/jobs/{jid}/result").json()["drivers"][0]["deliveries"] == a["deliveries"]   # prévia não aplica

    done = client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 1, "preview": False}).json()
    assert not done["preview"]
    new = client.get(f"/api/jobs/{jid}/result").json()
    na, nb, nc = new["drivers"][:3]
    assert stop not in [x["id"] for s in na["stops"] for x in s["deliveries"]]
    assert stop in [x["id"] for s in nb["stops"] for x in s["deliveries"]]
    assert sorted(_ids(new)) == sorted(_ids(res))                      # todas as entregas, uma vez cada
    assert (nc["deliveries"], nc["total_min"]) == (c["deliveries"], c["total_min"])   # a terceira rota não mexeu
    assert na["deliveries"] == a["deliveries"] - 1 and nb["deliveries"] == b["deliveries"] + 1
    assert new["manual_moves"] == 1
    assert new["total_min"] == res["total_min"] + (na["total_min"] + nb["total_min"]) - (a["total_min"] + b["total_min"])
    # as ordens das duas rotas seguem 1..n e o ETA cresce
    for d in (na, nb):
        assert [s["order"] for s in d["stops"]] == list(range(1, len(d["stops"]) + 1))
        assert [s["eta_min"] for s in d["stops"]] == sorted(s["eta_min"] for s in d["stops"])


def test_mover_so_publica_as_rotas_ja_numeradas(monkeypatch):
    """Um PDF ou CSV pedido no meio do "Mover para…" não pode pegar entrega ainda sem número."""
    from app import jobs, main

    jid = _job_with(PONTOS)
    res = _solve(jid, [], drivers=[{"label": "A"}, {"label": "B"}])
    numerar, publicadas = main._number, []

    def conferir(drivers):
        publicadas.append(all("seq" in x for d in jobs.get(jid).result["drivers"] for s in d["stops"] for x in s["deliveries"]))
        numerar(drivers)

    monkeypatch.setattr(main, "_number", conferir)
    stop = res["drivers"][0]["stops"][0]["deliveries"][0]["id"]
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 1, "preview": False}).status_code == 200
    assert publicadas == [True]


def test_mover_parada_da_zona_atualiza_a_contagem_da_zona():
    jid = _job_with(OUTSIDE + [(-30.0300, -51.2000)])
    res = _solve(jid, [{"name": "Leste", "polygon": LESTE, "drivers": [1]}], drivers=[{"label": "A"}, {"label": "B"}, {"label": "C"}])
    z0 = res["zones"][0]["deliveries"]
    assert z0 >= 1
    b = res["drivers"][1]
    stop = next(x["id"] for s in b["stops"] for x in s["deliveries"] if x["code"] == "B0")     # uma da zona
    client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 0, "preview": False})
    after = client.get(f"/api/jobs/{jid}/result").json()
    assert after["zones"][0]["deliveries"] == z0                        # a zona continua com as mesmas entregas
    assert after["drivers"][1]["zone_deliveries"] == b["zone_deliveries"] - 1


def test_mover_parada_erros():
    jid = _job_with(PONTOS)
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": 0, "to": 1}).status_code == 409        # antes de calcular
    res = _solve(jid, [], drivers=[{"label": "A"}, {"label": "B"}])
    stop = res["drivers"][0]["stops"][0]["deliveries"][0]["id"]
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 0}).status_code == 400    # já está nela
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": 9999, "to": 1}).status_code == 404    # entrega inexistente
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": stop, "to": 9}).status_code == 404     # entregador inexistente


def test_nao_move_de_ou_para_a_rota_a_pe():
    jid = _job_with(INSIDE + PONTOS)
    res = _solve(jid, [], drivers=[{"label": "A"}, {"label": "B"}])
    walker = next(d for d in res["drivers"] if d["mode"] == "pe")
    moto_stop = res["drivers"][0]["stops"][0]["deliveries"][0]["id"]
    walk_stop = walker["stops"][0]["deliveries"][0]["id"]
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": moto_stop, "to": walker["index"]}).status_code == 400
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": walk_stop, "to": 0}).status_code == 400


# ---- memória de endereços corrigidos (opcional)
from test_multi_files import _csv, _send, _wait  # noqa: E402

LISTA = _csv("Rua Inexistente, 123;Ana Lima;COD1", "Av. Ipiranga, 200;Beto;COD2")


def _upload():
    jid = _send(("l.csv", LISTA, "text/csv"))
    return jid, _wait(jid)


def test_memoria_desligada_por_padrao_nao_grava_nada():
    from app import addrmemory

    assert client.get("/api/enderecos").json() == {"enabled": False, "count": 0}
    jid, j = _upload()
    assert j["counts"] == {"ok": 1, "revisar": 1}
    rev = client.get(f"/api/jobs/{jid}").json()["review"][0]
    client.patch(f"/api/jobs/{jid}/stops/{rev['id']}", json={"coords": "-30.0346, -51.2177"})
    assert not addrmemory.PATH.exists()                       # nada gravado
    _, j2 = _upload()
    assert j2["counts"] == {"ok": 1, "revisar": 1}            # e o endereço volta para a revisão


def test_memoria_ligada_lembra_a_correcao_por_coordenadas_e_so_guarda_endereco_e_posicao():
    from app import addrmemory

    assert client.put("/api/enderecos", json={"enabled": True}).json() == {"enabled": True, "count": 0}
    jid, j = _upload()
    rev = client.get(f"/api/jobs/{jid}").json()["review"][0]
    client.patch(f"/api/jobs/{jid}/stops/{rev['id']}", json={"coords": "-30.0346, -51.2177"})
    assert client.get("/api/enderecos").json() == {"enabled": True, "count": 1}
    raw = addrmemory.PATH.read_text(encoding="utf-8")
    assert "Ana" not in raw and "COD1" not in raw and "Beto" not in raw       # nenhum nome nem código no arquivo
    jid2, j2 = _upload()                                                       # outro dia, mesma lista
    assert j2["counts"] == {"ok": 2}
    assert any("memória de endereços" in n for n in j2["report"]["notes"])
    st = next(s for s in client.get(f"/api/jobs/{jid2}/stops").json() if "Inexistente" in s["address"])
    assert (st["status"], st["precision"], round(st["lat"], 4), round(st["lon"], 4)) == ("ok", "manual", -30.0346, -51.2177)


def test_memoria_lembra_a_correcao_do_texto_pelo_endereco_original():
    client.put("/api/enderecos", json={"enabled": True})
    jid, _ = _upload()
    rev = client.get(f"/api/jobs/{jid}").json()["review"][0]
    r = client.patch(f"/api/jobs/{jid}/stops/{rev['id']}", json={"address": "Rua Existente, 123"})
    assert r.json()["status"] == "ok"
    _, j2 = _upload()
    assert j2["counts"] == {"ok": 2}                          # a lista original (com o erro) já sai resolvida


def test_memoria_esquecer_apaga_tudo_e_mantem_a_opcao():
    client.put("/api/enderecos", json={"enabled": True})
    jid, _ = _upload()
    rev = client.get(f"/api/jobs/{jid}").json()["review"][0]
    client.patch(f"/api/jobs/{jid}/stops/{rev['id']}", json={"coords": "-30.0346, -51.2177"})
    assert client.delete("/api/enderecos").json() == {"forgotten": 1, "enabled": True, "count": 0}
    _, j = _upload()
    assert j["counts"] == {"ok": 1, "revisar": 1}


def test_memoria_chave_ignora_acento_caixa_e_espacos():
    from app import addrmemory

    assert addrmemory.key("  Rua São  João, 12 ") == addrmemory.key("rua sao joao, 12")
