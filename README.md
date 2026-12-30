# Distribuidor de rotas (POC) — 100% gratuito

Lê a lista de entregas do dia, guarda **só nome, endereço e código de rastreio**, divide as paradas
entre N entregadores **por zonas de Porto Alegre** e ordena cada rota. Partida e chegada padrão:
**Av. Mostardeiros, 322 – Moinhos de Vento** (editável). Entregas só dentro de Porto Alegre.

Nenhuma parte exige conta paga ou chave de API.

## Uso isolado (pen drive) — recomendado para dados reais

O executável roda **só no computador onde é aberto, sem instalar nada e sem enviar nenhum dado**:

1. Baixe `DistribuidorRotas-windows.zip` na página de [Releases](https://github.com/matheus-bittencourt/distribuidor-rotas/releases)
   e extraia a pasta no pen drive. Ela já traz o mapa offline mais recente.
2. Abra `DistribuidorRotas.exe`. O navegador abre em `http://127.0.0.1:8765` (só nesta máquina).
   Na primeira vez, o Windows pode avisar que o programa não é assinado: “Mais informações” → “Executar assim mesmo”.
3. Fechar a janela preta encerra o app e apaga da memória tudo o que foi carregado.

O que garante o isolamento:

| Proteção | Como |
|---|---|
| Nenhuma conexão para fora | Bloqueio no nível do sistema (`app/netguard.py`): resolução de nomes e conexões para qualquer endereço que não seja o próprio computador falham, para qualquer biblioteca. Tentativas aparecem no log. |
| Endereços achados sem internet | Endereços de Porto Alegre do IBGE (CNEFE, Censo 2022) como fonte principal (`app/ibge.py`), completados pelas ruas e números do OpenStreetMap (`app/localgeo.py`). Tudo dentro do pacote de mapa. |
| Rotas por ruas sem servidor | Malha viária do pacote de mapa + Dijkstra do scipy (`app/router.py`). Tempos e km ficaram a 1% do OSRM. |
| Fundo do mapa local | Recorte de Porto Alegre do mapa vetorial do Protomaps, servido pelo próprio app. |
| Nada gravado em disco | A lista fica só na memória (o envio do arquivo não usa arquivo temporário) e as respostas não entram no cache do navegador. Executável em pasta, não em arquivo único (que se descompactaria em `%TEMP%`). |
| Única saída: atualização do mapa | Ao abrir, **antes** de qualquer lista ser carregada, o app baixa um manifesto assinado do GitHub. Nada sobre as entregas é enviado. Desligue em “Procurar atualização do mapa ao abrir” no rodapé. |

### Atualização do mapa

Todo mês uma automação (`.github/workflows/mapa.yml`) baixa de novo o OpenStreetMap e a base de endereços do
IBGE (se o IBGE publicar uma versão nova, ela entra sozinha; a data da base aparece no rodapé), gera o pacote, assina com
Ed25519 e publica nos releases (`mapa-AAAA.MM.DD` + o canal fixo `mapa-atual`). Ao abrir, o app mostra
**“Existe uma atualização do mapa disponível”** e o botão **Baixar**. O download é retomável, só é usado
se a assinatura e o SHA-256 conferem, a troca é atômica e a versão anterior fica guardada.
Sem internet ou com a verificação desligada: copie a pasta `mapa` de outro pen drive atualizado.

### Limites do modo offline

- **Números de casa:** a base do IBGE é a do Censo 2022: ruas e números criados depois não estão nela (o
  OpenStreetMap completa). Sem o número, o ponto é estimado pelos vizinhos do mesmo lado da rua; sem vizinhos,
  aparece como “aproximado” (a ordem das paradas continua valendo). O CEP da lista é usado para achar a rua,
  inclusive quando o nome vem cortado — nesse caso a entrega aparece como “localizada pelo CEP”, para conferir.
  Ruas com o mesmo nome em bairros diferentes são desempatadas pelo CEP ou pelo bairro.
- **Sem trânsito:** tempos de rua livre, como no OSRM.
- **PDF / texto livre:** sem IA no executável; planilhas e CSV no formato modelo não precisam dela.

## Como rodar (desenvolvimento)

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env          # opcional
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abra http://127.0.0.1:8000. Para testar sem rede e sem dados reais:

```bash
.venv\Scripts\python scripts\gen_sample.py 900         # amostras/ com CPFs e valores FICTÍCIOS
set GEOCODER=fake                                      # coordenadas sintéticas, sem internet
.venv\Scripts\python -m pytest                         # 25 testes
```

**Teste de fumaça do executável.** Depois de gerar o executável (`pyinstaller distribuidor.spec`), rode
`.venv\Scripts\python scripts\smoke_exe.py dist\DistribuidorRotas`. Ele abre o `.exe` de verdade, numa cópia da
pasta, e confere que todo `app/*.json` está no pacote, que a interface sobe, que um cálculo com zona funciona, que as
zonas são gravadas em `data/` ao lado do executável e, se o pacote traz o mapa offline, que endereços reais são
localizados. É o que pega arquivo de dados esquecido no `distribuidor.spec`, que os testes sobre o código-fonte não
veem (foi o erro do `pedestrian_zone.json` na v0.1.5). O workflow "Executável Windows" roda esse teste antes de
compactar o zip, então uma release com o pacote quebrado não chega a ser publicada.

## Formato de entrada

Modelo atual (`;` ou `,` como separador, `.csv` ou `.xlsx`):

```
ENDEREÇO;NOME;COD_RASTREIO
Rua x, 1237;João Silva;BR123456POA
Rua y, 543;Alberto Jota;BR00123POA
```

- Colunas extras (CPF, valor, telefone, **PROTOCOLO**, contrato…) são **descartadas** pelo cabeçalho.
- `COD_RASTREIO` é o identificador da entrega: aparece na lista, no CSV e no texto do WhatsApp; códigos
  repetidos são ignorados (com aviso).
- Formato diferente? A tela mostra uma amostra **mascarada** e você aponta as colunas (nome, endereço,
  código…). Marcando "lembrar", o formato é salvo em `data/templates.json` (só nomes de colunas, nunca
  dados) e nos dias seguintes é reconhecido sozinho.
- **Vários arquivos de uma vez** (até 20, 500 MB cada e 2 GB no total; escolha ou arraste todos): viram uma
  lista só, com a origem de cada entrega. Código de rastreio repetido entre arquivos entra uma vez só
  (a tela mostra quantas foram ignoradas por arquivo; entregas sem código não são comparadas). Se a planilha veio
  antes do PDF de intimações, a entrega que está nos dois fica com o endereço da planilha e as páginas do PDF. Pode misturar
  formatos, e se um deles precisar do mapeamento de colunas a tela pergunta só por ele. Um arquivo que não
  puder ser lido não derruba os outros: fica marcado em vermelho e nas notas, porque as entregas dele não
  entram na lista. Com PDFs de intimações, o PDF de cada rota junta as páginas de cada PDF de origem, depois da capa da rota.
- Texto livre / PDF / planilha sem colunas: usa IA local (Ollama) ou, sem ela, a heurística.
- **PDF de intimações:** lido por um modelo fixo, sem IA (ver abaixo).

## PDF de intimações

Cada página do PDF tem um destino: intimação lida, não lida, repetida (mesmo código de rastreio) ou em branco (sem
texto, imagem ou desenho). O relatório da leitura diz quais páginas estão em branco; a que não puder ser verificada
não conta como em branco.

- **Não lida** (sem endereço, ou página que não se liga a nenhuma intimação): entra na revisão como
  “(não lida, página 12)”, com o motivo “não lida: veja a página e digite o endereço” e o link **ver no PDF
  (nova aba)**. Digite o endereço e toque em **Buscar**, cole as coordenadas e toque em **Usar coords**, toque em
  **Descartar** ou marque **Vai separada** (você a entrega à parte; **Desfazer: vai separada** volta atrás).
- **Conta**, no relatório da leitura e no resumo das rotas (parcela zero não aparece):
  `207 recebidas = 190 nas rotas + 12 fora + 3 não lidas + 2 repetidas`.
  - **recebidas:** tudo o que veio dos PDFs de intimações (da planilha enviada junto, só entra o que também está no PDF);
  - **nas rotas:** entraram no cálculo (antes dele, aparece **localizadas**);
  - **localizadas depois do cálculo:** ainda não estão nas rotas; recalcule;
  - **fora:** descartadas, em zona de risco ou ainda na revisão;
  - **não lidas:** ainda sem endereço e não descartadas, incluindo as que vão separadas;
  - **repetidas:** código de rastreio que já tinha entrado.
- **Trava de impressão:** **Intimações desta rota (PDF, nova aba)** e **Intimações de todas as rotas (PDF, nova
  aba)** ficam travados enquanto houver não lida sem resolver (com endereço, descartada ou marcada **Vai separada**)
  ou quando a lista mudou depois do cálculo (“A lista mudou: recalcule para imprimir”): recalcule ou desfaça a
  mudança.
- **Intimações de fora:** **Intimações fora das rotas (PDF, nova aba)** nunca trava; as não lidas pendentes, mesmo
  as que vão separadas, saem no grupo **NÃO LIDAS**, com folha separadora.
- **Capa e frente e verso:** no PDF de uma rota e no de todas, cada rota começa por uma capa com o código da rota,
  quem leva (ou uma linha para escrever, na rota sem entregador), a zona, a contagem de entregas e paradas e a hora do
  cálculo; nenhum dado de devedor. Quando o maço tem outro número de intimações que a contagem (entrega que veio só da
  planilha), a capa diz quantas há nele. Nome longo sai em duas linhas e, se nem assim couber, cortado com “…”. A capa
  sai mesmo com a numeração dos envelopes desligada. Para a impressão frente e verso, a capa, a folha separadora e a
  intimação com número ímpar de páginas ganham um verso em branco, no PDF das rotas e no de fora (no **ver no PDF**,
  não).

## Como cada requisito foi tratado

| Requisito | Solução |
|---|---|
| Só Porto Alegre | Endereço sem cidade é consultado "em Porto Alegre"; cidade da região metropolitana no texto ou no resultado do mapa, ou ponto fora do município, vai para **revisar**. Casas de entregadores podem ficar fora de POA. |
| Descartar CPF, dívida etc. | Colunas sensíveis caem pelo cabeçalho; o restante passa por regex local (CPF, CNPJ, valores, telefone, e-mail, datas, números longos) **antes** de qualquer uso de IA; a saída da IA é mascarada e conferida contra a linha original. |
| Arquivos apagados | O arquivo nunca vai para disco. Dados só em memória, somem depois de 10 h sem uso ou no botão "Apagar dados da sessão". |
| Centenas de linhas, por zonas | Cada parada é associada a uma das 10 zonas da cidade (`app/zones.json`). **A zona pesa no máximo 15%** (controle "Peso das zonas", padrão 10%): ela puxa as paradas para o centro da zona e penaliza levemente paradas fora da zona do entregador, mas a carga vem antes. A tela mostra a zona principal de cada entregador e a % de paradas dentro dela. |
| Enviar ao entregador | Dois botões por entregador: **Rota** (paradas na ordem, com nome, endereço e código) e **Links** (só os links do Maps, em trechos de até 10 paradas), para enviar em duas mensagens seguidas no WhatsApp. **Imprimir** gera a lista **completa** do entregador (todas as paradas e entregas, sem o corte de 10 dos links), em A4, com coluna de conferência; "Imprimir todas" põe um entregador por folha. |
| Várias entregas no mesmo endereço | Entregas no mesmo ponto (casa ou condomínio, com Bloco/apto diferentes) viram **uma parada só**: o entregador para uma vez, o Maps não repete o ponto e o tempo parado soma `EXTRA_DELIVERY_SECONDS` (45 s) por entrega a mais. A lista e o CSV continuam com uma linha por entrega. |
| Equilíbrio entre entregadores | Vale para todas as motos presentes, com ou sem zona. Com a margem de km preenchida (padrão ±15%), iguala o **tempo de rota** e mantém o km dentro da faixa; o número de entregas não pesa (já entra no tempo parado), a não ser que você escolha **Quantidade de paradas**, que continua igualando as paradas. Sem a margem, "Igualar entre os entregadores" escolhe o que pesa mais (padrão: **km**, peso 6:1:1 para km, entregas e tempo); **Quantidade de paradas** continua disponível. Método: fatias a partir da partida → largura ajustada por uma medida combinada → paradas movidas da rota mais sobrecarregada para as folgadas, medindo o efeito real em cada rota, em 3 passadas com reordenação. "Quanto igualar" vai de 0% (só proximidade) a 100%. A tela mostra a diferença menor×maior de km e tempo; as entregas aparecem como informação. |
| Início/fim | Motos saem do ponto padrão (ou da casa, se informada, ou do ponto da zona) e **terminam no ponto de chegada**. Rotas a pé saem do ponto escolhido e **terminam na última entrega**. |
| Distância por tempo | Matriz de tempos (OSRM por ruas, ou estimativa por linha reta) + tempo de parada. |
| Limite de pontos no Maps | Links encadeados de até 10 paradas (9 intermediárias + destino do trecho). O 1º link omite a origem, então o Maps usa a **localização atual**; o último termina no ponto de chegada (a pé: na última parada). |

## IA local gratuita (Ollama) — só para formato livre / PDF

```bash
winget install Ollama.Ollama
ollama pull qwen2.5:7b          # ~5 GB; troque por outro modelo com OLLAMA_MODEL
```

O app detecta o Ollama sozinho (`LLM_PROVIDER=auto`). Tudo roda no seu computador. Sem GPU é lento
(dezenas de minutos para milhares de linhas): para planilhas no formato modelo **não é usado**.
Como modelos pequenos erram, cada resposta é conferida contra o texto da linha (endereço inventado é
descartado) e o que a IA deixa passar cai na heurística.

## Rotas por ruas (OSRM local, gratuito)

Sem OSRM o app estima tempos e km por linha reta. Com o OSRM local, usa a malha viária real
(mapa OpenStreetMap do Sul do Brasil). Requer Docker Desktop em execução.

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup_osrm.ps1          # 1ª vez: baixa o mapa (~400 MB), processa e sobe o servidor
.\scripts\setup_osrm.ps1 -Start   # depois: só sobe o servidor
$env:MATRIX = "osrm"              # e inicie o app normalmente
```

O servidor fica no container `osrm-poa` (`http://localhost:5000`, reinicia com o Docker). Os dados
ficam em `osrm-data/` (fora do git). A matriz é pedida em blocos de `OSRM_BLOCK` × `OSRM_BLOCK` pontos,
`OSRM_WORKERS` em paralelo; um par sem rota mantém a estimativa por linha reta.

### Mapa recortado (só Porto Alegre e arredores)

O mapa do Sul inteiro é desnecessário para entregas só em Porto Alegre. Com `-Recorte` o script corta uma
caixa (`-51.35,-30.32,-50.95,-29.88`: a cidade mais Canoas, Viamão, Alvorada, Cachoeirinha e Gravataí) antes
de processar; use `-Bbox "oeste,sul,leste,norte"` para outra caixa. Vale também para `-Foot` e `-Start`.

```powershell
.\scripts\setup_osrm.ps1 -Recorte          # carro/moto
.\scripts\setup_osrm.ps1 -Recorte -Foot    # pedestre
```

Medido na mesma máquina (1ª preparação, sem contar o download do mapa):

| | Sul inteiro | Recortado |
|---|---|---|
| Preparo carro (extrair + particionar + customizar) | ~10 min | 10 s (+ 73 s do recorte, feito uma vez) |
| Preparo pedestre | ~6 min | 10 s |
| Disco (arquivos `.osrm`, por perfil) | 2,3 GB | ~70 MB |
| RAM do container em uso | 1,8 GB (carro) / 1,4 GB (pedestre) | ~50 MB cada |
| Matriz de 960 pontos (carro / pedestre) | 11,1 s / 9,6 s | 2,5 s / 3,6 s |
| Cálculo ponta a ponta, 1400 entregas e 14 entregadores | ~48 s | 34 s |

As matrizes 100×100 de carro e de pedestre (tempos e metros) saíram **idênticas** às do mapa inteiro nos
9.900 pares testados. Os tempos de cálculo desta seção usaram a busca de 30 s, o padrão da época. Cuidado: rota para fora da caixa não existe no mapa recortado, e `-Recorte` troca de
mapa sem apagar o antigo: para liberar ~4,9 GB em `osrm-data/`, apague `sul-latest.osrm*`, `sul-foot.osrm*` e
`sul-foot.osm.pbf`, mantendo `sul-latest.osm.pbf` (é dele que sai o recorte).
Medido com os 1400 endereços de teste (~960 pontos distintos) e 14 entregadores: matriz em ~30 s,
cálculo completo em ~48 s (busca de 30 s). Em 150 pares reais, a distância por ruas deu ≈ 1,36 × a linha reta (o fator
1,35 da estimativa está bem calibrado) e o tempo do OSRM ≈ 0,76 × o estimado (~37 km/h médios, **sem
trânsito**; a estimativa assume 28 km/h).

## Entregador a pé no Centro

Uma parte do Centro Histórico é atendida por **um único entregador a pé**. Toda entrega que cai dentro da
zona vai para ele; as demais seguem para as motos, como antes.

- **Zona:** o contorno do print de referência, em `app/pedestrian_zone.json` (polígono em latitude/longitude).
  Foi georreferenciado por 9 pontos do mapa (Mercado Público, Praça da Alfândega etc.): erro médio de ~40 m e
  máximo de ~75 m, então **uma entrega na rua que limita a zona pode cair de um lado ou do outro**. Para ajustar,
  edite os vértices do arquivo. **Ruas que limitam a zona ficam dentro:** além do que está dentro do contorno, entra toda
  entrega a até `PEDESTRIAN_EDGE_M` (80 m) dele, o que cobre o erro da georreferência (mais que isso já pega o quarteirão vizinho).
- **Rota:** a pé, saindo do ponto escolhido (padrão: Praça da Alfândega; a tela lista os endereços do dia dentro da
  zona e aceita outro) e **terminando na última entrega**: o entregador vai e volta de ônibus.
  Os links do Maps saem em modo "a pé". A rota soma aos entregadores informados (14 motos viram 15 rotas) e fica
  **fora do equilíbrio** de km e tempo: o veredito e as faixas comparam só as motos. O app avisa se a
  rota a pé passar de `PEDESTRIAN_MAX_HOURS` (8 h).
- **Tempos a pé:** com OSRM de pedestre (`.\scripts\setup_osrm.ps1 -Foot`, container `osrm-foot` em
  `http://localhost:5001`, perfil `foot`, ~5 km/h) vêm das calçadas e ruas; sem ele, a estimativa é linha reta ×
  `WALK_DETOUR_FACTOR` (1,25) ÷ `WALK_SPEED_KMH` (4,5).
- **Nome:** o campo **Nome (opcional)**, abaixo da caixa, diz quem faz a rota a pé (tela, capa, folha, mensagem e
  relatório de km). Vazio, a rota aparece como "A pé (Centro)". Fica salvo em `data/zonas.json`.
- **Desligar:** a caixa "Um entregador a pé no Centro" (etapa 2) ou `PEDESTRIAN=0`.

Medido com os 1400 endereços de teste e 14 entregadores: 32 entregas em 22 paradas na zona, rota a pé de
~2h53 e ~7 km; as 14 motos ficaram com 95–101 entregas, 7h09–7h34 e 89–104 km. Cálculo completo em ~52 s (busca de 30 s).

## Ajustar antes de enviar

- **Mover uma parada para outro entregador.** Com uma rota aberta, cada parada de moto tem "Mover para…". O app reordena só as duas rotas (a de saída e a de chegada) e mostra, antes de aplicar, o que muda nos dois (entregas, tempo e km) e nas faixas das rotas de moto da divisão. Se um dos dois já estava marcado como enviado, avisa que a marca será desfeita. Mover à mão quase sempre piora o equilíbrio: o resumo passa a dizer quantas paradas foram movidas. Não move de nem para a rota a pé. Todas as entregas do mesmo endereço vão juntas. Se uma das duas rotas já tinha sido aberta para impressão, o cartão dela passa a mostrar **imprimir de novo** e a tela avisa depois de mover quais rotas estão esperando: "Imprima de novo: rotas B, C e D.".
- **Quem leva?** Toda rota calculada tem o campo, com **Nome; telefone (opcional)**; apagar o nome e tocar em **Definir** volta ao que era. O nome novo vale na tela, no mapa, na capa, na folha da rota, nas mensagens, no CSV e no registro de km, sem recalcular. Não muda o código da rota, os envelopes nem o trajeto (que continua saindo da casa de quem estava, se era o caso). Trocada a pessoa, a marca de envio só daquela rota é desfeita; a de impressão fica. Ao recalcular, as rotas seguem a lista de entregadores; o nome dado a uma rota criada sem entregador é reaplicado.
- **Aberta para impressão:** abrir o PDF das intimações (de uma rota ou de todas) ou usar "Imprimir lista completa" ou "Imprimir todas" marca as rotas com **aberta para impressão**. O app não sabe se o papel saiu. O resumo do dia, as intimações de fora e o "ver no PDF" não marcam. O **imprimir de novo** sai quando o PDF das intimações da rota é aberto outra vez; a folha da rota só o tira de rota sem nenhuma página no PDF, porque folha nova não troca envelope antigo. Sem PDF, trocar quem leva uma rota já aberta avisa que a folha mudou. As marcas sobrevivem a recarregar a página e somem ao recalcular ou apagar os dados.
- **Cálculo desatualizado:** se a equipe, a partida, as zonas, as zonas de risco ou os ajustes mudarem depois do cálculo, a tela avisa que as rotas são do cálculo anterior. Desfazer a mudança tira o aviso. Mover uma parada, trocar telefone ou usar "Quem leva?" não contam.
- **Trânsito esperado** (em "Ajustes da divisão"): sem trânsito, moderado (+20%) ou pico (+40%) sobre o tempo de deslocamento das motos. O mapa não conhece o trânsito do dia; isso só faz os horários de chegada refletirem a hora da saída. Os km e as paradas não mudam, e a rota a pé não é afetada.
- **CEP e endereço que não combinam** (com a base do IBGE no mapa): se a rua achada fica longe do CEP, ou o número não foi achado no trecho daquele CEP, a entrega vai para a revisão com o motivo. Corrija o endereço (tire o CEP, se for ele o errado), cole as coordenadas ou toque em **Aceitar posição** para usar o ponto que o mapa achou.
- **Memória de endereços corrigidos** (opcional, desligada por padrão, em "Lembrar endereços que eu corrigir" na etapa 1). Ligada, cada endereço que você corrige na revisão (colando coordenadas ou ajustando o texto até o mapa achar) fica em `data/enderecos.json`, ao lado do executável, **só com o texto do endereço e a posição**: nenhum nome, CPF, telefone ou código. No dia seguinte, o mesmo endereço (sem diferença de acento, caixa ou espaços) sai localizado sozinho, e o relatório diz quantos vieram da memória. "Esquecer" apaga tudo. Fica salva mesmo depois de "Apagar dados da sessão", porque é uma escolha sua.
- **Resumo do dia** (menu "Todas as rotas" › "Imprimir resumo do dia"): uma folha para quem gerencia, com km e tempo somados, faixas das rotas de moto da divisão, uma linha por zona, quantas posições são aproximadas e quantas entregas ficaram fora, e uma tabela com uma linha por entregador. Não traz nomes nem endereços de clientes.

## Envio das mensagens

A fila de envio marca cada entregador como **enviado** quando você copia (ou abre o WhatsApp). Se o navegador bloquear a cópia (por exemplo, o app aberto por IP na rede), o texto vai para um diálogo: cole, envie e toque em **Já colei e enviei** para marcar; fechar de outro jeito não marca nada. No menu **Mais** de cada entregador há **Marcar como enviado, sem copiar** (e **Desmarcar envio**), para quem já mandou por outro meio ou para pular quem não responde. Quando todos estão enviados a barra mostra **Tudo enviado**. No celular, o botão da próxima mensagem fica fixo na base enquanto a fila sai da tela.

**Apagar** e **Recalcular** pedem um segundo toque deliberado: ele só vale depois de 0,6 s (dois toques seguidos não confirmam) e o botão volta ao normal sozinho em 6 s (8 s no Recalcular, que também diz quantos entregadores já receberam a rota atual e quantas rotas já foram abertas para impressão ou esperam reimpressão; sem envio nem impressão, ele não pede confirmação). No celular o mapa das rotas fica recolhido atrás de "Ver o mapa das rotas" e um dedo sobre o mapa não prende mais a rolagem ("Mover o mapa com um dedo" liga o arrastar; dois dedos dão zoom).

## Zonas por entregador

Opcional. Em **Zonas por entregador** (etapa dos entregadores) dá para desenhar áreas no mapa e escolher quem atende em cada uma. As entregas de uma zona vão só para os entregadores dela; o **restante** (fora das zonas, de zona desmarcada no dia ou em que ninguém veio) é dividido entre **todas as motos presentes**, com ou sem zona, num cálculo só: quem está numa zona leve pega parte dele. Sem zona desenhada, todos dividem tudo.

- **Zonas de hoje:** uma caixa por zona salva, com o número de entregas do dia e quem atende, mais **Todas** e **Nenhuma**. Zona desmarcada continua salva e editável, mas não entra no cálculo nem na prévia: as entregas e os entregadores dela vão para o restante. A escolha fica salva em `data/zonas.json`.
- **Quem veio hoje:** uma caixa de presença por pessoa da lista, com a zona dela e **Sai de casa** (e **Todos presentes**). Só os presentes entram no cálculo. Todos começam presentes a cada lista enviada; a marcação sobrevive a recarregar a página e não é guardada para outro dia.
- **Zona pesada não recebe ajuda:** as entregas de uma zona ficam com os entregadores dela mesmo que a carga fique muito acima da média. A tela avisa quando a rota mais longa da zona, só com entregas dela, passa muito da média das outras.
- **Todos da zona faltaram:** as entregas dela vão para o restante, com o aviso `Zona "Leste": ninguém veio; 2 entregas foram para o restante.`

- **Desenhar:** a zona é um polígono de qualquer formato. "Desenhar nova zona" e clique nos cantos, quantos precisar, para acompanhar ruas e divisas (clique no primeiro ponto, ou em Concluir, para fechar). "Atalho: retângulo da tela" cria um retângulo com o que está visível, só para quem não quer clicar; depois dá para ajustar.
- **Editar:** "Editar contorno" mostra os pontos (círculos cheios: arraste para mover; duplo clique remove) e um "+" no meio de cada lado (clique para criar um ponto novo ali e arraste-o).
- **Salvas:** ficam em `data/zonas.json`, ao lado do executável (no pen drive, acompanham a pasta), e voltam sozinhas ao abrir o app, em qualquer porta ou navegador. O arquivo guarda contorno, nome, forma de atendimento e os **nomes dos entregadores** escolhidos para cada zona (e o do entregador a pé do Centro, se informado); nenhum dado de entrega. Para levar as zonas a outro computador, copie esse arquivo. Zonas feitas na versão anterior (só no navegador) são migradas para o arquivo na primeira abertura.
- **Como atende e de onde parte:** *moto* sai da casa do entregador, se informada; senão do **ponto de partida da zona**; senão do ponto padrão; e chega no ponto de chegada. *A pé* usa rota de pedestre, sai do ponto da zona (sem ele, a parada mais central) e termina na última entrega. O ponto se escolhe numa lista com os endereços de hoje que caem dentro da zona, ou digitando outro. O endereço escolhido fica salvo em `data/zonas.json`.
- **Zonas sem entregador:** com **Exigir entregador em todas as zonas** desmarcado (padrão), cada zona sem gente vira uma rota com o nome dela, e no resultado o campo **Quem leva?** (presente em toda rota) dá o entregador (e o WhatsApp) sem recalcular; antes de calcular, a tela mostra a **divisão prevista** por zona, e rota de moto que não cabe num turno gera aviso; entregas do restante, sem nenhuma moto presente, viram a rota "Fora das zonas". Dá para calcular sem nenhum entregador na lista; ela só é preenchida sozinha ao abrir uma lista nova quando não há zonas ou quando elas exigem entregador.
- **Lados par e ímpar:** com **Separar lados par e ímpar nas divisas** (desmarcado por padrão), as entregas de uma rua com a mesma paridade, até a margem de cada zona (padrão 60 m) em volta do contorno, vão juntas para o lado da divisa em que o grupo está mais "para dentro". A lista **Ruas na divisa** mostra cada lado, avisa quando a posição é **estimada** (o mapa não tem referência daquele lado) e deixa trocar; a troca fica salva em `data/zonas.json`. A zona a pé do Centro não entra. O localizador offline passou a estimar um número pelos vizinhos do mesmo lado.
- **Precedência:** 1) a zona a pé do Centro (fixa) vence sempre: entrega dentro dela vai para o entregador a pé, mesmo que também caia numa zona desenhada (a tela avisa quantas); 2) depois, as zonas na ordem da lista (parada em duas zonas fica com a primeira, com aviso); 3) o resto vira o restante, para qualquer moto presente.
- **Um entregador só em uma zona** (e ao menos um por zona quando a opção de exigir está marcada). Quem atende aparece como chips (toque para tirar) e se adiciona pela lista "Adicionar entregador…"; quem já está em outra zona não aparece nela. Com a opção marcada, enquanto houver zona sem entregador **Calcular rotas fica bloqueado** e a tela diz qual zona falta, e restante sem nenhuma moto presente para o cálculo com uma mensagem clara. Zona em que todos faltaram não bloqueia.
- **Equilíbrio e resultado:** as motos de zona e as sem zona são comparadas juntas. Cada rota de zona diz quanto é de cada um ("18 da zona + 12 do restante") e a linha da zona conta só as entregas dela. As faixas e o veredito valem para as rotas de moto da divisão e olham o tempo e, quando alguma rota sai da faixa de km, o km (sem margem de km, o km sempre conta); a tela diz quais saíram. Só a rota que leva apenas entregas da própria zona, e fica acima da média, põe a culpa nela ("Rota C ficou fora da faixa de km: a zona dela não permite dividir mais."); as outras só dizem que saíram ("Rotas B e D ficaram fora da faixa de km."). Ficam à parte, com barras hachuradas, as rotas a pé e as das zonas sem entregador (ex.: "4 rotas prontas (2 de moto na divisão + 1 de zona à parte + 1 a pé)"). Com zona pesada ou rota fora da faixa, o veredito não diz que as rotas estão equilibradas. Os avisos ficam num bloco recolhível quando são vários.
- **Faixa de borda (Avançado):** por zona, em metros (padrão 0). Como o endereço é a rua, uma entrega pode cair do outro lado da linha; o resumo mostra quantas paradas ficam a até 80 m do contorno para conferir.
- **Tempo de cálculo:** as zonas de moto e o restante são resolvidos numa chamada só; rotas a pé e zonas sem entregador, à parte. Medido com `python scripts/measure_split.py` (1500 entregas fictícias em 1000 paradas, 11 motos, 3 zonas com 5 delas, "Carga parecida", ±15%), pelas ruas do pacote de mapa 2026.11.14, num Ryzen 5 3600 com 16 GB, uma medição de cada. A versão anterior buscava a divisão por 30 s; o padrão agora é 15 s (`SOLVER_SECONDS` muda):

  | | Antes (zonas à parte) | Divisão única |
  |---|---|---|
  | Tempo de cálculo | 65,4 s | 48,4 s |
  | Km total | 898 | 845 |
  | Km das motos (menor a maior) | 40,5 a 104,7 | 62,8 a 104,7 |
  | Tempo das motos (menor a maior) | 5h51 a 13h09 | 8h40 a 13h09 |

  A rota de 13h09 é a de uma zona pesada com uma pessoa só, que não recebe ajuda. A meta de 60 s agora é cumprida.

## Entregadores cadastrados e relatório de km

Opcional. Dois arquivos em `data/`, ao lado do executável, e nada mais: sem eles o app abre normal, com as listas vazias (arquivo ausente, corrompido ou editado à mão com erro é tratado como vazio). Um arquivo ilegível é posto de lado como `<arquivo>.corrompido-<data-hora>` na mesma pasta e o app começa com a lista vazia, então o conteúdo antigo ainda pode ser recuperado à mão.

- **`data/entregadores.json`:** o cadastro de **entregadores**, feito na etapa dos entregadores. Guarda só o nome e o endereço de casa (com a posição no mapa, quando o endereço foi localizado). Sem telefone. Nomes que só diferem por acento, caixa ou espaços ("Zé" e "ze") são a mesma pessoa, e o cadastro recusa o repetido. Endereço que não foi localizado, ou que fica fora da região, fica cadastrado sem posição, e a chave **Sai de casa** fica desativada para essa pessoa.
- **Sai de casa / sai do ponto:** para cada entregador cadastrado dá para escolher, no dia, se a rota parte da casa dele ou do ponto padrão. O cálculo é o mesmo de sempre; só muda a partida.
- **`data/km.json`:** o histórico do relatório de km. Cada dia registrado guarda, por entregador, a data, o nome, o km, as entregas, as paradas, de onde saiu (casa, ponto ou a pé; no arquivo e no CSV o valor gravado para a pé é `a pe`; rota que sai da casa de quem está na lista e passa a outra pessoa pelo "Quem leva?" conta como ponto para quem a assumiu) e como o km foi calculado (pelas ruas ou estimativa em linha reta). Nenhum nome de cliente, CPF, endereço de entrega ou código de processo vai para esse arquivo.
- **Registro:** nada é gravado a cada cálculo. Depois de calcular, "Registrar o dia no relatório de km" grava o dia (registrar de novo no mesmo dia substitui o registro). Rotas sem entregador e rotas sem entregas não viram linha; o aviso diz quantas rotas ficaram de fora por não terem entregador. Se as rotas mudarem depois do registro (novo cálculo, parada movida ou outro nome em "Quem leva?"), a tela pede para registrar o dia de novo.
- **Relatório de km:** por entregador e por período, mostra dias, km, km por dia, entregas, km por entrega e a média de km por dia saindo de casa e saindo do ponto. Dias com km estimado vêm marcados. Entregadores com o mesmo nome (mesmo com acento, caixa ou espaços diferentes) são somados juntos. "Baixar planilha (CSV)" baixa `km.csv`: separador `;`, ponto como marca decimal (ex.: 4.9) e codificação UTF-8 com BOM. O Excel em português costuma abrir o arquivo direto; se os km aparecerem como texto ou data, use Dados > De Texto/CSV, escolha UTF-8 e ponto como separador decimal.
- **Dados pessoais:** o nome e o endereço de casa dos entregadores são dados pessoais. Os dois arquivos ficam só no pen drive (a pasta `data/` não vai para o repositório); para levar o cadastro ou o histórico a outro computador, copie o arquivo.
- **Esquecer:** **"Apagar dados da sessão" não apaga o cadastro nem o histórico**; cada um tem o seu botão. **Esquecer todos** (na caixa dos entregadores cadastrados) esvazia `data/entregadores.json`. No Relatório de km, **Remover este dia** apaga só o registro da data escolhida e **Esquecer o histórico** esvazia `data/km.json`. Em nenhum dos casos há como desfazer, a não ser por uma cópia do arquivo.

## Número no envelope

Cada rota tem um código de letra (A, B, … Z, AA), o mesmo na tela, no mapa, na folha, na capa, nas mensagens e no CSV, e numera as suas entregas na ordem de visita (**N/total**), na tela, na rota impressa e no CSV (coluna `numero`; o código vai na coluna `rota`, a última). Cada rota conta as suas entregas, a partir de 1, mesmo com várias na mesma zona. Quando a lista veio de PDF de intimações, os PDFs gerados pelo app levam `ROTA B  3/24`, sem nome de pessoa nem de zona, na 2ª página, na linha do rótulo DESTINATÁRIO, que aparece na janela do envelope. A posição é medida em cada intimação: nada do texto original é coberto e, se o espaço for curto, sai só o número (o código nunca é abreviado). Para proteger o código de barras, o número não é impresso quando há texto, imagem ou desenho no lugar dele, ou quando o app não consegue verificar; a intimação sai sem número, com aviso na tela dizendo a página. **Numerar os envelopes nos PDFs** (menu "Todas as rotas") desliga. O arquivo enviado não é alterado; mover uma parada renumera só as duas rotas (a tela avisa quais reimprimir); trocar quem leva não muda o envelope.

## Aparência

O visual segue a sinalização viária: faixa de asfalto no topo com as três etapas como uma linha de percurso, fundo de concreto e papel nos painéis. O **amarelo de placa** aparece só na ação principal de cada tela e na etapa atual; cada rota tem uma **placa de linha** colorida, com a letra dela (a mesma no quadro de rotas, na legenda e nos pinos do mapa). Números e títulos usam fonte condensada, como em placas e quadros de horários. A barra de carga de cada entregador cresce ao chegar o resultado (sem movimento se o sistema pedir menos animação).

A fonte é a **Bahnschrift** (já vem no Windows); em outros sistemas cai para uma condensada do próprio aparelho (DIN Alternate, Roboto Condensed) e, na falta delas, para a fonte padrão: o layout não estoura em nenhum caso (testado a 360, 384 e 412 px). Nenhuma fonte é baixada da internet, então o app continua funcionando isolado no pen drive.

## Configuração (`.env`)

| Variável | Padrão | Para quê |
|---|---|---|
| `DEFAULT_DEPOT` | Av. Mostardeiros, 322… | Partida padrão e chegada. |
| `LLM_PROVIDER` | `auto` | `auto`, `ollama`, `anthropic` (opcional, exige chave) ou `none`. |
| `OLLAMA_URL` / `OLLAMA_MODEL` | `localhost:11434` / `qwen2.5:7b` | IA local. |
| `GEOCODER` | `nominatim` | `nominatim`, `google` (pago, opcional) ou `fake` (testes). |
| `NOMINATIM_URL` / `NOMINATIM_RATE` | servidor público / 1 req/s | Aponte para um Nominatim próprio e suba a taxa. |
| `ROUTE_MAX_HOURS` | 10 | Rota de moto acima disso gera aviso de que não cabe num turno. |
| `MATRIX` / `OSRM_URL` | `haversine` / `http://localhost:5000` | `osrm` calcula tempos e km reais por ruas. |
| `OSRM_BLOCK` / `OSRM_WORKERS` | 100 / 8 | Pontos de origem e de destino por requisição (o servidor aceita até 200 no total) e requisições simultâneas. |
| `PEDESTRIAN` / `OSRM_FOOT_URL` | 1 / `http://localhost:5001` | Liga o entregador a pé do Centro e aponta para o OSRM de pedestre. |
| `PEDESTRIAN_EDGE_M` | 80 | Faixa (m) ao redor do contorno da zona a pé: entrega nela conta como da zona. 0 = só o que está dentro. |
| `WALK_SPEED_KMH` / `WALK_DETOUR_FACTOR` / `PEDESTRIAN_MAX_HOURS` | 4,5 / 1,25 / 8 | Estimativa a pé (sem OSRM de pedestre) e limite do aviso de rota longa. |
| `KM_TOLERANCE` | 0,15 | Faixa de km em torno da média (±15%); 0 = tentar igualar os km. Editável na tela. |
| `ZONE_WEIGHT` | 0,10 | Peso das zonas, de 0 a 0,15 (teto fixo: valores maiores são cortados em 0,15). |
| `SERVICE_SECONDS` / `SOLVER_SECONDS` | 120 / 15 | Tempo por parada; orçamento de cálculo. |
| `DELIVERY_TOLERANCE_SECONDS` | 60 | Folga somada a **cada entrega** no tempo parado (ajustável na tela, em "Ajustes da divisão"). Paradas com várias entregas recebem a folga de cada uma. |
| `EXTRA_DELIVERY_SECONDS` | 45 | Tempo parado a mais por entrega adicional no mesmo ponto. |

## Limites conhecidos (leia antes de confiar)

- **Zonas são aproximadas.** `app/zones.json` tem 10 centros de zona escritos de memória (Centro,
  Moinhos/Petrópolis, Norte Central, Norte, Nordeste, Leste, Sul Central, Sul, Sudeste/Restinga,
  Extremo Sul). Cada parada vai para o centro mais próximo, sem polígonos de bairro. Confira e ajuste.
- **Ponto padrão não confirmado no mapa.** A geocodificação resolve "Av. Mostardeiros, 322"; se falhar,
  usa uma coordenada de reserva aproximada (`FALLBACK_DEPOT` em `app/config.py`).
- **Geocodificação gratuita é lenta.** O Nominatim público permite ~1 req/s: 900 endereços ≈ 15 min,
  2000 ≈ 35 min, e é uso pesado para um servidor gratuito. Para a rotina diária, um Nominatim próprio
  (recorte do Sul do Brasil) resolve; o app precisaria de Docker, que não está instalado nesta máquina.
- **Igualar custa km no total.** Numa medição anterior, quando as entregas também eram igualadas, com 1400 entregas reais e 14 entregadores saindo do mesmo ponto:
  agrupar por manchas de bairro deixa km 33–120, entregas 90–112 e tempo 5,3–8,7 h (soma ~750 km); igualar só
  os km deixa entregas de 8 a 170; o método da época (km prioritário, 100%) deixa km 79–86 (9%), entregas 97–103
  (6%) e tempo 7,1–7,3 h (3%), mas com ~1140 km no total (+50%) e rotas que se cruzam pela cidade, porque quem
  moraria perto passa a rodar mais para igualar. Intensidades menores trocam equilíbrio por menos km.
- **Tolerância na diferença de km (padrão: ±15%).** Em branco, o app tenta igualar os km. Com um valor (ex.: ±30%),
  o tempo vira o alvo e o km só é penalizado fora da faixa. Numa medição anterior, na mesma amostra, quando as entregas também eram
  igualadas: km igual →
  km 76–85 (11%), entregas 5%, tempo 7%, 1119 km no total; faixa de ±30% → km 62–93 (33%), entregas 6%,
  tempo 10%, 988 km (−12%). A maior parte do custo de km vem de equilibrar entregas e tempo (cerca de +30%
  sobre o agrupamento por bairro); igualar também os km soma ~+12%.
- **Km também são estimados** sem OSRM (linha reta × 1,35). Igualar km tem custo: nos 1400 endereços de
  teste a soma de km subiu ~14% e a quantidade de paradas passou a variar de 10 a 156 por entregador.
- **O km do relatório é o planejado** pelo app, não o rodado: não há km real, e dias calculados sem o mapa
  de ruas (OSRM) usam estimativa em linha reta. Cada registro guarda como foi calculado e o relatório marca
  os dias estimados, para não misturar os dois sem ver.
- **Tempos por estimativa** sem OSRM (linha reta × 1,35 ÷ 28 km/h): bom para dividir regiões,
  impreciso para ETA. Com OSRM os tempos vêm das ruas, mas **sem trânsito** (horário de pico demora mais).
- **Ollama não testado com modelo real** (não está instalado aqui). O caminho foi testado com uma
  resposta simulada: extração correta, descarte de endereço inventado, queda para a heurística
  quando o servidor está fora do ar. A qualidade com o modelo real precisa de amostra real.
- **Testes de rota usam geocodificador fictício e dados sintéticos.** Nada foi medido com endereços
  reais de Porto Alegre.
- **"Primeiro ponto = o mais próximo do entregador"** é atendido pela estrutura da rota (sai do ponto
  de partida rumo à chegada), não como regra rígida.
- **Localização atual dos entregadores** em tempo real exige um link hospedado (próximo passo); a POC
  usa o ponto padrão ou o endereço informado.
- **Sessão sobrevive a recarregar a página.** O navegador guarda só o id do processamento (`sessionStorage`);
  o servidor mantém lista e resultado até `JOB_TTL_MINUTES` sem uso (10 h). Reiniciar o servidor apaga tudo.
- **Marcador de "já copiei".** O ✓ em "Copiar rota" e "Copiar links" vale só para esta tela e some ao
  recalcular; não registra se a mensagem foi de fato enviada no WhatsApp.
- **Elenco lembrado no navegador.** Ao calcular, nomes e casas dos entregadores e os ajustes ficam no
  `localStorage` deste navegador (nunca no servidor). "Esquecer" remove; "Apagar dados da sessão" apaga a
  lista do dia, mas não o elenco.
- **PDF escaneado** não é lido (sem OCR); no PDF de intimações, confira na revisão as páginas não lidas. O limite de 9 intermediários por link do Maps é o documentado:
  confirme no seu uso. O app não tem login: rode só em `127.0.0.1`.

## Estrutura

```
app/sanitize.py   mascaramento local         app/solver.py    zonas → grupos → ordem → polimento
app/extract.py    leitura, modelos, IA       app/zones.py     zonas de Porto Alegre (zones.json)
app/templates.py  formatos salvos            app/matrix.py    tempos (estimativa / OSRM)
app/geocode.py    endereço → coordenadas     app/links.py     links do Maps fragmentados
app/jobs.py       estado em memória          app/main.py      API + páginas estáticas
app/intimacoes.py dono de cada página        app/stamp.py     número no envelope
app/pageink.py    desenhos e imagens visíveis de uma página
app/routecode.py  letra de cada rota         app/cover.py     capa e folha separadora
scripts/          amostras fictícias, teste ponta a ponta (e2e_api.py), teste de fumaça do executável (smoke_exe.py)
                  e medição da divisão com 1500 entregas (measure_split.py)
```
