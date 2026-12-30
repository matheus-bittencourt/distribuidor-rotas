"""Geocodificador offline: acha o endereço no índice de ruas e números do pacote de mapa, sem internet.

A fonte principal é a base de endereços do IBGE (`ibge.py`), quando o pacote a traz; o índice do
OpenStreetMap completa o que ela não tem. Ordem: número exato no IBGE -> número exato no OSM -> vizinho
do mesmo lado no IBGE -> posição "exata" no OSM -> aproximada no IBGE -> aproximada no OSM.

No índice do OSM: nome completo igual -> miolo do nome igual (sem 'Rua'/'Av.', títulos e preposições) -> nome
parecido. Com número: o mesmo número no índice, ou interpolado entre os vizinhos da mesma rua
('exato'); sem números por perto, o meio da rua ('aproximado').
"""
from __future__ import annotations

import difflib
import gzip
import json
import math
from collections import defaultdict
from pathlib import Path

from . import ibge
from .config import RMPA_CITIES
from .geocode import Geo
from .streetnames import (core_key, full_key, initials_match, neighbourhood_parts, parse_query, split_number,
                          street_type, strip_accents)

EXACT_GAP = 200      # vizinhos até 200 números de distância: interpolação confiável
NEAR_GAP = 300       # número mais próximo até 300 adiante/atrás: usa ele, como aproximado
FUZZY = 0.86
_OTHER_CITIES = {strip_accents(c).lower() for c in RMPA_CITIES} - {"porto alegre"}


class LocalGeocoder:
    uses_cep = True      # geocode() aceita o CEP da lista

    def __init__(self, folder: Path):
        self.ibge = ibge.IbgeIndex(folder) if (Path(folder) / ibge.FILE).exists() else None
        with gzip.open(Path(folder) / "geoindex.json.gz", "rt", encoding="utf-8") as f:
            data = json.load(f)
        self.streets = data["streets"]
        # As chaves são refeitas com as regras atuais de nome (streetnames), para a busca e o índice
        # usarem sempre a mesma normalização, mesmo com um pacote de mapa gerado antes de uma regra nova.
        for s in self.streets:
            s["k"], s["c"] = full_key(s["n"]), core_key(s["n"])
        self.hoods = {}
        for b in data.get("bairros", []):
            self.hoods[full_key(b["n"])] = (b["lat"], b["lon"])
            self.hoods.setdefault(core_key(b["n"]), (b["lat"], b["lon"]))
        self.by_full, self.by_core, self.by_word = defaultdict(list), defaultdict(list), defaultdict(set)
        for i, s in enumerate(self.streets):
            self.by_full[s["k"]].append(i)
            self.by_core[s["c"]].append(i)
            for w in s["c"].split():
                if len(w) > 2:
                    self.by_word[w[:4]].add(s["c"])   # início da palavra: tolera erro de digitação no fim

    def _candidates(self, street: str, wide: bool = False) -> tuple[list[int], bool]:
        """(índices de ruas, nome exato?). Cada etapa só vale se achar rua em Porto Alegre (ou em
        qualquer cidade, com `wide`): uma "Rua Lucas de Oliveira" de outra cidade não pode esconder a
        "Avenida Coronel Lucas de Oliveira" da capital, que a etapa do miolo do nome encontra."""
        def keep(ids):
            return [i for i in ids if wide or self.streets[i]["poa"]]

        hit = keep(self.by_full.get(full_key(street), []))
        if hit:
            return hit, True
        core = core_key(street)
        if not core:
            return [], False
        hit = keep(self.by_core.get(core, []))
        if hit:  # mesmo miolo: prefere o mesmo tipo, mas aceita "Rua" no lugar de "Avenida"
            t = street_type(street)
            same = [i for i in hit if not t or street_type(self.streets[i]["n"]) == t]
            return same or hit, True
        qw = core.split()
        pool = set().union(*(self.by_word.get(w[:4], set()) for w in qw if len(w) > 2))
        # iniciais: "A J Renner" = "Antônio Jacob Renner", "Francisco R Simch" = "Francisco Rodolfo Simch"
        hit = keep(i for c in sorted(pool) if initials_match(qw, c.split()) for i in self.by_core[c])
        if hit:
            return hit, False
        near = difflib.get_close_matches(core, list(pool), n=3, cutoff=FUZZY)
        hit = keep(i for c in near for i in self.by_core[c])
        if hit:
            return hit, False
        return self._partial(qw, pool, keep), False

    def _partial(self, qw: list[str], pool: set[str], keep) -> list[int]:
        """Nome com uma palavra a mais ou a menos ("Moreno Loureiro Lima" = "Loureiro Lima";
        "Protásio" = "Protásio Alves"). Só aceita se um único nome sobra como o mais parecido."""
        q = set(qw)
        found: dict[str, int] = {}
        for c in pool:
            cw = set(c.split())
            small = q if len(q) <= len(cw) else cw
            if small < (cw if small is q else q) and (len(small) >= 2 or len(next(iter(small))) >= 6):
                ids = keep(self.by_core[c])
                if ids:
                    found[c] = len(q ^ cw)
        if not found:
            return []
        best = min(found.values())
        names = [c for c, d in found.items() if d == best]
        return keep(self.by_core[names[0]]) if len(names) == 1 else []

    @staticmethod
    def _locate(s: dict, num: int | None) -> tuple[float, float, str, str]:
        """(lat, lon, precisão, referência do lado): "numero" (o próprio número está no mapa), "lado" (estimado
        pelos vizinhos do MESMO lado da rua) ou "estimada" (sem referência de lado)."""
        a = s["a"]
        if num is not None and a:
            for x in a:
                if x[0] == num:
                    return x[1], x[2], "exato", "numero"
            same = [x for x in a if x[0] % 2 == num % 2]
            for pool, side in ((same, "lado"), (a, "estimada")):     # pares e ímpares ficam em calçadas opostas
                lo = max((x for x in pool if x[0] < num), default=None, key=lambda x: x[0])
                hi = min((x for x in pool if x[0] > num), default=None, key=lambda x: x[0])
                if lo and hi and hi[0] - lo[0] <= EXACT_GAP:
                    f = (num - lo[0]) / (hi[0] - lo[0])
                    return lo[1] + f * (hi[1] - lo[1]), lo[2] + f * (hi[2] - lo[2]), "exato", side
            for pool, side in ((same, "lado"), (a, "estimada")):
                best = min(pool, key=lambda x: abs(x[0] - num), default=None)
                if best and abs(best[0] - num) <= NEAR_GAP:
                    return best[1], best[2], "aproximado", side
        return s["ctr"][0], s["ctr"][1], "aproximado", "estimada"

    def geocode(self, query: str, wide: bool = False, cep: str = "") -> Geo | None:
        hit = self._ibge(query, cep)
        geo = self._choose(hit, self._osm(query, wide))
        if geo and geo.precision != "exato":       # posição exata longe do CEP vale: o CEP é que está errado
            geo.doubt = self._doubt(geo, hit, cep)
        return geo

    def _doubt(self, geo: Geo, hit, cep: str) -> str:
        """O CEP e o endereço se contradizem? Diz o motivo, para a revisão ("" = não, ou não dá para saber)."""
        if hit and hit.astray is not None:
            return f"o nº {hit.astray} não foi achado no trecho deste CEP: confira o endereço"
        pts = self.ibge._points(self.ibge.by_cep.get(cep, [])) if self.ibge and cep else []
        away = min((ibge.metres((geo.lat, geo.lon), p[1:]) for p in pts), default=0)
        if away <= ibge.COMPACT:
            return ""
        # a rua é a do CEP: o ponto do meio é que caiu entre dois núcleos
        if hit and hit.by_cep and (geo.lat, geo.lon) == (hit.lat, hit.lon):
            return "este CEP tem trechos afastados: confira o número"
        km = f"{away / 1000:.0f}" if away >= 9950 else f"{away / 1000:.1f}".replace(".", ",")
        return f"o CEP fica a {km} km da rua achada: confira o endereço"

    @staticmethod
    def _choose(hit, osm: Geo | None) -> Geo | None:
        if hit is None:
            return osm
        found = Geo(hit.lat, hit.lon, "exato" if hit.kind in ("numero", "lado") else "aproximado", "Porto Alegre",
                    {"numero": "numero", "lado": "lado"}.get(hit.kind, "estimada"),
                    f"localizada pelo CEP: {hit.name} (confira o nome da rua)" if hit.by_cep_name else "")
        if hit.kind == "numero" or hit.by_cep_name or osm is None or not osm.city:
            return found
        # com o CEP confirmando a rua, um ponto do OSM longe dali é outra rua de mesmo nome
        far = hit.by_cep and hit.kind != "rua" and ibge.metres((hit.lat, hit.lon), (osm.lat, osm.lon)) > ibge.COMPACT
        if not far:
            if osm.side == "numero":
                return osm
            if found.precision != "exato" and osm.precision == "exato":
                return osm
        return found

    def _ibge(self, query: str, cep: str):
        """Busca na base do IBGE (só Porto Alegre). Aceita o número colado no nome ("Rua X 123")."""
        if self.ibge is None:
            return None
        hoods = neighbourhood_parts(query)
        if any(strip_accents(p).lower().split("/")[0].strip() in _OTHER_CITIES for p in hoods):
            return None
        street, num = parse_query(query)
        if not street:
            return None
        hood = ",".join(p.split("/")[0] for p in hoods)
        hit = self.ibge.lookup(street, num, cep, hood)
        sp = split_number(street) if num is None else None
        if sp and (hit is None or hit.by_cep_name):
            hit = self.ibge.lookup(sp[0], sp[1], cep, hood) or hit
        return hit

    def _osm(self, query: str, wide: bool = False) -> Geo | None:
        street, num = parse_query(query)
        if not street:
            return None
        idx, exact_name = self._candidates(street, wide)
        sp = split_number(street) if num is None else None
        if sp and not exact_name:          # "Rua X 123": só separa o número se "Rua X 123" não é nome de rua
            idx2, exact2 = self._candidates(sp[0], wide)
            if idx2 and (exact2 or not idx):
                (street, num), idx = sp, idx2
        cands = [self.streets[i] for i in idx]
        if not wide:
            cands = [s for s in cands if s["poa"]]
        if not cands:
            return None
        hood = self._hood(query)

        # Ruas com o mesmo nome: 1) de Porto Alegre; 2) a mais perto do bairro informado; 3) a que tem
        # esse número no índice; 4) a que comporta o número (a numeração é métrica: o nº 2300 fica a
        # ~2,3 km do início da rua); 5) a com mais números conhecidos; 6) a maior.
        def score(s):
            near = 0.0
            if hood:
                pts = s["pts"]
                near = -min(math.hypot(p[0] - hood[0], (p[1] - hood[1]) * 0.866) for p in pts) * 111
                near = round(near * 2) / 2          # meio km: ruas na mesma vizinhança empatam
            has = num is not None and any(abs(x[0] - num) <= EXACT_GAP for x in s["a"])
            fits = num is None or s.get("len", 0) >= num * 0.6 - 100
            return (s["poa"], near, has, fits, len(s["a"]), s.get("len", len(s["pts"])))
        ranked = sorted(cands, key=score, reverse=True)
        best = ranked[0]
        lat, lon, precision, side = self._locate(best, num)
        # ainda empatado nos critérios fortes: não dá para afirmar que é esta rua
        if len(ranked) > 1 and score(ranked[1])[:4] == score(best)[:4] and precision == "exato":
            precision = "aproximado"
        return Geo(lat, lon, precision, "Porto Alegre" if best["poa"] else "", side)

    def _hood(self, query: str) -> tuple[float, float] | None:
        for part in neighbourhood_parts(query):
            k = full_key(part)
            if k in ("porto alegre", "rs"):
                continue
            hit = self.hoods.get(k) or self.hoods.get(core_key(part))
            if hit:
                return hit
        return None
