import gc
import threading
import time
import weakref

import pytest
from fastapi.testclient import TestClient

from app import jobs
from app.config import Settings
from app.main import app


@pytest.fixture
def relogio(monkeypatch):
    t = [1_000_000.0]; monkeypatch.setattr(jobs.time, "time", lambda: t[0])
    monkeypatch.setattr(jobs, "_JOBS", {}); return t


def test_padrao_e_dez_horas():
    assert Settings.job_ttl_minutes == 600


def test_uso_renova_o_prazo(relogio):
    j = jobs.create(); j.state = "pronto"
    for _ in range(3):
        relogio[0] += 9 * 3600; assert jobs.get(j.id) is j
    relogio[0] += 10 * 3600 + 1; assert jobs.get(j.id) is None


def test_calculo_em_andamento_nao_expira(relogio):
    j = jobs.create(); j.state = "calculando"; relogio[0] += 20 * 3600
    jobs.purge(); assert jobs.count() == 1


@pytest.mark.parametrize("ocupado,fim", [("lendo", "mapear"), ("geocodificando", "revisao"),
                                         ("calculando", "pronto"), ("calculando", "erro")])
def test_prazo_conta_do_fim_do_trabalho_demorado(relogio, ocupado, fim):
    j = jobs.create(); j.state = ocupado; relogio[0] += 20 * 3600
    j.state = fim
    jobs.purge(); assert jobs.count() == 1
    relogio[0] += 10 * 3600 + 1; jobs.purge(); assert jobs.count() == 0


def test_limpeza_sozinha_e_contagem_nao_renova(relogio):
    j = jobs.create(); j.state = "pronto"; relogio[0] += 9 * 3600; jobs.count()
    relogio[0] += 3601; jobs.purge(); assert jobs._JOBS == {}


def test_vencido_sai_de_fato_da_memoria(relogio):
    """O `mover` do cálculo aponta de volta para o job: o ciclo não pode segurar os dados na memória."""
    def cria():
        j = jobs.create(); j.state = "pronto"; j.mover = lambda: j
        return weakref.ref(j)

    gc.disable()
    try:
        ref = cria(); relogio[0] += 10 * 3600 + 1
        jobs.purge(); assert ref() is None
    finally:
        gc.enable()


def test_apagado_sai_de_fato_da_memoria(relogio):
    """"Apagar dados da sessão" vale na hora, mesmo com o `mover` apontando de volta para o job."""
    def cria():
        j = jobs.create(); j.state = "pronto"; j.mover = lambda: j
        return j.id, weakref.ref(j)

    gc.disable()
    try:
        jid, ref = cria()
        assert jobs.delete(jid); assert ref() is None
    finally:
        gc.enable()


def test_limpeza_periodica_sobrevive_a_erro_e_para_logo(monkeypatch):
    passadas, stop = [], threading.Event()

    def purge():
        passadas.append(1)
        if len(passadas) == 1:
            raise RuntimeError("falha de teste")
        stop.set()

    monkeypatch.setattr(jobs, "purge", purge)
    t = threading.Thread(target=jobs.sweep_forever, args=(stop, 0.01), daemon=True)
    t.start(); t.join(5)
    assert not t.is_alive() and len(passadas) == 2


def test_parada_nao_espera_o_intervalo():
    stop = threading.Event()
    t = threading.Thread(target=jobs.sweep_forever, args=(stop, 3600), daemon=True)
    t.start(); stop.set(); t.join(2)
    assert not t.is_alive()


def _limpezas():
    return [t for t in threading.enumerate() if t.name == "limpeza-jobs" and t.is_alive()]


def test_limpeza_so_roda_com_o_app_no_ar():
    assert not _limpezas()           # importar o app não liga nada
    with TestClient(app):
        (t,) = _limpezas()
        assert t.daemon
    t.join(2); assert not t.is_alive()
