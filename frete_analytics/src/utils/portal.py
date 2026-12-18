"""Login pelo Portal Nexo Ops (11/11): quem está usando e o que pode ver.

O painel não tem login próprio: o portal (pasta projetos\\portal) faz o login,
e o Caddy só deixa chegar aqui quem tem sessão aberta. Cada página chama
`exigir_acesso(__file__)` logo no começo, e ela:
- pergunta ao portal (127.0.0.1:8500, só nesta máquina) de quem é o cookie de
  sessão e se essa pessoa pode abrir a página (o portal anota no registro de
  acesso);
- monta o menu do topo só com as páginas liberadas para o perfil (17/12; antes, menu lateral);
- para a página se a sessão acabou ou se o perfil não tem acesso.
Testes e desenvolvimento: a variável CR_SEM_LOGIN=1 desliga tudo isso.
Arquivo copiado de propósito nos dois painéis (um projeto não importa o outro).
"""
import html
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import streamlit as st

from .visual import aplicar as aplicar_visual, aplicar_cores


# Portfólio: fora da empresa (ex.: Streamlit Community Cloud) não há rede nem portal. Se este código está dentro do
# repositório do portfólio, liga o modo demonstração e, na 1ª abertura, gera os dados fictícios (demo/gerar_dados.py).
_PORTFOLIO = Path(__file__).resolve().parents[3]


def _preparar_demonstracao():
    gerador = _PORTFOLIO / "demo" / "gerar_dados.py"
    if not gerador.exists():
        return
    os.environ.setdefault("CR_DEMO", "1")
    os.environ.setdefault("CR_SEM_LOGIN", "1")
    os.environ.setdefault("DEMO_REDE", str(_PORTFOLIO / "demo_dados" / "rede"))
    # 08/12: os dados também são refeitos quando o gerador muda (demo/versao_dados.txt diferente da marca gravada
    # em demo_dados/versao.txt). Sem isso, a demo publicada ficava com os dados antigos (sem as planilhas novas).
    versao = _PORTFOLIO / "demo" / "versao_dados.txt"
    marca = _PORTFOLIO / "demo_dados" / "versao.txt"
    em_dia = (not versao.exists()) or (marca.exists() and marca.read_text(encoding="utf-8") == versao.read_text(encoding="utf-8"))
    existem = ((_PORTFOLIO / "frete_analytics" / "data" / "cotacoes.db").exists()
               and (_PORTFOLIO / "portal" / "data" / "portal.db").exists())
    if existem and em_dia:
        return
    import subprocess
    import sys
    import time
    trava = _PORTFOLIO / "demo_dados.gerando"
    try:
        fd = os.open(trava, os.O_CREAT | os.O_EXCL)
        os.close(fd)
    except FileExistsError:             # outro processo já está gerando: espera terminar
        for _ in range(300):
            if not trava.exists():
                return
            time.sleep(1)
        return
    try:
        subprocess.run([sys.executable, str(gerador)] + (["--refazer"] if existem else []), check=True,
                       cwd=_PORTFOLIO)
    finally:
        trava.unlink(missing_ok=True)


_preparar_demonstracao()

APP = "fretes"
ROTULOS = {'inicio': 'Frete Analytics', 'Cotacoes': 'Cotações', 'Atualizar_planilha': 'Atualizar planilha', 'Rateio_de_frete': 'Rateio de frete', 'Ocorrencias': 'Ocorrências', 'Romaneio': 'Romaneio de entrega', 'Saidas_do_dia': 'Saídas do dia', 'Agendamentos': 'Agendamentos'}
PORTAL = os.environ.get("CR_PORTAL_INTERNO", "http://127.0.0.1:8500")
COOKIE = "__Host-cr_sessao"
_PASTA_PAGINAS = Path(__file__).resolve().parents[1] / "pages"
_abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # sem proxy do Windows


def login_ligado():
    return os.environ.get("CR_SEM_LOGIN") != "1"


def id_da_pagina(arquivo):
    nome = Path(arquivo).stem
    return "inicio" if nome == "app" else re.sub(r"^\d+_", "", nome)


def ip_do_cliente():
    """IP de quem abriu, posto pelo Caddy (ele descarta o que vier do navegador)."""
    try:
        encaminhado = st.context.headers.get("X-Forwarded-For") or ""
    except Exception:
        encaminhado = ""
    return encaminhado.split(",")[0].strip()


def _consultar(token, pagina):
    corpo = json.dumps({"token": token, "app": APP, "pagina": pagina, "ip": ip_do_cliente()}).encode()
    pedido = urllib.request.Request(PORTAL + "/interno/sessao", data=corpo,
                                    headers={"Content-Type": "application/json"})
    try:
        with _abrir(pedido, timeout=5) as resposta:
            return json.load(resposta)
    except urllib.error.HTTPError as erro:
        if erro.code == 401:
            return None
        raise


def usuario():
    """Dados do usuário (login, nome, perfil, permissoes) ou None."""
    return st.session_state.get("_portal")


def pode(permissao):
    if not login_ligado():
        return True
    dados = usuario()
    return bool(dados) and permissao in dados.get("permissoes", [])


# 03/12 (usuário): sub-liberação por aba ("o financeiro vê o CNAB x boletos, mas não precisa ver Fora da aba Fretes").
# Permissão de aba = "<app>/<página>#<chave>" (lista em portal/servidor/config.py, ABAS_DAS_PAGINAS: MUDAR NOS DOIS).
# Regra para ninguém perder acesso: se nenhuma aba deste grupo está marcada para a pessoa, ela vê todas; marcando
# alguma, vê só as marcadas. Isso decide o que aparece na tela; quem não deve ver nada não deve ter a página.
def abas_liberadas(pagina, abas):
    """[(chave, rótulo)] das abas que o usuário vê, na mesma ordem."""
    abas = list(abas)
    if not login_ligado():
        return abas
    permissoes = set((usuario() or {}).get("permissoes", []))
    marcadas = [(c, r) for c, r in abas if f"{APP}/{pagina}#{c}" in permissoes]
    return marcadas or abas


def abas_da_pagina(pagina, abas, **kwargs):
    """`st.tabs` só com as abas liberadas: {chave: aba}. Uso: `if "cnab" in abas: with abas["cnab"]: ...`."""
    visiveis = abas_liberadas(pagina, abas)
    return dict(zip([c for c, _ in visiveis], st.tabs([r for _, r in visiveis], **kwargs)))


def _link(texto, destino):
    st.markdown(f'<a href="{destino}" target="_self">{texto}</a>', unsafe_allow_html=True)


def _paginas():
    def ordem(p):
        m = re.match(r"(\d+)_", p.name)
        return (int(m.group(1)) if m else 999, p.name)
    itens = [("app.py", "inicio")]
    itens += [(f"pages/{p.name}", id_da_pagina(p)) for p in sorted(_PASTA_PAGINAS.glob("*.py"), key=ordem)]
    return itens


def _item(texto, destino, classe=""):
    return f'<a class="cr-link {classe}" href="{html.escape(destino)}">{html.escape(texto)}</a>'


def _menu_so_deste_painel(permissoes):
    """Portal ainda sem o campo "menu" (antes de reiniciar): só as páginas deste painel."""
    itens = [{"app": APP, "pagina": p, "titulo": ROTULOS.get(p, p.replace("_", " ")),
              "url": f"/{APP}/" + ("" if p == "inicio" else p)}
             for _c, p in _paginas() if f"{APP}/{p}" in permissoes]
    return [{"grupo": "Páginas", "itens": itens}]


# 14/12 (revisão de UX, pedido do usuário: menu pelo fluxo de trabalho, não pelo sistema). Grupos na ordem do dia:
# o que olhar primeiro, o caminho do pedido (liberar -> separar -> agendar -> faturar), a expedição, as exceções e,
# por último, as análises. Itens na ordem de uso dentro do grupo. Só APRESENTAÇÃO: quem pode ver o quê continua
# vindo do portal (o menu só reagrupa o que ele manda). Página nova que não estiver aqui aparece no grupo do portal,
# no fim. MUDAR NOS DOIS painéis (e o grupo em portal/servidor/config.py, que o portal usa na página inicial).
ORGANIZACAO = [
    ("Hoje", ":material/today:", ["faturamento/Resumo_do_dia", "faturamento/Saude_dos_Dados"]),
    ("Pedidos", ":material/assignment:", ["faturamento/Liberacao_de_Pedidos", "faturamento/Separacao_de_Pedidos",
                                          "fretes/Agendamentos", "faturamento/Faturar",
                                          "faturamento/Consultar_Pedido"]),   # 16/12
    ("Expedição e fretes", ":material/local_shipping:", [
        "fretes/Cotacoes", "fretes/Romaneio", "fretes/Saidas_do_dia", "fretes/Atualizar_planilha",
        "fretes/Ocorrencias", "fretes/Rateio_de_frete", "fretes/inicio", "faturamento/Fretes"]),
    ("Notas e exceções", ":material/receipt_long:", [
        "faturamento/Canceladas", "faturamento/Devolucoes", "faturamento/Bonificacoes",
        "faturamento/Transferencias", "faturamento/Exportacao", "faturamento/CFOPs"]),
    ("Vendas e análises", ":material/insights:", [
        "faturamento/Central_de_Analises", "faturamento/inicio", "faturamento/Vendas", "faturamento/Vendedores",
        "faturamento/Produtos",
        "faturamento/Previsao", "faturamento/Regioes", "faturamento/Relatorios"]),
    ("Financeiro", ":material/account_balance:", ["faturamento/Financeiro", "faturamento/Cobranca",
                                                   "faturamento/Qualidade_Clientes"]),   # 16/12: era um 2º grupo "Financeiro"
    ("Filial e estoque", ":material/warehouse:", ["faturamento/Fitora", "portal/estoque"]),
]
# Nomes mais claros no menu (o título da página não muda)
TITULOS_MENU = {"faturamento/inicio": "Visão geral do faturamento", "fretes/inicio": "Análise de fretes",
                "faturamento/Fretes": "Fretes x faturamento", "faturamento/Saude_dos_Dados": "Pendências (Saúde dos dados)"}


def organizar_menu(menu):
    """Reagrupa o menu do portal pela ORGANIZACAO: [{"grupo", "icone", "itens"}], sem perder nenhum item."""
    itens = {f'{i["app"]}/{i["pagina"]}': i for g in menu for i in g.get("itens", [])}
    usados, saida = set(), []
    for grupo, icone, chaves in ORGANIZACAO:
        lista = [dict(itens[c], titulo=TITULOS_MENU.get(c, itens[c]["titulo"])) for c in chaves if c in itens]
        usados.update(c for c in chaves if c in itens)
        if lista:
            saida.append({"grupo": grupo, "icone": icone, "itens": lista})
    for g in menu:                      # o que o portal mandou e não está na organização: no fim, como veio
        resto = [i for i in g.get("itens", []) if f'{i["app"]}/{i["pagina"]}' not in usados]
        if resto:
            saida.append({"grupo": g.get("grupo", ""), "icone": ":material/folder:", "itens": resto})
    return saida


# 17/12 (usuário: "recuperar o menu de antes, em cima; não quero a navegação numa lateral permanente"): menu no TOPO,
# igual ao do portal. A organização por módulo vem do portal (/interno/sessao, campo "modulos", servidor/menu.py): uma
# fonte só. A ORGANIZACAO acima só vale se o portal não mandar (portal antigo, antes de reiniciar).
# Cada módulo é um st.popover: página deste painel = st.page_link (troca sem recarregar e mantém os filtros); do outro
# painel ou do portal = link normal. A 2ª linha mostra as páginas do módulo atual. Avisos que ficavam na lateral vão
# para a faixa logo abaixo (area("avisos")); nome, tema claro/escuro, notificações e Sair, para o menu da pessoa.
ICONES = {"hoje": ":material/today:", "pedidos": ":material/assignment:", "fretes": ":material/local_shipping:",
          "notas": ":material/receipt_long:", "analises": ":material/insights:", "financeiro": ":material/account_balance:",
          "estoque": ":material/warehouse:", "admin": ":material/admin_panel_settings:", "pasta": ":material/folder:"}
ADMIN = [("/admin/usuarios", "Usuários"), ("/admin/perfis", "Perfis"), ("/admin/registro", "Registro de acesso"),
         ("/admin/sessoes", "Sessões")]
_AREAS = ("avisos", "conta")
_logo_uri = None


# 17/12 (usuário: "ficou muita informação na tela, me mostre quando eu clicar no sininho"): os avisos (canhotos, pendências,
# pedidos parados...) continuam sendo desenhados em area("avisos"), mas a caixa fica escondida e abre pelo sino da barra.
# O número do sino é contado no navegador (o conteúdo de um st.popover fechado nem existe na página).
_SINO = """<button type="button" class="cr-sino" aria-expanded="false" aria-controls="cr-avisos" title="Avisos">
<span class="cr-sino-ic" aria-hidden="true"></span>
<span class="cr-rotulo-sr">Avisos</span><b class="cr-sino-n" hidden></b></button>
<script>
(() => {
  if (window.__crSino) { window.__crSino(); return; }
  const caixa = () => document.querySelector('.st-key-cr_avisos');
  const aberto = () => document.body.classList.contains('cr-avisos-aberto');
  const contar = () => {
    const c = caixa(); let n = 0;
    if (c) for (const el of c.children) {
      const t = el.cloneNode(true); t.querySelectorAll('script, style').forEach(x => x.remove());
      if (t.textContent.trim()) n++;
    }
    if (c && c.dataset.vazio !== (n ? '0' : '1')) c.dataset.vazio = n ? '0' : '1';
    if (c && c.id !== 'cr-avisos') c.id = 'cr-avisos';
    document.querySelectorAll('.cr-sino-n').forEach(b => { if (b.textContent !== String(n)) b.textContent = n; b.hidden = !n; });
    document.querySelectorAll('.cr-sino').forEach(b => { const v = String(aberto()); if (b.getAttribute('aria-expanded') !== v) b.setAttribute('aria-expanded', v); });
  };
  const posicionar = () => {
    const b = document.querySelector('.cr-sino'); if (!b) return;
    const r = b.getBoundingClientRect();
    document.body.style.setProperty('--cr-sino-topo', Math.round(r.bottom + 8) + 'px');
    const largura = Math.min(420, innerWidth - 20);    // a caixa nunca sai pela esquerda (celular)
    document.body.style.setProperty('--cr-sino-dir', Math.max(10, Math.min(Math.round(innerWidth - r.right), innerWidth - largura - 10)) + 'px');
  };
  const abrir = v => { if (v) posicionar(); document.body.classList.toggle('cr-avisos-aberto', v); contar(); };
  let marcado = false;
  new MutationObserver(() => { if (!marcado) { marcado = true; requestAnimationFrame(() => { marcado = false; contar(); }); } })
    .observe(document.body, {childList: true, subtree: true, characterData: true});
  document.addEventListener('click', e => {
    if (e.target.closest('.cr-sino')) { abrir(!aberto()); return; }
    if (!aberto()) return;
    const c = caixa();
    if (c && c.contains(e.target)) { if (e.target.closest('a, button')) setTimeout(() => abrir(false), 0); return; }
    abrir(false);
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && aberto()) abrir(false); });
  addEventListener('resize', () => { if (aberto()) posicionar(); });
  window.__crSino = contar; contar();
})();
</script>"""


def area(nome):
    """Onde pôr um aviso ("avisos": caixa que abre pelo sino da barra) ou uma ferramenta da pessoa ("conta": menu do nome).
    Sem o menu do topo (testes, login desligado): a barra lateral, como antes."""
    return st.session_state.get(f"_cr_area_{nome}") or st.sidebar


def _logo():
    global _logo_uri
    if _logo_uri is None:
        import base64
        from .visual import LOGO
        tipo = {".svg": "image/svg+xml", ".png": "image/png"}.get(LOGO.suffix.lower(), "image/webp")   # portfólio: logo em SVG
        _logo_uri = (f"data:{tipo};base64," + base64.b64encode(LOGO.read_bytes()).decode()) if LOGO.exists() else ""
    return _logo_uri


def _modulos(dados, permissoes):
    if dados.get("modulos"):
        return [dict(m, icone=ICONES.get(m.get("icone"), ICONES["pasta"])) for m in dados["modulos"]]
    return organizar_menu(dados.get("menu") or _menu_so_deste_painel(permissoes))


def _link_pagina(i, caminhos, pagina_atual):
    if i["app"] == APP and i["pagina"] == pagina_atual:
        st.html(f'<span class="cr-link ativo" aria-current="page">{html.escape(i["titulo"])}</span>')
    elif i["app"] == APP and i["pagina"] in caminhos:
        try:
            st.page_link(caminhos[i["pagina"]], label=i["titulo"])
        except Exception:    # portfólio: página aberta sozinha (teste de fumaça) não conhece as outras: link comum
            st.html(_item(i["titulo"], i.get("url", "#")))
    else:
        st.html(_item(i["titulo"], i["url"]))


def menu_superior(dados, pagina_atual=None, portal="", url_consulta=None, demo=False):
    """Menu do topo com TODAS as páginas liberadas dos dois painéis e do portal, por módulo.

    Portfólio: `portal` = endereço do portal (vazio = o mesmo servidor, como no sistema real; na demonstração
    publicada o portal fica em outro endereço); `demo` tira o que não existe para o visitante (senha, Sair)."""
    permissoes = set(dados.get("permissoes", []))
    modulos = _modulos(dados, permissoes)
    caminhos = {p: c for c, p in _paginas()}
    atual = next((m for m in modulos if any(i["app"] == APP and i["pagina"] == pagina_atual for i in m["itens"])), None)
    with st.container(key="cr_topo", horizontal=True, vertical_alignment="center", gap="small"):
        logo = _logo()
        st.html(f'<a class="cr-marca" href="{portal}/" title="Início do portal">'
                + (f'<img src="{logo}" alt="Nexo Ops">' if logo else "Portal Nexo Ops") + "</a>")
        for n, m in enumerate(modulos):
            with st.popover(m["grupo"], icon=m.get("icone"), type="tertiary",
                            key=f"cr_mod_{n}" + ("_ativo" if m is atual else "")):
                st.html(f'<p class="cr-pop-titulo">{html.escape(m["grupo"])}</p>')   # 17/12: o nome do módulo
                for i in m["itens"]:
                    _link_pagina(i, caminhos, pagina_atual)
        if "admin" in permissoes:
            with st.popover("Administração", icon=ICONES["admin"], type="tertiary", key="cr_mod_admin"):
                st.html('<p class="cr-pop-titulo">Administração</p>')
                st.html("".join(_item(t, portal + u) for u, t in ADMIN + [("/aparencia", "Aparência")]))
        with st.container(key="cr_ferramentas", horizontal=True, vertical_alignment="center", gap="small", width="content"):
            # 16/12 (usuário): consulta de pedido/NF numa janela, de qualquer página, sem trocar de tela
            if "faturamento/Consultar_Pedido" in permissoes or not login_ligado():
                try:
                    from utils import tela_consulta_pedido
                except ImportError:     # painel de fretes: abre a página da Consulta no faturamento
                    st.html(f'<a class="cr-link cr-botao-topo" href="{url_consulta or portal + "/faturamento/Consultar_Pedido"}" '
                            'title="Consultar pedido">'
                            '<span>🔎</span><span class="cr-rotulo">Consultar pedido</span></a>')
                else:
                    if st.button("Consultar pedido", icon=":material/search:", key="cr_consultar_pedido",
                                 help="Abre a ficha de um pedido ou NF numa janela, sem sair desta página."):
                        tela_consulta_pedido.janela(dados.get("login", ""))
            st.html(_SINO, unsafe_allow_javascript=True)     # 17/12: avisos só ao clicar
            st.html(f'<a class="cr-link cr-botao-topo cr-aparencia" href="{portal}/aparencia" title="Aparência: tema e cor">'
                    '<span class="cr-rotulo">Aparência</span></a>')
            nome = str(dados.get("nome", "")).split(" ")[0] or "Conta"
            conta = st.popover(nome, icon=":material/account_circle:", type="tertiary", key="cr_conta")
            with conta:
                st.html(f'<div class="cr-quem"><b>{html.escape(str(dados.get("nome", "")))}</b>'
                        f'<span>{html.escape(str(dados.get("perfil", "")))}</span></div>'
                        + ("" if demo else _item("Senha e verificação em 2 etapas", portal + "/seguranca")))
                from utils.visual import seletor_tema      # 25/11: tema claro/escuro
                seletor_tema(st)
                # 14/12 (usuário): Sair maior e com confirmação no portal (/sair pergunta antes)
                if not demo:
                    st.html(f'<div class="cr-sair-area"><a class="cr-sair" href="{portal}/sair" title="Encerrar a sessão '
                            '(pede confirmação)"><span aria-hidden="true">⎋</span> Sair</a></div>')
    if atual is not None:
        with st.container(key="cr_subnav", horizontal=True, vertical_alignment="center", gap=None):
            st.html(f'<span class="cr-subnav-modulo">{html.escape(atual["grupo"])}</span>')
            for i in atual["itens"]:
                _link_pagina(i, caminhos, pagina_atual)
    st.session_state["_cr_area_conta"] = conta
    st.session_state["_cr_area_avisos"] = st.container(key="cr_avisos", horizontal=True, gap="small")


def aviso_demonstracao():
    """Portfólio (CR_DEMO=1): aviso de dados fictícios e link para o portal no menu lateral."""
    if os.environ.get("CR_DEMO") != "1":
        return
    # publicado: portal no Render; no computador, o iniciar_demo.py manda CR_URL_PORTAL=http://localhost:8600/
    endereco = os.environ.get("CR_URL_PORTAL") or "https://portal-nexo-ops.onrender.com/"
    vitrine = os.environ.get("CR_URL_VITRINE") or "https://viiniiciiuus-diias.github.io/fluxo-lab-nexo-ops/"
    with st.sidebar:
        st.info(f"**Demonstração** · empresa e dados 100% fictícios.  \n[Abrir o Portal Nexo Ops]({endereco})"
                f" · [Sobre o projeto]({vitrine})")


# Portfólio: sem login, o menu lateral é o MESMO do sistema real (grupos e nomes do portal), lido de demo/menu_demo.json
# (gerado de portal/servidor/config.py por demo/gerar_menu.py). Página deste painel: st.page_link; do outro painel e do
# portal: endereço da demonstração (CR_URL_FATURAMENTO, CR_URL_FRETES, CR_URL_PORTAL; padrão: a demo publicada).
_ARQ_MENU_DEMO = Path(__file__).resolve().parents[3] / "demo" / "menu_demo.json"
_URLS_DEMO = {"faturamento": ("CR_URL_FATURAMENTO", "https://nexo-ops-faturamento.streamlit.app/"),
              "fretes": ("CR_URL_FRETES", "https://nexo-ops-fretes.streamlit.app/")}


def _url_portal_demo():
    return os.environ.get("CR_URL_PORTAL") or "https://portal-nexo-ops.onrender.com/"


def menu_demonstracao(pagina):
    """Menu do topo na demonstração (CR_DEMO=1, sem login), igual ao do sistema. Sem o arquivo, fica sem menu."""
    try:
        grupos = json.loads(_ARQ_MENU_DEMO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for grupo in grupos:
        for i in grupo["itens"]:
            if i["app"] in _URLS_DEMO:
                var, padrao = _URLS_DEMO[i["app"]]
                base = (os.environ.get(var) or padrao).rstrip("/") + "/"
                i["url"] = base if i["pagina"] == "inicio" else base + i["pagina"]
            else:
                i["url"] = _url_portal_demo().rstrip("/") + i.get("url", "/")
    fat = (os.environ.get(_URLS_DEMO["faturamento"][0]) or _URLS_DEMO["faturamento"][1]).rstrip("/") + "/"
    menu_superior({"nome": "Visitante", "perfil": "Demonstração (dados fictícios)", "modulos": grupos}, pagina,
                  portal=_url_portal_demo().rstrip("/"), url_consulta=fat + "Consultar_Pedido", demo=True)


def exigir_acesso(arquivo):
    """Chamar no começo de cada página. Sem login válido ou sem permissão, para aqui."""
    aplicar_visual()  # visual Nexo Ops (CSS, logo, tema dos gráficos), com ou sem login
    for nome in _AREAS:   # 17/12: os lugares do menu do topo são desta execução (o da anterior já não vale)
        st.session_state.pop(f"_cr_area_{nome}", None)
    if not login_ligado():
        if os.environ.get("CR_DEMO") == "1":
            menu_demonstracao(id_da_pagina(arquivo))
        aviso_demonstracao()
        return None
    pagina = id_da_pagina(arquivo)
    try:
        token = st.context.cookies.get(COOKIE)
    except Exception:
        token = None
    try:
        dados = _consultar(token, pagina) if token else None
    except Exception:
        st.error("O portal de login não respondeu. Tente de novo em alguns segundos; se continuar, "
                 "reinicie o portal no computador do faturamento.")
        st.stop()
    if dados is None:
        st.session_state.pop("_portal", None)
        st.warning("Sua sessão terminou (você saiu, ficou 30 minutos parado ou passou do tempo máximo).")
        _link("Entrar de novo", f"/entrar?volta=/{APP}/" + ("" if pagina == "inicio" else pagina))
        st.stop()
    st.session_state["_portal"] = dados
    menu_superior(dados, pagina)
    aplicar_cores(dados)          # 17/12: a cor da pessoa (vinda do portal) nesta página e nos gráficos
    if not dados.get("permitido"):
        st.error("Seu perfil não tem acesso a esta página. Fale com o administrador do portal.")
        st.stop()
    # 14/12: estas duas chamadas tinham saído sem querer com o design system (o aviso de pedido liberado sumiu dos fretes)
    from utils import avisos     # 25/11 (item 10): canhoto atrasado e NF sem agendamento na faixa de avisos do menu do topo
    avisos.lateral()
    from utils import aviso_liberacoes   # 11/12: pedido liberado (caixa para a logística; urgente em vermelho)
    aviso_liberacoes.alerta()
    from utils import aviso_faturar   # 14/12: pedido liberado para faturar (caixa + notificação do Windows)
    aviso_faturar.alerta()
    return dados
