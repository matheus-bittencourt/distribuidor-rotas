"""Capa do maço: cada rota começa com uma folha com o código, quem leva, a zona e a contagem, e o verso em branco.
Nomes e endereços fictícios."""
import io

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream

from app import cover, main
from app import extract as ex
from test_intimacoes import _blank_pdf, _intimacao
from test_pedestrian import INSIDE, OUTSIDE, _job_with
from test_pedestrian import _solve as _solve_com_pe
from test_stamp import AR, FRENTE, TUDO, client, pdf
from test_zone_groups import _solve

AGORA = "2026-12-29T08:15"


def _paginas(pages):
    """As folhas como saem no arquivo: gravadas num PDF e lidas de volta."""
    w = PdfWriter()
    for p in pages:
        w.add_page(p)
    buf = io.BytesIO()
    w.write(buf)
    return PdfReader(io.BytesIO(buf.getvalue())).pages


def _textos(pages):
    return [p.extract_text() for p in _paginas(pages)]


def _linhas(page):
    """(x, altura, corpo, fonte, texto) de cada linha escrita na folha."""
    out, font, size, x, y = [], None, 0.0, 0.0, 0.0
    for operands, op in ContentStream(page["/Contents"], page.pdf).operations:
        if op == b"Tf":
            font, size = str(operands[0]), float(operands[1])
        elif op == b"Tm":
            x, y = float(operands[4]), float(operands[5])
        elif op == b"Tj":
            out.append((x, y, size, font, operands[0].original_bytes.decode("cp1252")))
    return out


def test_capa_tem_os_dados_e_verso_em_branco():
    capa, verso = _textos(cover.route_cover("B", "Ana", "Norte", 24, 20, AGORA))
    for t in ("ROTA B", "Ana", "Norte", "24 entregas", "20 paradas", "29/12/2026 08:15"):
        assert t in capa
    assert verso == ""


def test_capa_e_verso_sao_a4():
    for p in _paginas(cover.route_cover("B", "Ana", "Norte", 24, 20, AGORA)):
        assert (int(p.mediabox.width), int(p.mediabox.height)) == (595, 842)


def test_uma_entrega_e_uma_parada_no_singular():
    capa = _textos(cover.route_cover("C", "Ana", "Sul", 1, 1, AGORA))[0]
    assert "1 entrega," in capa and "1 parada" in capa and "entregas" not in capa and "paradas" not in capa


def test_sem_nome_tem_linha_para_escrever():
    assert "Quem leva: ____" in _textos(cover.route_cover("C", "", "Sul", 1, 1, AGORA))[0]


def _capa(nome="Ana", zona="Norte", total=24, no_maco=None):
    """Linhas da capa, já conferidas: dentro das margens e sem uma linha encostar na outra."""
    linhas = _linhas(_paginas(cover.route_cover("B", nome, zona, total, 20, AGORA, no_maco))[0])
    for x, _y, size, font, text in linhas:
        assert x + cover._width(text, size, font == "/F2") <= 595 - x + 0.1
    for acima, abaixo in zip(linhas, linhas[1:]):
        assert acima[1] - abaixo[1] >= 1.1 * abaixo[2]
    return linhas


def _quem_leva(linhas):
    """(corpo, texto) das linhas do nome: as que ficam entre o código da rota e a zona."""
    fim = next(i for i, l in enumerate(linhas) if l[4].startswith("Zona:"))
    return [(l[2], l[4]) for l in linhas[1:fim]]


@pytest.mark.parametrize("nome, n", [("Ñandú 漢 " * 8, 6), ("W" * 60, 6), ("Ana\nBia\t\x00\x81", 5), ("\ud800", 5)])
def test_nome_longo_ou_com_caractere_fora_da_fonte_nao_quebra(nome, n):
    assert len(_capa(nome, "M" * 60, 1500)) == n


def test_nome_que_cabe_fica_numa_linha_como_antes():
    linhas = _capa("Ana")
    assert _quem_leva(linhas) == [(28, "Quem leva: Ana")]
    assert [l[1] for l in linhas] == [700, 610, 555, 520, 470]


def test_nome_longo_quebra_entre_palavras_sem_encolher():
    linhas = _capa("Maria Aparecida dos Santos Ficticia")
    a, b = _quem_leva(linhas)
    assert a[0] == b[0] == 28
    assert f"{a[1]} {b[1]}" == "Quem leva: Maria Aparecida dos Santos Ficticia"
    desce = 610 - linhas[2][1]
    assert desce > 0 and [l[1] for l in linhas] == [700, 610, 610 - desce, 555 - desce, 520 - desce, 470 - desce]


def test_nome_mais_longo_usa_o_maior_corpo_em_que_as_duas_linhas_cabem():
    nome = "Maria Aparecida " * 2 + "dos Santos Ficticia de Oliveira"
    a, b = _quem_leva(_capa(nome))
    assert 18 <= a[0] == b[0] < 28 and f"{a[1]} {b[1]}" == f"Quem leva: {nome}"
    palavras = f"Quem leva: {nome}".split()
    maior = a[0] + 1        # um ponto acima, nenhuma divisão cabe
    assert all(max(cover._width(" ".join(p), maior, True) for p in (palavras[:i], palavras[i:])) > 475
               for i in range(1, len(palavras)))


@pytest.mark.parametrize("nome", ["Maria Aparecida dos Santos " * 8, "W" * 200, "Ana " + "W" * 200])
def test_nome_que_nao_cabe_nem_a_18_e_cortado_com_reticencias(nome):
    a, b = _quem_leva(_capa(nome))
    assert a[0] == b[0] == 18
    assert a[1].startswith("Quem leva: ") and b[1].endswith("…") and "…" not in a[1]
    cheia = cover._width(b[1], 18, True)
    assert 475 - 2 * 18 < cheia <= 475
    if "W" * 9 in nome:      # a palavra enorme enche também a primeira linha
        assert 475 - 18 < cover._width(a[1], 18, True) <= 475


def test_palavra_maior_que_a_linha_que_cabe_em_duas_sai_inteira():
    a, b = _quem_leva(_capa("W" * 35))
    assert a[0] == 18 and (a[1] + b[1]).replace(" ", "") == "Quemleva:" + "W" * 35


@pytest.mark.parametrize("nome", ["", "   ", "\x00\x81\u200b", "\u200e\ufeff\xad", "漢字", "Ωμ 漢", "?? -- ..."])
def test_nome_sem_nada_visivel_tem_linha_para_escrever(nome):
    assert [t for _, t in _quem_leva(_capa(nome))] == ["Quem leva: " + "_" * 24]


@pytest.mark.parametrize("nome, sai", [("Ana 漢", "Ana ?"), ("7", "7"), ("\u200bÉ", "É")])
def test_nome_com_alguma_letra_da_fonte_continua(nome, sai):
    assert [t for _, t in _quem_leva(_capa(nome))] == [f"Quem leva: {sai}"]


@pytest.mark.parametrize("no_maco, frase", [(18, "18 intimações neste maço"), (1, "1 intimação neste maço")])
def test_rota_mista_diz_quantas_intimacoes_ha_no_maco(no_maco, frase):
    linhas = _capa(no_maco=no_maco)
    textos = [l[4] for l in linhas]
    i = textos.index("24 entregas, 20 paradas")
    assert textos[i + 1] == frase and linhas[i + 1][2:4] == linhas[i][2:4]
    assert textos[:i + 1] + textos[i + 2:] == [l[4] for l in _capa()]


def test_maco_completo_deixa_a_capa_igual():
    assert _capa(no_maco=24) == _capa()


def test_rota_mista_com_nome_em_duas_linhas():
    linhas = _capa("Maria Aparecida dos Santos Ficticia", no_maco=18)
    assert len(linhas) == 7 and linhas[5][4] == "18 intimações neste maço"


def test_largura_medida_e_a_da_helvetica():
    assert cover._width("WWWW", 10, True) == pytest.approx(37.76)
    assert cover._width("Ali", 10, False) == pytest.approx(11.11)
    assert cover._width("Á", 10, False) == cover._width("A", 10, False)


def test_parenteses_e_barra_invertida_saem_como_digitados():
    capa = _textos(cover.route_cover("B", "Ana (tarde) \\ Bia)", "Norte (\\2", 2, 2, AGORA))[0]
    assert "Ana (tarde) \\ Bia)" in capa and "Norte (\\2" in capa


def test_folha_separadora_tem_o_verso_em_branco():
    folha, verso = _textos(cover.divider("ZONA DE RISCO (2)"))
    assert "ZONA DE RISCO (2)" in folha and verso == ""


# ------------------------------------------------------------------ no PDF das intimações

def _job_pdf(monkeypatch, n=4):
    """n intimações de duas páginas, cada uma num ponto, todas com o nome do devedor na página."""
    textos = []
    for k in range(n):
        textos += _intimacao("FULANA DE TAL", "CPF 000.000.000-00",
                             f"RUA DOS TESTES {100 + k}   - CENTRO  - CEP 90020-000 - PORTO ALEGRE/RS",
                             f"AB00000000000{k + 1}BR")
    data = pdf([[("FULANA DE TAL", 45, 700, False)]] * len(textos))
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _d: textos)
    jid = client.post("/api/upload", files={"file": ("int.pdf", data, "application/pdf")}).json()["job_id"]
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] == "revisao":
            break
        __import__("time").sleep(0.1)
    for k, s in enumerate(main._job(jid).stops):
        s.lat, s.lon, s.status = -30.03 - k / 1000, -51.19, "ok"
    return jid


def _textos_do_pdf(jid, q=""):
    r = client.get(f"/api/jobs/{jid}/paginas.pdf{q}")
    assert r.status_code == 200, r.text
    return [p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages]


def _capas(paginas):
    return [t for t in paginas if "Quem leva" in t]


def _duas_rotas(monkeypatch):
    jid = _job_pdf(monkeypatch)
    res = _solve(jid, [], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    assert all(d["deliveries"] for d in res["drivers"])
    return jid, res


def test_pdf_de_todas_tem_capa_antes_de_cada_rota_e_nenhum_devedor_nela(monkeypatch):
    jid, res = _duas_rotas(monkeypatch)
    paginas = _textos_do_pdf(jid)
    capas = [i for i, t in enumerate(paginas) if "Quem leva" in t]
    assert len(capas) == 2 and all(i % 2 == 0 for i in capas)
    assert not any("FULANA" in paginas[i] for i in capas)
    assert [paginas[i + 1] for i in capas] == ["", ""]
    assert len(paginas) == 4 + 8 and capas == [0, 2 + 2 * res["drivers"][0]["deliveries"]]
    for d, i in zip(res["drivers"], capas):
        assert paginas[i].startswith(f"ROTA {d['route']}") and d["courier"] in paginas[i] and "Sem zona" in paginas[i]


def test_capa_na_rota_sozinha_e_sem_numerar_mas_nao_no_ver_no_pdf(monkeypatch):
    jid, res = _duas_rotas(monkeypatch)
    for q in ("?driver=1", "?driver=1&numerar=0"):
        paginas = _textos_do_pdf(jid, q)
        assert len(_capas(paginas)) == 1 and "Bia" in paginas[0] and paginas[1] == ""
        assert len(paginas) == 2 + 2 * res["drivers"][1]["deliveries"]
    assert _capas(_textos_do_pdf(jid, "?stop=0")) == [] and len(_textos_do_pdf(jid, "?stop=0")) == 2


def test_rota_sem_pagina_no_pdf_nao_ganha_capa(monkeypatch):
    jid, res = _duas_rotas(monkeypatch)
    job = main._job(jid)
    for s in res["drivers"][0]["stops"]:
        for x in s["deliveries"]:
            job.stops[x["id"]].pages = []       # como a entrega que veio só da planilha
    paginas = _textos_do_pdf(jid)
    assert len(_capas(paginas)) == 1 and "Bia" in paginas[0]
    assert client.get(f"/api/jobs/{jid}/paginas.pdf?driver=0").status_code == 404


def test_capa_de_rota_mista_conta_so_o_que_esta_no_maco(monkeypatch):
    jid = _job_pdf(monkeypatch)
    res = _solve(jid, [], drivers=[{"label": "Ana"}])
    assert "neste maço" not in _textos_do_pdf(jid)[0]      # rota só com cartas
    ids = [x["id"] for r in res["drivers"][0]["stops"] for x in r["deliveries"]]
    main._job(jid).stops[ids[0]].pages = []                # como a entrega que veio só da planilha
    capa = _textos_do_pdf(jid)[0]
    assert "4 entregas" in capa and "3 intimações neste maço" in capa


def test_quem_leva_e_a_hora_do_calculo_seguem_ao_mover(monkeypatch):
    jid = _job_pdf(monkeypatch)
    res = _solve(jid, [{"name": "Sul", "polygon": TUDO, "drivers": []}], drivers=[{"label": "Ana"}])
    feito = res["calculated_at"]
    assert len(feito) == len(AGORA) and feito[10] == "T"
    by = {d["group"]: d for d in res["drivers"]}
    assert by[""]["courier"] == "Ana" and by["Sul"]["courier"] == ""
    zona = by["Sul"]["index"]
    assert "Quem leva: ____" in _capas(_textos_do_pdf(jid, f"?driver={zona}"))[0]

    d = client.post(f"/api/jobs/{jid}/quem", json={"driver": zona, "name": "  Caio   Lima "}).json()
    assert d["courier"] == "Caio Lima"
    assert "Caio Lima" in _capas(_textos_do_pdf(jid, f"?driver={zona}"))[0]

    main._job(jid).result["calculated_at"] = AGORA
    parada = by["Sul"]["stops"][0]["id"]
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": parada, "to": by[""]["index"], "preview": False})
    assert r.status_code == 200, r.text
    res = client.get(f"/api/jobs/{jid}/result").json()
    assert res["calculated_at"] == AGORA
    assert {d["group"]: d["courier"] for d in res["drivers"]} == {"": "Ana", "Sul": "Caio Lima"}
    assert "29/12/2026 08:15" in _capas(_textos_do_pdf(jid, f"?driver={zona}"))[0]

    assert client.post(f"/api/jobs/{jid}/quem", json={"driver": zona, "name": " "}).json()["courier"] == ""


def test_entregador_a_pe_sem_nome():
    jid = _job_with(INSIDE + OUTSIDE)
    res = _solve_com_pe(jid, drivers=[{"label": "Ana"}])
    walker = next(d for d in res["drivers"] if d["mode"] == "pe")
    assert walker["courier"] == "" and walker["label"] == "A pé (Centro)" and walker["group"] == ""
    assert main._zone_name(walker) == "Centro (a pé)"


# ------------------------------------------------------------------ frente e verso com intimações de 1 ou 3 páginas

def _redividir(job, tamanhos):
    """Dá a cada entrega, na ordem de `tamanhos`, essa quantidade de páginas seguidas de um PDF em que a largura
    (100 + i) diz qual é a página. `tamanhos` é {id da entrega: páginas}."""
    n = 0
    for i, t in tamanhos.items():
        job.stops[i].pages = list(range(n, n + t))
        n += t
    job.sources[0] = _blank_pdf(n)
    job.slots.clear()


def _impressas(job, i):
    """Larguras de uma intimação no maço: as páginas dela e, se forem ímpares, o verso em branco do tamanho da última."""
    w = [100 + p for p in job.stops[i].pages]
    return w + w[-1:] * (len(w) % 2)


def _larguras(jid, q=""):
    r = client.get(f"/api/jobs/{jid}/paginas.pdf{q}")
    assert r.status_code == 200, r.text
    return [int(p.mediabox.width) for p in PdfReader(io.BytesIO(r.content)).pages]


@pytest.mark.parametrize("primeira", [(1, 3, 1), (3, 1, 3)])
def test_intimacao_impar_ganha_verso_em_branco_nas_rotas(monkeypatch, primeira):
    jid = _job_pdf(monkeypatch, n=5)
    res = _solve(jid, [], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    job = main._job(jid)
    rotas = job.result["drivers"]
    linhas = [r for d in rotas for r in d["stops"]]
    assert len(linhas) == 5 and res["calculated_at"]
    rotas[0]["stops"], rotas[1]["stops"] = linhas[:3], linhas[3:]     # ordem escolhida à mão
    ids = [[x["id"] for r in d["stops"] for x in r["deliveries"]] for d in rotas]
    _redividir(job, dict(zip(ids[0] + ids[1], (*primeira, 2, 1))))

    macos = [[595, 595] + [w for i in grupo for w in _impressas(job, i)] for grupo in ids]
    assert _larguras(jid) == macos[0] + macos[1]
    assert len(macos[0]) % 2 == 0      # a capa da segunda rota cai numa frente
    for k in (0, 1):
        assert _larguras(jid, f"?driver={rotas[k]['index']}") == macos[k]
        assert _larguras(jid, f"?driver={rotas[k]['index']}&numerar=0") == macos[k]
    uma = ids[0][primeira.index(1)]
    assert _larguras(jid, f"?stop={uma}") == [100 + job.stops[uma].pages[0]]     # "ver no PDF": sem verso


def test_intimacao_impar_ganha_verso_em_branco_no_pdf_de_fora(monkeypatch):
    jid = _job_pdf(monkeypatch, n=5)
    job = main._job(jid)
    for s, status in zip(job.stops, ["descartado"] * 3 + ["revisar"] * 2):
        s.status = status
    _redividir(job, {0: 2, 1: 1, 2: 3, 3: 1, 4: 2})
    folha = [595, 595]
    assert _larguras(jid, "?fora=1") == (folha + [w for i in (0, 1, 2) for w in _impressas(job, i)]
                                         + folha + [w for i in (3, 4) for w in _impressas(job, i)])
    assert _larguras(jid, "?stop=1") == [102]


def test_carimbo_na_pagina_certa_depois_de_um_verso_em_branco(monkeypatch):
    jid = _job_pdf(monkeypatch, n=2)
    _solve(jid, [], drivers=[{"label": "Ana"}])
    job = main._job(jid)
    ids = [x["id"] for r in job.result["drivers"][0]["stops"] for x in r["deliveries"]]
    job.stops[ids[0]].pages, job.stops[ids[1]].pages = [0], [1, 2]
    job.sources[0] = pdf([AR, FRENTE, AR])
    job.slots.clear()
    paginas = _textos_do_pdf(jid)
    assert len(paginas) == 6 and paginas[3] == ""
    assert ["ROTA A  1/2" in t for t in paginas] == [False, False, True, False, False, False]
    assert ["ROTA A  2/2" in t for t in paginas] == [False, False, False, False, False, True]
    assert "DEVEDOR" in paginas[4]


# ------------------------------------------------------------------ "Quem leva?" em todas as rotas

def _quem(jid, driver, name):
    r = client.post(f"/api/jobs/{jid}/quem", json={"driver": driver, "name": name})
    assert r.status_code == 200, r.text
    return r.json()


def _seqs(d):
    return [x["seq"] for r in d["stops"] for x in r["deliveries"]]


def test_trocar_quem_leva_muda_nome_e_capa_mas_nao_o_envelope(monkeypatch):
    jid = _job_pdf(monkeypatch)
    antes = _solve(jid, [], drivers=[{"label": "Ana"}])["drivers"][0]
    impresso = _textos_do_pdf(jid)
    d = _quem(jid, 0, "Bruno")
    assert (d["label"], d["courier"], d["route"]) == ("Bruno", "Bruno", antes["route"])
    depois = _textos_do_pdf(jid)
    assert _seqs(d) == _seqs(antes) and "Bruno" in depois[0] and "Ana" not in depois[0]
    assert depois[1:] == impresso[1:]      # os envelopes são os mesmos
    d = _quem(jid, 0, "")
    assert (d["label"], d["courier"], d["unassigned"]) == ("Ana", "Ana", False)
    assert "Ana" in _textos_do_pdf(jid)[0]


def test_troca_de_quem_leva_sobrevive_a_mover_e_pode_repetir_o_nome(monkeypatch):
    jid, res = _duas_rotas(monkeypatch)
    _quem(jid, 0, "Bia")                    # duas rotas com a mesma pessoa
    parada = res["drivers"][1]["stops"][0]["id"]
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": parada, "to": 0, "preview": False})
    assert r.status_code == 200, r.text
    a, b = client.get(f"/api/jobs/{jid}/result").json()["drivers"]
    assert [(d["route"], d["label"], d["courier"], d["unassigned"]) for d in (a, b)] == [
        ("A", "Bia", "Bia", False), ("B", "Bia", "Bia", False)]
    assert a["route_name"] == "Ana"
    d = _quem(jid, 0, "")                   # depois de mover, o nome da lista continua guardado
    assert (d["label"], d["courier"]) == ("Ana", "Ana")


@pytest.mark.parametrize("nome", ["  Duda   Lima ", ""])
def test_entregador_a_pe_com_e_sem_nome_no_resultado_na_capa_e_no_km(monkeypatch, nome):
    jid = _job_pdf(monkeypatch)
    for s, (la, lo) in zip(main._job(jid).stops, INSIDE):
        s.lat, s.lon = la, lo
    res = _solve_com_pe(jid, drivers=[], pedestrian={"name": nome})
    d = res["drivers"][0]
    courier = "Duda Lima" if nome else ""
    label = courier or "A pé (Centro)"
    assert (d["mode"], d["label"], d["courier"], d["unassigned"]) == ("pe", label, courier, False)
    capa = _capas(_textos_do_pdf(jid))[0]
    assert (courier if nome else "Quem leva: ____") in capa and "Centro (a pé)" in capa
    assert [r.name for r in main._km_rows(res)[0]] == [label]
    d = _quem(jid, d["index"], "Caio")
    assert (d["label"], d["courier"]) == ("Caio", "Caio")
    d = _quem(jid, d["index"], "")          # volta ao nome do campo ou, sem ele, a "sem nome", sem sair do km
    assert (d["label"], d["courier"], d["unassigned"]) == (label, courier, False)
