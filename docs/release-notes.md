Executável Windows para uso isolado (pen drive).

1. Baixe `DistribuidorRotas-windows.zip` e extraia a pasta no pen drive.
2. Abra `DistribuidorRotas.exe`. Leia `LEIA-ME.txt` dentro da pasta.

- Roda só no computador onde é aberto: nenhuma conexão sai dele (bloqueio no nível do sistema).
- Endereços, rotas por ruas e fundo do mapa vêm do pacote de mapa offline incluído na pasta.
- Ao abrir, sem nenhuma lista carregada, o app procura uma versão nova do mapa (manifesto assinado). Dá para desligar na tela.
- O executável não é assinado digitalmente: o Windows pode pedir confirmação na primeira vez.

## O que muda nesta versão

**Zonas e presença**

- **Zonas de hoje:** você marca quais zonas salvas valem no dia.
- **Quem veio hoje:** você desmarca quem faltou.
- O que está fora das zonas, em zona desmarcada ou em zona sem ninguém presente é dividido entre todas as motos, com ou sem zona. As entregas de uma zona continuam só com os entregadores dela, e a rota mostra quanto é da zona e quanto é do restante.
- "Carga parecida" passa a buscar km e tempo parecidos; o número de entregas pode variar. "Menos km no total" também deixa de igualar entregas.
- A tela avisa zona pesada, zona em que ninguém veio e rota fora da faixa de km (o aviso de km pode aparecer também nas opções prontas).
- Dias grandes calculam mais rápido.

**Rotas e envelopes**

- Cada rota tem uma letra. O envelope sai como `ROTA B  3/24`, sem nome de pessoa; o nome fica só na capa do maço e na folha da rota.
- "Quem leva?" em todas as rotas troca o nome sem recalcular e sem mudar os envelopes.
- O entregador a pé pode ter nome.
- A tela marca as rotas já abertas para impressão, diz quais imprimir de novo e avisa quando o cálculo ficou desatualizado.

**Intimações em PDF**

- Página que o app não consegue ler não some: aparece na revisão como "não lida", e a tela fecha a conta do que foi recebido.
- O PDF das rotas só abre depois que cada não lida for resolvida, descartada ou marcada "Vai separada".
- Entrega que está na planilha e no PDF de intimações sai com as páginas do PDF.
- O número não é impresso por cima de texto, imagem, desenho ou código de barras.

**Outros ajustes**

- Os dados da sessão agora somem depois de 10 horas sem uso (antes, 2 horas depois do envio).
- "Portão" de prédio no endereço não é mais confundido com a cidade de Portão.

Endereços: IBGE, CNEFE – Censo 2022. Dados do mapa © colaboradores do OpenStreetMap (ODbL). Fundo do mapa: Protomaps.
