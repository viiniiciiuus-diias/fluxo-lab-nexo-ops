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
# Mapa do estoque (26/11, usuário): página do próprio portal em /estoque. Ver = o mapa; editar = quantidade,
# mover/tirar/colocar e marcar recontagem (gerenciador do estoque, inclusive pelo celular na rede).
VER_ESTOQUE = "ver_estoque"
EDITAR_ESTOQUE = "editar_estoque"
# A planilha de estoque é só LIDA; as edições ficam em estoque.db (ver servidor/estoque.py).
ESTOQUE_PLANILHA = Path(os.environ.get("CR_PLANILHA_ESTOQUE")
                        or RAIZ.parent / "demo_dados" / "estoque" / "MAPA DO ESTOQUE (DEMO).xlsx")
ESTOQUE_BANCO = DADOS / "estoque.db"

# (app, id da página, título, grupo, descrição)
PAGINAS = [
    ("faturamento", "inicio", "Faturamento", "Faturamento", "Visão geral do faturamento do mês"),
    ("faturamento", "Vendas", "Vendas", "Faturamento", "Vendas por cliente, produto e vendedor"),
    ("faturamento", "Transferencias", "Transferências", "Faturamento", "Transferências entre filiais"),
    ("faturamento", "Bonificacoes", "Bonificações", "Faturamento", "Bonificações enviadas"),
    ("faturamento", "CFOPs", "CFOPs", "Faturamento", "Operações por CFOP"),
    ("faturamento", "Regioes", "Regiões", "Faturamento", "Vendas por estado e cidade"),
    ("faturamento", "Relatorios", "Relatórios", "Faturamento", "Relatórios em Excel e PDF"),
    ("faturamento", "Resumo_do_dia", "Resumo do dia", "Faturamento", "O dia em uma página, pronto para copiar"),
    ("faturamento", "Saude_dos_Dados", "Saúde dos dados", "Controle", "Pendências: buracos, boletos, CNAB, erros"),
    # 25/11: Fila de pedidos virou a aba "Fila de pedidos" do Faturar
    ("faturamento", "Separacao_de_Pedidos", "Separação de pedidos", "Controle",
     "Pedidos sem NF, separação e conferência"),
    ("faturamento", "Faturar", "Faturar", "Controle",
     "Colar a mensagem do grupo, liberar para faturar, fila do robô e o pedido inteiro"),
    ("faturamento", "Fitora", "Fitora", "Fitora", "Painel da filial Fitora"),
    ("faturamento", "Exportacao", "Exportação", "Faturamento", "Notas de exportação: países e produtos"),
    ("faturamento", "Fretes", "Fretes x faturamento", "Fretes", "Frete sobre o faturamento"),
    ("fretes", "inicio", "Frete Analytics", "Fretes", "Análise dos fretes e das cotações"),
    ("fretes", "Cotacoes", "Cotações", "Fretes", "Nova cotação, em aberto e indicadores"),
    ("fretes", "Atualizar_planilha", "Atualizar planilha", "Fretes", "Linhas novas da aba Fretes"),
    ("fretes", "Rateio_de_frete", "Rateio de frete", "Fretes", "Dividir um frete entre notas"),
    ("fretes", "Ocorrencias", "Ocorrências", "Fretes", "Atrasos, avarias e descontos"),
    ("fretes", "Romaneio", "Romaneio de entrega", "Fretes", "Romaneio das transportadoras (.docx)"),
    ("fretes", "Saidas_do_dia", "Saídas do dia", "Fretes", "Confirmar a saída dos romaneios"),
    ("fretes", "Agendamentos", "Agendamentos", "Fretes", "Agenda de entrega (Bazar Estrela)"),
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
    ("portal", "estoque", "Mapa do estoque", "Estoque",
     "Armazém em 3D: onde está cada produto, validade e recontagem", VER_ESTOQUE, "/estoque"),
]


TODAS_PAGINAS = [permissao_pagina(a, p) for a, p, *_ in PAGINAS]
TODAS_PERMISSOES = TODAS_PAGINAS + [ALTERAR_DADOS, REGISTRAR_SAIDA, ROMANEIO_LOGISTICA, AGENDAR_ENTREGAS,
                                   EMAIL_AGENDAMENTO, SEPARAR_PEDIDOS, REGISTRAR_COTACOES,
                                   ROMANEIO_TRANSPORTADORA, ATUALIZAR_PLANILHA, ROBO_PEDIDOS,
                                   VER_ESTOQUE, EDITAR_ESTOQUE, ADMIN]

# Perfis iniciais (o Administrador pode mudar depois na tela Perfis).
# Menor privilégio: cada perfil só vê o que o trabalho dele precisa, e só
# Administrador e Faturamento alteram dados.
_FRETES = [p for p in TODAS_PAGINAS if p.startswith("fretes/")]
PERFIS_INICIAIS = {
    "Administrador": ("Tudo, inclusive usuários, perfis e registro de acesso",
                      TODAS_PERMISSOES),
    "Faturamento": ("Todos os painéis; pode importar, atualizar e registrar",
                    # 24/11: Separação de pedidos é a página da logística (o faturamento usa Faturar)
                    [p for p in TODAS_PAGINAS if p != "faturamento/Separacao_de_Pedidos"]
                    + [ALTERAR_DADOS, EMAIL_AGENDAMENTO, SEPARAR_PEDIDOS]),
    # 12/11 (usuário): logística não vê nada de transportadora/cotação, só o romaneio
    "Logística": ("Romaneio, saídas do dia e separação de pedidos",
                  ["fretes/Romaneio", "fretes/Saidas_do_dia",
                   "faturamento/Resumo_do_dia", ROMANEIO_LOGISTICA,
                   "fretes/Agendamentos", AGENDAR_ENTREGAS,
                   "faturamento/Separacao_de_Pedidos", SEPARAR_PEDIDOS,
                   VER_ESTOQUE]),   # 26/11 (usuário): a logística vê o mapa do estoque
    # 26/11 (usuário): edições rápidas do estoque, inclusive pelo celular conectado à rede
    "Gerenciador do estoque": ("Mapa do estoque: ver e editar (quantidade, mover, recontagem)",
                               [VER_ESTOQUE, EDITAR_ESTOQUE]),
    "Financeiro": ("Faturamento, boletos/CNAB e relatórios (consulta)",
                   ["faturamento/inicio", "faturamento/Vendas", "faturamento/Transferencias",
                    "faturamento/Bonificacoes", "faturamento/CFOPs", "faturamento/Regioes",
                    "faturamento/Relatorios", "faturamento/Saude_dos_Dados",
                    "faturamento/Resumo_do_dia", "faturamento/Fitora"]),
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
                     VER_ESTOQUE: "Estoque · Mapa do estoque (ver)",
                     EDITAR_ESTOQUE: "Editar o estoque no mapa: quantidade, mover, tirar, colocar e recontagem "
                                     "(de qualquer PC ou celular da rede)",
                     ADMIN: "Administrar o portal (usuários, perfis, registro de acesso)"}
for _a, _p, _t, _g, _d in PAGINAS:
    ROTULOS_PERMISSAO[permissao_pagina(_a, _p)] = f"{_g} · {_t}"


def ips_da_rede():
    """27/11: IPs IPv4 desta máquina na rede (sem 127.x), os mesmos que o iniciar_portal põe no Caddyfile. O celular
    chama o portal por eles (não entende o nome do Windows)."""
    import socket
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return []
    return sorted(i for i in ips if not i.startswith("127."))
