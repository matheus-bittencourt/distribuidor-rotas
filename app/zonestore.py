"""Zonas desenhadas, salvas em data/zonas.json (ao lado do executável, então acompanham o pen drive).

Guarda contorno, nome, forma de atendimento, os nomes dos entregadores e o ponto de partida que o operador escolheu
de cada zona (que pode ser um endereço da lista do dia). Guarda também o nome do entregador a pé do Centro.
Nenhum nome de cliente ou código vai para este arquivo.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .mapdata import base_dir

PATH = base_dir() / "data" / "zonas.json"
_LOCK = threading.Lock()
MAX_ZONES = 50


class SavedZone(BaseModel):
    name: str = Field("", max_length=60)
    profile: Literal["moto", "pe"] = "moto"
    labels: list[str] = Field(default_factory=list, max_length=40)     # nomes dos entregadores da zona
    start: str = Field("", max_length=200)                              # ponto de partida da zona (opcional)
    start_lat: float | None = Field(None, ge=-90, le=90)                # posição, quando escolhido na lista do dia
    start_lon: float | None = Field(None, ge=-180, le=180)
    edge: float = Field(0.0, ge=0, le=500)
    parity_m: float = Field(60.0, ge=0, le=200)                         # margem da divisão par/ímpar
    poly: list[tuple[float, float]] = Field(min_length=3, max_length=500)   # [lat, lon]
    active: bool = True                                                 # zona marcada para a divisão


class SavedStart(BaseModel):
    start: str = Field("", max_length=200)
    start_lat: float | None = Field(None, ge=-90, le=90)
    start_lon: float | None = Field(None, ge=-180, le=180)


class SavedCentro(SavedStart):
    name: str = Field("", max_length=60)      # nome do entregador a pé (opcional)


class SideRule(BaseModel):
    """Troca feita na conferência: este lado desta rua, nesta divisa, vai para `to` ("" = fora das zonas)."""
    key: str = Field(max_length=200)
    parity: Literal["par", "impar"]
    pair: list[str] = Field(min_length=2, max_length=2)
    to: str = Field("", max_length=60)


class SavedZones(BaseModel):
    zones: list[SavedZone] = Field(default_factory=list, max_length=MAX_ZONES)
    centro: SavedCentro = Field(default_factory=SavedCentro)           # partida e nome da rota a pé do Centro
    require: bool = False                                               # exigir entregador em todas as zonas
    parity: bool = False                                                # separar lados par e ímpar nas divisas
    rules: list[SideRule] = Field(default_factory=list, max_length=2000)
    use: bool = True                                                    # antigo: só lido, para converter em `active`

    @model_validator(mode="after")
    def _converter_use(self):
        """Arquivo ou tela antiga com `use: false` (dividir sem as zonas): todas ficam desmarcadas."""
        if not self.use:
            for z in self.zones:
                z.active = False
            self.use = True
        return self


def load() -> SavedZones:
    try:
        return SavedZones.model_validate_json(PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return SavedZones()


def save(data: SavedZones) -> None:
    with _LOCK:
        PATH.parent.mkdir(exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(data.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, PATH)       # troca inteira: um corte no meio da gravação não deixa o arquivo pela metade
