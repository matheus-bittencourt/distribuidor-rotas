"""Número da zona no envelope ("ROTA NORTE  3/24"), nas páginas das intimações que o app gera.

Na página do aviso de recebimento, o bloco do destinatário é impresso de cabeça para baixo e é ele que aparece na
janela do envelope. O número vai na linha do rótulo DESTINATÁRIO, à direita dele na leitura, dentro da largura do
próprio bloco. A posição é medida em cada página; sem o bloco ou sem espaço livre, a página não é carimbada. Espaço
livre é sem texto, sem imagem e sem desenho (o código de barras), e conferido: o que não dá para ler não é carimbado.
São duas leituras do texto: a do pypdf, em linhas, diz qual é o rótulo e o bloco, e portanto onde carimbar; a nossa
(`_Reader`) mede onde cada palavra aparece, com a fonte e o espaçamento dela, e diz se o lugar está livre.
Texto que se lê como branco sem ser um espaço da fonte (letra que não se sabe decodificar) conta como tinta.
Nada do texto original é coberto, e o arquivo enviado não é alterado. O nome vem sempre depois de "ROTA": solto ao lado
de DESTINATÁRIO, o nome do entregador parece o de quem recebe.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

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


def _em(char: str) -> float:
    """Largura aproximada de uma letra, em corpos, com folga: maiúsculas largas contam como largas."""
    return 0.30 if char in " .,:;'|!il" else 0.57 if char.isdigit() else 0.70 if char.isupper() else 0.55


@dataclass
class Run:
    """Uma linha de texto como o pypdf a lê, medida por alto a partir do começo dela."""
    text: str
    x: float
    y: float
    size: float
    flipped: bool      # de cabeça para baixo (180°)

    @property
    def box(self) -> tuple[float, float, float, float]:
        """Caixa aproximada (x0, y0, x1, y1), com folga."""
        w = sum(_em(c) for c in self.text) * self.size
        if self.flipped:
            return self.x - w, self.y - 0.75 * self.size, self.x, self.y + 0.2 * self.size
        return self.x, self.y - 0.2 * self.size, self.x + w, self.y + 0.75 * self.size


@dataclass
class Slot:
    start: float       # x onde o número começa (o texto corre para a esquerda na página, pois está girado)
    end: float         # limite do bloco do destinatário
    y: float           # linha de base do rótulo


@dataclass
class Word:
    """Letras seguidas, sem espaço entre elas, onde aparecem na página."""
    box: tuple[float, float, float, float]
    y: float           # linha de base, sem a elevação (Ts)
    flipped: bool
    unread: bool       # tem letra que a fonte lê como branco sem ser espaço: pode ser tinta


class _Font:
    """O que cada código de uma fonte põe na página: (é espaço, não se sabe ler, avanço mínimo, avanço máximo, caixa).

    Medidas em corpos; a caixa (x0, y0, x1, y1) é a da tinta, a partir de onde a letra começa. Sem a largura na fonte,
    o avanço fica entre zero e uma largura folgada.
    """

    two_bytes = False

    def __init__(self, resource):
        from pypdf.generic._font import Font    # interno do pypdf 7; aqui dentro para, se faltar, só não haver carimbo

        self.resource = resource
        self.glyphs: dict[str, tuple] = {}
        self.encoding, self.mapping, self.widths = {}, {}, {}
        self.default = None                     # largura dos códigos fora da tabela, quando o arquivo a declara
        self.scale, self.bottom, self.top = 0.001, -0.2, 0.75
        self.type3 = resource is not None and resource.get("/Subtype") == "/Type3"
        self.box = None                         # Type3: a caixa que contém qualquer letra da fonte, se declarada
        if resource is None:
            return
        font = Font.from_font_resource(resource)
        self.encoding, self.mapping = font.encoding, font.character_map
        self.two_bytes = isinstance(font.encoding, str)      # Identity-H e afins
        named = resource["/Encoding"] if "/Encoding" in resource else None
        owner = resource                        # quem tem o /FontDescriptor
        if resource.get("/Subtype") == "/Type0":
            if isinstance(named, str) and named.endswith("-V"):
                raise ValueError("escrita vertical")
            owner = resource["/DescendantFonts"][0].get_object()
            if named == "/Identity-H":          # nos outros mapas o código não é o índice da tabela de larguras
                self.widths = font.character_widths
                self.default = float(owner["/DW"]) if "/DW" in owner else 1000.0
        elif self.type3:
            # o pypdf não lê as larguras de toda Type3, nem a matriz, que diz quanto elas valem
            self.matrix = matrix = pageink._matrix(resource["/FontMatrix"])
            first = int(resource["/FirstChar"])
            self.widths = {chr(first + i): w for i, w in enumerate(resource["/Widths"])}
            self.scale = abs(matrix[0])
            self.box = self._scaled(resource["/FontBBox"] if "/FontBBox" in resource else ())
            self.names = self._glyph_names(named)
            return
        else:
            self.widths = font.character_widths
        descriptor = owner["/FontDescriptor"] if "/FontDescriptor" in owner else {}
        read = "/Widths" in resource and any(len(k) == 1 for k in self.widths)       # o pypdf recusa tabela com defeito
        if owner is resource and read and "/MissingWidth" in descriptor:
            self.default = float(descriptor["/MissingWidth"])
        self._heights(descriptor)

    def _heights(self, descriptor) -> None:
        """Altura das letras: a estimativa ou, se for maior, a que a fonte declara."""
        up, down = (float(descriptor[k]) if k in descriptor else 0.0 for k in ("/Ascent", "/Descent"))
        if not up and not down and "/FontBBox" in descriptor:
            # só na falta das duas: nas fontes comuns a caixa é bem maior que as letras
            _, down, _, up = (float(v) for v in descriptor["/FontBBox"])
        # há quem escreva /Descent sem o sinal
        self.bottom, self.top = min(self.bottom, -abs(down) / 1000), max(self.top, up / 1000)

    def _scaled(self, corners) -> tuple | None:
        """Caixa de uma Type3 em corpos; None se faltar ou não tiver área ([0 0 0 0] quer dizer "não sei")."""
        if len(corners) != 4:
            return None
        x0, y0, x1, y1 = (float(v) for v in corners)
        if x0 == x1 or y0 == y1:
            return None
        return pageink._bbox([pageink._apply(self.matrix, x, y) for x in (x0, x1) for y in (y0, y1)])

    @staticmethod
    def _glyph_names(encoding) -> dict[str, str]:
        """Type3: o nome do desenho de cada código, pelas /Differences."""
        names, code = {}, 0
        known = isinstance(encoding, DictionaryObject) and "/Differences" in encoding
        for item in encoding["/Differences"] if known else ():
            if isinstance(item, str):
                names[chr(code)] = item
                code += 1
            else:
                code = int(item)
        return names

    def _drawn_box(self, code: str) -> tuple:
        """Caixa de uma letra Type3: a da fonte ou, sem ela, a que o operador d1 do desenho declara."""
        if self.box is not None:
            return self.box
        procs = self.resource["/CharProcs"]
        if self.names.get(code) in procs:
            operations = ContentStream(procs[self.names[code]], None).operations
            box = self._scaled(next((operands[2:] for operands, op in operations if op == b"d1"), ()))
            if box is not None:
                return box
        raise ValueError("letra Type3 sem tamanho declarado")

    def codes(self, raw: bytes) -> list[str]:
        if not self.two_bytes:
            return [chr(x) for x in raw]
        if self.encoding == "utf-16-be":
            return [chr(int.from_bytes(raw[i:i + 2], "big")) for i in range(0, len(raw), 2)]
        return list(raw.decode(self.encoding, "replace"))

    def glyph(self, code: str) -> tuple:
        if code not in self.glyphs:
            char = code if self.two_bytes else self.encoding.get(ord(code), code)
            read = "".join(self.mapping.get(c, c) for c in char)
            # em fonte de dois bytes, só o /ToUnicode diz qual código é o espaço
            space = read in (" ", "\xa0") and (not self.two_bytes or code in self.mapping)
            unread = not read.strip() and not space
            guess = 1.0 if unread else min(1.0, sum(_em(c) for c in read))
            width = self.widths.get(code, self.default)
            low, high = (0.0, guess) if width is None else (float(width) * self.scale,) * 2
            box = 0.0, self.bottom, high or guess, self.top       # largura zero também pode ter tinta
            if self.type3 and not space:
                x0, y0, x1, y1 = self._drawn_box(code)
                if width is None:
                    high = max(high, x1)
                box = min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)
            self.glyphs[code] = space, unread, low, high, box
        return self.glyphs[code]


@dataclass(frozen=True)
class _State:
    """Estado gráfico que o texto usa; q e Q guardam e devolvem."""
    ctm: tuple = pageink._IDENTITY
    font: _Font | None = None
    size: float = 0.0
    char_space: float = 0.0
    word_space: float = 0.0
    stretch: float = 1.0
    leading: float = 0.0
    rise: float = 0.0


class _Reader:
    """Percorre o conteúdo da página uma vez, com cada formulário no próprio lugar (q, Matrix, operadores, Q).

    Junta em `words` o que cada operador de texto põe na página e em `flat` os operadores, para o pypdf ler as linhas:
    sozinho, ele mede o texto de um formulário sem a Matrix dele nem o cm de fora, e não lê o formulário sem /Resources.
    """

    def __init__(self, page):
        self.page = page
        self.words: list[Word] = []
        self.ops: list = []
        self.names = DictionaryObject()                      # o mesmo /F1 pode ser outra fonte dentro de um formulário
        self.fonts: dict[int, tuple[NameObject, _Font]] = {}      # por recurso: cada fonte é lida uma vez
        self.drawn = 0
        if "/Contents" in page:
            self._walk(page["/Contents"], page["/Resources"] if "/Resources" in page else {}, _State(), 0)

    def flat(self) -> ContentStream:
        stream = ContentStream(None, self.page.pdf)
        stream.operations = self.ops
        stream[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): self.names})
        return stream

    def _font(self, resources, name) -> tuple[NameObject, _Font]:
        found = resources["/Font"][name] if "/Font" in resources and name in resources["/Font"] else None
        if id(found) not in self.fonts:
            alias = NameObject("/SemFonte" if found is None else f"/F{len(self.fonts)}")
            self.fonts[id(found)] = alias, _Font(found)      # _Font guarda o recurso: o id não é reaproveitado
            if found is not None:
                self.names[alias] = found
        return self.fonts[id(found)]

    def _walk(self, stream, resources, state: _State, depth: int) -> None:
        saved: list[_State] = []
        line, pen = pageink._IDENTITY, (0.0, 0.0)            # matriz do começo da linha e quanto já se andou nela
        for operands, op in ContentStream(stream, self.page.pdf, "bytes").operations:      # bytes: a fonte decodifica
            if op == b"q":
                saved.append(state)
            elif op == b"Q":
                if not saved:          # Q sobrando não desfaz nada, nem o estado de quem chamou o formulário
                    continue
                state = saved.pop()
            elif op == b"cm":
                state = replace(state, ctm=pageink._mult(pageink._matrix(operands), state.ctm))
            elif op == b"Tf":
                name, font = self._font(resources, operands[0])
                operands = [name, *operands[1:]]
                state = replace(state, font=font, size=float(operands[1]))
            elif op == b"gs":
                if "/Font" in resources["/ExtGState"][operands[0]]:
                    raise ValueError("fonte escolhida pelo estado gráfico")
            elif op == b"Tc":
                state = replace(state, char_space=float(operands[0]))
            elif op == b"Tw":
                state = replace(state, word_space=float(operands[0]))
            elif op == b"Tz":
                state = replace(state, stretch=float(operands[0]) / 100)
            elif op == b"TL":
                state = replace(state, leading=float(operands[0]))
            elif op == b"Ts":
                state = replace(state, rise=float(operands[0]))
            elif op == b"BT":
                line, pen = pageink._IDENTITY, (0.0, 0.0)
            elif op == b"Tm":
                line, pen = pageink._matrix(operands), (0.0, 0.0)
            elif op in (b"Td", b"TD"):
                x, y = (float(v) for v in operands)
                if op == b"TD":
                    state = replace(state, leading=-y)
                line, pen = pageink._mult((1, 0, 0, 1, x, y), line), (0.0, 0.0)
            elif op in (b"T*", b"'", b'"'):
                if op == b'"':
                    state = replace(state, word_space=float(operands[0]), char_space=float(operands[1]))
                line, pen = pageink._mult((1, 0, 0, 1, 0, -state.leading), line), (0.0, 0.0)
                if op != b"T*":
                    pen = self._show(operands[-1:], state, line, pen)
            elif op in (b"Tj", b"TJ"):
                pen = self._show(operands[0] if op == b"TJ" else operands[:1], state, line, pen)
            elif op == b"INLINE IMAGE":
                continue
            elif op == b"Do":
                self._form(resources["/XObject"][operands[0]], resources, state, depth)
                continue
            self.ops.append((operands, op))
        if depth:
            self.ops.extend(([], b"Q") for _ in saved)

    def _form(self, obj, resources, state: _State, depth: int) -> None:
        if obj["/Subtype"] != "/Form":
            return
        self.drawn += 1
        if depth >= pageink.MAX_DEPTH or self.drawn > MAX_FORMS:
            raise ValueError("formulários demais para conferir")
        matrix = pageink._matrix(obj["/Matrix"]) if "/Matrix" in obj else pageink._IDENTITY
        self.ops.extend([([], b"q"), ([FloatObject(v) for v in matrix], b"cm")])
        self._walk(obj, obj["/Resources"] if "/Resources" in obj else resources,
                   replace(state, ctm=pageink._mult(matrix, state.ctm)), depth + 1)
        self.ops.append(([], b"Q"))

    def _show(self, items, state: _State, line: tuple, pen: tuple) -> tuple[float, float]:
        """Mede as strings (e os ajustes do TJ) a partir de `pen` e devolve onde a caneta parou.

        A caneta é um par (mínimo, máximo): os dois só diferem quando a fonte não diz as larguras.
        """
        low, high = pen
        font = state.font or self._font({}, None)[1]
        across, em = pageink._mult(line, state.ctm), state.size * state.stretch
        for item in items:
            if isinstance(item, (int, float)):
                low, high = low - item / 1000 * em, high - item / 1000 * em
                continue
            if isinstance(item, NameObject) or not isinstance(item, (str, bytes)):
                continue
            xs, ys, unread = [], [], False       # o que a palavra ocupa, na direção do texto e na altura
            for code in font.codes(bytes(getattr(item, "original_bytes", item))):
                space, unknown, least, most, (x0, y0, x1, y1) = font.glyph(code)
                if space:
                    self._word(xs, ys, unread, state, across)
                    xs, ys, unread = [], [], False
                else:
                    xs += (low + x0 * em, high + x0 * em, low + x1 * em, high + x1 * em)
                    ys += (y0, y1)
                    unread = unread or unknown
                gap = state.char_space + (state.word_space if code == " " and not font.two_bytes else 0.0)
                low, high = low + least * em + gap * state.stretch, high + most * em + gap * state.stretch
                low, high = min(low, high), max(low, high)
            self._word(xs, ys, unread, state, across)
        return low, high

    def _word(self, xs: list[float], ys: list[float], unread: bool, state: _State, across: tuple) -> None:
        if not xs:
            return
        x0, x1 = min(xs), max(xs)
        y0, y1 = state.rise + min(ys) * state.size, state.rise + max(ys) * state.size
        box = pageink._bbox([pageink._apply(across, x, y) for x in (x0, x1) for y in (y0, y1)])
        self.words.append(Word(box, across[5], across[0] < 0 and abs(across[0]) > abs(across[1]), unread))


def _run(text: str, cm, tm, size: float) -> Run:
    sx, sy, _, _, x, y = pageink._mult(tuple(tm), tuple(cm))
    return Run(text, x, y, size * (sx * sx + sy * sy) ** 0.5, sx < 0 and abs(sx) > abs(sy))


def _read(page) -> tuple[list[Run], list[Word]]:
    reader = _Reader(page)
    out: list[Run] = []

    def visit(text, cm, tm, _font, size):
        if text.strip():
            out.append(_run(text.strip(), cm, tm, size))

    page.extract_xform_text(reader.flat(), orientations=(0, 90, 180, 270), visitor_text=visit)
    return out, reader.words


def text_runs(page) -> list[Run]:
    return _read(page)[0]


def _overlaps(box, area) -> bool:
    return box[0] < area[2] and box[2] > area[0] and box[1] < area[3] and box[3] > area[1]


def _label_end(label: Run, words: list[Word]) -> float:
    """Até onde o rótulo vai de verdade: as palavras lidas que se seguem na linha dele, sem um vão maior que o corpo."""
    end = label.x
    line = [w for w in words if w.flipped and not w.unread and abs(w.y - label.y) <= 1 and w.box[2] <= label.x + 1]
    for w in sorted(line, key=lambda w: -w.box[2]):
        if w.box[2] < end - label.size:
            break
        end = min(end, w.box[0])
    return end


def _find(page) -> Slot | None:
    runs, words = _read(page)
    ink = None
    # o rótulo pode vir com espaços entre as letras, quando elas são desenhadas uma a uma
    for label in (r for r in runs if r.flipped and "".join(r.text.split()).upper().startswith("DESTINAT")):
        # linhas do bloco: alinhadas com o rótulo e logo "abaixo" dele na leitura (acima na página)
        block = [r for r in runs if r.flipped and abs(r.x - label.x) <= 3 and 5 < r.y - label.y <= 60]
        if len(block) < 2:
            continue
        start, end = label.box[0] - GAP, min(r.box[0] for r in block)
        reach = _label_end(label, words)
        if reach < start:          # rótulo espaçado, mais largo que a conta por alto: o número vai depois dele
            start = reach - GAP
        if start - end < MIN_ROOM:
            continue
        area = (end, label.y - 0.75 * MAX_SIZE, start, label.y + 0.25 * MAX_SIZE)
        if any(_overlaps(w.box, area) for w in words):
            continue
        if ink is None:          # uma vez por página, e só depois de achar lugar livre de texto: custa mais
            ink = pageink.boxes(page)
            if ink is None:
                return None
        if any(_overlaps(box, area) for box in ink):
            continue
        return Slot(start, end, label.y)
    return None


def find_slot(page) -> Slot | None:
    try:
        return _find(page)
    except Exception:          # sem saber o que há na página, não carimbar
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
