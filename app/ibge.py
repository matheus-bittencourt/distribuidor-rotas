"""Endereços do IBGE (CNEFE, Censo 2022): índice do pacote de mapa e busca por CEP, rua e número.

O gerador do pacote lê o CSV do município e grava `ibge.json.gz`:
  {"date": data da base, "streets": [nomes], "hoods": [localidades],
   "ceps": {cep: [[rua, localidade, [número, lat*1e6, lon*1e6, ...]], ...]}}
"""
from __future__ import annotations

import csv
import difflib
import gzip
import io
import json
import math
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Iterable, Iterator

from .streetnames import core_key, full_key, initials_match, street_type

FILE = "ibge.json.gz"
SOURCE = "IBGE, CNEFE – Censo 2022"
COLUMNS = ("CEP", "DSC_LOCALIDADE", "NOM_TIPO_SEGLOGR", "NOM_TITULO_SEGLOGR", "NOM_SEGLOGR", "NUM_ENDERECO",
           "LATITUDE", "LONGITUDE", "NV_GEO_COORD")
MAX_LEVEL = 4        # níveis 5 (localidade) e 6 (setor censitário) são grossos demais para uma entrega

EXACT_GAP = 200      # mesmo lado, vizinhos até 200 números de distância: interpola
SIDE_GAP = 30        # um vizinho só, do mesmo lado: até 30 números
NEAR_GAP = 300       # número mais próximo, como aproximado
SAME_PLACE = 300     # metros: candidatos mais afastados que isso não são o mesmo lugar
COMPACT = 1500       # metros: trecho de rua pequeno o bastante para o ponto do meio ainda ajudar
FAR_NUMBER = 1500    # a numeração é métrica: número tão longe dos que há no CEP é de outro trecho da rua
FUZZY = 0.86


# ------------------------------------------------------------------ geração
def read_cnefe(path: Path) -> tuple[Iterator[dict], str]:
    """(linhas do CSV dentro do zip do IBGE, data do arquivo 'aaaa-mm-dd')."""
    with zipfile.ZipFile(path) as zf:
        member = next((m for m in zf.infolist() if m.filename.lower().endswith(".csv")), None)
    if member is None:
        raise ValueError("o zip do IBGE não tem arquivo CSV")

    def rows():
        with zipfile.ZipFile(path) as zf, zf.open(member) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace"), delimiter=";")
            missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise ValueError(f"o CSV do IBGE mudou: faltam as colunas {', '.join(missing)}")
            yield from reader

    return rows(), "%04d-%02d-%02d" % member.date_time[:3]


def build_index(rows: Iterable[dict], date: str) -> dict:
    points: dict[tuple, list] = defaultdict(list)       # (cep, rua, número) -> coordenadas (um prédio tem várias)
    hoods: dict[tuple, Counter] = defaultdict(Counter)
    for r in rows:
        cep = "".join(c for c in r["CEP"] if c.isdigit())
        name = " ".join(f"{r['NOM_TIPO_SEGLOGR']} {r['NOM_TITULO_SEGLOGR']} {r['NOM_SEGLOGR']}".split())
        try:
            num, level = int(r["NUM_ENDERECO"] or 0), int(r["NV_GEO_COORD"] or 9)
            lat, lon = float(r["LATITUDE"].replace(",", ".")), float(r["LONGITUDE"].replace(",", "."))
        except ValueError:
            continue
        if len(cep) != 8 or not name or num <= 0 or level > MAX_LEVEL:
            continue
        points[cep, name, num].append((lat, lon))
        hoods[cep, name][" ".join(r["DSC_LOCALIDADE"].split())] += 1

    streets: dict[str, int] = {}
    places: dict[str, int] = {}
    ceps: dict[str, list] = defaultdict(list)
    groups: dict[tuple, list] = {}
    for cep, name, num in sorted(points):
        flat = groups.get((cep, name))
        if flat is None:
            flat = groups[cep, name] = []
            hood = hoods[cep, name].most_common(1)[0][0]
            ceps[cep].append([streets.setdefault(name, len(streets)), places.setdefault(hood, len(places)), flat])
        p = points[cep, name, num]
        flat += [num, round(median(x[0] for x in p) * 1e6), round(median(x[1] for x in p) * 1e6)]
    return {"format": 1, "date": date, "source": SOURCE, "addresses": len(points),
            "streets": list(streets), "hoods": list(places), "ceps": ceps}


# ------------------------------------------------------------------ busca
@dataclass
class Hit:
    lat: float
    lon: float
    kind: str                  # "numero" | "lado" (vizinho do mesmo lado) | "perto" | "rua"
    name: str                  # nome da rua como está no IBGE
    gap: int = 0
    by_cep: bool = False       # o CEP da lista confirmou a rua
    by_cep_name: bool = False  # o nome veio incompleto: a rua foi deduzida pelo CEP e pelo número
    astray: int | None = None  # número pedido que não é deste trecho: o CEP e o endereço se contradizem


def metres(a, b) -> float:
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * 0.866) * 111_000


def _middle(points) -> tuple[float, float]:
    return median(p[0] for p in points), median(p[1] for p in points)


def _spread(points) -> float:
    m = _middle(points)
    return max(metres(m, p) for p in points)


def _locate(pts: list[tuple], num: int) -> tuple[float, float, str, int] | None:
    """(lat, lon, tipo, distância em números) dentro de um conjunto (número, lat, lon) de uma rua."""
    exact = [p for p in pts if p[0] == num]
    if exact:
        la, lo = _middle([p[1:] for p in exact])
        return la, lo, "numero", 0
    same = [p for p in pts if p[0] % 2 == num % 2]          # pares e ímpares ficam em calçadas opostas
    lo = max((p for p in same if p[0] < num), default=None)
    hi = min((p for p in same if p[0] > num), default=None)
    if lo and hi and hi[0] - lo[0] <= EXACT_GAP:
        f = (num - lo[0]) / (hi[0] - lo[0])
        return lo[1] + f * (hi[1] - lo[1]), lo[2] + f * (hi[2] - lo[2]), "lado", min(num - lo[0], hi[0] - num)
    for pool, kind, limit in ((same, "lado", SIDE_GAP), (pts, "perto", NEAR_GAP)):
        best = min(pool, key=lambda p: abs(p[0] - num), default=None)
        if best and abs(best[0] - num) <= limit:
            return best[1], best[2], kind, abs(best[0] - num)
    return None


class IbgeIndex:
    def __init__(self, folder: Path):
        with gzip.open(Path(folder) / FILE, "rt", encoding="utf-8") as f:
            data = json.load(f)
        self.date = data.get("date", "")
        self.streets: list[str] = data["streets"]
        self.hoods = [full_key(h) for h in data["hoods"]]
        self.full = [full_key(n) for n in self.streets]
        self.core = [core_key(n) for n in self.streets]
        self.groups: list[list] = []                          # [cep, rua, localidade, números]
        self.by_cep, self.by_street = defaultdict(list), defaultdict(list)
        for cep, entries in data["ceps"].items():
            for street, hood, flat in entries:
                g = [cep, street, hood, flat]
                self.groups.append(g)
                self.by_cep[cep].append(g)
                self.by_street[street].append(g)
        self.by_full, self.by_core = defaultdict(list), defaultdict(list)
        for i in self.by_street:
            self.by_full[self.full[i]].append(i)
            self.by_core[self.core[i]].append(i)

    @staticmethod
    def _points(groups) -> list[tuple]:
        return [(g[3][k], g[3][k + 1] / 1e6, g[3][k + 2] / 1e6) for g in groups for k in range(0, len(g[3]), 3)]

    def _same_type(self, street: str, ids: list[int]) -> list[int]:
        t = street_type(street)
        return [i for i in ids if not t or street_type(self.streets[i]) == t] or ids

    # ---------------------------------------------------- dentro do CEP
    def _in_cep(self, street: str, num: int | None, cep: str) -> Hit | None:
        groups = self.by_cep.get(cep, [])
        if not groups:
            return None
        ids = list(dict.fromkeys(g[1] for g in groups))
        q, core = full_key(street), core_key(street)
        match = [i for i in ids if self.full[i] == q] or self._same_type(street, [i for i in ids if self.core[i] == core])
        if not match:
            cut = [i for i in ids if len(q.split()) > 1 and self.full[i].startswith(q)]
            if cut:                       # nome cortado: o número tem de apontar uma rua só
                for kind in ("numero", "lado"):
                    found = []
                    for i in cut:
                        mine = [g for g in groups if g[1] == i]
                        at = _locate(self._points(mine), num) if num else None
                        if at and at[2] == kind:
                            found.append(Hit(at[0], at[1], kind, self.streets[i], at[3], True, True))
                    if found:
                        return found[0] if len(found) == 1 else None
                return None
            match = self._similar(core, ids)
        if not match:
            return None
        pts = self._points([g for g in groups if g[1] in match])
        name = self.streets[match[0]]
        at = _locate(pts, num) if num else None
        if at:
            return Hit(at[0], at[1], at[2], name, at[3], True)
        la, lo = _middle([p[1:] for p in pts])
        return Hit(la, lo, "rua", name, by_cep=True)

    def _similar(self, core: str, ids: list[int]) -> list[int]:
        """Entre as poucas ruas de um CEP: iniciais, erro de digitação ou uma palavra a mais/menos."""
        qw = core.split()
        found = [i for i in ids if initials_match(qw, self.core[i].split())]
        if not found:
            found = [i for i in ids if difflib.SequenceMatcher(None, core, self.core[i]).ratio() >= FUZZY]
        if not found:
            q = set(qw)
            for i in ids:
                w = set(self.core[i].split())
                small, big = sorted((q, w), key=len)
                if small < big and (len(small) >= 2 or len(next(iter(small), "")) >= 6):
                    found.append(i)
        return found if len({self.core[i] for i in found}) == 1 else []

    # ---------------------------------------------------- só pelo nome
    def _by_name(self, street: str, num: int | None, hood: str) -> Hit | None:
        q, core = full_key(street), core_key(street)
        ids = list(self.by_full.get(q, [])) or self._same_type(street, list(self.by_core.get(core, [])))
        if not ids:
            return None
        groups = [g for i in ids for g in self.by_street[i]]
        wanted = {full_key(h) for h in hood.split(",") if h.strip()}
        groups = [g for g in groups if self.hoods[g[2]] in wanted] or groups
        if num:
            found = []
            for g in groups:
                at = _locate(self._points([g]), num)
                if at:
                    found.append((at, self.streets[g[1]]))
            for kind in ("numero", "lado", "perto"):
                best = [(at, n) for at, n in found if at[2] == kind]
                if best:
                    if _spread([at[:2] for at, _ in best]) > SAME_PLACE:
                        return None                       # ruas diferentes com o mesmo nome: não dá para escolher
                    at, name = min(best, key=lambda x: x[0][3])
                    return Hit(at[0], at[1], kind, name, at[3])
        pts = [p[1:] for p in self._points(groups)]
        if _spread(pts) > COMPACT:
            return None
        la, lo = _middle(pts)
        return Hit(la, lo, "rua", self.streets[groups[0][1]])

    def lookup(self, street: str, num: int | None, cep: str = "", hood: str = "") -> Hit | None:
        """`hood`: partes do endereço depois do número (bairro, cidade), separadas por vírgula."""
        here = self._in_cep(street, num, cep) if cep else None
        if here and here.kind == "numero":
            return here
        named = self._by_name(street, num, hood)
        if here:      # o número exato em outro CEP da mesma rua vale se for ali perto
            # com vizinhos de numeração no CEP, o exato tem de estar junto deles: mais longe, é rua homônima
            limit = COMPACT if here.kind == "rua" else SAME_PLACE
            if named and named.kind == "numero" and metres((here.lat, here.lon), (named.lat, named.lon)) <= limit:
                return named
            return self._other_stretch(here, num, cep) if num and here.kind in ("perto", "rua") else here
        return named

    def _other_stretch(self, here: Hit, num: int, cep: str) -> Hit:
        """O CEP confirmou a rua, mas não o número: procura-o nos outros trechos da mesma rua. Junto do
        ponto achado, vale o exato, mesmo em outro bairro. Só longe dali, o CEP e o endereço se contradizem
        (`astray`). No meio-termo pode ser uma rua homônima vizinha: fica o ponto do CEP, como aproximado."""
        key = full_key(here.name)
        groups = [g for i in self.by_full[key] for g in self.by_street[i]]
        mine = self._points([g for g in groups if g[0] == cep])
        if not mine:
            return here

        def far(p):          # para no primeiro ponto do CEP que está perto
            return all(metres(p[1:], q[1:]) > COMPACT for q in mine)

        exact = [p for p in self._points(groups) if p[0] == num]
        near = [p[1:] for p in exact if metres(p[1:], (here.lat, here.lon)) <= SAME_PLACE]
        if near:
            return Hit(*_middle(near), "numero", here.name)
        # rua inteira junto do CEP: não há outro trecho para onde ir, o ponto dela serve
        if here.kind == "rua" and (all(map(far, exact)) if exact else
                                   min(abs(p[0] - num) for p in mine) > FAR_NUMBER and any(map(far, self._points(groups)))):
            here.astray = num
        return here
