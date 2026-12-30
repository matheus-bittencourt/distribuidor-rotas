"""Divisão com restrição de quem pode levar cada parada (zonas protegidas + restante)."""
import numpy as np
import pytest

import app.solver as S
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
    r, allowed = _run(zonas={(0, 1): 160}, resto=60, k=5, perto_do=2, balance=1.0)
    t = _tempos(r)
    assert _ok(r, allowed) and all(set(r.routes[v]) <= set(range(160)) for v in (0, 1))
    assert max(t[2:]) / min(t[2:]) < 1.35, t


def test_zona_pesada_com_carga_parecida_nao_piora_os_livres():
    # o mesmo mapa em "Carga parecida": os três livres não ficam piores do que calculados sozinhos
    pts, starts, allowed = _mapa({(0, 1): 160}, 60, 5, perto_do=2)
    junto = solve(pts, starts, DEPOT, _matriz, 120, 1.0, 8, km_tolerance=0.15, allowed=allowed)
    sozinhos = solve(pts[160:], starts[2:], DEPOT, _matriz, 120, 1.0, 8, km_tolerance=0.15)

    def medidas(r):        # razão de tempo e km total das três últimas rotas
        t = _tempos(r)[-3:]
        return max(t) / min(t), sum(map(sum, r.leg_meters[-3:]))

    (razao, km), (razao_ref, km_ref) = medidas(junto), medidas(sozinhos)
    assert _ok(junto, allowed) and razao <= 1.05 * razao_ref and km <= 1.05 * km_ref, (razao, razao_ref, km, km_ref)


def test_zona_pouco_acima_da_media():
    # 0 tem 44 paradas de zona, média 40 por pessoa: os três terminam com tempo parecido
    r, allowed = _run(zonas={0: 44}, resto=76, k=3, balance=1.0)
    t = _tempos(r)
    assert _ok(r, allowed)
    assert max(t[1:]) / min(t[1:]) < 1.35 and max(t) / min(t) < 1.35, t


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


@pytest.mark.parametrize("pesada", [160, 240])
def test_zona_pesada_nao_faz_os_livres_rodarem_a_mais(pesada):
    # a zona de 0 e 1 não pode ceder paradas: os outros três não rodam mais do que se fossem calculados sozinhos
    pts, starts, allowed = _mapa({(0, 1): pesada}, 60, 5)
    junto = solve(pts, starts, DEPOT, _matriz, 120, 1.0, 6, km_tolerance=0.15, allowed=allowed)
    sozinhos = solve(pts[pesada:], starts[2:], DEPOT, _matriz, 120, 1.0, 6, km_tolerance=0.15)
    km = sum(sum(m) for m in junto.leg_meters[2:])
    ref = sum(sum(m) for m in sozinhos.leg_meters)
    assert _ok(junto, allowed) and km <= 1.15 * ref, km / ref
    t = _tempos(junto)
    assert max(t[:2]) / min(t[:2]) < 1.1, t      # os dois da zona continuam equilibrados entre si


def test_um_livre_com_muitas_zonas_leves_nao_comeca_com_quase_tudo():
    # 7 com zona de 8 paradas e 1 livre: o restante é de todos; referência: o mesmo mapa sem restrição
    rng = np.random.default_rng(4)
    n, k = 300, 8
    starts = rng.uniform([-30.10, -51.23], [-29.99, -51.13], (k, 2))
    pts = rng.uniform([-30.10, -51.23], [-29.99, -51.13], (n, 2))
    allowed = np.ones((n, k), dtype=bool)
    for v in range(k - 1):
        zona = slice(8 * v, 8 * v + 8)
        pts[zona] = starts[v] + rng.normal(0, 0.005, (8, 2))
        allowed[zona] = np.arange(k) == v
    run = lambda a: solve(pts, starts, DEPOT, _matriz, 120, 1.0, 8, km_tolerance=0.15, allowed=a)
    r, ref = run(allowed), run(None)
    km, km_ref = (sum(map(sum, x.leg_meters)) for x in (r, ref))
    assert _ok(r, allowed) and km <= 1.15 * km_ref, km / km_ref


def test_equilibrio_zero_sem_ninguem_livre_vai_por_proximidade():
    pts, starts, allowed = _mapa({0: 10, 1: 10}, 30, 2)
    r = solve(pts, starts, DEPOT, _matriz, 120, 0.0, 4, allowed=allowed)
    travel = _matriz(np.vstack([pts, starts, DEPOT]))[0]
    n = len(pts)
    ancoras = [[n + v, *np.flatnonzero(~allowed[:, 1 - v])] for v in range(2)]     # partida e zona de cada um
    for i in range(20, n):
        perto = min((0, 1), key=lambda v: travel[ancoras[v], i].min())
        assert i in r.routes[perto], i


@pytest.mark.parametrize("by,fatias,faixa", [("stops", (0.25, 1.0, 1.0), (6.0, 1.0, 1.0)),
                                             ("km", (0.25, 1.0, 1.0), (6.0, 0.0, 1.0))])
def test_pesos_da_faixa_por_criterio(by, fatias, faixa, monkeypatch):
    # em "km" as entregas só contam na largura inicial das fatias, nunca na redistribuição
    usados = {"_sectors": set(), "_rebalance": set()}
    for nome in usados:
        def espia(*a, _nome=nome, _original=getattr(S, nome), **kw):
            usados[_nome].add(tuple(a[8]))
            return _original(*a, **kw)
        monkeypatch.setattr(S, nome, espia)
    pts, starts, allowed = _mapa({0: 10}, 30, 3)
    solve(pts, starts, DEPOT, _matriz, 120, 1.0, 4, balance_by=by, km_tolerance=0.15, allowed=allowed)
    assert usados == {"_sectors": {fatias}, "_rebalance": {faixa}}


def test_o_restante_comeca_repartido_pela_folga_de_cada_um(monkeypatch):
    # quem já tem uma zona pequena começa com uma fatia do restante menor que a dos outros
    larguras = []
    original = S._sectors

    def espia(idx, drivers, *a, **kw):
        if kw.get("widths") is not None:
            larguras.append((list(drivers), list(kw["widths"])))
        return original(idx, drivers, *a, **kw)

    monkeypatch.setattr(S, "_sectors", espia)
    pts, starts, allowed = _mapa({0: 6}, 24, 3)
    r = solve(pts, starts, DEPOT, _matriz, 120, 1.0, 4, allowed=allowed)
    (quem, largura), = larguras
    assert _ok(r, allowed) and quem == [0, 1, 2] and largura[0] < min(largura[1:]), (quem, largura)


def _cinturao(na_zona, espalhamento, centro):
    """200 paradas, 5 entregadores: zona de 0 e 1 (que partem do centro dela) e o resto numa área à parte."""
    rng = np.random.default_rng(5)
    starts = CASAS[:5].copy()
    starts[:2] = centro
    pts = np.vstack([centro + rng.normal(0, espalhamento, (na_zona, 2)),
                     rng.uniform([-30.06, -51.23], [-30.01, -51.17], (200 - na_zona, 2))])
    allowed = np.ones((200, 5), dtype=bool)
    allowed[:na_zona, 2:] = False
    return pts, starts, allowed


@pytest.mark.parametrize("na_zona", [76, 84])      # 0,95 e 1,05 da média só em tempo parado
def test_zona_longe_nao_recebe_restante_nem_faz_os_livres_rodarem_a_mais(na_zona):
    pts, starts, allowed = _cinturao(na_zona, 0.03, np.array([-30.16, -51.12]))
    r = solve(pts, starts, DEPOT, _matriz, 120, 1.0, 4, km_tolerance=0.15, allowed=allowed)
    sozinhos = solve(pts[na_zona:], starts[2:], DEPOT, _matriz, 120, 1.0, 4, km_tolerance=0.15)
    km, ref = sum(map(sum, r.leg_meters[2:])), sum(map(sum, sozinhos.leg_meters))
    assert _ok(r, allowed) and len(r.routes[0]) + len(r.routes[1]) == na_zona, [len(x) for x in r.routes]
    assert km <= 1.15 * ref, km / ref


def test_zona_densa_e_perto_recebe_parte_do_restante():
    # 1,05 da média em tempo parado, mas quase sem deslocamento: ainda tem folga
    pts, starts, allowed = _cinturao(84, 0.003, np.array([-30.03, -51.20]))
    r = solve(pts, starts, DEPOT, _matriz, 120, 1.0, 4, km_tolerance=0.15, allowed=allowed)
    t = _tempos(r)
    assert _ok(r, allowed) and len(r.routes[0]) + len(r.routes[1]) > 84, [len(x) for x in r.routes]
    assert max(t) / min(t) < 1.15, t


@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_zona_pesada_com_todas_as_paradas_nao_divide_por_zero():
    r, allowed = _run(zonas={(0, 1): 40}, resto=0, k=4, balance=1.0)
    assert _ok(r, allowed) and r.routes[2] == [] and r.routes[3] == []


@pytest.mark.parametrize("na_zona,centro", [(40, (-30.16, -51.12)), (20, (-30.30, -51.10))])
def test_zona_longe_com_poucas_paradas_nao_estica_o_km_dos_outros(na_zona, centro, monkeypatch):
    # há folga de tempo, mas só a zona já passa da faixa de km: entra na conta do tempo e não na do km
    pts, starts, allowed = _cinturao(na_zona, 0.03, np.array(centro))
    run = lambda: solve(pts, starts, DEPOT, _matriz, 120, 1.0, 3, km_tolerance=0.15, allowed=allowed)
    r = run()
    monkeypatch.setattr(S, "BAND_WEIGHTS", (0.0, 0.0, 1.0))      # referência: o km fora do objetivo
    ref = run()
    km, km_ref = (sum(map(sum, x.leg_meters)) for x in (r, ref))
    t = _tempos(r)
    assert _ok(r, allowed) and km <= 1.05 * km_ref, km / km_ref
    assert max(t) / min(t) <= 1.15, t


@pytest.mark.parametrize("da_zona,quem_comeca", [(1470, [1, 2]), (1350, [0, 1, 2])])   # folga de 1,3% e de 6,9%
def test_quem_quase_nao_tem_folga_comeca_sem_restante(da_zona, quem_comeca, monkeypatch):
    # tudo no mesmo ponto (sem deslocamento): 0 tem uma parada de zona e há 30 de 100 s de restante
    iniciais = []
    original = S._sectors

    def espia(idx, drivers, *a, **kw):
        if len(idx) == 30 and a[7] > 0:          # a[7] = quanto igualar: a estimativa do nível usa 0
            iniciais.append(list(drivers))
        return original(idx, drivers, *a, **kw)

    monkeypatch.setattr(S, "_sectors", espia)
    # só o começo interessa; sem deslocamento, a redistribuição não tem km para comparar
    monkeypatch.setattr(S, "_rebalance", lambda routes, *a, **kw: (routes, 0))
    pts = np.tile(DEPOT, (31, 1))
    allowed = np.ones((31, 3), dtype=bool)
    allowed[0, 1:] = False
    r = solve(pts, np.tile(DEPOT, (3, 1)), DEPOT, _matriz, 120, 1.0, 3, stop_service=[da_zona] + [100] * 30,
              allowed=allowed)
    assert _ok(r, allowed) and iniciais == [quem_comeca], iniciais


def test_varias_zonas_longe_nao_se_escondem_umas_das_outras(monkeypatch):
    # três zonas longe (dois entregadores cada), dois livres: cada uma já fora da faixa não puxa a média das outras
    rng = np.random.default_rng(5)
    centros = np.array([(-30.16, -51.12), (-29.90, -51.12), (-30.13, -51.05)])
    starts = np.vstack([np.repeat(centros, 2, axis=0), CASAS[:2]])
    pts = np.vstack([c + rng.normal(0, 0.03, (30, 2)) for c in centros]
                    + [rng.uniform([-30.06, -51.23], [-30.01, -51.17], (300, 2))])
    allowed = np.ones((390, 8), dtype=bool)
    for z in range(3):
        allowed[30 * z:30 * z + 30] = np.isin(np.arange(8), [2 * z, 2 * z + 1])
    run = lambda: solve(pts, starts, DEPOT, _matriz, 120, 1.0, 2, km_tolerance=0.15, allowed=allowed)
    r = run()
    monkeypatch.setattr(S, "BAND_WEIGHTS", (0.0, 0.0, 1.0))      # referência: o km fora do objetivo
    ref = run()
    km, km_ref = (sum(map(sum, x.leg_meters)) for x in (r, ref))
    assert _ok(r, allowed) and km <= 1.05 * km_ref, km / km_ref


@pytest.mark.parametrize("km_tolerance", [None, 0.15])
@pytest.mark.parametrize("by", ["km", "time", "stops"])
def test_tudo_no_ponto_de_chegada_nao_move_para_quem_nao_pode(by, km_tolerance):
    """Sem distância nem tempo parado as médias são zero, e um objetivo NaN não pode aplicar um movimento."""
    allowed = np.array([[True, False, True]] * 5 + [[False, True, False]])
    r = solve(np.tile(DEPOT, (6, 1)), np.tile(DEPOT, (3, 1)), DEPOT, _matriz, 0, 1.0, 4, balance_by=by,
              km_tolerance=km_tolerance, allowed=allowed)
    assert _ok(r, allowed), r.routes
