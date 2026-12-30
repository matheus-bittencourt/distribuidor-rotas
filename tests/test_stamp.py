"""Código da rota no envelope: ao lado do rótulo DESTINATÁRIO (bloco impresso de cabeça para baixo), sem cobrir nada.
PDFs fictícios, gerados aqui no mesmo leiaute."""
import importlib.util
import io
import sys

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, ContentStream, DecodedStreamObject, DictionaryObject, FloatObject, NameObject,
                           NumberObject)

from app import extract as ex
from app import main, pageink, stamp
from app.models import Stop
from test_intimacoes import PAGES
from test_multi_files import _send, _wait
from test_pedestrian import INSIDE, OUTSIDE, _job_with
from test_pageink import _dict, formulario, imagem, moldura, stream, xobjects
from test_zone_groups import LESTE, NORTE, _solve

client = TestClient(main.app)
BLOCO = [("DESTINATÁRIO", 361.5), ("EMPRESA FICTICIA DE TESTE LTDA", 380.9), ("RUA EXEMPLO DOS TESTES 100   - BAIRRO MODELO", 391.2),
         ("PORTO ALEGRE - RS CEP: 90000-000", 401.6)]


def pdf(pages):
    """pages: lista de páginas, cada uma uma lista de (texto, x, y, de_cabeça_para_baixo)."""
    w = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    for runs in pages:
        p = w.add_blank_page(595.27, 847.56)
        p[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        data = b""
        for text, x, y, rot in runs:
            m = b"-1 0 0 -1" if rot else b"1 0 0 1"
            data += b"BT /F1 9 Tf %s %.2f %.2f Tm (%s) Tj ET\n" % (m, x, y, text.encode("cp1252"))
        s = DecodedStreamObject()
        s.set_data(data)
        p[NameObject("/Contents")] = w._add_object(s)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


AR = [(t, 542.8, y, True) for t, y in BLOCO]
FRENTE = [("DEVEDOR/RESPONSAVEL: FICTICIO", 45, 717, False)]


def runs(data, page=0):
    return stamp.text_runs(PdfReader(io.BytesIO(data)).pages[page])


def stamped(data, route="B", seq="3/24"):
    w = PdfWriter()
    p = w.add_page(PdfReader(io.BytesIO(data)).pages[0])
    slot = stamp.find_slot(p)
    assert slot is not None and stamp.apply(p, slot, route, seq)
    buf = io.BytesIO()
    w.write(buf)
    return slot, buf.getvalue()


def test_carimba_ao_lado_do_rotulo_girado_e_sem_perder_texto():
    base = pdf([AR])
    slot, out = stamped(base)
    after = runs(out)
    new = [r for r in after if "3/24" in r.text]
    assert len(new) == 1 and new[0].flipped and new[0].text == "ROTA B  3/24"
    assert new[0].y == pytest.approx(361.5, abs=0.1)
    label = next(r for r in after if r.text.startswith("DESTINAT"))
    block = min(r.box[0] for r in runs(base))
    assert block - 1 <= new[0].box[0] and new[0].box[2] < label.box[0]       # dentro da largura do bloco, sem tocar o rótulo
    assert [r.text for r in runs(base)] == [r.text for r in after if "3/24" not in r.text]


def test_codigo_nunca_e_abreviado():
    for room in range(10, 130):
        fit = stamp._fit("ROTA AB", "3/24", room)
        assert fit is None or fit[0] in ("ROTA AB  3/24", "3/24")
    room = stamp._width("ROTA AB  3/24", stamp.MIN_SIZE) - 0.1     # um fio a menos do que o código pede
    assert stamp._fit("ROTA AB", "3/24", room) == ("3/24", stamp.MIN_SIZE)


def test_sem_bloco_ou_sem_espaco_nao_carimba():
    page = lambda rs: PdfReader(io.BytesIO(pdf([rs]))).pages[0]
    assert stamp.find_slot(page(FRENTE)) is None
    assert stamp.find_slot(page([("DESTINATARIO", 100, 227, False)])) is None                     # o do canhoto, em pé
    assert stamp.find_slot(page(AR + [("CARIMBO ANTIGO", 440, 361.5, True)])) is None             # espaço ocupado
    curto = [("DESTINATÁRIO", 542.8, 361.5, True), ("ANA", 542.8, 380.9, True), ("RUA A 1", 542.8, 391.2, True)]
    assert stamp.find_slot(page([(t, x, y, r) for t, x, y, r in curto])) is None                  # bloco estreito demais


# a área livre do número na página AR vai de x 303 a 459, y 353 a 365
BARRAS = b" ".join(b"%d 350 2 30 re f" % x for x in range(380, 460, 4))


def com(extra: bytes, **xobj):
    """A página AR com operadores acrescentados ao conteúdo (e XObjects nos recursos)."""
    w = PdfWriter()
    p = w.add_page(PdfReader(io.BytesIO(pdf([AR]))).pages[0])
    if xobj:
        p["/Resources"].get_object()[NameObject("/XObject")] = xobjects(
            **{k: w._add_object(v) for k, v in xobj.items()})["/XObject"]
    s = DecodedStreamObject()
    s.set_data(p["/Contents"].get_object().get_data() + extra + b"\n")
    p[NameObject("/Contents")] = w._add_object(s)
    p.escritor = w          # a página só guarda referência fraca a ele
    return p


def com_imagem(x, y, w, h):
    return com(b"q %d 0 0 %d %d %d cm /Im0 Do Q" % (w, h, x, y), Im0=imagem())


def com_formulario_com_imagem(x, y, w, h):
    f = formulario(b"q 1 0 0 1 0 0 cm /Im0 Do Q", matrix=(w, 0, 0, h, x, y), resources=xobjects(Im0=imagem()))
    return com(b"/Fm0 Do", Fm0=f)


@pytest.mark.parametrize("extra", [
    b"0 g " + BARRAS,
    b"q 1 0 0 1 100 0 cm 0 g 280 350 2 30 re f Q",         # deslocada por cm
    b"0 G 1 w 380 355 m 440 355 l S",                       # linha cruzando a área
])
def test_desenho_na_area_impede_o_carimbo(extra):
    assert stamp.find_slot(com(extra)) is None


@pytest.mark.parametrize("extra", [
    b"0 G 1 w 20 340 560 120 re S",                         # moldura em volta
    b"1 g 300 345 200 40 re f",                             # fundo branco
    b"0 g 380 600 2 30 re f",                               # barras em outro lugar
    b"0 g 380 350 2 30 re n",                               # caminho não pintado
])
def test_moldura_fundo_branco_e_desenho_longe_nao_impedem(extra):
    assert stamp.find_slot(com(extra)) is not None


def test_imagem_na_area_impede_tambem_dentro_de_formulario():
    assert stamp.find_slot(com_imagem(380, 350, 60, 30)) is None
    assert stamp.find_slot(com_formulario_com_imagem(380, 350, 60, 30)) is None
    assert stamp.find_slot(com_imagem(380, 600, 60, 30)) is not None
    assert stamp.find_slot(com_formulario_com_imagem(380, 600, 60, 30)) is not None


def test_anotacao_na_area_impede_o_carimbo():
    def anotada(y):
        p = com(b"")
        rect = ArrayObject([NumberObject(v) for v in (380, y, 440, y + 30)])
        a = DictionaryObject({NameObject("/Subtype"): NameObject("/Stamp"), NameObject("/Rect"): rect})
        p[NameObject("/Annots")] = ArrayObject([p.escritor._add_object(a)])
        return p

    assert stamp.find_slot(anotada(350)) is None
    assert stamp.find_slot(anotada(600)) is not None


def _explode(*_a, **_k):
    raise ValueError("conteúdo ilegível")


def test_conteudo_que_nao_da_para_ler_impede(monkeypatch):
    monkeypatch.setattr(pageink, "ContentStream", _explode)
    assert stamp.find_slot(com(b"")) is None


FONTE = _dict(Font=_dict(F1=_dict(Type=NameObject("/Font"), Subtype=NameObject("/Type1"),
                                  BaseFont=NameObject("/Helvetica"))))
TEXTO = b"BT /F1 9 Tf 1 0 0 1 0 0 Tm (8412 0937) Tj ET"


def texto_em_formulario(como, x, y):
    """O texto desenhado num formulário e levado até (x, y)."""
    pelo_cm = b"q 1 0 0 1 %d %d cm /Fm0 Do Q" % (x, y)
    if como == "matrix":
        return com(b"/Fm0 Do", Fm0=formulario(TEXTO, matrix=(1, 0, 0, 1, x, y), resources=FONTE))
    if como == "cm":
        return com(pelo_cm, Fm0=formulario(TEXTO, resources=FONTE))
    if como == "aninhado":
        dentro = formulario(TEXTO, matrix=(1, 0, 0, 1, 0, y), resources=FONTE)
        return com(b"/Fm0 Do", Fm0=formulario(b"/In Do", matrix=(1, 0, 0, 1, x, 0), resources=xobjects(In=dentro)))
    p = com(pelo_cm, Fm0=formulario(TEXTO))                 # sem recursos: usa a fonte da página (F1)
    return p


@pytest.mark.parametrize("como", ["matrix", "cm", "aninhado", "sem_recursos"])
def test_texto_de_formulario_e_visto_onde_aparece(como):
    perto, longe = texto_em_formulario(como, 380, 355), texto_em_formulario(como, 100, 600)
    run = next(r for r in stamp.text_runs(perto) if r.text.startswith("8412"))
    assert (run.x, run.y, run.size, run.flipped) == (380, 355, 9, False)
    assert stamp.find_slot(perto) is None
    assert stamp.find_slot(longe) is not None


@pytest.mark.parametrize("matrix, dentro", [
    ((1, 0, 0, 1, 0, 0), AR),
    ((-1, 0, 0, -1, 595, 847), [(t, 595 - x, 847 - y, False) for t, x, y, _ in AR]),     # em pé dentro, girado fora
])
def test_pagina_inteira_dentro_de_um_formulario_tem_o_mesmo_lugar(matrix, dentro):
    esperado = stamp.find_slot(PdfReader(io.BytesIO(pdf([AR]))).pages[0])
    w = PdfWriter()
    origem = w.add_page(PdfReader(io.BytesIO(pdf([dentro]))).pages[0])
    f = formulario(origem["/Contents"].get_object().get_data(), matrix=matrix, resources=origem["/Resources"])
    p = w.add_blank_page(595.27, 847.56)
    p[NameObject("/Resources")] = xobjects(Fm0=w._add_object(f))
    s = DecodedStreamObject()
    s.set_data(b"/Fm0 Do")
    p[NameObject("/Contents")] = w._add_object(s)
    achado = stamp.find_slot(p)
    assert achado is not None
    assert (achado.start, achado.end, achado.y) == pytest.approx((esperado.start, esperado.end, esperado.y))


def test_formulario_que_se_chama_sem_fim_impede():
    w = PdfWriter()
    p = w.add_page(PdfReader(io.BytesIO(pdf([AR]))).pages[0])
    f = formulario(b"/Eu Do " * 50)
    ref = w._add_object(f)
    f[NameObject("/Resources")] = xobjects(Eu=ref)
    p["/Resources"].get_object()[NameObject("/XObject")] = xobjects(Eu=ref)["/XObject"]
    s = DecodedStreamObject()
    s.set_data(p["/Contents"].get_object().get_data() + b"/Eu Do\n")
    p[NameObject("/Contents")] = w._add_object(s)
    assert stamp.find_slot(p) is None


def test_formularios_que_se_multiplicam_impedem_sem_travar():
    w = PdfWriter()
    p = w.add_page(PdfReader(io.BytesIO(pdf([AR]))).pages[0])
    ref = w._add_object(formulario(b"0 0 m"))
    for _ in range(6):                                 # 40 ^ 6 desenhos se alguém percorresse todos
        ref = w._add_object(formulario(b"/F Do " * 40, resources=xobjects(F=ref)))
    p["/Resources"].get_object()[NameObject("/XObject")] = xobjects(F=ref)["/XObject"]
    s = DecodedStreamObject()
    s.set_data(p["/Contents"].get_object().get_data() + b"/F Do\n")
    p[NameObject("/Contents")] = w._add_object(s)
    assert stamp.find_slot(p) is None


def operadores(page):
    return ContentStream(page["/Contents"].get_object(), page.pdf).operations


def bytes_das_imagens(page):
    return [x.get_object().get_data() for x in page["/Resources"]["/XObject"].values()]


def carimbada_com_barras_e_imagem_longe():
    antes = com(b"0 g 380 600 2 30 re f q 60 0 0 30 100 600 cm /Im0 Do Q", Im0=imagem())
    buf = io.BytesIO()
    antes.escritor.write(buf)
    _, out = stamped(buf.getvalue())
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0], PdfReader(io.BytesIO(out)).pages[0]


def test_carimbo_preserva_imagem_e_operadores_originais():
    antes, depois = carimbada_com_barras_e_imagem_longe()
    a, d = operadores(antes), operadores(depois)            # listas de (operandos, operador) do ContentStream
    assert any(d[i:i + len(a)] == a for i in range(len(d) - len(a) + 1))
    assert bytes_das_imagens(antes) == bytes_das_imagens(depois)


def _job_intimacoes(monkeypatch, pages_text):
    n = len(pages_text)
    data = pdf([AR if i % 2 else FRENTE for i in range(n)])
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda _d: pages_text)
    jid = client.post("/api/upload", files={"file": ("int.pdf", data, "application/pdf")}).json()["job_id"]
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] == "revisao":
            break
        __import__("time").sleep(0.1)
    for k, s in enumerate(main._job(jid).stops):
        s.lat, s.lon, s.status = -30.03 - k / 1000, -51.19, "ok"
    return jid


TUDO = [[-30.2, -51.3], [-30.2, -51.0], [-29.9, -51.0], [-29.9, -51.3]]


def _seqs(d):
    return [x["seq"] for s in d["stops"] for x in s["deliveries"]]


def test_numeracao_nas_rotas_no_pdf_e_no_csv(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    res = _solve(jid, [{"name": "Sul", "polygon": TUDO, "drivers": [0]}], drivers=[{"label": "Ana"}])
    d = res["drivers"][0]
    seqs = _seqs(d)
    total = d["deliveries"]
    assert d["route"] == "A" and seqs == [f"{i}/{total}" for i in range(1, total + 1)] and res["stamp_failed"] == []
    out = client.get(f"/api/jobs/{jid}/paginas.pdf?driver=0")
    assert 'filename="intimacoes-rota-A.pdf"' in out.headers["content-disposition"]
    pages = PdfReader(io.BytesIO(out.content)).pages
    assert "Quem leva: Ana" in pages[0].extract_text() and pages[1].extract_text() == ""     # capa e verso
    texts = [r.text for p in pages[2:] for r in stamp.text_runs(p)]
    assert [t for t in texts if t.startswith("ROTA ")] == [f"ROTA A  {s}" for s in seqs]
    assert not any("ANA" in t or "SUL" in t.upper() for t in texts if "/" in t)
    plain = client.get(f"/api/jobs/{jid}/paginas.pdf?driver=0&numerar=0").content
    assert not any(r.text.startswith("ROTA ") for p in PdfReader(io.BytesIO(plain)).pages[2:] for r in stamp.text_runs(p))
    csv = client.get(f"/api/jobs/{jid}/export.csv").text.splitlines()
    assert csv[0].endswith(";numero;rota") and csv[1].endswith(f";1/{total};A")


def test_pagina_sem_bloco_aparece_como_nao_carimbada(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    job = main._job(jid)
    job.sources[0] = pdf([FRENTE] * len(PAGES))
    res = _solve(jid, [], drivers=[{"label": "Ana"}])
    assert res["stamp_failed"] == [{"file": "", "pages": sorted(s.pages[0] + 1 for s in job.stops)}]


def test_nao_carimbadas_de_dois_pdfs_dizem_o_arquivo(monkeypatch):
    a, b = pdf([FRENTE] * 4), pdf([FRENTE] * 2)
    texts = {a: PAGES[:4], b: PAGES[4:]}
    monkeypatch.setattr(ex, "_read_pdf_pages", lambda data: texts[data])
    jid = _send(("a.pdf", a, "application/pdf"), ("b.pdf", b, "application/pdf"))
    _wait(jid)
    res = _solve(jid, [], drivers=[{"label": "Ana"}])
    assert res["stamp_failed"] == [{"file": "a.pdf", "pages": [1, 3]}, {"file": "b.pdf", "pages": [1]}]


def _cada_rota_conta_a_sua(drivers):
    for d in drivers:
        assert _seqs(d) == [f"{i}/{d['deliveries']}" for i in range(1, d["deliveries"] + 1)]


def _mover(jid, src, to):
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": src["stops"][0]["id"], "to": to, "preview": False})
    assert r.status_code == 200, r.text
    return client.get(f"/api/jobs/{jid}/result").json()["drivers"]


def test_mover_parada_renumera(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    res = _solve(jid, [], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    src = next(d for d in res["drivers"] if d["stops"])
    to = next(d["index"] for d in res["drivers"] if d["index"] != src["index"])
    after = _mover(jid, src, to)
    assert [d["route"] for d in after] == ["A", "B"]          # o código não muda com a parada
    _cada_rota_conta_a_sua(after)


def test_dois_entregadores_na_mesma_zona_contam_cada_um_o_seu(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    res = _solve(jid, [{"name": "Sul", "polygon": TUDO, "drivers": [0, 1]}], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    routes = res["drivers"]
    assert [d["route"] for d in routes] == ["A", "B"] and all(d["group"] == "Sul" for d in routes)
    _cada_rota_conta_a_sua(routes)
    src = next(d for d in routes if d["stops"])
    to = next(d["index"] for d in routes if d["index"] != src["index"])
    _cada_rota_conta_a_sua(_mover(jid, src, to))


def _com_livre_zona_pe_e_sem_entregador(monkeypatch):
    """Uma rota livre, uma de zona com entregador, uma de zona sem ninguém e a do Centro, a pé."""
    zonas = [{"name": "Leste", "polygon": LESTE, "drivers": [1]}, {"name": "Norte", "polygon": NORTE}]
    return _solve(_job_with(INSIDE + OUTSIDE), zonas, drivers=[{"label": "Ana"}, {"label": "Bia"}])


def test_codigo_e_contagem_em_todo_tipo_de_rota(monkeypatch):
    res = _com_livre_zona_pe_e_sem_entregador(monkeypatch)
    assert [(d["mode"], d["group"], d["unassigned"]) for d in res["drivers"]] == [
        ("moto", "", False), ("moto", "Leste", False), ("moto", "Norte", True), ("pe", "", False)]
    assert [d["route"] for d in res["drivers"]] == ["A", "B", "C", "D"]
    for d in res["drivers"]:
        assert _seqs(d) == [f"{i}/{d['deliveries']}" for i in range(1, d["deliveries"] + 1)]
        assert "stamp" not in d and "stamp_range" not in d


# ---------------------------------------------------------------- fontes em que o byte não é a letra
def _nome(v):
    return NameObject(f"/{v}")


def _para_unicode(mapa, largura):
    """CMap /ToUnicode: {código: letra}, com códigos de `largura` bytes."""
    pares = b"".join(b"<%0*X> <%s>\n" % (2 * largura, c, t.encode("utf-16-be").hex().encode()) for c, t in mapa.items())
    return stream(b"begincmap\n1 begincodespacerange\n<%s> <%s>\nendcodespacerange\n%d beginbfchar\n%sendbfchar\nendcmap\n"
                  % (b"00" * largura, b"FF" * largura, len(mapa), pares))


def _fonte_simples(w, mapa=None, diferencas=None):      # diferencas: [código, nomes..., código, nomes...]
    f = _dict(Type=_nome("Font"), Subtype=_nome("Type1"), BaseFont=_nome("ABCDEF+Helvetica"))
    if mapa:
        f[_nome("ToUnicode")] = w._add_object(_para_unicode(mapa, 1))
    if diferencas:
        f[_nome("Encoding")] = _dict(Type=_nome("Encoding"), BaseEncoding=_nome("WinAnsiEncoding"),
                                     Differences=ArrayObject([NumberObject(v) if isinstance(v, int) else _nome(v) for v in diferencas]))
    return f


def _fonte_identity(w, mapa=None):
    filha = _dict(Type=_nome("Font"), Subtype=_nome("CIDFontType2"), BaseFont=_nome("ABCDEF+Arial"),
                  DW=NumberObject(500))
    f = _dict(Type=_nome("Font"), Subtype=_nome("Type0"), BaseFont=_nome("ABCDEF+Arial"), Encoding=_nome("Identity-H"),
              DescendantFonts=ArrayObject([w._add_object(filha)]))
    if mapa:
        f[_nome("ToUnicode")] = w._add_object(_para_unicode(mapa, 2))
    return f


def _linha(codigos: bytes, x, y, girado=True):
    m = b"-1 0 0 -1" if girado else b"1 0 0 1"
    return b"BT /F1 9 Tf %s %.2f %.2f Tm <%s> Tj ET\n" % (m, x, y, codigos.hex().encode())


def pagina_com_fonte(fonte, conteudo: bytes, forma="sem"):
    """forma: "sem" formulário; "solto" (um formulário alheio, longe); "dentro" (a página toda num formulário)."""
    w = PdfWriter()
    p = w.add_blank_page(595.27, 847.56)
    recursos = _dict(Font=_dict(F1=w._add_object(fonte(w))))
    if forma == "solto":
        alheio = formulario(b"0 0 5 5 re f")
        recursos[_nome("XObject")] = _dict(Fm0=w._add_object(alheio))
        conteudo += b"q 1 0 0 1 20 20 cm /Fm0 Do Q\n"
    if forma == "dentro":
        f = formulario(conteudo, resources=recursos)
        recursos, conteudo = xobjects(Fm0=w._add_object(f)), b"/Fm0 Do\n"
    p[_nome("Resources")] = recursos
    p[_nome("Contents")] = w._add_object(stream(conteudo))
    buf = io.BytesIO()
    w.write(buf)
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


LETRAS = sorted({c for t, _ in BLOCO for c in t})
CIDS = {c: i + 1 for i, c in enumerate(LETRAS)}
BLOCO_CID = b"".join(_linha(b"".join(CIDS[c].to_bytes(2, "big") for c in t), 542.8, y) for t, y in BLOCO)
IDENTITY = lambda w: _fonte_identity(w, {i: c for c, i in CIDS.items()})
# "#" é o D; 9 a 13 são os algarismos 0 a 4 (sem ler /Differences, "#ESTINATÁRIO" e brancos)
DIFERENCAS = lambda w: _fonte_simples(w, diferencas=[9, "zero", "one", "two", "three", "four", 35, "D"])
BLOCO_DIF = b"".join(_linha(t.replace("D", "#").encode("cp1252"), 542.8, y) for t, y in BLOCO)
ALGARISMOS = bytes([9, 10, 11, 12, 13])
SUBCONJUNTO = lambda w: _fonte_simples(w, mapa={**{9 + i: str(i) for i in range(5)},
                                                **{ord(c): c for t, _ in BLOCO for c in t if ord(c) < 128},
                                                0xC1: "Á"})
BLOCO_SUB = b"".join(_linha(t.encode("cp1252"), 542.8, y) for t, y in BLOCO)


@pytest.mark.parametrize("forma", ["solto", "dentro"])
@pytest.mark.parametrize("fonte, bloco", [(IDENTITY, BLOCO_CID), (DIFERENCAS, BLOCO_DIF), (SUBCONJUNTO, BLOCO_SUB)],
                         ids=["identity", "differences", "subconjunto"])
def test_formulario_nao_muda_a_leitura_das_fontes(fonte, bloco, forma):
    sem, com_ = pagina_com_fonte(fonte, bloco), pagina_com_fonte(fonte, bloco, forma)
    assert [r.text for r in stamp.text_runs(sem)] == [t for t, _ in BLOCO]
    assert stamp.text_runs(com_) == stamp.text_runs(sem)
    assert stamp.find_slot(sem) is not None and stamp.find_slot(com_) == stamp.find_slot(sem)


@pytest.mark.parametrize("forma", ["sem", "solto", "dentro"])
@pytest.mark.parametrize("fonte, bloco", [(DIFERENCAS, BLOCO_DIF), (SUBCONJUNTO, BLOCO_SUB)],
                         ids=["differences", "subconjunto"])
def test_algarismos_com_codigo_de_branco_na_area_impedem(fonte, bloco, forma):
    p = pagina_com_fonte(fonte, bloco + _linha(ALGARISMOS, 440, 361.5), forma)
    assert "01234" in [r.text for r in stamp.text_runs(p)]
    assert stamp.find_slot(p) is None


# Sem /ToUnicode nem /Differences não se sabe que letra é; o código não é o do espaço, então pode ter tinta
SEM_MAPA = {"tab": (_fonte_simples, b"\t\t\t\t"), "quebra": (_fonte_simples, b"\n\n\n\n"),
            "cr_ff": (_fonte_simples, b"\r\x0c\x0b"), "cid_9": (_fonte_identity, b"\x00\x09\x00\x09"),
            "cid_32": (_fonte_identity, b"\x00\x20\x00\x20"),
            "mapeado_para_nada": (lambda w: _fonte_simples(w, mapa={65: ""}), b"AAAA")}


@pytest.mark.parametrize("forma", ["sem", "solto", "dentro"])
@pytest.mark.parametrize("caso", SEM_MAPA)
def test_texto_que_se_le_como_branco_na_area_impede(caso, forma):
    fonte, codigos = SEM_MAPA[caso]

    def pagina(y):
        w_bloco = b"".join(b"BT /F2 9 Tf -1 0 0 -1 %.2f %.2f Tm (%s) Tj ET\n" % (542.8, by, t.encode("cp1252"))
                           for t, by in BLOCO)
        return _com_bloco_normal(fonte, w_bloco + _linha(codigos, 440, y), forma)

    assert stamp.find_slot(pagina(361.5)) is None
    assert stamp.find_slot(pagina(600)) is not None


def _com_bloco_normal(fonte, conteudo, forma):
    """Como pagina_com_fonte, com uma Helvetica comum em /F2 para o bloco do destinatário."""
    w = PdfWriter()
    p = w.add_blank_page(595.27, 847.56)
    comum = _dict(Type=_nome("Font"), Subtype=_nome("Type1"), BaseFont=_nome("Helvetica"),
                  Encoding=_nome("WinAnsiEncoding"))
    recursos = _dict(Font=_dict(F1=w._add_object(fonte(w)), F2=w._add_object(comum)))
    if forma == "solto":
        recursos[_nome("XObject")] = _dict(Fm0=w._add_object(formulario(b"0 0 5 5 re f")))
    if forma == "dentro":
        f = formulario(conteudo, resources=recursos)
        recursos, conteudo = xobjects(Fm0=w._add_object(f)), b"/Fm0 Do\n"
    p[_nome("Resources")] = recursos
    p[_nome("Contents")] = w._add_object(stream(conteudo))
    buf = io.BytesIO()
    w.write(buf)
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


ESPACOS = {"espaco": (_fonte_simples, b"    "), "nbsp": (lambda w: DIFERENCAS(w), b"\xa0\xa0"),
           "cid_declarado": (lambda w: _fonte_identity(w, {3: " "}), b"\x00\x03\x00\x03")}


@pytest.mark.parametrize("caso", ESPACOS)
def test_espaco_de_verdade_na_area_nao_impede(caso):
    fonte, codigos = ESPACOS[caso]
    bloco = b"".join(b"BT /F2 9 Tf -1 0 0 -1 542.8 %.2f Tm (%s) Tj ET\n" % (y, t.encode("cp1252")) for t, y in BLOCO)
    assert stamp.find_slot(_com_bloco_normal(fonte, bloco + _linha(codigos, 440, 361.5), "sem")) is not None


# ---------------------------------------------------------------- o texto é medido onde cada pedaço aparece
def _pagina_com_rotulo(rotulo: bytes, forma="sem", fonte=None):
    """O bloco do destinatário com a linha do rótulo (542.8, 361.5) escrita por `rotulo`, já com a Tm e a fonte."""
    linhas = b"".join(b"BT /F2 9 Tf -1 0 0 -1 542.8 %.2f Tm (%s) Tj ET\n" % (y, t.encode("cp1252")) for t, y in BLOCO[1:])
    return _com_bloco_normal(fonte or _fonte_simples, linhas + b"BT /F2 9 Tf -1 0 0 -1 542.8 361.5 Tm " + rotulo + b" ET\n", forma)


EM_PE = b"ET BT /F2 9 Tf 1 0 0 1 250 355 Tm "          # texto em pé, à esquerda da área (303 a 459)
ROTULO = b"(DESTINATARIO) Tj "
TINTA_NA_AREA = {
    "td": ROTULO + b"130 0 Td (12345) Tj",
    "tj": b"[(DESTINATARIO) -4000 (12345)] TJ",
    "tj_seguidos": b"[(DESTINATARIO) -4000] TJ (12345) Tj",
    "tabs_sem_mapa": ROTULO + b"(" + b"\\t" * 10 + b") Tj",
    "tw": b"60 Tw (DESTINATARIO 12345) Tj",
    "aspas": ROTULO + b"-130 0 Td 0 TL 260 0 Td (12345) '",
    "aspas_duplas": ROTULO + b"130 0 Td 0 0 (12345) \"",
    "td_maiusculo": ROTULO + b"130 0 TD (12345) Tj",
    "rise": ROTULO + b"ET BT /F2 9 Tf 1 0 0 1 400 330 Tm 28 Ts (12345) Tj",
    "tz": ROTULO + EM_PE + b"300 Tz (8412) Tj",
    "tc": ROTULO + EM_PE + b"15 Tc (84127) Tj",
    "depois_de_outro_tj": ROTULO + EM_PE + b"(8412 ) Tj 200 Tz (093711) Tj",
}


@pytest.mark.parametrize("forma", ["sem", "solto", "dentro"])
@pytest.mark.parametrize("caso", TINTA_NA_AREA)
def test_texto_que_continua_na_linha_impede_onde_aparece(caso, forma):
    assert stamp.find_slot(_pagina_com_rotulo(TINTA_NA_AREA[caso], forma)) is None


TINTA_FORA = {
    "kerning": b"[(DES) 20 (TINA) -15 (TARIO)] TJ",
    "kerning_por_letra": b"[" + b" -200 ".join(b"(%c)" % c for c in b"DESTINATARIO") + b"] TJ",
    "pedacos_por_td": b"(DESTI) Tj 26 0 Td (NATARIO) Tj",
    "outra_palavra_por_td": ROTULO + b"70 0 Td (:) Tj",
    "tc": b"2 Tc " + ROTULO,
    "tw": b"3 Tw (DESTINATARIO :) Tj",
    "tz": b"140 Tz " + ROTULO,
    "rise": b"2 Ts " + ROTULO,
    "longe_por_td": ROTULO + b"300 0 Td (12345) Tj",
    "longe_por_tj": b"[(DESTINATARIO) -30000 (12345)] TJ",
    "estreito": ROTULO + EM_PE + b"40 Tz (8412 0937 8412) Tj",
    "junto": ROTULO + EM_PE + b"-2 Tc (8412093784) Tj",
    "subiu": ROTULO + b"ET BT /F2 9 Tf 1 0 0 1 400 361 Tm -30 Ts (12345) Tj",
}


@pytest.mark.parametrize("forma", ["sem", "solto", "dentro"])
@pytest.mark.parametrize("caso", TINTA_FORA)
def test_espacamento_nao_perde_o_rotulo_nem_cria_tinta_falsa(caso, forma):
    p = _pagina_com_rotulo(TINTA_FORA[caso], forma)
    slot = stamp.find_slot(p)
    assert slot is not None
    area = (slot.end, slot.y - 9, slot.start, slot.y + 3)
    assert not any(pageink._overlap(w.box, area) for w in stamp._read(p)[1])


def test_caixa_de_cada_palavra_com_as_larguras_da_fonte():
    p = _pagina_com_rotulo(b"[(DESTINATARIO) -4000 (12345)] TJ 200 0 Td 2 Tc 5 Tw 50 Tz 3 Ts (12 345) Tj")
    rotulo, digitos, a, b = [w.box for w in stamp._read(p)[1]][-4:]
    largura = sum((722, 667, 667, 611, 278, 722, 667, 611, 667, 722, 278, 778)) * 9 / 1000
    assert (rotulo[0], rotulo[2]) == pytest.approx((542.8 - largura, 542.8))
    assert (digitos[2], digitos[0]) == pytest.approx((542.8 - largura - 36, 542.8 - largura - 36 - 5 * 5.004))
    assert a == pytest.approx((342.8 - (5.004 * 2 + 2) / 2, 361.5 - 3 - 6.75, 342.8, 361.5 - 3 + 1.8))
    comeco = 342.8 - (2 * 7.004 + 2.502 + 7) / 2
    assert (b[2], b[0]) == pytest.approx((comeco, comeco - (3 * 5.004 + 4) / 2))


def test_fonte_sem_larguras_nao_impede_carta_comum_mas_impede_o_que_pode_estar_na_area():
    assert stamp.find_slot(_pagina_com_rotulo(b"/F1 9 Tf [(DESTI) 10 (NATARIO)] TJ")) is not None
    assert stamp.find_slot(_pagina_com_rotulo(b"/F1 9 Tf " + ROTULO + b"130 0 Td (12345) Tj")) is None
    assert stamp.find_slot(_pagina_com_rotulo(b"/F1 9 Tf " + ROTULO + EM_PE + b"/F1 9 Tf (84120937) Tj (8412) Tj")) is None


def test_larguras_de_fonte_type3_seguem_a_matriz_dela():
    def fonte(w, matriz=0.01):
        return _dict(Type=_nome("Font"), Subtype=_nome("Type3"), FirstChar=NumberObject(48), LastChar=NumberObject(49),
                     Widths=ArrayObject([NumberObject(100), NumberObject(100)]),
                     FontMatrix=ArrayObject([FloatObject(v) for v in (matriz, 0, 0, matriz, 0, 0)]),
                     FontBBox=ArrayObject([NumberObject(v) for v in (0, 0, 100, 100)]), CharProcs=_dict(),
                     Encoding=_dict(Differences=ArrayObject([NumberObject(48), _nome("g1"), _nome("g2")])))

    conteudo = ROTULO + EM_PE + b"/F1 9 Tf (010101) Tj"
    assert stamp.find_slot(_pagina_com_rotulo(conteudo, fonte=fonte)) is None                      # 54 pt de largura
    assert stamp.find_slot(_pagina_com_rotulo(conteudo, fonte=lambda w: fonte(w, 0.001))) is not None


def test_sem_o_modulo_de_fontes_do_pypdf_o_app_abre_e_nao_carimba(monkeypatch):
    p = com(b"")
    assert stamp.find_slot(p) is not None
    monkeypatch.setitem(sys.modules, "pypdf.generic._font", None)
    spec = importlib.util.spec_from_file_location("app.stamp_sem_fontes", stamp.__file__)
    outro = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, outro)
    spec.loader.exec_module(outro)
    assert outro.find_slot(p) is None


def test_fonte_lida_uma_vez_e_desenhos_so_quando_precisa(monkeypatch):
    from pypdf.generic._font import Font

    lidas, desenhos = [], []
    ler, caixas = Font.from_font_resource, pageink.boxes
    monkeypatch.setattr(Font, "from_font_resource", lambda f: lidas.append(1) or ler(f))
    monkeypatch.setattr(pageink, "boxes", lambda *a: desenhos.append(1) or caixas(*a))
    muitas = b"BT /F1 9 Tf 1 0 0 1 40 700 Tm (A) Tj ET " * 30
    assert stamp.find_slot(com(muitas)) is not None
    assert len(lidas) <= 2 and len(desenhos) == 1          # a nossa leitura e a do extract_text
    desenhos.clear()
    outro_rotulo = b"BT /F1 9 Tf -1 0 0 -1 542.8 361.6 Tm (DESTINATARIO) Tj ET "
    assert stamp.find_slot(com(outro_rotulo + b"380 350 2 30 re f")) is None
    assert len(desenhos) == 1
    desenhos.clear()
    assert stamp.find_slot(com(b"BT /F1 9 Tf -1 0 0 -1 440 361.5 Tm (ANTIGO) Tj ET")) is None
    assert not desenhos


def test_larguras_estranhas_nunca_levantam_erro():
    ruim = lambda w: _dict(Type=_nome("Font"), Subtype=_nome("Type3"), FirstChar=_nome("x"), Widths=_nome("y"))
    assert stamp.find_slot(_pagina_com_rotulo(ROTULO + b"/F1 9 Tf (A) Tj", fonte=ruim)) is None
    assert stamp.find_slot(_pagina_com_rotulo(ROTULO + b"/x Tz")) is None


# Medido com a versão anterior (5d9314b): o lugar numa carta comum não pode mudar
LUGAR = (459.2, 302.86, 361.5)
CARTAS_COMUNS = {
    "comum": lambda: com(b""),
    "moldura": lambda: com(b"0 G 1 w 20 340 560 120 re S"),
    "fundo_branco": lambda: com(b"1 g 300 345 200 40 re f"),
    "barras_longe": lambda: com(b"0 g 380 600 2 30 re f"),
    "imagem_longe": lambda: com_imagem(380, 600, 60, 30),
    "formulario_com_imagem_longe": lambda: com_formulario_com_imagem(380, 600, 60, 30),
    **{f"texto_longe_{c}": lambda c=c: texto_em_formulario(c, 100, 600) for c in ("matrix", "cm", "aninhado", "sem_recursos")},
    **{f"{n}_{forma}": lambda f=f, b=b, forma=forma: pagina_com_fonte(f, b, forma)
       for n, f, b in (("identity", IDENTITY, BLOCO_CID), ("differences", DIFERENCAS, BLOCO_DIF),
                       ("subconjunto", SUBCONJUNTO, BLOCO_SUB)) for forma in ("sem", "solto", "dentro")},
    "sem_acento": lambda: _pagina_com_rotulo(ROTULO),
    "kerning": lambda: _pagina_com_rotulo(TINTA_FORA["kerning"]),
    "pedacos_por_td": lambda: _pagina_com_rotulo(TINTA_FORA["pedacos_por_td"]),
}


@pytest.mark.parametrize("carta", CARTAS_COMUNS)
def test_lugar_do_carimbo_em_carta_comum_nao_mudou(carta):
    slot = stamp.find_slot(CARTAS_COMUNS[carta]())
    assert slot is not None and (slot.start, slot.end, slot.y) == pytest.approx(LUGAR, abs=1e-6)


# ---------------------------------------------------------------- o que a fonte declara sobre as próprias letras
def _numeros(*valores):
    return ArrayObject([FloatObject(v) for v in valores])


def _fonte_descrita(larguras=None, primeira=0, composta=False, **descricao):
    """Fonte de subconjunto com /FontDescriptor; `descricao` são as entradas dele."""
    def fonte(w):
        descritor = w._add_object(_dict(Type=_nome("FontDescriptor"), FontName=_nome("ABCDEF+Arial"), **{
            k: _numeros(*v) if isinstance(v, tuple) else NumberObject(v) for k, v in descricao.items()}))
        if composta:
            f = _fonte_identity(w, {i: c for c, i in CIDS.items()})
            f["/DescendantFonts"][0].get_object()[_nome("FontDescriptor")] = descritor
            return f
        f = _dict(Type=_nome("Font"), Subtype=_nome("TrueType"), BaseFont=_nome("ABCDEF+Arial"),
                  Encoding=_nome("WinAnsiEncoding"), FontDescriptor=descritor)
        if larguras:
            f.update(_dict(FirstChar=NumberObject(primeira), Widths=_numeros(*larguras)))
        return f
    return fonte


def _solto(x, y, corpo, texto=b"(12345) Tj"):
    return ROTULO + b"ET BT /F1 %d Tf 1 0 0 1 %d %d Tm " % (corpo, x, y) + texto


@pytest.mark.parametrize("fonte", [
    _fonte_descrita(MissingWidth=0), _fonte_descrita(MissingWidth=250),
    _fonte_descrita([500] * 256, primeira=-3, MissingWidth=0),               # o pypdf recusa a tabela inteira
], ids=["zero_sem_tabela", "250_sem_tabela", "tabela_recusada"])
def test_largura_que_falta_so_vale_com_a_tabela_de_larguras(fonte):
    p = _pagina_com_rotulo(_solto(250, 355, 9, b"(12345678901234567890) Tj"), fonte=fonte)
    assert stamp.find_slot(p) is None


ARIAL = dict(Ascent=905, Descent=-212, FontBBox=(-665, -325, 2000, 1040))
BARRAS_ALTAS = dict(Ascent=1100, Descent=-300)


@pytest.mark.parametrize("descricao, y", [
    (BARRAS_ALTAS, 325), (BARRAS_ALTAS, 321), (BARRAS_ALTAS, 330), (BARRAS_ALTAS, 372),
    (dict(Ascent=1100, Descent=300), 372),                                   # /Descent sem o sinal, erro comum
    (dict(FontBBox=(0, -300, 600, 1100)), 325),                              # sem as medidas: vale a caixa
    (dict(Ascent=0, Descent=0, FontBBox=(0, -300, 600, 1100)), 372),
])
def test_altura_declarada_pela_fonte_que_chega_na_area_impede(descricao, y):
    fonte = _fonte_descrita([500] * 256, **descricao)
    assert stamp.find_slot(_pagina_com_rotulo(_solto(380, y, 30), fonte=fonte)) is None


def test_altura_declarada_pela_fonte_composta_tambem_conta():
    fonte = _fonte_descrita(composta=True, **BARRAS_ALTAS)
    assert stamp.find_slot(_pagina_com_rotulo(_solto(380, 325, 30, b"<00010002> Tj"), fonte=fonte)) is None


def test_caixa_da_fonte_nao_conta_quando_ha_ascent_e_descent():
    fonte = _fonte_descrita([500] * 256, Ascent=700, Descent=-200, FontBBox=(-665, -325, 2000, 1100))
    assert stamp.find_slot(_pagina_com_rotulo(_solto(380, 325, 30), fonte=fonte)) is not None


@pytest.mark.parametrize("forma", ["sem", "solto", "dentro"])
@pytest.mark.parametrize("fonte, bloco", [
    (_fonte_descrita([556] * 256, **ARIAL), BLOCO_SUB), (_fonte_descrita(**ARIAL), BLOCO_SUB),
    (_fonte_descrita(composta=True, **ARIAL), BLOCO_CID),
], ids=["simples", "sem_larguras", "composta"])
def test_carta_com_descritor_comum_mantem_o_lugar(fonte, bloco, forma):
    slot = stamp.find_slot(pagina_com_fonte(fonte, bloco, forma))
    assert slot is not None and (slot.start, slot.end, slot.y) == pytest.approx(LUGAR, abs=1e-6)


def _type3(glifo: bytes, bbox=None, avanco=10):
    """Type3 em pontos (matriz identidade): "0" desenha `glifo`."""
    def fonte(w):
        f = _dict(Type=_nome("Font"), Subtype=_nome("Type3"), FirstChar=NumberObject(48), LastChar=NumberObject(48),
                  Widths=_numeros(avanco), FontMatrix=_numeros(1, 0, 0, 1, 0, 0),
                  CharProcs=_dict(g0=w._add_object(stream(glifo))),
                  Encoding=_dict(Type=_nome("Encoding"), Differences=ArrayObject([NumberObject(48), _nome("g0")])))
        if bbox is not None:
            f[_nome("FontBBox")] = _numeros(*bbox)
        return f
    return fonte


COM_D1 = b"10 0 0 0 20 30 d1 0 0 20 30 re f"
SEM_D1 = b"10 0 d0 0 0 20 30 re f"
CAIXAS_VAZIAS = pytest.mark.parametrize("bbox", [None, (0, 0, 0, 0)], ids=["sem_caixa", "caixa_zerada"])


@CAIXAS_VAZIAS
def test_type3_sem_caixa_usa_o_tamanho_do_d1(bbox):
    fonte = _type3(COM_D1, bbox)
    assert stamp.find_slot(_pagina_com_rotulo(_solto(400, 330, 1, b"(00) Tj"), fonte=fonte)) is None
    assert stamp.find_slot(_pagina_com_rotulo(_solto(100, 600, 1, b"(00) Tj"), fonte=fonte)) is not None


@CAIXAS_VAZIAS
@pytest.mark.parametrize("glifo", [SEM_D1, b"10 0 0 0 0 0 d1 0 0 20 30 re f"], ids=["d0", "d1_zerado"])
def test_type3_sem_tamanho_nenhum_nao_da_para_verificar(glifo, bbox):
    assert stamp.find_slot(_pagina_com_rotulo(_solto(100, 600, 1, b"(00) Tj"), fonte=_type3(glifo, bbox))) is None


def test_type3_conta_a_largura_da_caixa_alem_do_avanco():
    larga = _type3(SEM_D1, (0, 0, 200, 8), avanco=1)
    esquerda = _type3(SEM_D1, (-200, 0, 5, 8), avanco=1)
    assert stamp.find_slot(_pagina_com_rotulo(_solto(150, 355, 1, b"(0000) Tj"), fonte=larga)) is None
    assert stamp.find_slot(_pagina_com_rotulo(_solto(520, 355, 1, b"(0000) Tj"), fonte=esquerda)) is None


def test_type3_pequena_e_longe_nao_impede():
    fonte = _type3(SEM_D1, (0, 0, 8, 10))
    assert stamp.find_slot(_pagina_com_rotulo(_solto(100, 600, 1, b"(0000) Tj"), fonte=fonte)) is not None


# ---------------------------------------------------------------- moldura do modelo real: imagem grande e transparente
MOLDURA = b"q 510 0 0 234 42 337 cm /Im0 Do Q"            # cobre o bloco do destinatário e o lugar do número


def test_moldura_transparente_em_volta_do_bloco_nao_impede():
    # 120 x 60: com pontos maiores, a folga da borda de baixo encostaria no lugar do número
    borda = [(x, y) for x in range(120) for y in range(60) if x in (0, 119) or y in (0, 59)]
    assert stamp.find_slot(com(MOLDURA, Im0=moldura(120, 60, borda))) is not None


def test_barras_dentro_da_imagem_transparente_impedem():
    # pontos visíveis bem no lugar do número (x 303 a 459, y 353 a 365)
    barras = [(x, y) for x in range(32, 48, 2) for y in range(25, 29)]
    assert stamp.find_slot(com(MOLDURA, Im0=moldura(visiveis=barras))) is None


def test_procura_primeiro_na_ultima_pagina(monkeypatch):
    lidas = []
    real = stamp.find_slot
    monkeypatch.setattr(stamp, "find_slot", lambda page: lidas.append(page.page_number) or real(page))
    job = main.jobs.create()
    job.sources[0] = pdf([FRENTE, AR])
    stop = Stop(id=0, name="", address="", query="", pages=[0, 1])
    assert main._slot(job, stop, {})[0] == 1
    assert lidas == [1]


def test_so_volta_a_frente_quando_a_ultima_pagina_nao_tem_lugar():
    job = main.jobs.create()
    job.sources[0] = pdf([AR, FRENTE])
    assert main._slot(job, Stop(id=0, name="", address="", query="", pages=[0, 1]), {})[0] == 0


def test_cada_conteudo_e_interpretado_uma_vez(monkeypatch):
    lidos = []
    monkeypatch.setattr(pageink, "ContentStream", lambda *a: lidos.append(1) or ContentStream(*a))
    monkeypatch.setattr(stamp, "ContentStream", lambda *a: (a[0] is not None and lidos.append(1)) or ContentStream(*a))
    f = formulario(b"0 0 2 2 re f")
    assert stamp.find_slot(com(b"/Fm0 Do q 1 0 0 1 9 9 cm /Fm0 Do Q", Fm0=f)) is not None
    assert len(lidos) == 2                                  # a página e o formulário, desenhado duas vezes


def test_texto_ilegivel_na_codificacao_padrao_nao_atrapalha_os_desenhos():
    # as duas leituras usam os mesmos operadores, com as strings em bytes: nomes e números têm de valer igual
    texto = b"BT /F1 9 Tf 1 0 0 1 40 700 Tm <FEFFD800> Tj (\\377\\376) Tj ET "
    assert stamp.find_slot(com(texto + b"/DeviceRGB cs 1 1 1 sc 300 345 200 40 re f")) is not None
    assert stamp.find_slot(com(texto + b"/DeviceRGB cs 0 0 1 sc 300 345 200 40 re f")) is None
