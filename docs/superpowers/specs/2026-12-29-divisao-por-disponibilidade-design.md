# Zonas do dia, presença, divisão do restante, código da rota no envelope e intimações não lidas

Data: 2026-12-29. Situação: documento aprovado. Aprovadas em 2026-12-29: a abordagem, as regras da
seção 3 e as seis definições tiradas do confronto com o resumo da conversa do operador (seção 9).

## Intenção

Escolher, a cada dia, quais zonas salvas valem e quem veio trabalhar. As entregas das zonas ativas ficam com os
entregadores delas; o restante é dividido entre todos os que têm folga, inclusive quem está numa zona leve. No
envelope sai o código da rota com o número; o nome de quem leva fica na capa do maço e na folha de rota, porque outra
pessoa pode assumir a rota. E nenhuma intimação do PDF pode sumir sem aviso.

**Deu certo se:** num dia com falta de gente ou zona fraca, o operador marca zonas e presentes, calcula uma vez e
recebe uma rota por pessoa, com km e tempo parecidos; trocar quem leva não exige reimprimir envelopes; e a tela fecha a conta das
intimações recebidas.

**Não pode acontecer:**

- entrega de zona ativa sair para alguém de fora dela por decisão do cálculo;
- ausente receber rota, ou presente ficar de fora por esquecimento de um dia anterior;
- número repetido no maço de uma rota, ou duas rotas com o mesmo código;
- página do PDF enviado que não aparece em lugar nenhum, ou que sai no maço de outra intimação;
- carimbo sobre texto, imagem ou código de barras, ou fora da janela. O código de barras nunca é alterado.

**Fora do escopo:** limite de entregas ou de horas por pessoa; ajuda a zona pesada; registro em disco de quem levou
cada intimação (depende do DPO e de saber qual código o sistema de baixa lê); interface em abas (especificação própria,
depois destes PRs); lado da rua no trajeto e comparação com a "ZONA KK" do AR (pedem um dia real de dados); lista para conferir os endereços lembrados; aviso sobre "Ajustar à página"; repetidas entre sessões diferentes; OCR.

## 1. Zonas de hoje

- O par "Usar as zonas salvas / Sem zonas" dá lugar à lista **"Zonas de hoje"**: uma caixa por zona, com nome, número
  de entregas do dia e quem atende, mais "Todas" e "Nenhuma". Aparece quando há zona salva.
- Zona desmarcada continua salva e editável, mas não entra no cálculo, na prévia, na conferência das divisas nem na
  exigência de entregador. As entregas e os entregadores dela vão para o restante.
- Se uma entrega também está em outra zona ativa, vale a próxima da lista que a contém, como se a desmarcada não
  existisse.
- A escolha fica em `data/zonas.json`, num campo por zona (ativa por padrão). Arquivo antigo com `use: false` abre com
  todas as zonas desmarcadas; com `use: true`, todas marcadas. Depois disso, `use` deixa de ser usado.
- Trocas salvas em "Ruas na divisa" que citam zona desmarcada ficam guardadas e não valem naquele dia.
- A zona a pé do Centro continua com a caixa própria e vem sempre primeiro.

## 2. Quem veio hoje

- A lista "Saída de hoje" passa a se chamar **"Quem veio hoje"**. Cada linha tem a caixa de presença, o nome, a zona
  ativa da pessoa (ou "sem zona") e "Sai de casa", desabilitada para ausentes. Há "Todos presentes".
- Todos começam presentes a cada lista enviada. A marcação sobrevive a recarregar a página durante a mesma lista (fica
  no navegador, ligada ao processamento) e não é guardada para outro dia.
- A comparação de nomes usa a mesma chave do cadastro (sem acento, caixa ou espaço extra).
- Só os presentes são enviados ao cálculo. Contagens, prévia e o texto do plano consideram só os presentes.
- O entregador a pé do Centro não entra nesta lista: a caixa dele já diz se ele veio.
- Sem nenhum presente, o cálculo só roda se houver zona ativa sem ninguém definido (seção 3, regra 2); senão a tela
  pede para marcar ao menos um.

## 3. Divisão única com zonas protegidas

### Regras aprovadas

1. **Zona pesada não recebe ajuda.** As entregas de uma zona ativa ficam só com os entregadores dela. Se a carga ficar
   muito acima da média, há aviso.
2. **Todos da zona faltaram:** as entregas vão para o restante, com aviso que diz o nome da zona e quantas entregas.
   Zona em que nunca se definiu ninguém continua virando uma rota própria.
3. **Rotas a pé** (Centro e zonas a pé) ficam fora da divisão do restante e não recebem nada dele. Zona a pé com todos
   ausentes também passa para o restante, que é de moto.
4. **A escolha de zonas fica salva; a de presentes, não.**
5. **A numeração é por rota**, com o código dela no envelope (seção 4). Substitui a contagem por pessoa.

### Quem pode levar o quê

| Entrega | Pode ir para |
|---|---|
| Dentro da zona a pé do Centro (com a caixa marcada) | só o entregador a pé |
| Zona de moto ativa, com presentes | só os presentes dessa zona |
| Zona a pé ativa, com presentes | só os presentes dessa zona, em cálculo separado, como hoje |
| Zona ativa em que ninguém foi definido | rota própria sem entregador, em cálculo separado, como hoje |
| Restante: fora das zonas, zona desmarcada, zona com todos ausentes | qualquer moto presente, com ou sem zona |

- Sem nenhuma moto presente, o restante vira a rota "Fora das zonas", como hoje.
- Zona que tem nomes definidos, mas nenhum deles na lista do dia, conta como "todos faltaram". Zona sem nenhum nome é
  a que "nunca teve ninguém".
- "Exigir entregador em todas as zonas" bloqueia só zona ativa sem nenhum nome definido, e restante sem nenhuma moto
  presente. Zona com todos ausentes não bloqueia.
- "Mover para…" continua livre: à mão, o operador pode tirar entrega de uma zona.

### Cálculo

- As zonas de moto com presentes e o restante são resolvidos **juntos**, numa chamada só, com todas as motos presentes.
  Cada parada tem a lista de quem pode levá-la.
- O equilíbrio passa a valer para todas essas motos, não só para as livres. "Quem tem folga" é resultado dele, não um
  limite novo.
- **O que se iguala em "Carga parecida":** km até ±15% da média e tempo parecido. O **número de entregas deixa de pesar**:
  ele já aparece no tempo parado. "Menos km no total" também deixa de igualar entregas e mantém a faixa de ±30%. No modo
  personalizado, igualar por "Quantidade de paradas" continua disponível.
- Entre divisões com equilíbrio equivalente, vence a de menor km total.
- Zona protegida pode impedir a faixa de km. Nesse caso o cálculo termina assim mesmo e a tela diz quais rotas ficaram
  fora dela.
- Partida: casa; senão o ponto da zona; senão o ponto padrão. Quem está em zona parte do ponto dela mesmo levando
  restante. Chegada igual à de hoje.
- Com "Quanto igualar" em 0%, não há redistribuição: o restante fica com quem não tem zona ativa ou, se não houver
  ninguém assim, vai por proximidade para as motos presentes.
- Sem zonas ativas de moto com presentes, o cálculo segue o caminho de hoje, com o novo peso das entregas.

**Cuidado conhecido:** a redistribuição atual (`_rebalance`) só procura mudanças a partir das rotas mais carregadas. Se
elas forem de zonas protegidas, nada pode sair delas e a busca pararia cedo demais. A escolha da rota de origem precisa
considerar só quem tem parada que pode ir para outra pessoa.

### Tela e resultado

- Antes de calcular: "Restante: 71 entregas, entre Diego e quem tiver folga", com a prévia por zona que já existe.
- Cada rota de zona diz quantas entregas são da zona e quantas são do restante ("18 da zona + 12 do restante").
- As faixas e o veredito passam a valer para todas as motos da divisão única, e o veredito olha km e tempo; o número de
  entregas é só informativo. Continuam à parte só as rotas a pé e as
  sem entregador.
- A linha de cada zona conta só as entregas da zona, também depois de "Mover para…".
- Aviso de zona pesada: rota mais longa da zona acima de 1,3 vez a média das outras motos da divisão única (o limite de
  hoje, com outra base).

```
Zonas de hoje                           [Todas] [Nenhuma]
 [x] Norte     42 entregas · Ana, Bruno
 [x] Sul       18 entregas · Carla
 [ ] Leste     25 entregas → vão para o restante

Quem veio hoje                          [Todos presentes]
 [x] Ana      Norte        [ ] Sai de casa
 [ ] Bruno    ausente
 [x] Carla    Sul          [x] Sai de casa
 [x] Diego    sem zona     [ ] Sai de casa

Restante: 71 entregas, entre Diego e quem tiver folga
```

## 4. Código da rota no envelope, nome na capa

- **Envelope:** `ROTA B 3/24`. Sem nome de pessoa e sem nome de zona, em todas as rotas, inclusive a pé e sem entregador.
- **Código:** letras na ordem das rotas na tela (A a Z, depois AA, AB…). O mesmo código substitui o número colorido de
  cada rota na tela, no mapa, na folha de rota, no resumo do dia, nas mensagens e no CSV, para haver um identificador só.
- **Contagem por rota**, de 1 ao total dela, na ordem de visita. Dois entregadores da mesma zona deixam de dividir uma
  contagem.
- **Capa do maço:** no PDF das intimações, cada rota começa com uma folha com código, nome de quem leva (ou uma linha em
  branco para escrever), zona, entregas, paradas, data e hora do cálculo. Sem dados de devedores. A capa tem o verso em
  branco, para não desalinhar as intimações na impressão frente e verso. A folha separadora do PDF de fora segue a mesma
  regra.
- **"Quem leva?" em todas as rotas**, já preenchido com o nome da lista. Trocar o nome muda a tela, a capa, a folha de
  rota, a mensagem e o próximo registro de km, sem recalcular. O envelope não muda.
  - O trajeto continua o calculado. Se ele parte da casa de quem estava na lista, a tela avisa.
  - A troca vale para aquele cálculo. Nas rotas sem entregador, o nome continua reaplicado ao recalcular, como hoje.
  - Se o dia já estava registrado no relatório de km, a tela pede para registrar de novo.
- **Entregador a pé do Centro:** campo de nome opcional junto da caixa dele, salvo com a partida em `data/zonas.json`.
- **Posição do carimbo:** a mesma de hoje, de 12 a 7 pt. Sem espaço para `ROTA B 3/24`, sai só `3/24`.
- **Proteção do código de barras:** hoje o app só enxerga texto. Com barras fictícias desenhadas no lugar do número, ele
  carimbaria por cima. Passa a não carimbar se houver imagem ou desenho visível naquela área, ou se não conseguir
  verificar. A página entra no aviso de "sem número" que já existe. Molduras que só contornam a área e fundo branco não
  impedem. A quantidade carimbada no PDF real de teste não pode cair sem explicação.

## 5. Avisos depois de calcular e de imprimir

- O app marca, por rota, que o PDF das intimações ou a folha da rota foi aberto para impressão. Não há como saber se o
  papel saiu, então o texto diz "aberta para impressão". A marca sobrevive a recarregar a página e some ao apagar os
  dados ou recalcular.
- **Recalcular** com rota já aberta pede confirmação no próprio botão, como já acontece quando há mensagens enviadas.
  Se houver as duas coisas, um aviso só cita ambas.
- **"Mover para…"** diz quais rotas abertas precisam ser reimpressas, porque a contagem das duas muda.
- **"Quem leva?"** diz que só a capa e a folha de rota mudaram.
- **Cálculo desatualizado:** se equipe, presença, partida, zonas, zonas de risco ou ajustes mudarem depois do cálculo, a
  tela avisa que as rotas não refletem a mudança. Desfazer a mudança tira o aviso. Hoje ele só cobre ligar e desligar as
  zonas.

## 6. Intimações não lidas

Testado em 2026-12-29 com textos fictícios: se o rótulo do devedor muda em uma intimação, ela some sem aviso e as
páginas dela saem com a anterior. Sem endereço, vira só uma frase no relatório. Páginas a partir da 5ª somem.

- **Garantia:** toda página do PDF fica em exatamente um destes grupos: intimação lida, intimação não lida, repetida ou
  em branco (sem texto, imagem ou desenho; a que não puder ser verificada não conta como em branco).
- **De quem é cada página:**
  1. a página com o rótulo do devedor começa uma intimação;
  2. a página seguinte é dela, salvo se tiver outro código AB…BR ou outro rótulo de devedor;
  3. as próximas são dela só se tiverem o mesmo código, sem limite de páginas;
  4. as demais são **não lidas**: juntam-se as seguidas de mesmo código; sem código, a cada duas, como no modelo;
  5. intimação com rótulo e sem endereço é não lida, com todas as páginas dela.
- **Cada não lida entra na revisão**, com o motivo "não lida: veja a página e digite o endereço", o link para o original
  e os mesmos botões das outras. Com endereço ou coordenadas, vai para as rotas. O nome fica "(não lida, página 12)" e o
  código é usado quando existir.
- "Localizar de novo" ignora as não lidas sem endereço.
- **Trava antes de imprimir:** o PDF das intimações das rotas, de uma ou de todas, só abre depois que cada não lida for
  resolvida, descartada ou marcada **"Vai separada"**. Até lá, o link fica desabilitado e diz quantas faltam, e o servidor
  recusa o pedido. "Vai separada" pode ser desfeita. O PDF de fora e "ver no PDF" nunca ficam travados.
- **Lista mudada depois do cálculo:** se uma intimação foi localizada, descartada ou devolvida e as rotas não refletem
  isso, o PDF das rotas também fica travado, até recalcular ou desfazer. Sem isso, a intimação localizada depois não
  sairia nem nas rotas nem no PDF de fora.
- **No PDF de fora**, as marcadas "Vai separada" e as ainda não resolvidas saem num grupo próprio, "NÃO LIDAS (n)", com folha separadora.
- **Conferência**, no topo do relatório e no resumo das rotas: `207 recebidas = 190 nas rotas + 12 fora + 3 não lidas +
  2 repetidas`. "Fora" reúne descartadas, zona de risco e revisão. Antes de calcular, "nas rotas" aparece como
  "localizadas". Não lida resolvida passa a contar nas rotas.
- **Reconhecer o modelo** deixa de depender da primeira intimação: basta uma página do arquivo com rótulo e código.
- Continuam descartados na leitura CPF/CNPJ, valores e credor. Nenhum texto da página não lida é guardado além do
  código; o PDF original segue só na memória.
- Listas que não são PDF de intimações não mudam.

## 7. Expiração da sessão

- O prazo passa a contar do **último uso**: qualquer pedido da tela sobre aquela lista. Leitura e cálculo em andamento
  não expiram.
- O limite sobe de 2 para **10 horas sem uso** (`JOB_TTL_MINUTES`). Só trocar o ponto de contagem não resolve quem usa
  a tela às 8h40 e volta para reimprimir às 11h.
- A limpeza passa a rodar sozinha a cada poucos minutos. Hoje os dados vencidos só saem da memória no próximo acesso.
- Fechar o app e "Apagar dados da sessão" continuam apagando na hora. Tela, README e LEIA-ME dizem o novo prazo.

## Abordagens consideradas

- **Divisão única com zonas protegidas (escolhida):** equilibra tudo junto e dá uma rota já ordenada por pessoa. Mexe
  mais no cálculo e pede mais testes.
- **Duas etapas** (zonas e depois o restante): mais simples, mas a primeira etapa não sabe o que vem depois.
- **Sugestões que o operador confirma:** mais controle, com trabalho manual todo dia.

Para a disponibilidade, foram descartados "só quem está sem zona recebe o restante" e "limite por pessoa".

## Decisões minhas (confira)

1. Limite de 10 horas sem uso, em vez de 2 horas desde o envio. Os dados ficam mais tempo na memória, nunca em disco.
2. As não lidas entram na revisão, onde dá para digitar o endereço, além de saírem no PDF de fora.
3. Página extra sem código, da 3ª em diante, vira não lida em vez de seguir com a intimação anterior.
4. Zona cujos nomes não estão na lista do dia conta como "todos faltaram".
5. O nome do entregador a pé fica salvo de um dia para o outro.
6. Rotas identificadas por letra, no lugar do número colorido da tela.
7. Capa com verso em branco: gasta uma folha por rota e funciona em impressão simples ou frente e verso.
8. O PDF das rotas também trava quando a lista muda depois do cálculo.

## 9. Definições do confronto com o resumo do operador

| Ponto | Definição |
|---|---|
| Nome no envelope | Código da rota no envelope; nome só na capa e na folha de rota |
| "Folga" | Km até ±15% da média e tempo parecido, sem igualar o número de intimações |
| Não lidas | O PDF das rotas trava até resolver ou marcar "Vai separada" |
| Interface em abas | Especificação própria, depois destes três PRs |
| Registro de quem levou | Fora, até validar com o DPO e saber qual código o sistema de baixa lê |
| Lado da rua e "ZONA KK" | Depois, com um dia real de dados |

**Pendente:** o endereço de partida e chegada. O app usa "Av. Mostardeiros, 322"; o resumo diz "R. Mostardeiro, 322".
Nada muda no padrão até a confirmação. Não impede os três PRs.

## Ordem de entrega

Três PRs, cada um utilizável sozinho:

1. **Não lidas, trava de impressão, expiração e proteção do código de barras** (seções 6 e 7 e fim da 4).
2. **Código da rota, capa, "Quem leva?" e avisos** (resto da seção 4 e seção 5). Vem antes da divisão porque a contagem
   por zona não serve para quem leva entregas de fora dela.
3. **Zonas de hoje, presença e divisão única** (seções 1 a 3).

## Testes

Dados fictícios no mesmo leiaute, nunca dados reais no repositório.

- **Leitura:** rótulo, CEP e código alterados em uma intimação do meio e na primeira; sem endereço; 6 páginas com e sem
  código; página em branco; repetidas. Em todos, a soma das páginas dos grupos é igual ao total do PDF.
- **Expiração:** uso renova o prazo; cálculo longo não expira; sem uso, some sem precisar de novo acesso.
- **Trava:** com não lida pendente, resolvida, descartada, separada e desfeita; lista mudada depois do cálculo.
- **Envelope e capa:** código e contagem em rota livre, de zona, a pé e sem entregador; mais de 26 rotas; mover; trocar
  quem leva sem mudar os envelopes; páginas alinhadas em frente e verso; nenhum nome de pessoa no carimbo.
- **Código de barras:** barras desenhadas e imagem na área do número (não carimba); moldura e fundo branco (carimba);
  conteúdo original da página idêntico depois do carimbo.
- **Divisão:** entrega de zona ativa nunca sai dela; zona leve recebe restante; zona pesada não recebe quando há quem
  tenha folga, e a presença dela não impede o equilíbrio das outras; todos ausentes; zona sem nomes; nenhuma moto
  presente; zona desmarcada sobreposta; 0% de equilíbrio; sem zonas; km dentro de
  ±15% e tempo parecido quando as zonas permitem, com entregas livres para variar.
- **Compatibilidade:** `zonas.json` antigo com `use` verdadeiro e falso.
- **Tempo:** 1500 entregas fictícias, 11 motos e 3 zonas, medido antes e depois, com o km total. Meta: até 60 s no
  mesmo computador (medição anterior: cerca de 40 s com 1400 entregas, 14 entregadores e 2 zonas).
- Testes que fixam regras substituídas (contagem dividida na zona, nome no envelope, faixas só das livres, peso do
  número de entregas) são atualizados, não apagados.
- Conferência no navegador em 360 e 1280 px e suíte completa antes de cada PR. Antes de usar no dia a dia, o operador
  imprime uma intimação em 100% e confere código da rota, número e leitura do código de barras no envelope.

## A cargo de quem constrói

Nomes de campos e endpoints, solução inicial e forma de aplicar as restrições no otimizador, desenho das telas dentro do
visual atual e textos de ajuda. README e LEIA-ME acompanham cada PR.
