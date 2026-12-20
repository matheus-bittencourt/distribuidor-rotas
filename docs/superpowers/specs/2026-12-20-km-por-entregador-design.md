# Entregadores cadastrados, saída de casa e relatório de km: desenho

Data: 2026-12-20. Estado: aguardando aprovação do operador.

## Intenção

O operador quer acompanhar quantos km cada entregador roda ao longo dos dias e poder escolher, a cada roteiro, se
cada um sai de casa ou se todos saem do mesmo ponto. Hoje o endereço de casa só existe como texto digitado na lista do
dia ("Nome; endereço") e nada do resultado fica guardado de um dia para o outro, então não há como comparar.

São três pedidos, um só desenho:

1. **Cadastro** de entregadores com o endereço de casa, guardado no pen drive.
2. **Saída do dia**: por entregador, "sai de casa" ou "sai do ponto padrão", mais atalhos "todos de casa" e "todos do
   ponto".
3. **Relatório de km** por entregador, com o km planejado pelo app, registrado dia a dia.

## Objetivos

- Cadastrar uma vez o endereço de casa de cada entregador e não digitar de novo.
- Trocar a saída de um entregador, ou de todos, em um clique, sem editar linhas de texto.
- Guardar o km de cada dia por entregador e mostrar total, média e comparação entre sair de casa e sair do ponto.
- Tudo em arquivos ao lado do executável (`data/`), como as zonas, acompanhando o pen drive.

## Fora do escopo

- **Km real** (hodômetro, GPS): o relatório usa só o km planejado pelo app. Decisão do operador.
- Telefone no cadastro: continua só no navegador, como hoje.
- Registro automático a cada cálculo.
- Nome de cliente, CPF ou código de rastreio nos arquivos novos. Só entregador, data e números.

## Anti-objetivos

- O relatório não pode misturar km estimado em linha reta com km pelas ruas sem avisar.
- "Apagar dados da sessão" não apaga cadastro nem histórico (são escolhas do operador, como a memória de endereços),
  mas deve existir "Esquecer" para cada um.
- Nenhum dado pessoal (endereço de casa, nomes) entra no repositório, em teste ou em exemplo.

## Restrições

- Backend FastAPI em `app/main.py`; interface em JS puro (`app/static/app.js`, `index.html`, `style.css`). Texto da
  interface em português.
- Arquivos em `base_dir() / "data"`, com o mesmo modelo de `app/zonestore.py`: pydantic, trava (`threading.Lock`),
  gravação segura. `data/` já está no `.gitignore`.
- O backend de cálculo (`SolveIn`, `DriverIn.start`) não muda: "sai de casa" é uma saída preenchida, "sai do ponto" é
  uma saída vazia. A mudança é toda em quem monta o pedido.
- Testes em `tests/`, com nomes e endereços sorteados, nunca reais.
- Dados pessoais, então o aviso de privacidade do README ganha um parágrafo.

## Abordagens consideradas

1. **Arquivos no pen drive** (`data/entregadores.json`, `data/km.json`). Acompanha o pen drive; segue o padrão das
   zonas. Escolhida pelo operador.
2. Tudo no navegador (localStorage). Mais simples, mas o histórico fica preso a um navegador e se perde ao trocar de
   computador, o que desfaz o objetivo do relatório. Descartada.
3. Dentro da caixa de texto, estendendo a linha "Nome; endereço". Não resolve histórico e continua exigindo edição de
   texto para trocar a saída. Descartada.

## O desenho

### 1. Cadastro de entregadores

- Arquivo `data/entregadores.json`: lista de `{nome, casa (texto), casa_lat, casa_lon}`. Nome único, sem diferença de
  caixa e acento. Máximo 100 entregadores.
- No passo 2, um painel recolhido "Entregadores cadastrados": nome, endereço de casa, botão "Salvar". Ao salvar, o
  servidor localiza o endereço com o mesmo geocodificador do cálculo e mostra o resultado ("achado", "aproximado" ou
  "não achado"); quem tem endereço não achado fica cadastrado sem posição, com aviso, e **não** pode sair de casa até
  corrigir. Cada linha tem "Remover"; o painel tem "Esquecer todos".
- A caixa "Entregadores, um por linha" continua sendo **quem trabalha hoje**. Nome na caixa que bate com um
  cadastrado ganha o endereço de casa do cadastro. Linha com endereço digitado manda sobre o cadastro.
- Rota sem entregador definido ("Quem leva?") continua como hoje; o nome escolhido ali também vale para o registro de
  km.

### 2. Saída do dia

- Abaixo da lista de entregadores, uma linha por entregador de hoje: nome e uma chave **"Sai de casa"**, ativa só
  para quem tem cadastro com posição. Padrão: desligada, ou seja, sai do ponto padrão, como hoje.
- Atalhos: **"Todos de casa"** (liga em todos que podem) e **"Todos do ponto"** (desliga todos).
- Ao calcular, quem está com a chave ligada manda a posição de casa como saída; os demais mandam saída vazia (ponto
  padrão). A chegada continua no ponto de chegada para todos.
- A escolha de cada um é lembrada com a lista, nas preferências do navegador, e não vai para o cadastro.
- O resumo do plano diz quantos saem de casa ("2 saem de casa, 3 do ponto padrão"). Isso já existe em
  `updatePlan` e passa a usar a chave em vez de só olhar o texto.
- Zona com ponto de partida próprio continua valendo para quem não tem saída própria, como hoje (`own_start`).

### 3. Relatório de km

- Botão **"Registrar o dia"** nos resultados. Grava em `data/km.json` uma linha por entregador com rota: data, nome
  (o do cadastro, ou o digitado), km, entregas, paradas, de onde saiu (`casa`, `ponto` ou `a pé`) e como foi calculado
  (`ruas` ou `estimativa`).
- Registrar de novo na mesma data **substitui** o registro daquele dia. O botão mostra "Registrado em dd/mm às hh:mm"
  depois de gravar, e "Atualizar registro" se o resultado mudar.
- Rota sem entregador atribuído não entra no registro, e o aviso diz quantas ficaram de fora.
- Painel **"Relatório de km"**, recolhido, com período (7 dias, 30 dias, mês atual, tudo). Por entregador: dias,
  km total, média por dia, entregas, km por entrega e, separados, a média de km nos dias que saiu de casa e nos que
  saiu do ponto. Linha de total. Registros com `estimativa` aparecem marcados, e o total diz quantos dias são
  estimados.
- Download **"Baixar planilha (CSV)"** do período: `;` como separador, UTF-8 com BOM, igual a `export.csv`.
- "Remover este dia" por data e "Esquecer o histórico" (com confirmação, como as ações destrutivas existentes).

### Dados e API

- `GET/PUT /api/entregadores` e `POST /api/entregadores/localizar` (localiza um endereço de casa).
- `GET /api/km?de=&ate=`, `POST /api/jobs/{id}/km` (registra o dia a partir do último cálculo), `DELETE /api/km/{data}`,
  `DELETE /api/km`, `GET /api/km.csv?de=&ate=`.
- `app/driverstore.py` e `app/kmlog.py` novos, no molde de `zonestore.py`/`riskzones.py`. A leitura do resultado
  para o registro usa o que o cálculo já devolve por entregador (`label`, `km`, `deliveries`, `count`, `mode`).

## O que fica a critério de quem constrói

- Nomes de campos, formato exato das telas e dos textos, desde que sigam o vocabulário do app.
- Onde o registro lê o resultado: no servidor, guardando o último resultado do job, ou no cliente, enviando os números.
  O cliente já tem o nome final de cada rota depois de "Quem leva?".
- Como reaproveitar o geocodificador de `_resolve` para localizar o endereço de casa.

## Escolhas do desenho a conferir

- "Perfil" foi lido como o entregador (a pessoa). A rota a pé do Centro entra como linha própria.
- Registro manual, uma data por vez, com substituição.
- A escolha "sai de casa" é por dia e fica nas preferências do navegador, não no cadastro.
- Telefone fica fora do cadastro.

## Como saber que deu certo

- Cadastrar dois entregadores, escalar três pessoas (duas cadastradas), marcar uma "Sai de casa", calcular: a rota dela
  começa no endereço de casa e as outras no ponto padrão. "Todos do ponto" devolve tudo ao ponto padrão.
- Registrar o dia, recarregar, registrar de novo: um só registro por entregador naquela data.
- O relatório soma certo, separa casa e ponto, marca estimativas, e o CSV abre com acento correto no Excel.
- Reiniciar o app e trocar de computador com o pen drive mantém cadastro e histórico.
- Nenhum arquivo do repositório contém endereço ou nome reais.
