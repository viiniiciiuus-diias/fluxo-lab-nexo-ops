# Diário de conteúdo · Fluxo Lab

Uma publicação principal por semana no LinkedIn e no Instagram, mostrando a evolução do **Nexo Ops** (os sistemas,
com dados fictícios), os problemas que eles resolvem, as decisões técnicas e os estudos.

- Portfólio (link para usar nos posts): https://viiniiciiuus-diias.github.io/lumora-faturamento-portfolio/
- Peças de cada semana: `conteudo/semana-NN/` (`slides.html` → `python conteudo/gerar_pecas.py semana-NN` gera os PNGs
  1080 × 1350 e o `carrossel.pdf`).

## Como usar

1. Toda segunda: escolha o tema da semana (lista no fim), copie o **modelo** e preencha.
2. Mude o **status** conforme anda: `ideia` → `em preparação` → `pronto` → `publicado`.
3. Depois de publicar, preencha a **data** e os **links** de cada rede.
4. Antes de publicar, passe pelo **checklist de segurança**. Sempre.

### Identidade

| | |
| --- | --- |
| Marca do portfólio | **Fluxo Lab**: o laboratório onde documento o que construo e aprendo |
| Sistema demonstrativo | **Nexo Ops**: mesmo código dos sistemas reais, empresa e dados fictícios |
| Cores | azul-marinho `#142B4A` (texto, fundos fortes), ciano `#20C5D8` (destaque, linhas de fluxo), fundo `#F4F7FA`. Texto ciano só sobre o azul-marinho; sobre o fundo claro use `#0B7383` |
| Fonte das peças | IBM Plex Sans (títulos e texto), IBM Plex Mono só para nomes de arquivo |
| Tom | primeira pessoa, direto, concreto. Mostra o problema, o que foi feito e o que aprendi. Sem "revolucionei", sem números que eu não medi |

### Pilares (alternar ao longo do mês)

1. **Construção:** uma funcionalidade nova ou melhorada, com a tela.
2. **Problema da operação:** a dor do dia a dia que motivou o sistema (antes/depois).
3. **Decisão técnica:** por que escolhi um caminho e o que descartei.
4. **Estudos:** curso em andamento, certificado concluído e onde apliquei o que aprendi.
5. **Bastidores:** testes, erros, o que deu errado e como corrigi.

### Checklist de segurança (antes de cada publicação)

- [ ] Imagens só da **demonstração Nexo Ops** (`docs/prints/` ou gravação da demo), nunca do sistema da empresa.
- [ ] Nenhum nome real de empresa, cliente, transportadora, pessoa, CNPJ, placa, e-mail, caminho de rede ou endereço interno.
- [ ] Nenhuma janela do ERP, do WhatsApp, de e-mail ou da pasta da rede no fundo da tela ou da gravação.
- [ ] Barra do navegador sem favoritos ou abas com nomes da empresa (use uma janela anônima para gravar).
- [ ] Números citados no texto conferidos na demo (são fictícios: não apresentar como resultado da empresa).
- [ ] Nada de "economizei X horas" ou "reduzi X%" sem ter medido.

### Hashtags (base, use poucas)

- LinkedIn (3 a 5): `#Python #SQL #AnaliseDeDados #Automacao #Faturamento`
- Instagram (8 a 12): `#python #sql #analisededados #automacao #streamlit #dados #programacao #faturamento #logistica #portfoliodev #aprendendoaprogramar`

---

## Semana 01 · Apresentando o Fluxo Lab e o Nexo Ops

| Campo | |
| --- | --- |
| Status | **pronto** |
| Pilar | Construção + apresentação |
| Objetivo | Apresentar a marca, explicar o que é o Nexo Ops e por que vou documentar a evolução toda semana |
| Plataformas e formato | LinkedIn: post com documento (PDF do carrossel) ou imagem única (slide 1). Instagram: carrossel de 7 slides |
| Material visual | `conteudo/semana-01/slide-01.png` a `slide-07.png` e `carrossel.pdf` (capturas reais da demo, dados fictícios) |
| Chamada para ação | Acompanhar a evolução e mandar sugestões |
| Data de publicação | _preencher_ |
| Link LinkedIn | _preencher_ |
| Link Instagram | _preencher_ |

### LinkedIn

> Trabalho no faturamento de uma distribuidora e, nos últimos meses, comecei a construir sistemas para resolver
> problemas do meu próprio dia a dia.
>
> Antes, cada pergunta simples exigia abrir várias pastas: esse pedido já virou nota fiscal? Faltou o boleto de alguma
> nota? Quanto custou o frete com cada transportadora? Os dados existiam, só não conversavam: XML de nota, PDF de pedido,
> cotação por WhatsApp e planilha preenchida à mão.
>
> Fui aprendendo Python e SQL enquanto construía. Hoje são quatro sistemas que rodam no trabalho:
> - um portal com login e perfis, em que cada pessoa vê só o que o trabalho dela precisa;
> - um painel de faturamento que importa os XMLs das notas a cada 5 minutos, sem processar o mesmo arquivo duas vezes;
> - um painel de fretes que registra as cotações e mostra se o menor preço foi o escolhido;
> - um organizador que renomeia os arquivos baixados do ERP pelo conteúdo, não pelo nome.
>
> Como não posso mostrar os dados da empresa, criei o **Nexo Ops**: o mesmo código, com uma empresa e dados 100%
> fictícios. Dá para abrir e entrar como visitante.
>
> E criei o **Fluxo Lab**, onde vou documentar toda semana o que estou construindo, as decisões técnicas, os erros e o
> que aprendo nos cursos.
>
> Portfólio e demonstração: https://viiniiciiuus-diias.github.io/lumora-faturamento-portfolio/
>
> Se você trabalha com dados, automação ou operação, vou gostar de trocar ideias. Sugestões sobre o que melhorar são
> muito bem-vindas, e se quiser acompanhar a evolução, é só me seguir por aqui.
>
> #Python #SQL #AnaliseDeDados #Automacao #Faturamento

**Como postar no LinkedIn:** "Começar publicação" → ícone de documento → envie `carrossel.pdf` com o título
"Fluxo Lab · Nexo Ops: arquivos soltos viram fluxo de trabalho". Se preferir imagem única, use `slide-01.png`.
O link vai no texto (o LinkedIn mostra a prévia da página).

### Instagram (carrossel)

**Capa (slide 1):** "Arquivos soltos viram fluxo de trabalho." + o diagrama dos arquivos entrando no Nexo Ops.

**Sequência:**
1. Capa: arquivos soltos viram fluxo de trabalho.
2. O problema: três perguntas que abriam várias pastas.
3. O que construí: os quatro sistemas, uma linha cada.
4. Tela real do portal: um endereço só, cada perfil vê o que precisa.
5. Tela real da Saúde dos dados: o sistema aponta o que está faltando.
6. Tela real do Frete Analytics: cada cotação fica registrada.
7. Fechamento: Nexo Ops é a versão para mostrar; o Fluxo Lab vai registrar a evolução toda semana.

**Legenda:**

> Trabalho no faturamento e comecei a construir sistemas para o meu próprio dia a dia. 🧩
>
> Os dados existiam, só não conversavam: XML de nota, PDF de pedido, cotação por WhatsApp e planilha.
> Hoje são 4 sistemas em Python que leem esses arquivos e respondem em telas.
>
> O Nexo Ops é a versão para mostrar: mesmo código, dados 100% fictícios. Dá para entrar como visitante (link na bio).
>
> No Fluxo Lab vou registrar toda semana o que construo e o que aprendo. Acompanha e me conta o que você melhoraria. 👇
>
> #python #sql #analisededados #automacao #streamlit #dados #programacao #faturamento #portfoliodev

**Link na bio:** https://viiniiciiuus-diias.github.io/lumora-faturamento-portfolio/

**Se preferir Reel (opcional, outro dia):** grave a tela do celular em 20–30 s: abrir a vitrine → "Abrir o portal" →
"Entrar como visitante" → tocar em Saúde dos dados. Texto na tela: "Do arquivo solto ao painel". Siga o checklist
(janela anônima, sem notificações).

---

## Modelo (copiar para cada semana)

```markdown
## Semana NN · <tema>

| Campo | |
| --- | --- |
| Status | ideia / em preparação / pronto / publicado |
| Pilar | Construção / Problema da operação / Decisão técnica / Estudos / Bastidores |
| Objetivo | <o que a pessoa deve entender ou sentir depois do post> |
| Plataformas e formato | LinkedIn: <texto, imagem, documento, vídeo>. Instagram: <carrossel, Reel, imagem> |
| Material visual | <arquivos em conteudo/semana-NN/ ou capturas a fazer, com o que deve e o que não deve aparecer> |
| Chamada para ação | <comentar, sugerir, acompanhar, abrir a demo> |
| Data de publicação | |
| Link LinkedIn | |
| Link Instagram | |

### LinkedIn
> <legenda>
>
> #Tag1 #Tag2 #Tag3

### Instagram
**Capa:** <texto do slide 1>
**Sequência:** 1. … 2. … 3. …
**Legenda:**
> <legenda curta>
>
> #tags
```

---

## Próximas semanas (ideias, com rascunho)

### Semana 02 · O XML da nota não traz o número do pedido
- **Status:** ideia · **Pilar:** decisão técnica
- **Objetivo:** mostrar raciocínio técnico com um problema real e simples de entender.
- **Formato:** LinkedIn texto + diagrama; Instagram carrossel (5 slides).
- **Visual:** diagrama pedido (CNPJ, valor, data, produtos) → regra → nota fiscal; captura da ficha do pedido no Faturar (demo).
- **Rascunho:** "Para saber se um pedido já faturou, eu precisava ligar o pedido à nota. Só que o XML da nota fiscal não traz
  o número do pedido. A solução foi casar CNPJ, valor e data, conferindo os códigos dos produtos; quando não bate exato,
  o sistema não chuta: manda para revisão humana."
- **CTA:** "Como você resolveria? Já passou por algo parecido?"

### Semana 03 · Antes e depois: a Saúde dos dados
- **Status:** ideia · **Pilar:** problema da operação
- **Formato:** Instagram Reel (gravação de tela, 20–30 s); LinkedIn vídeo curto ou imagem.
- **Visual:** gravar a página Saúde dos dados da demo passando pelas abas (Buracos na numeração, Boletos pendentes).
- **Rascunho:** "Uma nota com número pulado ou um boleto que não foi gerado só aparecia quando alguém reclamava. Agora o painel
  mostra o que falta assim que a nota entra."
- **CTA:** "O que mais você colocaria num painel de conferência?"

### Semana 04 · O que estou estudando
- **Status:** ideia · **Pilar:** estudos
- **Formato:** LinkedIn texto + imagem do certificado ou do curso; Instagram imagem única ou carrossel curto.
- **Visual:** print do certificado (sem dados pessoais além do nome) ou da página do curso.
- **Preencher:** curso, plataforma, carga horária, o que aprendi e **onde já usei no Nexo Ops** (ex.: a aula de SQL virou
  a consulta X). Só citar cursos e certificados reais.
- **CTA:** "Que curso você recomendaria a seguir?"

### Semana 05 · Login, perfis e registro de acesso assinado
- **Status:** ideia · **Pilar:** decisão técnica
- **Rascunho:** explicar em linguagem simples: senha guardada só como hash, cada perfil vê só o que precisa e o registro de
  acesso em que cada linha "assina" a anterior (se alguém apagar uma, a verificação acusa).
- **Visual:** capturas da tela de entrada e de Registro de acesso (demo).

### Semana 06 · Mapa 3D do estoque
- **Status:** ideia · **Pilar:** construção
- **Formato:** Reel (o mais visual de todos): gravar o mapa girando, escolher uma rua, abrir uma posição.
- **Rascunho:** "960 posições do estoque viraram um mapa 3D a partir da planilha que a equipe já usava. A planilha continua
  sendo a base; as edições pelo celular ficam registradas à parte."

### Semana 07 · Por que o sistema só escreve em célula vazia
- **Status:** ideia · **Pilar:** decisão técnica / bastidores
- **Rascunho:** a planilha oficial tem tabelas dinâmicas que a biblioteca comum destruiria; por isso o sistema grava pelo
  próprio Excel, mostra uma prévia e só escreve em célula vazia. Lição: automatizar respeitando o processo das pessoas.

### Semana 08 · 384 testes automáticos
- **Status:** ideia · **Pilar:** bastidores
- **Rascunho:** por que escrevo testes mesmo sendo iniciante, um bug que um teste pegou antes de chegar ao trabalho
  (contar um caso real, sem dados da empresa).
- **Visual:** captura do terminal com os testes passando (sem caminhos com nomes reais).

### Semana 09 · Antes e depois dos nomes de arquivo (renomeador)
- **Status:** ideia · **Pilar:** problema da operação
- **Visual:** o quadro "antes → depois" da vitrine (nomes fictícios).

### Semana 10 · Retrospectiva do mês
- **Status:** ideia · **Pilar:** bastidores
- **Rascunho:** o que entrou no Nexo Ops no mês, o que aprendi nos cursos e o próximo passo (sem prometer prazo).

---

## Cursos e certificados (registrar aqui; só itens reais)

| Curso | Plataforma | Situação | Início | Conclusão | Certificado (link) | Onde apliquei |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |

## Registro de publicações

| Semana | Tema | Data | LinkedIn | Instagram | Observações (comentários, ajustes) |
| --- | --- | --- | --- | --- | --- |
| 01 | Apresentando o Fluxo Lab e o Nexo Ops | | | | |
