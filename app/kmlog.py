"""Histórico de km planejado por entregador, salvo em data/km.json (ao lado do executável).

Guarda só o nome do entregador e os números do dia (km, entregas, paradas, de onde saiu e como o km foi calculado).
Sem endereços e sem dados de clientes.
"""
from __future__ import annotations

import csv
import datetime
import io
import os
import threading
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from . import driverstore
from .mapdata import base_dir
from .sanitize import strip_accents

PATH = base_dir() / "data" / "km.json"
_LOCK = threading.Lock()
MAX_DAYS = 2000
MAX_ROWS = 60


class KmRow(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    km: float = Field(ge=0)
    deliveries: int = Field(ge=0)
    stops: int = Field(ge=0)
    start: Literal["casa", "ponto", "a pe"]
    calc: Literal["ruas", "estimativa"]


class KmDay(BaseModel):
    date: str
    saved_at: str
    rows: list[KmRow] = Field(default_factory=list, max_length=MAX_ROWS)

    @field_validator("date")
    @classmethod
    def _date(cls, v: str) -> str:
        try:
            ok = datetime.date.fromisoformat(v).isoformat() == v      # recusa "2026-W01-1" e a forma compacta
        except ValueError:
            ok = False
        if not ok or len(v) != 10:
            raise ValueError("Data inválida; use AAAA-MM-DD.")
        return v


class KmLog(BaseModel):
    days: list[KmDay] = Field(default_factory=list, max_length=MAX_DAYS)


def load() -> KmLog:
    try:
        return KmLog.model_validate_json(PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return KmLog()
    except ValueError:      # JSON ou esquema inválido, ou UTF-8 quebrado: guarda o arquivo ao lado em vez de apagá-lo na próxima gravação
        driverstore.set_aside(PATH)
        return KmLog()


def _write(log: KmLog) -> None:
    PATH.parent.mkdir(exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(log.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, PATH)       # troca inteira: um corte no meio da gravação não deixa o arquivo pela metade


def save(log: KmLog) -> None:
    with _LOCK:
        _write(log)


def record(day: KmDay) -> bool:
    """Grava o dia, substituindo o de mesma data. Devolve True se substituiu."""
    with _LOCK:
        log = load()
        replaced = any(d.date == day.date for d in log.days)
        days = [d for d in log.days if d.date != day.date] + [day]
        days.sort(key=lambda d: d.date)
        _write(KmLog(days=days))
        return replaced


def remove(date: str) -> bool:
    with _LOCK:
        log = load()
        days = [d for d in log.days if d.date != date]
        if len(days) == len(log.days):
            return False
        _write(KmLog(days=days))
        return True


def clear() -> None:
    save(KmLog())


def _filtered(log: KmLog, start: str | None, end: str | None) -> list[KmDay]:
    return [d for d in log.days if (not start or d.date >= start) and (not end or d.date <= end)]


def _per_day(km: float, days: int) -> float | None:
    return round(km / days, 1) if days else None


def summarize(log: KmLog, start: str | None = None, end: str | None = None) -> dict:
    days = _filtered(log, start, end)
    groups: dict[str, dict] = {}
    total_km = 0.0
    total_deliveries = 0
    for day in days:
        for r in day.rows:
            g = groups.setdefault(driverstore.key(r.name), {
                "name": r.name, "dates": set(), "km": 0.0, "deliveries": 0,
                "casa": {"dates": set(), "km": 0.0}, "ponto": {"dates": set(), "km": 0.0}, "estimated": set()})
            g["dates"].add(day.date)
            g["km"] += r.km
            g["deliveries"] += r.deliveries
            if r.calc == "estimativa":
                g["estimated"].add(day.date)
            if r.start in ("casa", "ponto"):
                g[r.start]["dates"].add(day.date)
                g[r.start]["km"] += r.km
            total_km += r.km
            total_deliveries += r.deliveries
    drivers = []
    for g in sorted(groups.values(), key=lambda g: strip_accents(g["name"]).lower()):
        n = len(g["dates"])
        drivers.append({
            "name": g["name"],
            "days": n,
            "km": round(g["km"], 1),
            "km_per_day": round(g["km"] / n, 1),
            "deliveries": g["deliveries"],
            "estimated_days": len(g["estimated"]),
            "km_per_delivery": round(g["km"] / g["deliveries"], 2) if g["deliveries"] else None,
            "home": {"days": len(g["casa"]["dates"]), "km_per_day": _per_day(g["casa"]["km"], len(g["casa"]["dates"]))},
            "point": {"days": len(g["ponto"]["dates"]), "km_per_day": _per_day(g["ponto"]["km"], len(g["ponto"]["dates"]))},
        })
    return {
        "from": start,
        "to": end,
        "days": len({d.date for d in days}),
        "estimated_days": len({d.date for d in days if any(r.calc == "estimativa" for r in d.rows)}),
        "drivers": drivers,
        "total": {
            "km": round(total_km, 1),
            "deliveries": total_deliveries,
            "driver_days": sum(len(g["dates"]) for g in groups.values()),
        },
    }


def to_csv(log: KmLog, start: str | None = None, end: str | None = None) -> str:
    """CSV com ';' (o Excel em português abre direto). Sem BOM: ele entra na resposta HTTP."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["data", "entregador", "km", "entregas", "paradas", "saida", "calculo"])
    for day in sorted(_filtered(log, start, end), key=lambda d: d.date):
        for r in sorted(day.rows, key=lambda r: strip_accents(r.name).lower()):
            w.writerow([day.date, r.name, r.km, r.deliveries, r.stops, r.start, r.calc])
    return out.getvalue()
