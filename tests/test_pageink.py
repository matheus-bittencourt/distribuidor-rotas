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
