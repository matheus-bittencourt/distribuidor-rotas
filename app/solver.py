"""Divide as paradas entre N entregadores e ordena cada rota.

Problema: cada entregador sai do PRÓPRIO ponto de partida e todos terminam no MESMO ponto final; o custo é
tempo de deslocamento + tempo parado. O que se quer igualar entre os entregadores é a CARGA: km rodados,
entregas e tempo ao mesmo tempo (o critério escolhido ganha peso maior). Com o km em faixa, o número de
entregas não pesa no resultado (salvo ao igualar por paradas), só na largura inicial das fatias: ele já aparece no
tempo parado.

Etapas:
  1. Setores: as paradas são agrupadas em "fatias de pizza" a partir do ponto de partida (k-means balanceado
     num anel em torno dele), de modo que cada fatia tenha paradas perto e longe. Zonas da cidade puxam as
     paradas para o centro da zona com peso pequeno (no máximo MAX_ZONE_WEIGHT).
  2. Capacidade: a largura de cada fatia é ajustada por uma medida combinada de km, entregas e tempo.
  3. Cada fatia é ordenada como caminho aberto (partida -> paradas -> chegada) com OR-Tools.
  4. Redistribuição: paradas saem da rota mais sobrecarregada para as folgadas, avaliando o efeito real em km,
     entregas e tempo de cada rota, até a carga ficar equilibrada (ou acabar o orçamento de movimentos,
     proporcional ao parâmetro `balance`). Igualar custa km no total: quem moraria "perto" roda mais.
  5. Cada rota é reordenada.

Com `allowed` (quem pode levar cada parada, para zonas protegidas), as etapas 1 e 2 são feitas por grupo de
paradas com os mesmos permitidos e a redistribuição nunca passa uma parada a quem não pode levá-la. Zona
pesada (o tempo de rota só com ela já passa do que os outros levariam ficando com todo o restante) é igualada à
parte: não recebe o restante e não entra na média dos outros, que senão alongariam as próprias rotas à toa.
O restante começa repartido pela folga de tempo de cada um. Com km em faixa, a zona que tem folga de tempo mas
só com as suas paradas já passa da faixa fica na conta do tempo e fora da do km: não há como trazê-la para
dentro, e a média maior faria os outros alongarem as rotas.

Medido (1400 entregas reais de Porto Alegre, 14 entregadores, mesma partida): agrupar por manchas de bairro
deixava km 33-120, entregas 90-112 e tempo 5,3-8,7 h; igualar só km deixava entregas de 8 a 170. Esta
abordagem com km prioritário deixou km 74-85, entregas 98-102 e tempo 7,0-7,3 h, com ~45% mais km no total.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from scipy.optimize import linear_sum_assignment
from scipy.sparse.csgraph import connected_components

from .matrix import estimated_dist_m

MODE_WEIGHTS = {            # pesos (km, entregas, tempo) usados para medir a carga e redistribuir
    "km": (6.0, 1.0, 1.0),
    "time": (1.0, 1.0, 4.0),
    "stops": (1.0, 4.0, 1.0),   # no modo "paradas" a medida de entregas conta paradas, não entregas
}
BALANCE_MODES = tuple(MODE_WEIGHTS)
BAND_WEIGHTS = (6.0, 0.0, 1.0)        # km em faixa: peso do desvio ALÉM da faixa, entregas, tempo
BAND_ADAPT_WEIGHTS = (0.25, 1.0, 1.0)  # na largura das fatias o km conta pouco; as entregas contam só aqui, para
                                       # reduzir o risco de uma cidade desigual prender o resultado num começo ruim
BAND_STOPS_WEIGHTS = (6.0, 1.0, 1.0)  # os mesmos dois, ao igualar por quantidade de paradas
BAND_STOPS_ADAPT_WEIGHTS = (0.25, 1.0, 1.0)
KM_TIE_PEN = 0.2            # com km em faixa: entre equilíbrios equivalentes, vence o menor km total
REFINE_STEPS = (1.0, 1.0, 1.0)  # passadas de redistribuição, cada uma seguida de reordenação das rotas (TSP)
ADAPT_POWER = 0.5           # expoente do ajuste de largura das fatias, x balance
ADAPT_ITERS = 12            # rodadas de ajuste da largura das fatias
POLAR_BETA = 0.25           # quanto da posição real (além do ângulo) entra no agrupamento em fatias
MAX_ZONE_WEIGHT = 0.15      # a zona nunca pesa mais que 15% (limite pedido: a carga vem antes)
KM_GROWTH_PEN = 6.0           # penalidade pelo aumento do km total, x (1 - balance): 100% = sem penalidade
MIN_SLACK = 0.05            # folga (fração do nível) abaixo da qual não se começa com nada do restante
ZONE_PEN_AT_MAX = 0.06      # penalidade por parada fora da zona de origem, no peso máximo de zona


@dataclass
class SolveResult:
    routes: list[list[int]]        # por entregador: índices de paradas na ordem de visita
    leg_seconds: list[list[int]]   # por entregador: tempo de cada trecho (len = paradas + 1)
    total_seconds: int
    status: str
    leg_meters: list[list[int]] | None = None  # por entregador: distância de cada trecho


def _project(latlon: np.ndarray, origin: np.ndarray | None = None) -> np.ndarray:
    lat0, lon0 = (latlon.mean(0) if origin is None else origin)
    x = (latlon[:, 1] - lon0) * math.cos(math.radians(lat0)) * 111.32
    y = (latlon[:, 0] - lat0) * 110.57
    return np.column_stack([x, y])


def _balanced(xy: np.ndarray, k: int, caps: np.ndarray | None = None, centers: np.ndarray | None = None,
              iters: int = 15, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """k-means com tamanho de grupo controlado: grupo j recebe no máximo caps[j] pontos (iguais por padrão,
    ± 1). Resolvido como designação; devolve (rótulos, centros)."""
    n = len(xy)
    caps = np.full(k, math.ceil(n / k)) if caps is None else np.asarray(caps, dtype=int)
    if centers is None:
        rng = np.random.default_rng(seed)
        cs = [xy[rng.integers(n)]]
        for _ in range(1, k):  # k-means++
            d2 = np.min([((xy - c) ** 2).sum(1) for c in cs], axis=0)
            p = d2 / d2.sum() if d2.sum() > 0 else None
            cs.append(xy[rng.choice(n, p=p)])
        centers = np.array(cs)
    centers = centers.copy()
    owner = np.repeat(np.arange(k), caps)  # um "espaço" por vaga de cada grupo
    labels = np.full(n, -1, dtype=int)
    for _ in range(iters):
        d2 = ((xy[:, None, :] - centers[None, :, :]) ** 2).sum(2)
        rows, cols = linear_sum_assignment(d2[:, owner])
        new = np.empty(n, dtype=int)
        new[rows] = owner[cols]
        if np.array_equal(new, labels):
            break
        labels = new
        for j in range(k):
            m = labels == j
            if m.any():
                centers[j] = xy[m].mean(0)
    return labels, centers


def balanced_clusters(xy: np.ndarray, k: int, iters: int = 15, seed: int = 0) -> np.ndarray:
    """k-means com grupos de tamanho igual (± 1). Devolve o rótulo (0..k-1) de cada ponto."""
    return _balanced(xy, k, iters=iters, seed=seed)[0]


def _nn_cost(mat: np.ndarray, start: int, members: np.ndarray, end: int) -> float:
    """Custo aproximado de start -> members -> end: vizinho mais próximo + 2-opt. Serve só para comparar
    entregadores entre si (o vizinho mais próximo puro superestima grupos esparsos)."""
    if len(members) == 0:
        return float(mat[start, end])
    left, cur, path = list(members), start, [start]
    while left:
        j = min(range(len(left)), key=lambda i: mat[cur, left[i]])
        cur = left.pop(j)
        path.append(cur)
    path.append(end)
    p = np.array(path)
    m = len(p) - 2
    for _ in range(4):
        improved = False
        for i in range(1, m):
            js = np.arange(i + 1, m + 1)
            delta = (mat[p[i - 1], p[js]] + mat[p[i], p[js + 1]]
                     - mat[p[i - 1], p[i]] - mat[p[js], p[js + 1]])
            k = int(np.argmin(delta))
            if delta[k] < -1e-9:
                j = int(js[k])
                p[i:j + 1] = p[i:j + 1][::-1].copy()
                improved = True
        if not improved:
            break
    return float(mat[p[:-1], p[1:]].sum())


def _fix_sum(x: np.ndarray, n: int) -> np.ndarray:
    """Arredonda capacidades para inteiros >= 1 somando exatamente n."""
    x = np.maximum(x * n / x.sum(), 1.0)
    c = np.floor(x).astype(int)
    for i in np.argsort(-(x - c))[: max(n - c.sum(), 0)]:
        c[i] += 1
    while c.sum() > n:  # sobrou por causa do piso de 1
        c[int(np.argmax(c))] -= 1
    return c


def _order_open_path(cost: np.ndarray, start: int, members: list[int], end: int, seconds: float) -> list[int]:
    """Ordena `members` num caminho start -> ... -> end (TSP aberto) com OR-Tools."""
    if len(members) <= 1:
        return list(members)
    nodes = [start, *members, end]
    sub = cost[np.ix_(nodes, nodes)]
    manager = pywrapcp.RoutingIndexManager(len(nodes), 1, [0], [len(nodes) - 1])
    routing = pywrapcp.RoutingModel(manager)
    cb = routing.RegisterTransitMatrix(sub.tolist())
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    p = pywrapcp.DefaultRoutingSearchParameters()
    p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.time_limit.FromMilliseconds(int(seconds * 1000))
    sol = routing.SolveWithParameters(p)
    if sol is None:
        return list(members)
    out, idx = [], routing.Start(0)
    while not routing.IsEnd(idx):
        idx = sol.Value(routing.NextVar(idx))
        node = manager.IndexToNode(idx)
        if 0 < node < len(nodes) - 1:
            out.append(members[node - 1])
    return out


def _sectors(idx, drivers, stop_latlon, depot_latlon, travel, dist, service, dels, weights, balance,
             zone_idx=None, zone_centers=None, zw=0.0, carried=None, widths=None) -> dict[int, np.ndarray]:
    """Etapas 1 e 2: reparte as paradas `idx` entre os entregadores `drivers`. `weights` = (km, entregas,
    tempo) do ajuste de largura das fatias. `carried`: paradas que cada um já leva (entram na medida e não no
    retorno); `widths`: largura inicial relativa de cada um."""
    n, k = len(stop_latlon), len(drivers)
    depot = len(travel) - 1
    avg = len(idx) / k

    # 1) fatias a partir da partida (com um empurrão pequeno das zonas)
    origin = stop_latlon[idx].mean(0)
    xy = _project(stop_latlon[idx], origin)
    if zone_idx is not None and zone_centers is not None and zw > 0:
        xy = (1 - zw) * xy + zw * _project(zone_centers, origin)[zone_idx[idx]]
    rel = xy - _project(depot_latlon[None, :], origin)[0]
    r, th = np.hypot(rel[:, 0], rel[:, 1]), np.arctan2(rel[:, 1], rel[:, 0])
    ring = np.column_stack([np.median(r) * np.cos(th), np.median(r) * np.sin(th)])
    xy = ring + POLAR_BETA * rel
    labels, centers = _balanced(xy, k)
    groups = [idx[labels == j] for j in range(k)]
    match = np.zeros((k, k))
    for v, d in enumerate(drivers):
        for j, g in enumerate(groups):
            match[v, j] = travel[n + d, g].mean() if len(g) else 0
    rows, clusters = linear_sum_assignment(match)
    order = {int(v): int(c) for v, c in zip(rows, clusters)}
    centers = np.array([centers[order[v]] for v in range(k)])
    assigned = {v: groups[order[v]] for v in range(k)}
    caps = np.full(k, float(math.ceil(avg)))
    if widths is not None:
        caps = np.asarray(widths, dtype=float) * len(idx) / np.sum(widths)
        labels, centers = _balanced(xy, k, _fix_sum(caps, len(idx)), centers)
        assigned = {v: idx[labels == v] for v in range(k)}
    held = [np.empty(0, dtype=int) if carried is None else carried[v] for v in range(k)]
    floor, ceil = (0.1 * avg, 1.9 * avg) if carried is None else (0.1, len(idx))

    # 2) largura das fatias por uma medida combinada de km, entregas e tempo
    wk, wd, wt = weights
    if k > 1 and balance > 0:
        norm = lambda a: a / max(a.mean(), 1e-9)
        for _ in range(ADAPT_ITERS):
            total = [np.concatenate([held[v], assigned[v]]) for v in range(k)]
            km_v = np.array([_nn_cost(dist, n + d, total[v], depot) for v, d in enumerate(drivers)], dtype=float)
            tm_v = np.array([_nn_cost(travel, n + d, total[v], depot) + service[total[v]].sum()
                             for v, d in enumerate(drivers)], dtype=float)
            dl_v = np.array([dels[total[v]].sum() for v in range(k)], dtype=float)
            score = (wk * norm(km_v) + wd * norm(dl_v) + wt * norm(tm_v)) / (wk + wd + wt)
            ratio = score.mean() / np.maximum(score, 1e-9)
            caps = np.clip(caps * ratio ** (ADAPT_POWER * balance), floor, ceil)
            labels, centers = _balanced(xy, k, _fix_sum(caps, len(idx)), centers, iters=4)
            assigned = {v: idx[labels == v] for v in range(k)}
    return {d: assigned[v] for v, d in enumerate(drivers)}


def _rebalance(routes, k, n, depot, dist, travel, service, dels, weights, zone_idx=None, zone_pen=0.0,
               max_iters=1500, km_growth_pen=0.0, km_band=None, allowed=None, drivers=None, km_skip=None):
    """Move paradas da rota mais sobrecarregada para as folgadas, medindo o efeito REAL (custo de remover e de
    inserir na melhor posição) em km, entregas e tempo de cada rota. Minimiza a soma dos desvios quadrados
    relativos de cada medida, ponderados por `weights` = (km, entregas, tempo) + uma penalidade pequena por
    parada fora da zona "de origem" do entregador. `allowed` (paradas, entregadores): quem pode receber cada
    parada. `drivers`: de quem é cada rota (padrão: 0..k-1), para igualar só parte dos entregadores.
    `km_skip` (só com faixa): rotas que não entram na faixa de km, nem na média nem com o próprio desvio."""
    wk, wd, wt = weights
    paths = [[n + d, *routes[v], depot] for v, d in enumerate(range(k) if drivers is None else drivers)]
    km = np.array([dist[p[:-1], p[1:]].sum() / 1000 for p in paths])
    km0 = max(km.sum(), 1e-9)   # km total antes de redistribuir: referência da penalidade de crescimento
    tr = np.array([travel[p[:-1], p[1:]].sum() for p in paths], dtype=float)
    tm = tr + np.array([service[routes[v]].sum() for v in range(k)])
    dl = np.array([dels[routes[v]].sum() for v in range(k)], dtype=float)
    if zone_idx is not None and zone_pen > 0:
        home = [np.bincount(zone_idx[routes[v]]).argmax() if routes[v] else -1 for v in range(k)]
        zm = np.array([(zone_idx[routes[v]] != home[v]).sum() for v in range(k)], dtype=float)
    else:
        home, zm = None, np.zeros(k)

    km_in = np.ones(k) if km_skip is None else 1.0 - km_skip      # 0 = fora da faixa de km

    def km_mean():
        return max(km.mean() if km_skip is None else (km * km_in).sum() / max(km_in.sum(), 1.0), 1e-9)

    def fm(S1, S2):                       # soma de (m_v/média - 1)^2 a partir de S1 = soma e S2 = soma dos quadrados
        return k * k * S2 / np.maximum(S1 * S1, 1e-9) - k

    def pen_band(x, mu):                  # desvio relativo ALÉM da faixa permitida, ao quadrado
        return np.maximum(0.0, np.abs(x / mu - 1) - km_band) ** 2

    def km_term():
        if km_band is None:
            return fm(km.sum(), (km ** 2).sum())
        return (km_in * pen_band(km, km_mean())).sum()

    def total():
        return (wk * km_term() + wd * fm(dl.sum(), (dl ** 2).sum())
                + wt * fm(tm.sum(), (tm ** 2).sum()) + zone_pen * zm.sum() / max(n, 1) * k
                + km_growth_pen * (km.sum() / km0 - 1))

    def load(v):
        kdev = km[v] / km_mean() - 1
        if km_band is not None:        # dentro da faixa o km não conta como sobrecarga
            kdev = np.sign(kdev) * max(0.0, abs(kdev) - km_band) * km_in[v]
        return wk * kdev + wd * (dl[v] / dl.mean() - 1) + wt * (tm[v] / tm.mean() - 1)

    moves = 0
    for _ in range(max_iters):
        f0 = total()
        S = {"km": (km.sum(), (km ** 2).sum()), "dl": (dl.sum(), (dl ** 2).sum()), "tm": (tm.sum(), (tm ** 2).sum())}
        origins = sorted(range(k), key=load, reverse=True)
        size = max(3, k // 3)
        if allowed is None:
            blocks = [origins[:size]]
        else:   # só é origem quem tem parada que outra pessoa pode levar; um bloco sem melhora passa ao seguinte
            origins = [a for a in origins
                       if len(paths[a]) > 3 and (allowed[paths[a][1:-1]].sum(1) > 1).any()]
            blocks = [origins[i:i + size] for i in range(0, len(origins), size)]
        best = None
        for block in blocks:
            if best is not None and best[0] < f0 - 1e-6:
                break
            for a in block:
                seq = paths[a][1:-1]
                if len(seq) <= 1:
                    continue
                st = np.array(seq)
                pa, qa = np.array(paths[a][:-2]), np.array(paths[a][2:])
                rem_km = (dist[pa, st] + dist[st, qa] - dist[pa, qa]) / 1000
                rem_tr = travel[pa, st] + travel[st, qa] - travel[pa, qa]
                for b in range(k):
                    if b == a:
                        continue
                    pb, qb = np.array(paths[b][:-1]), np.array(paths[b][1:])
                    ins_tr = travel[pb][:, st] + travel[st][:, qb].T - travel[pb, qb][:, None]      # (posições, paradas)
                    pos = ins_tr.argmin(0)
                    cols = np.arange(len(st))
                    ins_tr_best = ins_tr[pos, cols]
                    ins_km = (dist[pb[pos], st] + dist[st, qb[pos]] - dist[pb[pos], qb[pos]]) / 1000
                    ka, kb = km[a] - rem_km, km[b] + ins_km
                    ta, tb = tm[a] - rem_tr - service[st], tm[b] + ins_tr_best + service[st]
                    da, db = dl[a] - dels[st], dl[b] + dels[st]
                    dk = ka + kb - km[a] - km[b]
                    if km_band is None:
                        km_f = fm(S["km"][0] + dk, S["km"][1] - km[a] ** 2 - km[b] ** 2 + ka ** 2 + kb ** 2)
                    else:
                        mu = km_mean()
                        km_f = ((km_in * pen_band(km, mu)).sum()
                                - km_in[a] * pen_band(km[a], mu) - km_in[b] * pen_band(km[b], mu)
                                + km_in[a] * pen_band(ka, mu) + km_in[b] * pen_band(kb, mu))
                    f = (wk * km_f
                         + wd * fm(S["dl"][0], S["dl"][1] - dl[a] ** 2 - dl[b] ** 2 + da ** 2 + db ** 2)
                         + wt * fm(S["tm"][0] + (ta + tb - tm[a] - tm[b]), S["tm"][1] - tm[a] ** 2 - tm[b] ** 2 + ta ** 2 + tb ** 2))
                    f = f + km_growth_pen * ((S["km"][0] + dk) / km0 - 1)
                    if home is not None:
                        mis_a = (zone_idx[st] != home[a]).astype(float)
                        mis_b = (zone_idx[st] != home[b]).astype(float)
                        f = f + zone_pen * (zm.sum() - mis_a + mis_b) / max(n, 1) * k
                    else:
                        f = f + zone_pen * 0
                    if allowed is not None:       # quem não pode levar a parada vale infinito
                        f = np.where(allowed[st, b], f, np.inf)
                    i = int(np.argmin(f))
                    if best is None or f[i] < best[0]:
                        best = (float(f[i]), a, b, int(st[i]), int(pos[i]), float(ka[i]), float(kb[i]), float(ta[i]), float(tb[i]),
                                float(da[i]), float(db[i]))
        if best is None or not best[0] < f0 - 1e-6:
            break
        _, a, b, stop, pos, ka, kb, ta, tb, da, db = best
        paths[a].remove(stop)
        paths[b].insert(pos + 1, stop)
        km[a], km[b], tm[a], tm[b], dl[a], dl[b] = ka, kb, ta, tb, da, db
        if home is not None:
            zm[a] -= float(zone_idx[stop] != home[a]); zm[b] += float(zone_idx[stop] != home[b])
        moves += 1
    return [p[1:-1] for p in paths], moves


def _zone_teams(allowed: np.ndarray) -> list[np.ndarray]:
    """Grupos de entregadores ligados pelas zonas (paradas que nem todos podem levar)."""
    who = allowed[~allowed.all(1)]
    _, comp = connected_components(who.T.astype(int) @ who.astype(int), directed=False)
    return [np.flatnonzero(comp == c) for c in np.unique(comp[who.any(0)])]


def _heavy_teams(teams: list[np.ndarray], load: np.ndarray, level, among=None) -> list[np.ndarray]:
    """Grupos de zona cuja carga, só com a zona (`load`), passa do nível dos demais (`level(quem)`). Tira o mais
    pesado dos de `among` (padrão: todos), recalcula o nível sem ele e repete, para um não esconder o outro."""
    left, others, heavy = list(teams), np.arange(len(load)) if among is None else among, []
    while left:
        i = max(range(len(left)), key=lambda j: load[left[j]].mean())
        rest_of = np.setdiff1d(others, left[i])
        if not rest_of.size or load[left[i]].mean() <= level(rest_of):
            break
        others = rest_of
        heavy.append(left.pop(i))
    return heavy


def _far_teams(teams: list[np.ndarray], others: np.ndarray, zone_km: np.ndarray, km: np.ndarray,
               band: float) -> np.ndarray:
    """Marca quem é de zona que, só com as suas paradas (`zone_km`), já passa da faixa em torno do km médio que
    os demais teriam com o restante repartido (`km`)."""
    far = np.zeros(len(km), dtype=bool)
    inside = [team for team in teams if np.isin(team, others).all()]
    for team in _heavy_teams(inside, zone_km, lambda who: (1 + band) * km[who].mean(), others):
        far[team] = True
    return far


def solve(
    stop_latlon: np.ndarray,
    starts_latlon: np.ndarray,
    depot_latlon: np.ndarray,
    matrix_fn,
    service_seconds: int = 120,
    balance: float = 0.7,
    time_limit: int = 30,
    zone_idx: np.ndarray | None = None,
    zone_centers: np.ndarray | None = None,
    zone_weight: float = 0.0,
    balance_by: str = "km",
    stop_service: np.ndarray | None = None,
    stop_deliveries: np.ndarray | None = None,
    km_tolerance: float | None = None,
    open_end: bool = False,
    allowed: np.ndarray | None = None,
) -> SolveResult:
    """balance_by: critério que pesa mais ao igualar a carga — "km" (distância rodada), "time" (tempo de rota)
    ou "stops" (quantidade de paradas); os outros dois continuam entrando com peso menor. `balance` (0..1) é
    até onde ir: 0 = só agrupar por proximidade; 1 = redistribuir até igualar. `zone_weight` é limitado a
    MAX_ZONE_WEIGHT. open_end: a rota não volta (o trecho até o ponto final não custa nada). stop_service:
    tempo parado em cada ponto (s). stop_deliveries: entregas em cada ponto. allowed: booleana (paradas,
    entregadores), quem pode levar cada parada (ao menos um por linha); sem ela, todos podem."""
    if balance_by not in BALANCE_MODES:
        raise ValueError(f"balance_by deve ser um de {BALANCE_MODES}")
    t0 = time.monotonic()
    n, k = len(stop_latlon), len(starts_latlon)
    if allowed is not None:
        allowed = np.asarray(allowed, dtype=bool)
        if allowed.shape != (n, k) or not allowed.any(1).all():
            raise ValueError("allowed deve ser (paradas, entregadores), com ao menos um entregador por parada")
    if n == 0:
        return SolveResult([[] for _ in range(k)], [[0] for _ in range(k)], 0, "sem paradas",
                           [[0] for _ in range(k)])

    coords = np.vstack([stop_latlon, starts_latlon, depot_latlon[None, :]])
    got = matrix_fn(coords)
    travel, dist = got if isinstance(got, tuple) else (got, None)
    if dist is None:
        dist = estimated_dist_m(coords)
    depot = n + k
    service = np.zeros(len(coords), dtype=np.int64)
    service[:n] = service_seconds if stop_service is None else np.asarray(stop_service, dtype=np.int64)
    if open_end:                              # rota sem volta: acaba na última parada
        travel, dist = travel.copy(), dist.copy()
        travel[:, depot] = 0
        dist[:, depot] = 0
    cost = travel + service[:, None]          # sair do nó i = viagem + parada em i
    np.fill_diagonal(cost, 0)

    balance = min(max(balance, 0.0), 1.0)
    zw = min(max(zone_weight, 0.0), MAX_ZONE_WEIGHT)
    weights = adapt = MODE_WEIGHTS[balance_by]
    tie_pen = 0.0
    if km_tolerance is not None:       # km em faixa: o tempo é o alvo, o km só não pode passar da faixa
        stops = balance_by == "stops"
        weights = BAND_STOPS_WEIGHTS if stops else BAND_WEIGHTS
        adapt = BAND_STOPS_ADAPT_WEIGHTS if stops else BAND_ADAPT_WEIGHTS
        tie_pen = KM_TIE_PEN
    dels = np.ones(n) if (balance_by == "stops" or stop_deliveries is None) else np.asarray(stop_deliveries, dtype=float)

    # 1 e 2) fatias
    def sectors(idx, drivers, how=balance, **kw):
        return _sectors(idx, [int(d) for d in drivers], stop_latlon, depot_latlon, travel, dist, service, dels,
                        adapt, how, zone_idx, zone_centers, zw, **kw)

    teams = [np.arange(k)]                  # quem é igualado entre si
    far = np.zeros(k, dtype=bool)           # quem fica fora da faixa de km
    if allowed is None:
        assigned = sectors(np.arange(n), list(range(k)))
    else:   # um grupo por conjunto igual de permitidos, cada um repartido entre os seus
        sets, group = np.unique(allowed, axis=0, return_inverse=True)
        group = group.ravel()
        parts = [[np.empty(0, dtype=int)] for _ in range(k)]
        rest = np.empty(0, dtype=int)       # o grupo que todos podem levar
        for g, who in enumerate(sets):
            idx = np.flatnonzero(group == g)
            if who.all():
                rest = idx
            else:
                for d, got_d in sectors(idx, np.flatnonzero(who)).items():
                    parts[d].append(got_d)
        assigned = {v: np.concatenate(parts[v]) for v in range(k)}

        def hours(v, extra=()):             # tempo de rota estimado: as zonas de v mais `extra`
            stops = np.concatenate([assigned[v], np.asarray(extra, dtype=int)])
            return _nn_cost(travel, n + v, stops, depot) + service[stops].sum()

        zone_time = np.array([hours(v) if assigned[v].size else 0.0 for v in range(k)])

        def shared(who):                    # o restante todo repartido entre `who`, sem ajuste de largura
            return sectors(rest, who, how=0.0) if rest.size else {}

        def level(who, got=None):           # tempo médio de `who` com essa repartição
            got = shared(who) if got is None else got
            return np.mean([hours(v, got.get(v, ())) for v in who])

        if balance > 0:
            zones = _zone_teams(allowed)
            heavy = _heavy_teams(zones, zone_time, level)
            others = np.setdiff1d(np.arange(k), np.concatenate([np.empty(0, dtype=int), *heavy]))
            teams = [others, *heavy]
            got = shared(others)
            if km_tolerance is not None:
                def length(v, extra=()):    # km estimado, como `hours`
                    return _nn_cost(dist, n + v, np.concatenate([assigned[v], np.asarray(extra, dtype=int)]), depot)

                zone_km = np.array([length(v) if assigned[v].size else 0.0 for v in range(k)])
                km = np.array([length(v, got.get(v, ())) for v in range(k)])
                far = _far_teams(zones, others, zone_km, km, km_tolerance)
            if rest.size:                   # o restante começa repartido pela folga de cada um
                top = level(others, got)
                gap = top - zone_time[others]
                start = others[gap > MIN_SLACK * top]
                start, gap = (start, gap[gap > MIN_SLACK * top]) if start.size else (others, None)
                carried = [assigned[v] for v in start]
                extra = dict(carried=carried, widths=gap) if any(c.size for c in carried) else {}
                for d, got_d in sectors(rest, start, **extra).items():
                    assigned[d] = np.concatenate([assigned[d], got_d])
        elif rest.size:                     # sem redistribuição: só quem não está em nenhum conjunto restrito
            free = np.flatnonzero(~sets[~sets.all(1)].any(0))
            if free.size:
                for d, got_d in sectors(rest, free).items():
                    assigned[d] = np.concatenate([assigned[d], got_d])
            else:   # sem ninguém livre: cada parada vai para quem já passa mais perto (partida ou parada)
                near = np.array([travel[np.ix_([n + v, *assigned[v]], rest)].min(0) for v in range(k)])
                to = near.argmin(0)
                assigned = {v: np.concatenate([assigned[v], rest[to == v]]) for v in range(k)}

    # 3) ordem de cada fatia
    per_cluster = max(0.4, 0.2 * time_limit / k)
    routes = [_order_open_path(cost, n + v, [int(x) for x in assigned[v]], depot, per_cluster) for v in range(k)]

    # 4) redistribuição por carga real + 5) reordena
    status = "ok"
    if k > 1 and balance > 0:
        pen = ZONE_PEN_AT_MAX * zw / MAX_ZONE_WEIGHT
        moves = 0
        for mult in REFINE_STEPS:
            w = weights if km_tolerance is not None else (weights[0] * mult, weights[1], weights[2]) if balance_by == "km" else                 (weights[0], weights[1], weights[2] * mult) if balance_by == "time" else (weights[0], weights[1] * mult, weights[2])
            for team in teams:
                if len(team) < 2 or not any(routes[v] for v in team):
                    continue
                got_team, m = _rebalance(
                    [routes[v] for v in team], len(team), n, depot, dist, travel, service, dels, w, zone_idx, pen,
                    max_iters=max(600, 2 * n), km_growth_pen=KM_GROWTH_PEN * (1 - balance) + tie_pen,
                    km_band=km_tolerance, allowed=None if allowed is None else allowed[:, team], drivers=team,
                    km_skip=far[team] if far[team].any() else None)
                for v, route in zip(team, got_team):
                    routes[v] = route
                moves += m
            # reordena a cada passada: o km "de verdade" depois do TSP é o que a próxima passada deve igualar
            routes = [_order_open_path(cost, n + v, [int(x) for x in routes[v]], depot, per_cluster) for v in range(k)]
        status = f"ok ({moves} paradas redistribuídas)"

    legs, meters, total = [], [], 0
    for v in range(k):
        path = [n + v, *routes[v], depot]
        leg = [int(travel[a, b]) for a, b in zip(path, path[1:])]
        legs.append(leg)
        meters.append([int(dist[a, b]) for a, b in zip(path, path[1:])])
        total += sum(leg) + (int(service[routes[v]].sum()) if routes[v] else 0)
    return SolveResult(routes, legs, total, status, meters)
