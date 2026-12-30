"""Caixas do que é visível e não é texto numa página. PDFs fictícios, desenhados aqui operador por operador."""
import pytest
from pypdf import PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, IndirectObject, NameObject,
                           NumberObject, RectangleObject)

from app import pageink


def _dict(**kv):
    return DictionaryObject({NameObject(f"/{k}"): v for k, v in kv.items()})


def stream(data: bytes, **kv):
    s = DecodedStreamObject()
    s.set_data(data)
    s.update(_dict(**kv))
    return s


def pagina(data: bytes, resources=None, mediabox=None):
    w = PdfWriter()
    p = w.add_blank_page(600, 800)
    p[NameObject("/Contents")] = w._add_object(stream(data))
    if resources is not None:
        p[NameObject("/Resources")] = resources
    if mediabox:
        p.mediabox = RectangleObject(mediabox)
    p.escritor = w          # a página só guarda referência fraca a ele
    return p


def imagem():
    return stream(b"\x00", Type=NameObject("/XObject"), Subtype=NameObject("/Image"), Width=NumberObject(1),
                  Height=NumberObject(1), ColorSpace=NameObject("/DeviceGray"), BitsPerComponent=NumberObject(8))


def formulario(data: bytes, matrix=None, resources=None):
    kv = {"Type": NameObject("/XObject"), "Subtype": NameObject("/Form"),
          "BBox": ArrayObject([NumberObject(v) for v in (0, 0, 600, 800)])}
    if matrix:
        kv["Matrix"] = ArrayObject([FloatObject(v) for v in matrix])
    if resources is not None:
        kv["Resources"] = resources
    return stream(data, **kv)


def xobjects(**kv):
    return _dict(XObject=_dict(**kv))


def caixas(data: bytes, **kw):
    found = pageink.boxes(pagina(data, **kw))
    assert found is not None
    return [tuple(round(v, 2) for v in b) for b in found]


@pytest.mark.parametrize("data, esperado", [
    (b"10 20 30 40 re f", [(10, 20, 40, 60)]),
    (b"40 60 -30 -40 re f", [(10, 20, 40, 60)]),                                   # largura e altura negativas
    (b"q 2 0 0 2 100 0 cm q 1 0 0 1 5 5 cm 0 0 10 10 re f Q Q 0 0 1 1 re f", [(110, 10, 130, 30), (0, 0, 1, 1)]),
    (b"10 10 m 20 50 60 50 70 10 c f", [(10, 10, 70, 50)]),                        # curva pelos pontos de controle
    (b"10 10 m 40 50 70 10 v f", [(10, 10, 70, 50)]),
    (b"10 10 m 40 50 70 10 y f", [(10, 10, 70, 50)]),
    (b"0 0 m 10 0 l 10 10 l h 50 50 m 60 60 l f", [(0, 0, 10, 10), (50, 50, 60, 60)]),
    (b"0 0 5 5 re f 100 100 5 5 re f", [(0, 0, 5, 5), (100, 100, 105, 105)]),      # o pintado não volta no seguinte
    (b"0 0 5 5 re n 100 100 5 5 re f", [(100, 100, 105, 105)]),
    (b"0 0 5 5 re W n", []),                                                       # só recorte
])
def test_preenchimento(data, esperado):
    assert caixas(data) == esperado


@pytest.mark.parametrize("data, esperado", [
    (b"4 w 10 10 m 50 10 l S", [(8, 8, 52, 12)]),
    (b"0 w 10 10 m 50 10 l S", [(9.75, 9.75, 50.25, 10.25)]),                      # espessura zero ainda aparece
    (b"[3 3] 0 d 4 w 10 10 m 50 10 l S", [(8, 8, 52, 12)]),                        # tracejado conta inteiro
    (b"q 3 0 0 1 0 0 cm 2 w 10 10 m 10 50 l S Q", [(27, 9, 33, 51)]),              # espessura acompanha o cm
    (b"2 w 0 0 m 10 0 l 10 10 l s", [(-1, -1, 11, 1), (9, -1, 11, 11), (-1, -1, 11, 11)]),
    (b"q 6 w Q 2 w 0 0 m 10 0 l S", [(-1, -1, 11, 1)]),                            # Q devolve a espessura
])
def test_traco(data, esperado):
    assert caixas(data) == esperado


def test_espessura_definida_no_estado_grafico():
    res = _dict(ExtGState=_dict(G1=_dict(LW=NumberObject(10))))
    assert caixas(b"/G1 gs 0 0 m 10 0 l S", resources=res) == [(-5, -5, 15, 5)]


@pytest.mark.parametrize("data", [
    b"1 g 0 0 5 5 re f", b"1 1 1 rg 0 0 5 5 re f", b"0 0 0 0 k 0 0 5 5 re f",
    b"1 G 0 0 5 5 re S", b"1 1 1 RG 0 0 5 5 re S", b"0 0 0 0 K 0 0 5 5 re S",
])
def test_branco_explicito_nao_conta(data):
    assert caixas(data) == []


@pytest.mark.parametrize("data", [
    b"0 0 5 5 re f",                                                               # sem cor: preto
    b"1 g q 0 g Q 0 g 0 0 5 5 re f",
    b"q 1 g Q 0 0 5 5 re f",                                                       # Q devolve o preto
    b"1 g /CS0 cs 1 scn 0 0 5 5 re f",                                             # espaço de cor: não se sabe
    b"1 g /Pattern cs /P0 scn 0 0 5 5 re f",
    b"1 g /DeviceRGB cs 0 0 5 5 re f",                                             # cs volta ao preto
    b"1 G /DeviceGray CS 0 0 5 5 re S",
    b"/DeviceRGB cs 1 1 0 sc 0 0 5 5 re f",
    b"/DeviceRGB cs q /DeviceRGB cs 1 1 1 sc Q 0 0 5 5 re f",                      # Q devolve a cor
    b"/CS0 cs 1 sc 0 0 5 5 re f",                                                  # espaço com nome: não se sabe
    b"/Pattern cs /P0 scn 0 0 5 5 re f",
    b"/DeviceGray cs /P0 scn 0 0 5 5 re f",
    b"1 g 0 0 5 5 re S",                                                           # o branco é só do preenchimento
    b"1 G 0 0 5 5 re B",                                                           # traço branco, miolo preto
])
def test_o_resto_das_cores_conta(data):
    assert caixas(data)


@pytest.mark.parametrize("data", [
    b"/DeviceGray cs 1 sc 0 0 5 5 re f", b"/DeviceRGB cs 1 1 1 sc 0 0 5 5 re f", b"/DeviceRGB cs 1 1 1 scn 0 0 5 5 re f",
    b"/DeviceCMYK cs 0 0 0 0 sc 0 0 5 5 re f", b"/DeviceRGB CS 1 1 1 SC 0 0 5 5 re S",
    b"/DeviceCMYK CS 0 0 0 0 SCN 0 0 5 5 re S", b"1 sc 0 0 5 5 re f",              # o espaço inicial é o cinza
    b"1 1 1 rg 0 0 0 rg 1 1 1 sc 0 0 5 5 re f",                                    # rg também escolhe o espaço
    b"/DeviceRGB cs q /CS0 cs Q 1 1 1 sc 0 0 5 5 re f",                            # Q devolve o espaço
])
def test_branco_exato_por_espaco_de_cor_do_aparelho_nao_conta(data):
    assert caixas(data) == []


@pytest.mark.parametrize("nome, data", [
    ("DefaultGray", b"/DeviceGray cs 1 sc 0 0 5 5 re f"),
    ("DefaultRGB", b"/DeviceRGB cs 1 1 1 sc 0 0 5 5 re f"),
    ("DefaultCMYK", b"/DeviceCMYK CS 0 0 0 0 SC 0 0 5 5 re S"),
])
def test_espaco_remapeado_nos_recursos_conta(nome, data):
    res = _dict(ColorSpace=_dict(**{nome: NameObject("/CS0")}))
    assert caixas(data, resources=res)


def test_espaco_remapeado_so_dentro_do_formulario():
    f = formulario(b"1 1 1 sc 0 0 5 5 re f", resources=_dict(ColorSpace=_dict(DefaultRGB=NameObject("/CS0"))))
    assert caixas(b"/DeviceRGB cs /F0 Do", resources=xobjects(F0=f))


def test_imagem_e_o_quadrado_unitario_transformado():
    assert caixas(b"q 60 0 0 30 380 350 cm /Im0 Do Q", resources=xobjects(Im0=imagem())) == [(380, 350, 440, 380)]


def test_imagem_embutida_no_conteudo():
    data = b"q 60 0 0 30 380 350 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q"
    assert caixas(data) == [(380, 350, 440, 380)]


def test_formulario_usa_a_propria_matriz_e_os_proprios_recursos():
    f = formulario(b"q 10 0 0 10 0 0 cm /Im0 Do Q 0 0 5 5 re f", matrix=(2, 0, 0, 2, 100, 100),
                   resources=xobjects(Im0=imagem()))
    assert caixas(b"q 1 0 0 1 0 50 cm /F0 Do Q", resources=xobjects(F0=f)) == [(100, 150, 120, 170), (100, 150, 110, 160)]


def test_formulario_sem_recursos_usa_os_da_pagina():
    res = xobjects(F0=formulario(b"q 10 0 0 10 0 0 cm /Im0 Do Q"), Im0=imagem())
    assert caixas(b"/F0 Do", resources=res) == [(0, 0, 10, 10)]


def _aninhados(n):
    f = formulario(b"0 0 5 5 re f")
    for _ in range(n - 1):
        f = formulario(b"/F Do", resources=xobjects(F=f))
    return pagina(b"/F Do", resources=xobjects(F=f))


def test_formularios_ate_oito_niveis():
    assert pageink.boxes(_aninhados(8)) == [(0, 0, 5, 5)]
    assert pageink.boxes(_aninhados(9)) is None


def test_sombreamento_vale_a_pagina_toda():
    assert caixas(b"/Sh0 sh", mediabox=[0, 100, 600, 900]) == [(0, 100, 600, 900)]


def test_coordenadas_sao_as_do_conteudo_mesmo_com_mediabox_deslocada_e_rotacao():
    p = pagina(b"10 120 30 40 re f", mediabox=[0, 100, 600, 900])
    p[NameObject("/Rotate")] = NumberObject(90)
    assert pageink.boxes(p) == [(10, 120, 40, 160)]


@pytest.mark.parametrize("data, resources", [
    (b"/Im9 Do", None),
    (b"/Im9 Do", xobjects(Im0=imagem())),
    (b"/G9 gs", _dict()),
    (b"/Ps Do", xobjects(Ps=stream(b"", Subtype=NameObject("/PS")))),
    (b"/F0 Do", xobjects(F0=formulario(b"/Falta Do"))),
    (b"1 2 3 re f", None),
    (b"5 5 l S", None),
])
def test_recurso_que_falta_ou_conteudo_quebrado_da_none(data, resources):
    assert pageink.boxes(pagina(data, resources=resources)) is None


def test_conteudo_que_aponta_para_o_nada_da_none():
    p = pagina(b"")
    p[NameObject("/Contents")] = IndirectObject(999, 0, p.escritor)
    assert pageink.boxes(p) is None


def test_pagina_sem_conteudo_e_vazia():
    assert pageink.boxes(PdfWriter().add_blank_page(600, 800)) == []


def _anotada(subtype="/Stamp", flags=None, rect=(440, 380, 380, 350)):
    p = pagina(b"")
    a = _dict(Type=NameObject("/Annot"), Subtype=NameObject(subtype),
              Rect=ArrayObject([NumberObject(v) for v in rect]))
    if flags is not None:
        a[NameObject("/F")] = NumberObject(flags)
    p[NameObject("/Annots")] = ArrayObject([p.escritor._add_object(a)])
    return p


def test_anotacao_visivel_conta():
    assert pageink.boxes(_anotada()) == [(380, 350, 440, 380)]
    assert pageink.boxes(_anotada(flags=4)) == [(380, 350, 440, 380)]              # só "imprimir"
    assert pageink.boxes(_anotada(flags=36)) == [(380, 350, 440, 380)]             # NoView, mas sai no papel


@pytest.mark.parametrize("p", [_anotada("/Link"), _anotada("/Popup"), _anotada(flags=2), _anotada(flags=32), _anotada(flags=38)])
def test_link_popup_e_anotacao_escondida_nao_contam(p):
    assert pageink.boxes(p) == []


def test_anotacao_que_nao_da_para_ler_da_none():
    p = _anotada()
    p[NameObject("/Annots")] = IndirectObject(999, 0, p.escritor)
    assert pageink.boxes(p) is None
    p = _anotada()
    del p["/Annots"][0].get_object()["/Rect"]
    assert pageink.boxes(p) is None


# ---------------------------------------------------------------- transparência
def moldura(w=60, h=30, visiveis=(), mascara=None, extra=None, **kv):
    """Imagem preta com máscara de transparência: só os pontos (coluna, linha) de `visiveis` aparecem.

    `kv` troca ou acrescenta chaves na máscara; `extra`, na própria imagem.
    """
    alfa = bytearray(w * h)
    for x, y in visiveis:
        alfa[y * w + x] = 255
    base = {"Subtype": NameObject("/Image"), "ColorSpace": NameObject("/DeviceGray"), "Width": NumberObject(w),
            "Height": NumberObject(h), "BitsPerComponent": NumberObject(8)}
    mask = stream(bytes(alfa) if mascara is None else mascara, **{**base, **kv})
    return stream(bytes(w * h), **{**base, "SMask": mask, **(extra or {})})


BORDA = [(x, y) for x in range(60) for y in range(30) if x in (0, 59) or y in (0, 29)]
NA_PAGINA = b"q 600 0 0 300 0 100 cm /Im0 Do Q"          # cada ponto da imagem vira 10 x 10


def na_area(img, area):
    found = pageink.boxes(pagina(NA_PAGINA, resources=xobjects(Im0=img)), area)
    return [b for b in found if b[0] < area[2] and b[2] > area[0] and b[1] < area[3] and b[3] > area[1]]


def test_moldura_transparente_so_conta_onde_aparece():
    assert na_area(moldura(visiveis=BORDA), (200, 200, 400, 220)) == []         # o miolo é transparente
    assert na_area(moldura(visiveis=BORDA), (200, 100, 400, 105))               # a borda de baixo não é
    assert na_area(moldura(visiveis=BORDA), (0, 200, 5, 220))


def test_ponto_visivel_no_meio_da_moldura_conta_no_lugar_certo():
    img = moldura(visiveis=[(30, 5)])                    # linha 5 a partir do ALTO: y de 340 a 350
    assert na_area(img, (295, 335, 315, 355))
    assert na_area(img, (295, 150, 315, 170)) == []


@pytest.mark.parametrize("img", [
    moldura(mascara=b"\x00" * 10),                                              # máscara menor do que diz
    moldura(Decode=ArrayObject([NumberObject(1), NumberObject(0)])),            # invertida: 0 é opaco
    moldura(BitsPerComponent=NumberObject(4)),
    moldura(ColorSpace=NameObject("/DeviceRGB")),
    moldura(w=6000, h=6000, mascara=b"\x00"),                                   # grande demais para conferir
])
def test_mascara_que_nao_se_sabe_ler_conta_a_imagem_inteira(img):
    assert na_area(img, (200, 200, 400, 220))


@pytest.mark.parametrize("img", [
    moldura(Matte=ArrayObject([NumberObject(0)])),                              # cor já misturada com o fundo
    moldura(SMask=imagem()),
    moldura(DecodeParms=_dict(Predictor=NumberObject(15))),
    moldura(Filter=NameObject("/DCTDecode")),
    moldura(extra={"Mask": ArrayObject([NumberObject(0), NumberObject(0)])}),   # leitor antigo usa esta, não a SMask
    moldura(extra={"Alternates": ArrayObject()}),                               # no papel pode sair outra imagem
    moldura(extra={"SMaskInData": NumberObject(1)}),
    moldura(extra={"SMask": NumberObject(3)}),
    moldura(Width=NumberObject(0)),
    imagem(),
])
def test_o_que_pode_mostrar_ponto_transparente_conta_a_imagem_inteira(img):
    assert na_area(img, (200, 200, 400, 220))


def test_mascara_comprimida_e_decode_normal_valem():
    comprimida = moldura(visiveis=BORDA)["/SMask"].flate_encode()
    normal = moldura(visiveis=BORDA, Decode=ArrayObject([NumberObject(0), NumberObject(1)]))
    for img in (moldura(extra={"SMask": comprimida}), normal):
        assert na_area(img, (200, 200, 400, 220)) == []
        assert na_area(img, (200, 100, 400, 105))


def test_alfa_quase_zero_ja_conta():
    alfa = bytearray(60 * 30)
    alfa[15 * 60 + 30] = 1
    assert na_area(moldura(mascara=bytes(alfa)), (295, 240, 315, 260))


def test_folga_de_um_ponto_da_imagem():
    img = moldura(visiveis=[(30, 5)])                    # x de 300 a 310, y de 340 a 350; a folga dá mais 10 pt
    assert na_area(img, (311, 341, 319, 349)) and na_area(img, (301, 351, 309, 359))
    assert na_area(img, (321, 341, 329, 349)) == [] and na_area(img, (301, 361, 309, 369)) == []


def _visto(conteudo, img, x, y, **outros):
    """Se o que aparece da imagem ocupa o ponto (x, y) da página."""
    area = (x - 1, y - 1, x + 1, y + 1)
    found = pageink.boxes(pagina(conteudo, resources=xobjects(Im0=img, **outros)), area)
    return any(b[0] < area[2] and b[2] > area[0] and b[1] < area[3] and b[3] > area[1] for b in found)


# o ponto (50, 5) da imagem de 60 x 30, perto do canto de cima à direita, em cada posição da imagem na página
@pytest.mark.parametrize("cm, visivel, vazios", [
    (b"600 0 0 300 0 100", (505, 345), [(95, 345), (505, 155), (95, 155)]),
    (b"-600 0 0 300 600 100", (95, 345), [(505, 345), (505, 155), (95, 155)]),          # espelhada na horizontal
    (b"600 0 0 -300 0 400", (505, 155), [(505, 345), (95, 345), (95, 155)]),            # espelhada na vertical
    (b"-600 0 0 -300 600 400", (95, 155), [(505, 345), (95, 345), (505, 155)]),         # de cabeça para baixo
    (b"0 600 -300 0 400 100", (155, 605), [(345, 605), (155, 195), (345, 195)]),        # um quarto de volta
])
def test_imagem_girada_ou_espelhada(cm, visivel, vazios):
    img = moldura(visiveis=[(50, 5)])
    conteudo = b"q " + cm + b" cm /Im0 Do Q"
    assert _visto(conteudo, img, *visivel)
    assert not any(_visto(conteudo, img, *v) for v in vazios)


def test_imagem_inclinada_nunca_perde_ponto_visivel():
    img, m = moldura(visiveis=[(50, 5), (3, 20)]), (400.0, 250.0, -130.0, 200.0, 150.0, 60.0)
    conteudo = b"q 400 250 -130 200 150 60 cm /Im0 Do Q"
    for coluna, linha in ((50, 5), (3, 20)):
        assert _visto(conteudo, img, *pageink._apply(m, (coluna + .5) / 60, 1 - (linha + .5) / 30))
    assert not _visto(conteudo, img, *pageink._apply(m, 0.5, 0.5))


def test_imagem_achatada_conta_inteira():
    assert _visto(b"q 600 0 0 0 0 100 cm /Im0 Do Q", moldura(), 300, 100)


def test_imagem_transparente_dentro_de_formulario():
    f = formulario(NA_PAGINA, matrix=(0.5, 0, 0, 0.5, 100, 50), resources=xobjects(Im0=moldura(visiveis=[(50, 5)])))
    conteudo = b"q 1 0 0 1 0 200 cm /F0 Do Q"
    assert _visto(conteudo, imagem(), 100 + 505 / 2, 250 + 345 / 2, F0=f)
    assert not _visto(conteudo, imagem(), 100 + 95 / 2, 250 + 345 / 2, F0=f)


def test_mascara_do_estado_grafico_conta_a_imagem_inteira():
    res = _dict(XObject=_dict(Im0=moldura()), ExtGState=_dict(
        G1=_dict(SMask=_dict(S=NameObject("/Luminosity"))), G2=_dict(SMask=NameObject("/None"))))
    visto = lambda data: pageink.boxes(pagina(data + NA_PAGINA, resources=res), (200, 200, 400, 220))
    assert visto(b"/G1 gs ")
    assert visto(b"q /G1 gs Q ") == []
    assert visto(b"/G1 gs /G2 gs ") == []


def test_so_abre_a_mascara_de_imagem_que_toca_a_area(monkeypatch):
    img, lidas = moldura(), []
    classe = type(img["/SMask"])
    ler = classe.get_data
    monkeypatch.setattr(classe, "get_data", lambda s: lidas.append(s is img["/SMask"]) or ler(s))
    p = pagina(NA_PAGINA, resources=xobjects(Im0=img))
    assert pageink.boxes(p, (200, 500, 400, 520)) == [(0, 100, 600, 400)] and not any(lidas)
    assert pageink.boxes(p, (200, 200, 400, 220)) == [] and any(lidas)


def test_sem_area_a_imagem_conta_inteira():
    assert caixas(NA_PAGINA, resources=xobjects(Im0=moldura())) == [(0, 100, 600, 400)]
