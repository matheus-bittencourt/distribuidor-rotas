"""Divisão com restrição de quem pode levar cada parada (zonas protegidas + restante)."""
import numpy as np
import pytest

from app.matrix import estimated_dist_m, estimated_matrix
from app.solver import _rebalance, solve

DEPOT = np.array([-30.0262, -51.2062])
CENTROS = [(-30.000, -51.160), (-30.090, -51.230), (-30.070, -51.140)]   # zona i; quem é dela parte daqui
CASAS = np.array([(-30.010, -51.190), (-30.050, -51.180), (-30.060, -51.230), (-30.010, -51.140),
                  (-30.080, -51.160), (-30.030, -51.120)])


def _matriz(c):
    return estimated_matrix(c), estimated_dist_m(c)


def _mapa(zonas, resto, k, perto_do=None):
    """zonas: {entregador ou tupla: nº de paradas}. As paradas das zonas vêm primeiro; devolve
    (paradas, partidas, quem pode levar cada uma). perto_do: 50 do restante ficam perto da casa dele."""
    rng = np.random.default_rng(5)
    starts = CASAS[:k].copy()
    pts, allowed = [], []
    for z, (donos, qtd) in enumerate(zonas.items()):
        donos = list(donos) if isinstance(donos, tuple) else [donos]
        starts[donos] = CENTROS[z]
        pts.append(CENTROS[z] + rng.normal(0, 0.012, (qtd, 2)))
        allowed.append(np.tile(np.isin(np.arange(k), donos), (qtd, 1)))
    perto = 0 if perto_do is None else 50
    if perto:
        pts.append(starts[perto_do] + rng.normal(0, 0.010, (perto, 2)))
    pts.append(rng.uniform([-30.10, -51.23], [-29.99, -51.13], (resto - perto, 2)))
    allowed.append(np.ones((resto, k), dtype=bool))
    return np.vstack(pts), starts, np.vstack(allowed)


def _run(zonas, resto, k, perto_do=None, balance=0.7, by="km", km_tolerance=None):
    pts, starts, allowed = _mapa(zonas, resto, k, perto_do)
    r = solve(pts, starts, DEPOT, _matriz, 120, balance, 8, balance_by=by, km_tolerance=km_tolerance,
              allowed=allowed)
    return r, allowed


def _run_allowed(allowed, n=5, k=2, balance=0.7, **kw):
    pts = np.random.default_rng(1).uniform([-30.10, -51.23], [-29.99, -51.13], (n, 2))
    return solve(pts, CASAS[:k], DEPOT, _matriz, 120, balance, 4, allowed=allowed, **kw)


def _ok(r, allowed):
    """Cada parada aparece uma vez, e só em quem pode levá-la."""
    todas = sorted(i for x in r.routes for i in x)
    return todas == list(range(len(allowed))) and all(allowed[i, v] for v, x in enumerate(r.routes) for i in x)


def _tempos(r):
    return [sum(leg) + 120 * len(x) for leg, x in zip(r.leg_seconds, r.routes)]


def _desvio_km(r):
    km = np.array([sum(m) for m in r.leg_meters], dtype=float)
    return np.abs(km / km.mean() - 1).max()


def test_zona_protegida_e_zona_leve_recebe_restante():
    # 0: zona com 6 paradas; 1: sem zona; 60 paradas de restante
    r, allowed = _run(zonas={0: 6}, resto=60, k=2)
    assert _ok(r, allowed) and len(r.routes[0]) > 6


def test_zona_pesada_de_dois_nao_impede_o_equilibrio_dos_outros():
    # 0 e 1 dividem 160 paradas; 2, 3 e 4 dividem 60 de restante, 50 delas perto do 2
    r, allowed = _run(zonas={(0, 1): 160}, resto=60, k=5, perto_do=2)
    t = _tempos(r)
    assert _ok(r, allowed) and all(set(r.routes[v]) <= set(range(160)) for v in (0, 1))
    assert max(t[2:]) / min(t[2:]) < 1.35, t


def test_redistribuicao_passa_do_primeiro_bloco_de_origens():
    # três na zona pesada enchem o 1º bloco de origens e só trocam entre si; o desequilíbrio entre os
    # outros três (30, 2 e 2 paradas) só é visto no bloco seguinte
    rng = np.random.default_rng(5)
    pts = np.vstack([CENTROS[0] + rng.normal(0, 0.012, (240, 2)), CENTROS[1] + rng.normal(0, 0.012, (34, 2))])
    coords = np.vstack([pts, [CENTROS[0]] * 3, [CENTROS[1]] * 3, DEPOT])
    travel, dist = _matriz(coords)
    n = len(pts)
    allowed = np.ones((n, 6), dtype=bool)
    allowed[:240, 3:] = False
    routes = [list(range(v, 240, 3)) for v in range(3)] + [list(range(240, 270)), [270, 271], [272, 273]]
    out, _ = _rebalance(routes, 6, n, n + 6, dist, travel, np.full(len(coords), 120), np.ones(n), (1.0, 1.0, 4.0),
                        allowed=allowed)
    assert all(allowed[i, v] for v, x in enumerate(out) for i in x)
    assert sorted(i for x in out for i in x) == list(range(n))
    assert len(out[3]) < 25 and min(len(out[4]), len(out[5])) > 2, [len(x) for x in out]


def test_sem_ninguem_livre_o_restante_vai_para_as_zonas():
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=30, k=2)
    assert _ok(r, allowed)


def test_equilibrio_zero():
    r, _ = _run(zonas={0: 10}, resto=30, k=2, balance=0.0)
    assert len(r.routes[0]) == 10
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=30, k=2, balance=0.0)
    assert _ok(r, allowed)


def test_parada_sem_ninguem_e_recusada():
    with pytest.raises(ValueError):
        _run_allowed(np.zeros((5, 2), dtype=bool))


@pytest.mark.parametrize("shape", [(5,), (5, 3), (4, 2), (2, 5)])
def test_formato_errado_e_recusado(shape):
    with pytest.raises(ValueError):
        _run_allowed(np.ones(shape, dtype=bool))


@pytest.mark.parametrize("balance", [0.0, 1.0])
def test_conjuntos_sobrepostos(balance):
    # o entregador 1 está em dois conjuntos; o 3 é o único livre
    allowed = np.ones((60, 4), dtype=bool)
    allowed[:20] = [True, True, False, False]
    allowed[20:40] = [False, True, True, False]
    r = _run_allowed(allowed, n=60, k=4, balance=balance, km_tolerance=0.15)
    assert _ok(r, allowed)


@pytest.mark.parametrize("balance", [0.0, 1.0])
def test_menos_paradas_que_entregadores_e_entregador_sem_parada(balance):
    # 2 paradas para um conjunto de três, 1 para um só; o entregador 4 não pode levar nenhuma
    allowed = np.zeros((3, 5), dtype=bool)
    allowed[:2, :3] = True
    allowed[2, 3] = True
    pts = _mapa({}, 3, 5)[0]
    r = solve(pts, CASAS[:5], DEPOT, _matriz, 120, balance, 4, allowed=allowed)
    assert _ok(r, allowed) and r.routes[3] == [2] and r.routes[4] == []
    assert r.leg_seconds[4] == [int(_matriz(np.vstack([CASAS[4], DEPOT]))[0][0, 1])]


def test_faixa_de_km_vale_quando_as_zonas_permitem():
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=180, k=5, by="km", km_tolerance=0.15, balance=1.0)
    assert _ok(r, allowed) and _desvio_km(r) <= 0.18, _desvio_km(r)
