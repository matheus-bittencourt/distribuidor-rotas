"""Número da zona no envelope: ao lado do rótulo DESTINATÁRIO (bloco impresso de cabeça para baixo), sem cobrir nada.
PDFs fictícios, gerados aqui no mesmo leiaute."""
import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, ContentStream, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from app import extract as ex
from app import main, pageink, stamp
from test_intimacoes import PAGES
from test_pageink import _dict, formulario, imagem, stream, xobjects
from test_zone_groups import _solve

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


def stamped(data, name="Norte", seq="3/24"):
    w = PdfWriter()
    p = w.add_page(PdfReader(io.BytesIO(data)).pages[0])
    slot = stamp.find_slot(p)
    assert slot is not None and stamp.apply(p, slot, name, seq)
    buf = io.BytesIO()
    w.write(buf)
    return slot, buf.getvalue()


def test_carimba_ao_lado_do_rotulo_girado_e_sem_perder_texto():
    base = pdf([AR])
    slot, out = stamped(base)
    after = runs(out)
    new = [r for r in after if "3/24" in r.text]
    assert len(new) == 1 and new[0].flipped and new[0].text == "ROTA NORTE  3/24"
    assert new[0].y == pytest.approx(361.5, abs=0.1)
    label = next(r for r in after if r.text.startswith("DESTINAT"))
    block = min(r.box[0] for r in runs(base))
    assert block - 1 <= new[0].box[0] and new[0].box[2] < label.box[0]       # dentro da largura do bloco, sem tocar o rótulo
    assert [r.text for r in runs(base)] == [r.text for r in after if "3/24" not in r.text]


def test_nome_enorme_e_abreviado_e_o_numero_fica():
    _, out = stamped(pdf([AR]), "Zona Muito Extensa do Extremo Sul e das Ilhas", "123/456")
    new = next(r for r in runs(out) if "123/456" in r.text)
    assert new.text.endswith("123/456") and new.size >= 7 and len(new.text) < 40


def test_rota_nao_se_repete_e_o_nome_nao_aparece_sem_ela():
    _, out = stamped(pdf([AR]), "Rota 2")
    assert next(r for r in runs(out) if "3/24" in r.text).text == "ROTA 2  3/24"
    _, out = stamped(pdf([AR]), "")
    assert next(r for r in runs(out) if "3/24" in r.text).text == "3/24"
    # espaço apertado: ou sai com "ROTA" na frente, ou só o número; nunca o nome solto ao lado de DESTINATÁRIO
    for room in range(20, 130, 3):
        fit = stamp._fit(stamp._tag("ANA MARIA"), "3/24", room)
        assert fit is None or fit[0] == "3/24" or fit[0].startswith("ROTA ")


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


def test_numeracao_nas_rotas_no_pdf_e_no_csv(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    res = _solve(jid, [], drivers=[{"label": "Ana"}])
    d = res["drivers"][0]
    seqs = [x["seq"] for s in d["stops"] for x in s["deliveries"]]
    total = d["deliveries"]
    assert d["stamp"] == "Ana" and seqs == [f"{i}/{total}" for i in range(1, total + 1)] and res["stamp_failed"] == []
    out = client.get(f"/api/jobs/{jid}/paginas.pdf?driver=0").content
    found = [r.text for p in PdfReader(io.BytesIO(out)).pages for r in stamp.text_runs(p) if r.text.startswith("ROTA ANA")]
    assert [t.split()[-1] for t in found] == seqs
    plain = client.get(f"/api/jobs/{jid}/paginas.pdf?driver=0&numerar=0").content
    assert not any("ANA " in r.text for p in PdfReader(io.BytesIO(plain)).pages for r in stamp.text_runs(p))
    csv = client.get(f"/api/jobs/{jid}/export.csv").text.splitlines()
    assert csv[0].endswith(";numero") and csv[1].endswith(f";1/{total}")


def test_pagina_sem_bloco_aparece_como_nao_carimbada(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    job = main._job(jid)
    job.sources[0] = pdf([FRENTE] * len(PAGES))
    res = _solve(jid, [], drivers=[{"label": "Ana"}])
    assert res["stamp_failed"] == sorted(s.pages[0] + 1 for s in job.stops)


def test_nome_do_carimbo():
    assert main._stamp_name({"group": "Sul", "mode": "moto", "label": "Ana"}) == "Sul"
    assert main._stamp_name({"group": "", "mode": "pe", "label": "A pé (Centro)"}) == "CENTRO"
    assert main._stamp_name({"group": "", "mode": "moto", "label": "Ana"}) == "Ana"


def test_mover_parada_renumera(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    res = _solve(jid, [], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    src = next(d for d in res["drivers"] if d["stops"])
    to = next(d["index"] for d in res["drivers"] if d["index"] != src["index"])
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": src["stops"][0]["id"], "to": to, "preview": False})
    assert r.status_code == 200, r.text
    for d in client.get(f"/api/jobs/{jid}/result").json()["drivers"]:
        seqs = [x["seq"] for s in d["stops"] for x in s["deliveries"]]
        assert seqs == [f"{i}/{d['deliveries']}" for i in range(1, d["deliveries"] + 1)]


def test_dois_entregadores_na_mesma_zona_nao_repetem_numero(monkeypatch):
    jid = _job_intimacoes(monkeypatch, PAGES)
    tudo = [[-30.2, -51.3], [-30.2, -51.0], [-29.9, -51.0], [-29.9, -51.3]]
    res = _solve(jid, [{"name": "Sul", "polygon": tudo, "drivers": [0, 1]}], drivers=[{"label": "Ana"}, {"label": "Bia"}])
    routes = [d for d in res["drivers"] if d["group"] == "Sul"]
    total = sum(d["deliveries"] for d in routes)
    seqs = [x["seq"] for d in routes for s in d["stops"] for x in s["deliveries"]]
    assert seqs == [f"{i}/{total}" for i in range(1, total + 1)]
    assert routes[1]["stamp_range"] == [routes[0]["deliveries"] + 1, total, total]
    src = next(d for d in routes if d["stops"])
    to = next(d["index"] for d in routes if d["index"] != src["index"])
    r = client.post(f"/api/jobs/{jid}/move", json={"stop": src["stops"][0]["id"], "to": to, "preview": False})
    assert r.status_code == 200, r.text
    after = client.get(f"/api/jobs/{jid}/result").json()["drivers"]
    seqs = [x["seq"] for d in after if d["group"] == "Sul" for s in d["stops"] for x in s["deliveries"]]
    assert seqs == [f"{i}/{total}" for i in range(1, total + 1)]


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
