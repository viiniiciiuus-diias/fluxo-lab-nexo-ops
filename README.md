<img src="docs/logo-fluxo-lab.svg" alt="Fluxo Lab" width="168" height="40">

# Nexo Ops · sistemas de faturamento, fretes e logística

> **Fluxo Lab** é o meu portfólio: onde documento os sistemas que construo e uso no setor de faturamento de uma
> distribuidora, e o que aprendo nos cursos. **Nexo Ops** é a versão demonstrativa desses sistemas: cópia fiel do
> código, com empresa, clientes, CNPJs, transportadoras, pessoas e números **fictícios** (empresa inventada:
> *Nexo Ops Distribuidora*). Os dados são gerados na hora.

[English version](README.en.md)

## ▶ Comece aqui: https://viiniiciiuus-diias.github.io/fluxo-lab-nexo-ops/

Uma página só, que abre na hora (inclusive no celular), com o que cada sistema faz, as telas e os botões para a
demonstração ao vivo. **É o link para compartilhar.**

Demonstração ao vivo (dados fictícios): o portal tem o botão **Entrar como visitante**.

| Sistema | Endereço |
| --- | --- |
| Portal (login, perfis, mapa 3D do estoque) | https://portal-nexo-ops.onrender.com |
| Painel de faturamento | https://nexo-ops-faturamento.streamlit.app |
| Frete Analytics | https://nexo-ops-fretes.streamlit.app |

Os servidores são gratuitos e "dormem" sem visitas; o workflow `.github/workflows/manter-demo-acordada.yml`
visita o portal a cada 10 min e os painéis a cada 4 h para que estejam acordados quando alguém abrir.
Na demo pública, trocar senhas e mexer em usuários fica bloqueado (`CR_DEMO_PUBLICO=1`), para nenhum visitante
trancar a demo dos outros. Login manual, se preferir: `admin.demo` / `NexoOps#Portfolio2026`.

![Portal Nexo Ops: tela inicial](docs/prints/02_portal_inicio.png)

## O problema

O faturamento de uma distribuidora vive de arquivos soltos: XML e DANFE de cada nota fiscal, PDF de pedido
impresso do ERP, cotação de frete por WhatsApp, planilha de fretes atualizada à mão, romaneio no Word, canhoto
assinado no celular, boleto, arquivo CNAB. Nada conversava com nada, e cada pergunta ("esse pedido já faturou?",
"quanto gastamos de frete com quem?", "faltou boleto de alguma nota?") exigia abrir cinco pastas.

Estes sistemas leem esses arquivos **sem mexer neles**, guardam tudo num banco e mostram o dia em telas.

## Os sistemas

| Sistema | O que faz | Tecnologia |
| --- | --- | --- |
| [`analise_faturamento`](analise_faturamento) | Lê os XMLs das NF-e (e cancelamentos, inutilizações, cartas de correção, pedidos em PDF, DANFEs da filial), monta o banco e mostra faturamento, vendas, regiões, CFOPs, saúde dos dados, separação, o fluxo "Faturar", liberação de pedidos, consulta de pedido, produtos (marca, tipo, curva ABC), canceladas, vendedores, previsão do mês, devoluções (inclusive as notas emitidas pelo cliente), o financeiro (atrasos, protestos, cobrança do dia, arquivos CNAB), qualidade de clientes e a **Central de Análises** (filtro cruzado numa tela só) | Python, pandas, SQLite, Streamlit, Plotly |
| [`frete_analytics`](frete_analytics) | Cotações de frete (monta a mensagem, registra respostas, cobra quem não respondeu), análise das cotações, atualização da planilha de fretes, romaneios, saídas do dia, canhotos, agendamentos e ocorrências | Python, pandas, SQLite, Streamlit, openpyxl, python-docx |
| [`portal`](portal) | Porta de entrada única: login, perfis e permissões por página, registro de acesso assinado (não dá para apagar uma linha sem perceber), 2 etapas (TOTP), tela inicial "centro de comando", tema escolhido por pessoa (vale no portal e nos painéis), menu de módulos no topo e o **mapa 3D do estoque** (entrada por caixas) | Flask, waitress, three.js |
| [`renomeador_notas`](renomeador_notas) | Vigia a pasta de downloads e renomeia/organiza DANFE, XML, boleto, CC-e e pedidos (identifica pelo conteúdo, não pelo nome); separa PDFs de DANFEs e de boletos impressos em lote, um por nota | Python, watchdog, PyMuPDF |

Na empresa os quatro rodam num computador do faturamento e são abertos pela rede em `https://<servidor>/`:
o Caddy (HTTPS) pergunta ao portal se a pessoa pode abrir cada página antes de deixar chegar aos painéis.
Na demonstração cada sistema abre no seu endereço, para dar para ver **cada um separado e depois o portal**.

## Como rodar (5 minutos)

Precisa do **Python 3.14** (a versão em que tudo foi testado).

**Windows:** dê dois cliques em `iniciar_demo.bat` (na 1ª vez ele cria o ambiente e instala as dependências).

**Linux / Mac:**

```bash
./iniciar_demo.sh
```

Ou à mão, em qualquer sistema:

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Linux/Mac: .venv/bin/pip
.venv/Scripts/python iniciar_demo.py                # gera os dados (~1,5 min na 1ª vez) e sobe tudo
```

| Endereço | O quê |
| --- | --- |
| http://localhost:8600 | Portal Nexo Ops (login) |
| http://localhost:8601 | Painel de faturamento |
| http://localhost:8602 | Frete Analytics |

**Login de demonstração** (senha de todos: `NexoOps#Portfolio2026`):

| Usuário | Perfil | Vê |
| --- | --- | --- |
| `admin.demo` | Administrador | tudo, inclusive usuários, perfis e registro de acesso |
| `faturamento.demo` | Faturamento | todos os painéis e pode alterar dados |
| `logistica.demo` | Logística | romaneio, saídas, separação e estoque |
| `estoque.demo` | Gerenciador do estoque | mapa 3D (ver e editar) |
| `financeiro.demo` | Financeiro | faturamento, boletos e relatórios |
| `consulta.demo` | Consulta | só os resumos |

`python iniciar_demo.py --refazer` apaga os dados fictícios e gera de novo.

## Telas

| | |
| --- | --- |
| ![Login](docs/prints/01_portal_login.png) | ![Mapa 3D do estoque](docs/prints/03_portal_estoque_3d.png) |
| **Portal:** login com perfis; os logins de teste aparecem só no modo demonstração | **Mapa 3D do estoque:** 6 ruas × 32 prédios × 5 níveis, lido da planilha; edições pelo celular ficam num banco, com histórico |
| ![Visão geral](docs/prints/10_faturamento_visao_geral.png) | ![Vendas](docs/prints/11_faturamento_vendas.png) |
| **Faturamento:** do bruto ao líquido, com bonificação e impostos separados | **Vendas:** por dia, cliente, produto e vendedor |
| ![Regiões](docs/prints/12_faturamento_regioes.png) | ![Saúde dos dados](docs/prints/13_faturamento_saude_dos_dados.png) |
| **Regiões:** mapa por estado e cidade (contorno oficial do IBGE) | **Saúde dos dados:** buracos na numeração, boletos que faltam, notas fora da planilha de fretes |
| ![Faturar](docs/prints/14_faturamento_faturar.png) | ![Filial](docs/prints/15_faturamento_filial.png) |
| **Faturar:** mensagem da separação → liberado → NF, com a ficha do pedido | **Filial:** lê as DANFEs em PDF de outra filial (sem XML) |
| ![Frete Analytics](docs/prints/20_fretes_analise.png) | ![Cotações](docs/prints/21_fretes_cotacoes.png) |
| **Frete Analytics:** escolheu o menor preço? quanto custou não escolher? | **Cotações:** monta a mensagem, registra respostas e cobra quem não respondeu |
| ![Atualizar planilha](docs/prints/22_fretes_atualizar_planilha.png) | ![Saídas do dia](docs/prints/23_fretes_saidas_do_dia.png) |
| **Atualizar planilha:** prévia das linhas novas da planilha de fretes (só célula vazia) | **Saídas do dia:** romaneios, motorista, retorno e canhotos |

Mais prints em [`docs/prints`](docs/prints).

## Decisões técnicas (e o que foi descartado)

- **Os arquivos originais são só lidos.** XML, PDF e planilhas da rede nunca são movidos nem alterados. Cada
  arquivo lido fica registrado com nome, tamanho, data e **hash SHA-256**: rodar a importação de novo (ela roda
  a cada 5 minutos) não processa o mesmo documento duas vezes, e o mesmo conteúdo com outro nome é reconhecido.
- **SQLite em vez de um servidor de banco.** Um computador, poucos usuários, zero custo e backup = copiar um
  arquivo. Os bancos têm versão de esquema (migração automática, com backup antes de mudar a estrutura).
- **XML lido com `defusedxml`** (protege contra XML malicioso) e por **conteúdo**: cancelamento, inutilização
  e carta de correção são identificados pelo que está dentro, não pelo nome do arquivo.
- **Pedido ↔ nota fiscal sem número em comum.** O XML da NF-e não traz o número do pedido. O vínculo é CNPJ +
  valor + data, conferido pelos códigos dos produtos, em rodadas (cliente com dois pedidos iguais não "rouba"
  a nota do outro); quando não bate exato, vai para revisão humana.
- **"Faturamento" tem definição de negócio:** é o valor cobrado (o que vai no boleto), ou seja, o valor das
  notas de venda **menos** os itens bonificados dentro delas. A tela mostra o caminho do bruto ao líquido.
- **Planilha de fretes gravada pelo próprio Excel (xlwings)**, não pelo openpyxl: a planilha oficial tem
  tabelas dinâmicas, segmentação e modelo de dados que o openpyxl destruiria. O sistema só escreve em célula
  vazia, depois de uma prévia; descartado: reescrever o arquivo inteiro.
- **PDF de pedido lido pela posição das palavras** (pdfplumber): descrições longas transbordam por cima da
  coluna "UM" e a leitura em texto corrido embaralhava as letras. A validação confere quantidade × preço = total.
- **Segurança do portal:** senha com scrypt, bloqueio por tentativas, sessão com tempo ocioso e máximo, CSRF,
  cookies `__Host-` (HTTPS), CSP sem scripts de terceiros, 2 etapas (TOTP) opcional, registro de acesso em
  cadeia de hashes (assinado: dá para provar que ninguém apagou uma linha). Os painéis só escutam 127.0.0.1;
  da rede só se chega pelo Caddy, que pergunta ao portal (`forward_auth`). Descartado: Supabase/nuvem
  (os dados sairiam da empresa).
- **Mudar código com a produção em uso:** ambiente de homologação local (cópias dos bancos, pastas de teste e
  uma "guarda" que recusa gravar na rede) e promoção com backup. Fica fora deste repositório por ser
  infraestrutura da empresa.
- **Cores e acessibilidade:** paleta categórica conferida para daltonismo (protanopia, deuteranopia,
  tritanopia) e contraste AA nos temas claro e escuro.

## Como o portfólio foi montado (e por que é seguro publicar)

1. Só o **código versionado** dos repositórios privados foi copiado. Nenhum banco, XML, PDF, planilha, log,
   backup, certificado ou chave.
2. `ferramentas/anonimizar.py` trocou nomes de empresa, clientes, CNPJs, transportadoras, pessoas, endereços
   de rede e do ERP por fictícios (a lista de termos reais ficou **fora** do repositório: ela própria seria
   dado sensível). Depois, uma varredura por todos esses termos voltou vazia.
3. `demo/gerar_dados.py` (semente fixa) cria uma "rede" falsa em `demo_dados/`: ~2.100 NF-e em XML de 12 meses,
   cancelamentos, inutilizações, cartas de correção, pedidos em PDF, DANFEs da filial, boletos, canhotos e as
   planilhas. Em seguida roda **a importação do próprio sistema**, então o banco sai igual ao do uso real.
   O que na empresa é digitado nas telas (cotações, romaneios, agendamentos, separação, usuários) é gravado
   pelas mesmas funções que as telas usam.
4. No modo demonstração (`CR_DEMO=1`): sem HTTPS obrigatório, o robô que baixa pedidos do ERP não liga, e a
   gravação da planilha pelo Excel fica desligada quando não há Excel (a prévia continua).

Visual: o sistema real usa a identidade da empresa (vermelho). Aqui a identidade é a do portfólio, Fluxo Lab:
azul-marinho `#142B4A`, ciano `#20C5D8` e fundo `#F4F7FA`, com logos SVG próprios (Fluxo Lab e Nexo Ops). O ciano
é cor de destaque; texto e botões usam o azul-marinho e um ciano mais fechado (`#0B7383`) para manter o contraste.

## Testes

```bash
cd analise_faturamento && ../.venv/Scripts/python -m pytest -q    # idem em frete_analytics, portal, renomeador_notas
python demo/conferir_telas.py                                         # abre todas as páginas dos painéis sem navegador
```

681 testes (383 + 151 + 90 + 57) passando, com dados sintéticos; `demo/conferir_telas.py` abre as 33 páginas
dos dois painéis com os dados da demonstração e acusa qualquer erro.

## Publicar online de graça

- **Painéis → Streamlit Community Cloud** (share.streamlit.io): "New app", este repositório, *Main file path*
  `analise_faturamento/dashboard/app.py` (e outro app com `frete_analytics/src/app.py`), Python 3.14. Na 1ª
  abertura o painel gera os dados fictícios sozinho (~1,5 min). Para deixar o visitante testar os botões que
  gravam, ponha `CR_DEMO_ALTERAR = "1"` em *Secrets*.
- **Portal → Render** (render.com): "New Blueprint" com este repositório (usa o `render.yaml`). Troque as
  variáveis `CR_URL_FATURAMENTO` e `CR_URL_FRETES` pelos endereços dos painéis publicados.
- No plano gratuito os serviços "dormem" sem uso: a primeira visita demora um pouco e os dados voltam ao
  estado inicial.

## Estrutura

```
analise_faturamento/   painel de faturamento + importação dos XMLs (scripts/)
frete_analytics/       painel de fretes (src/), cotações, romaneios, planilha
portal/                login, perfis, registro de acesso e mapa 3D do estoque (servidor/)
renomeador_notas/      organizador de arquivos baixados do ERP
demo/                  gerador de dados fictícios, teste das telas e prints
ferramentas/           script de anonimização usado para montar o portfólio
iniciar_demo.py        sobe os três sistemas com um comando
```

Licença MIT. Feito por quem trabalha no faturamento e aprendeu Python, SQL e dados construindo isto.
