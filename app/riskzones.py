"""Zonas de risco: lugares onde não se entrega. Salvas em data/zonas-risco.json (ao lado do executável).

O app não traz nenhuma zona pronta: quem usa marca as suas. Uma zona é
  - uma ÁREA desenhada no mapa, ou
  - uma RUA, inteira ou num trecho (faixa de números, só pares ou só ímpares), com bairro opcional.

Regra (vale antes de qualquer outra zona, inclusive a do Centro a pé):
  1. Entrega dentro de uma zona sai do dia: situação "risco", num grupo próprio, separado dos descartes.
  2. Entrega a até 75 m da linha de uma área desenhada vai para revisar: a posição pode errar de 40 a 75 m.
  3. Entrega sem número numa rua marcada só em parte (faixa ou lado) vai para revisar.
  4. Na revisão, o operador decide uma por vez: incluir mesmo assim (vale só naquele dia, a lista some da
     memória com o processamento) ou mandar para a zona de risco.
  5. Zona com data de fim vencida para de valer.
Nenhum nome de cliente ou código vai para o arquivo: só o desenho, a rua e os números.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import date
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator

from .mapdata import base_dir
from .pedestrian import edge_distance_m, inside_polygon
from .sanitize import strip_accents
from .streetnames import core_key, full_key, parse_query, split_number, street_type

PATH = base_dir() / "data" / "zonas-risco.json"
_LOCK = threading.Lock()
MAX_ZONES = 200
BORDER_M = 75.0          # erro máximo da posição de um endereço: perto da linha, quem decide é o operador

PICK_IN, PICK_OUT = "incluir", "excluir"   # decisões da revisão (Stop.risk_pick)


class RiskZone(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12], max_length=40)
    name: str = Field("", max_length=60)
    kind: Literal["area", "rua"] = "area"
    poly: list[tuple[float, float]] = Field(default_factory=list, max_length=500)   # [lat, lon], só "area"
    street: str = Field("", max_length=120)                                         # só "rua"
    bairro: str = Field("", max_length=60)
    num_from: int | None = Field(None, ge=0, le=99999)
    num_to: int | None = Field(None, ge=0, le=99999)
    side: Literal["todos", "par", "impar"] = "todos"
    until: date | None = None              # último dia em que vale; vazio = até desligar ou apagar
    active: bool = True

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "area":
            if len(self.poly) < 3:
                raise ValueError("Zona de risco desenhada precisa de pelo menos 3 pontos.")
            if any(not (-90 <= la <= 90 and -180 <= lo <= 180) for la, lo in self.poly):
                raise ValueError("Zona de risco com coordenadas inválidas.")
        else:
            if not full_key(self.street):
                raise ValueError("Zona de risco por rua precisa do nome da rua.")
            if self.num_from is not None and self.num_to is not None and self.num_from > self.num_to:
                raise ValueError("Na faixa de números, o primeiro precisa ser menor ou igual ao último.")
        return self

    def label(self) -> str:
        return self.name.strip() or (self.street.strip() if self.kind == "rua" else "Zona de risco")

    def expired(self, today: date | None = None) -> bool:
        return self.until is not None and self.until < (today or date.today())

    def partial(self) -> bool:
        """Rua marcada só em parte: depende do número da casa."""
        return self.num_from is not None or self.num_to is not None or self.side != "todos"


class RiskZones(BaseModel):
    zones: list[RiskZone] = Field(default_factory=list, max_length=MAX_ZONES)


def load() -> RiskZones:
    try:
        return RiskZones.model_validate_json(PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return RiskZones()


def save(data: RiskZones) -> None:
    with _LOCK:
        PATH.parent.mkdir(exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(data.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, PATH)       # troca inteira: um corte no meio da gravação não deixa o arquivo pela metade


def in_force(data: RiskZones | None = None, today: date | None = None) -> list[RiskZone]:
    """Zonas que valem hoje: ligadas e sem data de fim vencida."""
    data = load() if data is None else data
    return [z for z in data.zones if z.active and not z.expired(today)]


def avoid_polygons(zones: list[RiskZone]) -> list[np.ndarray]:
    """Contornos das áreas, para o cálculo por ruas desviar delas. Rua marcada por nome não entra: a malha
    viária do mapa offline não tem o nome de cada trecho."""
    return [np.array(z.poly, dtype=float) for z in zones if z.kind == "area"]


# ------------------------------------------------------------------ uma entrega contra as zonas

def _norm(s: str) -> str:
    return " ".join(strip_accents(s or "").lower().split())


def _same_street(zone_street: str, street: str) -> bool:
    if not street:
        return False
    if full_key(zone_street) == full_key(street):
        return True
    zt, st = street_type(zone_street), street_type(street)
    return core_key(zone_street) == core_key(street) and (not zt or not st or zt == st)


def _street_number(query: str) -> tuple[str, int | None]:
    street, num = parse_query(query)
    if num is None:
        sp = split_number(street)
        if sp and len(sp[0].split()) >= 2:      # "Acesso 2": o número é o nome da via
            street, num = sp
    return street, num


def _street_hit(z: RiskZone, stop) -> str | None:
    """"risco", "sem_numero" ou None para uma zona por rua."""
    street, num = _street_number(stop.query)
    if not _same_street(z.street, street):
        return None
    if z.bairro.strip() and _norm(z.bairro) not in _norm(f"{stop.address} {stop.query}"):
        return None
    if not z.partial():
        return "risco"
    if num is None:
        return "sem_numero"
    lo = z.num_from if z.num_from is not None else 0
    hi = z.num_to if z.num_to is not None else 10 ** 6
    if not lo <= num <= hi:
        return None
    if z.side != "todos" and z.side != ("par" if num % 2 == 0 else "impar"):
        return None
    return "risco"


def _describe(z: RiskZone) -> str:
    if z.kind == "area":
        return f"zona de risco {z.label()}"
    part = []
    if z.num_from is not None or z.num_to is not None:
        part.append(f"números {z.num_from if z.num_from is not None else 0} a "
                    f"{z.num_to if z.num_to is not None else 'o fim'}")
    if z.side != "todos":
        part.append("só pares" if z.side == "par" else "só ímpares")
    return f"zona de risco {z.label()}" + (f" ({', '.join(part)})" if part else "")


def check(stop, zones: list[RiskZone]) -> tuple[str, str, str] | None:
    """(tipo, zona, motivo) de uma entrega localizada, ou None. Tipo: "risco" (sai do dia) ou "revisar".
    Dentro de qualquer zona vence: só se nenhuma a contém é que a divisa ou a falta de número pedem revisão."""
    review: tuple[str, str, str] | None = None
    xy = None if stop.lat is None else np.array([[stop.lat, stop.lon]], dtype=float)
    for z in zones:
        if z.kind == "area":
            if xy is None:
                continue
            poly = np.array(z.poly, dtype=float)
            inside = bool(inside_polygon(xy, poly)[0])
            near = float(edge_distance_m(xy, poly)[0]) <= BORDER_M
            if inside and not near:
                return "risco", z.label(), f"dentro da {_describe(z)}"
            if near and review is None:
                review = ("revisar", z.label(),
                          f"a até {BORDER_M:g} m da divisa da {_describe(z)}: inclua ou mande para a zona de risco")
        else:
            hit = _street_hit(z, stop)
            if hit == "risco":
                return "risco", z.label(), f"na {_describe(z)}"
            if hit == "sem_numero" and review is None:
                review = ("revisar", z.label(),
                          f"sem número numa rua com trecho de risco ({_describe(z)}): inclua ou mande para a zona de risco")
    return review


def apply(stops, zones: list[RiskZone] | None = None) -> dict[str, int]:
    """Marca (ou desmarca) as entregas localizadas conforme as zonas de hoje. As decisões da revisão ficam.
    Pode rodar de novo quando as zonas mudam: o que a regra tinha marcado volta a "ok" e é conferido outra vez."""
    zones = in_force() if zones is None else zones
    out = {"risco": 0, "revisar": 0}
    for s in stops:
        if s.risk_pick:                       # o operador já decidiu esta entrega hoje
            continue
        if s.risk:
            if s.status in ("risco", "revisar"):
                s.status, s.reason = "ok", ""
            s.risk = ""
        if s.status != "ok":
            continue
        hit = check(s, zones)
        if hit:
            kind, name, reason = hit
            s.status, s.risk, s.reason = kind, name, reason
            out[kind] += 1
    return out


def pick(stop, choice: str) -> None:
    """Decisão da revisão para uma entrega: incluir mesmo assim (só hoje) ou mandar para a zona de risco."""
    if choice == PICK_IN:
        stop.status, stop.reason, stop.risk_pick = "ok", "", PICK_IN
        stop.risk = stop.risk or "zona de risco"
    else:
        stop.status, stop.risk_pick = "risco", PICK_OUT
        stop.risk = stop.risk or "marcada na revisão"
        stop.reason = f"zona de risco {stop.risk} (decidido na revisão)"


def forget(stop) -> None:
    """Endereço ou posição corrigidos: a decisão anterior não vale mais e a entrega é conferida de novo."""
    stop.risk, stop.risk_pick = "", ""
