"""Número da zona no envelope ("ROTA NORTE  3/24"), nas páginas das intimações que o app gera.

Na página do aviso de recebimento, o bloco do destinatário é impresso de cabeça para baixo e é ele que aparece na
janela do envelope. O número vai na linha do rótulo DESTINATÁRIO, à direita dele na leitura, dentro da largura do
próprio bloco. A posição é medida em cada página; sem o bloco ou sem espaço livre, a página não é carimbada. Espaço
livre é sem texto, sem imagem e sem desenho (o código de barras), e conferido: o que não dá para ler não é carimbado.
Texto dentro de formulário (XObject) é medido onde aparece na página.
Nada do texto original é coberto, e o arquivo enviado não é alterado. O nome vem sempre depois de "ROTA": solto ao lado
de DESTINATÁRIO, o nome do entregador parece o de quem recebe.
"""
from __future__ import annotations

from dataclasses import dataclass

from pypdf import PageObject
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

from . import pageink

MAX_SIZE, MIN_SIZE = 12.0, 7.0
GAP = 8.0             # respiro (pt) entre o rótulo e o número
MIN_ROOM = 50.0       # menos que isso não comporta um número legível
MAX_FORMS = 500       # formulários desenhados numa página; acima disso não se confere

# larguras (milésimos do corpo) da Helvetica-Bold para o que o carimbo usa; o resto vale a média das maiúsculas
_BOLD = {" ": 278, "/": 278, ".": 278, "-": 333, "(": 333, ")": 333, "I": 278, "J": 556, "M": 833, "W": 944,
         **{c: 556 for c in "0123456789"}}


@dataclass
class Run:
    text: str
    x: float
    y: float
    size: float
    flipped: bool      # de cabeça para baixo (180°)

    @property
    def box(self) -> tuple[float, float, float, float]:
        """Caixa aproximada (x0, y0, x1, y1), com folga: letras maiúsculas largas contam como largas."""
        w = sum(0.30 if c in " .,:;'|!il" else 0.57 if c.isdigit() else 0.70 if c.isupper() else 0.55 for c in self.text) * self.size
        if self.flipped:
            return self.x - w, self.y - 0.75 * self.size, self.x, self.y + 0.2 * self.size
        return self.x, self.y - 0.2 * self.size, self.x + w, self.y + 0.75 * self.size


@dataclass
class Slot:
    start: float       # x onde o número começa (o texto corre para a esquerda na página, pois está girado)
    end: float         # limite do bloco do destinatário
    y: float           # linha de base do rótulo


def _has_forms(page) -> bool:
    resources = page["/Resources"] if "/Resources" in page else {}
    xobjects = resources["/XObject"] if "/XObject" in resources else {}
    return any(x.get_object().get("/Subtype") == "/Form" for x in xobjects.values())


def _inline_forms(page) -> ContentStream:
    """O conteúdo da página com cada formulário escrito no próprio lugar (q, Matrix, operadores, Q).

    O pypdf mede o texto de um formulário sem a Matrix dele nem o cm de fora, e não lê o formulário sem /Resources;
    escrito no lugar, todo texto sai nas coordenadas da página.
    """
    ops: list = []
    fonts = DictionaryObject()
    names: dict[int, NameObject] = {}       # o mesmo /F1 pode ser outra fonte dentro de um formulário
    drawn = 0

    def font(resources, name) -> NameObject:
        if "/Font" not in resources or name not in resources["/Font"]:
            return NameObject("/SemFonte")
        found = resources["/Font"][name]
        if id(found) not in names:
            names[id(found)] = NameObject(f"/F{len(names)}")
            fonts[names[id(found)]] = found
        return names[id(found)]

    def walk(stream, resources, depth: int) -> None:
        nonlocal drawn
        saved = 0
        for operands, op in ContentStream(stream, page.pdf).operations:
            if op == b"q":
                saved += 1
            elif op == b"Q":
                if saved:
                    saved -= 1
                elif depth:            # Q sobrando no formulário não desfaz o estado de quem o chamou
                    continue
            elif op == b"Tf" and operands:
                operands = [font(resources, operands[0]), *operands[1:]]
            elif op == b"INLINE IMAGE":
                continue
            elif op == b"Do":
                obj = resources["/XObject"][operands[0]]
                if obj["/Subtype"] != "/Form":
                    continue
                drawn += 1
                if depth >= pageink.MAX_DEPTH or drawn > MAX_FORMS:
                    raise ValueError("formulários demais para conferir")
                matrix = obj["/Matrix"] if "/Matrix" in obj else (1, 0, 0, 1, 0, 0)
                a, b, c, d, e, f = (FloatObject(float(v)) for v in matrix)
                ops.extend([([], b"q"), ([a, b, c, d, e, f], b"cm")])
                walk(obj, obj["/Resources"] if "/Resources" in obj else resources, depth + 1)
                ops.append(([], b"Q"))
                continue
            ops.append((operands, op))
        if depth:
            ops.extend(([], b"Q") for _ in range(saved))

    if "/Contents" in page:
        walk(page["/Contents"], page["/Resources"], 0)
    flat = ContentStream(None, page.pdf)
    flat.operations = ops
    flat[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    return flat


def text_runs(page) -> list[Run]:
    out: list[Run] = []

    def visit(text, cm, tm, _font, size):
        if not text.strip():
            return
        a, b, c, d, e, f = tm
        A, B, C, D, E, F = cm
        sx, sy = a * A + b * C, a * B + b * D
        out.append(Run(text.strip(), e * A + f * C + E, e * B + f * D + F, size * (sx * sx + sy * sy) ** 0.5,
                       sx < 0 and abs(sx) > abs(sy)))

    if _has_forms(page):
        page.extract_xform_text(_inline_forms(page), orientations=(0, 90, 180, 270), visitor_text=visit)
    else:
        page.extract_text(visitor_text=visit)
    return out


def _overlaps(box, area) -> bool:
    return box[0] < area[2] and box[2] > area[0] and box[1] < area[3] and box[3] > area[1]


def find_slot(page) -> Slot | None:
    try:
        runs = text_runs(page)
    except Exception:          # sem saber onde está o texto, não carimbar
        return None
    for label in (r for r in runs if r.flipped and r.text.upper().startswith("DESTINAT")):
        # linhas do bloco: alinhadas com o rótulo e logo "abaixo" dele na leitura (acima na página)
        block = [r for r in runs if r.flipped and abs(r.x - label.x) <= 3 and 5 < r.y - label.y <= 60]
        if len(block) < 2:
            continue
        start, end = label.box[0] - GAP, min(r.box[0] for r in block)
        if start - end < MIN_ROOM:
            continue
        area = (end, label.y - 0.75 * MAX_SIZE, start, label.y + 0.25 * MAX_SIZE)
        if any(r is not label and _overlaps(r.box, area) for r in runs):
            continue
        ink = pageink.boxes(page)          # só depois de achar lugar livre de texto: ler o desenho custa mais
        if ink is None or any(_overlaps(box, area) for box in ink):
            continue
        return Slot(start, end, label.y)
    return None


def _width(text: str, size: float) -> float:
    return sum(_BOLD.get(c, 700) for c in text) * size / 1000


def _tag(name: str) -> str:
    """"ana" -> "ROTA ANA"; quem já se chama "Rota 2" não ganha outra "ROTA"."""
    name = name.upper().strip()
    return name if not name or name == "ROTA" or name.startswith("ROTA ") else f"ROTA {name}"


def _fit(name: str, seq: str, room: float) -> tuple[str, float] | None:
    """Maior corpo em que cabe "NOME  N/total"; no menor, o nome é abreviado. O número nunca é cortado."""
    full = f"{name}  {seq}" if name else seq
    size = MAX_SIZE
    while size >= MIN_SIZE:
        if _width(full, size) <= room:
            return full, size
        size -= 0.5
    short = name
    while short:
        short = short[:-1].rstrip()
        if short == "ROTA":          # não sobrou nada do nome: vai só o número
            short = ""
        text = f"{short}.  {seq}" if short else seq
        if _width(text, MIN_SIZE) <= room:
            return text, MIN_SIZE
    return (seq, MIN_SIZE) if _width(seq, MIN_SIZE) <= room else None


def apply(page, slot: Slot, name: str, seq: str) -> bool:
    """Carimba a página (que já deve pertencer a um PdfWriter)."""
    fit = _fit(_tag(name), seq, slot.start - slot.end)
    if fit is None:
        return False
    text, size = fit
    raw = text.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    stream = DecodedStreamObject()
    stream.set_data(b"BT /StampF %.1f Tf 0 g -1 0 0 -1 %.2f %.2f Tm (%s) Tj ET\n" % (size, slot.start, slot.y, raw))
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica-Bold"),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    over = PageObject.create_blank_page(width=page.mediabox.width, height=page.mediabox.height)
    over[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/StampF"): font})})
    over[NameObject("/Contents")] = stream
    page.merge_page(over)
    return True
