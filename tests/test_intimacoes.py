"""Intimações de protesto em PDF. Textos fictícios no mesmo leiaute do arquivo real (duas páginas por intimação)."""
import pytest

from app import extract as ex
from app import intimacoes


def _intimacao(nome, doc, endereco, protocolo, quebra=""):
    capa = (
        "3º TABELIONATO DE PROTESTOS\n"
        "Valor do Título\nR$ 304,16\n"
        f"{nome}  {doc}Pagador:\n"
        "PROTOCOLO\n5854911 - 16/11/2026\n"
        f"DEVEDOR/RESPONSÁVEL: {nome}\n"
        f"{doc}\n"
        f"{endereco}\n"
        f"{quebra}{protocolo}\n"
        "APRESENTANTE: BANCO FICTICIO\nCNPJ 00.000.000/0001-00\n"
        "RUA DO APRESENTANTE, 1 - - PORTO ALEGRE - RS - CEP: 90000-000\n"
    )
    ar = f"{nome}\nAVISO DE RECEBIMENTOAR\nDESTINATÁRIO {doc}\n{protocolo}\nPROTOCOLO: 5854911-16/11/2026\n"
    return [capa, ar]


PAGES = (
    _intimacao("FULANA DE TAL COMERCIO LTDA", "CNPJ 00.000.000/0001-91",
               "RUALUIGI SANTAGADA80   - MARIO QUINTA  - CEP 91250-121 - PORTO ALEGRE/RS", "AB000000000001BR")
    + _intimacao("BELTRANO DA SILVA", "CPF 000.000.000-00",
                 "RUA COR APARICIO BORGES 693   - PARTENON  - CEP 91510-115 - PORTO", "AB000000000002BR",
                 quebra="ALEGRE/RS\n")
    + _intimacao("12.345.678 CICLANO SOUZA", "CNPJ 12.345.678/0001-00",
                 "AVENIDA AVENIDA DOUTOR NILO PECANHA N. 3245 SALA 401   - VILA JARDIM  - CEP 91330-", "AB000000000003BR",
                 quebra="001 - PORTO ALEGRE/RS\n")
)


def test_reconhece_o_modelo():
    assert intimacoes.is_intimacao(PAGES)
    assert not intimacoes.is_intimacao(["Rua x, 10;João\n", "lista comum"])


def test_extrai_nome_endereco_e_protocolo():
    entries, failed = intimacoes.parse(PAGES)
    assert failed == 0 and len(entries) == 3
    a, b, c = entries
    assert (a.name, a.code) == ("FULANA DE TAL COMERCIO LTDA", "AB000000000001BR")
    assert a.address == "RUA LUIGI SANTAGADA, 80, MARIO QUINTA, PORTO ALEGRE/RS - CEP 91250-121"
    # cidade quebrada em duas linhas
    assert b.address == "RUA COR APARICIO BORGES, 693, PARTENON, PORTO ALEGRE/RS - CEP 91510-115"
    # CEP quebrado no meio, tipo repetido, "N." antes do número, raiz do CNPJ no nome do MEI
    assert c.name == "CICLANO SOUZA"
    assert c.address == "AVENIDA DOUTOR NILO PECANHA, 3245, VILA JARDIM, PORTO ALEGRE/RS - CEP 91330-001"
    assert c.complement == "SALA 401"


def test_nada_de_cpf_cnpj_ou_valor_na_saida():
    entries, _ = intimacoes.parse(PAGES)
    for e in entries:
        text = f"{e.name} {e.address} {e.code}"
        assert "CNPJ" not in text and "CPF" not in text and "R$" not in text and "000.000" not in text


def test_fix_street():
    assert intimacoes.fix_street("RUALUIGI SANTAGADA80") == "RUA LUIGI SANTAGADA, 80"
    assert intimacoes.fix_street("AVENIDA IPIRANGA 100") == "AVENIDA IPIRANGA, 100"   # não vira "AV ENIDA"
    assert intimacoes.fix_street("RUA 3 DE MAIO 100") == "RUA 3 DE MAIO, 100"           # número que é nome
    assert intimacoes.fix_street("NULL AV ASSIS BRASIL 6535 NULL") == "AV ASSIS BRASIL, 6535"
    assert intimacoes.fix_street("RUA CEL FEIJO NRO 52") == "RUA CEL FEIJO, 52"


def test_regras_de_limpeza_do_endereco():
    f = intimacoes.fix_street
    assert f("RUA ANITA GARIBALDI MONT SERRAT PORTO AL", "MONT SERRAT") == "RUA ANITA GARIBALDI"      # A
    assert f("RUA PADRE ALOIS KADES 210 PORTO ALEGRE") == "RUA PADRE ALOIS KADES, 210"                  # A
    assert f("AVENIDA DA CAVALHADA", "CAVALHADA") == "AVENIDA DA CAVALHADA"   # bairro com o nome da rua fica
    assert f("AVENIDA PLINIO BRASIL MILANO LADO PAR") == "AVENIDA PLINIO BRASIL MILANO"                 # D
    assert f("RUA SANTOS DUMONT SALA 1003 SALA 1004 15") == "RUA SANTOS DUMONT, 15"                     # E
    assert f("RGEN NETO71SALA 404 CXPST 203") == "R GEN NETO, 71"                                       # E
    assert f("A.J.RENNER 2185") == "A. J. RENNER, 2185"                                                 # F
    assert f("AV .JOSE BONIFACIO 95") == "AV JOSE BONIFACIO, 95"


def test_numero_que_e_parte_do_nome_nao_e_partido():
    f = intimacoes.fix_street
    assert f("RUA 31 DE FEVEREIRO 77") == "RUA 31 DE FEVEREIRO, 77"
    assert f("AV 45 DE AGOSTO 8123 SALA 73") == "AV 45 DE AGOSTO, 8123"
    assert f("RUA 31 DE FEVEREIRO") == "RUA 31 DE FEVEREIRO"
    (e,), _ = intimacoes.parse(_intimacao("FULANO", "CPF 000.000.000-00",
                               "RUA 31 DE FEVEREIRO 77   - CENTRO  - CEP 90000-000 - PORTO ALEGRE/RS", "AB000000000010BR"))
    assert e.address == "RUA 31 DE FEVEREIRO, 77, CENTRO, PORTO ALEGRE/RS - CEP 90000-000"
    assert e.query == ""   # não é via interna


@pytest.mark.parametrize("linha, compl", [
    ("AVENIDA DAS FLORES DE 7301 ATE 8457  -   - CENTRO", "DE 7301 ATE 8457"),
    ("AVENIDA DAS FLORES - ATE 6173 - LADO PA   - CENTRO", "ATE 6173 - LADO PA"),
    ("AVENIDA DAS FLORES DE 3 A 7457 LADO IMPAR   - CENTRO", "DE 3 A 7457 LADO IMPAR"),
])
def test_faixa_de_cep_nao_e_numero_da_casa(linha, compl):
    (e,), _ = intimacoes.parse(_intimacao("FULANO", "CPF 000.000.000-00",
                               linha + "  - CEP 90000-000 - PORTO ALEGRE/RS", "AB000000000011BR"))
    assert e.address == "AVENIDA DAS FLORES, CENTRO, PORTO ALEGRE/RS - CEP 90000-000"
    assert e.complement == compl


@pytest.mark.parametrize("resto, limpa", [
    ("8123", "RUA DAS FLORES, 8123"),
    (", 8123", "RUA DAS FLORES, 8123"),
    ("N 8123", "RUA DAS FLORES, 8123"),
    ("NRO 8123", "RUA DAS FLORES, 8123"),
    ("S/N", "RUA DAS FLORES S/N"),
    (", CASA AZUL", "RUA DAS FLORES, CASA AZUL"),
])
def test_faixa_seguida_do_numero(resto, limpa):
    sep = "" if resto.startswith(",") else " "
    assert intimacoes.fix_street(f"RUA DAS FLORES DE 3 A 7457{sep}{resto}") == limpa


def test_numero_de_porta_seguido_de_texto_fica():
    assert intimacoes.fix_street("RUA DAS FLORES 8123 ATE O FIM") == "RUA DAS FLORES, 8123 ATE O FIM"


@pytest.mark.parametrize("rua, limpa, compl", [
    ("AV DAS FLORES7183-LJS 70077008", "AV DAS FLORES, 7183", "LJS 70077008"),
    ("AV DAS FLORES 7264-BL87-", "AV DAS FLORES, 7264", "BL87"),
    ("RUA DAS FLORES 7345 SALAK7", "RUA DAS FLORES, 7345", "SALA K7"),
    ("RUA DAS FLORES8123 APT: 73", "RUA DAS FLORES, 8123", "APT: 73"),
    ("RUA DAS FLORES 8234 APT 8765 BLOCO AZUL", "RUA DAS FLORES, 8234", "APT 8765 BLOCO AZUL"),
    ("RUA DAS FLORES 7456 LOJA 83 E 84", "RUA DAS FLORES, 7456", "LOJA 83 E 84"),
])
def test_sobras_de_complemento(rua, limpa, compl):
    assert intimacoes._clean_street(rua)[:2] == (limpa, compl)


@pytest.mark.parametrize("bloco", [
    "BLOCO SOL NASCENTE", "BL DA FRENTE", "BLOCO TORRE 2", "BL SALA 2", "BL NORTE/SUL",
])
def test_nome_de_bloco_que_nao_fecha_o_trecho_nao_e_cortado(bloco):
    rua, compl, _ = intimacoes._clean_street(f"RUA DAS FLORES 8234 APTO 73 {bloco}")
    assert compl.startswith("APTO 73")
    # "SALA 2" é complemento numerado e sai como antes; o resto fica inteiro
    esperado = "BL" if bloco == "BL SALA 2" else bloco
    assert rua == f"RUA DAS FLORES, 8234 {esperado}"


@pytest.mark.parametrize("rua, limpa, compl", [
    ("RUA DAS FLORES 46 APTO 9 BL A-2", "RUA DAS FLORES, 46 BL A-2", "APTO 9"),          # nome de bloco com traço
    ("RUA DAS FLORES, ATE 997, 46", "RUA DAS FLORES, 46", "ATE 997"),                    # sem vírgula dobrada
])
def test_limpeza_nao_deixa_pedacos(rua, limpa, compl):
    assert intimacoes._clean_street(rua)[:2] == (limpa, compl)


def test_via_interna_busca_pela_via_de_acesso():
    pages = _intimacao("FULANO", "CPF 000.000.000-00",
                       "RUA DO LAGO 20 PROTASIO 12000   - VERDES CAMPOS  - CEP 91260-000 - PORTO ALEGRE/RS",
                       "AB000000000009BR")
    (e,), _ = intimacoes.parse(pages)
    assert e.address == "RUA DO LAGO, 20 PROTASIO 12000, VERDES CAMPOS, PORTO ALEGRE/RS - CEP 91260-000"
    assert e.query == "PROTASIO, 12000, VERDES CAMPOS, PORTO ALEGRE/RS"
    stops = ex._to_stops([e], ex.ExtractReport())
    assert stops[0].query.startswith("PROTASIO, 12000") and stops[0].public()["pages"] == [1, 2]


def test_extract_usa_o_leitor_de_intimacoes(monkeypatch):
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _data: PAGES)
    stops, rep = ex.extract("intimacoes.pdf", b"%PDF", force_llm=False)
    assert rep.method == "intimação de protesto" and len(stops) == 3
    assert [s.code for s in stops] == ["AB000000000001BR", "AB000000000002BR", "AB000000000003BR"]
    # a busca vai sem complemento e sem CEP; "COR" vira "coronel" no geocodificador
    assert stops[1].query == "RUA COR APARICIO BORGES, 693, PARTENON, PORTO ALEGRE/RS"
    assert stops[2].query == "AVENIDA DOUTOR NILO PECANHA, 3245, VILA JARDIM, PORTO ALEGRE/RS"
    assert all(s.status == "pendente" for s in stops)


def test_cada_intimacao_guarda_suas_paginas():
    entries, _ = intimacoes.parse(PAGES)
    assert [e.pages for e in entries] == [[0, 1], [2, 3], [4, 5]]


def _blank_pdf(n):
    """PDF de n páginas em branco; a largura de cada uma (100 + i) identifica a página de origem."""
    import io

    from pypdf import PdfWriter

    w = PdfWriter()
    for i in range(n):
        w.add_blank_page(width=100 + i, height=200)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def test_pdf_de_cada_entregador_tem_as_paginas_das_entregas_dele(monkeypatch):
    import io
    import time

    from fastapi.testclient import TestClient
    from pypdf import PdfReader

    from app.main import app

    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _data: PAGES)
    client = TestClient(app)
    jid = client.post("/api/upload", files={"file": ("int.pdf", _blank_pdf(len(PAGES)), "application/pdf")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("revisao", "erro"):
            break
        time.sleep(0.1)
    client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}, {"label": "B"}], "time_limit": 5})
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    res = client.get(f"/api/jobs/{jid}/result").json()
    assert res["has_pages"] is True

    def widths(url):
        r = client.get(url)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        return [int(p.mediabox.width) - 100 for p in PdfReader(io.BytesIO(r.content)).pages]

    code_pages = {"AB000000000001BR": [0, 1], "AB000000000002BR": [2, 3], "AB000000000003BR": [4, 5]}
    every, packs = [], []
    for d in res["drivers"]:
        expected = [p for s in d["stops"] for x in s["deliveries"] for p in code_pages[x["code"]]]
        every += expected
        if expected:
            expected = [495, 495, *expected]      # a capa e o verso dela (595 de largura) antes de cada rota
            packs += expected
            assert widths(f"/api/jobs/{jid}/paginas.pdf?driver={d['index']}") == expected   # na ordem da rota
    assert sorted(every) == list(range(6))
    assert widths(f"/api/jobs/{jid}/paginas.pdf") == packs                                 # todos, rota após rota

    # lista que não veio de PDF de intimações: sem o botão e sem o PDF
    csv = "ENDEREÇO;NOME;COD_RASTREIO\nRua dos Andradas, 100;Ana;B1\n".encode()
    jid2 = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(50):
        if client.get(f"/api/jobs/{jid2}").json()["state"] in ("revisao", "erro"):
            break
        time.sleep(0.1)
    client.post(f"/api/jobs/{jid2}/solve", json={"depot": {"address": ""}, "drivers": [{"label": "A"}], "time_limit": 5})
    for _ in range(100):
        if client.get(f"/api/jobs/{jid2}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    assert client.get(f"/api/jobs/{jid2}/result").json()["has_pages"] is False
    assert client.get(f"/api/jobs/{jid2}/paginas.pdf").status_code == 404


def test_cor_e_coronel():
    from app.streetnames import words

    assert words("Rua Cor Aparicio Borges") == ["rua", "coronel", "aparicio", "borges"]


def _donos(s):
    return sorted(p for g in [*(e.pages for e in s.entries), *(u.pages for u in s.unread), s.blank] for p in g)


def test_rotulo_alterado_vira_nao_lida_e_nao_entra_no_maco_da_anterior():
    pages = [t.replace("DEVEDOR/RESPONSÁVEL", "SACADO") if i == 2 else t for i, t in enumerate(PAGES)]
    s = intimacoes.split(pages)
    assert [e.pages for e in s.entries] == [[0, 1], [4, 5]]
    assert [(u.pages, u.code) for u in s.unread] == [([2, 3], "AB000000000002BR")]
    assert _donos(s) == list(range(6))


def test_primeira_alterada_nao_impede_reconhecer_o_modelo():
    pages = [PAGES[0].replace("DEVEDOR/RESPONSÁVEL", "SACADO"), *PAGES[1:]]
    assert intimacoes.is_intimacao(pages)
    assert intimacoes.split(pages).unread[0].pages == [0, 1]


def test_pagina_extra_so_segue_com_o_mesmo_codigo():
    com = intimacoes.split([*PAGES[:2], *["anexo AB000000000001BR"] * 4, *PAGES[2:]])
    assert com.entries[0].pages == [0, 1, 2, 3, 4, 5] and not com.unread
    sem = intimacoes.split([*PAGES[:2], *["anexo"] * 4, *PAGES[2:]])
    assert sem.entries[0].pages == [0, 1] and [u.pages for u in sem.unread] == [[2, 3], [4, 5]]
    assert _donos(sem) == list(range(10))


def test_sem_endereco_e_nao_lida_com_todas_as_paginas():
    s = intimacoes.split(["DEVEDOR/RESPONSÁVEL: FULANO", "AR AB000000000009BR", *PAGES[:2]])
    assert [(u.pages, u.code) for u in s.unread] == [([0, 1], "AB000000000009BR")]


def test_em_branco_e_so_sem_texto_e_sem_imagem():
    pages = [*PAGES[:2], "", "", *PAGES[2:4]]
    s = intimacoes.split(pages, images={3})
    assert s.blank == [2] and [u.pages for u in s.unread] == [[3]]
    assert _donos(s) == list(range(6))


def test_folha_digitalizada_logo_apos_a_capa_e_da_intimacao():
    # a em branco no meio não ocupa o lugar de "página seguinte"
    s = intimacoes.split([PAGES[0], "", "", *PAGES[2:4]], images={2})
    assert [e.pages for e in s.entries] == [[0, 2], [3, 4]] and s.blank == [1] and not s.unread


def test_pagina_seguinte_com_outro_codigo_nao_e_da_intimacao():
    s = intimacoes.split([PAGES[0], PAGES[3]])
    assert [e.pages for e in s.entries] == [[0]]
    assert [(u.pages, u.code) for u in s.unread] == [([1], "AB000000000002BR")]


def test_parse_conta_as_nao_lidas():
    entries, failed = intimacoes.parse([*PAGES[:2], "anexo", "anexo"])
    assert len(entries) == 1 and failed == 1
