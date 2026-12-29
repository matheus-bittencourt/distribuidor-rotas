"""Estado em memória de cada processamento. Nada de nomes/endereços vai para disco.

Cada job expira depois de JOB_TTL_MINUTES sem uso (e pode ser apagado na hora via DELETE). Uso é um pedido
da tela sobre ele (`get`); leitura e cálculo em andamento não expiram, e o prazo conta a partir do fim deles.
"""
from __future__ import annotations

import gc
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field

from .config import SETTINGS
from .models import ExtractReport, Stop

BUSY = {"lendo", "geocodificando", "calculando"}   # estados com trabalho em andamento


@dataclass
class Job:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    touched: float = field(default_factory=time.time)   # último uso: é dele que conta a expiração
    state: str = "lendo"          # lendo | mapear | geocodificando | revisao | calculando | pronto | erro
    # Arquivos ainda não lidos, (posição, nome, bytes): o primeiro fica aqui enquanto espera o mapeamento de colunas.
    queue: list[tuple[int, str, bytes]] = field(default_factory=list)
    n_files: int = 1              # quantos arquivos vieram no envio
    files: list[dict] = field(default_factory=list)   # resultado por arquivo (nome, entregas, duplicadas, erro)
    parts: list[tuple[str, ExtractReport]] = field(default_factory=list)   # relatório de leitura de cada arquivo
    codes: dict[str, Stop] = field(default_factory=dict)   # entrega de cada código já visto (repetidos entre arquivos saem)
    # Conta das intimações (só PDF de intimações), somada por arquivo antes de qualquer eliminação.
    received: int = 0
    repeated: int = 0
    mapping_info: dict | None = None
    message: str = ""
    progress: tuple[int, int] = (0, 0)
    error: str = ""
    stops: list[Stop] = field(default_factory=list)
    report: ExtractReport | None = None
    result: dict | None = None
    routed: dict[int, tuple[float, float]] = field(default_factory=dict)   # entregas do último cálculo e onde estavam
    # PDFs de intimações: os originais ficam na memória enquanto o job existe (por posição no envio), para
    # montar o PDF de cada entregador com as páginas das entregas dele. Somem junto com o job.
    sources: dict[int, bytes] = field(default_factory=dict)
    slots: dict = field(default_factory=dict)      # por entrega: (página, lugar do número no envelope) ou None
    # Mover parada entre entregadores (criado a cada cálculo, com o contexto dele): função e a prévia pendente.
    mover: object | None = None
    pending_move: dict | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __setattr__(self, name: str, value) -> None:
        # Ao terminar um trabalho demorado o prazo recomeça. Antes de trocar o estado, para a limpeza nunca
        # ver o job já parado e ainda com o último uso antigo.
        if name == "state" and value not in BUSY and getattr(self, "state", None) in BUSY:
            super().__setattr__("touched", time.time())
        super().__setattr__(name, value)


_JOBS: dict[str, Job] = {}
_LOCK = threading.Lock()


@contextmanager
def _locked():
    """Trava o registro. Se algum job saiu, coleta o lixo já fora da trava: o job aponta para si mesmo
    (`mover`), e sem a coleta os dados demoram a sair da memória. Quem tira um job anota o id na lista."""
    removed: list[str] = []
    with _LOCK:
        yield removed
    if removed:
        gc.collect()


def _purge(removed: list[str]) -> None:
    cutoff = time.time() - SETTINGS.job_ttl_minutes * 60
    expired = [j for j, job in _JOBS.items() if job.state not in BUSY and job.touched < cutoff]
    for jid in expired:
        _JOBS.pop(jid, None)
    removed += expired


def purge() -> None:
    """Tira da memória os processamentos vencidos."""
    with _locked() as removed:
        _purge(removed)


def sweep_forever(stop: threading.Event, every: float = 300) -> None:
    """Limpeza periódica: sem ela, os dados vencidos só sairiam da memória no próximo acesso."""
    while not stop.wait(every):
        try:
            purge()
        except Exception:     # uma passada com erro não pode acabar com as próximas
            logging.getLogger(__name__).exception("falha na limpeza dos processamentos vencidos")


def create() -> Job:
    with _locked() as removed:
        _purge(removed)
        job = Job()
        _JOBS[job.id] = job
        return job


def get(job_id: str) -> Job | None:
    with _locked() as removed:
        _purge(removed)           # antes de renovar: o pedido não ressuscita um job vencido
        job = _JOBS.get(job_id)
        if job:
            job.touched = time.time()
        return job


def count() -> int:
    """Quantos processamentos (com dados de entrega) estão na memória agora."""
    with _locked() as removed:
        _purge(removed)
        return len(_JOBS)


def delete(job_id: str) -> bool:
    with _locked() as removed:
        if _JOBS.pop(job_id, None) is not None:     # sem guardar o job numa variável: a coleta não o levaria
            removed.append(job_id)
        return job_id in removed
