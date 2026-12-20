"""Entregadores cadastrados, salvos em data/entregadores.json (ao lado do executável, então acompanham o pen drive).

Guarda só o nome e o endereço de casa (com a posição, quando foi localizado). Sem telefone e sem dados de clientes.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator

from .mapdata import base_dir
from .sanitize import strip_accents

PATH = base_dir() / "data" / "entregadores.json"
_LOCK = threading.Lock()
MAX_DRIVERS = 100


def key(name: str) -> str:
    """Chave de comparação: sem acento, minúsculas e espaços internos colapsados e aparados."""
    return " ".join(strip_accents(name).lower().split())


class SavedDriver(BaseModel):
    name: str
    home: str = Field("", max_length=200)
    home_lat: float | None = Field(None, ge=-90, le=90)
    home_lon: float | None = Field(None, ge=-180, le=180)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not 1 <= len(v) <= 60:
            raise ValueError("O nome do entregador deve ter de 1 a 60 caracteres.")
        return v

    @model_validator(mode="after")
    def _pair(self) -> "SavedDriver":
        if (self.home_lat is None) != (self.home_lon is None):
            raise ValueError("Informe latitude e longitude juntas, ou nenhuma.")
        return self


class SavedDrivers(BaseModel):
    drivers: list[SavedDriver] = Field(default_factory=list, max_length=MAX_DRIVERS)

    @model_validator(mode="after")
    def _unique(self) -> "SavedDrivers":
        seen: set[str] = set()
        for d in self.drivers:
            k = key(d.name)
            if k in seen:
                raise ValueError(f"Entregador repetido: {d.name}")
            seen.add(k)
        return self


def set_aside(path: Path) -> None:
    """Arquivo ilegível: guarda ao lado como <nome>.corrompido-AAAAMMDD-HHMMSS, para o conteúdo antigo poder ser recuperado
    à mão e a próxima gravação não apagá-lo. Se não der para mover, segue sem erro (o app abre do mesmo jeito)."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.corrompido-{stamp}")
    n = 1
    while target.exists():      # duas falhas no mesmo segundo não pisam na cópia anterior
        n += 1
        target = path.with_name(f"{path.name}.corrompido-{stamp}-{n}")
    try:
        os.replace(path, target)
    except OSError:
        pass


def load() -> SavedDrivers:
    try:
        return SavedDrivers.model_validate_json(PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return SavedDrivers()
    except ValueError:      # JSON ou esquema inválido, ou UTF-8 quebrado (UnicodeDecodeError também é ValueError)
        set_aside(PATH)
        return SavedDrivers()


def save(data: SavedDrivers) -> None:
    with _LOCK:
        PATH.parent.mkdir(exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(data.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, PATH)       # troca inteira: um corte no meio da gravação não deixa o arquivo pela metade


def find(data: SavedDrivers, name: str) -> SavedDriver | None:
    k = key(name)
    return next((d for d in data.drivers if key(d.name) == k), None)
