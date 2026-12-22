# Robô CVM → Telegram

Robô automatizado que monitora as ofertas públicas de distribuição na CVM e
publica alertas em um canal do Telegram. Roda sozinho na infraestrutura do
GitHub Actions, sem servidor próprio nem PC ligado.

## O que ele monitora

Ofertas dos tipos:

- **CRA** — Certificado de Recebíveis do Agronegócio
- **CRI** — Certificado de Recebíveis Imobiliários
- **Debêntures**
- **Notas Comerciais** (e Notas Promissórias Comerciais)
- **Outros títulos de securitização** (inclui "Certificados de Recebíveis" sem qualificador)
- **CPR** — Cédula de Produto Rural (a CVM registra só a modalidade
  **Financeira**, a CPR-F)
- **FIAGRO** — cotas de Fundo de Investimento nas Cadeias Agroindustriais
- **Fundos de Infraestrutura** — cotas de FI-Infra
- **Ações**

Ficam **de fora de propósito**: cotas de FIDC, FII, FIP, FIF e Funcine.
Juntas elas são a maior parte das ofertas do SRE (só FIDC e FII passam de
50% do total) e afogariam o canal. Para incluir alguma, basta acrescentar
uma entrada em `PADROES_TIPO` — use antes o *censo de tipos* do modo
`inspecionar` para pegar a grafia exata.

Referência de volume, medida no censo de 25/08/2026 sobre as **2000 ofertas
mais recentes**: FIDC 776, CRI 262, FII 228, Debêntures 207, Notas
Comerciais 118, FIP 111, FIF 102, FIAGRO 71, CRA 51, Outros títulos de
securitização 40, Fundos de Infra 11, CPR 8, Ações 7, Certificados de
Recebíveis 6, Funcine 2. Com a configuração atual, o robô acompanha 781
dessas 2000 (~39%).

E acompanha o **ciclo de vida** de cada oferta — pode enviar **dois alertas**:

- 📥 **Novo pedido em análise** — quando o pedido entra na CVM;
- ✅ **Oferta registrada** — quando o registro é concedido.

Quem só quiser os alertas de registro pode mudar `ALERTAR_EM_ANALISE` para
`False` no topo do `cvm_telegram_bot.py`.

## O que vem em cada alerta

O alerta é organizado em 3 blocos (identificação · números-chave · contexto):

- **Emissor** (em destaque) e **tipo** da oferta
- **Devedor (risco)** — *só em CRA e CRI*, onde o emissor é a securitizadora
  e o risco de crédito real é do devedor lastro
- **Valor** e **data**
- **Vencimento**
- **Avaliação de risco** — *só na fase em análise*
- **Remuneração** — "máxima" (debêntures) ou genérica (CRA/CRI); e
  **remuneração final (pós bookbuilding)** quando a oferta é registrada
- **Amortização**
- **Coordenador líder** e **demais coordenadores do consórcio**
- **Rito**, **modalidade** e **situação**
- 🔗 **Link direto** para a página da oferta no sistema SRE

> Os campos de vencimento, avaliação de risco, remuneração e amortização vêm
> do endpoint `requerimento/{id}` (ver abaixo). Quando a CVM não preenche um
> campo, ele simplesmente não aparece no alerta.

-----

## Como funciona

A cada execução, o robô:

1. Consulta a **API do sistema SRE** (a mesma que alimenta a tela pública de
   consulta de ofertas), pedindo as ofertas mais recentes, ordenadas por data.
1. Filtra pelos tipos monitorados e classifica cada oferta em uma **fase**
   (em análise / registrada / ignorar), a partir do status.
1. Para cada oferta **nova**, busca os detalhes extras: os coordenadores do
   consórcio, os campos detalhados (vencimento, remuneração, amortização etc.)
   e, em CRA/CRI, o devedor.
1. Compara com o que já foi notificado antes (arquivo `estado_ofertas.json`).
1. Envia um alerta no canal do Telegram quando uma oferta **aparece** ou
   **muda de fase**.

### Fonte de dados — principal: API do SRE

O robô consome a API interna do sistema SRE
(`web.cvm.gov.br/sre-publico-cvm`). Vantagem: os dados são atualizados em
tempo quase real — sem a defasagem de dias do Portal de Dados Abertos.

Endpoints usados:

- `POST .../rest/sitePublico/pesquisar/detalhado` — lista paginada de ofertas.
- `GET  .../rest/sitePublico/pesquisar/infOferta/{id}` — detalhe da oferta
  (de onde sai o devedor).
- `GET  .../rest/sitePublico/pesquisar/participantes/{id}` — participantes
  da oferta (de onde saem os coordenadores do consórcio).
- `GET  .../rest/sitePublico/pesquisar/requerimento/{id}` — campos detalhados
  das séries (`camposCadastrados`): vencimento, avaliação de risco,
  remuneração (máxima/final), amortização etc.

**Atenção:** esta API é interna do site da CVM, não é documentada nem tem
contrato público de estabilidade. Pode mudar de formato sem aviso. Por isso
existe uma fonte de reserva (abaixo).

**Conexão que depende da máquina.** O GitHub sorteia uma máquina a cada
execução, e algumas não alcançam a CVM. Quando isso acontece, repetir na mesma
máquina não resolve. Por isso o robô tenta 2 vezes (`SRE_TENTATIVAS` no
workflow; o padrão do código é 5) e, se não conseguir, **pede uma execução nova,
em outra máquina**, até 3 trocas seguidas. A execução que falhou aparece em
**vermelho** na aba Actions; se a seguinte estiver verde, está resolvido.

### Modo reserva (degradado)

Se a API do SRE falhar em **todas** as tentativas de uma verificação, o robô
entra em "modo reserva": **não dispara alertas individuais** e preserva o
estado. Quando o SRE voltar, as ofertas reais surgidas no período são
capturadas normalmente na próxima verificação via SRE.

O aviso de "modo reserva" no Telegram só é enviado depois de
**`LIMIAR_AVISO_RESERVA` verificações CONSECUTIVAS falhando** (4 no workflow: a
execução original e as 3 trocas de máquina; o padrão do código é 2) — ou seja,
quando trocar de máquina não resolveu. Mesmo assim, no máximo um aviso a cada 12h. Um contador
(`falhas_consecutivas`) no estado é zerado assim que o SRE responde.

Esse aviso é **administrativo** (diagnóstico, não uma oferta real) e por isso
vai para **`TELEGRAM_ADMIN_CHAT_ID`** (DM privada com o bot), não para o
canal/grupo principal — assim quem está no grupo só recebe alertas de ofertas
de verdade. Se a variável não for configurada, cai de volta no
`TELEGRAM_CHAT_ID` normal (canal).

**Por que não usar o Portal de Dados Abertos como reserva ativa?** Porque
o Portal contém o histórico inteiro de ofertas e usa identificadores
diferentes dos do SRE — comparar com o estado salvo gera milhares de
falsos positivos (flood). Ainda dá pra inspecioná-lo manualmente via
`--inspect`, mas o `verificar` não o usa para alertar.

### Robustez

- **Comparação de estado.** A cada execução o robô re-verifica as ofertas
  recentes e compara com o estado salvo. Uma oferta que escape numa execução
  é capturada na seguinte — não há “perdeu o bonde”.
- **Deduplicação.** A mesma oferta não gera alertas repetidos, nem quando
  aparece mais de uma vez na listagem.
- **Filtro por status.** Pedidos cancelados, revogados, expirados, caducados
  etc. são ignorados.
- **Filtro por janela temporal.** Só considera ofertas dos últimos 45 dias
  (configurável) — evita re-notificar histórico antigo.
- **Estado persistente.** Cada execução só envia o que mudou desde a última;
  o estado fica no cache do GitHub Actions, sobrevivendo entre execuções.

-----

## Estrutura do projeto

```
.
├── cvm_telegram_bot.py            # o robô (é o que importa)
├── requirements.txt               # dependências
├── test_motor.py                  # testes (opcional, só para rodar localmente)
├── README.md                      # este arquivo
├── RODAR_NO_GITHUB_ACTIONS.md     # guia completo de setup
└── .github/workflows/cvm-robo.yml # agendamento e execução automatizada
```

-----

## Agendamento

O robô roda automaticamente pelo GitHub Actions, **só entre 07h e 24h
(horário de Brasília)** — de madrugada (00h-07h BRT) não há expediente na
CVM, então o agendamento fica em silêncio e não desperdiça tentativas:

- **Dias úteis, 07h-24h BRT:** ~29 tentativas por hora (a cada 2 min, exceto :00).
- **Fins de semana, 07h-24h BRT:** 6 tentativas por hora (movimento menor de ofertas).
- **Madrugada (00h-07h BRT), todos os dias:** nenhuma tentativa.

O `schedule:` do GitHub Actions pula muitas execuções sob carga (best
effort, sem SLA). Medindo run real por hora (jun/26), a taxa de acerto por
tentativa de madrugada era só ~2%, contra ~4-5% durante o dia — então em vez
de "saturar" o dia inteiro, a estratégia agora é **concentrar a densidade só
no horário que importa**, onde cada tentativa converte melhor e onde
ofertas realmente aparecem.

O agendamento é definido pelos `cron` no arquivo `.github/workflows/cvm-robo.yml`
(4 entradas, por causa da virada UTC↔BRT no fim do dia). Os horários do cron
são em UTC (Brasil = UTC−3).

-----

## Modos de execução

Da aba **Actions** do repositório, **Run workflow** → escolha um modo:

|Modo                  |Para quê                                                                                                                             |
|----------------------|-------------------------------------------------------------------------------------------------------------------------------------|
|`verificar`           |Verificação normal — é o que o agendamento usa. Envia alertas das ofertas novas.                                                     |
|`testar-telegram`     |Manda só uma mensagem de teste, para validar token e chat_id.                                                                        |
|`inspecionar`         |Consulta a API e mostra no log o que o robô está enxergando (status, contagem por tipo, exemplos de mensagem). Útil para diagnóstico.|
|`semear-silencioso`   |Marca todas as ofertas atuais da janela como “já-vistas” no estado, **sem disparar nada**. Útil ao adicionar uma nova categoria em `PADROES_TIPO` para não receber a rajada do histórico. |

Também é possível rodar localmente, para testes:

```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN="..."
export TELEGRAM_CHAT_ID="..."
export TELEGRAM_ADMIN_CHAT_ID="..."  # opcional — DM para avisos de modo reserva
python cvm_telegram_bot.py --inspect        # mostra o que o robô enxerga
python cvm_telegram_bot.py --test-telegram  # envia uma mensagem de teste
python cvm_telegram_bot.py --dry-run        # verifica mas imprime em vez de enviar
python cvm_telegram_bot.py                  # uma verificação real
```

-----

## Configurações no topo do `cvm_telegram_bot.py`

Tudo no bloco **CONFIGURAÇÃO**:

- **`PADROES_TIPO`** — quais tipos monitorar. Para acompanhar só CRI, por
  exemplo, deixe apenas a entrada do CRI no dicionário.
- **`ALERTAR_EM_ANALISE`** — `True` (padrão) ou `False`. Se `False`, o robô
  só envia o alerta ✅ de registro.
- **`STATUS_TERMINAIS`** / **`STATUS_REGISTRADA`** — palavras usadas para
  classificar a fase a partir do status da oferta.
- **`JANELA_DIAS`** — quantos dias para trás contam como “recente” (padrão: 45).
- **`QTD_OFERTAS_VERIFICAR`** — quantas ofertas recentes buscar por verificação
  (padrão: 200). Aumente se o robô ficar muito tempo parado.
- **`SRE_TENTATIVAS`** — quantas vezes tentar a coleta no SRE antes de cair em
  modo reserva (padrão: 5; o workflow usa 2 e troca de máquina).
- **`SRE_TIMEOUT`** — tupla `(connect, read)` em segundos (padrão: 15, 60).
  Connect curto para falhar rápido e partir para a próxima tentativa.
- **`LIMIAR_AVISO_RESERVA`** — nº de verificações consecutivas falhando antes
  de avisar no Telegram (padrão: 2; o workflow usa 4).

> Esses três últimos também podem ser sobrescritos por variáveis de ambiente
> de mesmo nome (ex.: `SRE_TENTATIVAS=8`).

-----

## Manutenção

- **O cache do GitHub Actions guarda o estado** (`estado_ofertas.json`) entre
  execuções. Não apague — apagar faz o robô tratar tudo como “primeira
  execução” (semeia sem notificar). Em uso normal, deixe quieto.
- **Inatividade de 60 dias (já tratado automaticamente).** O GitHub desativa
  workflows agendados em repositórios públicos depois de 60 dias sem nenhum
  commit — e como este robô guarda o estado no cache, ele nunca commita
  sozinho. Foi assim que o robô parou em 22/08/2026 (último commit em
  23/06, exatamente 60 dias antes). Hoje o workflow tem um passo de
  **keepalive** que empurra um commit vazio quando o repositório passa de 50
  dias parado, zerando o contador. Não precisa fazer nada.
  - Se mesmo assim o robô for desativado, o GitHub avisa por e-mail. Para
    reativar: aba **Actions** → workflow **Robô CVM → Telegram** → menu
    `···` → **Enable workflow**. Um commit novo **não** basta: depois de
    desativado, a reativação é manual.
  - Atenção ao **cache do estado**, que expira 7 dias sem acesso. Reativando
    dentro desse prazo, o robô continua de onde parou; passando disso, ele
    trata a volta como “primeira execução” (registra tudo sem notificar) e
    as ofertas do intervalo não são alertadas.
- **Se chegar um aviso de “modo reserva” no canal**, é sinal de que a API do
  SRE não respondeu em **4+ verificações seguidas**, em máquinas diferentes. Os alertas individuais ficam suspensos nesse intervalo. O aviso é
  repetido no máximo a cada 12h; se persistir por muitas horas, a API do SRE
  pode ter mudado e o robô precisa de revisão (rode `inspecionar` para
  diagnosticar). Falhas isoladas e transitórias **não** geram aviso — são
  absorvidas pelo retry e pelo limiar de falhas consecutivas.
- **Para diagnóstico**, rode o modo `inspecionar`: ele mostra no log se a API
  respondeu, os status encontrados, a contagem por tipo e exemplos de mensagem.
- **Para descobrir tipos novos**, use o *censo de tipos* que o `inspecionar`
  imprime no fim: ele varre uma janela larga (padrão 2000 ofertas / 730 dias,
  ajustável por `INSPECT_QTD` e `INSPECT_DIAS`) e lista os valores crus de
  `nomeValorMobiliario`, marcando quais já são monitorados. É de onde se tira
  a grafia exata para escrever um padrão novo em `PADROES_TIPO` — sem chutar.
  No censo de 25/08/2026, os tipos existentes e **não** monitorados eram:
  Cotas de FIDC, FII, FIP, FIF, FIAGRO, Fundos de Infra e Funcine, além de
  Ações.

-----

## Aviso

Ferramenta informativa, baseada em dados públicos da CVM. Não constitui
recomendação de investimento. Confirme sempre as informações na fonte oficial
antes de tomar qualquer decisão.