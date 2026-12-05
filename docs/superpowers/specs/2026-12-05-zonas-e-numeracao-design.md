# Zonas sem entregador, partida por zona, lados par/ímpar e numeração dos envelopes

Data: 2026-12-05. Situação: aprovado em 2026-12-05.

## Intenção

Separar as entregas por zona antes de saber quem vai levar, respeitar o lado da rua nas divisas, partir de um
ponto escolhido em cada zona e deixar o entregador ver, pela janela do envelope, a posição dele no maço (3/24).

**Deu certo se:** o operador calcula as rotas só com zonas, confere as ruas na divisa, imprime o PDF de cada
zona já numerado na ordem do trajeto, e nenhum texto original da intimação fica coberto.

**Não pode acontecer:** número carimbado sobre texto ou fora da janela; uma rua dividida errado sem que a tela
avise que a posição era estimada; mudança no resultado de quem não usa as opções novas, salvo o fim das rotas a pé.

**Fora do escopo:** atribuir entregador a uma rota depois de calculada; situação da entrega (entregue/não
entregue); dados de endereços do IBGE no pacote de mapa; carimbo em listas que não são PDF de intimações.

## 1. Zonas sem entregador

- Checkbox **"Exigir entregador em todas as zonas"**, desmarcado por padrão. Marcado: como hoje, o cálculo é
  bloqueado enquanto houver zona sem entregador ou entrega sem quem a leve.
- Desmarcado: cada zona com entregas e sem entregador vira **uma rota**, com o nome da zona, ordenada, com PDF,
  impressão, links e mensagem como as demais. Zona sem entregas não gera rota (aviso no resumo).
- Entregas fora de qualquer zona vão para os entregadores livres; sem nenhum livre, saem numa rota **"Fora das
  zonas"** (moto).
- A lista de entregadores pode ficar vazia.
- Essas rotas ficam marcadas "sem entregador", entram no resumo na lista das fora do equilíbrio e participam de
  "Mover para…" quando são de moto.
- O limite de zonas por cálculo sobe de 12 para 40.

## 2. Partida e chegada

| Rota | Partida | Chegada |
|---|---|---|
| Moto | casa do entregador; senão o ponto da zona; senão Mostardeiro | Mostardeiro (o ponto de chegada configurado) |
| A pé (Centro ou zona a pé) | ponto escolhido; senão o padrão de hoje | **última entrega** |

- O Centro continua sempre a pé.
- Rota a pé deixa de somar a volta no tempo, nos km, nos links do Maps, no mapa, na impressão e no CSV.
- No otimizador: caminho aberto (custo e distância de qualquer parada até o fim = 0 na matriz de pedestre).
- **Seletor do ponto de partida** em cada zona e no Centro: lista com os endereços do dia que caem dentro da
  zona, mais a opção de digitar outro endereço ou colar coordenadas. Salva-se o texto e a posição escolhidos em
  `data/zonas.json`. Isso passa a guardar nesse arquivo um endereço escolhido pelo operador (sem nome nem
  código); o texto de ajuda e o README dizem isso.
- Ponto salvo que não está na lista de hoje continua valendo e aparece como "ponto salvo".
- Na zona sem entregador: moto parte do ponto da zona, senão da Mostardeiro.

## 3. Lados par e ímpar nas divisas

- Checkbox **"Separar lados par e ímpar nas divisas"**, desmarcado por padrão, e uma **margem em metros** por
  zona desenhada (padrão 60 m, 0 a 200).
- Candidatas: paradas com número a até a margem do contorno de uma zona desenhada. A zona a pé do Centro não
  entra: a regra dela continua vindo primeiro, e nenhuma entrega sai dela por paridade.
- Grupo: mesma rua (chave normalizada), mesma paridade e mesma divisa (o par de destinos possíveis: duas zonas,
  ou zona e "fora das zonas"). Assim uma avenida longa que cruza várias divisas gera grupos separados.
- Destino proposto: o que fica mais "para dentro", pela média da distância com sinal (negativa dentro) das
  posições confiáveis do grupo; sem nenhuma confiável, de todas. Empate: a zona de cima na lista.
- Só as paradas da faixa de margem mudam de destino; o resto da rua segue o polígono.
- **Conferência:** lista "Ruas na divisa" com rua, lado (par/ímpar), quantas entregas, destino proposto, um
  seletor para trocar e o aviso **"posição estimada"** quando nenhuma entrega do grupo tem referência do mesmo
  lado no mapa. A lista aparece antes de calcular e se atualiza quando as zonas mudam.
- A troca feita pelo operador é salva em `data/zonas.json` como rua + paridade + par de destinos → destino, e
  vale nos próximos dias. "Voltar ao automático" apaga. Regra que cita zona que não existe mais é ignorada.
- **Localizador offline:** a estimativa de um número passa a usar primeiro os vizinhos da mesma paridade; cada
  resultado informa se a referência foi o próprio número, o mesmo lado ou estimativa. Com outros localizadores,
  "estimada" significa resultado aproximado.
- Medido em 2026-12-05 (207 endereços de um PDF real, mapa 2026.11.14): 32 com número exato, 75 com vizinho do
  mesmo lado, 100 sem referência de lado. Por isso a conferência é parte da função.

## 4. Numeração no envelope (PDF de intimações)

- Opção **"Numerar os envelopes"**, ligada por padrão quando a lista veio de PDF de intimações.
- Texto: `NOME  3/24`. NOME é o nome da zona; "CENTRO" na rota do Centro; o nome do entregador nas rotas livres.
- N/total **por rota**, na ordem de visita. Zona com um entregador (ou nenhum): o total é o da zona. Com dois ou
  mais, cada um numera o próprio maço. Cada intimação tem o seu número, mesmo no mesmo endereço.
- Onde: 2ª página (a do aviso de recebimento), no bloco do destinatário impresso de cabeça para baixo, **na
  linha do rótulo DESTINATÁRIO, à direita dele na leitura**, girado 180°. No PDF medido: rótulo em y≈361,5,
  x de 543 para a esquerda; espaço livre aproximado x 356–475.
- A posição é calculada em cada intimação a partir do rótulo e das linhas do próprio bloco; o texto encolhe (de
  12 a 7 pt, nome da zona abreviado) para caber na largura do bloco sem tocar outro texto.
- Intimação em que o bloco não é achado, ou não há espaço: **não é carimbada**, e a tela diz quantas e quais
  páginas.
- Só as páginas geradas pelo app recebem o número; o arquivo enviado não é alterado. Mover uma parada
  renumera, porque o carimbo é feito na hora de gerar o PDF.
- O mesmo N/total aparece na tela, na rota impressa e no CSV (também em listas sem PDF).
- Sem dependência nova: sobreposição feita com `pypdf` e a fonte padrão Helvetica-Bold.
- Antes de entregar: conferir as 207 intimações do PDF de teste por contagem (carimbadas, sem colisão) e o
  operador imprimir uma e conferir no envelope. Nenhum dado real entra no repositório.

## Abordagens consideradas

**Zona sem entregador:** (a) uma rota por zona: pronta para entregar a alguém e numerável; (b) várias rotas por
zona, informando a quantidade: mais flexível, mais um campo; (c) só agrupar, sem ordem: a numeração não seguiria
o trajeto. **Escolhida: (a).**

**Lados par/ímpar:** (a) só automático: sem trabalho, mas erra calado nas ruas sem número no mapa; (b) automático
com conferência; (c) só regra manual: exata e trabalhosa. **Escolhida: (b).**

**Rota a pé:** terminar na Mostardeiro; só motos na Mostardeiro com a pé voltando ao início; a pé acabando na
última entrega. **Escolhida: a última** (o entregador vai e volta de ônibus).

## Decisões minhas (confira)

1. Margem padrão de 60 m (mediana de 31 m entre lados nas 115 ruas mensuráveis).
2. As duas opções novas vêm desmarcadas; a numeração vem ligada.
3. Numeração por rota quando a zona tem dois ou mais entregadores.
4. Rotas livres também são numeradas, com o nome do entregador.
5. Rota "Fora das zonas" quando não há entregador livre.
6. O fim das rotas a pé muda para todos, sem opção de voltar ao comportamento antigo.

## Ordem de entrega

Três PRs, cada um utilizável sozinho: (1) zonas sem entregador e partida/chegada; (2) lados par/ímpar com
conferência; (3) numeração no envelope.

## Testes

Cada parte com testes automáticos usando dados fictícios no mesmo leiaute; conferência no navegador em 360 e
1280 px; suíte completa antes de cada PR.

## A cargo de quem constrói

Nomes de campos e endpoints, desenho das telas dentro do visual atual, textos de ajuda.
