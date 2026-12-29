"""Limite de envio e PDF com as intimações que ficaram de fora das rotas (descartadas e sem resolver)."""
import io

from pypdf import PdfReader

from app import extract as ex
from app import jobs, main
from test_intimacoes import _intimacao
from test_multi_files import _blank_pdf, _csv, _send, _wait, client


def test_limites_de_envio():
    assert main.MAX_UPLOAD == 500 * 1024 * 1024
    assert main.MAX_UPLOAD_TOTAL == 2 * 1024 * 1024 * 1024


def test_arquivo_acima_do_limite_diz_qual_e_o_limite(monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD", 1024 * 1024)
    r = client.post("/api/upload", files=[("file", ("grande.csv", b"x" * (1024 * 1024 + 1), "text/csv"))])
    assert r.status_code == 413 and "limite de 1 MB por arquivo" in r.json()["detail"]


def test_envio_acima_do_total_diz_qual_e_o_limite(monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_TOTAL", 1024 * 1024)
    half = b"x" * (600 * 1024)
    r = client.post("/api/upload", files=[("file", ("a.csv", half, "text/csv")), ("file", ("b.csv", half, "text/csv"))])
    assert r.status_code == 413 and "limite de 1 MB" in r.json()["detail"]


def _job(monkeypatch):
    pages = {}
    files = []
    for n, (letter, street, base) in enumerate([("A", "RUA DOS ANDRADAS 100", 100), ("B", "AVENIDA IPIRANGA 200", 300),
                                                 ("C", "RUA RIACHUELO 300", 500)]):
        pdf = _blank_pdf(2, base)
        pages[pdf] = _intimacao(f"PESSOA {letter}", "CPF 000.000.000-00",
                                f"{street}   - CENTRO  - CEP 90020-000 - PORTO ALEGRE/RS", f"{letter * 2}000000000001BR")
        files.append((f"{letter}.pdf", pdf, "application/pdf"))
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda data: pages[data])
    jid = _send(*files)
    assert _wait(jid)["total"] == 3
    for s in jobs.get(jid).stops:
        s.status = "ok"
    return jid


def test_pdf_de_fora_traz_descartadas_e_sem_resolver(monkeypatch):
    jid = _job(monkeypatch)
    stops = jobs.get(jid).stops
    assert client.patch(f"/api/jobs/{jid}/stops/{stops[0].id}", json={"discard": True}).status_code == 200
    stops[2].status = "revisar"
    assert client.get(f"/api/jobs/{jid}").json()["left_out"] == {"descartado": 1, "risco": 0, "revisar": 1, "nao_lidas": 0, "sem_pdf": 0}
    r = client.get(f"/api/jobs/{jid}/paginas.pdf?fora=1")
    assert r.status_code == 200 and "intimacoes-de-fora.pdf" in r.headers["content-disposition"]
    pages = PdfReader(io.BytesIO(r.content)).pages      # uma folha separadora, com verso, antes de cada grupo
    assert [int(p.mediabox.width) for p in pages] == [595, 595, 100, 101, 595, 595, 500, 501]
    assert "DESCARTADAS (1)" in pages[0].extract_text() and "SEM RESOLVER (1)" in pages[4].extract_text()


def test_um_grupo_so_sai_sem_folha_separadora(monkeypatch):
    jid = _job(monkeypatch)
    jobs.get(jid).stops[1].status = "descartado"
    r = client.get(f"/api/jobs/{jid}/paginas.pdf?fora=1")
    assert [int(p.mediabox.width) for p in PdfReader(io.BytesIO(r.content)).pages] == [300, 301]


def test_descartadas_vem_com_nome_para_poder_devolver(monkeypatch):
    jid = _job(monkeypatch)
    s = jobs.get(jid).stops[0]
    client.patch(f"/api/jobs/{jid}/stops/{s.id}", json={"discard": True})
    assert [d["id"] for d in client.get(f"/api/jobs/{jid}").json()["discarded"]] == [s.id]
    client.patch(f"/api/jobs/{jid}/stops/{s.id}", json={"restore": True})
    assert client.get(f"/api/jobs/{jid}").json()["discarded"] == []


def test_sem_nada_de_fora_nao_ha_pdf(monkeypatch):
    jid = _job(monkeypatch)
    assert client.get(f"/api/jobs/{jid}").json()["left_out"] == {"descartado": 0, "risco": 0, "revisar": 0, "nao_lidas": 0, "sem_pdf": 0}
    assert client.get(f"/api/jobs/{jid}/paginas.pdf?fora=1").status_code == 404


def test_planilha_nao_conta_paginas_de_fora():
    jid = _send(("a.csv", _csv("Rua dos Andradas, 100;Ana;A1"), "text/csv"))
    _wait(jid)
    jobs.get(jid).stops[0].status = "descartado"
    assert client.get(f"/api/jobs/{jid}").json()["left_out"] == {"descartado": 0, "risco": 0, "revisar": 0, "nao_lidas": 0, "sem_pdf": 1}
