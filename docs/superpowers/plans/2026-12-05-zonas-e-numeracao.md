# Zonas, lados par/ímpar e numeração: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (execução na própria sessão).

**Goal:** as quatro funções do desenho, em três PRs.
**Architecture:** regras no servidor em módulos próprios (`zonegroups`, `parity`, `stamp`); `_run_solve` só os costura; telas em `zones.js`/`app.js`.
**Tech Stack:** FastAPI, OR-Tools, pypdf, JS puro, pytest (`.venv/Scripts/python -m pytest -q`).
**Spec:** `docs/superpowers/specs/2026-12-05-zonas-e-numeracao-design.md`

## Global Constraints
- Sem dependência nova. Nenhum dado real do PDF de teste entra no repositório.
- "Exigir entregador em todas as zonas" e "Separar lados par e ímpar nas divisas" desmarcados por padrão; "Numerar os envelopes" ligado.
- Margem de paridade: padrão 60 m, 0 a 200. Até 40 zonas por cálculo.
- Moto: casa, senão ponto da zona, senão Mostardeiro; chega no ponto de chegada. A pé: acaba na última entrega.

## Review Focus
- Zero entregadores e zero zonas: uma rota "Fora das zonas", sem erro de otimizador.
- Zona sem entregador e sem entregas: aviso, sem rota vazia.
- Zona salva antiga (sem campos novos) continua abrindo.
- Endereço sem número ou "Acesso 2": não entra na paridade.
- Bloco DESTINATÁRIO ausente ou apertado: não carimba e informa a página.

## PR 1: zonas sem entregador, partida e chegada

### Task 1: rota a pé acaba na última entrega
**Files:** `app/solver.py`, `app/links.py`, `app/main.py`, `tests/test_zone_groups.py`, `tests/test_pedestrian.py`
**Interfaces:** `solve(..., open_end: bool = False)` (custo e distância até o ponto final = 0); `build_links(stops, depot: Point | None, ...)` (`None`: termina na última parada).
- [ ] Teste: rota `pe` tem `end` == coordenadas da última parada, `last_leg_min == 0`, último destino do link = última parada.
- [ ] Ver falhar; implementar (Centro, zonas a pé; `make_driver` usa a última parada como `end` quando `mode == "pe"`); ver passar; commit.

### Task 2: zonas sem entregador
**Files:** `app/main.py`, `app/zonestore.py`, `tests/test_zone_groups.py`
**Interfaces:** `SolveIn.require_drivers: bool = False`, `drivers` min 0, `zones` max 40; rota virtual com `index >= len(drivers)`, `unassigned: True`, `label`/`group` = nome da zona ou `"Fora das zonas"`; `zones_out[i]["unassigned"]`; caminhante é sempre o último índice.
- [ ] Testes: zona sem entregador gera rota; `require_drivers=True` devolve 400 / erro como hoje; sem livres gera "Fora das zonas"; zero entregadores e zero zonas funciona; zona vazia só avisa; mover parada para rota virtual de moto funciona.
- [ ] Implementar; passar; commit.

### Task 3: ponto de partida por zona
**Files:** `app/main.py`, `app/zonestore.py`, `tests/test_zone_groups.py`
**Interfaces:** `ZoneIn.start` vale para moto e pé; `SavedZone.start_lat/start_lon: float | None`; `SavedZones.centro: SavedStart(start, start_lat, start_lon)`, `SavedZones.require: bool`.
- [ ] Testes: moto sem casa parte do ponto da zona; com casa, da casa; chega no ponto de chegada; zona virtual parte do ponto da zona; arquivo antigo carrega.
- [ ] Implementar; passar; commit.

### Task 4: telas
**Files:** `app/static/zones.js`, `app.js`, `index.html`, `style.css`, `README.md`
- [ ] Checkbox `#z-require`; seletor de partida por zona e no Centro (endereços do dia dentro do polígono, "Outro…", ponto salvo); cálculo liberado sem entregadores quando há zonas e não é exigido; textos "volta ao ponto" das rotas a pé; rotas "sem entregador" no resumo.
- [ ] Conferir no navegador (1280 e 360), sem erros no console; suíte completa; commit; PR.

## PR 2: lados par e ímpar (branch sobre o PR 1)

### Task 5: localizador prefere o mesmo lado
**Files:** `app/localgeo.py`, `app/geocode.py`, `app/models.py`, teste `tests/test_parity.py`
**Interfaces:** `Geo.side: str = ""` e `Stop.side: str = ""` com `"numero" | "lado" | "estimada"`.
- [ ] Testes de `_locate`: número exato → `numero`; vizinhos pares 100 e 120 com ímpar 111 no meio, buscar 110 → interpola só entre pares (`lado`); só ímpares → `estimada`.
- [ ] Implementar; passar; commit.

### Task 6: regras de paridade
**Files:** criar `app/parity.py`; modificar `zonegroups.ZoneSpec` (`parity_m: float = 0.0`), `main.py`, `zonestore.py`
**Interfaces:** `parity.side_of(query) -> tuple[str, str, str] | None` (chave, nome da rua, "par"|"impar"); `parity.review(stop_xy, infos, specs, labels, rules) -> tuple[np.ndarray, list[dict]]` com linhas `{street, key, parity, pair, to, auto, estimated, deliveries}` (`pair`/`to` = nomes; `""` = fora das zonas); `SolveIn.parity: bool`, `SolveIn.side_rules: list[SideRuleIn{key, parity, pair, to}]`; `ZoneIn.parity_m` 0–200; `POST /api/jobs/{id}/divisa` (corpo `SolveIn`) → `{rows}`; `SavedZone.parity_m = 60`, `SavedZones.parity: bool`, `SavedZones.rules`.
Destino: média da distância com sinal (menos `edge_m`) das posições confiáveis do grupo, senão de todas; contra "fora", `< 0` fica na zona; empate: zona de cima. Zona a pé do Centro intocada.
- [ ] Testes: lados opostos vão para zonas diferentes; estimada é marcada; regra salva vence e regra de zona inexistente é ignorada; parada fora da margem não muda; sem número não entra; Centro não muda; desligado = resultado igual.
- [ ] Implementar; passar; commit.

### Task 7: conferência na tela
**Files:** `zones.js`, `index.html`, `style.css`, `README.md`
- [ ] `#z-parity`, margem por zona, lista "Ruas na divisa" com seletor (inclui "Automático") e aviso "posição estimada"; atualiza quando zonas mudam.
- [ ] Navegador; suíte; commit; PR.

## PR 3: numeração (branch sobre o PR 2)

### Task 8: carimbo
**Files:** criar `app/stamp.py`, `tests/test_stamp.py`
**Interfaces:** `stamp.find_slot(page) -> Slot | None`; `stamp.apply(page, slot, name: str, seq: str) -> bool` (page já pertence a um `PdfWriter`).
Âncora: texto girado 180° começando com "DESTINAT"; linhas do bloco: mesmo x, até 60 pt acima em y. Texto 12→7 pt, nome abreviado, sem sobrepor outro texto.
- [ ] Testes com PDF fictício gerado no teste (mesmo leiaute): carimba à direita do rótulo, girado, dentro da largura do bloco; textos originais preservados; sem bloco → `None`; obstáculo no espaço → `None`; nome enorme é abreviado.
- [ ] Implementar; passar; commit.

### Task 9: numeração nas rotas e no PDF
**Files:** `main.py`, `app.js`, `index.html`, `README.md`, `tests/test_stamp.py`
**Interfaces:** cada entrega em `drivers[].stops[].deliveries[]` ganha `seq: "3/24"`; rota ganha `stamp: str`; `GET .../paginas.pdf?numerar=1` (padrão 1); `result["stamp_failed"]: list[int]` (páginas).
- [ ] Testes: sequência na ordem da rota; Centro = "CENTRO"; mover renumera; `numerar=0` não altera; CSV tem coluna `numero`; páginas sem bloco aparecem em `stamp_failed`.
- [ ] Implementar; mostrar N/total na tela, rota impressa e CSV; checkbox `#numerar`.
- [ ] Conferir as 207 intimações do PDF de teste por contagem (script no scratchpad); suíte; commit; PR.
