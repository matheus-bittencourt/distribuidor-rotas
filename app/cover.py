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
                calculated_at: str) -> list[PageObject]:
    """Capa do maço de uma rota e o verso dela. Sem `courier`, fica a linha para escrever o nome."""
    when = datetime.datetime.fromisoformat(calculated_at).strftime("%d/%m/%Y %H:%M")
    return _page([
        (f"ROTA {route}", 72, True, 700),
        (f"Quem leva: {courier or '_' * 24}", 28, True, 610),
        (f"Zona: {zone}", 20, False, 555),
        (f"{deliveries} {'entrega' if deliveries == 1 else 'entregas'}, {stops} {'parada' if stops == 1 else 'paradas'}",
         20, False, 520),
        (f"Calculado em {when}", 14, False, 470),
    ])


def divider(text: str) -> list[PageObject]:
    """Folha que separa um grupo do outro no maço das intimações de fora, e o verso dela."""
    return _page([(text, 28, True, 620)])
