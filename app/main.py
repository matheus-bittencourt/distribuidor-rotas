"""API + interface web do distribuidor de rotas (POC).

Rodar:  .venv\\Scripts\\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import csv
import datetime
import io
import re
import threading
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import addrmemory, cover, driverstore, jobs, kmlog, parity, pedestrian, riskzones, routecode, stamp, templates, zonegroups, zonestore, zones
from .config import FALLBACK_DEPOT, RMPA_CITIES, SETTINGS
from .extract import COLUMN_LABELS, NeedMapping, check_city, extract, llm_provider, to_query
from .geocode import APPROX, geocode_stops, in_metro, in_region, make_geocoder
from .links import build_links
from .models import ExtractReport, pending_unread
from starlette.formparsers import MultiPartParser

from . import mapdata, netguard, updater
from .matrix import build_matrix, build_walk_matrix, osrm_paths
from .sanitize import is_sensitive_header, strip_accents
from .solver import solve
from .streetnames import find_cep

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 500 * 1024 * 1024                # por arquivo
MAX_UPLOAD_TOTAL = 2 * 1024 * 1024 * 1024     # todos os arquivos de um envio
MAX_FILES = 20


def _size_label(n: int) -> str:
    gb = 1024 ** 3
    return f"{n // gb} GB" if n >= gb and n % gb == 0 else f"{n // (1024 * 1024)} MB"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Liga a limpeza dos processamentos vencidos enquanto o app está no ar."""
    stop = threading.Event()
    threading.Thread(target=jobs.sweep_forever, args=(stop,), name="limpeza-jobs", daemon=True).start()
    try:
        yield
    finally:
        stop.set()


app = FastAPI(title="Distribuidor de rotas (POC)", lifespan=lifespan)

if SETTINGS.offline:
    netguard.install()   # modo isolado: nenhuma conexão sai deste computador

# Arquivo enviado fica só na memória (o padrão do Starlette grava em disco acima de 1 MB).
MultiPartParser.spool_max_size = MAX_UPLOAD + 1024 * 1024


@app.middleware("http")
async def no_store(request, call_next):
    """Respostas com dados de entrega não ficam no cache do navegador."""
    resp = await call_next(request)
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


class FreshStatic(StaticFiles):
    """Arquivos da interface sempre revalidados: quem testa e edita não fica preso a uma versão antiga."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", FreshStatic(directory=STATIC), name="static")


# ------------------------------------------------------------------ esquemas

class PointIn(BaseModel):
    address: str | None = None
    lat: float | None = None
    lon: float | None = None


class DriverIn(BaseModel):
    label: str = ""
    start: PointIn = PointIn()   # vazio = sai do ponto padrão


class PedestrianIn(BaseModel):
    enabled: bool = True              # entregas da zona do Centro vão todas para um entregador a pé
    start: PointIn = PointIn()        # vazio = ponto padrão dentro da zona (Praça da Alfândega)
    name: str = Field("", max_length=60)


class ZoneIn(BaseModel):
    name: str = Field("", max_length=60)
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=500)   # [lat, lon]
    profile: Literal["moto", "pe"] = "moto"
    drivers: list[int] = Field(default_factory=list, max_length=40)           # posições na lista de entregadores
    start: PointIn = PointIn()                                                # ponto de partida da zona (opcional)
    edge_m: float = Field(0.0, ge=0, le=500)                                  # faixa em volta do contorno
    parity_m: float = Field(60.0, ge=0, le=200)                               # margem da divisão par/ímpar
    absent: bool = False                  # tem nomes definidos, mas ninguém veio: as entregas vão para o restante


class SideRuleIn(BaseModel):
    key: str = Field(max_length=200)                  # rua (chave normalizada)
    parity: Literal["par", "impar"]
    pair: list[str] = Field(min_length=2, max_length=2)   # nomes das duas zonas ("" = fora das zonas)
    to: str = Field("", max_length=60)


class SolveIn(BaseModel):
    depot: PointIn
    drivers: list[DriverIn] = Field(default_factory=list, max_length=40)
    require_drivers: bool = False                 # exigir entregador em toda zona e para toda entrega
    balance: float = Field(1.0, ge=0, le=1)       # até onde redistribuir para igualar a carga
    balance_by: Literal["stops", "time", "km"] = "km"   # critério prioritário ao igualar a carga
    zone_weight: float | None = Field(None, ge=0, le=1)
    # faixa de km em torno da média (0,15 = ±15%, o padrão); null = tentar igualar os km
    km_tolerance: float | None = Field(SETTINGS.km_tolerance or None, ge=0, le=1)
    time_limit: int | None = Field(None, ge=5, le=300)
    service_seconds: int | None = Field(None, ge=0, le=1800)
    tolerance_seconds: int | None = Field(None, ge=0, le=1800)   # folga por entrega (padrão: 5 min)
    traffic: float = Field(1.0, ge=1.0, le=2.0)   # trânsito esperado: multiplica o tempo de deslocamento das motos (1 = rua livre)
    pedestrian: PedestrianIn = PedestrianIn()
    zones: list[ZoneIn] = Field(default_factory=list, max_length=40)
    parity: bool = False                          # separar lados par e ímpar nas divisas
    side_rules: list[SideRuleIn] = Field(default_factory=list, max_length=2000)


class MoveIn(BaseModel):
    stop: int                 # id de uma entrega da parada que vai mudar de rota (vão todas as do mesmo ponto)
    to: int                   # posição do entregador que recebe
    preview: bool = True      # True: só calcula antes/depois; False: aplica


class WhoIn(BaseModel):
    driver: int                                   # posição da rota
    name: str = Field("", max_length=60)          # "" = volta ao nome da lista ou a "sem entregador"


class StopPatch(BaseModel):
    name: str | None = None
    address: str | None = None
    coords: str | None = None   # "lat, lon" colado do Google Maps
    discard: bool | None = None
    restore: bool | None = None   # desfaz um descarte
    risk: Literal["incluir", "excluir"] | None = None   # zona de risco: incluir mesmo assim (só hoje) ou tirar
    accept: bool | None = None    # CEP e endereço em contradição: aceita a posição sugerida
    apart: bool | None = None     # intimação não lida: "Vai separada" (False desfaz)


class MappingIn(BaseModel):
    columns: dict[str, int | None]
    header_row: bool = True
    remember: bool = False


# ------------------------------------------------------------------ páginas

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/config")
def config():
    prov = llm_provider()
    return {
        "default_depot": SETTINGS.default_depot,
        "geocoder": SETTINGS.geocoder,
        "pedestrian": SETTINGS.pedestrian,
        "pedestrian_edge_m": SETTINGS.pedestrian_edge_m,
        "pedestrian_polygon": pedestrian.polygon().tolist() if SETTINGS.pedestrian else [],
        "matrix": SETTINGS.matrix,
        "llm": {"ollama": "IA local (Ollama)", "anthropic": "API Anthropic"}.get(prov, "nenhuma (heurística)"),
        "service_seconds": SETTINGS.service_seconds,
        "extra_delivery_seconds": SETTINGS.extra_delivery_seconds,
        "delivery_tolerance_seconds": SETTINGS.delivery_tolerance_seconds,
        "solver_seconds": SETTINGS.solver_seconds,
        "zone_weight": SETTINGS.zone_weight,
        "zone_weight_max": SETTINGS.zone_weight_max,
        "km_tolerance": SETTINGS.km_tolerance or None,
        "maps_waypoints_per_link": SETTINGS.maps_waypoints_per_link,
        "job_ttl_minutes": SETTINGS.job_ttl_minutes,
        "saved_formats": len(templates.all_templates()),
        "column_labels": COLUMN_LABELS,
        "offline": SETTINGS.offline,
        "basemap": mapdata.basemap_path() is not None,
    }


@app.get("/api/zonas")
def zones_saved():
    return zonestore.load()


@app.put("/api/zonas")
def zones_save(body: zonestore.SavedZones):
    zonestore.save(body)
    return {"saved": len(body.zones)}


@app.get("/api/zonas-risco")
def risk_saved():
    data = riskzones.load()
    return {"zones": [{**z.model_dump(mode="json"), "expired": z.expired()} for z in data.zones],
            "border_m": riskzones.BORDER_M}


@app.put("/api/zonas-risco")
def risk_save(body: riskzones.RiskZones):
    riskzones.save(body)
    return {"saved": len(body.zones)}


@app.get("/api/entregadores")
def drivers_saved():
    return driverstore.load()


@app.put("/api/entregadores")
def drivers_save(body: driverstore.SavedDrivers):
    driverstore.save(body)
    return {"saved": len(body.drivers)}


class LocateIn(BaseModel):
    address: str = Field(min_length=3, max_length=200)


@app.post("/api/entregadores/localizar")
def drivers_locate(body: LocateIn):
    try:
        geo = make_geocoder().geocode(_start_query(body.address), wide=True)
    except Exception as exc:  # modo isolado, sem rede, chave ausente: mostrar o motivo real
        raise HTTPException(503, str(exc) or "Não foi possível consultar o localizador de endereços.")
    if geo and in_metro(geo.lat, geo.lon):
        return {"found": True, "lat": geo.lat, "lon": geo.lon, "precision": geo.precision}
    return {"found": False, "lat": None, "lon": None, "precision": None}


# ------------------------------------------------------------------ pacote de mapa e atualização

class MapPrefIn(BaseModel):
    verificar: bool


@app.get("/api/mapa")
def map_status():
    return updater.status()


@app.post("/api/mapa/verificar")
def map_check(force: bool = False):
    return updater.check(force=force)


@app.post("/api/mapa/baixar")
def map_download():
    try:
        return updater.start_download()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/mapa/preferencia")
def map_pref(body: MapPrefIn):
    return updater.set_check(body.verificar)


@app.get("/mapa/basemap.pmtiles")
def basemap():
    p = mapdata.basemap_path()
    if not p:
        raise HTTPException(404, "Fundo do mapa não instalado.")
    return FileResponse(p, media_type="application/octet-stream", headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------ ingestão

def _add_file(job: jobs.Job, idx: int, filename: str, data: bytes, stops: list, rep) -> None:
    """Junta as entregas de um arquivo às do job: renumera, marca a origem e tira código de rastreio já visto.
    A intimação que já tinha vindo sem páginas (numa planilha) continua uma entrega só e ganha as páginas do PDF."""
    dup = kept = joined = 0
    if any(s.pages for s in stops):     # PDF de intimações: conta tudo o que veio, antes de tirar repetidas
        job.received += len(stops) + rep.duplicates
        job.repeated += rep.duplicates
    for s in stops:
        # não lida nunca sai como repetida, nem faz outra sair: o código é a única coisa que se sabe dela
        if s.code and not s.unread:
            seen = job.codes.get(s.code)
            if seen and s.pages and not seen.pages:    # endereço, posição e decisões que ela já tinha ficam
                seen.pages, seen.src, seen.file = s.pages, idx, filename
                joined += 1
                continue
            if seen:
                dup += 1
                job.repeated += bool(s.pages)
                continue
            job.codes[s.code] = s
        s.id, s.src, s.file = len(job.stops), idx, filename
        job.stops.append(s)
        kept += 1
    if any(s.pages for s in job.stops if s.src == idx):
        job.sources[idx] = data     # PDF de intimações: o original fica para o PDF de cada entregador
    job.parts.append((filename, rep))
    job.files.append({"name": filename, "stops": kept, "rows_read": rep.rows_read, "duplicates": dup, "joined": joined,
                      "method": rep.method, "error": ""})


def _combined_report(job: jobs.Job) -> ExtractReport:
    """Um relatório só: com um arquivo, o dele; com vários, somado e com as notas ao lado do nome do arquivo."""
    if len(job.parts) == 1 and job.n_files == 1:
        return job.parts[0][1]
    out = ExtractReport()
    methods: set[str] = set()
    for name, rep in job.parts:
        methods |= {m for m in rep.method.split("+") if m}
        out.rows_read += rep.rows_read
        out.skipped_lines += rep.skipped_lines
        out.duplicates += rep.duplicates
        out.blank_pages += rep.blank_pages
        out.dropped_columns += rep.dropped_columns
        for k, v in rep.masked.items():
            out.masked[k] = out.masked.get(k, 0) + v
        out.notes += [f"{name}: {n}" for n in rep.notes]
    for f in job.files:
        if f["error"]:
            out.notes.append(f"{f['name']}: NÃO foi lido ({f['error']}). As entregas desse arquivo não estão na lista.")
        elif f["duplicates"]:
            out.notes.append(f"{f['name']}: {f['duplicates']} entrega(s) com código de rastreio já presente em "
                             "arquivo anterior foram ignoradas.")
        if f["joined"]:
            n = f["joined"]
            out.notes.append(f"{f['name']}: {n} {'intimações já estavam' if n > 1 else 'intimação já estava'} em arquivo "
                             f"anterior, sem páginas: ficou só uma entrega{' de cada' if n > 1 else ''}, com as páginas "
                             "deste PDF.")
    out.method = "+".join(sorted(methods)) or "nenhum"
    return out


def _ingest(job: jobs.Job, mapping: dict | None = None) -> None:
    """Lê os arquivos da fila, um por vez, e geocodifica tudo junto. Se um deles tem colunas que não reconheço,
    para em 'mapear' com esse arquivo na frente da fila; set_mapping chama de novo e a leitura continua dali."""
    try:
        multi = job.n_files > 1
        while job.queue:
            idx, filename, data = job.queue[0]
            where = f"Arquivo {idx + 1} de {job.n_files} ({filename}): " if multi else ""
            job.state, job.message = "lendo", (f"Lendo {filename} ({idx + 1} de {job.n_files})" if multi else "Lendo o arquivo")

            def prog(msg: str, _w=where):
                job.message = _w + msg

            try:
                stops, report = extract(filename, data, prog, mapping=mapping)
            except NeedMapping as nm:
                job.mapping_info = {
                    "headers": [{"index": i, "name": h, "sensitive": bool(h and is_sensitive_header(h))}
                                for i, h in enumerate(nm.headers)],
                    "sample": nm.sample, "total_rows": nm.total_rows,
                    "fields": [{"key": k, "label": v} for k, v in COLUMN_LABELS.items()],
                    "file": filename, "file_index": idx + 1, "file_total": job.n_files,
                }
                job.state, job.message = "mapear", ""
                return
            except Exception as exc:
                if not multi:
                    raise
                # um arquivo ruim não derruba os outros, mas o aviso fica visível no relatório
                job.files.append({"name": filename, "stops": 0, "rows_read": 0, "duplicates": 0, "joined": 0,
                                  "method": "", "error": str(exc)})
                job.queue.pop(0)
                mapping = None
                continue
            mapping = None
            job.queue.pop(0)          # o arquivo original sai da memória (só o PDF de intimações fica, em job.sources)
            _add_file(job, idx, filename, data, stops, report)
            del data
        job.mapping_info = None
        if not job.stops:
            errs = "; ".join(f"{f['name']}: {f['error']}" for f in job.files if f["error"])
            raise ValueError(errs or "Nenhum endereço foi encontrado nos arquivos.")
        job.report = _combined_report(job)
        job.state, job.message = "geocodificando", "Localizando endereços no mapa"
        n_mem = geocode_stops(job.stops, lambda a, b: setattr(job, "progress", (a, b)))
        if n_mem:
            job.report.notes.append(f"{n_mem} endereço{'s' if n_mem > 1 else ''} localizado{'s' if n_mem > 1 else ''} pela memória de endereços corrigidos.")
        risk = riskzones.apply(job.stops)
        _risk_notes(job, risk)
        by_cep = [s for s in job.stops if s.note]
        if by_cep:
            shown = "; ".join(f"{s.address} → {s.note.split(': ', 1)[-1].removesuffix(' (confira o nome da rua)')}" for s in by_cep[:5])
            more = f" e mais {len(by_cep) - 5} (marcados na rota)" if len(by_cep) > 5 else ""
            job.report.notes.append(f"{len(by_cep)} endereço(s) com o nome da rua incompleto, localizado(s) pelo CEP — confira: {shown}{more}.")
        doubts = sum(s.status == "revisar" and s.found is not None for s in job.stops)
        if doubts:
            job.report.notes.append(f"{doubts} entrega{'s' if doubts > 1 else ''} em que o CEP e o endereço não combinam "
                                    f"{'foram' if doubts > 1 else 'foi'} para a revisão.")
        job.state, job.message = "revisao", ""
    except Exception as exc:
        job.state, job.error = "erro", str(exc)


def _risk_notes(job: jobs.Job, risk: dict[str, int]) -> None:
    if risk["risco"]:
        n = risk["risco"]
        job.report.notes.append(f"{n} entrega{'s' if n > 1 else ''} em zona de risco {'ficaram' if n > 1 else 'ficou'} "
                                "fora do dia (grupo próprio em \"Fora das rotas\").")
    if risk["revisar"]:
        n = risk["revisar"]
        job.report.notes.append(f"{n} entrega{'s' if n > 1 else ''} perto de uma zona de risco {'foram' if n > 1 else 'foi'} "
                                "para a revisão: inclua ou mande para a zona de risco.")


@app.post("/api/upload")
async def upload(file: list[UploadFile] = File(...)):
    """Um ou mais arquivos (o campo `file` repetido): viram uma lista só."""
    if len(file) > MAX_FILES:
        raise HTTPException(413, f"Arquivos demais (limite de {MAX_FILES} por envio).")
    blobs: list[tuple[str, bytes]] = []
    total = 0
    for f in file:                  # o tamanho é conferido antes de ler o arquivo para a memória
        size = f.size or 0
        if size > MAX_UPLOAD:
            raise HTTPException(413, f"{f.filename or 'Arquivo'}: grande demais (limite de {_size_label(MAX_UPLOAD)} por arquivo).")
        total += size
        if total > MAX_UPLOAD_TOTAL:
            raise HTTPException(413, f"Os arquivos juntos passam do limite de {_size_label(MAX_UPLOAD_TOTAL)}.")
    for f in file:
        data = await f.read()
        blobs.append((f.filename or "", data))
    job = jobs.create()
    job.n_files = len(blobs)
    job.queue = [(i, n, d) for i, (n, d) in enumerate(blobs)]
    del blobs
    threading.Thread(target=_ingest, args=(job,), daemon=True).start()
    return {"job_id": job.id}


@app.post("/api/jobs/{job_id}/mapping")
def set_mapping(job_id: str, body: MappingIn):
    job = _job(job_id)
    if job.state != "mapear" or not job.queue:
        raise HTTPException(409, "Este processamento não está esperando o mapeamento de colunas.")
    if body.columns.get("addr") is None:
        raise HTTPException(400, "Indique qual coluna é o endereço.")
    job.state = "lendo"
    threading.Thread(target=_ingest, args=(job, body.model_dump()), daemon=True).start()
    return _summary(job)


def _job(job_id: str) -> jobs.Job:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Processamento não encontrado ou expirado.")
    return job


OUT_STATUSES = ("descartado", "risco", "revisar")


def _left_out(job: jobs.Job) -> list:
    """Entregas fora das rotas (descartadas, em zona de risco ou ainda em revisão) que têm página no PDF original."""
    return [s for s in job.stops if s.status in OUT_STATUSES and s.pages and s.src in job.sources]


def _tally(job: jobs.Job) -> dict | None:
    """Conta das intimações: recebidas = nas rotas + depois do cálculo + fora + não lidas + repetidas.
    Só entram as entregas de PDF de intimações; da planilha enviada junto, só o que também está no PDF."""
    if not job.received:
        return None
    notices = [s for s in job.stops if s.pages]
    calculated = job.result is not None
    ok = [s for s in notices if s.status == "ok"]
    routes = sum(s.id in job.routed for s in ok) if calculated else len(ok)
    unread = sum(map(pending_unread, notices))
    late = len(ok) - routes
    return {"received": job.received, "routes": routes, "late": late,
            "out": len(notices) - len(ok) - unread,      # descartadas, zona de risco e revisão
            "unread": unread, "repeated": job.repeated, "calculated": calculated}


def _print_block(job: jobs.Job) -> dict | None:
    """Por que o PDF das intimações das rotas ainda não pode ser impresso (None: pode).
    O de fora e o de uma entrega só nunca travam."""
    unread = sum(pending_unread(s) and not s.apart for s in job.stops)
    if unread:
        return {"reason": "nao_lidas", "n": unread}
    if job.result is None:
        return None
    # entrega que entrou, saiu ou mudou de lugar depois do cálculo: ficaria fora das duas impressões
    ok = {s.id: (s.lat, s.lon) for s in job.stops if s.status == "ok"}
    changed = sum(ok.get(i) != job.routed.get(i) for i in ok.keys() | job.routed.keys())
    return {"reason": "lista_mudou", "n": changed} if changed else None


def _block_message(block: dict) -> str:
    if block["reason"] == "lista_mudou":
        return "A lista mudou: recalcule para imprimir."
    n = block["n"]
    return f"Resolva {n} {'intimações não lidas' if n > 1 else 'intimação não lida'} para imprimir."


def _summary(job: jobs.Job) -> dict:
    out_stops = [s for s in job.stops if s.status in OUT_STATUSES]
    with_pages = _left_out(job)
    left = Counter("nao_lidas" if pending_unread(s) else s.status for s in with_pages)
    counts: dict[str, int] = {}
    for s in job.stops:
        counts[s.status] = counts.get(s.status, 0) + 1
    rep = job.report
    return {
        "id": job.id, "state": job.state, "message": job.message, "error": job.error,
        "progress": list(job.progress), "counts": counts, "total": len(job.stops),
        "mapping": job.mapping_info, "files": job.files, "tally": _tally(job),
        "print_block": _print_block(job),
        "left_out": {"descartado": left["descartado"], "risco": left["risco"], "revisar": left["revisar"],
                     "nao_lidas": left["nao_lidas"], "sem_pdf": len(out_stops) - len(with_pages)},
        "report": None if rep is None else {
            "method": rep.method, "rows_read": rep.rows_read, "masked": rep.masked,
            "dropped_columns": sorted(set(rep.dropped_columns)), "skipped_lines": rep.skipped_lines,
            "notes": rep.notes,
        },
    }


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = _job(job_id)
    out = _summary(job)
    out["review"] = [s.public() for s in job.stops if s.status == "revisar"]
    out["discarded"] = [s.public() for s in job.stops if s.status == "descartado"]
    out["risk"] = [s.public() for s in job.stops if s.status == "risco"]
    out["risk_included"] = [s.public() for s in job.stops if s.status == "ok" and s.risk_pick == riskzones.PICK_IN]
    return out


@app.get("/api/jobs/{job_id}/stops")
def job_stops(job_id: str):
    return [s.public() for s in _job(job_id).stops]


@app.delete("/api/jobs/{job_id}")
def job_delete(job_id: str):
    return {"deleted": jobs.delete(job_id)}


# ------------------------------------------------------------------ revisão

_COORDS = re.compile(r"(-?\d{1,2}[.,]\d+)\s*[,; ]\s*(-?\d{1,3}[.,]\d+)")


def _locate(stops, retry: bool = False) -> None:
    """Procura no mapa a pedido do operador. Sem localizador (mapa não instalado, modo isolado), diz o motivo."""
    try:
        geocode_stops(stops, retry=retry)
    except Exception as exc:
        raise HTTPException(503, f"Não foi possível usar o localizador de endereços ({exc}). Nada foi mudado: "
                                 "tente de novo ou use coordenadas.")


@app.patch("/api/jobs/{job_id}/stops/{stop_id}")
def patch_stop(job_id: str, stop_id: int, body: StopPatch):
    job = _job(job_id)
    stop = next((s for s in job.stops if s.id == stop_id), None)
    if not stop:
        raise HTTPException(404, "Parada não encontrada.")
    if stop.unread and body.address is not None and not body.address.strip():
        # o endereço vazio viraria só "Porto Alegre, RS" e a intimação iria para o centro da cidade
        raise HTTPException(400, "Digite o endereço que está na página.")
    before = dict(vars(stop))
    if body.name is not None:
        stop.name = body.name.strip() or stop.name
    if body.risk:
        if body.risk == riskzones.PICK_IN and stop.lat is None:
            raise HTTPException(400, "Esta entrega ainda não foi localizada no mapa: corrija o endereço primeiro.")
        riskzones.pick(stop, body.risk)
    elif body.restore:
        _restore(stop)
    elif body.discard:
        if stop.status != "descartado":      # descartar de novo não apaga o que havia antes
            stop.before_discard = (stop.status, stop.reason, stop.risk, stop.risk_pick, stop.apart)
        riskzones.forget(stop)
        stop.status, stop.reason = "descartado", "descartado na revisão"
    elif body.accept:
        if stop.status != "revisar" or stop.found is None:
            raise HTTPException(400, "Esta entrega não tem posição sugerida para aceitar.")
        stop.lat, stop.lon, stop.precision, stop.side, stop.note = stop.found
        stop.status, stop.reason, stop.found = "ok", APPROX, None
        # não vai para a memória de endereços: a posição continua duvidosa, e o aceite vale só para esta lista
        riskzones.forget(stop)
        riskzones.apply([stop])
    elif body.coords:
        m = _COORDS.search(body.coords)
        if not m:
            raise HTTPException(400, "Coordenadas no formato 'lat, lon' (ex.: -30.0346, -51.2177).")
        lat, lon = float(m[1].replace(",", ".")), float(m[2].replace(",", "."))
        if not in_region(lat, lon):
            raise HTTPException(400, "Coordenadas fora de Porto Alegre.")
        stop.lat, stop.lon, stop.status, stop.precision, stop.reason = lat, lon, "ok", "manual", ""
        stop.side = stop.note = ""
        stop.found = None
        addrmemory.remember(stop.src_query, lat, lon)
        riskzones.forget(stop)
        riskzones.apply([stop])
    elif body.address is not None:
        stop.address, stop.query, stop.status = body.address.strip(), to_query(body.address), "pendente"
        stop.cep, stop.found = find_cep(stop.address), None
        if not check_city(stop, stop.address):
            try:
                _locate([stop])
            except HTTPException:
                vars(stop).update(before)      # senão ficaria "pendente": fora da revisão, da trava e do PDF de fora
                raise
        if stop.status == "ok":
            addrmemory.remember(stop.src_query, stop.lat, stop.lon)    # o texto ORIGINAL da lista passa a valer
        riskzones.forget(stop)
        riskzones.apply([stop])
    elif body.apart is not None:
        if not pending_unread(stop):
            raise HTTPException(400, "Só uma intimação não lida, ainda sem endereço, pode ir separada.")
        stop.apart = body.apart
    _drop_apart([stop])
    return stop.public()


def _restore(stop) -> None:
    """Desfaz um descarte: a entrega volta como estava. Sem descarte para desfazer, vai para a revisão."""
    before = stop.before_discard if stop.status == "descartado" else None
    riskzones.forget(stop)
    if before is None:
        stop.status, stop.reason = "revisar", "restaurada: corrija o endereço ou use coordenadas"
        return
    stop.status, stop.reason, stop.risk, stop.risk_pick, stop.apart = before
    if stop.status in ("ok", "risco") and not stop.risk_pick:
        # localizada e sem decisão da revisão: vale a zona de risco de agora
        stop.status, stop.reason, stop.risk = "ok", "", ""
        riskzones.apply([stop])


def _drop_apart(stops) -> None:
    """Localizada ou descartada, a não lida deixa de ir separada."""
    for s in stops:
        s.apart = s.apart and pending_unread(s)


class MemoryIn(BaseModel):
    enabled: bool


@app.get("/api/enderecos")
def addr_memory_status():
    return {"enabled": addrmemory.enabled(), "count": addrmemory.count()}


@app.put("/api/enderecos")
def addr_memory_set(body: MemoryIn):
    addrmemory.set_enabled(body.enabled)
    return {"enabled": addrmemory.enabled(), "count": addrmemory.count()}


@app.delete("/api/enderecos")
def addr_memory_forget():
    return {"forgotten": addrmemory.forget_all(), "enabled": addrmemory.enabled(), "count": addrmemory.count()}


@app.post("/api/jobs/{job_id}/regeocode")
def regeocode(job_id: str):
    job = _job(job_id)
    _locate(job.stops, retry=True)
    riskzones.apply(job.stops)
    _drop_apart(job.stops)
    return _summary(job)


@app.post("/api/jobs/{job_id}/risco")
def risk_reapply(job_id: str):
    """Confere de novo a lista do dia com as zonas de risco (depois de mudar as zonas). As decisões da revisão ficam."""
    job = _job(job_id)
    if job.state in ("lendo", "mapear", "geocodificando", "calculando"):
        raise HTTPException(409, "Este processamento ainda está em andamento.")
    riskzones.apply(job.stops)
    return _summary(job)


# ------------------------------------------------------------------ cálculo

_CITY_WORDS = [strip_accents(c) for c in RMPA_CITIES]


def _start_query(address: str) -> str:
    """Casa de entregador pode ficar na região metropolitana: só acrescenta Porto Alegre se não houver cidade."""
    low = strip_accents(address).lower()
    if any(c in low for c in _CITY_WORDS) or re.search(r"\brs\b", low):
        return address
    return f"{address}, {SETTINGS.default_city}, RS"


def _resolve(point: PointIn, geocoder, fallback: tuple[float, float] | None = None):
    if point.lat is not None and point.lon is not None:
        return point.lat, point.lon
    if point.address:
        geo = geocoder.geocode(_start_query(point.address), wide=True)
        if geo and in_metro(geo.lat, geo.lon):
            return geo.lat, geo.lon
    return fallback


def _absent(z: ZoneIn) -> bool:
    return z.absent and not z.drivers      # com alguém na lista, a zona não está ausente


def _zone_specs(req: SolveIn, geocoder=None) -> list[zonegroups.ZoneSpec]:
    """Zonas desenhadas do pedido, validadas. Com `geocoder`, também localiza o ponto de saída de cada uma.
    As zonas ausentes ficam de fora: por isso as posições daqui não são as de `req.zones`."""
    k = len(req.drivers)
    out, used = [], set()
    for n, z in enumerate(req.zones, start=1):
        name = z.name.strip() or f"Zona {n}"
        if any(not (-90 <= la <= 90 and -180 <= lo <= 180) for la, lo in z.polygon):
            raise ValueError(f"Zona \"{name}\": contorno com coordenadas inválidas.")
        if _absent(z):
            continue
        if not z.drivers and req.require_drivers:
            raise ValueError(f"Zona \"{name}\": escolha ao menos um entregador para ela.")
        for d in z.drivers:
            if not 0 <= d < k:
                raise ValueError(f"Zona \"{name}\": entregador inexistente na lista.")
            if d in used or z.drivers.count(d) > 1:
                raise ValueError(f"Zona \"{name}\": um entregador só pode estar em uma zona.")
            used.add(d)
        start = None
        if (z.start.address or z.start.lat is not None) and geocoder is not None:
            start = _resolve(z.start, geocoder)
            if start is None:
                raise ValueError(f"Zona \"{name}\": não foi possível localizar o ponto de partida.")
        out.append(zonegroups.ZoneSpec(name, np.array(z.polygon, dtype=float), z.profile, list(z.drivers), start, z.edge_m,
                                       z.parity_m if req.parity else 0.0, z.start.address or ""))
    return out


def _absent_warnings(req: SolveIn, visits, stop_xy, rest_idx) -> list[str]:
    """Aviso de cada zona em que ninguém veio: quantas entregas de dentro do contorno ficaram no restante."""
    out = []
    for n, z in enumerate(req.zones, start=1):
        if not _absent(z):
            continue
        inside = zonegroups.inside_polygon(stop_xy, np.array(z.polygon, dtype=float), z.edge_m)
        count = sum(len(visits[j]) for j in rest_idx if inside[j])
        if count:
            went = "entrega foi" if count == 1 else "entregas foram"
            out.append(f"Zona \"{z.name.strip() or f'Zona {n}'}\": ninguém veio; {count} {went} para o restante.")
    return out


def _out_of_band(drivers: list[dict], tolerance: float | None) -> list[str]:
    """Códigos das rotas da divisão única (e com entregas) cujo km foge da faixa em torno da média. Como no cálculo,
    a rota só de zona que sozinha passa da faixa sai da média (uma de cada vez, a mais longa primeiro), mas continua
    conferida contra ela."""
    loaded = [d for d in drivers if d["balanced"] and d["deliveries"]]
    if tolerance is None or not loaded:
        return []
    ref = list(loaded)
    while True:
        mean = sum(d["km"] for d in ref) / len(ref)
        top = max((d for d in ref if d["zone_deliveries"] and not d["rest_deliveries"]), key=lambda d: d["km"],
                  default=None)
        if len(ref) == 1 or top is None or top["km"] <= (1 + tolerance) * mean:
            break
        ref.remove(top)
    return [d["route"] for d in loaded if abs(d["km"] - mean) > tolerance * mean]


def _zone_warning(zone: zonegroups.ZoneSpec, shared: bool, drivers: list[dict]) -> str:
    """Aviso de zona pesada, com as rotas como estão. `shared`: zona de moto da divisão única, que tem entregas."""
    def hours(minutes):
        return str(round(minutes / 60, 1)).replace(".", ",")

    top = max((d for d in drivers if d["index"] in zone.drivers), key=lambda d: d["total_min"], default=None)
    longest = top["total_min"] if top else 0
    others = [d["total_min"] for d in drivers if d["balanced"] and d["stops"] and d["index"] not in zone.drivers]
    if zone.profile == "pe" and longest > SETTINGS.pedestrian_max_hours * 60:
        limit = f"{SETTINGS.pedestrian_max_hours:g}".replace(".", ",")
        return (f"A rota mais longa a pé leva cerca de {hours(longest)} h, acima de {limit} h. "
                "Coloque mais entregadores nesta zona.")
    # rota que já leva restante não é culpa da zona: a desigualdade fica só no veredito
    if shared and others and longest > 1.3 * (sum(others) / len(others)) and not top["rest_deliveries"]:
        return (f"As rotas desta zona levam até {hours(longest)} h, bem mais que as "
                f"{hours(sum(others) / len(others))} h médias dos outros entregadores. Considere mais entregadores nela.")
    return ""


def _number(drivers: list[dict]) -> None:
    """Código de cada rota, pela posição na lista, e N/total de cada entrega dela, na ordem de visita."""
    for i, d in enumerate(drivers):
        d["route"] = routecode.code(i)
        n = 0
        for row in d["stops"]:
            for x in row["deliveries"]:
                n += 1
                x["seq"] = f"{n}/{d['deliveries']}"


def _zone_name(d: dict) -> str:
    """Zona escrita na capa da rota. Sem grupo, a rota a pé é a do Centro."""
    return d["group"] or ("Centro (a pé)" if d["mode"] == "pe" else "Sem zona")


def _slot(job: jobs.Job, stop, readers: dict) -> tuple[int, object] | None:
    """(página, lugar do número) da intimação de uma entrega, ou None. O resultado fica guardado no job."""
    from pypdf import PdfReader

    if stop.id not in job.slots:
        if stop.src not in readers:
            readers[stop.src] = PdfReader(io.BytesIO(job.sources[stop.src]))
        job.slots[stop.id] = None
        for p in reversed(stop.pages):          # o bloco do destinatário fica no fim; a frente é a mais pesada
            slot = stamp.find_slot(readers[stop.src].pages[p])
            if slot:
                job.slots[stop.id] = (p, slot)
                break
    return job.slots[stop.id]


def _visits(job: jobs.Job) -> tuple[list, list[list], np.ndarray]:
    """Entregas localizadas; várias no mesmo ponto (casa ou condomínio) viram UMA parada."""
    ok = [s for s in job.stops if s.status == "ok"]
    by_point: dict[tuple[float, float], list] = {}
    for s in ok:
        by_point.setdefault((round(s.lat, 6), round(s.lon, 6)), []).append(s)
    visits = list(by_point.values())
    return ok, visits, np.array([[v[0].lat, v[0].lon] for v in visits]).reshape(-1, 2)


def _zone_labels(req: SolveIn, specs, visits, stop_xy):
    """Zona de cada parada, já com a divisão par/ímpar quando ligada. Devolve (rótulos, avisos, grupos da divisa)."""
    ped_on = SETTINGS.pedestrian and req.pedestrian.enabled
    in_zone = pedestrian.inside(stop_xy) if ped_on and len(visits) else np.zeros(len(visits), dtype=bool)
    labels, warns = zonegroups.assign(stop_xy, in_zone, specs)
    rows = []
    if req.parity:
        infos = [(parity.side_of(v[0].query),
                  any(x.side in ("numero", "lado") or (not x.side and x.precision != "aproximado") for x in v), len(v))
                 for v in visits]
        labels, rows = parity.review(stop_xy, infos, specs, labels, [r.model_dump() for r in req.side_rules])
    return labels, warns, rows


@app.post("/api/jobs/{job_id}/divisa")
def side_review(job_id: str, req: SolveIn):
    """Conferência antes de calcular: ruas na divisa, lado, destino proposto e se a posição é estimada."""
    job = _job(job_id)
    req = req.model_copy(update={"parity": True, "require_drivers": False})
    try:
        specs = _zone_specs(req)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _, visits, stop_xy = _visits(job)
    return {"rows": _zone_labels(req, specs, visits, stop_xy)[2]}


@app.post("/api/jobs/{job_id}/previa")
def split_preview(job_id: str, req: SolveIn):
    """Antes de calcular: quantas entregas vão para cada zona, para o Centro e para fora das zonas."""
    job = _job(job_id)
    try:
        specs = _zone_specs(req)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _, visits, stop_xy = _visits(job)
    labels = _zone_labels(req, specs, visits, stop_xy)[0]

    def count(label) -> int:
        return sum(len(visits[j]) for j in np.flatnonzero(labels == label))

    zoned = {d for z in specs for d in z.drivers}
    return {"zones": [{"name": z.name, "deliveries": count(i), "couriers": len(z.drivers)} for i, z in enumerate(specs)],
            "centro": count(zonegroups.BUILTIN), "outside": count(zonegroups.FREE),
            "free_couriers": sum(i not in zoned for i in range(len(req.drivers)))}


def _run_solve(job: jobs.Job, req: SolveIn) -> None:
    try:
        geocoder = make_geocoder()
        job.message = "Localizando ponto padrão e pontos de partida"
        is_default = req.depot.address in (None, "", SETTINGS.default_depot)
        depot = _resolve(req.depot, geocoder, FALLBACK_DEPOT if is_default else None)
        if depot is None:
            raise ValueError("Não foi possível localizar o ponto de partida/chegada informado.")
        starts, bad = [], []
        for i, d in enumerate(req.drivers):
            if not d.start.address and d.start.lat is None:
                starts.append(depot)  # sem endereço próprio: sai do ponto padrão
                continue
            p = _resolve(d.start, geocoder)
            if p is None:
                bad.append(d.label or f"Entregador {i + 1}")
            starts.append(p)
        if bad:
            raise ValueError("Ponto de partida não localizado para: " + ", ".join(bad)
                             + ". Informe o endereço completo ou as coordenadas.")

        risk_zones = riskzones.in_force()
        riskzones.apply(job.stops, risk_zones)     # zonas mudadas depois da leitura também valem; decisões ficam
        avoid = riskzones.avoid_polygons(risk_zones)
        ok, visits, stop_xy = _visits(job)
        if not ok:
            raise ValueError("Não há endereços localizados para roteirizar.")
        routed = {s.id: (s.lat, s.lon) for s in ok}   # antes das contas: a revisão pode mudar enquanto calcula
        job.state, job.message = "calculando", "Calculando tempos de deslocamento e rotas"

        zone_names, zone_centers = zones.load()
        zone_idx = zones.assign(stop_xy)
        for v, z in zip(visits, zone_idx):
            for s in v:
                s.zone = zone_names[z]

        method = {"v": "", "w": ""}

        def matrix_fn(coords):
            t, d, method["v"] = build_matrix(coords, avoid=avoid)
            if req.traffic != 1.0:      # o mapa não conhece o trânsito do dia: o tempo de deslocamento cresce pelo fator
                t = np.rint(t * req.traffic).astype(t.dtype)
            return t, d

        def walk_matrix_fn(coords):
            t, d, method["w"] = build_walk_matrix(coords)
            return t, d

        service = SETTINGS.service_seconds if req.service_seconds is None else req.service_seconds
        zw = SETTINGS.zone_weight if req.zone_weight is None else req.zone_weight
        extra = SETTINGS.extra_delivery_seconds
        tol = SETTINGS.delivery_tolerance_seconds if req.tolerance_seconds is None else req.tolerance_seconds
        # tempo parado = base da parada + extra por entrega adicional + tolerância de CADA entrega
        visit_service = np.array([service + extra * (len(v) - 1) + tol * len(v) for v in visits], dtype=np.int64)
        time_limit = req.time_limit or SETTINGS.solver_seconds

        # Zonas: a zona a pé do Centro vem primeiro; depois as zonas desenhadas (cada uma com seu grupo de
        # entregadores); o restante vai para qualquer entregador de moto, com ou sem zona.
        ped_on = SETTINGS.pedestrian and req.pedestrian.enabled
        specs = _zone_specs(req, geocoder)
        labels, zone_warnings, sides = _zone_labels(req, specs, visits, stop_xy)
        for zi, z in enumerate(specs):
            for j in np.flatnonzero(labels == zi):
                for s in visits[j]:
                    s.zone = z.name
        walk_idx, rest_idx = np.flatnonzero(labels == zonegroups.BUILTIN), np.flatnonzero(labels == zonegroups.FREE)
        walkers = {d for z in specs if z.profile == "pe" for d in z.drivers}
        motos = [i for i in range(len(req.drivers)) if i not in walkers]
        zone_warnings += _absent_warnings(req, visits, stop_xy, rest_idx)
        if req.require_drivers and not req.drivers:
            raise ValueError("Informe pelo menos um entregador ou desmarque \"Exigir entregador em todas as zonas\".")
        if rest_idx.size and not motos and req.require_drivers:
            raise ValueError("Há entregas fora das zonas e nenhum entregador de moto. "
                             "Deixe ao menos um entregador fora das zonas a pé ou desenhe uma zona para o resto.")
        walk_start, walk_addr = None, ""
        if walk_idx.size:
            ps = req.pedestrian.start
            if ps.address or ps.lat is not None:
                walk_start, walk_addr = _resolve(ps, geocoder), ps.address or ""
                if walk_start is None:
                    raise ValueError("Não foi possível localizar o ponto de saída do entregador a pé.")
            else:
                dlat, dlon, walk_addr = pedestrian.default_start()
                walk_start = (dlat, dlon)

        # Zona sem entregador (e sobra sem nenhuma moto) vira uma rota própria, sem entregador definido.
        crew = [(d.label or f"Entregador {i + 1}", d.start.address or "") for i, d in enumerate(req.drivers)]
        own_start = [bool(d.start.address) or d.start.lat is not None for d in req.drivers]
        unassigned: set[int] = set()
        couriers = [" ".join(d.label.split()) for d in req.drivers]     # quem leva, o que a capa imprime

        def virtual(label):
            unassigned.add(len(crew))
            crew.append((label, ""))
            starts.append(depot)
            own_start.append(False)
            return len(crew) - 1

        no_crew = set()                       # zonas que chegaram sem entregador
        for zi, z in enumerate(specs):
            if z.drivers:
                continue
            no_crew.add(zi)
            if (labels == zi).any():
                z.drivers.append(virtual(z.name))
            else:
                zone_warnings.append(f"Zona \"{z.name}\": nenhuma entrega hoje e nenhum entregador; não gerou rota.")
        leftover = None
        if rest_idx.size and not motos:
            leftover = virtual("Fora das zonas")
            motos = [leftover]
        zone_of = {d: zi for zi, z in enumerate(specs) for d in z.drivers}

        # quem não sai de casa parte do ponto da zona (se houver); todos chegam no ponto de chegada
        for z in specs:
            for d in z.drivers if z.profile == "moto" else ():
                if z.start and not own_start[d]:
                    starts[d] = z.start
                    crew[d] = (crew[d][0], z.start_address)

        # Divisão única: o restante e as zonas de moto com presentes, entre todas as motos de uma vez. Cada
        # parada de zona só vai para o grupo dela; a do restante, para qualquer uma.
        joint = [zi for zi, z in enumerate(specs) if z.profile == "moto" and z.drivers and zi not in no_crew]
        main_idx, allowed = rest_idx, None
        if joint:
            main_idx = np.flatnonzero(np.isin(labels, [zonegroups.FREE, *joint]))
            allowed = np.array([[labels[j] == zonegroups.FREE or d in specs[labels[j]].drivers for d in motos]
                                for j in main_idx], dtype=bool).reshape(len(main_idx), len(motos))
        balanced = set(motos) - {leftover}

        def sub(idx):
            return dict(stop_service=visit_service[idx], stop_deliveries=np.array([len(visits[j]) for j in idx]))

        res = None if not motos else solve(
            stop_xy[main_idx].reshape(-1, 2), np.array([starts[i] for i in motos]).reshape(-1, 2),
            np.array(depot), matrix_fn,
            service_seconds=service, balance=req.balance, time_limit=time_limit,
            zone_idx=zone_idx[main_idx], zone_centers=zone_centers, zone_weight=zw, balance_by=req.balance_by,
            km_tolerance=req.km_tolerance, allowed=allowed, **sub(main_idx),
        )
        total_seconds = res.total_seconds if res else 0
        wres = None
        if walk_idx.size:   # uma só rota, de pedestre, que acaba na última entrega; sem equilibrar com as motos
            wres = solve(
                stop_xy[walk_idx], np.array([walk_start]), np.array(walk_start), walk_matrix_fn,
                service_seconds=service, balance=0.0, time_limit=min(time_limit, 15), open_end=True, **sub(walk_idx),
            )
            total_seconds += wres.total_seconds
        zone_runs = []      # (zona, paradas, resultado, ponto de saída do grupo a pé)

        def zlimit(idx):    # grupo pequeno não precisa do tempo todo
            return max(3, min(time_limit, 15, 2 + len(idx) // 20))

        for zi, z in enumerate(specs):
            idx = np.flatnonzero(labels == zi)
            if not z.drivers or zi in joint:
                continue
            zstart = None
            if z.profile == "pe":
                zstart = z.start or (tuple(stop_xy[idx][np.argmin(((stop_xy[idx] - z.polygon.mean(0)) ** 2).sum(1))])
                                     if idx.size else tuple(z.polygon.mean(0)))
                zsol = solve(
                    stop_xy[idx].reshape(-1, 2), np.array([zstart] * len(z.drivers)), np.array(zstart), walk_matrix_fn,
                    service_seconds=service, balance=req.balance if len(z.drivers) > 1 else 0.0, open_end=True,
                    time_limit=zlimit(idx), balance_by=req.balance_by, **sub(idx),
                )
            else:       # zona sem nomes: a rota própria dela
                zsol = solve(
                    stop_xy[idx].reshape(-1, 2), np.array([starts[d] for d in z.drivers]), np.array(depot), matrix_fn,
                    service_seconds=service, balance=req.balance, time_limit=zlimit(idx),
                    balance_by=req.balance_by, km_tolerance=req.km_tolerance, **sub(idx),
                )
            total_seconds += zsol.total_seconds
            zone_runs.append((z, idx, zsol, zstart))
        if not method["v"]:
            method["v"] = method["w"] or "estimativa"

        route_of: dict[int, list[int]] = {}     # paradas (visitas) de cada rota, na ordem: base de "mover parada"

        def make_driver(i, label, start, start_addr, idxs, legs, meters, end, end_addr, mode):
            route_of[i] = [int(x) for x in idxs]
            seq = [visits[j] for j in idxs]
            svc = [int(visit_service[j]) for j in idxs]
            t, rows = 0, []
            for order, (v, leg, leg_m, sv) in enumerate(zip(seq, legs, meters, svc), start=1):
                t += leg
                s = v[0]
                rows.append({
                    "order": order, "id": s.id, "name": s.name, "address": s.address, "code": s.code,
                    "n_deliveries": len(v),
                    "deliveries": [{"id": x.id, "name": x.name, "address": x.address, "code": x.code, "note": x.note} for x in v],
                    "note": s.note, "zone": s.zone, "lat": s.lat, "lon": s.lon, "leg_min": round(leg / 60, 1), "leg_km": round(leg_m / 1000, 1),
                    "eta_min": round(t / 60), "precision": s.precision,
                })
                t += sv
            travel = sum(legs)
            # zone_deliveries: entregas da zona da própria rota; rest_deliveries: todas as outras. Rota de zona (moto
            # ou a pé) tem as dela em zone; moto em zona soma o restante em rest; moto sem zona, sobra e o a pé do
            # Centro têm tudo em rest.
            own = sum(len(visits[j]) for j in idxs if i in zone_of and labels[j] == zone_of[i])
            zc = Counter(v[0].zone for v in seq).most_common()
            if mode == "pe":                      # a pé não volta: acaba na última entrega
                end, end_addr = ((seq[-1][0].lat, seq[-1][0].lon), seq[-1][0].address) if seq else (start, start_addr)
            return {
                "index": i, "label": label, "courier": couriers[i] if i < len(couriers) else "",
                "mode": mode, "unassigned": i in unassigned, "group": "",
                "own_start": i < len(own_start) and own_start[i],
                "assignable": i in unassigned, "leftover": i == leftover,   # rota criada sem entregador
                "start": {"lat": start[0], "lon": start[1], "address": start_addr},
                "end": {"lat": end[0], "lon": end[1], "address": end_addr},
                "count": len(seq), "deliveries": sum(len(v) for v in seq), "stops": rows,
                "balanced": i in balanced, "zone_deliveries": own, "rest_deliveries": sum(len(v) for v in seq) - own,
                "travel_min": round(travel / 60), "total_min": round((travel + sum(svc)) / 60),
                "last_leg_min": round(legs[-1] / 60, 1) if legs else 0,
                "km": round(sum(meters) / 1000, 1),
                "zones": [{"name": n, "count": c} for n, c in zc],
                "main_zone_share": round(zc[0][1] / len(seq), 2) if seq else 0,
                # sem origem no 1º link: o Maps parte da localização atual de quem abre o link
                "links": build_links([(v[0].lat, v[0].lon) for v in seq], None if mode == "pe" else end,
                                     per_link=SETTINGS.maps_waypoints_per_link,
                                     mode="walking" if mode == "pe" else "driving"),
            }

        built: dict[int, dict] = {}
        for j, i in enumerate(motos):
            idxs = [int(main_idx[x]) for x in res.routes[j]]
            built[i] = make_driver(
                i, crew[i][0], starts[i], crew[i][1], idxs,
                res.leg_seconds[j], res.leg_meters[j], depot, req.depot.address or "", "moto")
            if i == leftover:
                built[i]["group"] = crew[i][0]
            elif i in zone_of:
                built[i]["group"] = specs[zone_of[i]].name
        for z, idx, zsol, zstart in zone_runs:
            for j, g in enumerate(z.drivers):
                idxs = [int(idx[x]) for x in zsol.routes[j]]
                if z.profile == "pe":
                    built[g] = make_driver(g, crew[g][0], zstart, "", idxs, zsol.leg_seconds[j], zsol.leg_meters[j],
                                           zstart, "", "pe")
                else:
                    built[g] = make_driver(g, crew[g][0], starts[g], crew[g][1], idxs, zsol.leg_seconds[j],
                                           zsol.leg_meters[j], depot, req.depot.address or "", "moto")
                built[g]["group"] = z.name
        drivers_out = [built[i] for i in range(len(crew))]
        walker = None
        if wres is not None:
            idxs = [int(walk_idx[j]) for j in wres.routes[0]]
            walker_name = " ".join(req.pedestrian.name.split())
            walker = make_driver(len(crew), walker_name or pedestrian.LABEL, walk_start, walk_addr, idxs,
                                 wres.leg_seconds[0], wres.leg_meters[0], walk_start, walk_addr, "pe")
            walker["courier"] = walker_name

        # Trajeto por ruas para o mapa (OSRM ou malha offline; na estimativa, linhas retas entre as paradas).
        def route_pts(d):
            return ([(d["start"]["lat"], d["start"]["lon"]), *((s["lat"], s["lon"]) for s in d["stops"]),
                     (d["end"]["lat"], d["end"]["lon"])] if d["stops"] else [])

        all_out = drivers_out + ([walker] if walker else [])
        for d in all_out:
            d["path"] = None
        _number(all_out)
        moto_out = [d for d in all_out if d["mode"] == "moto"]
        if method["v"] in ("osrm", "ruas") and any(d["stops"] for d in moto_out):
            job.message = "Traçando o trajeto por ruas"
            pts = [route_pts(d) for d in moto_out]
            try:
                paths = osrm_paths(pts) if method["v"] == "osrm" else mapdata.router().paths(pts, avoid=avoid)
            except Exception:
                paths = [None] * len(pts)
            for d, p in zip(moto_out, paths):
                d["path"] = p
        foot_out = [d for d in all_out if d["mode"] == "pe" and d["stops"]]
        if foot_out and method["w"] == "osrm":
            try:
                for d, p in zip(foot_out, osrm_paths([route_pts(d) for d in foot_out],
                                                     base_url=SETTINGS.osrm_foot_url, profile="walking")):
                    d["path"] = p
            except Exception:
                pass

        shares = [(d["main_zone_share"], d["count"]) for d in drivers_out if d["count"] and not d["group"]]
        pedestrian_out = {"enabled": bool(ped_on), "active": walker is not None,
                          "polygon": pedestrian.polygon().tolist() if ped_on else [],
                          "matrix": method["w"], "warning": ""}
        if walker and walker["total_min"] > SETTINGS.pedestrian_max_hours * 60:
            pedestrian_out["warning"] = (
                f"A rota a pé tem {walker['deliveries']} entregas e leva cerca de {round(walker['total_min'] / 60, 1)} h, "
                f"acima de {SETTINGS.pedestrian_max_hours:g} h. Considere dividir a zona do Centro com outro entregador.")
        near = zonegroups.near_border(stop_xy, specs)

        def shared(zi):
            return zi in joint and bool((labels == zi).any())

        zones_out = []
        for zi, z in enumerate(specs):
            zones_out.append({
                "name": z.name, "profile": z.profile, "polygon": z.polygon.tolist(), "drivers": z.drivers,
                "unassigned": zi in no_crew,
                "visits": int((labels == zi).sum()),
                "deliveries": int(sum(len(visits[j]) for j in np.flatnonzero(labels == zi))),     # só as da zona
                "near_border": near[zi], "warning": _zone_warning(z, shared(zi), drivers_out),
            })
        failed = []                      # páginas sem lugar para o número, por PDF (com o nome, se há mais de um)
        if job.sources:
            job.message, readers = "Procurando o lugar do número nas intimações", {}
            missing: dict[int, list] = {}
            for s in ok:
                if s.pages and s.src in job.sources and _slot(job, s, readers) is None:
                    missing.setdefault(s.src, []).append(s)
            failed = [{"file": group[0].file if len(job.sources) > 1 else "", "pages": sorted(s.pages[0] + 1 for s in group)}
                      for _, group in sorted(missing.items())]
        job.routed = routed
        job.result = {
            "calculated_at": datetime.datetime.now().isoformat(timespec="minutes"),
            "depot": {"lat": depot[0], "lon": depot[1], "address": req.depot.address or ""},
            "balance": req.balance, "balance_by": req.balance_by, "km_tolerance": req.km_tolerance, "zone_weight": zw, "matrix": method["v"], "service_seconds": service,
            "total_min": round(total_seconds / 60), "status": res.status if res else "ok",
            "deliveries": len(ok), "visits": len(visits), "extra_delivery_seconds": extra, "tolerance_seconds": tol, "traffic": req.traffic,
            "zone_purity": round(sum(a * b for a, b in shares) / max(sum(b for _, b in shares), 1), 2),
            "out_of_band": _out_of_band(all_out, req.km_tolerance),
            "drivers": all_out, "pedestrian": pedestrian_out, "zones": zones_out, "zone_warnings": zone_warnings, "sides": sides,
            "has_pages": bool(job.sources), "stamp_failed": failed, "route_max_hours": SETTINGS.route_max_hours,
            "unrouted": [s.public() for s in job.stops if s.status == "revisar"],
            "risk": {
                "out": sum(s.status == "risco" for s in job.stops),
                "included": sum(s.status == "ok" and s.risk_pick == riskzones.PICK_IN for s in job.stops),
                "zones": len(risk_zones), "areas": len(avoid),
                # desvio das áreas no cálculo: só pelas ruas do mapa offline (OSRM e estimativa não sabem desviar)
                "avoided": bool(avoid) and method["v"] == "ruas",
            },
        }

        def move(stop_id: int, to: int, preview: bool) -> dict:
            """Passa uma parada (e as entregas do mesmo ponto) de uma rota de moto para outra e reordena só essas duas.
            Com preview=True só devolve antes e depois; a mesma conta é reaproveitada se logo em seguida vier a aplicação."""
            res_ = job.result
            if res_ is None:
                raise HTTPException(409, "Calcule as rotas antes de mover paradas.")
            by_idx = {d["index"]: d for d in res_["drivers"]}
            vi = next((j for j, v in enumerate(visits) if any(x.id == stop_id for x in v)), None)
            if vi is None:
                raise HTTPException(404, "Entrega não encontrada nas rotas.")
            src = next((i for i, ix in route_of.items() if vi in ix), None)
            if src is None:
                raise HTTPException(404, "Esta entrega não está em nenhuma rota.")
            if to not in by_idx:
                raise HTTPException(404, "Entregador não encontrado.")
            if to == src:
                raise HTTPException(400, "A parada já está na rota deste entregador.")
            if by_idx[src]["mode"] != "moto" or by_idx[to]["mode"] != "moto":
                raise HTTPException(400, "Só dá para mover paradas entre rotas de moto (a rota a pé tem outro cálculo).")
            key = (stop_id, to)
            pend = job.pending_move
            if pend and pend["key"] == key:
                nsrc, nto, new_routes = pend["src"], pend["to"], pend["routes"]
            else:
                saved = {src: list(route_of[src]), to: list(route_of[to])}

                def rebuild(i, idxs):
                    d = by_idx[i]
                    start = (d["start"]["lat"], d["start"]["lon"])
                    order, legs, meters = [], [], []
                    if idxs:
                        ix = np.array(idxs)
                        sol = solve(stop_xy[ix].reshape(-1, 2), np.array([start]), np.array(depot), matrix_fn,
                                    service_seconds=service, balance=0.0, time_limit=2,
                                    stop_service=visit_service[ix], stop_deliveries=np.array([len(visits[j]) for j in idxs]))
                        order, legs, meters = [idxs[x] for x in sol.routes[0]], sol.leg_seconds[0], sol.leg_meters[0]
                    nd = make_driver(i, d["label"], start, d["start"]["address"], order, legs, meters, depot,
                                     req.depot.address or "", "moto")
                    nd["group"], nd["path"] = d["group"], None
                    # "Quem leva?" já respondido continua, com o nome de antes guardado para voltar
                    nd.update({k: d[k] for k in ("route", "courier", "unassigned", "route_name", "listed_courier") if k in d})
                    if method["v"] in ("osrm", "ruas") and nd["stops"]:
                        try:
                            nd["path"] = (osrm_paths([route_pts(nd)]) if method["v"] == "osrm"
                                          else mapdata.router().paths([route_pts(nd)], avoid=avoid))[0]
                        except Exception:
                            nd["path"] = None
                    return nd, order

                try:
                    nsrc, o_src = rebuild(src, [j for j in saved[src] if j != vi])
                    nto, o_to = rebuild(to, saved[to] + [vi])
                finally:
                    route_of[src], route_of[to] = saved[src], saved[to]    # a prévia não muda nada
                new_routes = {src: o_src, to: o_to}
                job.pending_move = {"key": key, "src": nsrc, "to": nto, "routes": new_routes}

            def brief(d):
                return {"deliveries": d["deliveries"], "count": d["count"], "total_min": d["total_min"], "km": d["km"]}

            out = {
                "preview": preview, "stop": stop_id, "from": src, "to": to,
                "from_label": by_idx[src]["label"], "to_label": by_idx[to]["label"],
                "deliveries": len(visits[vi]), "address": visits[vi][0].address,
                "before": {"from": brief(by_idx[src]), "to": brief(by_idx[to])},
                "after": {"from": brief(nsrc), "to": brief(nto)},
            }
            if preview:
                return out
            route_of.update(new_routes)
            old_total = by_idx[src]["total_min"] + by_idx[to]["total_min"]
            drivers = [nsrc if d["index"] == src else nto if d["index"] == to else d for d in res_["drivers"]]
            _number(drivers)      # cada rota conta a sua: só as duas mexidas mudam de números
            res_["out_of_band"] = _out_of_band(drivers, req.km_tolerance)
            res_["zones"] = [{**z, "warning": _zone_warning(spec, shared(zi), drivers)}
                             for zi, (spec, z) in enumerate(zip(specs, res_["zones"]))]
            res_["drivers"] = drivers      # só depois de numeradas: um PDF ou CSV pode ser pedido a qualquer momento
            res_["total_min"] += nsrc["total_min"] + nto["total_min"] - old_total
            sh = [(d["main_zone_share"], d["count"]) for d in res_["drivers"] if d["index"] < len(crew) and d["count"] and not d["group"]]
            res_["zone_purity"] = round(sum(a * b for a, b in sh) / max(sum(b for _, b in sh), 1), 2)
            res_["manual_moves"] = res_.get("manual_moves", 0) + 1
            job.pending_move = None
            return out

        job.mover, job.pending_move = move, None
        job.state, job.message = "pronto", ""
    except Exception as exc:
        job.state, job.error = "erro", str(exc)


@app.post("/api/jobs/{job_id}/move")
def move_stop(job_id: str, body: MoveIn):
    """Mover uma parada de um entregador de moto para outro, antes de enviar as rotas (preview=True mostra o antes e depois)."""
    job = _job(job_id)
    mover = job.mover            # lido uma vez: um recálculo pode começar no meio do pedido
    if job.state != "pronto" or job.result is None or mover is None:
        raise HTTPException(409, "Calcule as rotas antes de mover paradas.")
    with job.lock:
        return mover(body.stop, body.to, body.preview)


@app.post("/api/jobs/{job_id}/solve")
def start_solve(job_id: str, req: SolveIn):
    job = _job(job_id)
    if job.state in ("lendo", "mapear", "geocodificando", "calculando"):
        raise HTTPException(409, "Este processamento ainda está em andamento.")
    try:
        _zone_specs(req)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    job.state, job.error, job.result = "calculando", "", None
    job.routed = {}
    job.mover = job.pending_move = None
    threading.Thread(target=_run_solve, args=(job, req), daemon=True).start()
    return _summary(job)


@app.get("/api/jobs/{job_id}/result")
def result(job_id: str):
    job = _job(job_id)
    found = job.result
    if found is None:
        raise HTTPException(409, "Resultado ainda não disponível.")
    return found


# ------------------------------------------------------------------ histórico de km por entregador

class KmDayIn(BaseModel):
    date: str | None = None


def _km_rows(result: dict) -> tuple[list[kmlog.KmRow], int]:
    """Linhas do registro do dia e quantas rotas ficaram de fora por não terem entregador."""
    saved = driverstore.load()
    ped = result.get("pedestrian")
    foot_matrix = ped.get("matrix") if isinstance(ped, dict) else None

    def calc_of(matrix) -> str:
        return "ruas" if matrix in ("ruas", "osrm") else "estimativa"     # só vale como ruas o que se sabe que foi pelas ruas
    rows: list[kmlog.KmRow] = []
    skipped = 0
    for d in result["drivers"]:
        if d["unassigned"]:
            skipped += 1
            continue
        if d["count"] == 0:
            continue
        found = driverstore.find(saved, d["label"])
        # "Quem leva?" deu a rota a outra pessoa: a casa é a de quem está na lista, então quem assumiu saiu do ponto
        swapped = driverstore.key(d.get("courier", "")) != driverstore.key(d.get("listed_courier", d.get("courier", "")))
        start = "a pe" if d["mode"] == "pe" else "casa" if d.get("own_start") and not swapped else "ponto"
        name = (found.name if found else d["label"])[:60]
        calc = calc_of(foot_matrix if d["mode"] == "pe" else result.get("matrix"))
        rows.append(kmlog.KmRow(name=name, km=d["km"], deliveries=d["deliveries"],
                                stops=d["count"], start=start, calc=calc))
    return rows, skipped


def _km_date(value: str | None) -> str | None:
    """Valida AAAA-MM-DD com a mesma regra de KmDay; vazio vira None."""
    if not value:
        return None
    try:
        return kmlog.KmDay(date=value, saved_at="").date
    except ValueError as exc:
        raise HTTPException(422, "Data inválida; use AAAA-MM-DD.") from exc


@app.post("/api/jobs/{job_id}/km")
def km_register(job_id: str, body: KmDayIn):
    job = _job(job_id)
    with job.lock:
        found = job.result
        if found is None or job.state != "pronto":
            raise HTTPException(409, "Calcule as rotas antes de registrar o dia.")
        rows, skipped = _km_rows(found)
    date = _km_date(body.date) or datetime.date.today().isoformat()
    saved_at = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        day = kmlog.KmDay(date=date, saved_at=saved_at, rows=rows)
    except ValueError as exc:
        raise HTTPException(422, "Não foi possível registrar o dia: há mais rotas do que o limite do histórico.") from exc
    try:
        replaced = kmlog.record(day)
    except ValueError as exc:
        raise HTTPException(422, f"O histórico chegou ao limite de {kmlog.MAX_DAYS} dias: remova dias antigos ou esqueça o histórico.") from exc
    return {"date": date, "saved_at": saved_at, "rows": len(rows), "skipped": skipped, "replaced": replaced}


@app.get("/api/km")
def km_report(de: str | None = None, ate: str | None = None):
    start, end = _km_date(de), _km_date(ate)
    log = kmlog.load()
    out = kmlog.summarize(log, start, end)
    out["dates"] = [{"date": d.date, "saved_at": d.saved_at, "rows": len(d.rows), "km": round(sum(r.km for r in d.rows), 1),
                     "estimated": any(r.calc == "estimativa" for r in d.rows)}
                    for d in log.days if (not start or d.date >= start) and (not end or d.date <= end)]
    return out


@app.get("/api/km.csv")
def km_csv(de: str | None = None, ate: str | None = None):
    text = "\ufeff" + kmlog.to_csv(kmlog.load(), _km_date(de), _km_date(ate))
    return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="km.csv"'})


@app.delete("/api/km/{date}")
def km_remove(date: str):
    if not kmlog.remove(date):
        raise HTTPException(404, "Não há registro nesta data.")
    return {"removed": True}


@app.delete("/api/km")
def km_clear():
    kmlog.clear()
    return {"cleared": True}


@app.post("/api/jobs/{job_id}/quem")
def set_courier(job_id: str, body: WhoIn):
    """"Quem leva?": troca o nome de qualquer rota calculada, sem recalcular. O envelope não muda: leva o código da rota."""
    job = _job(job_id)
    found = job.result
    if job.state != "pronto" or found is None:
        raise HTTPException(409, "Calcule as rotas antes de dizer quem leva.")
    with job.lock:
        d = next((d for d in found["drivers"] if d["index"] == body.driver), None)
        if d is None:
            raise HTTPException(404, "Rota não encontrada.")
        name = " ".join(body.name.split())
        d.setdefault("route_name", d["label"])          # o rótulo e o nome do cálculo, para onde o "" volta
        d.setdefault("listed_courier", d["courier"])
        d["label"], d["courier"] = name or d["route_name"], name or d["listed_courier"]
        d["unassigned"] = d["assignable"] and not name    # só a rota criada sem entregador volta a ficar sem um
        job.pending_move = None       # uma prévia de mudança guardada ainda teria o nome antigo
    return d


@app.get("/api/jobs/{job_id}/paginas.pdf")
def pages_pdf(job_id: str, driver: int | None = None, stop: int | None = None, numerar: bool = True,
              fora: bool = False):
    """Páginas das intimações de um entregador (ou de todos, um após o outro), na ordem da rota; com
    `stop`, só as de uma entrega (para conferir o original na revisão); com `fora`, as das entregas que não entram
    nas rotas (descartadas, em zona de risco, sem resolver e não lidas). Com `numerar`, cada intimação de uma rota
    leva o número dela na janela do envelope. Cada rota começa pela capa dela (ver `cover`), e cada grupo das de fora,
    pela folha separadora. Fora do `stop`, intimação de páginas ímpares é seguida de uma em branco (impressão frente e
    verso). Abre no navegador, que já oferece imprimir e salvar.
    O PDF das rotas é recusado (409) enquanto a conta das intimações não fecha (ver `_print_block`)."""
    from pypdf import PdfReader, PdfWriter

    job = _job(job_id)
    if not job.sources:
        raise HTTPException(404, "Esta lista não veio de um PDF de intimações.")
    marks: dict[int, tuple[str, str]] = {}
    before: dict[int, list] = {}            # entrega antes da qual entram folhas do app: capa ou separadora
    if stop is not None:
        if not 0 <= stop < len(job.stops):
            raise HTTPException(404, "Entrega não encontrada.")
        ids = [stop]
    elif fora:
        left = _left_out(job)
        if not left:
            raise HTTPException(404, "Nenhuma intimação ficou de fora das rotas.")
        kind = {s.id: "nao_lidas" if pending_unread(s) else s.status for s in left}
        groups = [(label, [i for i, k in kind.items() if k == key])
                  for key, label in (("descartado", "DESCARTADAS"), ("risco", "ZONA DE RISCO"),
                                     ("revisar", "SEM RESOLVER"), ("nao_lidas", "NÃO LIDAS"))]
        groups = [(label, g) for label, g in groups if g]
        if len(groups) > 1 or groups[0][0] == "NÃO LIDAS":     # as não lidas saem sempre com a folha delas
            before = {g[0]: cover.divider(f"{label} ({len(g)})") for label, g in groups}
        ids = [i for _, g in groups for i in g]
    else:
        found = job.result
        block = _print_block(job) if found is not None else None
        if block:
            raise HTTPException(409, _block_message(block))
        if found is None or job.result is not found:     # recálculo no meio da conferência: ela não vale para este
            raise HTTPException(409, "Resultado ainda não disponível.")
        drivers = [d for d in found["drivers"] if driver is None or d["index"] == driver]
        if not drivers:
            raise HTTPException(404, "Entregador não encontrado.")
        ids = [x["id"] for d in drivers for r in d["stops"] for x in r["deliveries"]]
        for d in drivers:
            # a capa vai antes da primeira entrega da rota que tem página; sem nenhuma, sairia uma folha solta
            paged = [x["id"] for r in d["stops"] for x in r["deliveries"]
                     if job.stops[x["id"]].pages and job.stops[x["id"]].src in job.sources]
            if paged:
                before[paged[0]] = cover.route_cover(d["route"], d["courier"], _zone_name(d), d["deliveries"],
                                                     d["count"], found["calculated_at"], len(paged))
        if numerar:
            marks = {x["id"]: (d["route"], x["seq"]) for d in drivers for r in d["stops"] for x in r["deliveries"]}
    readers: dict[int, PdfReader] = {}     # um por PDF de origem (a lista pode vir de vários)
    writer = PdfWriter()
    for i in ids:
        s = job.stops[i]
        if s.src not in job.sources:
            continue
        if s.src not in readers:
            readers[s.src] = PdfReader(io.BytesIO(job.sources[s.src]))
        for sheet in before.get(i, ()):
            writer.add_page(sheet)
        mark = marks.get(i)
        found = _slot(job, s, readers) if mark else None
        for p in s.pages:
            page = writer.add_page(readers[s.src].pages[p])
            if found and p == found[0]:
                stamp.apply(page, found[1], *mark)
        # frente e verso: intimação de páginas ímpares ganha um verso, para a próxima folha começar numa frente
        if stop is None and len(s.pages) % 2:
            last = writer.pages[-1].mediabox
            writer.add_blank_page(width=last.width, height=last.height)
    if not writer.pages:
        raise HTTPException(404, "Nenhuma página para este entregador.")
    buf = io.BytesIO()
    writer.write(buf)
    name = (f"intimacao-pagina-{job.stops[stop].pages[0] + 1}" if stop is not None
            else "intimacoes-de-fora" if fora else "intimacoes" if driver is None else f"intimacoes-rota-{drivers[0]['route']}")
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})


@app.get("/api/jobs/{job_id}/export.csv")
def export_csv(job_id: str, driver: int | None = None):
    job = _job(job_id)
    found = job.result
    if found is None:
        raise HTTPException(409, "Resultado ainda não disponível.")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["entregador", "ordem", "nome", "endereco", "codigo_rastreio", "zona", "latitude", "longitude",
                "chegada_estimada_min", "distancia_trecho_km", "numero", "rota"])
    for d in found["drivers"]:
        if driver is not None and d["index"] != driver:
            continue
        for r in d["stops"]:
            for x in r["deliveries"]:  # uma linha por entrega; a ordem se repete nas entregas da mesma parada
                w.writerow([d["label"], r["order"], x["name"], x["address"], x["code"], r["zone"],
                            r["lat"], r["lon"], r["eta_min"], r["leg_km"], x["seq"], d["route"]])
    return Response(
        ("﻿" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rotas.csv"'},
    )
