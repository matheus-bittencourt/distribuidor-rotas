# Divisão por disponibilidade, código da rota e intimações não lidas — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nenhuma intimação some sem aviso, o envelope leva o código da rota, e o cálculo divide o restante entre quem veio e tem folga, respeitando as zonas do dia.

**Architecture:** Três PRs em sequência. O PR 1 dá dono a toda página do PDF e trava a impressão enquanto a conta não fecha. O PR 2 troca o nome no envelope por um código de rota e põe o nome numa capa. O PR 3 junta zonas de moto e restante numa só chamada de `solve`, com uma matriz de quem pode levar cada parada.

**Tech Stack:** Python 3 / FastAPI / pydantic / numpy / OR-Tools / pypdf, JS puro (sem build), pytest com `TestClient`.

**Spec:** `docs/superpowers/specs/2026-12-29-divisao-por-disponibilidade-design.md`

## Global Constraints

- Interface e mensagens em português. Só dados fictícios em testes, exemplos e documentação.
- O código de barras nunca é alterado nem coberto. O arquivo enviado nunca é alterado.
- CPF/CNPJ, valores e credor continuam descartados na leitura. Da página não lida, só o código é guardado.
- Nada novo em disco, exceto em `data/zonas.json`: `active` por zona e o nome do entregador a pé.
- Limite sem uso: 600 minutos. Faixa de km de "Carga parecida": ±15%; de "Menos km no total": ±30%.
- Envelope: `ROTA B  3/24` (dois espaços antes do número, como hoje). Sem nome de pessoa e sem nome de zona.
- Fora: abas, registro de quem levou, lado da rua, "ZONA KK", limite por pessoa, OCR, dependência nova.
- O endereço padrão ("Av. Mostardeiros, 322") não muda: falta a confirmação do operador.
- Commit, push e PR só com o pedido do operador. "Commit" marca onde um commit cabe. Um branch por PR: `feat/intimacoes-nao-lidas`, `feat/codigo-da-rota`, `feat/divisao-disponibilidade`; cada um sai de `main` com o anterior já incluído.
- Teste de uma tarefa: `.venv/Scripts/python -m pytest -q <arquivo>`. A suíte inteira leva mais de 4 min numa execução só e cerca de 2 min em três partes ao mesmo tempo (227 testes, medido em 2026-12-29):

```bash
P=.venv/Scripts/python; ls tests/test_*.py | sort > /tmp/t.txt
for i in 0 1 2; do $P -m pytest -q -p no:cacheprovider $(awk "NR%3==$i" /tmp/t.txt) > /tmp/p$i.log 2>&1 & done; wait; tail -n 3 /tmp/p?.log
```

- Não há testes automáticos de JS. Tarefas de tela terminam com um roteiro no navegador, em 360 e 1280 px, sem erro no console.

## Review Focus

1. **Intimação resolvida, movida ou devolvida depois do cálculo:** nunca some das duas impressões. O PDF das rotas trava até recalcular ou desfazer (Task 3).
2. **Código de rota abreviado:** `ROTA AB` sem espaço não pode virar `ROTA A.`, que é outra rota. Sai só o número (Task 6).
3. **Zona pesada com dois entregadores que só trocam entre si:** não pode encerrar o equilíbrio das outras rotas (Task 10).
4. **Mesma pessoa duas vezes na lista, ou nome com outra caixa ou acento:** presença e zona tratam como a mesma pessoa (Task 13).
5. **Página com imagem e sem texto no meio do PDF** (folha escaneada): é não lida, não "em branco" (Task 1).

## Arquivos

| Arquivo | Responsabilidade |
|---|---|
| `app/intimacoes.py` | dono de cada página: lida, não lida, em branco |
| `app/extract.py`, `app/models.py` | não lidas viram `Stop`; repetidas e em branco no relatório |
| `app/jobs.py`, `app/config.py` | último uso e limpeza periódica |
| `app/pageink.py` (novo) | imagens e desenhos visíveis de uma página |
| `app/stamp.py` | lugar e texto do carimbo |
| `app/routecode.py` (novo) | posição da rota → letra |
| `app/cover.py` (novo) | capa e folha separadora, com verso em branco |
| `app/solver.py` | divisão com restrição de quem pode levar |
| `app/zonestore.py` | zona ativa e nome do entregador a pé |
| `app/main.py` | conta, trava, cálculo único, "Quem leva?" |
| `app/static/{app,zones,crew,km,risk}.js`, `index.html`, `style.css` | telas |
| `scripts/measure_split.py` (novo) | medição com 1500 entregas |

---

# PR 1: não lidas, trava, expiração e código de barras

### Task 1: Dono de cada página (`app/intimacoes.py`)

**Files:** Modify `app/intimacoes.py`; Test `tests/test_intimacoes.py`

**Interfaces — Produces:**
- `@dataclass class Unread: pages: list[int]; code: str = ""`
- `@dataclass class Split: entries: list[RawEntry]; unread: list[Unread]; blank: list[int]`
- `split(pages: list[str], images: Collection[int] = ()) -> Split` (`images`: índices das páginas sem texto que têm imagem)
- `parse(pages) -> tuple[list[RawEntry], int]` continua, como `split(pages)` devolvendo `(entries, len(unread))`
- `is_intimacao(pages) -> bool`: alguma página do arquivo tem rótulo e código

- [ ] **Step 1: Escrever os testes que falham.** Usar `_intimacao(...)`, que já existe no arquivo, para montar A, B e C.

```python
def _donos(s):
    return sorted(p for g in [*(e.pages for e in s.entries), *(u.pages for u in s.unread), s.blank] for p in g)

def test_rotulo_alterado_vira_nao_lida_e_nao_entra_no_maco_da_anterior():
    pages = [t.replace("DEVEDOR/RESPONSÁVEL", "SACADO") if i == 2 else t for i, t in enumerate(PAGES)]
    s = intimacoes.split(pages)
    assert [e.pages for e in s.entries] == [[0, 1], [4, 5]]
    assert [(u.pages, u.code) for u in s.unread] == [([2, 3], "AB000000000002BR")]
    assert _donos(s) == list(range(6))

def test_primeira_alterada_nao_impede_reconhecer_o_modelo():
    pages = [PAGES[0].replace("DEVEDOR/RESPONSÁVEL", "SACADO"), *PAGES[1:]]
    assert intimacoes.is_intimacao(pages)
    assert intimacoes.split(pages).unread[0].pages == [0, 1]

def test_pagina_extra_so_segue_com_o_mesmo_codigo():
    com = intimacoes.split([*PAGES[:2], *["anexo AB000000000001BR"] * 4, *PAGES[2:]])
    assert com.entries[0].pages == [0, 1, 2, 3, 4, 5] and not com.unread
    sem = intimacoes.split([*PAGES[:2], *["anexo"] * 4, *PAGES[2:]])
    assert sem.entries[0].pages == [0, 1] and [u.pages for u in sem.unread] == [[2, 3], [4, 5]]
    assert _donos(sem) == list(range(10))

def test_sem_endereco_e_nao_lida_com_todas_as_paginas():
    s = intimacoes.split(["DEVEDOR/RESPONSÁVEL: FULANO", "AR AB000000000009BR", *PAGES[:2]])
    assert [(u.pages, u.code) for u in s.unread] == [([0, 1], "AB000000000009BR")]

def test_em_branco_e_so_sem_texto_e_sem_imagem():
    pages = [*PAGES[:2], "", "", *PAGES[2:4]]
    s = intimacoes.split(pages, images={3})
    assert s.blank == [2] and [u.pages for u in s.unread] == [[3]]
    assert _donos(s) == list(range(6))
```

- [ ] **Step 2:** Rodar `pytest -q tests/test_intimacoes.py`. Esperado: FAIL, sem o atributo `split`.
- [ ] **Step 3: Implementar.** Percorrer as páginas uma vez, com a intimação aberta, nesta ordem: em branco → `blank`, sem contar como "a página seguinte"; com rótulo → abre outra; segunda página sem código ou com o mesmo → da aberta; demais com o mesmo código → da aberta; o resto fecha a aberta e vai para `unread` (seguidas de mesmo código juntas; sem código, em pares). O código da intimação é o da capa ou, na falta, o da segunda página. A extração de nome e endereço não muda.
- [ ] **Step 4:** Rodar de novo. Esperado: PASS, inclusive os testes antigos de `parse`.
- [ ] **Step 5: Commit** — "Dar dono a toda página do PDF de intimações"

### Task 2: Não lidas na revisão e conta das intimações

**Files:** Modify `app/models.py`, `app/extract.py`, `app/geocode.py`, `app/jobs.py`, `app/main.py`; Test `tests/test_nao_lidas.py` (novo)

**Interfaces:**
- Consumes: `intimacoes.split`
- Produces:
  - `Stop.unread: bool = False`, `Stop.apart: bool = False`, ambos em `Stop.public()`
  - `models.pending_unread(s: Stop) -> bool`: `s.unread and s.status == "revisar" and s.lat is None`
  - `ExtractReport.duplicates: int = 0`, `ExtractReport.blank_pages: int = 0`
  - `Job.received: int = 0`, `Job.repeated: int = 0` (só intimações, somados por arquivo em `_add_file`)
  - `Job.routed: dict[int, tuple[float, float]]`: posição das entregas `ok` quando o cálculo terminou
  - `extract._image_pages(data: bytes, candidates: list[int]) -> set[int]`; página que não puder ser examinada conta como tendo imagem
  - `StopPatch.apart: bool | None`
  - `_summary(job)["tally"]`: `None` sem PDF de intimações; senão `{"received", "routes", "late", "out", "unread", "repeated", "calculated"}`

- [ ] **Step 1: Testes que falham.** Fixture `_enviar(monkeypatch, pages)` no molde de `_job_intimacoes` de `tests/test_stamp.py`.

```python
def test_nao_lida_entra_na_revisao_com_pagina_e_motivo(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    (s,) = [x for x in client.get(f"/api/jobs/{jid}").json()["review"] if x["unread"]]
    assert s["name"] == "(não lida, página 3)" and s["address"] == "" and s["pages"] == [3, 4]
    assert s["reason"] == "não lida: veja a página e digite o endereço"
    assert s["code"] == "AB000000000002BR"

def test_conta_fecha_antes_e_depois_de_resolver(monkeypatch):
    jid = _enviar(monkeypatch, [*SEGUNDA_ALTERADA, *PAGES[:2]])        # a primeira vem repetida
    t = _tally(jid)
    assert (t["received"], t["routes"], t["out"], t["unread"], t["repeated"]) == (4, 2, 0, 1, 1)
    _patch(jid, _nao_lida(jid), address="Rua Exemplo, 10")
    t = _tally(jid)
    assert (t["routes"], t["unread"]) == (3, 0)
    assert t["received"] == t["routes"] + t["late"] + t["out"] + t["unread"] + t["repeated"]

def test_localizar_de_novo_ignora_nao_lida_sem_endereco(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA)
    client.post(f"/api/jobs/{jid}/regeocode")
    assert _tally(jid)["unread"] == 1

def test_pdf_so_com_nao_lidas_abre_a_revisao(monkeypatch):
    jid = _enviar(monkeypatch, ["DEVEDOR/RESPONSÁVEL: X AB000000000001BR", "AR"])
    assert client.get(f"/api/jobs/{jid}").json()["state"] == "revisao" and _tally(jid)["unread"] == 1

def test_planilha_nao_tem_conta_e_nao_entra_na_do_pdf(monkeypatch):
    assert _tally(_enviar_csv()) is None
    t = _tally(_enviar_pdf_e_csv(monkeypatch, PAGES))       # 3 intimações e 2 linhas de planilha
    assert (t["received"], t["routes"]) == (3, 3)
```

- [ ] **Step 2:** Rodar `pytest -q tests/test_nao_lidas.py`. Esperado: FAIL.
- [ ] **Step 3: Implementar.**
  - Não lida: `Stop` com `query=""`, `status="revisar"`, código e páginas. Não entra na eliminação de repetidas, nem no arquivo nem entre arquivos.
  - `received` = lidas + não lidas + repetidas, contado na leitura, antes de qualquer eliminação.
  - `geocode_stops` pula `query` vazia. `apart` só vale para `pending_unread`; senão 400. Localizar ou descartar zera `apart`.
  - A conta só inclui entregas vindas de PDF de intimações (as que têm `pages`), para fechar também quando uma planilha é enviada junto.
  - `tally`: `routes` = `ok` em `routed` (ou todas as `ok` sem resultado); `late` = `ok` fora de `routed`; `out` = descartadas, risco e revisão que não são `pending_unread`.
  - `_run_solve` preenche `routed` ao terminar; `start_solve` esvazia.
  - Sai a nota "intimação(ões) sem endereço legível ficaram de fora".
- [ ] **Step 4:** Rodar o arquivo e `tests/test_intimacoes.py tests/test_multi_files.py tests/test_fora.py`. Esperado: PASS.
- [ ] **Step 5: Commit** — "Levar intimações não lidas para a revisão e fechar a conta"

### Task 3: Trava de impressão, PDF de fora e telas

**Files:** Modify `app/main.py`, `app/static/app.js`, `app/static/style.css`; Test `tests/test_nao_lidas.py`, `tests/test_fora.py`

**Interfaces:**
- Consumes: `pending_unread`, `Job.routed`, `tally`
- Produces:
  - `_print_block(job) -> dict | None`: `{"reason": "nao_lidas", "n": int}` ou `{"reason": "lista_mudou", "n": int}`; não lidas vêm primeiro
  - `_summary(job)["print_block"]` e `left_out["nao_lidas"]: int` (`revisar` deixa de contá-las)

- [ ] **Step 1: Testes que falham.** `_calculado` envia, localiza as lidas e calcula; `_pdf(jid, q="")` faz o GET de `paginas.pdf`.

```python
def test_pdf_das_rotas_trava_ate_resolver_separar_ou_descartar(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA); s = _nao_lida(jid)
    for q in ("", "?driver=0"):
        r = _pdf(jid, q); assert r.status_code == 409 and "1 intimação não lida" in r.json()["detail"]
    assert _pdf(jid, "?fora=1").status_code == _pdf(jid, f"?stop={s}").status_code == 200
    _patch(jid, s, apart=True);  assert _pdf(jid).status_code == 200
    _patch(jid, s, apart=False); assert _pdf(jid).status_code == 409
    _patch(jid, s, discard=True); assert _pdf(jid).status_code == 200

def test_lista_mudada_depois_do_calculo_trava_e_desfazer_libera(monkeypatch):
    jid = _calculado(monkeypatch, SEGUNDA_ALTERADA); s = _nao_lida(jid)
    _patch(jid, s, coords="-30.0400, -51.2000")
    assert _tally(jid)["late"] == 1 and "recalcule" in _pdf(jid).json()["detail"].lower()
    _patch(jid, s, discard=True); assert _pdf(jid).status_code == 200

def test_descartar_entrega_ja_na_rota_trava(monkeypatch):
    jid = _calculado(monkeypatch, PAGES)
    _patch(jid, 0, discard=True); assert _pdf(jid).status_code == 409

def test_fora_tem_grupo_nao_lidas(monkeypatch):
    jid = _enviar(monkeypatch, SEGUNDA_ALTERADA); _patch(jid, 0, discard=True)
    textos = [p.extract_text() for p in PdfReader(io.BytesIO(_pdf(jid, "?fora=1").content)).pages]
    assert any("DESCARTADAS (1)" in t for t in textos) and any("NÃO LIDAS (1)" in t for t in textos)
```

- [ ] **Step 2:** Rodar. Esperado: FAIL.
- [ ] **Step 3: Implementar no servidor.** "Lista mudou" quando `{s.id: (s.lat, s.lon)}` das `ok` difere de `job.routed`. A trava vale para `paginas.pdf` sem `stop` e sem `fora`. Grupos de fora, nesta ordem: DESCARTADAS, ZONA DE RISCO, SEM RESOLVER, NÃO LIDAS.
- [ ] **Step 4:** Rodar os dois arquivos, ajustando em `test_fora.py` os dicionários de `left_out` com a chave nova. Esperado: PASS.
- [ ] **Step 5: Tela** (`app.js`).
  - `tallyText(t)` no topo do relatório e no resumo das rotas: "207 recebidas = 190 nas rotas + 12 fora + 3 não lidas + 2 repetidas". Antes de calcular, "localizadas". Parcela zero não aparece. `late`: "+ 1 localizada depois do cálculo".
  - Na revisão, a não lida mostra o campo de endereço vazio e o botão "Vai separada", que vira "Desfazer: vai separada".
  - Links `a[data-pdf]` com trava: sem `href`, `aria-disabled="true"`, com o motivo ao lado: "Resolva 3 intimações não lidas para imprimir" ou "A lista mudou: recalcule para imprimir". `refresh()` e `renderResult()` atualizam.
- [ ] **Step 6: Roteiro no navegador** com PDF fictício (gerador `pdf(...)` de `tests/test_stamp.py`): conta na tela; travado; "Vai separada" libera; desfazer trava; resolver depois do cálculo pede para recalcular; recalcular libera.
- [ ] **Step 7: Commit** — "Travar a impressão das rotas enquanto a conta das intimações não fecha"

### Task 4: Expiração por último uso

**Files:** Modify `app/jobs.py`, `app/config.py`, `app/main.py`, `app/static/app.js`, `README.md`, `LEIA-ME.txt`; Test `tests/test_jobs.py` (novo)

**Interfaces — Produces:** `Job.touched: float`; `jobs.BUSY = {"lendo", "geocodificando", "calculando"}`; `jobs.purge() -> None`; `jobs.sweep_forever(stop: threading.Event, every: float = 300) -> None`

- [ ] **Step 1: Testes que falham**

```python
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

def test_limpeza_sozinha_e_contagem_nao_renova(relogio):
    j = jobs.create(); j.state = "pronto"; relogio[0] += 9 * 3600; jobs.count()
    relogio[0] += 3601; jobs.purge(); assert jobs._JOBS == {}
```

- [ ] **Step 2:** Rodar `pytest -q tests/test_jobs.py`. Esperado: FAIL.
- [ ] **Step 3: Implementar.** Só `get` atualiza `touched`. `sweep_forever` roda numa thread daemon iniciada e parada por um `lifespan` novo, passado a `FastAPI(...)` em `app/main.py`. Padrão `JOB_TTL_MINUTES` = 600.
- [ ] **Step 4:** Rodar. Esperado: PASS.
- [ ] **Step 5: Textos.** Tela: "ou depois de 10 h sem uso". README (tabela "Arquivos apagados" e a nota de `JOB_TTL_MINUTES`) e LEIA-ME dizem o mesmo. `grep -rn "2 h" app/static README.md LEIA-ME.txt` não encontra mais o prazo antigo.
- [ ] **Step 6: Commit** — "Contar a expiração a partir do último uso"

### Task 5: Não carimbar sobre imagem ou desenho

**Files:** Create `app/pageink.py`; Modify `app/stamp.py`; Test `tests/test_pageink.py` (novo), `tests/test_stamp.py`

**Interfaces — Produces:**
- `pageink.boxes(page) -> list[tuple[float, float, float, float]] | None`: caixas (x0, y0, x1, y1) do que é visível e não é texto; `None` = não foi possível verificar
- `stamp.find_slot(page)` devolve `None` se `boxes` for `None` ou se alguma caixa tocar a área do número

- [ ] **Step 1: Testes que falham.** `com(extra: bytes)` devolve a página `AR` de `test_stamp.py` com operadores acrescentados ao conteúdo. A área livre fica em x 303–459, y 353–365.

```python
BARRAS = b" ".join(b"%d 350 2 30 re f" % x for x in range(380, 460, 4))

@pytest.mark.parametrize("extra", [
    b"0 g " + BARRAS,
    b"q 1 0 0 1 100 0 cm 0 g 280 350 2 30 re f Q",         # deslocada por cm
    b"0 G 1 w 380 355 m 440 355 l S",                       # linha cruzando a área
])
def test_desenho_na_area_impede_o_carimbo(extra):
    assert stamp.find_slot(com(extra)) is None

@pytest.mark.parametrize("extra", [
    b"0 G 1 w 20 340 560 120 re S",                         # moldura em volta
    b"1 g 300 345 200 40 re f",                             # fundo branco
    b"0 g 380 600 2 30 re f",                               # barras em outro lugar
    b"0 g 380 350 2 30 re n",                               # caminho não pintado
])
def test_moldura_fundo_branco_e_desenho_longe_nao_impedem(extra):
    assert stamp.find_slot(com(extra)) is not None

def test_imagem_na_area_impede_tambem_dentro_de_formulario():
    assert stamp.find_slot(com_imagem(380, 350, 60, 30)) is None
    assert stamp.find_slot(com_formulario_com_imagem(380, 350, 60, 30)) is None

def test_conteudo_que_nao_da_para_ler_impede(monkeypatch):
    monkeypatch.setattr(pageink, "ContentStream", _explode)
    assert stamp.find_slot(com(b"")) is None

def test_carimbo_preserva_imagem_e_operadores_originais():
    antes, depois = carimbada_com_barras_e_imagem_longe()
    a, d = operadores(antes), operadores(depois)            # listas de (operandos, operador) do ContentStream
    assert any(d[i:i + len(a)] == a for i in range(len(d) - len(a) + 1))
    assert bytes_das_imagens(antes) == bytes_das_imagens(depois)
```

- [ ] **Step 2:** Rodar. Esperado: FAIL.
- [ ] **Step 3: Implementar** com `pypdf.generic.ContentStream`. Acompanhar `q/Q/cm`; caminhos `re m l c v y h`; pintura `f F f* B B* b b* S s`; `n` descarta. Preenchimento: caixa de cada subcaminho. Traço: caixa de cada segmento, com a espessura. `Do`: imagem = quadrado unitário transformado; formulário = recursão com a `Matrix` dele, até 8 níveis. `BI` conta como imagem; `sh`, como a página toda. Só é invisível o branco explícito em `g`, `rg` ou `k`; cor desconhecida é visível. Recorte é ignorado, para errar do lado seguro. `find_slot` só chama `boxes` depois de achar um lugar livre de texto.
- [ ] **Step 4:** Rodar `tests/test_pageink.py tests/test_stamp.py`. Esperado: PASS.
- [ ] **Step 5: Conferir no PDF real, com o operador.** Num arquivo que ele indicar, fora do repositório, comparar só as contagens de `find_slot` antes e depois. Se cair, investigar antes de seguir: provavelmente é fundo ou moldura do modelo. Não registrar nome, endereço nem código.
- [ ] **Step 6: Commit** — "Não carimbar sobre imagem ou desenho"

**Fim do PR 1:** suíte completa, README (leitura, conta, trava), roteiro da Task 3 de novo.

---

# PR 2: código da rota, capa, "Quem leva?" e avisos

### Task 6: Código e contagem por rota

**Files:** Create `app/routecode.py`; Modify `app/main.py`, `app/stamp.py`, `app/static/app.js`; Test `tests/test_stamp.py`, `tests/test_routecode.py` (novo)

**Interfaces — Produces:**
- `routecode.code(i: int) -> str`: 0→A, 25→Z, 26→AA, 27→AB
- cada rota do resultado ganha `route: str`; saem `stamp` e `stamp_range`
- `_number(drivers)` preenche `route` pela posição na lista e `seq` = `n/total` da própria rota

- [ ] **Step 1: Testes que falham**

```python
def test_codigos():
    assert [routecode.code(i) for i in (0, 1, 25, 26, 27, 51, 52)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA"]
    assert len({routecode.code(i) for i in range(200)}) == 200

def test_codigo_nunca_e_abreviado():
    for room in range(10, 130):
        fit = stamp._fit("ROTA AB", "3/24", room)
        assert fit is None or fit[0] in ("ROTA AB  3/24", "3/24")
```

Em `tests/test_stamp.py`: `test_dois_entregadores_na_mesma_zona_nao_repetem_numero` vira `..._contam_cada_um_o_seu`, com cada rota de 1 a N, também depois de mover. O teste do PDF passa a esperar `ROTA A` e que nem "ANA" nem o nome da zona apareçam nos trechos com `/`. Teste novo em `tests/test_stamp.py`:

```python
def test_codigo_e_contagem_em_todo_tipo_de_rota(monkeypatch):
    res = _com_livre_zona_pe_e_sem_entregador(monkeypatch)
    assert [d["route"] for d in res["drivers"]] == ["A", "B", "C", "D"]
    for d in res["drivers"]:
        assert _seqs(d) == [f"{i}/{d['deliveries']}" for i in range(1, d["deliveries"] + 1)]
```

Substituir por `test_codigo_nunca_e_abreviado`: `test_nome_do_carimbo`, `test_nome_enorme_e_abreviado_e_o_numero_fica` e `test_rota_nao_se_repete_e_o_nome_nao_aparece_sem_ela`. A conta de CSV espera as colunas finais `numero;rota`.

- [ ] **Step 2:** Rodar os dois arquivos. Esperado: FAIL.
- [ ] **Step 3: Implementar.** `_fit` tenta o texto inteiro de 12 a 7 pt e depois só o número; sai o laço que abrevia. O CSV ganha `rota` como última coluna.
- [ ] **Step 4:** Rodar. Esperado: PASS.
- [ ] **Step 5: Tela.** `d.route` substitui o número em `plate`, no cartão, em `next-plate`, na legenda, em `num-pin` e em "Mover para…". Entra no título da folha ("Rota B — Ana"), na coluna "Linha" do resumo do dia (agora "Rota") e no início das duas mensagens (`*Rota B — Ana*`). "Envelopes" vira "Envelopes B 1–24". Em `startMove`, `renum` são só as duas rotas. Placas aceitam duas letras sem cortar.
- [ ] **Step 6: Roteiro no navegador:** a mesma letra na tela, no mapa, na legenda, na folha e no PDF.
- [ ] **Step 7: Commit** — "Identificar cada rota por um código no envelope e na tela"

### Task 7: Capa do maço

**Files:** Create `app/cover.py`; Modify `app/main.py`; Test `tests/test_cover.py` (novo), `tests/test_intimacoes.py`, `tests/test_multi_files.py`, `tests/test_fora.py`, `tests/test_stamp.py`

**Interfaces — Produces:**
- `cover.route_cover(route: str, courier: str, zone: str, deliveries: int, stops: int, calculated_at: str) -> list[PageObject]`: capa e verso em branco, A4
- `cover.divider(text: str) -> list[PageObject]`: folha separadora e verso; substitui `main._divider`
- cada rota ganha `courier: str` ("" quando ninguém foi definido); o resultado ganha `calculated_at` (ISO, até os minutos)

- [ ] **Step 1: Testes que falham**

```python
def test_capa_tem_os_dados_e_verso_em_branco():
    capa, verso = _textos(cover.route_cover("B", "Ana", "Norte", 24, 20, "2026-12-29T08:15"))
    for t in ("ROTA B", "Ana", "Norte", "24 entregas", "20 paradas", "29/12/2026 08:15"):
        assert t in capa
    assert verso == ""

def test_sem_nome_tem_linha_para_escrever():
    assert "Quem leva: ____" in _textos(cover.route_cover("C", "", "Sul", 1, 1, "2026-12-29T08:15"))[0]

def test_nome_longo_ou_com_caractere_fora_da_fonte_nao_quebra():
    cover.route_cover("B", "Ñandú 漢 " * 8, "Z" * 60, 1, 1, "2026-12-29T08:15")

def test_pdf_de_todas_tem_capa_antes_de_cada_rota_e_nenhum_devedor_nela(monkeypatch):
    paginas = _pdf_de_todas(monkeypatch, drivers=["Ana", "Bia"])
    capas = [i for i, t in enumerate(paginas) if t.startswith("ROTA ")]
    assert len(capas) == 2 and all(i % 2 == 0 for i in capas)
    assert not any("FULANA" in paginas[i] for i in capas)
```

- [ ] **Step 2:** Rodar. Esperado: FAIL.
- [ ] **Step 3: Implementar.** Helvetica e Helvetica-Bold do próprio leitor, `cp1252` com substituição, texto reduzido até caber na largura. Zona: `group`; senão "Centro (a pé)"; senão "Sem zona". Rota sem entregas não gera capa. A capa sai mesmo com `numerar=0`.
- [ ] **Step 4:** Atualizar nos quatro testes antigos as listas de páginas com a capa e o verso (595 de largura). Rodar os cinco arquivos. Esperado: PASS.
- [ ] **Step 5: Commit** — "Pôr capa com o nome de quem leva em cada maço"

### Task 8: "Quem leva?" em todas as rotas

**Files:** Modify `app/main.py`, `app/zonestore.py`, `app/static/{app,zones,km}.js`; Test `tests/test_zonas_partida.py`, `tests/test_km_api.py`, `tests/test_cover.py`

**Interfaces — Produces:**
- `POST /api/jobs/{id}/quem` aceita qualquer rota; nome vazio volta ao nome da lista ou, sem ele, a "sem entregador"
- `PedestrianIn.name: str` (até 60); `zonestore.SavedCentro(SavedStart)` com `name: str = ""`, usado em `SavedZones.centro`

- [ ] **Step 1: Testes que falham**

```python
def test_trocar_quem_leva_muda_nome_e_capa_mas_nao_o_envelope(monkeypatch):
    jid, antes = _calculada(monkeypatch, drivers=["Ana"])
    d = client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": "Bruno"}).json()
    assert (d["label"], d["courier"], d["route"]) == ("Bruno", "Bruno", antes["route"])
    assert _seqs(d) == _seqs(antes) and "Bruno" in _paginas(jid)[0]
    d = client.post(f"/api/jobs/{jid}/quem", json={"driver": 0, "name": ""}).json()
    assert d["label"] == "Ana" and not d["unassigned"]
```

Mais três: a troca sobrevive a mover uma parada; `_km_rows` registra "Bruno"; o entregador a pé com `pedestrian.name` sai com esse nome em `label`, na capa e no km e, sem nome, `courier == ""` e `label == pedestrian.LABEL`. O teste que hoje espera 400 para rota com entregador passa a esperar 200.

- [ ] **Step 2:** Rodar. Esperado: FAIL.
- [ ] **Step 3: Implementar.** `assignable` continua dizendo só "rota criada sem entregador". A rota a pé sem nome não fica `unassigned`, para o km seguir como hoje. O `rebuild` de `move` copia `route`, `courier`, `label`, `route_name` e `unassigned`.
- [ ] **Step 4:** Rodar. Esperado: PASS.
- [ ] **Step 5: Tela.**
  - `whoForm` em todas as rotas. O telefone do campo vem de `state.phones[d.label]`, não de `loadWho()[routeName(d)]`, para não mostrar o de outra pessoa depois de recalcular.
  - Só rotas `assignable` são reaplicadas ao recalcular.
  - Nome trocado e `own_start`: "O trajeto continua partindo da casa de Ana."
  - Depois de trocar: "Mudaram só a capa e a folha da rota B. Os envelopes continuam valendo."
  - Campo "Nome (opcional)" junto de "Um entregador a pé no Centro", salvo por `zSave`.
  - `kmOnResult`: se o dia foi registrado com outro resultado, "As rotas mudaram depois do registro: registre o dia de novo."
- [ ] **Step 6: Commit** — "Permitir trocar quem leva qualquer rota sem reimprimir envelopes"

### Task 9: Avisos de impressão e de cálculo desatualizado

**Files:** Modify `app/static/{app,zones,crew,risk}.js`, `app/static/index.html`

**Interfaces — Produces (JS):**
- `state.printed: string[]` (códigos de rota), em `sessionStorage` `distribuidor.impressas.v1`, com a mesma assinatura de `saveSent`
- `markPrinted(codes)`; `solveBody() -> object`, o corpo que `solve()` envia, extraído para função
- `calcSnapshot() -> string`: JSON de `solveBody()` e das zonas de risco; o do último cálculo fica em `sessionStorage` `distribuidor.calculo.v1`, por processamento
- `isStale() -> boolean`

- [ ] **Step 1: Impressão.** Clique em `a[data-pdf]` sem trava, "Imprimir lista completa" e "Imprimir todas" marcam as rotas; o resumo do dia não marca. A rota mostra "aberta para impressão".
- [ ] **Step 2: Recalcular.** `solveClick` pede confirmação se houver envio ou impressão: "Recalcular? 3 rotas já abertas para impressão", "Recalcular? 2 já receberam a rota atual" ou "Recalcular? 2 já receberam e 3 rotas já abertas para impressão". Recalcular e apagar limpam as marcas.
- [ ] **Step 3: Mover.** `commitMove` mantém as marcas das outras rotas e tira as das duas. Se estavam abertas: "Imprima de novo: rotas B e D."
- [ ] **Step 4: Desatualizado.** `updatePlan()` mostra "Você mudou a equipe, as zonas ou os ajustes: as rotas na tela são do cálculo anterior. Recalcule para valer." quando `isStale()`. Substitui a mensagem atual sobre ligar e desligar zonas. `zSave` e o salvamento das zonas de risco chamam `updatePlan()`.
- [ ] **Step 5: Roteiro no navegador:** abrir o PDF de uma rota, recarregar a página (a marca fica), mover uma parada dela (pede para reimprimir), recalcular (pede confirmação). Mudar e desfazer trânsito, equipe, contorno e zona de risco: o aviso aparece e some.
- [ ] **Step 6: Commit** — "Avisar sobre rotas já impressas e cálculo desatualizado"

**Fim do PR 2:** suíte completa, README e LEIA-ME (envelope, capa, "Quem leva?").

---

# PR 3: zonas de hoje, presença e divisão única

### Task 10: Otimizador com restrição de quem pode levar

**Files:** Modify `app/solver.py`; Test `tests/test_solver_restrito.py` (novo), `tests/test_balance_modes.py`

**Interfaces — Produces:** `solve(..., allowed: np.ndarray | None = None)`, booleana (paradas, entregadores), com ao menos um `True` por linha; senão `ValueError`

- [ ] **Step 1: Testes que falham.** `_mapa(zonas, resto)` gera pontos com semente fixa; `_ok(r, allowed)` confere que cada parada aparece uma vez e só em quem pode levá-la.

```python
def test_zona_protegida_e_zona_leve_recebe_restante():
    # 0: zona com 6 paradas; 1: sem zona; 60 paradas de restante
    r, allowed = _run(zonas={0: 6}, resto=60, k=2)
    assert _ok(r, allowed) and len(r.routes[0]) > 6

def test_zona_pesada_de_dois_nao_impede_o_equilibrio_dos_outros():
    # 0 e 1 dividem 160 paradas; 2, 3 e 4 dividem 60 de restante, 50 delas perto do 2
    r, allowed = _run(zonas={(0, 1): 160}, resto=60, k=5, perto_do=2)
    t = _tempos(r)
    assert _ok(r, allowed) and all(set(r.routes[v]) <= ZONA for v in (0, 1))
    assert max(t[2:]) / min(t[2:]) < 1.35

def test_sem_ninguem_livre_o_restante_vai_para_as_zonas():
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=30, k=2); assert _ok(r, allowed)

def test_equilibrio_zero():
    r, _ = _run(zonas={0: 10}, resto=30, k=2, balance=0.0); assert len(r.routes[0]) == 10
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=30, k=2, balance=0.0); assert _ok(r, allowed)

def test_parada_sem_ninguem_e_recusada():
    with pytest.raises(ValueError): _run_allowed(np.zeros((5, 2), dtype=bool))

def test_faixa_de_km_vale_quando_as_zonas_permitem():
    r, allowed = _run(zonas={0: 10, 1: 10}, resto=180, k=5, by="km", km_tolerance=0.15, balance=1.0)
    assert _ok(r, allowed) and _desvio_km(r) <= 0.18
```

Em `test_balance_modes.py`, com `balance=1.0`, `balance_by="km"`, `km_tolerance=0.15` e 5 entregadores saindo do mesmo ponto; `antes` usa os pesos atuais por `monkeypatch`:

| Cidade | km de cada rota | diferença de tempo | km total |
|---|---|---|---|
| `_data(200, 5, seed)` de `test_solver.py`, sementes 3 e 7 | até 15% da média | até 15% | até 1,02 × `antes` |
| `_uneven_city()` | sem exigência | até 20% | até 1,02 × `antes` |

Medido em 2026-12-29, com os pesos trocados só num script temporário (hoje → novo com desempate 0,2):

| Cidade | maior desvio de km | diferença de tempo | km total |
|---|---|---|---|
| semente 3 | 5% → 7% | 5% → 2% | 285,9 → 279,9 |
| semente 7 | 6% → 6% | 5% → 4% | 279,9 → 280,3 |
| desigual | 24% → 28% | 16% → 13% | 282,8 → 267,0 |

A cidade desigual não chega a ±15% nem com os pesos atuais. Por isso, não exigir a faixa nela.

- [ ] **Step 2:** Rodar os dois arquivos. Esperado: FAIL.
- [ ] **Step 3: Pesos.** `BAND_WEIGHTS = (6.0, 0.0, 1.0)` e `BAND_ADAPT_WEIGHTS = (0.25, 1.0, 1.0)` (corrigido depois: com 0,0 para entregas, a cidade desigual começava de uma divisão ruim); com `balance_by="stops"`, valem os atuais. Nova constante `KM_TIE_PEN = 0.2`, somada a `km_growth_pen` quando há faixa de km: desempata pelo menor km total.
- [ ] **Step 4: Solução inicial.** Extrair as etapas 1 e 2 de `solve` para `_sectors(idx, drivers, ...) -> dict[int, np.ndarray]`. Com `allowed=None`, uma chamada com tudo, como hoje. Com restrição: um grupo por conjunto igual de permitidos, cada um repartido entre os seus. O grupo "todos podem" vai para quem não está em nenhum conjunto restrito. Se não houver ninguém assim, cada parada vai para quem tem a partida ou uma parada já atribuída com menor tempo de deslocamento.
- [ ] **Step 5: Redistribuição.** `_rebalance(..., allowed=None)`: destino proibido vale infinito. Só é origem a rota com alguma parada que outra pessoa pode levar. Examinar as origens da mais carregada para a mais leve, em blocos de `max(3, k // 3)`; se o bloco não trouxer melhora, passar ao seguinte; parar só quando nenhuma origem melhorar.
- [ ] **Step 6:** Rodar os dois arquivos e `tests/test_solver.py`. Esperado: PASS.
- [ ] **Step 7: Commit** — "Aceitar no otimizador quem pode levar cada parada"

### Task 11: Zona ativa no arquivo

**Files:** Modify `app/zonestore.py`; Test `tests/test_zonas_partida.py`, `tests/test_zone_groups.py`

**Interfaces — Produces:** `SavedZone.active: bool = True`. `SavedZones` lido ou recebido com `use: false` fica com todas inativas e `use` verdadeiro.

- [ ] **Step 1: Testes que falham**

```python
@pytest.mark.parametrize("use, ativa", [(True, True), (False, False)])
def test_arquivo_antigo_converte_use(use, ativa):
    zonestore.PATH.write_text(json.dumps({"use": use, "zones": [ZONA_ANTIGA]}), encoding="utf-8")
    d = zonestore.load(); assert d.use is True and [z.active for z in d.zones] == [ativa]

def test_zona_desmarcada_continua_salva():
    client.put("/api/zonas", json={"zones": [{**ZONA_ANTIGA, "active": False}]})
    assert client.get("/api/zonas").json()["zones"][0]["active"] is False
```

- [ ] **Step 2:** Rodar e ver falhar. **Step 3:** Implementar com um validador em `SavedZones`. **Step 4:** Rodar e ver passar.
- [ ] **Step 5: Commit** — "Guardar quais zonas estão ativas"

### Task 12: Cálculo único no servidor

**Files:** Modify `app/main.py`; Test `tests/test_divisao_unica.py` (novo), `tests/test_zone_groups.py`, `tests/test_zonas_partida.py`, `tests/test_melhorias.py`

**Interfaces:**
- Consumes: `solve(..., allowed=)`, `route`
- Produces:
  - `ZoneIn.absent: bool = False`: tem nomes definidos, mas ninguém veio
  - por rota: `balanced: bool` (entrou na divisão única), `zone_deliveries: int`, `rest_deliveries: int`
  - no resultado: `out_of_band: list[str]`, com os códigos das rotas `balanced` fora da faixa de km

- [ ] **Step 1: Testes que falham.** Usar `_job_with`, `_solve` e `LESTE`, que já existem.

```python
def test_entrega_da_zona_nunca_sai_dela_e_a_leve_recebe_restante():
    res = _solve(_job_with(DUAS_NO_LESTE + TRINTA_FORA), [leste(drivers=[0])], drivers=[A, B])
    a, b = res["drivers"][:2]
    assert LESTE_CODES <= _codes(a) and not LESTE_CODES & _codes(b)
    assert a["zone_deliveries"] == 2 and a["rest_deliveries"] > 0 and a["balanced"] and b["balanced"]
    assert res["zones"][0]["deliveries"] == 2

def test_todos_da_zona_faltaram():
    res = _solve(jid, [leste(drivers=[], absent=True)], drivers=[A])
    assert _codes(res["drivers"][0]) == TODOS
    assert any("Leste" in w and "2 entregas" in w and "restante" in w for w in res["zone_warnings"])

def test_ausente_nao_bloqueia_com_exigir_mas_zona_sem_nomes_bloqueia():
    assert "drivers" in _solve(jid, [leste(drivers=[], absent=True)], drivers=[A], require_drivers=True)
    assert _solve(jid, [leste(drivers=[])], drivers=[A], require_drivers=True).status_code == 400

def test_zona_sem_nomes_continua_rota_propria():
    d = next(x for x in _solve(jid, [leste(drivers=[])], drivers=[A])["drivers"] if x["group"] == "Leste")
    assert d["unassigned"] and not d["balanced"]

```

| Teste | Confere |
|---|---|
| `test_ausente_sobreposta_passa_para_a_proxima_zona` | a parada comum às duas zonas sai na rota com `group` da segunda |
| `test_zona_a_pe_nao_recebe_restante` | a rota a pé tem `rest_deliveries == 0` e `balanced` falso |
| `test_zona_a_pe_ausente_vai_para_moto` | as entregas dela saem em rota de `mode == "moto"` |
| `test_sem_moto_presente_vira_fora_das_zonas` | uma rota `leftover` leva todo o restante |
| `test_mover_atualiza_zona_e_restante` | uma parada da zona vai para B: `zones[0]["deliveries"]` continua 2, `zone_deliveries` de B é 0 e `rest_deliveries` de B sobe |
| `test_zona_pesada_avisa` | zona com um entregador e 20 entregas, B com 3 fora: há `warning` na zona |

- [ ] **Step 2:** Rodar. Esperado: FAIL.
- [ ] **Step 3: Implementar em `_run_solve`.**
  - `_zone_specs` valida e retira as zonas `absent` antes de `_zone_labels`, para a sobreposição cair na zona seguinte. O aviso conta as entregas dentro do contorno que ficaram no restante.
  - Uma chamada de `solve` com o restante e as zonas de moto com presentes, e com todas as motos presentes. `allowed`: linha de zona = só os dela; linha de restante = todas.
  - Zonas a pé, Centro e zonas sem nomes seguem em chamadas próprias, como hoje.
  - Partida: casa, ponto da zona, ponto padrão, definida antes da chamada.
  - `zone_deliveries`: entregas cujo rótulo é a zona da própria rota. As outras contam em `rest_deliveries`.
  - "Zona pesada": rota mais longa da zona acima de 1,3 vez a média das outras rotas `balanced` com entregas.
  - `move` recalcula `zone_deliveries`, `rest_deliveries` e `out_of_band`. `zones[].deliveries` conta pelo rótulo, então não muda.
  - Erro de "Exigir entregador" para restante só sem nenhuma moto presente.
- [ ] **Step 4:** Rodar os quatro arquivos. Em testes antigos, trocar a premissa "quem está em zona não recebe de fora" por "a zona não perde entregas". Esperado: PASS.
- [ ] **Step 5: Commit** — "Dividir zonas e restante num cálculo só"

### Task 13: Tela de zonas de hoje e presença

**Files:** Modify `app/static/{index.html,zones.js,crew.js,app.js,style.css}`

**Interfaces — Produces (JS):**
- `presentDrivers()`: `parseDrivers()` sem os ausentes; ausência em `sessionStorage` `distribuidor.ausentes.v1` = `{job, keys}`, com chaves de `crewKey`
- `zActive()`: zonas com `active !== false`. `Z.use` deixa de existir
- `zonesPayload()`: só as ativas, com `drivers` = posições em `presentDrivers()` e `absent` = tem nomes e nenhum presente. Nomes comparados por `crewKey`

- [ ] **Step 1: Zonas de hoje.** Trocar os dois botões de rádio pela lista da spec, com "Todas" e "Nenhuma". Cada linha usa `zCount`. Desmarcada: "vão para o restante". Todos ausentes: "ninguém veio: vão para o restante". Os cartões de edição continuam para todas.
- [ ] **Step 2: Quem veio hoje.** Renomear "Saída de hoje"; acrescentar presença, zona ativa e "Todos presentes". "Sai de casa" fica desabilitado para ausentes. Lista nova: todos presentes. Recarregar a página: mantém.
- [ ] **Step 3: Consumidores.** `solveBody`, `zSplit`, `zSides`, `updatePlan`, `zSummary` e `zonesAlone` usam presentes e ativas. `zonesIncomplete` cita só zona ativa sem nenhum nome. Sem presentes e sem zona ativa sem nomes: "Marque ao menos um entregador presente." e botão desabilitado.
- [ ] **Step 4: Restante.** "Restante: 71 entregas, entre Diego e quem tiver folga"; sem ninguém livre, "entre quem tiver folga nas zonas"; sem moto, o aviso atual de rota só.
- [ ] **Step 5: Roteiro no navegador:** desmarcar uma zona; marcar ausente quem é único na zona; recarregar; enviar outra lista (todos presentes); nomes "José" na lista e "JOSE" na zona contam como a mesma pessoa; o mesmo nome em duas linhas fica presente ou ausente nas duas; `zonas.json` antigo com `use: false` abre com tudo desmarcado.
- [ ] **Step 6: Commit** — "Escolher as zonas do dia e quem veio"

### Task 14: Resultado, medição e documentação

**Files:** Create `scripts/measure_split.py`; Modify `app/static/app.js`, `app/static/index.html`, `README.md`, `LEIA-ME.txt`, `docs/release-notes.md`

- [ ] **Step 1: Resultado.** `eq` passa a ser `drivers.filter((d) => d.balanced)`, em `renderResult`, `summarySheet` e `startMove`. O veredito usa o pior entre tempo e, fora da faixa, km; entregas aparecem só como informação. Zona: "18 da zona + 12 do restante". `out_of_band`: "Rotas B e D ficaram fora da faixa de km: as zonas delas não permitem dividir mais."
- [ ] **Step 2: Textos das predefinições.** "Carga parecida": "Km até ±15% da média e tempo parecido; o número de entregas pode variar." "Menos km no total": "Agrupa por proximidade; km até ±30% da média." Rever `BY_HELP` e `km-tol-help`, que hoje dizem que entregas são igualadas.
- [ ] **Step 3: Medição.** `scripts/measure_split.py`: 1500 entregas fictícias com semente fixa, 11 motos e 3 zonas, pela API com `TestClient`, no pacote de mapa local se houver. Imprime tempo total, km total, faixa de km e de tempo por rota. Rodar uma vez em `main` (num worktree) e uma no branch, uma de cada vez, para uma não atrapalhar a outra. Meta: até 60 s. Acima disso, investigar antes do PR. Anotar os números no README.
- [ ] **Step 4: Documentação.** README: seções "Zonas por entregador", numeração e tabela de decisões. LEIA-ME e notas da versão: o que muda no dia a dia.
- [ ] **Step 5: Roteiro completo no navegador:** PDF fictício com uma não lida e uma repetida → resolver → zonas e presença → calcular → trocar quem leva → imprimir → mover → recalcular.
- [ ] **Step 6:** Suíte completa e `scripts/smoke_exe.py` sobre o executável gerado. Esperado: PASS.
- [ ] **Step 7: Com o operador:** imprimir uma intimação em 100% e conferir código, número e leitura do código de barras no envelope.
- [ ] **Step 8: Commit** — "Mostrar a divisão única no resultado e documentar"
