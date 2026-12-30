"""O que uma página mostra além de texto: desenhos, imagens e anotações. Serve para o carimbo nunca cair em cima do
código de barras. Na dúvida, conta como visível; o que não dá para verificar vira None.

As caixas saem nas coordenadas do próprio conteúdo da página, as mesmas do texto em `stamp.text_runs`: MediaBox fora de
0,0 e /Rotate não mudam nada. O recorte é ignorado, para errar do lado seguro. Só o branco exato nos espaços de cor do
aparelho (cinza, RGB, CMYK) é invisível. Numa imagem com máscara de transparência que se sabe ler com certeza, só
conta a parte com algum alfa: o modelo real tem uma moldura transparente do tamanho do bloco do destinatário.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import ceil, floor, hypot

import numpy as np
from pypdf.generic import ArrayObject, ContentStream, StreamObject

Box = tuple[float, float, float, float]

MAX_DEPTH = 8          # formulário dentro de formulário
MAX_MASK = 4_000_000   # pontos de uma máscara de transparência; acima disso a imagem conta inteira
HAIRLINE = 0.25        # meia espessura mínima: a linha de espessura zero também aparece

_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_UNIT = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]      # onde uma imagem é desenhada, antes do cm
_FILL = {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
_STROKE = {b"S", b"s", b"B", b"B*", b"b", b"b*"}
_CLOSE = {b"s", b"b", b"b*"}
_WHITE = {"/DeviceGray": [1.0], "/DeviceRGB": [1.0, 1.0, 1.0], "/DeviceCMYK": [0.0, 0.0, 0.0, 0.0]}
_SHORT = {b"g": "/DeviceGray", b"rg": "/DeviceRGB", b"k": "/DeviceCMYK"}      # G, RG, K: o mesmo, para o traço
_POINTS = {b"l": 1, b"c": 3, b"v": 2, b"y": 2}               # pontos que cada trecho traz
_HIDDEN, _PRINT, _NOVIEW = 2, 4, 32                          # bits de /F numa anotação


@dataclass(frozen=True)
class _State:
    ctm: tuple = _IDENTITY
    fill_white: bool = False          # a cor inicial é preto
    stroke_white: bool = False
    fill_space: str | None = "/DeviceGray"      # None = espaço que não se sabe ler
    stroke_space: str | None = "/DeviceGray"
    width: float = 1.0
    soft_mask: bool = False           # máscara de transparência do estado gráfico (gs)


class Operations:
    """Operadores de cada conteúdo de uma página, interpretados uma vez só: é o que mais custa.

    As strings ficam em bytes, para a fonte decodificar; nomes e números não mudam com isso.
    """

    def __init__(self, pdf):
        self.pdf = pdf
        self.read: dict[int, tuple] = {}       # guarda também o objeto: assim o id não é reaproveitado

    def __call__(self, stream) -> list:
        stream = stream.get_object()
        if id(stream) not in self.read:
            self.read[id(stream)] = stream, ContentStream(stream, self.pdf, "bytes").operations
        return self.read[id(stream)][1]


def boxes(page, area: Box | None = None, operations: Operations | None = None) -> list[Box] | None:
    """Caixas (x0, y0, x1, y1) do que é visível e não é texto; None = não foi possível verificar.

    Com `area`, a imagem que a toca e tem transparência conta só pelo que aparece ali; sem `area`, conta inteira.
    `operations` reaproveita o que já foi interpretado da mesma página.
    """
    try:
        operations = operations or Operations(page.pdf)
        out: list[Box] = []
        if "/Contents" in page:
            contents = page["/Contents"]
            parts = contents if isinstance(contents, ArrayObject) else [contents]
            if not all(isinstance(p.get_object(), StreamObject) for p in parts):
                return None
            resources = page["/Resources"] if "/Resources" in page else {}
            _walk(contents, resources, _State(), page, 0, out, area, operations)
        if "/Annots" in page:
            _annotations(page["/Annots"], out)
        return out
    except Exception:          # qualquer defeito no arquivo: não carimbar
        return None


def _annotations(annots, out: list[Box]) -> None:
    for ref in annots:
        a = ref.get_object()
        flags = int(a["/F"]) if "/F" in a else 0
        # NoView com Print some da tela mas sai no papel; sem Print, não aparece em lugar nenhum. As demais sem Print
        # não sairiam no papel, mas continuam contando, por segurança.
        unseen = flags & _HIDDEN or (flags & _NOVIEW and not flags & _PRINT)
        if a.get("/Subtype") in ("/Link", "/Popup") or unseen:
            continue
        x0, y0, x1, y1 = (float(v) for v in a["/Rect"])
        out.append(_bbox([(x0, y0), (x1, y1)]))


def _device(space, resources) -> str | None:
    """O próprio espaço, se for um do aparelho e os recursos não o trocarem por outro (/DefaultRGB e afins)."""
    if space not in _WHITE:
        return None
    named = resources["/ColorSpace"] if "/ColorSpace" in resources else {}
    return None if "/Default" + space[len("/Device"):] in named else str(space)


def _image(image, resources, state: _State, area: Box | None) -> list[Box]:
    """O que uma imagem mostra: a caixa inteira ou, se der para ler a transparência dela, só o que aparece na área."""
    whole = _bbox([_apply(state.ctm, *p) for p in _UNIT])
    # abrir a máscara custa: só quando a resposta interessa
    if area is None or state.soft_mask or not _overlap(whole, area):
        return [whole]
    try:
        alpha = _alpha(image, resources)
        a, b, c, d, e, f = state.ctm
        det = a * d - b * c
        if alpha is None or not det:
            return [whole]
        # a área em pontos da imagem (a linha 0 é o alto, y = 1) e, em volta, um ponto a mais: a interpolação espalha
        rows, cols = alpha.shape
        u0, v0, u1, v1 = _bbox([((d * (x - e) - c * (y - f)) / det * cols, (1 - (a * (y - f) - b * (x - e)) / det) * rows)
                                for x in (area[0], area[2]) for y in (area[1], area[3])])
        left, top = max(floor(u0) - 1, 0), max(floor(v0) - 1, 0)
        ys, xs = np.nonzero(alpha[top:max(ceil(v1) + 1, 0), left:max(ceil(u1) + 1, 0)])
        if not len(xs):
            return []
        x0, x1 = (left + int(xs.min()) - 1) / cols, (left + int(xs.max()) + 2) / cols
        y0, y1 = 1 - (top + int(ys.max()) + 2) / rows, 1 - (top + int(ys.min()) - 1) / rows
        return [_bbox([_apply(state.ctm, x, y) for x in (x0, x1) for y in (y0, y1)])]
    except Exception:          # máscara com defeito: a imagem conta inteira
        return [whole]


def _alpha(image, resources) -> np.ndarray | None:
    """Transparência da imagem, ponto a ponto (0 = não aparece); None se houver qualquer dúvida sobre ela."""
    # /Mask: leitor antigo usa esta. /Alternates e /OPI: no papel pode sair outra imagem. /SMaskInData: outra máscara
    if "/SMask" not in image or any(k in image for k in ("/Mask", "/ImageMask", "/Alternates", "/OPI", "/SMaskInData")):
        return None
    mask = image["/SMask"]
    # /Matte: a cor já vem misturada com um fundo. /F: os dados estão em outro arquivo
    if any(k in mask for k in ("/Matte", "/SMask", "/Mask", "/ImageMask", "/DecodeParms", "/F")):
        return None
    if "/Filter" in mask and mask["/Filter"] not in ("/FlateDecode", ["/FlateDecode"]):
        return None
    if "/Decode" in mask and [float(v) for v in mask["/Decode"]] != [0.0, 1.0]:
        return None
    if mask["/BitsPerComponent"] != 8 or _device(mask["/ColorSpace"], resources) != "/DeviceGray":
        return None
    cols, rows = int(mask["/Width"]), int(mask["/Height"])
    if cols < 1 or rows < 1 or cols * rows > MAX_MASK:
        return None
    data = mask.get_data()
    return np.frombuffer(data, np.uint8).reshape(rows, cols) if len(data) == cols * rows else None


def _walk(stream, resources, state: _State, page, depth: int, out: list[Box], area: Box | None,
          operations: Operations) -> None:
    """Percorre um conteúdo (da página ou de um formulário) e junta em `out` o que ele pinta."""
    saved: list[_State] = []
    path: list[list[list]] = []       # subcaminhos > trechos > pontos, já transformados
    start = current = None
    for operands, op in operations(stream):
        if op == b"q":
            saved.append(state)
        elif op == b"Q":
            if saved:
                state = saved.pop()
        elif op == b"cm":
            state = replace(state, ctm=_mult(_matrix(operands), state.ctm))
        elif op == b"w":
            state = replace(state, width=abs(float(operands[0])))
        elif op == b"gs":
            extra = resources["/ExtGState"][operands[0]]
            if "/LW" in extra:
                state = replace(state, width=abs(float(extra["/LW"])))
            if "/SMask" in extra:
                state = replace(state, soft_mask=extra["/SMask"] != "/None")
        elif op.lower() in _SHORT:
            space, side = _SHORT[op.lower()], "stroke" if op.isupper() else "fill"
            white = [float(v) for v in operands] == _WHITE[space]
            state = replace(state, **{f"{side}_white": white, f"{side}_space": _device(space, resources)})
        elif op.lower() == b"cs":            # trocar de espaço volta à cor inicial dele, que não é branca
            side = "stroke" if op.isupper() else "fill"
            state = replace(state, **{f"{side}_white": False, f"{side}_space": _device(operands[0], resources)})
        elif op.lower() in (b"sc", b"scn"):
            side = "stroke" if op.isupper() else "fill"
            space = _device(getattr(state, f"{side}_space"), resources)
            white = (space is not None and all(isinstance(v, (int, float)) for v in operands)
                     and [float(v) for v in operands] == _WHITE[space])
            state = replace(state, **{f"{side}_white": white})
        elif op == b"m":
            x, y = (float(v) for v in operands)
            start = current = _apply(state.ctm, x, y)
            path.append([])
        elif op in _POINTS:
            if current is None or len(operands) != 2 * _POINTS[op]:
                raise ValueError("caminho quebrado")
            points = [_apply(state.ctm, float(x), float(y)) for x, y in zip(operands[::2], operands[1::2])]
            path[-1].append([current, *points])       # curva: os pontos de controle a contêm
            current = points[-1]
        elif op == b"h":
            if current is not None:
                path[-1].append([current, start])
                current = start
        elif op == b"re":
            x, y, w, h = (float(v) for v in operands)
            a, b, c, d = (_apply(state.ctm, *p) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h)))
            path.append([[a, b], [b, c], [c, d], [d, a]])
            start = current = a
        elif op in _FILL or op in _STROKE or op == b"n":
            if op in _CLOSE and current is not None:
                path[-1].append([current, start])
            if op in _FILL and not state.fill_white:
                out.extend(_bbox([p for segment in sub for p in segment]) for sub in path if sub)
            if op in _STROKE and not state.stroke_white:
                a, b, c, d = state.ctm[:4]
                dx = max(state.width / 2 * hypot(a, c), HAIRLINE)
                dy = max(state.width / 2 * hypot(b, d), HAIRLINE)
                for sub in path:
                    for segment in sub:
                        x0, y0, x1, y1 = _bbox(segment)
                        out.append((x0 - dx, y0 - dy, x1 + dx, y1 + dy))
            path, start, current = [], None, None
        elif op == b"INLINE IMAGE":
            out.append(_bbox([_apply(state.ctm, *p) for p in _UNIT]))
        elif op == b"sh":           # sombreamento pinta tudo o que o recorte deixar
            out.append(_bbox([(float(page.mediabox.left), float(page.mediabox.bottom)),
                              (float(page.mediabox.right), float(page.mediabox.top))]))
        elif op == b"Do":
            obj = resources["/XObject"][operands[0]]
            if obj["/Subtype"] == "/Image":
                out.extend(_image(obj, resources, state, area))
            elif obj["/Subtype"] == "/Form" and depth < MAX_DEPTH:
                matrix = _matrix(obj["/Matrix"]) if "/Matrix" in obj else _IDENTITY
                _walk(obj, obj["/Resources"] if "/Resources" in obj else resources,
                      replace(state, ctm=_mult(matrix, state.ctm)), page, depth + 1, out, area, operations)
            else:
                raise ValueError("objeto que não dá para verificar")


def _matrix(values) -> tuple:
    a, b, c, d, e, f = (float(v) for v in values)
    return a, b, c, d, e, f


def _mult(m: tuple, n: tuple) -> tuple:
    """m aplicada primeiro, depois n."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F


def _apply(m: tuple, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _overlap(box: Box, area: Box) -> bool:
    return box[0] < area[2] and box[2] > area[0] and box[1] < area[3] and box[3] > area[1]


def _bbox(points) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)
