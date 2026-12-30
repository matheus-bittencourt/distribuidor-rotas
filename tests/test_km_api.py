import time

from test_multi_files import _csv, _send, _wait, client

from app import driverstore, kmlog, main


def _calculado(drivers):
    jid = _send(("a.csv", _csv("Rua dos Andradas, 100;Ana;A1", "Av. Ipiranga, 200;Beto;A2",
                               "Rua Riachuelo, 300;Caio;A3", "Av. Borges de Medeiros, 400;Duda;A4"), "text/csv"))
    _wait(jid)
    # sem o entregador a pé do Centro: as ruas do teste são do Centro e criariam uma linha a mais
    r = client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": drivers, "time_limit": 5,
                                                    "pedestrian": {"enabled": False}})
    assert r.status_code == 200, r.text
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    return jid


def test_resultado_diz_quem_saiu_com_endereco_proprio():
    jid = _calculado([{"label": "Ana", "start": {"lat": -30.03, "lon": -51.22, "address": "Casa da Ana"}}, {"label": "Bruno"}])
    by = {d["label"]: d for d in client.get(f"/api/jobs/{jid}/result").json()["drivers"]}
    assert by["Ana"]["own_start"] is True and by["Bruno"]["own_start"] is False


def test_registrar_o_dia_guarda_uma_linha_por_entregador_e_substitui_no_mesmo_dia():
    driverstore.save(driverstore.SavedDrivers(drivers=[driverstore.SavedDriver(name="Zé Ramos")]))
    jid = _calculado([{"label": "ze ramos", "start": {"lat": -30.03, "lon": -51.22, "address": "Casa"}}, {"label": "Bruno"}])
    r = client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    assert r.status_code == 200 and r.json()["rows"] == 2 and r.json()["replaced"] is False and r.json()["skipped"] == 0
    rows = {x.name: x for x in kmlog.load().days[0].rows}
    assert rows["Zé Ramos"].start == "casa" and rows["Bruno"].start == "ponto" and rows["Bruno"].calc == "estimativa"
    assert client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"}).json()["replaced"] is True
    assert len(kmlog.load().days) == 1


def test_registrar_usa_o_nome_de_quem_leva():
    jid = _calculado([{"label": "Ana"}, {"label": "Bruno"}])
    assert client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": "Bruno"}).status_code == 200
    r = client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    assert r.json()["rows"] == 2 and [x.name for x in kmlog.load().days[0].rows] == ["Bruno", "Bruno"]
    g = client.get("/api/km").json()["drivers"]      # as duas rotas somam na mesma pessoa, num dia só
    assert [(d["name"], d["days"], d["deliveries"]) for d in g] == [("Bruno", 1, 4)]


def test_rota_de_casa_assumida_por_outra_pessoa_conta_como_saida_do_ponto():
    casa = {"lat": -30.03, "lon": -51.22, "address": "Casa da Zélia"}
    jid = _calculado([{"label": "Zélia Prado", "start": casa}, {"label": "Bruno"}])

    def registro(nome):
        assert client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": nome}).status_code == 200
        antes = client.get(f"/api/jobs/{jid}/result").json()
        assert client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"}).status_code == 200
        assert client.get(f"/api/jobs/{jid}/result").json() == antes      # registrar não mexe na rota
        d, linha = antes["drivers"][0], kmlog.load().days[0].rows[0]
        assert (linha.km, linha.deliveries, linha.stops) == (d["km"], d["deliveries"], d["count"])
        return linha.name, linha.start

    assert registro("Otávio") == ("Otávio", "ponto")
    assert registro("  zelia   PRADO ")[1] == "casa"      # a mesma pessoa, escrita de outro jeito
    assert registro("Otávio")[1] == "ponto"
    assert registro("")[1] == "casa"                      # voltou ao nome da lista
    # a troca continua valendo depois de mover uma parada
    assert registro("Otávio")[1] == "ponto"
    parada = client.get(f"/api/jobs/{jid}/result").json()["drivers"][1]["stops"][0]["id"]
    assert client.post(f"/api/jobs/{jid}/move", json={"stop": parada, "to": 0, "preview": False}).status_code == 200
    assert client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"}).status_code == 200
    assert (kmlog.load().days[0].rows[0].name, kmlog.load().days[0].rows[0].start) == ("Otávio", "ponto")


def test_km_rows_troca_de_pessoa_nao_muda_rota_a_pe():
    result = {"drivers": [{**_base(), "label": "Otávio", "courier": "Otávio", "listed_courier": "Zélia", "mode": "pe"}]}
    assert main._km_rows(result)[0][0].start == "a pe"


def test_registrar_sem_calculo_pronto_da_409_e_data_invalida_da_422():
    jid = _send(("a.csv", _csv("Rua dos Andradas, 100;Ana;A1"), "text/csv"))
    _wait(jid)
    assert client.post(f"/api/jobs/{jid}/km", json={}).status_code == 409
    ok = _calculado([{"label": "Ana"}])
    assert client.post(f"/api/jobs/{ok}/km", json={"date": "31/12/2026"}).status_code == 422


def test_km_rows_pula_rota_sem_entregador_e_ociosa_e_marca_a_pe():
    base = {"unassigned": False, "own_start": False, "mode": "moto", "km": 12.34, "deliveries": 5, "count": 4}
    result = {"matrix": "ruas", "pedestrian": {"matrix": "ruas"}, "drivers": [
        {**base, "label": "Ana", "own_start": True},
        {**base, "label": "Rota Norte", "unassigned": True},
        {**base, "label": "Ociosa", "count": 0, "km": 0, "deliveries": 0},
        {**base, "label": "A pé (Centro)", "mode": "pe"},
    ]}
    rows, skipped = main._km_rows(result)
    assert skipped == 1 and [(r.name, r.start, r.calc) for r in rows] == [("Ana", "casa", "ruas"), ("A pé (Centro)", "a pe", "ruas")]


def _base():
    return {"unassigned": False, "own_start": False, "mode": "moto", "km": 3.0, "deliveries": 2, "count": 2}


def test_km_rows_a_pe_usa_a_matriz_de_pedestre():
    result = {"matrix": "ruas", "pedestrian": {"matrix": "estimativa"}, "drivers": [
        {**_base(), "label": "Ana"}, {**_base(), "label": "A pé (Centro)", "mode": "pe"}]}
    rows, _ = main._km_rows(result)
    assert [(r.name, r.calc) for r in rows] == [("Ana", "ruas"), ("A pé (Centro)", "estimativa")]


def test_km_rows_sem_a_chave_da_matriz_vira_estimativa():
    result = {"drivers": [{**_base(), "label": "Ana"}, {**_base(), "label": "Zé", "mode": "pe"}], "pedestrian": None}
    assert [r.calc for r in main._km_rows(result)[0]] == ["estimativa", "estimativa"]
    result = {"matrix": "ruas", "pedestrian": {}, "drivers": [{**_base(), "label": "Zé", "mode": "pe"}]}
    assert main._km_rows(result)[0][0].calc == "estimativa"
    result = {"matrix": "osrm", "pedestrian": {"matrix": "osrm"}, "drivers": [{**_base(), "label": "Zé", "mode": "pe"}]}
    assert main._km_rows(result)[0][0].calc == "ruas"


def test_km_rows_corta_nome_com_mais_de_60_caracteres():
    result = {"matrix": "ruas", "drivers": [{**_base(), "label": "X" * 80}]}
    assert main._km_rows(result)[0][0].name == "X" * 60


def test_registrar_com_historico_cheio_diz_o_limite_de_dias():
    import datetime
    d0 = datetime.date(2000, 1, 1)
    kmlog.save(kmlog.KmLog(days=[kmlog.KmDay(date=(d0 + datetime.timedelta(days=i)).isoformat(), saved_at="x")
                                 for i in range(kmlog.MAX_DAYS)]))
    jid = _calculado([{"label": "Ana"}])
    r = client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    assert r.status_code == 422 and "limite de 2000 dias" in r.json()["detail"]


def test_consultar_baixar_e_remover():
    jid = _calculado([{"label": "Ana"}, {"label": "Bruno"}])
    client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    g = client.get("/api/km", params={"de": "2026-12-01", "ate": "2026-12-31"}).json()
    assert g["days"] == 1 and g["dates"][0]["date"] == "2026-12-01" and g["dates"][0]["rows"] == 2
    assert g["dates"][0]["estimated"] is True       # MATRIX=haversine nos testes: tudo em linha reta
    csv_ = client.get("/api/km.csv")
    assert csv_.content.startswith("\ufeffdata;entregador".encode("utf-8")) and "km.csv" in csv_.headers["content-disposition"]
    assert client.delete("/api/km/2026-12-01").json() == {"removed": True}
    assert client.delete("/api/km/2026-12-01").status_code == 404
    client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-02"})
    assert client.delete("/api/km").json() == {"cleared": True} and client.get("/api/km").json()["days"] == 0
