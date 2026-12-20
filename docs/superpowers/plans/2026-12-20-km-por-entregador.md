# Entregadores cadastrados, saída de casa e relatório de km — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cadastrar entregadores com endereço de casa, escolher por dia quem sai de casa e quem sai do ponto padrão, e registrar o km planejado de cada dia num relatório por entregador.

**Architecture:** Dois arquivos novos em `data/` ao lado do executável (`entregadores.json`, `km.json`), com módulos no molde de `app/zonestore.py` (pydantic, trava, gravação por troca de arquivo). O cálculo de rotas não muda: "sai de casa" vira uma saída preenchida em `DriverIn.start` e "sai do ponto" uma saída vazia, montadas no navegador. O registro do dia lê `job.result` no servidor.

**Tech Stack:** Python 3 / FastAPI / pydantic, JS puro (sem build), pytest com `TestClient`.

**Spec:** `docs/superpowers/specs/2026-12-20-km-por-entregador-design.md`

## Global Constraints

- Arquivos em `base_dir() / "data"`: `data/entregadores.json` e `data/km.json`. `data/` já está no `.gitignore`.
- Interface e mensagens em português; sem nome, endereço ou telefone reais em testes, exemplos ou documentação.
- Só km **planejado** pelo app. Sem km real, sem telefone no cadastro, sem registro automático a cada cálculo.
- "Apagar dados da sessão" não apaga cadastro nem histórico; cada um tem seu "Esquecer".
- Nenhum arquivo do repositório contém endereço ou nome reais.
- O backend de cálculo (`SolveIn`, `DriverIn`) não muda de contrato; só ganha um campo de saída no resultado (`own_start`).
- Não fazer commit nem push sem o operador pedir. Os passos "Commit" marcam onde um commit cabe.
- Comandos de teste: `.venv/Scripts/python -m pytest -q <arquivo>`; a suíte inteira leva ~4 min (rodar em segundo plano).

## Review Focus

1. **Arquivo ausente, corrompido ou editado à mão** (`entregadores.json`, `km.json`): o app abre normal, com listas vazias. Testes na Task 1 e na Task 3.
2. **Nomes que só diferem por acento, caixa ou espaços** ("Zé" e "ze"): são a mesma pessoa. Cadastro recusa o repetido (Task 1, Task 2) e o relatório soma junto (Task 3).
3. **Registrar o dia sem cálculo pronto, com rotas sem entregador ou entregador ocioso**: 409 sem resultado; rotas sem entregador e ociosas não viram linha, e as sem entregador são contadas no aviso (Task 4).
4. **Endereço de casa não localizado ou fora da região**: fica cadastrado sem posição e a chave "Sai de casa" fica desativada para essa pessoa (Task 2, Task 5).
5. **Km estimado em linha reta misturado com km pelas ruas**: cada registro guarda como foi calculado e o relatório marca os dias estimados (Task 3, Task 4).

---

### Task 1: Cadastro de entregadores (`app/driverstore.py`)

**Files:**
- Create: `app/driverstore.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_entregadores.py`

**Interfaces:**
- Produces:
  - `driverstore.PATH: Path` (= `base_dir() / "data" / "entregadores.json"`), `MAX_DRIVERS = 100`
  - `driverstore.key(name: str) -> str`: `strip_accents` (de `app/sanitize.py`), minúsculas, espaços internos colapsados e aparados
  - `class SavedDriver(BaseModel)`: `name: str` (1–60, espaços colapsados), `home: str = ""` (≤200), `home_lat: float | None`, `home_lon: float | None`; recusa só um dos dois (lat/lon)
  - `class SavedDrivers(BaseModel)`: `drivers: list[SavedDriver]` (≤ `MAX_DRIVERS`); recusa dois nomes com a mesma `key`
  - `driverstore.load() -> SavedDrivers` (arquivo ausente ou inválido → vazio), `driverstore.save(data: SavedDrivers) -> None`, `driverstore.find(data: SavedDrivers, name: str) -> SavedDriver | None`

- [ ] **Step 1: Isolar o arquivo nos testes.** Em `tests/conftest.py`, uma fixture `autouse` `_isolated_drivers(tmp_path, monkeypatch)` no mesmo estilo das outras, apontando `driverstore.PATH` para `tmp_path / "entregadores.json"`.

- [ ] **Step 2: Escrever os testes que falham** em `tests/test_entregadores.py`:

```python
import pytest
from app import driverstore as ds


def test_arquivo_ausente_ou_corrompido_volta_vazio():
    assert ds.load().drivers == []
    ds.PATH.write_text("{ isto não é json", encoding="utf-8")
    assert ds.load().drivers == []


def test_salvar_e_carregar_colapsa_espacos_do_nome():
    ds.save(ds.SavedDrivers(drivers=[ds.SavedDriver(name="Ana   Souza", home="Rua Exemplo, 10", home_lat=-30.03, home_lon=-51.22)]))
    got = ds.load().drivers[0]
    assert got.name == "Ana Souza" and got.home_lat == -30.03 and got.home == "Rua Exemplo, 10"


def test_find_ignora_acento_caixa_e_espacos():
    data = ds.SavedDrivers(drivers=[ds.SavedDriver(name="Zé Ramos")])
    assert ds.find(data, "  ze   RAMOS ").name == "Zé Ramos"
    assert ds.find(data, "Outro") is None


def test_nome_repetido_por_acento_ou_caixa_e_recusado():
    with pytest.raises(ValueError):
        ds.SavedDrivers(drivers=[ds.SavedDriver(name="Zé"), ds.SavedDriver(name="ze")])


def test_posicao_so_com_latitude_e_longitude_juntas():
    with pytest.raises(ValueError):
        ds.SavedDriver(name="Ana", home_lat=-30.0)
```

- [ ] **Step 3: Rodar e ver falhar.** `.venv/Scripts/python -m pytest -q tests/test_entregadores.py` → falha por `ModuleNotFoundError: app.driverstore`.

- [ ] **Step 4: Implementar `app/driverstore.py`** com as interfaces acima, no molde de `app/zonestore.py` (`load` com `try/except (FileNotFoundError, ValueError)`; `save` com `_LOCK`, `mkdir(exist_ok=True)`, arquivo `.tmp` e `os.replace`). Validações com `field_validator` (nome) e `model_validator(mode="after")` (par lat/lon; nomes repetidos, mensagem "Entregador repetido: <nome>").

- [ ] **Step 5: Rodar e ver passar.** Mesmo comando → 5 passed.

- [ ] **Step 6: Commit.** `git add app/driverstore.py tests/conftest.py tests/test_entregadores.py`

---

### Task 2: Endpoints do cadastro e localização do endereço

**Files:**
- Modify: `app/main.py` (junto de `/api/zonas`, ~linha 190)
- Test: `tests/test_entregadores.py` (acrescentar)

**Interfaces:**
- Consumes: `driverstore.load/save/SavedDrivers`; `_start_query(address: str) -> str`, `make_geocoder()`, `in_metro(lat, lon)` já existentes em `app/main.py`.
- Produces:
  - `GET /api/entregadores` → `SavedDrivers` como JSON
  - `PUT /api/entregadores` (corpo `SavedDrivers`) → `{"saved": <n>}`; nome repetido → 422
  - `POST /api/entregadores/localizar` (corpo `{"address": str}` com 3 a 200 caracteres) → `{"found": bool, "lat": float | None, "lon": float | None, "precision": "exato" | "aproximado" | None}`; não achado ou fora da região metropolitana (`in_metro` falso) → `found: false` e o resto `null`

- [ ] **Step 1: Escrever os testes que falham** (acrescentar a `tests/test_entregadores.py`; `from test_multi_files import client`, `from app import main`, `from types import SimpleNamespace`):

```python
class _Geo:   # geocodificador de mentira: devolve sempre `hit`
    def __init__(self, hit): self.hit = hit
    def geocode(self, query, wide=False): return self.hit


def test_put_e_get_entregadores():
    body = {"drivers": [{"name": "Ana", "home": "Rua A, 1", "home_lat": -30.03, "home_lon": -51.22}]}
    assert client.put("/api/entregadores", json=body).json() == {"saved": 1}
    assert client.get("/api/entregadores").json()["drivers"][0]["name"] == "Ana"


def test_put_recusa_nome_repetido():
    assert client.put("/api/entregadores", json={"drivers": [{"name": "Zé"}, {"name": "ze"}]}).status_code == 422


def test_cadastro_sem_posicao_e_aceito():
    assert client.put("/api/entregadores", json={"drivers": [{"name": "Ana", "home": "Rua Sem Número"}]}).status_code == 200
    assert client.get("/api/entregadores").json()["drivers"][0]["home_lat"] is None


def test_localizar_endereco_achado(monkeypatch):
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(SimpleNamespace(lat=-30.03, lon=-51.22, precision="aproximado")))
    r = client.post("/api/entregadores/localizar", json={"address": "Rua A, 1"}).json()
    assert r == {"found": True, "lat": -30.03, "lon": -51.22, "precision": "aproximado"}


def test_localizar_nao_achado_e_fora_da_regiao(monkeypatch):
    nada = {"found": False, "lat": None, "lon": None, "precision": None}
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(None))
    assert client.post("/api/entregadores/localizar", json={"address": "Rua Inexistente, 9"}).json() == nada
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(SimpleNamespace(lat=0.0, lon=0.0, precision="exato")))
    assert client.post("/api/entregadores/localizar", json={"address": "Rua Longe, 9"}).json() == nada
    assert client.post("/api/entregadores/localizar", json={"address": "ab"}).status_code == 422
```

- [ ] **Step 2: Rodar e ver falhar** (404 nas rotas novas).

- [ ] **Step 3: Implementar os três endpoints** em `app/main.py`; `localizar` aplica `_start_query` e `in_metro` do mesmo jeito que `_resolve`, mas devolve também `precision` do resultado do geocodificador. Importar `driverstore` na linha de `from . import ...`.

- [ ] **Step 4: Rodar e ver passar** `tests/test_entregadores.py` (10 passed).

- [ ] **Step 5: Commit.** `git add app/main.py tests/test_entregadores.py`

---

### Task 3: Histórico de km (`app/kmlog.py`)

**Files:**
- Create: `app/kmlog.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_kmlog.py`

**Interfaces:**
- Consumes: `driverstore.key(name) -> str`
- Produces:
  - `kmlog.PATH` (= `base_dir() / "data" / "km.json"`)
  - `class KmRow(BaseModel)`: `name: str` (1–60), `km: float` (≥0), `deliveries: int` (≥0), `stops: int` (≥0), `start: Literal["casa", "ponto", "a pe"]`, `calc: Literal["ruas", "estimativa"]`
  - `class KmDay(BaseModel)`: `date: str` (data ISO válida `AAAA-MM-DD`), `saved_at: str` (ISO com hora), `rows: list[KmRow]` (≤60)
  - `class KmLog(BaseModel)`: `days: list[KmDay]` (≤2000, ordem crescente de data)
  - `load() -> KmLog` (ausente/inválido → vazio); `save(log) -> None`; `record(day: KmDay) -> bool` (substitui o dia de mesma data ou acrescenta, mantém a ordem por data, grava; devolve `True` se substituiu); `remove(date: str) -> bool`; `clear() -> None`
  - `summarize(log: KmLog, start: str | None = None, end: str | None = None) -> dict`: filtra por data (inclusive); formato abaixo
  - `to_csv(log: KmLog, start: str | None = None, end: str | None = None) -> str`: cabeçalho `data;entregador;km;entregas;paradas;saida;calculo`, separador `;`, citação do módulo `csv`, linhas por data e depois por nome; **sem** BOM (o BOM entra na resposta HTTP)

Formato de `summarize`: `{"from": str | None, "to": str | None, "days": int, "estimated_days": int, "drivers": [{"name": str, "days": int, "km": float, "km_per_day": float, "deliveries": int, "km_per_delivery": float | None, "home": {"days": int, "km_per_day": float | None}, "point": {"days": int, "km_per_day": float | None}}], "total": {"km": float, "deliveries": int, "driver_days": int}}`. Entregadores agrupados por `driverstore.key`, com o nome da primeira ocorrência (em ordem de data), ordenados por nome sem acento. `days` por entregador = datas distintas; `days` do período = datas distintas; `estimated_days` = datas com alguma linha `estimativa`. Números com 1 casa (`round(x, 1)`); `km_per_delivery` com 2 casas e `None` sem entregas. Linhas `a pe` entram em `days`, `km` e totais, mas não em `home`/`point`.

- [ ] **Step 1: Isolar o arquivo nos testes.** Fixture `autouse` `_isolated_km` em `tests/conftest.py` apontando `kmlog.PATH` para `tmp_path / "km.json"`.

- [ ] **Step 2: Escrever os testes que falham** em `tests/test_kmlog.py`:

```python
import pytest
from app import kmlog


def _day(date, *rows):
    return kmlog.KmDay(date=date, saved_at=f"{date}T18:00:00",
                       rows=[kmlog.KmRow(name=n, km=km, deliveries=e, stops=p, start=s, calc=c) for n, km, e, p, s, c in rows])


def _log():
    return kmlog.KmLog(days=[
        _day("2026-12-01", ("Ana", 30, 15, 14, "casa", "ruas"), ("Zé", 20, 10, 9, "ponto", "ruas")),
        _day("2026-12-02", ("Ana", 40, 20, 18, "ponto", "ruas"), ("ze", 25, 12, 11, "ponto", "estimativa")),
        _day("2026-12-03", ("Ana", 50, 25, 22, "ponto", "ruas")),
    ])


def test_arquivo_ausente_ou_corrompido_volta_vazio():
    assert kmlog.load().days == []
    kmlog.PATH.write_text("[1, 2", encoding="utf-8")
    assert kmlog.load().days == []


def test_registrar_o_mesmo_dia_substitui_e_mantem_a_ordem():
    assert kmlog.record(_day("2026-12-02", ("Ana", 40, 20, 18, "ponto", "ruas"))) is False
    kmlog.record(_day("2026-12-01", ("Ana", 30, 15, 14, "casa", "ruas")))
    assert kmlog.record(_day("2026-12-02", ("Ana", 50, 22, 19, "ponto", "ruas"))) is True
    days = kmlog.load().days
    assert [d.date for d in days] == ["2026-12-01", "2026-12-02"] and days[1].rows[0].km == 50


def test_data_invalida_e_recusada():
    with pytest.raises(ValueError):
        kmlog.KmDay(date="2026-13-45", saved_at="x", rows=[])


def test_resumo_por_entregador_separa_casa_e_ponto_e_marca_estimados():
    s = kmlog.summarize(_log())
    assert s["days"] == 3 and s["estimated_days"] == 1
    ana = next(d for d in s["drivers"] if d["name"] == "Ana")
    assert (ana["days"], ana["km"], ana["km_per_day"], ana["deliveries"], ana["km_per_delivery"]) == (3, 120.0, 40.0, 60, 2.0)
    assert ana["home"] == {"days": 1, "km_per_day": 30.0} and ana["point"] == {"days": 2, "km_per_day": 45.0}
    ze = next(d for d in s["drivers"] if d["name"] == "Zé")      # "ze" e "Zé" são a mesma pessoa
    assert ze["days"] == 2 and ze["km"] == 45.0
    assert s["total"] == {"km": 165.0, "deliveries": 82, "driver_days": 5}


def test_periodo_filtra_por_data_inclusive():
    s = kmlog.summarize(_log(), "2026-12-02", "2026-12-02")
    assert s["days"] == 1 and s["from"] == "2026-12-02" and s["total"]["driver_days"] == 2


def test_remover_um_dia_e_esquecer_tudo():
    for d in _log().days:
        kmlog.record(d)
    assert kmlog.remove("2026-12-02") is True and kmlog.remove("2026-12-02") is False
    assert len(kmlog.load().days) == 2
    kmlog.clear()
    assert kmlog.load().days == []


def test_csv_usa_ponto_e_virgula_e_cita_o_que_precisa():
    log = kmlog.KmLog(days=[_day("2026-12-01", ('Ana; "A"', 30, 15, 14, "casa", "ruas"))])
    out = kmlog.to_csv(log)
    assert out.splitlines()[0] == "data;entregador;km;entregas;paradas;saida;calculo"
    assert '"Ana; ""A"""' in out and out.splitlines()[1].startswith("2026-12-01;")
```

- [ ] **Step 3: Rodar e ver falhar** (`ModuleNotFoundError: app.kmlog`).

- [ ] **Step 4: Implementar `app/kmlog.py`** com as interfaces acima. `date` validada com `datetime.date.fromisoformat`. `record` e `remove` seguram `_LOCK` durante carregar, alterar e gravar (gravação por `os.replace`, como em `app/zonestore.py`).

- [ ] **Step 5: Rodar e ver passar** `tests/test_kmlog.py` (7 passed).

- [ ] **Step 6: Commit.** `git add app/kmlog.py tests/conftest.py tests/test_kmlog.py`

---

### Task 4: Registrar o dia e consultar o relatório (servidor)

**Files:**
- Modify: `app/main.py`
- Test: `tests/test_km_api.py`

**Interfaces:**
- Consumes: `kmlog.*` (Task 3), `driverstore.load/find` (Task 1); `_job(job_id)`, `job.result["drivers"]`, `job.result["matrix"]`, `own_start` (lista em `app/main.py`, ~linha 790).
- Produces:
  - Em `make_driver` (~linha 868), nova chave no dicionário de cada entregador do resultado: `"own_start": bool` (`True` quando a linha do entregador trouxe endereço ou coordenadas; `False` para o ponto padrão, para a partida da zona e para a rota a pé; proteger o índice com `i < len(own_start)`)
  - `main._km_rows(result: dict) -> tuple[list[kmlog.KmRow], int]`: linhas do registro e quantas rotas ficaram de fora por não terem entregador. Regras: pula `d["unassigned"]` (conta em `skipped`); pula `d["count"] == 0` (sem contar); nome = `driverstore.find(driverstore.load(), d["label"]).name` se existir, senão `d["label"]`; `start` = `"a pe"` se `d["mode"] == "pe"`, senão `"casa"` se `d.get("own_start")`, senão `"ponto"`; `calc` = `"estimativa"` se `result["matrix"].startswith("estimativa")`, senão `"ruas"`; `km = d["km"]`, `deliveries = d["deliveries"]`, `stops = d["count"]`
  - `POST /api/jobs/{job_id}/km` (corpo `{"date": str | None}`; sem data usa a data de hoje do servidor) → `{"date", "saved_at", "rows": int, "skipped": int, "replaced": bool}`; sem `job.result` ou `job.state != "pronto"` → 409 "Calcule as rotas antes de registrar o dia."; data inválida → 422
  - `GET /api/km?de=&ate=` → `kmlog.summarize(...)` mais `"dates": [{"date", "saved_at", "rows": int, "km": float}]` (do período)
  - `DELETE /api/km/{date}` → `{"removed": true}` ou 404; `DELETE /api/km` → `{"cleared": true}`
  - `GET /api/km.csv?de=&ate=` → `text/csv; charset=utf-8` com BOM (`"﻿" + kmlog.to_csv(...)`), `Content-Disposition: attachment; filename="km.csv"`

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_km_api.py` (`from test_multi_files import _csv, _send, _wait, client`; `import time`; `from app import driverstore, kmlog, main`):

```python
def _calculado(drivers):
    jid = _send(("a.csv", _csv("Rua dos Andradas, 100;Ana;A1", "Av. Ipiranga, 200;Beto;A2",
                               "Rua Riachuelo, 300;Caio;A3", "Av. Borges de Medeiros, 400;Duda;A4"), "text/csv"))
    _wait(jid)
    # sem o entregador a pé do Centro: as ruas do teste são do Centro e criariam uma linha a mais
    r = client.post(f"/api/jobs/{jid}/solve", json={"depot": {"address": ""}, "drivers": drivers, "time_limit": 5,
                                                    "pedestrian": {"enabled": False}})
    assert r.status_code == 200, r.text
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["state"] in ("pronto", "erro"):
            break
        time.sleep(0.2)
    return jid


def test_resultado_diz_quem_saiu_com_endereco_proprio():
    jid = _calculado([{"label": "Ana", "start": {"lat": -30.03, "lon": -51.22, "address": "Casa da Ana"}}, {"label": "Bruno"}])
    by = {d["label"]: d for d in client.get(f"/api/jobs/{jid}/result").json()["drivers"]}
    assert by["Ana"]["own_start"] is True and by["Bruno"]["own_start"] is False


def test_registrar_o_dia_guarda_uma_linha_por_entregador_e_substitui_no_mesmo_dia():
    driverstore.save(driverstore.SavedDrivers(drivers=[driverstore.SavedDriver(name="Zé Ramos")]))
    jid = _calculado([{"label": "ze ramos", "start": {"lat": -30.03, "lon": -51.22, "address": "Casa"}}, {"label": "Bruno"}])
    r = client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    assert r.status_code == 200 and r.json()["rows"] == 2 and r.json()["replaced"] is False and r.json()["skipped"] == 0
    rows = {x.name: x for x in kmlog.load().days[0].rows}
    assert rows["Zé Ramos"].start == "casa" and rows["Bruno"].start == "ponto" and rows["Bruno"].calc == "estimativa"
    assert client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"}).json()["replaced"] is True
    assert len(kmlog.load().days) == 1


def test_registrar_sem_calculo_pronto_da_409_e_data_invalida_da_422():
    jid = _send(("a.csv", _csv("Rua dos Andradas, 100;Ana;A1"), "text/csv"))
    _wait(jid)
    assert client.post(f"/api/jobs/{jid}/km", json={}).status_code == 409
    ok = _calculado([{"label": "Ana"}])
    assert client.post(f"/api/jobs/{ok}/km", json={"date": "31/12/2026"}).status_code == 422


def test_km_rows_pula_rota_sem_entregador_e_ociosa_e_marca_a_pe():
    base = {"unassigned": False, "own_start": False, "mode": "moto", "km": 12.34, "deliveries": 5, "count": 4}
    result = {"matrix": "ruas", "drivers": [
        {**base, "label": "Ana", "own_start": True},
        {**base, "label": "Rota Norte", "unassigned": True},
        {**base, "label": "Ociosa", "count": 0, "km": 0, "deliveries": 0},
        {**base, "label": "A pé (Centro)", "mode": "pe"},
    ]}
    rows, skipped = main._km_rows(result)
    assert skipped == 1 and [(r.name, r.start, r.calc) for r in rows] == [("Ana", "casa", "ruas"), ("A pé (Centro)", "a pe", "ruas")]


def test_consultar_baixar_e_remover():
    jid = _calculado([{"label": "Ana"}, {"label": "Bruno"}])
    client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-01"})
    g = client.get("/api/km", params={"de": "2026-12-01", "ate": "2026-12-31"}).json()
    assert g["days"] == 1 and g["dates"][0]["date"] == "2026-12-01" and g["dates"][0]["rows"] == 2
    csv_ = client.get("/api/km.csv")
    assert csv_.content.startswith("﻿data;entregador".encode("utf-8")) and "km.csv" in csv_.headers["content-disposition"]
    assert client.delete("/api/km/2026-12-01").json() == {"removed": True}
    assert client.delete("/api/km/2026-12-01").status_code == 404
    client.post(f"/api/jobs/{jid}/km", json={"date": "2026-12-02"})
    assert client.delete("/api/km").json() == {"cleared": True} and client.get("/api/km").json()["days"] == 0
```

- [ ] **Step 2: Rodar e ver falhar** `tests/test_km_api.py` (`KeyError: 'own_start'` e 404/AttributeError nas rotas).

- [ ] **Step 3: Acrescentar `own_start` em `make_driver`** (uma linha no dicionário devolvido). Conferir que `own_start` está no escopo de `make_driver` (a lista é definida ~linha 790, na mesma função).

- [ ] **Step 4: Implementar `_km_rows` e os endpoints** em `app/main.py`. A data padrão é `datetime.date.today().isoformat()`; `saved_at` é `datetime.datetime.now().isoformat(timespec="seconds")`. `de`/`ate` inválidos → 422 (mesma validação de data de `KmDay`).

- [ ] **Step 5: Rodar e ver passar** `tests/test_km_api.py` (5 passed), e `tests/test_fora.py tests/test_riskzones.py tests/test_api.py` para ver que o resultado ganhar uma chave não quebrou nada.

- [ ] **Step 6: Commit.** `git add app/main.py tests/test_km_api.py`

---

### Task 5: Cadastro e "Sai de casa" na tela (etapa 2)

**Files:**
- Create: `app/static/crew.js`
- Modify: `app/static/index.html`, `app/static/app.js`, `app/static/style.css`

**Interfaces:**
- Consumes: `GET/PUT /api/entregadores`, `POST /api/entregadores/localizar` (Task 2); de `app.js`: `$`, `el`, `api`, `post`, `show`, `announce`, `twoStep(btn, armedText, action)`, `parseDrivers()`, `updatePlan()`, `savePrefs()`/`loadPrefs()`.
- Produces (em `crew.js`, carregado depois de `risk.js`):
  - `const C = { list: [], on: {} }`: cadastro carregado e escolha do dia (`C.on[key] = true` quando sai de casa)
  - `crewKey(name: string): string`: mesma normalização do servidor (NFD sem marcas, minúsculas, espaços colapsados)
  - `crewStart(label: string, start: object): object`: devolve `start` se ele já tem `address` ou `lat`; senão, se `C.on[crewKey(label)]` e o cadastro tem `home_lat`, devolve `{ address: home, lat: home_lat, lon: home_lon }`; senão `{}`
  - `async function crewLoad()`, `function crewInit()` (liga os botões, chama `crewLoad`), `function crewRender()` (redesenha a lista de cadastrados e as linhas "Saída de hoje")
- `parseDrivers()` passa a devolver `start: crewStart(label, start)`, de modo que `updatePlan` (contagem "saem de casa"), o telefone e o `solve()` já usam a saída efetiva.

- [ ] **Step 1: Marcação em `index.html`.** (a) Logo depois do `div.actions.tight` de `#drivers-count`: `<div id="home-pick" class="home-pick" role="group" aria-label="De onde cada entregador sai" hidden>` com o título "Saída de hoje", os botões `#home-all` "Todos de casa" e `#home-none` "Todos do ponto" e `<ul id="home-list" class="out-list">`. (b) Logo depois de `#saved-note`: `<details class="adv" id="crew-box">` (mesmo molde de `#risk-box`) com `summary` "Entregadores cadastrados" + `#crew-summary`; dentro, um aviso "Ficam salvos no pen drive, em data/entregadores.json. Endereço de casa é dado pessoal: o arquivo não vai para o repositório.", `<ul id="crew-list" class="out-list">`, o formulário (`#crew-name`, `#crew-home`, botão `#crew-save` "Salvar entregador", `<p id="crew-msg" role="status">`) e o botão `#crew-forget` "Esquecer todos". Incluir `<script src="/static/crew.js"></script>` depois de `risk.js`.

- [ ] **Step 2: `crew.js`.** Implementar as interfaces acima. Regras de comportamento:
  - Salvar: normaliza o nome; chama `POST /api/entregadores/localizar` com o endereço (se houver); monta a lista com o entregador **substituído** pelo de mesma `crewKey` (ou acrescentado); `PUT /api/entregadores`; mensagem em `#crew-msg`: "Achado" (exato), "Posição aproximada: confira no Google Maps" (aproximado) ou "Não achei esse endereço: salvei sem posição; esta pessoa não poderá sair de casa até você corrigir" (não achado).
  - Lista de cadastrados: nome, endereço, etiqueta da situação (com posição / sem posição) e "Remover" (PUT sem ele); "Esquecer todos" com `twoStep` (PUT lista vazia).
  - `#home-list`: uma linha por entregador de `parseDrivers()`: nome e `<label class="check"><input type="checkbox"> Sai de casa</label>`; a caixa fica `disabled` com `title="Sem endereço cadastrado com posição"` quando não há cadastro com `home_lat` (e fica marcada e desativada quando a linha digitada já tem endereço próprio, com `title="Endereço digitado na lista"`). Marcar/desmarcar atualiza `C.on`, chama `savePrefs()` e `updatePlan()`. `#home-all` liga em todos que podem; `#home-none` limpa `C.on`. `#home-pick` fica oculto sem entregadores na lista.
  - `crewRender` roda ao carregar o cadastro e a cada `updatePlan()`.

- [ ] **Step 3: Ligar em `app.js`.** (a) `parseDrivers()`: `start: crewStart(label, start)`. (b) `savePrefs()`: acrescentar `home: C.on` ao objeto salvo; na restauração das preferências em `init()` (onde `p.drivers` é aplicado, ~linha 140), `C.on = p.home || {}`. (c) `init()`: `crewInit();` ao lado de `riskInit();` (~linha 202). (d) `updatePlan()`: `crewRender();` no começo. (e) `forgetPrefs()`: também `C.on = {}`.

- [ ] **Step 4: CSS.** Em `style.css`, o mínimo para `.home-pick` (cabeçalho com atalhos em linha, margem inferior) e linhas de `#crew-list`/`#home-list` reaproveitando `.out-list`; alvos de toque ≥ 44 px no celular.

- [ ] **Step 5: Conferir na tela.** Subir `app-offline` (`preview_start`), enviar `amostras/porto_alegre_200.csv`, e conferir (usar endereços fictícios; apagar os dados no fim):
  1. Cadastrar "Ana Teste" com "Avenida Loureiro da Silva, 100": mensagem de localização aparece; recarregar a página: continua na lista.
  2. Cadastrar "Sem Posição" com "Rua Que Nao Existe 999": mensagem de aviso; a caixa "Sai de casa" dela fica desativada.
  3. Na lista de entregadores digitar `Ana Teste`, `Bruno` e `Sem Posição`; "Todos de casa" marca só a Ana; `#drivers-count` diz "1 sai de casa"; `Bruno; Rua X, 1` mostra a caixa marcada e desativada.
  4. Calcular; no resultado, a rota da Ana começa no endereço de casa (`result.drivers[i].start.address === "Avenida Loureiro da Silva, 100"` e `own_start === true`); a do Bruno, não. "Todos do ponto" e recalcular: nenhuma `own_start` (a exceção é a linha com endereço digitado).
  5. Recarregar: a escolha "Sai de casa" voltou; "Esquecer todos" (dois cliques) esvazia a lista.
  6. Console do navegador sem erros. Limpar: `PUT /api/entregadores` com `{"drivers": []}`; `preview_stop`.

- [ ] **Step 6: Commit.** `git add app/static/crew.js app/static/index.html app/static/app.js app/static/style.css`

---

### Task 6: Registrar o dia e relatório de km na tela

**Files:**
- Create: `app/static/km.js`
- Modify: `app/static/index.html`, `app/static/app.js`, `app/static/style.css`

**Interfaces:**
- Consumes: `POST /api/jobs/{id}/km`, `GET /api/km`, `DELETE /api/km/{date}`, `DELETE /api/km`, `GET /api/km.csv` (Task 4); de `app.js`: `$`, `el`, `api`, `post`, `show`, `announce`, `twoStep`, `state.job`, `renderResult`.
- Produces (em `km.js`, depois de `crew.js`): `kmInit()` (liga controles e carrega o relatório), `kmRefresh()` (recarrega o relatório do período escolhido), `kmOnResult()` (chamada por `renderResult` para reabilitar o botão de registro), `kmRange(period: string): { de: string | null, ate: string | null }` (`"7"`, `"30"`, `"mes"`, `"tudo"`, com a data local do navegador).

- [ ] **Step 1: Marcação em `index.html`.** (a) Em `#s3`, logo depois de `<div id="summary" class="summary"></div>`: `<div class="km-bar"><button id="km-register" class="ghost">Registrar o dia no relatório de km</button><span id="km-status" class="hint" role="status"></span></div>`. (b) Depois do fechamento de `#s3`, uma `<section class="panel" id="km-panel">` sempre visível, com `<details class="adv" id="km-box">`: `summary` "Relatório de km" + `#km-summary`; dentro, aviso "Km planejado pelo app, não o rodado de fato. Fica no pen drive, em data/km.json.", `<select id="km-period">` (Últimos 7 dias, Últimos 30 dias (padrão), Mês atual, Tudo), `<table id="km-table">` (Entregador, Dias, Km total, Km por dia, Entregas, Km por entrega, Km/dia saindo de casa, Km/dia saindo do ponto), `<p id="km-total">`, `<p id="km-estimated" class="warnline" hidden>`, `<a id="km-csv" href="#">Baixar planilha (CSV)</a>`, `<select id="km-day">` com as datas registradas + botão `#km-remove` "Remover este dia" (`twoStep`) e `#km-forget` "Esquecer o histórico" (`twoStep`). Incluir `<script src="/static/km.js"></script>` depois de `crew.js`.

- [ ] **Step 2: `km.js`.** Comportamento:
  - `#km-register`: `POST /api/jobs/${state.job}/km` com `{}`; status "Registrado: N entregadores em dd/mm às hh:mm." (e, se `skipped > 0`, " M rota(s) sem entregador ficaram de fora."); depois do primeiro registro de hoje o texto do botão passa a "Atualizar o registro de hoje"; erro do servidor (409) aparece no `#km-status`.
  - Tabela: uma linha por entregador de `GET /api/km`; "—" onde o valor é `null` ou 0 dias; linha final de total; `#km-estimated` aparece quando `estimated_days > 0`: "N dia(s) com km estimado em linha reta, sem o mapa de ruas: não compare com os demais." Sem registros: "Nenhum dia registrado ainda."
  - `#km-csv.href` = `/api/km.csv?de=..&ate=..` do período; mudar o período atualiza tabela e link.
  - `#km-day`: datas de `dates`, mais recente primeiro; `#km-remove` e `#km-forget` com `twoStep`, depois `kmRefresh()`.
  - Datas exibidas como dd/mm/aaaa.

- [ ] **Step 3: Ligar em `app.js`.** `init()`: `kmInit();` ao lado de `crewInit();`. `renderResult(...)`: `kmOnResult();` no fim.

- [ ] **Step 4: CSS.** `.km-bar` (botão e texto na mesma linha, quebra no celular), tabela rolável na horizontal em telas estreitas (`overflow-x: auto`), números alinhados à direita.

- [ ] **Step 5: Conferir na tela** (`app-offline`, `porto_alegre_200.csv`, dados fictícios; limpar no fim):
  1. Calcular com três entregadores e clicar "Registrar o dia": status com hora; `GET /api/km` mostra 1 dia e as linhas. Clicar de novo: continua 1 dia (texto "Atualizar o registro de hoje").
  2. Abrir "Relatório de km": a tabela mostra os três com dias 1, km e entregas batendo com o resultado na tela; o total confere com a soma.
  3. Registrar uma segunda data pela API (`POST /api/jobs/{id}/km` com `{"date": "<outro dia>"}`), recarregar a página, trocar o período: os números mudam como esperado; o CSV baixado abre com colunas e acentos corretos.
  4. "Remover este dia" (dois cliques) tira só aquele; "Esquecer o histórico" zera.
  5. Largura de 375 px: sem rolagem horizontal da página (a tabela rola dentro do painel); alvos ≥ 44 px.
  6. Console sem erros. Limpar: `DELETE /api/km`; `preview_stop`.

- [ ] **Step 6: Commit.** `git add app/static/km.js app/static/index.html app/static/app.js app/static/style.css`

---

### Task 7: Documentação, teste do executável e suíte completa

**Files:**
- Modify: `README.md`, `scripts/smoke_exe.py`

- [ ] **Step 1: README.** Uma seção "Entregadores cadastrados e relatório de km" depois de "Zonas por entregador": o que cada arquivo guarda (`data/entregadores.json`: nome e endereço de casa; `data/km.json`: data, nome, km, entregas, paradas, saída e como foi calculado; nenhum nome de cliente, CPF ou código), que são dados pessoais que ficam só no pen drive, que "Apagar dados da sessão" não os apaga e como "Esquecer" funciona. Na lista de "Limites conhecidos", acrescentar: o km do relatório é o planejado, e dias sem o mapa de ruas usam estimativa em linha reta.

- [ ] **Step 2: Teste de fumaça do executável.** Em `scripts/smoke_exe.py`, ao lado da checagem de que nenhuma zona de risco vem pronta: confirmar que `GET /api/entregadores` volta com `drivers == []` e `GET /api/km` com `days == 0` num pacote novo.

- [ ] **Step 3: Rodar a suíte completa** em segundo plano: `.venv/Scripts/python -m pytest -q`. Esperado: todos passam (os 194 de hoje mais os novos: 10 + 7 + 5).

- [ ] **Step 4: Commit.** `git add README.md scripts/smoke_exe.py`

---

## Auto-revisão

- **Cobertura do desenho:** cadastro (Tasks 1, 2, 5); saída do dia com chave por pessoa, atalhos, lembrança das escolhas e contagem no plano (Task 5); relatório (Tasks 3, 4, 6); "Esquecer" e remover dia (Tasks 5, 6); CSV (Tasks 3, 4, 6); privacidade e README (Task 7). O telefone fica fora, como no desenho.
- **Consistência de nomes:** `driverstore.key/find/load/save`, `kmlog.record/remove/clear/summarize/to_csv`, `main._km_rows`, `own_start`, `crewKey/crewStart/C.on`, `kmRange` aparecem com a mesma assinatura onde são usados.
- **Fora do que os testes automáticos alcançam:** a parte de tela (Tasks 5 e 6) é conferida no navegador, porque o projeto não tem testes de interface; os passos de conferência dizem o que olhar e que valor esperar.
