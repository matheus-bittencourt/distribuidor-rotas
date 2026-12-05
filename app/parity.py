"""Lados par e ímpar nas divisas das zonas.

Perto de um contorno, a posição de um endereço erra mais do que a largura da rua: sozinho, o polígono divide
um mesmo lado entre duas zonas. Aqui as entregas de uma rua com a mesma paridade, na faixa em volta da divisa,
vão JUNTAS para o destino em que o grupo está mais "para dentro". O operador confere e pode trocar; a troca é
uma regra (rua, lado, par de destinos) que vale nos próximos dias. A zona a pé do Centro fica de fora.
"""
from __future__ import annotations

import numpy as np

from .pedestrian import edge_distance_m, inside_polygon
from .streetnames import full_key, parse_query, split_number
from .zonegroups import BUILTIN, FREE, ZoneSpec


def side_of(query: str) -> tuple[str, str, str] | None:
    """(chave da rua, nome da rua, "par"|"impar"), ou None se não há número de casa."""
    street, num = parse_query(query)
    if num is None:
        sp = split_number(street)
        if not sp or len(sp[0].split()) < 2:      # "Acesso 2": o número é o nome da via
            return None
        street, num = sp
    key = full_key(street)
    return (key, street, "par" if num % 2 == 0 else "impar") if key else None


def _signed(xy: np.ndarray, z: ZoneSpec) -> np.ndarray:
    """Distância (m) ao limite efetivo da zona: negativa dentro, positiva fora."""
    d = edge_distance_m(xy, z.polygon)
    return np.where(inside_polygon(xy, z.polygon), -d, d) - z.edge_m


def review(stop_xy: np.ndarray, infos: list[tuple], zones: list[ZoneSpec], labels: np.ndarray,
           rules) -> tuple[np.ndarray, list[dict]]:
    """infos[i] = (side_of(...) ou None, posição confiável?, entregas no ponto). Devolve os rótulos novos e uma
    linha por grupo (rua, lado, divisa) para a conferência. Em `pair` e `to`, "" é fora das zonas."""
    new = labels.copy()
    active = [i for i, z in enumerate(zones) if z.parity_m > 0]
    if not active or not len(stop_xy):
        return new, []
    signed = np.array([_signed(stop_xy, z) for z in zones])          # (zonas, paradas)

    groups: dict[tuple, list[int]] = {}
    names_of: dict[str, str] = {}
    for i, (side, _, _) in enumerate(infos):
        cur = int(labels[i])
        if side is None or cur == BUILTIN:
            continue
        near = [z for z in active if abs(signed[z, i]) <= zones[z].parity_m]
        if not near:
            continue
        dests = set(near) | {cur}
        if len(dests) == 1:             # só a própria zona está perto: do outro lado, quem a contém, ou ninguém
            dests.add(next((z for z in range(len(zones)) if z != cur and signed[z, i] <= 0), FREE))
        if len(dests) > 2:              # esquina de várias zonas: ficam os dois destinos mais "para dentro"
            outside = -min(signed[z, i] for z in near)
            dests = set(sorted(dests, key=lambda z: (outside if z == FREE else signed[z, i], z))[:2])
        pair = tuple(sorted(dests, key=lambda z: (z == FREE, z)))     # zona de cima primeiro; "fora" por último
        key, street, parity = side
        names_of[key] = street
        groups.setdefault((key, parity, pair), []).append(i)

    def name(z: int) -> str:
        return "" if z == FREE else zones[z].name

    chosen = {(r["key"], r["parity"], frozenset(r["pair"])): r["to"] for r in rules}
    rows = []
    for (key, parity, pair), members in sorted(groups.items()):
        reliable = [i for i in members if infos[i][1]]
        use = reliable or members
        a, b = pair
        score = float(signed[a, use].mean())
        dest = a if (score <= 0 if b == FREE else score <= float(signed[b, use].mean())) else b
        names = [name(a), name(b)]
        rule = chosen.get((key, parity, frozenset(names)))
        if rule in names:
            dest = pair[names.index(rule)]
        new[members] = dest
        rows.append({"street": names_of[key], "key": key, "parity": parity, "pair": names, "to": name(dest),
                     "auto": rule not in names, "estimated": not reliable,
                     "deliveries": int(sum(infos[i][2] for i in members))})
    return new, rows
