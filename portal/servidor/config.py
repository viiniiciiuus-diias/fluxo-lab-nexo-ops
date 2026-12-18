"""Configuração do portal: caminhos, tempos de sessão e catálogo das páginas.

O catálogo lista todas as páginas dos dois painéis. Cada página vira uma
permissão ("faturamento/Vendas"), e os perfis são conjuntos de permissões.
Os painéis mandam o id da página ao portal, que responde se o usuário pode
abrir. Página nova num painel = acrescentar aqui (senão só o Administrador vê).
"""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DADOS = Path(os.environ.get("CR_PORTAL_DADOS", RAIZ / "data"))
BANCO = DADOS / "portal.db"
LOGS = RAIZ / "logs"

# Portfólio: CR_DEMO=1 = modo demonstração (dados fictícios, http://localhost, painéis abertos à parte).
# Na empresa o portal fica atrás do Caddy (HTTPS) e os painéis só respondem por ele; ver README.
DEMO = os.environ.get("CR_DEMO") == "1"
DEMO_SENHA = os.environ.get("CR_DEMO_SENHA") or "NexoOps#Portfolio2026"   # documentada no README (dados fictícios)
# Demonstração publicada na internet: bloqueia o que deixaria um visitante trancar a demo para os outros.
DEMO_PUBLICO = DEMO and os.environ.get("CR_DEMO_PUBLICO") == "1"
# Endereço interno (só esta máquina). O Caddy é a única porta de entrada da rede.
# CR_PORTAL_HOST=0.0.0.0 só para publicar a demonstração (ex.: Render).
HOST = os.environ.get("CR_PORTAL_HOST") or "127.0.0.1"
# As portas mudam só na homologação (23/11: portal\homologacao.py sobe o portal em 8513 e os
# painéis em 8511/8512); sem as variáveis, valem as da produção.
PORTA = int(os.environ.get("CR_PORTAL_PORTA") or os.environ.get("PORT") or 8500)
PORTA_FATURAMENTO = int(os.environ.get("CR_PORTA_FATURAMENTO") or 8501)
PORTA_FRETES = int(os.environ.get("CR_PORTA_FRETES") or 8502)
# CR_HOMOLOGACAO=1: ambiente de teste (cópias dos bancos). Todas as telas mostram a faixa.
HOMOLOGACAO = os.environ.get("CR_HOMOLOGACAO") == "1"

# Sessão (padrão de mercado para sistema interno com dados financeiros)
SESSAO_OCIOSA_MIN = 30        # sem uso por 30 min: sai sozinho
SESSAO_MAXIMA_HORAS = 12      # mesmo em uso, entra de novo depois de 12 h
# 30/11 (usuário): "Manter conectado neste aparelho" no login: parado não sai mais em 30 min, só no fim das 12 h
# (um turno). Para o celular do empilhador não pedir senha a cada etiqueta.
SESSAO_OCIOSA_MANTER_MIN = SESSAO_MAXIMA_HORAS * 60
COOKIE_TEMA = "cr_tema"          # 25/11: tema claro/escuro, o mesmo cookie dos painéis
TEMAS = ("claro", "escuro")
COOKIE_SESSAO = "__Host-cr_sessao"   # __Host-: só HTTPS, só este endereço
COOKIE_CSRF = "__Host-cr_csrf"
COOKIE_SEGURO = True
if DEMO and os.environ.get("CR_DEMO_HTTPS") != "1":   # demonstração em http://localhost: cookie sem o prefixo __Host-
    COOKIE_SESSAO, COOKIE_CSRF, COOKIE_SEGURO = "cr_sessao", "cr_csrf", False

# Proteção contra adivinhar senha
TENTATIVAS_MAX = 5            # erros seguidos no mesmo usuário
BLOQUEIO_MIN = 15             # tempo de bloqueio do usuário
TENTATIVAS_IP_MAX = 20        # erros do mesmo computador em 15 min (vários usuários)

SENHA_MIN = 12

# Permissões que não são páginas
ALTERAR_DADOS = "alterar_dados"
ADMIN = "admin"
# Baixa de saída dos romaneios (12/11): única gravação permitida também de OUTROS
# PCs da rede, para a logística. Só vale para quem tiver esta permissão.
REGISTRAR_SAIDA = "registrar_saida"
# Romaneio do nosso carro e dos Correios (12/11, usuário): a logística faz de
# qualquer PC; romaneio de transportadora continua só neste computador.
ROMANEIO_LOGISTICA = "romaneio_nosso_carro"
# Agenda de entrega (17/11, usuário): a logística atualiza de qualquer PC.
AGENDAR_ENTREGAS = "agendar_entregas"
# Rascunho do e-mail de agendamento (18/11, usuário): o perfil Faturamento usa de outro PC.
# Mostra destinatários, assunto, corpo e baixa a DANFE e o XML no PC de quem está usando.
EMAIL_AGENDAMENTO = "email_agendamento"
# Separação e conferência dos pedidos (23/11, usuário): a logística anota início, fim e a entrega
# ao faturamento de qualquer PC (página Separação de pedidos).
SEPARAR_PEDIDOS = "separar_pedidos"
# Gravações de fretes de QUALQUER PC da rede, por pessoa (24/11, usuário: carla.mendes). Sem elas, só
# este computador (alterar_dados) grava. Nomes iguais aos de frete_analytics/src/utils/acesso.py.
REGISTRAR_COTACOES = "registrar_cotacoes"
ROMANEIO_TRANSPORTADORA = "romaneio_transportadora"
ATUALIZAR_PLANILHA = "atualizar_planilha"
ROBO_PEDIDOS = "robo_pedidos"   # 26/11: ligar/desligar o robô e "Baixar pedidos agora" de outro PC
# Painel financeiro (02/12, fase 1): dar "OK, conferido" na NF à vista/LINK PGTO sem pagamento lançado nas planilhas
# do financeiro, de qualquer PC (perfil Financeiro). Sem ela, só este computador (alterar_dados).
CONFERIR_PAGAMENTOS = "conferir_pagamentos"
# 02/12 (usuário): "Marcar como pago" (à vista/LINK PGTO) de qualquer PC; grava UMA linha na planilha do financeiro.
REGISTRAR_PAGAMENTO = "registrar_pagamento"
# 04/12 (usuário): página Devoluções; marcar nota de devolução/troca de qualquer PC (perfis Faturamento e Financeiro)
REGISTRAR_DEVOLUCOES = "registrar_devolucoes"
# 11/12 (usuário): liberação de pedidos pelo portal (substitui a mensagem do WhatsApp) e o aviso para a logística
# (caixa no canto; urgente em vermelho no meio da tela até o ciente). Nomes iguais aos de tela_liberacoes.py.
LIBERAR_PEDIDOS = "liberar_pedidos"
AVISO_LIBERACOES = "aviso_liberacoes"
# 14/12 (usuário): aviso de pedido liberado PARA FATURAR (a logística terminou a separação), em qualquer PC: caixa
# nos dois painéis e notificação do Windows pelo navegador. Nome igual ao de aviso_faturar.py (nos dois painéis).
AVISO_FATURAR = "aviso_faturar"
# Mapa do estoque (26/11, usuário): página do próprio portal em /estoque. Ver = o mapa; editar = quantidade,
# mover/tirar/colocar e marcar recontagem (gerenciador do estoque, inclusive pelo celular na rede).
VER_ESTOQUE = "ver_estoque"
EDITAR_ESTOQUE = "editar_estoque"
# A planilha de estoque é só LIDA; as edições ficam em estoque.db (ver servidor/estoque.py).
ESTOQUE_PLANILHA = Path(os.environ.get("CR_PLANILHA_ESTOQUE")
                        or RAIZ.parent / "demo_dados" / "estoque" / "MAPA DO ESTOQUE (DEMO).xlsx")
ESTOQUE_BANCO = DADOS / "estoque.db"

# (app, id da página, título, grupo, descrição)
# 14/12 (revisão de UX, usuário): grupos pelo fluxo de trabalho. A ordem e os ícones do menu lateral estão em
# ORGANIZACAO, nos utils/portal.py dos dois painéis (MUDAR NOS TRÊS).
PAGINAS = [
    ("faturamento", "inicio", "Faturamento", "Vendas e análises", "Visão geral do faturamento do mês"),
    # 17/12 (usuário): uma tela com os números do negócio, clicando num gráfico filtra os outros
    ("faturamento", "Central_de_Analises", "Central de Análises", "Vendas e análises",
     "Faturamento, vendedores, UFs, produtos e frete numa tela, com filtro pelo clique"),
    ("faturamento", "Vendas", "Vendas", "Vendas e análises", "Vendas por cliente, produto e vendedor"),
    ("faturamento", "Vendedores", "Vendedores", "Vendas e análises", "Faturamento por vendedor, clientes e carteira parada"),
    ("faturamento", "Produtos", "Produtos", "Vendas e análises", "Vendas por produto, marca, tipo, tamanho e embalagem"),
    ("faturamento", "Previsao", "Previsão", "Vendas e análises", "Previsão de fechamento do mês, com faixa e validação"),
    ("faturamento", "Transferencias", "Transferências", "Notas e exceções", "Transferências entre filiais"),
    ("faturamento", "Bonificacoes", "Bonificações", "Notas e exceções", "Bonificações enviadas"),
    ("faturamento", "CFOPs", "CFOPs", "Notas e exceções", "Operações por CFOP"),
    ("faturamento", "Regioes", "Regiões", "Vendas e análises", "Vendas por estado e cidade"),
    ("faturamento", "Relatorios", "Relatórios", "Vendas e análises", "Relatórios em Excel e PDF"),
    ("faturamento", "Resumo_do_dia", "Resumo do dia", "Hoje", "O dia em uma página, pronto para copiar"),
    ("faturamento", "Saude_dos_Dados", "Saúde dos dados", "Hoje", "Pendências: buracos, boletos, CNAB, erros"),
    # 25/11: Fila de pedidos virou a aba "Fila de pedidos" do Faturar
    ("faturamento", "Separacao_de_Pedidos", "Separação de pedidos", "Pedidos",
     "Pedidos sem NF, separação e conferência"),
    ("faturamento", "Liberacao_de_Pedidos", "Liberação de pedidos", "Pedidos",     # 11/12 (usuário)
     "Liberar pedido (urgente em vermelho), ciente da logística e situação de cada um"),
    ("faturamento", "Faturar", "Faturar", "Pedidos",
     "Colar a mensagem do grupo, liberar para faturar, fila do robô e o pedido inteiro"),
    ("faturamento", "Consultar_Pedido", "Consultar pedido", "Pedidos",           # 16/12 (usuário)
     "Ficha completa de um pedido ou NF: situação, itens, boletos, observações e linha do tempo"),
    ("faturamento", "Devolucoes", "Devoluções", "Notas e exceções",
     "Nota refeita depois de uma devolução do cliente (troca): fora do faturamento"),
    ("faturamento", "Canceladas", "Canceladas", "Notas e exceções",       # 10/12 (usuário): lugar próprio das canceladas
     "Notas canceladas e inutilizadas pela data do cancelamento: pedido, situação e boleto"),
    ("faturamento", "Fitora", "Fitora", "Filial e estoque", "Painel da filial Fitora"),
    ("faturamento", "Exportacao", "Exportação", "Notas e exceções", "Notas de exportação: países e produtos"),
    ("faturamento", "Fretes", "Fretes x faturamento", "Expedição e fretes", "Frete sobre o faturamento"),
    # 02/12: painel financeiro (fase 1). Só Administrador e Financeiro (usuário: o perfil Faturamento não vê)
    ("faturamento", "Financeiro", "Financeiro", "Financeiro",
     "Títulos em atraso, pedidos à vista e LINK PGTO (planilhas do financeiro)"),
    # 07/12 (usuário): página focada na cobrança diária. Só o perfil Financeiro (e o Administrador)
    ("faturamento", "Cobranca", "Cobrança do dia", "Financeiro",
     "Quem cobrar hoje, por cliente: texto pronto e retorno do contato"),
    # 15/12 (usuário: qualidade de clientes, 1ª versão). Só Administrador e Financeiro (sugestão, nada bloqueia)
    ("faturamento", "Qualidade_Clientes", "Qualidade de clientes", "Financeiro",
     "Nota de 0 a 100 e recomendação explicada para liberar pedidos"),
    ("fretes", "inicio", "Frete Analytics", "Expedição e fretes", "Análise dos fretes e das cotações"),
    ("fretes", "Cotacoes", "Cotações", "Expedição e fretes", "Nova cotação, em aberto e indicadores"),
    ("fretes", "Atualizar_planilha", "Atualizar planilha", "Expedição e fretes", "Linhas novas da aba Fretes"),
    ("fretes", "Rateio_de_frete", "Rateio de frete", "Expedição e fretes", "Dividir um frete entre notas"),
    ("fretes", "Ocorrencias", "Ocorrências", "Expedição e fretes", "Atrasos, avarias e descontos"),
    ("fretes", "Romaneio", "Romaneio de entrega", "Expedição e fretes", "Romaneio das transportadoras (.docx)"),
    ("fretes", "Saidas_do_dia", "Saídas do dia", "Expedição e fretes", "Confirmar a saída dos romaneios"),
    ("fretes", "Agendamentos", "Agendamentos", "Pedidos", "Agenda de entrega (Bazar Estrela)"),   # 04/12: no Controle (logística)
]

APPS = {"faturamento": PORTA_FATURAMENTO, "fretes": PORTA_FRETES}


def permissao_pagina(app, pagina):
    return f"{app}/{pagina}"


# Demonstração: cada painel tem endereço próprio (local ou publicado no Streamlit Community Cloud).
URLS_DEMO = {"faturamento": os.environ.get("CR_URL_FATURAMENTO") or "http://localhost:8601/",
             "fretes": os.environ.get("CR_URL_FRETES") or "http://localhost:8602/"}


def url_pagina(app, pagina):
    if DEMO and app in URLS_DEMO:
        base = URLS_DEMO[app].rstrip("/") + "/"
        return base if pagina == "inicio" else base + pagina
    return f"/{app}/" if pagina == "inicio" else f"/{app}/{pagina}"


def menu_do_usuario(permissoes):
    """Páginas liberadas, por grupo, na ordem de PAGINAS (menu lateral dos painéis, 23/11)."""
    grupos = {}
    for app_, pag, titulo, grupo, _descricao in PAGINAS:
        if permissao_pagina(app_, pag) in permissoes:
            grupos.setdefault(grupo, []).append(
                {"app": app_, "pagina": pag, "titulo": titulo, "url": url_pagina(app_, pag)})
    for app_, pag, titulo, grupo, _descricao, permissao, url in PAGINAS_PORTAL:
        if permissao in permissoes:
            grupos.setdefault(grupo, []).append({"app": app_, "pagina": pag, "titulo": titulo, "url": url})
    return [{"grupo": g, "itens": itens} for g, itens in grupos.items()]


# Páginas do próprio portal (não dos painéis): (app, id, título, grupo, descrição, permissão, endereço)
PAGINAS_PORTAL = [
    ("portal", "estoque", "Mapa do estoque", "Filial e estoque",
     "Armazém em 3D: onde está cada produto, validade e recontagem", VER_ESTOQUE, "/estoque"),
]


TODAS_PAGINAS = [permissao_pagina(a, p) for a, p, *_ in PAGINAS]

# 03/12 (usuário): sub-liberação por aba. Permissão "<app>/<página>#<chave>"; a página continua sendo a permissão
# principal (sem ela, nada da página). Regra nos painéis (utils/portal.py, abas_liberadas): se nenhuma aba de um grupo
# está marcada para a pessoa, ela vê todas as do grupo; marcando alguma, só as marcadas. As chaves são as mesmas do
# código das páginas (MUDAR NOS DOIS).
ABAS_DAS_PAGINAS = {
    "faturamento/Saude_dos_Dados": [
        ("hoje", "Notas de hoje"), ("canceladas", "Canceladas"), ("erros", "Erros da importação"),
        ("buracos", "Buracos na numeração"), ("sem_transp", "Vendas sem transportadora"),
        ("boletos", "Boletos pendentes"), ("atualizacoes", "Atualizações"), ("fora_fretes", "Fora da aba Fretes"),
        ("cnab", "CNAB x boletos"), ("pedido_nf", "Pedido x NF")],
    "faturamento/Fitora": [
        ("faturamento", "Faturamento"), ("produtos", "Produtos"), ("clientes", "Clientes"),
        ("marketing", "Marketing/Influencer"), ("classificar", "Classificar notas"), ("notas", "Notas")],
    "faturamento/Produtos": [
        ("geral", "Visão geral"), ("ranking", "Ranking de produtos"), ("abc", "Curva ABC"), ("ficha", "Ficha do produto"),
        ("alertas", "Parados e em queda"), ("bonificacao", "Bonificação"), ("nomes", "Nomes de marcas e tipos")],
    "faturamento/Faturar": [
        ("pedidos", "Pedidos"), ("fila", "Fila de pedidos"), ("controle", "Controle"),
        ("separados", "Pedidos: Separados"), ("prontos", "Pedidos: Prontos para faturar"),
        ("aguardando_agendamento", "Pedidos: Aguardando agendamento"), ("faturados_hoje", "Pedidos: Faturados hoje"),
        ("aguardando_separacao", "Pedidos: Aguardando separação"),
        ("controle_sem_nf", "Controle: Pedidos sem NF"), ("canhotos", "Controle: Canhotos"),
        ("robo", "Funcionário e influencer (robô)")],   # 10/12: robô de faturamento, Etapa 1
    "faturamento/Financeiro": [
        # 07/12: "Vencidos ontem" e "Texto de cobrança" foram para a página Cobrança do dia
        ("atrasos", "Atrasos"), ("juridico", "Protestos e jurídico"),
        ("a_vencer", "A vencer"), ("cliente", "Ficha do cliente"),
        ("avista", "À vista e Link"),
        ("conferencia", "Conferência"), ("recebido", "Recebido"),
        ("cnab", "Arquivos CNAB")],   # 14/12: acompanhamento dos arquivos CNAB
    "faturamento/Cobranca": [("fila", "Fila do dia"), ("ontem", "Vencidos ontem"),
                             ("vendedor", "Resumo por vendedor"), ("modelo", "Modelo do texto")],
    "faturamento/Qualidade_Clientes": [("geral", "Visão geral"), ("ranking", "Ranking"),
                                       ("ficha", "Ficha do cliente"), ("validacao", "Validação do modelo")],
    "fretes/Cotacoes": [("nova", "Nova cotação"), ("aberto", "Em aberto"), ("indicadores", "Indicadores")],
    # 04/12 (usuário): cada perfil vê só os relatórios marcados (o Líder da logística não vê Vendas nem Financeiro)
    "faturamento/Relatorios": [
        ("vendas", "Relatório: Vendas / Faturamento"), ("fretes", "Relatório: Fretes"),
        ("completo", "Relatório: Completo (Vendas + Fretes)"), ("logistica", "Relatório: Logística"),
        ("vendedores", "Relatório: Vendedores"), ("financeiro", "Relatório: Financeiro"),
        ("fitora", "Relatório: Fitora"), ("produtos", "Relatório: Produtos")],
}


def permissao_aba(pagina, chave):
    return f"{pagina}#{chave}"


# cada página seguida das suas abas (assim a tela Perfis mostra as abas logo abaixo da página)
TODAS_PAGINAS_E_ABAS = [x for pg in TODAS_PAGINAS
                        for x in [pg] + [permissao_aba(pg, c) for c, _ in ABAS_DAS_PAGINAS.get(pg, [])]]
TODAS_PERMISSOES = TODAS_PAGINAS_E_ABAS + [ALTERAR_DADOS, REGISTRAR_SAIDA, ROMANEIO_LOGISTICA, AGENDAR_ENTREGAS,
                                   EMAIL_AGENDAMENTO, SEPARAR_PEDIDOS, REGISTRAR_COTACOES,
                                   ROMANEIO_TRANSPORTADORA, ATUALIZAR_PLANILHA, ROBO_PEDIDOS, CONFERIR_PAGAMENTOS,
                                   REGISTRAR_PAGAMENTO, REGISTRAR_DEVOLUCOES, LIBERAR_PEDIDOS, AVISO_LIBERACOES,
                                   AVISO_FATURAR, VER_ESTOQUE, EDITAR_ESTOQUE, ADMIN]

# Perfis iniciais (o Administrador pode mudar depois na tela Perfis).
# Menor privilégio: cada perfil só vê o que o trabalho dele precisa, e só
# Administrador e Faturamento alteram dados.
_FRETES = [p for p in TODAS_PAGINAS if p.startswith("fretes/")]
PERFIS_INICIAIS = {
    "Administrador": ("Tudo, inclusive usuários, perfis e registro de acesso",
                      TODAS_PERMISSOES),
    "Faturamento": ("Todos os painéis; pode importar, atualizar e registrar",
                    # 24/11: Separação de pedidos é a página da logística (o faturamento usa Faturar)
                    # 02/12: o painel Financeiro também não (usuário: só Administrador e Financeiro)
                    [p for p in TODAS_PAGINAS if p not in ("faturamento/Separacao_de_Pedidos", "faturamento/Financeiro",
                                                           "faturamento/Cobranca",
                                                           "faturamento/Qualidade_Clientes")]
                    + [ALTERAR_DADOS, EMAIL_AGENDAMENTO, SEPARAR_PEDIDOS, REGISTRAR_DEVOLUCOES, LIBERAR_PEDIDOS,
                       AVISO_FATURAR]),   # 14/12
    # 12/11 (usuário): logística não vê nada de transportadora/cotação, só o romaneio
    "Logística": ("Romaneio, saídas do dia e separação de pedidos",
                  ["fretes/Romaneio", "fretes/Saidas_do_dia",
                   "faturamento/Resumo_do_dia", ROMANEIO_LOGISTICA,
                   "fretes/Agendamentos", AGENDAR_ENTREGAS,
                   "faturamento/Separacao_de_Pedidos", SEPARAR_PEDIDOS,
                   "faturamento/Liberacao_de_Pedidos", LIBERAR_PEDIDOS, AVISO_LIBERACOES,   # 11/12
                   "faturamento/Consultar_Pedido",   # 16/12 (usuário): sem os valores (regra na própria tela)
                   VER_ESTOQUE]),   # 26/11 (usuário): a logística vê o mapa do estoque
    # 26/11 (usuário): edições rápidas do estoque, inclusive pelo celular conectado à rede
    "Gerenciador do estoque": ("Mapa do estoque: ver e editar (quantidade, mover, recontagem)",
                               [VER_ESTOQUE, EDITAR_ESTOQUE]),
    "Financeiro": ("Faturamento, boletos/CNAB e relatórios (consulta)",
                   ["faturamento/inicio", "faturamento/Vendas", "faturamento/Transferencias",
                    "faturamento/Bonificacoes", "faturamento/CFOPs", "faturamento/Regioes",
                    "faturamento/Relatorios", "faturamento/Saude_dos_Dados",
                    "faturamento/Resumo_do_dia", "faturamento/Fitora",
                    "faturamento/Financeiro", CONFERIR_PAGAMENTOS,     # 02/12: painel financeiro
                    "faturamento/Cobranca",                            # 07/12: cobrança do dia
                    "faturamento/Qualidade_Clientes",                  # 15/12: qualidade de clientes
                    REGISTRAR_PAGAMENTO,
                    "faturamento/Devolucoes", REGISTRAR_DEVOLUCOES,     # 04/12: devoluções/trocas
                    "faturamento/Liberacao_de_Pedidos", LIBERAR_PEDIDOS,   # 11/12: liberação de pedidos
                    "faturamento/Consultar_Pedido"]),                      # 16/12: consulta de pedido
    "Consulta": ("Só os resumos: faturamento, resumo do dia e indicadores",
                 ["faturamento/inicio", "faturamento/Resumo_do_dia",
                  "fretes/inicio"]),   # 24/11: Indicadores de cotação virou aba de Cotações
}

ROTULOS_PERMISSAO = {ALTERAR_DADOS: "Alterar dados (importar, atualizar, registrar, gravar planilha)",
                     REGISTRAR_SAIDA: "Registrar saída dos romaneios (vale de qualquer PC da rede)",
                     ROMANEIO_LOGISTICA: "Fazer romaneio do nosso carro e dos Correios (de qualquer PC da rede)",
                     AGENDAR_ENTREGAS: "Atualizar a agenda de entrega dos clientes (de qualquer PC da rede)",
                     EMAIL_AGENDAMENTO: "Rascunho do e-mail de agendamento, com DANFE e XML para baixar "
                                        "(de qualquer PC da rede)",
                     SEPARAR_PEDIDOS: "Separar e conferir pedidos: início, fim e entrega ao faturamento "
                                      "(de qualquer PC da rede)",
                     REGISTRAR_COTACOES: "Registrar e salvar cotações (de qualquer PC da rede)",
                     ROMANEIO_TRANSPORTADORA: "Fazer romaneio de qualquer transportadora (de qualquer PC da rede)",
                     ATUALIZAR_PLANILHA: "Atualizar a planilha FRETES MENSAIS (de qualquer PC da rede)",
                     ROBO_PEDIDOS: "Robô e Fila de pedidos: colar mensagens, ligar/desligar o robô e mandar baixar agora (de qualquer PC da rede; o robô roda no computador do faturamento)",
                     CONFERIR_PAGAMENTOS: "Financeiro: dar OK em NF à vista/LINK PGTO sem pagamento lançado "
                                          "(de qualquer PC da rede)",
                     REGISTRAR_DEVOLUCOES: "Devoluções: marcar nota de devolução/troca (sai do faturamento) de qualquer PC "
                                           "da rede",
                     REGISTRAR_PAGAMENTO: "Financeiro: marcar pedido à vista/LINK PGTO como pago e gravar a linha na "
                                          "planilha do financeiro (de qualquer PC da rede)",
                     LIBERAR_PEDIDOS: "Liberar pedidos (e marcar urgente/cancelar a liberação) de qualquer PC da rede",
                     AVISO_LIBERACOES: "Receber o aviso de pedido liberado na tela (logística: urgente em vermelho "
                                       "até o ciente)",
                     AVISO_FATURAR: "Receber o aviso de pedido liberado para faturar (caixa na tela e notificação "
                                    "do Windows pelo navegador, em qualquer PC)",
                     VER_ESTOQUE: "Estoque · Mapa do estoque (ver)",
                     EDITAR_ESTOQUE: "Editar o estoque no mapa: quantidade, mover, tirar, colocar e recontagem "
                                     "(de qualquer PC ou celular da rede)",
                     ADMIN: "Administrar o portal (usuários, perfis, registro de acesso)"}
for _a, _p, _t, _g, _d in PAGINAS:
    ROTULOS_PERMISSAO[permissao_pagina(_a, _p)] = f"{_g} · {_t}"
for _pg, _abas in ABAS_DAS_PAGINAS.items():
    for _c, _r in _abas:
        ROTULOS_PERMISSAO[permissao_aba(_pg, _c)] = f"↳ aba {_r}"


def ips_da_rede():
    """27/11: IPs IPv4 desta máquina na rede (sem 127.x), os mesmos que o iniciar_portal põe no Caddyfile. O celular
    chama o portal por eles (não entende o nome do Windows)."""
    import socket
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return []
    return sorted(i for i in ips if not i.startswith("127."))
