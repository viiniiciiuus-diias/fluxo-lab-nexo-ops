"""Login pelo Portal Nexo Ops (11/11): quem está usando e o que pode ver.

O painel não tem login próprio: o portal (pasta projetos\\portal) faz o login,
e o Caddy só deixa chegar aqui quem tem sessão aberta. Cada página chama
`exigir_acesso(__file__)` logo no começo, e ela:
- pergunta ao portal (127.0.0.1:8500, só nesta máquina) de quem é o cookie de
  sessão e se essa pessoa pode abrir a página (o portal anota no registro de
  acesso);
- monta o menu lateral só com as páginas liberadas para o perfil;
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

from .visual import aplicar as aplicar_visual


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

APP = "faturamento"
ROTULOS = {'inicio': 'Início', 'Vendas': 'Vendas', 'Transferencias': 'Transferências', 'Bonificacoes': 'Bonificações', 'CFOPs': 'CFOPs', 'Regioes': 'Regiões', 'Fretes': 'Fretes', 'Relatorios': 'Relatórios', 'Saude_dos_Dados': 'Saúde dos dados', 'Fila_de_Pedidos': 'Fila de pedidos', 'Fitora': 'Fitora', 'Resumo_do_dia': 'Resumo do dia', 'Exportacao': 'Exportação', 'Separacao_de_Pedidos': 'Separação de pedidos', 'Consulta_de_Pedido': 'Consulta de pedido', 'Faturar': 'Faturar', 'Devolucoes': 'Devoluções'}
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


def menu_lateral(dados, pagina_atual=None, portal="/"):
    """Menu lateral com TODAS as páginas liberadas, dos dois painéis, por grupo (23/11).

    O catálogo vem do portal (campo "menu" de /interno/sessao). Página deste painel:
    st.page_link (troca sem recarregar e mantém os filtros); página do outro painel:
    link normal. O grupo da página atual abre sozinho; os outros ficam fechados para
    os filtros da página continuarem perto do topo.
    """
    permissoes = set(dados.get("permissoes", []))
    menu = dados.get("menu") or _menu_so_deste_painel(permissoes)
    caminhos = {p: c for c, p in _paginas()}
    with st.sidebar:
        with st.container(key="cr_menu"):
            st.html(f'<div class="cr-quem"><b>{html.escape(str(dados.get("nome", "")))}</b>'
                    f'<span>{html.escape(str(dados.get("perfil", "")))}</span></div>'
                    + _item("Início do portal", portal))
            for grupo in menu:
                itens = grupo.get("itens", [])
                aqui = any(i["app"] == APP and i["pagina"] == pagina_atual for i in itens)
                with st.expander(grupo.get("grupo", ""), expanded=aqui or len(menu) == 1):
                    for i in itens:
                        if i["app"] == APP and i["pagina"] == pagina_atual:
                            st.html(f'<span class="cr-link ativo" aria-current="page">{html.escape(i["titulo"])}</span>')
                        elif i["app"] == APP and i["pagina"] in caminhos:
                            try:
                                st.page_link(caminhos[i["pagina"]], label=i["titulo"])
                            except Exception:    # página aberta sozinha (teste de fumaça): link comum
                                st.html(_item(i["titulo"], i["url"]))
                        else:
                            st.html(_item(i["titulo"], i["url"]))
            st.html(_item("Sair", portal.rstrip("/") + "/sair", "cr-sair"))
        from utils.visual import seletor_tema      # 25/11: tema claro/escuro
        seletor_tema()
        st.divider()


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
    """Menu lateral agrupado na demonstração (CR_DEMO=1, sem login). Sem o arquivo, fica o menu padrão do Streamlit."""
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
    menu_lateral({"nome": "Visitante", "perfil": "Demonstração (dados fictícios)", "menu": grupos}, pagina,
                 portal=_url_portal_demo())


def exigir_acesso(arquivo):
    """Chamar no começo de cada página. Sem login válido ou sem permissão, para aqui."""
    aplicar_visual()  # visual Nexo Ops (CSS, logo, tema dos gráficos), com ou sem login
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
    menu_lateral(dados, pagina)
    if not dados.get("permitido"):
        st.error("Seu perfil não tem acesso a esta página. Fale com o administrador do portal.")
        st.stop()
    return dados
