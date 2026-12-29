"""Intimações não lidas na revisão e a conta das intimações. Textos e PDFs fictícios."""
import io

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from app import addrmemory, jobs, main, models, riskzones
from app import extract as ex
from test_intimacoes import PAGES, _intimacao
from test_multi_files import _blank_pdf, _csv, _send, _wait, client
from test_zone_groups import _solve

SEGUNDA_ALTERADA = [t.replace("DEVEDOR/RESPONSÁVEL", "SACADO") if i == 2 else t for i, t in enumerate(PAGES)]
SO_NAO_LIDA = ["DEVEDOR/RESPONSÁVEL: X AB000000000001BR", "AR"]


def _enviar_arquivos(monkeypatch, files, texts):
    """Envia os arquivos; `texts` diz o texto das páginas de cada PDF. As entregas lidas ficam localizadas."""
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda data: texts[data])
    jid = _send(*files)
    assert _wait(jid, ("revisao", "erro"))["state"] == "revisao"
    for k, s in enumerate(jobs.get(jid).stops):
        if not s.unread:
            s.lat, s.lon, s.status = -30.03 - k / 1000, -51.19, "ok"
    return jid


def _enviar(monkeypatch, pages):
    data = _blank_pdf(len(pages), 100)
    return _enviar_arquivos(monkeypatch, [("int.pdf", data, "application/pdf")], {data: pages})


def _planilha(*rows):
    rows = rows or ("Rua dos Andradas, 100;Ana;C1", "Av. Ipiranga, 200;Beto;C2")
    return ("l.csv", _csv(*rows), "text/csv")


def _enviar_csv():
    jid = _send(_planilha())
    _wait(jid)
    return jid


def _enviar_pdf_e_csv(monkeypatch, pages):
    data = _blank_pdf(len(pages), 100)
    return _enviar_arquivos(monkeypatch, [("int.pdf", data, "application/pdf"), _planilha()], {data: pages})


def _tally(jid):
    t = client.get(f"/api/jobs/{jid}").json()["tally"]
    if t is not None:
        assert t["received"] == t["routes"] + t["late"] + t["out"] + t["unread"] + t["repeated"], t
    return t


def _nao_lida(jid):
    return next(s.id for s in jobs.get(jid).stops if s.unread)


def _patch(jid, stop_id, status=200, **body):
    r = client.patch(f"/api/jobs/{jid}/stops/{stop_id}", json=body)
    assert r.status_code == status, r.text
    return r.json()


def test_nao_lida_entra_na_revisao_com_pagina_e_motivo(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    (s,) = [x for x in client.get(f"/api/jobs/{jid}").json()["review"] if x["unread"]]
    assert s["name"] == "(não lida, página 3)" and s["address"] == "" and s["pages"] == [3, 4]
    assert s["reason"] == "não lida: veja a página e digite o endereço"
    assert s["code"] == "AB000000000002BR" and s["apart"] is False
    notes = client.get(f"/api/jobs/{jid}").json()["report"]["notes"]
    assert not any("ficaram de fora" in n for n in notes)


def test_conta_fecha_antes_e_depois_de_resolver(monkeypatch):
    jid = _enviar(monkeypatch, [*SEGUNDA_ALTERADA, *PAGES[:2]])        # a primeira vem repetida
    t = _tally(jid)
    assert (t["received"], t["routes"], t["out"], t["unread"], t["repeated"]) == (4, 2, 0, 1, 1)
    assert t["late"] == 0 and t["calculated"] is False
    _patch(jid, _nao_lida(jid), address="Rua Exemplo, 10")
    t = _tally(jid)
    assert (t["routes"], t["unread"]) == (3, 0)


def test_localizar_de_novo_ignora_nao_lida_sem_endereco(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    client.post(f"/api/jobs/{jid}/regeocode")
    assert _tally(jid)["unread"] == 1


def test_pdf_so_com_nao_lidas_abre_a_revisao(monkeypatch):
    jid = _enviar(monkeypatch, SO_NAO_LIDA)
    assert client.get(f"/api/jobs/{jid}").json()["state"] == "revisao" and _tally(jid)["unread"] == 1


def test_planilha_nao_tem_conta_e_nao_entra_na_do_pdf(monkeypatch):
    assert _tally(_enviar_csv()) is None
    t = _tally(_enviar_pdf_e_csv(monkeypatch, PAGES))       # 3 intimações e 2 linhas de planilha
    assert (t["received"], t["routes"]) == (3, 3)


def test_nao_lida_nunca_sai_como_repetida(monkeypatch):
    ilegivel = ["DEVEDOR/RESPONSÁVEL: X AB000000000001BR", "AR"]        # mesmo código da primeira de PAGES
    a, b = _blank_pdf(4, 100), _blank_pdf(4, 300)
    jid = _enviar_arquivos(monkeypatch, [("a.pdf", a, "application/pdf"), ("b.pdf", b, "application/pdf")],
                           {a: [*ilegivel, *PAGES[:2]], b: [*PAGES[:2], *ilegivel]})
    t = _tally(jid)
    assert (t["received"], t["routes"], t["unread"], t["repeated"]) == (4, 1, 2, 1)


def _planilha_e_pdf(monkeypatch, *rows, primeiro="planilha"):
    data = _blank_pdf(len(PAGES), 100)
    files = [_planilha(*rows), ("int.pdf", data, "application/pdf")]
    return _enviar_arquivos(monkeypatch, files if primeiro == "planilha" else files[::-1], {data: PAGES})


def _arquivos(jid):
    return {f["name"]: (f["stops"], f["joined"], f["duplicates"]) for f in client.get(f"/api/jobs/{jid}").json()["files"]}


def _larguras(jid, q=""):
    """Páginas do PDF gerado: nos PDFs de `_blank_pdf` a largura diz qual é a página de origem."""
    r = _pdf(jid, q)
    assert r.status_code == 200, r.text
    return sorted(int(p.mediabox.width) for p in PdfReader(io.BytesIO(r.content)).pages)


def test_intimacao_que_ja_estava_na_planilha_junta_as_paginas(monkeypatch):
    jid = _planilha_e_pdf(monkeypatch, "Rua dos Andradas, 100;Ana;AB000000000001BR")
    t, job = _tally(jid), jobs.get(jid)
    assert (t["received"], t["routes"], t["repeated"]) == (3, 3, 0) and len(job.stops) == 3
    s = job.stops[0]
    assert (s.name, s.address) == ("Ana", "Rua dos Andradas, 100")        # vale o que a planilha dizia
    assert (s.pages, s.src, s.file) == ([0, 1], 1, "int.pdf")
    assert _arquivos(jid) == {"l.csv": (1, 0, 0), "int.pdf": (2, 1, 0)}
    notes = job.report.notes
    assert any(n.startswith("int.pdf: 1 intimação já estava") for n in notes) and not any("ignoradas" in n for n in notes)
    _solve(jid, [], drivers=[{"label": "Ana"}])
    assert _larguras(jid) == [100, 101, 102, 103, 104, 105, 595, 595] and _tally(jid)["routes"] == 3      # 595: a capa


def test_todos_os_codigos_ja_estavam_na_planilha(monkeypatch):
    jid = _planilha_e_pdf(monkeypatch, *(f"Rua dos Andradas, {n}00;Ana;AB00000000000{n}BR" for n in (1, 2, 3)))
    t = _tally(jid)
    assert (t["received"], t["routes"], t["repeated"]) == (3, 3, 0) and len(jobs.get(jid).stops) == 3
    assert _arquivos(jid) == {"l.csv": (3, 0, 0), "int.pdf": (0, 3, 0)}
    _solve(jid, [], drivers=[{"label": "Ana"}])
    assert _larguras(jid) == [100, 101, 102, 103, 104, 105, 595, 595]


def test_pdf_antes_da_planilha_continua_com_a_linha_repetida(monkeypatch):
    jid = _planilha_e_pdf(monkeypatch, "Rua dos Andradas, 100;Ana;AB000000000001BR", primeiro="pdf")
    t = _tally(jid)
    assert (t["received"], t["routes"], t["repeated"]) == (3, 3, 0) and len(jobs.get(jid).stops) == 3
    assert _arquivos(jid) == {"int.pdf": (3, 0, 0), "l.csv": (0, 0, 1)}
    assert jobs.get(jid).stops[0].name == "FULANA DE TAL COMERCIO LTDA"


def test_segundo_pdf_com_o_mesmo_codigo_continua_repetido(monkeypatch):
    a, b = _blank_pdf(6, 100), _blank_pdf(2, 300)
    jid = _enviar_arquivos(monkeypatch, [_planilha("Rua dos Andradas, 100;Ana;AB000000000001BR"),
                                         ("a.pdf", a, "application/pdf"), ("b.pdf", b, "application/pdf")],
                           {a: PAGES, b: PAGES[:2]})
    t = _tally(jid)
    assert (t["received"], t["routes"], t["repeated"]) == (4, 3, 1)
    assert jobs.get(jid).stops[0].file == "a.pdf" and list(jobs.get(jid).sources) == [1]


def test_juntar_paginas_mantem_a_posicao_ja_corrigida():
    job = jobs.Job(n_files=2)
    feita = models.Stop(id=0, name="Ana", address="Rua Exemplo, 10", query="Rua Exemplo, 10", code="AB1", status="ok",
                        lat=-30.03, lon=-51.2, precision="manual")
    main._add_file(job, 0, "l.csv", b"", [feita], models.ExtractReport())
    nova = models.Stop(id=0, name="ANA", address="RUA OUTRA, 5", query="RUA OUTRA, 5", code="AB1", pages=[4, 5])
    main._add_file(job, 1, "int.pdf", b"%PDF", [nova], models.ExtractReport())
    (s,) = job.stops
    assert (s.address, s.status, s.lat, s.precision, s.pages, s.src) == ("Rua Exemplo, 10", "ok", -30.03, "manual", [4, 5], 1)
    assert job.sources == {1: b"%PDF"} and (job.received, job.repeated) == (1, 0)


def test_descartada_que_ganha_paginas_sai_no_pdf_de_fora(monkeypatch):
    jid = _planilha_e_pdf(monkeypatch, "Rua dos Andradas, 100;Ana;AB000000000001BR")
    _patch(jid, 0, discard=True)
    assert _tally(jid)["out"] == 1 and _larguras(jid, "?fora=1") == [100, 101]


def test_vai_separada_so_vale_para_nao_lida_sem_posicao(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    n = _nao_lida(jid)
    lida = next(s.id for s in jobs.get(jid).stops if not s.unread)
    _patch(jid, lida, 400, apart=True)
    assert _patch(jid, n, apart=True)["apart"] is True
    assert _tally(jid)["unread"] == 1                   # continua na conta como não lida
    assert _patch(jid, n, apart=False)["apart"] is False
    _patch(jid, n, apart=True)
    assert _patch(jid, n, discard=True)["apart"] is False
    assert (_tally(jid)["unread"], _tally(jid)["out"]) == (0, 1)
    _patch(jid, n, 400, apart=True)
    _patch(jid, n, restore=True)
    assert (_tally(jid)["unread"], _tally(jid)["out"]) == (1, 0)
    _patch(jid, n, apart=True)
    assert _patch(jid, n, coords="-30.03, -51.20")["apart"] is False
    _patch(jid, n, 400, apart=True)


def test_localizar_de_novo_zera_vai_separada(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    s = jobs.get(jid).stops[_nao_lida(jid)]
    s.query, s.apart = "Rua Exemplo, 10, Porto Alegre, RS", True    # digitado antes, sem resposta do localizador
    client.post(f"/api/jobs/{jid}/regeocode")
    assert s.status == "ok" and s.apart is False


def test_endereco_vazio_nao_localiza_uma_nao_lida(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    _patch(jid, _nao_lida(jid), 400, address="   ")
    assert _tally(jid)["unread"] == 1


def test_corrigir_nao_lida_nao_grava_chave_vazia_na_memoria(monkeypatch):
    addrmemory.set_enabled(True)
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    _patch(jid, _nao_lida(jid), coords="-30.03, -51.20")
    assert addrmemory.count() == 0


def test_conta_fecha_depois_do_calculo(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    job = jobs.get(jid)
    _solve(jid, [], drivers=[{"label": "Ana"}])
    ok = [s for s in job.stops if s.status == "ok"]
    assert job.routed == {s.id: (s.lat, s.lon) for s in ok}
    t = _tally(jid)
    assert (t["calculated"], t["routes"], t["late"], t["out"], t["unread"]) == (True, 2, 0, 0, 1)
    n = _nao_lida(jid)
    _patch(jid, n, coords="-30.04, -51.20")
    assert (_tally(jid)["routes"], _tally(jid)["late"]) == (2, 1)          # localizada depois do cálculo
    _patch(jid, ok[0].id, discard=True)
    assert (_tally(jid)["routes"], _tally(jid)["out"]) == (1, 1)
    _patch(jid, ok[0].id, restore=True)
    assert (_tally(jid)["routes"], _tally(jid)["out"]) == (2, 0)         # desfazer devolve à rota
    _patch(jid, ok[0].id, risk="excluir")
    assert (_tally(jid)["routes"], _tally(jid)["out"]) == (1, 1)
    _solve(jid, [], drivers=[{"label": "Ana"}])
    t = _tally(jid)
    assert (t["routes"], t["late"], t["out"], t["unread"]) == (2, 0, 1, 0)


def test_conta_fecha_com_entrega_ainda_sendo_localizada(monkeypatch):
    jid = _enviar(monkeypatch, PAGES)
    jobs.get(jid).stops[0].status = "pendente"      # estado de passagem, durante a consulta ao mapa
    assert _tally(jid)["out"] == 1


def test_relatorio_guarda_repetidas_e_em_branco(monkeypatch):
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _d: [*PAGES[:2], "", *PAGES[:2]])
    monkeypatch.setattr(ex, "_image_pages", lambda _d, _c: set())
    stops, rep = ex.extract("int.pdf", b"%PDF", force_llm=False)
    assert (len(stops), rep.duplicates, rep.blank_pages, rep.rows_read) == (1, 1, 1, 2)


def test_bytes_que_nao_abrem_contam_como_pagina_com_imagem(monkeypatch):
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _d: [*PAGES[:2], ""])
    stops, rep = ex.extract("int.pdf", b"%PDF", force_llm=False)
    assert rep.blank_pages == 0 and [s.pages for s in stops if s.unread] == [[2]]
    assert models.pending_unread(stops[1]) and not models.pending_unread(stops[0])


def _pdf_com_imagens():
    """Página 0 em branco, 1 com imagem nos recursos, 2 com imagem embutida no conteúdo."""
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(width=200, height=200)
    img = DecodedStreamObject()
    img.set_data(b"\x00")
    img.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1), NameObject("/Height"): NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8)})
    w.pages[1][NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): w._add_object(img)})})
    inline = DecodedStreamObject()
    inline.set_data(b"q 100 0 0 100 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q")
    w.pages[2][NameObject("/Contents")] = w._add_object(inline)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


@pytest.mark.parametrize("candidates, found", [([0, 1, 2], {1, 2}), ([0], set()), ([7], {7})])
def test_paginas_sem_texto_com_imagem(candidates, found):
    assert ex._image_pages(_pdf_com_imagens(), candidates) == found


def _calculado(monkeypatch, pages):
    jid = _enviar(monkeypatch, pages)
    _solve(jid, [], drivers=[{"label": "Ana"}])
    return jid


def _pdf(jid, q=""):
    return client.get(f"/api/jobs/{jid}/paginas.pdf{q}")


def _trava(jid):
    return client.get(f"/api/jobs/{jid}").json()["print_block"]


def test_pdf_das_rotas_trava_ate_resolver_separar_ou_descartar(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA)
    s = _nao_lida(jid)
    assert _trava(jid) == {"reason": "nao_lidas", "n": 1}
    for q in ("", "?driver=0", "?numerar=0", "?driver=0&numerar=0"):
        r = _pdf(jid, q)
        assert r.status_code == 409 and "1 intimação não lida" in r.json()["detail"], q
    assert _pdf(jid, "?fora=1").status_code == _pdf(jid, f"?stop={s}").status_code == 200
    _patch(jid, s, apart=True)
    assert _pdf(jid).status_code == 200 and _trava(jid) is None
    _patch(jid, s, apart=False)
    assert _pdf(jid).status_code == 409
    _patch(jid, s, discard=True)
    assert _pdf(jid).status_code == 200


def test_lista_mudada_depois_do_calculo_trava_e_desfazer_libera(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA)
    s = _nao_lida(jid)
    _patch(jid, s, coords="-30.0400, -51.2000")
    assert _tally(jid)["late"] == 1 and "recalcule" in _pdf(jid).json()["detail"].lower()
    assert _trava(jid) == {"reason": "lista_mudou", "n": 1}
    _patch(jid, s, discard=True)
    assert _pdf(jid).status_code == 200
    _patch(jid, s, restore=True)
    _patch(jid, s, coords="-30.0400, -51.2000")
    _solve(jid, [], drivers=[{"label": "Ana"}])      # recalcular também libera
    assert _pdf(jid).status_code == 200


def test_descartar_entrega_ja_na_rota_trava(monkeypatch):
    jid = _calculado(monkeypatch, PAGES)
    _patch(jid, 0, discard=True)
    assert _pdf(jid).status_code == 409


def test_entrega_que_voltou_igual_ao_calculado_libera(monkeypatch):
    jid = _calculado(monkeypatch, PAGES)
    s = jobs.get(jid).stops[0]
    onde = f"{s.lat}, {s.lon}"
    _patch(jid, 0, coords="-30.0500, -51.2100")           # mudou de lugar
    assert _trava(jid) == {"reason": "lista_mudou", "n": 1}
    _patch(jid, 0, coords=onde)
    assert _trava(jid) is None and _pdf(jid).status_code == 200


def test_nao_lida_vem_antes_de_lista_mudada(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA)
    lida = next(s.id for s in jobs.get(jid).stops if not s.unread)
    _patch(jid, lida, discard=True)
    assert _trava(jid) == {"reason": "nao_lidas", "n": 1}


def test_fora_tem_grupo_nao_lidas(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    _patch(jid, 0, discard=True)
    left = client.get(f"/api/jobs/{jid}").json()["left_out"]
    assert (left["descartado"], left["revisar"], left["nao_lidas"]) == (1, 0, 1)
    for apart in (False, True):                          # "Vai separada" continua no grupo
        _patch(jid, _nao_lida(jid), apart=apart)
        textos = [p.extract_text() for p in PdfReader(io.BytesIO(_pdf(jid, "?fora=1").content)).pages]
        assert [t for t in textos if "(" in t] == ["DESCARTADAS (1)", "NÃO LIDAS (1)"]


def _textos_de_fora(jid):
    return [p.extract_text() for p in PdfReader(io.BytesIO(_pdf(jid, "?fora=1").content)).pages]


def test_nao_lidas_sozinhas_saem_com_folha_separadora(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    textos = _textos_de_fora(jid)
    assert "NÃO LIDAS (1)" in textos[0] and len(textos) == 4      # a folha, o verso e as duas páginas da intimação


def test_descartadas_sozinhas_continuam_sem_folha_separadora(monkeypatch):
    jid = _enviar(monkeypatch, PAGES)
    _patch(jid, 0, discard=True)
    textos = _textos_de_fora(jid)
    assert textos and not any("DESCARTADAS" in t for t in textos)


def test_desfazer_descarte_devolve_a_entrega_a_rota_e_libera(monkeypatch):
    jid = _calculado(monkeypatch, PAGES)
    s = jobs.get(jid).stops[0]
    antes = s.public()
    _patch(jid, 0, discard=True)
    _patch(jid, 0, discard=True)                        # descartar duas vezes não perde o estado anterior
    assert _pdf(jid).status_code == 409
    assert _patch(jid, 0, restore=True) == antes and antes["status"] == "ok"
    assert _pdf(jid).status_code == 200


def test_desfazer_descarte_de_nao_lida_volta_para_a_revisao_com_o_motivo(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA)
    n = _nao_lida(jid)
    antes = jobs.get(jid).stops[n].public()
    _patch(jid, n, discard=True)
    assert _patch(jid, n, restore=True) == antes
    assert antes["reason"] == "não lida: veja a página e digite o endereço"
    assert _trava(jid) == {"reason": "nao_lidas", "n": 1} and _pdf(jid).status_code == 409
    _patch(jid, n, apart=True)                          # "Vai separada" também volta
    _patch(jid, n, discard=True)
    assert _patch(jid, n, restore=True)["apart"] is True


@pytest.mark.parametrize("escolha, situacao", [("excluir", "risco"), ("incluir", "ok")])
def test_desfazer_descarte_mantem_a_decisao_de_risco(monkeypatch, escolha, situacao):
    jid = _enviar(monkeypatch, PAGES)
    antes = _patch(jid, 0, risk=escolha)
    _patch(jid, 0, discard=True)
    assert _patch(jid, 0, restore=True) == antes and antes["status"] == situacao


def test_desfazer_descarte_confere_a_zona_de_risco_de_hoje(monkeypatch):
    jid = _enviar(monkeypatch, PAGES)
    s = jobs.get(jid).stops[0]
    area = [(s.lat - .01, s.lon - .01), (s.lat - .01, s.lon + .01), (s.lat + .01, s.lon + .01), (s.lat + .01, s.lon - .01)]
    zonas = [riskzones.RiskZone(name="Exemplo", poly=area)]
    monkeypatch.setattr(riskzones, "in_force", lambda *a, **k: zonas)
    _patch(jid, 0, discard=True)
    assert _patch(jid, 0, restore=True)["status"] == "risco"     # a zona passou a valer enquanto estava descartada
    _patch(jid, 0, discard=True)
    zonas.clear()                                                # e deixou de valer
    volta = _patch(jid, 0, restore=True)
    assert (volta["status"], volta["risk"], volta["reason"]) == ("ok", "", "")


def test_restaurar_sem_descarte_manda_para_a_revisao(monkeypatch):
    jid = _enviar(monkeypatch, PAGES)
    volta = _patch(jid, 0, restore=True)
    assert (volta["status"], volta["reason"]) == ("revisar", "restaurada: corrija o endereço ou use coordenadas")


# ------------------------------------------------------------------ páginas em branco

BARRAS = b"0 g 100 100 2 60 re f 104 100 4 60 re f"


def _pdf_desenhado(contents, resources=None):
    """Uma página por conteúdo (b"" = vazia de verdade)."""
    w = PdfWriter()
    for data in contents:
        p = w.add_blank_page(width=600, height=800)
        if data:
            s = DecodedStreamObject()
            s.set_data(data)
            p[NameObject("/Contents")] = w._add_object(s)
        if resources is not None:
            p[NameObject("/Resources")] = resources
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _ler(monkeypatch, data, texts):
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _d: texts)
    return ex.extract("int.pdf", data, force_llm=False)


def test_pagina_so_com_desenho_nao_e_em_branco(monkeypatch):
    texts = [PAGES[0], "", *PAGES[2:4], ""]
    stops, rep = _ler(monkeypatch, _pdf_desenhado([BARRAS] * 5), texts)
    assert [(s.pages, s.unread) for s in stops] == [([0, 1], False), ([2, 3], False), ([4], True)]
    assert rep.blank_pages == 0 and not any("em branco" in n for n in rep.notes)


def test_pagina_com_objeto_quebrado_nao_e_em_branco(monkeypatch):
    quebrado = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/X0"): NumberObject(7)})})
    stops, rep = _ler(monkeypatch, _pdf_desenhado([b"/X0 Do"] * 3, quebrado), [*PAGES[:2], ""])
    assert rep.blank_pages == 0 and [s.pages for s in stops if s.unread] == [[2]]


def test_so_as_paginas_sem_texto_sao_examinadas(monkeypatch):
    vistas = []
    monkeypatch.setattr(ex.pageink, "boxes", lambda page: vistas.append(page.page_number) or [])
    _ler(monkeypatch, _pdf_desenhado([b""] * 5), [*PAGES[:2], "", *PAGES[2:4]])
    assert vistas == [2]


@pytest.mark.parametrize("brancas, nota", [
    (1, "1 página em branco (p. 3)."),
    (3, "3 páginas em branco (p. 3, 4, 5)."),
    (31, "31 páginas em branco (p. " + ", ".join(str(n) for n in range(3, 33)) + "…)."),
])
def test_relatorio_diz_quais_paginas_estao_em_branco(monkeypatch, brancas, nota):
    _, rep = _ler(monkeypatch, _pdf_desenhado([b""] * (brancas + 2)), [*PAGES[:2], *[""] * brancas])
    assert rep.blank_pages == brancas and nota in rep.notes


def test_paginas_em_branco_com_dois_pdfs_dizem_o_arquivo(monkeypatch):
    a, b = _blank_pdf(3, 100), _blank_pdf(2, 300)
    jid = _enviar_arquivos(monkeypatch, [("a.pdf", a, "application/pdf"), ("b.pdf", b, "application/pdf")],
                           {a: [*PAGES[:2], ""], b: PAGES[2:4]})
    notes = client.get(f"/api/jobs/{jid}").json()["report"]["notes"]
    assert [n for n in notes if "em branco" in n] == ["a.pdf: 1 página em branco (p. 3)."]


# ------------------------------------------------------------------ recálculo no meio de um pedido

def _recalcula_depois_da_primeira_leitura(jid):
    """O resultado some logo depois de ser lido uma vez, como quando um recálculo começa no meio do pedido."""
    job = jobs.get(jid)
    guardado, lido = job.result, []

    class Recalculando(jobs.Job):
        @property
        def result(self):
            lido.append(1)
            return guardado if len(lido) == 1 else None

        @result.setter
        def result(self, _valor):
            pass

    job.__class__ = Recalculando


@pytest.mark.parametrize("metodo, rota, corpo, esperado", [
    ("GET", "paginas.pdf", None, 409),            # não dá para saber se o que seria impresso ainda vale
    ("GET", "export.csv", None, 200),
    ("GET", "result", None, 200),
    ("POST", "km", {}, 200),
    ("POST", "quem", {"driver": 0, "name": "Ana"}, 400),      # a rota já tem entregador na lista
    ("POST", "move", {"stop": 0, "to": 1}, 409),
])
def test_recalculo_no_meio_do_pedido_nao_da_erro_interno(monkeypatch, tmp_path, metodo, rota, corpo, esperado):
    monkeypatch.setattr(main.kmlog, "PATH", tmp_path / "km.json")
    jid = _calculado(monkeypatch, PAGES)
    _recalcula_depois_da_primeira_leitura(jid)
    r = client.request(metodo, f"/api/jobs/{jid}/{rota}", json=corpo)
    assert r.status_code == esperado, r.text
    if rota == "result":
        assert r.json()["drivers"]


def test_recalculo_durante_a_conferencia_da_trava_nao_imprime(monkeypatch):
    jid = _calculado(monkeypatch, PAGES)

    def confere(job):
        job.result = None
    monkeypatch.setattr(main, "_print_block", confere)
    r = _pdf(jid)
    assert r.status_code == 409 and r.json()["detail"] == "Resultado ainda não disponível."
