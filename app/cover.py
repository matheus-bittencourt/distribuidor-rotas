"""Folhas que o app põe no maço das intimações: a capa de cada rota e a separadora do PDF de fora.

Cada uma sai com o verso em branco, para a impressão frente e verso não desalinhar as intimações. A capa leva só o
código da rota, quem leva, a zona, a contagem e a hora do cálculo: nenhum dado de devedor. Fontes do próprio leitor
de PDF (Helvetica e Helvetica-Bold, em cp1252): o que não existe nelas sai como "?".
"""
from __future__ import annotations

import datetime
import unicodedata

from pypdf import PageObject
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

WIDTH, HEIGHT = 595, 842     # A4, mesmo que as intimações tenham outro tamanho
MARGIN = 60

# larguras (milésimos do corpo) dos caracteres de " " a "~", na ordem, das duas fontes
_REGULAR = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10,
    278, 278, 584, 584, 584, 556, 1015,
    667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944,
    667, 667, 611, 278, 278, 278, 469, 556, 333,
    556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722,
    500, 500, 500, 334, 260, 334, 584)
_BOLD = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10,
    333, 333, 584, 584, 584, 611, 975,
    722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944,
    667, 667, 611, 333, 278, 333, 584, 556, 333,
    556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778,
    556, 556, 500, 389, 280, 389, 584)


def _width(text: str, size: float, bold: bool) -> float:
    """Largura do texto na página. A letra acentuada mede como a sem acento; o que não está na tabela, um corpo."""
    table = _BOLD if bold else _REGULAR
    total = 0
    for char in text:
        i = ord(unicodedata.normalize("NFD", char)[0]) - 32
        total += table[i] if 0 <= i < len(table) else 1000
    return total * size / 1000


def _clean(text: str) -> str:
    """Só o que a fonte escreve, numa linha."""
    text = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    return " ".join(text.split()).encode("cp1252", "replace").decode("cp1252")


def _start(text: str, size: float, tail: str = "") -> str:
    """O maior começo do texto que, com `tail`, cabe numa linha em negrito."""
    n = 0
    while n < len(text) and _width(text[:n + 1] + tail, size, True) <= WIDTH - 2 * MARGIN:
        n += 1
    return text[:n]


def _courier_lines(courier: str) -> tuple[list[str], int]:
    """"Quem leva: NOME" e o corpo: uma linha a 28 se couber; senão duas, no maior corpo de 28 a 18 em que as duas
    cabem; senão duas a 18, cortadas com "…". Sem letra nem número que a fonte escreva, a linha para escrever."""
    name = _clean(courier)
    if not any(c.isalnum() for c in name):
        return [f"Quem leva: {'_' * 24}"], 28         # passa um pouco da largura: `_page` diminui
    text = f"Quem leva: {name}"
    words = text.split()
    fits = lambda t, size: _width(t, size, True) <= WIDTH - 2 * MARGIN
    if fits(text, 28):
        return [text], 28
    for size in range(28, 17, -1):
        n = 1                                          # palavras na primeira linha
        while n < len(words) - 1 and fits(" ".join(words[:n + 1]), size):
            n += 1
        first, rest = " ".join(words[:n]), " ".join(words[n:])
        if fits(first, size) and fits(rest, size):
            return [first, rest], size
    if not fits(words[n], 18):                         # palavra maior que a linha: parte no meio dela
        first = _start(text, 18).rstrip()
        rest = text[len(first):].lstrip()
    if not fits(rest, 18):
        rest = _start(rest, 18, "…").rstrip() + "…"
    return [first, rest], 18


def _page(lines: list[tuple[str, float, bool, float]]) -> list[PageObject]:
    """Folha e verso. Cada linha é (texto, corpo, negrito, altura); a que não cabe na largura sai com corpo menor."""
    data = []
    for text, size, bold, y in lines:
        text = _clean(text)
        wide = _width(text, size, bold)
        if wide > WIDTH - 2 * MARGIN:
            size *= (WIDTH - 2 * MARGIN) / wide
        raw = text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        data.append(b"BT /F%d %.3f Tf 1 0 0 1 %d %d Tm (%s) Tj ET\n" % (2 if bold else 1, size, MARGIN, y, raw))
    fonts = DictionaryObject()
    for key, base in (("/F1", "/Helvetica"), ("/F2", "/Helvetica-Bold")):
        fonts[NameObject(key)] = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(base), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    front = PageObject.create_blank_page(width=WIDTH, height=HEIGHT)
    front[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    stream = DecodedStreamObject()
    stream.set_data(b"".join(data))
    front[NameObject("/Contents")] = stream
    return [front, PageObject.create_blank_page(width=WIDTH, height=HEIGHT)]


def route_cover(route: str, courier: str, zone: str, deliveries: int, stops: int,
                calculated_at: str, in_bundle: int | None = None) -> list[PageObject]:
    """Capa do maço de uma rota e o verso dela. Sem `courier`, fica a linha para escrever o nome. `in_bundle` é
    quantas das entregas têm intimação neste maço; a capa só diz quando é menos (ou outro número) que o total."""
    when = datetime.datetime.fromisoformat(calculated_at).strftime("%d/%m/%Y %H:%M")
    names, size = _courier_lines(courier)
    gap = round(1.2 * size)
    down = gap * (len(names) - 1)                      # o nome em duas linhas empurra o resto para baixo
    lines = [(f"ROTA {route}", 72, True, 700)]
    lines += [(name, size, True, 610 - gap * i) for i, name in enumerate(names)]
    lines += [
        (f"Zona: {zone}", 20, False, 555 - down),
        (f"{deliveries} {'entrega' if deliveries == 1 else 'entregas'}, {stops} {'parada' if stops == 1 else 'paradas'}",
         20, False, 520 - down),
    ]
    if in_bundle is not None and in_bundle != deliveries:
        lines.append((f"{in_bundle} {'intimação' if in_bundle == 1 else 'intimações'} neste maço",
                      20, False, 492 - down))
    lines.append((f"Calculado em {when}", 14, False, 470 - down))
    return _page(lines)


def divider(text: str) -> list[PageObject]:
    """Folha que separa um grupo do outro no maço das intimações de fora, e o verso dela."""
    return _page([(text, 28, True, 620)])
