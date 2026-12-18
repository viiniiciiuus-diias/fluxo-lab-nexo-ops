"""Portal: login, menu, administração e a checagem usada pelo Caddy e pelos painéis.

Caminho de um acesso pela rede:
  navegador --HTTPS--> Caddy (porta 443) --> /faturamento/... --> pergunta a
  /interno/autorizar se a sessão vale --> sim: painel (127.0.0.1:8501); não:
  manda para /entrar. Dentro do painel, cada página pergunta a /interno/sessao
  o que o usuário pode ver (e isso fica no registro de acesso).
"""
import html
import io
import secrets
import socket
from functools import wraps
from urllib.parse import quote, urlsplit

import segno
from flask import Flask, abort, g, jsonify, make_response, redirect, render_template, request

from . import banco, config, contas, estoque, painel, protecao, registro, senhas, temas, totp
from . import menu as menu_lateral
from .banco import agora, permissoes_do_usuario

CSP_PADRAO = ("default-src 'none'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
              "frame-ancestors 'none'; base-uri 'none'")
# Mapa do estoque (26/11): precisa de script (só os arquivos do próprio portal, nada de fora nem embutido)
# e de buscar os dados no próprio endereço (connect-src 'self').
CSP_ESTOQUE = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
               "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")

# 17/12 (redesign): tela inicial e Aparência com o arquivo /static/tema.js (esfera decorativa e prévia do tema).
# Só script do próprio portal; nada embutido nem de fora, nada de connect-src.
CSP_COM_SCRIPT = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
                  "frame-ancestors 'none'; base-uri 'none'")

# Login (14/12): só o arquivo /static/entrar.js (botão de mostrar a senha); nada embutido nem de fora, nada de connect-src.
CSP_ENTRAR = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
              "frame-ancestors 'none'; base-uri 'none'")

# 14/12 (usuário: mensagens mais claras). De propósito NÃO diz se o erro foi o usuário ou a senha: dizer "usuário não
# existe" deixaria qualquer um descobrir quais logins existem. Fica mais claro no que fazer, não no porquê.
MENSAGENS_LOGIN = {
    "invalido": "Usuário ou senha incorretos. Confira os dois (e se o Caps Lock está ligado) e tente de novo.",
    "vazio": "Preencha o usuário e a senha.",
    "falha": "Não foi possível entrar agora. Tente de novo em instantes; se continuar, avise o administrador.",
    "bloqueado": f"Muitas tentativas erradas. Tente de novo em {config.BLOQUEIO_MIN} minutos "
                 "ou peça ao administrador para desbloquear.",
    "ip_bloqueado": f"Muitas tentativas erradas deste computador. Aguarde {config.BLOQUEIO_MIN} minutos.",
}


def criar_app(caminho_banco=None):
    app = Flask(__name__)
    app.config["CAMINHO_BANCO"] = caminho_banco
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.jinja_env.globals.update(EVENTOS=registro.EVENTOS, ROTULOS=config.ROTULOS_PERMISSAO,
                                 homologacao=config.HOMOLOGACAO, demo=config.DEMO, demo_senha=config.DEMO_SENHA)

    # 25/11 (usuário): tema claro ou escuro, o mesmo cookie dos painéis (utils/visual.py). Não é dado sensível:
    # o JavaScript dos painéis também grava (por isso não é HttpOnly).
    @app.context_processor
    def _tema():
        valor = request.cookies.get(config.COOKIE_TEMA)
        # 17/12: cor de destaque de cada pessoa (tabela preferencias_usuario); sem sessão ou sem escolha = padrão
        s = g.get("sessao")
        pref = {"destaque": temas.PADRAO, "efeitos": True, "escolhido": False}
        if s and s.get("usuario_id"):
            try:
                pref = banco.preferencias(conn(), s["usuario_id"])
            except Exception:   # noqa: BLE001  preferência com defeito não pode impedir a página: fica o padrão
                app.logger.exception("preferências do usuário")
        return {"tema": valor if valor in config.TEMAS else "escuro", "pref": pref}

    with app.app_context():
        conn = banco.conectar(caminho_banco)
        _sincronizar_administrador(conn)
        conn.close()

    # ------------------------------------------------------------------ apoio
    def conn():
        if "conn" not in g:
            g.conn = banco.conectar(app.config["CAMINHO_BANCO"])
        return g.conn

    def conn_estoque():
        if "conn_estoque" not in g:
            g.conn_estoque = estoque.conectar(app.config.get("ESTOQUE_BANCO"))
        return g.conn_estoque

    @app.teardown_appcontext
    def _fechar(_erro):
        for nome in ("conn", "conn_estoque"):
            c = g.pop(nome, None)
            if c is not None:
                c.close()

    def ip():
        # O Caddy põe o IP real em X-Forwarded-For (e descarta o que o navegador
        # mandar). O portal só escuta 127.0.0.1, então ninguém fala com ele sem o Caddy.
        encaminhado = request.headers.get("X-Forwarded-For", "")
        return (encaminhado.split(",")[0].strip() or request.remote_addr or "")[:45]

    def sessao_atual(etapas=("ok",), tocar=True):
        s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip(), tocar)
        return s if s and s["etapa"] in etapas else None

    def para_login():
        volta = request.full_path.rstrip("?")
        return redirect("/entrar" + (f"?volta={quote(volta)}" if volta not in ("/", "") else ""))

    def exige(permissao=None):
        def decorador(funcao):
            @wraps(funcao)
            def interna(*a, **k):
                s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip())
                if s is None:
                    return para_login()
                if s["etapa"] == "2fa":
                    return redirect("/entrar/codigo")
                if s["etapa"] == "senha" and request.path != "/trocar-senha":
                    return redirect("/trocar-senha")
                if permissao and permissao not in s["permissoes"]:
                    registro.registrar(conn(), "acesso_negado", s["login"], ip(), f"portal {request.path}")
                    abort(403)
                g.sessao = s
                return funcao(*a, **k)
            return interna
        return decorador

    def volta_segura(valor):
        """Só caminhos deste próprio portal (evita mandar a pessoa para outro site)."""
        if not valor or not valor.startswith("/") or valor.startswith("//") or "\\" in valor:
            return "/"
        if valor.startswith("/interno") or valor.startswith("/entrar") or urlsplit(valor).netloc:
            return "/"
        return valor

    def cookie_sessao(resp, token):
        resp.set_cookie(config.COOKIE_SESSAO, token, secure=config.COOKIE_SEGURO, httponly=True, samesite="Strict",
                        path="/", max_age=config.SESSAO_MAXIMA_HORAS * 3600)
        return resp

    def apagar_cookie(resp):
        resp.delete_cookie(config.COOKIE_SESSAO, path="/", secure=config.COOKIE_SEGURO, httponly=True, samesite="Strict")
        return resp

    def pagina(nome, **dados):
        s = g.get("sessao")
        dados.setdefault("csrf", s["csrf"] if s else request.cookies.get(config.COOKIE_CSRF, ""))
        if s and s.get("etapa") == "ok":
            # 14/12 (usuário: o Mapa 3D parecia "uma tela sem saída"): menu "Páginas" no topo de todas as telas do portal,
            # com as páginas liberadas por grupo, na ordem do menu lateral dos painéis
            # 17/12 (usuário): mesmo menu dos painéis (grupos que abrem e fecham, com ícone, na ordem de uso)
            dados.setdefault("menu_paginas", menu_lateral.organizar(config.menu_do_usuario(s["permissoes"])))
            # 17/12 (redesign): barra do topo com busca, avisos e a hora dos dados (o retrato já lido; nada consultado a mais)
            try:
                dados.setdefault("barra", painel.barra(s["permissoes"]))
            except Exception:   # noqa: BLE001
                app.logger.exception("barra do topo")
        return render_template(nome, sessao=s, **dados)

    # ------------------------------------------------------- proteções gerais
    @app.before_request
    def _antes():
        if request.path.startswith("/interno/"):
            if request.remote_addr not in ("127.0.0.1", "::1"):
                abort(404)
            return None
        if request.method == "POST":
            origem = request.headers.get("Origin") or request.headers.get("Referer") or ""
            if urlsplit(origem).netloc != request.host:
                abort(403)
            enviado = request.form.get("csrf", "")
            s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip(), tocar=False)
            esperado = s["csrf"] if s else request.cookies.get(config.COOKIE_CSRF, "")
            if not esperado or not secrets.compare_digest(enviado, esperado):
                if request.path == "/entrar":
                    # 27/11: login com o código do formulário vencido/trocado (ex.: aberto pelo QR da câmera). Antes
                    # dava "Sem permissão"; agora volta para o login com um código novo e um aviso.
                    g.novo_csrf = secrets.token_urlsafe(24)
                    return pagina("entrar.html", csrf=g.novo_csrf, volta=volta_segura(request.form.get("volta")),
                                  erro="A tela de login tinha expirado. Digite usuário e senha de novo.",
                                  login=request.form.get("login", "")[:60]), 400
                abort(403)
            # Portfólio: na demonstração PUBLICADA (qualquer pessoa entra como visitante), ninguém pode trancar a
            # demo para os outros: trocar senha, ligar 2 etapas e mexer em usuários/perfis ficam só para ver.
            if config.DEMO_PUBLICO and request.path.startswith(("/trocar-senha", "/seguranca", "/admin/")):
                return render_template("erro.html", sessao=sessao_atual(), titulo="Bloqueado na demonstração",
                                       texto="Na demonstração pública esta alteração fica desligada, para nenhum "
                                             "visitante trancar a demo dos outros. No sistema real ela funciona."), 403
            return None
        # 27/11: link aberto de FORA do navegador (QR lido pela câmera do celular, WhatsApp...). Nesse caso o
        # navegador não manda os cookies do portal (são SameSite=Strict, de propósito) e a pessoa, mesmo logada,
        # caía no login, que ainda recusava o formulário. Resposta: uma página mínima que recarrega o mesmo endereço
        # "de dentro" do portal; aí os cookies vão normalmente. Só para abrir página (GET de navegação).
        if (request.method == "GET" and request.headers.get("Sec-Fetch-Site") == "cross-site"
                and request.headers.get("Sec-Fetch-Mode") == "navigate" and not request.path.startswith("/static/")):
            destino = html.escape(volta_segura(request.full_path.rstrip("?")), quote=True)
            resp = make_response(
                '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
                f'<meta http-equiv="refresh" content="0;url={destino}"><title>Abrindo…</title></head>'
                f'<body><p>Abrindo o portal… <a href="{destino}">continuar</a></p></body></html>')
            resp.headers["Content-Type"] = "text/html; charset=utf-8"
            return resp
        return None

    @app.after_request
    def _cabecalhos(resp):
        resp.headers["Content-Security-Policy"] = g.get("csp") or CSP_PADRAO
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        # 27/11: câmera só na página do mapa do estoque (botão "Ler QR"); no resto do portal, bloqueada.
        # O Caddy só põe o padrão (tudo bloqueado) quando a resposta não trouxer este cabeçalho (painéis).
        resp.headers["Permissions-Policy"] = ("camera=(self), microphone=(), geolocation=()" if g.get("camera")
                                              else "camera=(), microphone=(), geolocation=()")
        # A biblioteca 3D (~700 KB, versão fixa) pode ficar guardada no navegador: celular abre mais rápido.
        resp.headers["Cache-Control"] = ("private, max-age=86400" if request.path.startswith("/static/vendor/")
                                         else "no-store")
        if g.get("novo_csrf"):
            resp.set_cookie(config.COOKIE_CSRF, g.novo_csrf, secure=config.COOKIE_SEGURO, httponly=True,
                            samesite="Strict", path="/")
        return resp

    @app.errorhandler(403)
    def _proibido(_e):
        return render_template("erro.html", sessao=g.get("sessao"), titulo="Sem permissão",
                               texto="Seu perfil não dá acesso a isto. Fale com o administrador."), 403

    @app.errorhandler(404)
    def _nao_achou(_e):
        return render_template("erro.html", sessao=g.get("sessao"), titulo="Página não encontrada",
                               texto="Confira o endereço ou volte para o início."), 404

    # ------------------------------------------------------------------ login
    @app.route("/entrar", methods=["GET", "POST"])
    def entrar():
        csrf = request.cookies.get(config.COOKIE_CSRF)
        if not csrf:
            csrf = g.novo_csrf = secrets.token_urlsafe(24)
        volta = volta_segura(request.values.get("volta"))
        g.csp = CSP_ENTRAR
        if request.method == "GET":
            if sessao_atual():
                return redirect(volta)
            return pagina("entrar.html", csrf=csrf, volta=volta, erro=None)
        login, senha = request.form.get("login", "")[:60], request.form.get("senha", "")[:200]
        if not login.strip() or not senha:
            # campo vazio não é tentativa: não conta para o bloqueio nem vai ao registro
            return pagina("entrar.html", csrf=csrf, volta=volta, erro=MENSAGENS_LOGIN["vazio"],
                          login=login, campo_vazio="login" if not login.strip() else "senha"), 400
        try:
            situacao, token = contas.entrar(conn(), login, senha, ip(), request.headers.get("User-Agent", ""),
                                            manter=request.form.get("manter") == "1")
        except Exception:   # noqa: BLE001  banco ocupado/indisponível: mensagem simples, detalhe só no log
            app.logger.exception("login: falha ao conferir")
            return pagina("entrar.html", csrf=csrf, volta=volta, erro=MENSAGENS_LOGIN["falha"], login=login), 503
        if token is None:
            return pagina("entrar.html", csrf=csrf, volta=volta, erro=MENSAGENS_LOGIN[situacao],
                          login=request.form.get("login", "")[:60]), 401
        destino = {"2fa": f"/entrar/codigo?volta={quote(volta)}", "senha": "/trocar-senha"}.get(situacao, volta)
        return cookie_sessao(redirect(destino), token)

    @app.route("/entrar/codigo", methods=["GET", "POST"])
    def entrar_codigo():
        s = sessao_atual(etapas=("2fa",))
        if s is None:
            return redirect("/entrar")
        volta = volta_segura(request.values.get("volta"))
        g.sessao = None
        if request.method == "POST":
            if contas.concluir_2fa(conn(), s, request.form.get("codigo", ""), ip()):
                return redirect("/trocar-senha" if s["trocar_senha"] else volta)
            if sessao_atual(etapas=("2fa",)) is None:
                return apagar_cookie(redirect("/entrar"))
            return pagina("codigo.html", csrf=s["csrf"], volta=volta, erro="Código inválido ou já usado."), 401
        return pagina("codigo.html", csrf=s["csrf"], volta=volta, erro=None)

    @app.route("/versao")
    def versao_do_sistema():
        """26/11: código curto que muda quando o código do sistema muda (aviso "Portal atualizado" nos painéis).
        Sem login: não diz nada sobre dados nem usuários."""
        from . import versao
        return jsonify({"versao": versao.atual()})

    @app.route("/tema/<valor>")
    def trocar_tema(valor):
        """Troca o tema e volta para a página de onde veio (só deste site; senão, o início)."""
        if valor not in config.TEMAS:
            abort(404)
        volta = urlsplit(request.referrer or "")
        destino = volta.path if volta.netloc == request.host and volta.path.startswith("/") else "/"
        resp = redirect(destino if not destino.startswith("/tema/") else "/")
        resp.set_cookie(config.COOKIE_TEMA, valor, max_age=365 * 24 * 3600, path="/", secure=config.COOKIE_SEGURO,
                        httponly=False, samesite="Lax")
        return resp

    @app.route("/tema.css")
    def tema_css():
        """17/12: as cores do tema da pessoa (depois do portal.css). `previa` = mostrar outra cor sem gravar
        (tela Aparência). Sem sessão: o tema padrão."""
        s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip(), tocar=False)
        destaque = banco.preferencias(conn(), s["usuario_id"])["destaque"] if s else temas.PADRAO
        previa = temas.normalizar(request.args.get("previa"))
        modo = request.cookies.get(config.COOKIE_TEMA)
        resp = make_response(temas.css(previa or destaque, "claro" if modo == "claro" else "escuro"))
        resp.headers["Content-Type"] = "text/css; charset=utf-8"
        return resp

    @app.route("/aparencia", methods=["GET", "POST"])
    @exige()
    def aparencia():
        """17/12: cada pessoa escolhe a cor de destaque (vale só para ela, em qualquer computador)."""
        s = g.sessao
        erro = None
        if request.method == "POST":
            if request.form.get("acao") == "padrao":
                banco.gravar_preferencias(conn(), s["usuario_id"], temas.PADRAO, True)
                return redirect("/aparencia?salvo=padrao")
            escolha = request.form.get("tema", "")
            valor = request.form.get("cor", "") if escolha == "personalizado" else escolha
            try:
                banco.gravar_preferencias(conn(), s["usuario_id"], valor, request.form.get("efeitos") == "1")
                return redirect("/aparencia?salvo=1")
            except ValueError:
                erro = "Escolha um dos temas ou uma cor válida."
        g.csp = CSP_COM_SCRIPT
        pref = banco.preferencias(conn(), s["usuario_id"])
        presets = [{"id": k, "nome": n, "cor": a, "cor2": b, "fundo": temas.tokens(k)["--asfalto"]}
                   for k, (n, a, b) in temas.PRESETS.items()]
        personalizada = pref["destaque"] if pref["destaque"].startswith("#") else "#3B82F6"
        return pagina("aparencia.html", presets=presets, personalizada=personalizada, erro=erro,
                      medida=temas.resumo(pref["destaque"]), salvo=request.args.get("salvo"))

    @app.route("/sair", methods=["GET", "POST"])
    def sair():
        """14/12 (usuário: sair por engano): o link Sair abre uma confirmação; só o POST (com o código CSRF,
        conferido em _antes) encerra a sessão. Sem sessão, vai direto para o login."""
        s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip(), tocar=False)
        if request.method == "GET" and s:
            g.sessao = s
            volta = urlsplit(request.referrer or "")
            voltar = (volta.path + (f"?{volta.query}" if volta.query else "")
                      if volta.netloc == request.host and volta.path.startswith("/") and volta.path != "/sair" else "/")
            return pagina("sair.html", voltar=voltar)
        contas.sair(conn(), request.cookies.get(config.COOKIE_SESSAO), ip())
        return apagar_cookie(redirect("/entrar"))

    @app.route("/trocar-senha", methods=["GET", "POST"])
    @exige()
    def trocar_senha():
        s = g.sessao
        erros, ok = [], False
        if request.method == "POST":
            nova = request.form.get("nova", "")
            if nova != request.form.get("confirma", ""):
                erros = ["A confirmação não é igual à nova senha."]
            else:
                erros = contas.trocar_senha(conn(), s, request.form.get("atual", ""), nova, ip())
            if not erros:
                if s["etapa"] == "senha":
                    return redirect("/")
                ok = True
        return pagina("trocar_senha.html", erros=erros, ok=ok, obrigatoria=s["etapa"] == "senha")

    # ------------------------------------------------------------------- menu
    @app.route("/")
    @exige()
    def inicio():
        s = g.sessao
        grupos = {}
        for app_, pag, titulo, grupo, descricao in config.PAGINAS:
            if config.permissao_pagina(app_, pag) in s["permissoes"]:
                grupos.setdefault(grupo, []).append(
                    {"titulo": titulo, "descricao": descricao, "url": config.url_pagina(app_, pag)})
        for _app, _pag, titulo, grupo, descricao, permissao, url in config.PAGINAS_PORTAL:
            if permissao in s["permissoes"]:
                grupos.setdefault(grupo, []).append({"titulo": titulo, "descricao": descricao, "url": url})
        # 14/12 (tela inicial "centro de comando"): grupos na ordem do menu lateral; resumo do retrato dos painéis
        grupos = {gr: grupos[gr] for gr in sorted(grupos, key=lambda x: (painel.ORDEM_GRUPOS.index(x)
                                                                         if x in painel.ORDEM_GRUPOS else 99))}
        servicos = None
        if config.ADMIN in s["permissoes"] and not config.DEMO:   # demo: painéis em outro servidor, não nesta máquina
            servicos = {nome: _porta_aberta(porta) for nome, porta in config.APPS.items()}
        g.csp = CSP_COM_SCRIPT   # 17/12: esfera decorativa (static/tema.js)
        try:
            v = painel.vista(s["permissoes"], painel.mais_usadas(conn(), s["login"], s["permissoes"]))
        except Exception:   # noqa: BLE001  o retrato com defeito não pode impedir a entrada: fica só o catálogo
            app.logger.exception("tela inicial: retrato dos painéis")
            v = None
        return pagina("inicio.html", grupos=grupos, servicos=servicos, v=v, total_paginas=sum(map(len, grupos.values())),
                      pode_alterar=config.ALTERAR_DADOS in s["permissoes"], celular=_endereco_celular())

    # ------------------------------------------------------- 27/11: abrir no celular
    def _endereco_celular():
        """{url, qr} pelo IP desta máquina na rede (celular não resolve o nome do Windows, só o IP). None na
        homologação (só localhost) ou sem IP de rede."""
        if config.HOMOLOGACAO or config.DEMO:
            return None
        ips = config.ips_da_rede()
        if not ips:
            return None
        url = f"https://{ips[0]}/"
        return {"url": url, "outros": [f"https://{i}/" for i in ips[1:]],
                "qr": segno.make(url, error="m").png_data_uri(scale=4, border=2)}

    # ------------------------------------------------------- 2 etapas (TOTP)
    @app.route("/seguranca", methods=["GET", "POST"])
    @exige()
    def seguranca():
        s = g.sessao
        c = conn()
        u = c.execute("SELECT * FROM usuarios WHERE id = ?", (s["usuario_id"],)).fetchone()
        erro, novo, qr = None, None, None
        if request.method == "POST":
            acao = request.form.get("acao")
            if not senhas.conferir(request.form.get("senha", ""), u["senha_hash"]):
                erro = "Senha atual não confere."
            elif acao == "ligar" and not u["totp_segredo"]:
                segredo = request.form.get("segredo", "")
                passo = totp.conferir(segredo, request.form.get("codigo", "")) if len(segredo) == 32 else None
                if passo is None:
                    erro, novo = "Código não confere. Confira a hora do celular e tente de novo.", segredo
                else:
                    c.execute("UPDATE usuarios SET totp_segredo = ?, totp_ultimo_passo = ? WHERE id = ?",
                              (protecao.cifrar(segredo.encode("ascii")), passo, u["id"]))
                    registro.registrar(c, "2fa_ligado", u["login"], ip())
                    return redirect("/seguranca")
            elif acao == "desligar" and u["totp_segredo"]:
                c.execute("UPDATE usuarios SET totp_segredo = NULL, totp_ultimo_passo = 0 WHERE id = ?", (u["id"],))
                registro.registrar(c, "2fa_desligado", u["login"], ip())
                return redirect("/seguranca")
        if not u["totp_segredo"]:
            novo = novo or totp.novo_segredo()
            qr = segno.make(totp.link_app(novo, u["login"]), error="m").png_data_uri(scale=5, border=2)
        sessoes = c.execute(
            "SELECT * FROM sessoes WHERE usuario_id = ? AND encerrada_em IS NULL ORDER BY ultimo_uso DESC",
            (u["id"],)).fetchall()
        return pagina("seguranca.html", tem_2fa=bool(u["totp_segredo"]), segredo=novo, qr=qr, erro=erro,
                      sessoes=sessoes, sessao_id=s["id"])

    # ---------------------------------------------------------- administração
    @app.route("/admin/usuarios")
    @exige(config.ADMIN)
    def admin_usuarios():
        usuarios = conn().execute(
            """SELECT u.*, p.nome AS perfil,
                      (SELECT COUNT(*) FROM sessoes s WHERE s.usuario_id = u.id AND s.encerrada_em IS NULL) AS sessoes
               FROM usuarios u JOIN perfis p ON p.id = u.perfil_id ORDER BY u.ativo DESC, u.nome""").fetchall()
        return pagina("admin_usuarios.html", usuarios=usuarios, agora=agora())

    @app.route("/admin/usuarios/novo", methods=["GET", "POST"])
    @exige(config.ADMIN)
    def admin_novo_usuario():
        c = conn()
        perfis = c.execute("SELECT * FROM perfis ORDER BY id").fetchall()
        erro, criado = None, None
        if request.method == "POST":
            provisoria = senhas.senha_temporaria()
            try:
                uid = contas.criar_usuario(c, request.form.get("login", ""), request.form.get("nome", ""),
                                           int(request.form.get("perfil_id", 0)), provisoria, g.sessao["login"])
                u = c.execute("SELECT u.login, p.nome AS perfil FROM usuarios u JOIN perfis p ON p.id = u.perfil_id WHERE u.id = ?", (uid,)).fetchone()
                registro.registrar(c, "usuario_criado", g.sessao["login"], ip(), f"{u['login']} ({u['perfil']})")
                criado = {"login": u["login"], "senha": provisoria}
            except (ValueError, TypeError) as e:
                erro = str(e)
            except Exception:
                erro = "Perfil inválido."
        return pagina("admin_novo_usuario.html", perfis=perfis, erro=erro, criado=criado)

    @app.route("/admin/usuarios/<int:uid>", methods=["GET", "POST"])
    @exige(config.ADMIN)
    def admin_usuario(uid):
        c = conn()
        u = c.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
        if u is None:
            abort(404)
        quem = g.sessao["login"]
        aviso, erro, provisoria = None, None, None
        if request.method == "POST":
            acao = request.form.get("acao")
            if acao == "salvar":
                perfil_id = int(request.form.get("perfil_id", u["perfil_id"]))
                ativo = 1 if request.form.get("ativo") else 0
                extras = sorted(set(request.form.getlist("extra")) & set(config.TODAS_PERMISSOES))
                c.execute("BEGIN IMMEDIATE")
                c.execute("UPDATE usuarios SET nome = ?, perfil_id = ?, ativo = ? WHERE id = ?",
                          (request.form.get("nome", u["nome"]).strip()[:80] or u["nome"], perfil_id, ativo, uid))
                c.execute("DELETE FROM usuario_permissoes_extras WHERE usuario_id = ?", (uid,))
                c.executemany("INSERT INTO usuario_permissoes_extras VALUES (?,?,?,?)",
                              [(uid, p, quem, agora()) for p in extras])
                if not _admins_ativos(c):
                    c.execute("ROLLBACK")
                    erro = "Precisa sobrar pelo menos um administrador ativo."
                else:
                    c.execute("COMMIT")
                    if not ativo:
                        contas.encerrar_sessoes(c, uid, "usuário desligado")
                    perfil = c.execute("SELECT nome FROM perfis WHERE id = ?", (perfil_id,)).fetchone()[0]
                    registro.registrar(c, "usuario_alterado", quem, ip(),
                                       f"{u['login']}: perfil {perfil}, {'ativo' if ativo else 'DESLIGADO'}, "
                                       f"extras {', '.join(extras) or 'nenhum'}")
                    aviso = "Alterações salvas."
            elif acao == "redefinir_senha":
                provisoria = senhas.senha_temporaria()
                contas.definir_senha(c, uid, provisoria, trocar_no_proximo=True)
                contas.encerrar_sessoes(c, uid, "senha redefinida")
                registro.registrar(c, "senha_redefinida", quem, ip(), u["login"])
            elif acao == "desbloquear":
                c.execute("UPDATE usuarios SET falhas_seguidas = 0, bloqueado_ate = NULL WHERE id = ?", (uid,))
                registro.registrar(c, "usuario_desbloqueado", quem, ip(), u["login"])
                aviso = "Usuário desbloqueado."
            elif acao == "encerrar_sessoes":
                n = contas.encerrar_sessoes(c, uid, f"encerrada por {quem}",
                                            exceto_id=g.sessao["id"] if uid == g.sessao["usuario_id"] else None)
                registro.registrar(c, "sessoes_encerradas", quem, ip(), f"{u['login']}: {n}")
                aviso = f"{n} sessão(ões) encerrada(s)."
            elif acao == "desligar_2fa":
                c.execute("UPDATE usuarios SET totp_segredo = NULL, totp_ultimo_passo = 0 WHERE id = ?", (uid,))
                registro.registrar(c, "2fa_desligado", quem, ip(), f"de {u['login']} pelo administrador")
                aviso = "Verificação em 2 etapas desligada para este usuário."
            u = c.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
        perfis = c.execute("SELECT * FROM perfis ORDER BY id").fetchall()
        extras = {l[0] for l in c.execute("SELECT permissao FROM usuario_permissoes_extras WHERE usuario_id = ?", (uid,))}
        do_perfil = {l[0] for l in c.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id = ?", (u["perfil_id"],))}
        ultimos = c.execute("SELECT * FROM registro WHERE usuario = ? ORDER BY id DESC LIMIT 30", (u["login"],)).fetchall()
        return pagina("admin_usuario.html", u=u, perfis=perfis, extras=extras, do_perfil=do_perfil,
                      todas=config.TODAS_PERMISSOES, aviso=aviso, erro=erro, provisoria=provisoria,
                      ultimos=ultimos, agora=agora())

    @app.route("/admin/perfis", methods=["GET", "POST"])
    @exige(config.ADMIN)
    def admin_perfis():
        c = conn()
        erro = None
        if request.method == "POST":
            nome = request.form.get("nome", "").strip()[:40]
            if not nome:
                erro = "Dê um nome ao perfil."
            elif c.execute("SELECT 1 FROM perfis WHERE nome = ?", (nome,)).fetchone():
                erro = "Já existe um perfil com esse nome."
            else:
                cur = c.execute("INSERT INTO perfis (nome, descricao, criado_em) VALUES (?, ?, ?)",
                                (nome, request.form.get("descricao", "").strip()[:120], agora()))
                registro.registrar(c, "perfil_criado", g.sessao["login"], ip(), nome)
                return redirect(f"/admin/perfis/{cur.lastrowid}")
        perfis = c.execute(
            """SELECT p.*, (SELECT COUNT(*) FROM usuarios u WHERE u.perfil_id = p.id AND u.ativo) AS usuarios,
                      (SELECT COUNT(*) FROM perfil_permissoes pp WHERE pp.perfil_id = p.id) AS permissoes
               FROM perfis p ORDER BY p.id""").fetchall()
        return pagina("admin_perfis.html", perfis=perfis, erro=erro)

    @app.route("/admin/perfis/<int:pid>", methods=["GET", "POST"])
    @exige(config.ADMIN)
    def admin_perfil(pid):
        c = conn()
        p = c.execute("SELECT * FROM perfis WHERE id = ?", (pid,)).fetchone()
        if p is None:
            abort(404)
        travado = p["nome"] == "Administrador"
        aviso = None
        if request.method == "POST" and not travado:
            novas = sorted(set(request.form.getlist("permissao")) & set(config.TODAS_PERMISSOES))
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE perfis SET descricao = ? WHERE id = ?", (request.form.get("descricao", "").strip()[:120], pid))
            c.execute("DELETE FROM perfil_permissoes WHERE perfil_id = ?", (pid,))
            c.executemany("INSERT INTO perfil_permissoes VALUES (?, ?)", [(pid, x) for x in novas])
            if not _admins_ativos(c):
                c.execute("ROLLBACK")
                aviso = "Não salvo: precisa sobrar pelo menos um administrador ativo."
            else:
                c.execute("COMMIT")
                registro.registrar(c, "perfil_alterado", g.sessao["login"], ip(),
                                   f"{p['nome']}: {len(novas)} permissões")
                aviso = "Perfil salvo. Vale na próxima página que cada usuário abrir."
            p = c.execute("SELECT * FROM perfis WHERE id = ?", (pid,)).fetchone()
        tem = {l[0] for l in c.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id = ?", (pid,))}
        return pagina("admin_perfil.html", p=p, tem=tem, todas=config.TODAS_PERMISSOES, travado=travado, aviso=aviso)

    @app.route("/admin/registro")
    @exige(config.ADMIN)
    def admin_registro():
        c = conn()
        filtros, valores = [], []
        usuario = request.args.get("usuario", "").strip()[:60]
        evento = request.args.get("evento", "")
        dia = request.args.get("dia", "")[:10]
        if usuario:
            filtros.append("usuario = ?"); valores.append(usuario)
        if evento in registro.EVENTOS:
            filtros.append("evento = ?"); valores.append(evento)
        if dia:
            filtros.append("substr(quando, 1, 10) = ?"); valores.append(dia)
        where = ("WHERE " + " AND ".join(filtros)) if filtros else ""
        linhas = c.execute(f"SELECT * FROM registro {where} ORDER BY id DESC LIMIT 500", valores).fetchall()
        conferidas, quebra = registro.verificar(c)
        if request.args.get("csv"):
            saida = io.StringIO()
            saida.write("quando;evento;usuario;ip;detalhe\n")
            for l in linhas:
                saida.write(";".join(str(l[k]).replace(";", ",").replace("\n", " ")
                                     for k in ("quando", "evento", "usuario", "ip", "detalhe")) + "\n")
            resp = make_response(saida.getvalue().encode("utf-8-sig"))
            resp.headers["Content-Type"] = "text/csv; charset=utf-8"
            resp.headers["Content-Disposition"] = "attachment; filename=registro_de_acesso.csv"
            return resp
        usuarios = [l[0] for l in c.execute("SELECT login FROM usuarios ORDER BY login")]
        return pagina("admin_registro.html", linhas=linhas, conferidas=conferidas, quebra=quebra,
                      usuario=usuario, evento=evento, dia=dia, usuarios=usuarios)

    @app.route("/admin/sessoes")
    @exige(config.ADMIN)
    def admin_sessoes():
        sessoes = conn().execute(
            """SELECT s.*, u.login, u.nome FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id
               WHERE s.encerrada_em IS NULL ORDER BY s.ultimo_uso DESC""").fetchall()
        return pagina("admin_sessoes.html", sessoes=sessoes)

    # ------------------------------------------------ mapa do estoque (26/11)
    # A planilha é só lida; as edições vão para data\estoque.db (servidor/estoque.py) e para o registro de acesso.
    def _planilha_estoque():
        return estoque.planilha(app.config.get("ESTOQUE_PLANILHA"))

    @app.route("/estoque")
    @exige(config.VER_ESTOQUE)
    def estoque_mapa():
        s = g.sessao
        g.csp = CSP_ESTOQUE
        g.camera = True
        registro.registrar(conn(), "pagina", s["login"], ip(), "portal/estoque")
        return pagina("estoque.html", pode_editar=config.EDITAR_ESTOQUE in s["permissoes"],
                      pode_encerrar=config.ADMIN in s["permissoes"])

    @app.route("/estoque/dados")
    @exige(config.VER_ESTOQUE)
    def estoque_dados():
        try:
            dados = estoque.dados_do_mapa(conn_estoque(), app.config.get("ESTOQUE_PLANILHA"))
        except estoque.ErroEstoque as e:
            return jsonify({"erro": str(e)}), 503
        dados["pode_editar"] = config.EDITAR_ESTOQUE in g.sessao["permissoes"]
        return jsonify(dados)

    def _edicao(funcao, evento):
        try:
            resumo = funcao()
        except estoque.ErroEstoque as e:
            return jsonify({"ok": False, "erro": str(e)}), 400
        registro.registrar(conn(), evento, g.sessao["login"], ip(), resumo)
        return jsonify({"ok": True, "msg": resumo})

    @app.route("/estoque/editar", methods=["POST"])
    @exige(config.EDITAR_ESTOQUE)
    def estoque_editar():
        return _edicao(lambda: estoque.editar(conn_estoque(), _planilha_estoque(), g.sessao["login"], ip(),
                                              request.form), "estoque_ajuste")

    @app.route("/estoque/recontagem", methods=["POST"])
    @exige(config.EDITAR_ESTOQUE)
    def estoque_recontagem():
        f, login = request.form, g.sessao["login"]

        def acao():
            if f.get("acao") == "resolver":
                rid = estoque._inteiro(f.get("id")) or 0
                estoque.resolver_recontagem(conn_estoque(), login, rid, f.get("resultado", ""))
                return f"recontagem {rid} resolvida: {f.get('resultado', '')[:100]}"
            rua, predio, nivel = (estoque._inteiro(f.get(c)) or 0 for c in ("rua", "predio", "nivel"))
            estoque.marcar_recontagem(conn_estoque(), login, rua, predio, nivel, f.get("motivo", ""))
            return f"marcou R{rua}·P{predio}·N{nivel} para recontar: {f.get('motivo', '')[:100]}"
        return _edicao(acao, "estoque_recontagem")

    @app.route("/estoque/encerrar", methods=["POST"])
    @exige(config.ADMIN)
    def estoque_encerrar():
        return _edicao(lambda: f"{estoque.encerrar_ajustes(conn_estoque(), g.sessao['login'])} edições encerradas "
                               "(planilha atualizada)", "estoque_encerrado")

    # 27/11 (logística): etiquetas com QR code. O empilhador aponta a câmera do celular e o mapa abre já no item
    # (por código do produto) ou na posição da prateleira, sem procurar pela descrição.
    @app.route("/estoque/etiquetas")
    @exige(config.VER_ESTOQUE)
    def estoque_etiquetas():
        g.csp = CSP_ESTOQUE
        tipo = "posicao" if request.args.get("tipo") == "posicao" else "produto"
        rua = estoque._inteiro(request.args.get("rua"))
        rua = rua if rua and 1 <= rua <= estoque.RUAS else None
        filtro = (request.args.get("busca") or "").strip()[:80]
        try:
            lista = estoque.etiquetas(conn_estoque(), app.config.get("ESTOQUE_PLANILHA"), tipo, rua, filtro)
        except estoque.ErroEstoque as e:
            abort(503, str(e))
        # O QR leva o endereço pelo IP desta máquina (o celular não entende o nome do Windows)
        cel = _endereco_celular()
        base = cel["url"] if cel else request.host_url
        param = "pos" if tipo == "posicao" else "codigo"
        for e in lista:
            url = f"{base}estoque?{param}={quote(e['codigo'], safe='')}"
            e["qr"] = segno.make(url, error="m").svg_data_uri(border=1)
        registro.registrar(conn(), "pagina", g.sessao["login"], ip(),
                           f"portal/estoque/etiquetas {tipo} ({len(lista)})")
        return pagina("estoque_etiquetas.html", etiquetas=lista, tipo=tipo, rua=rua, busca=filtro, base=base,
                      ruas=range(1, estoque.RUAS + 1))

    @app.route("/estoque/excel")
    @exige(config.VER_ESTOQUE)
    def estoque_excel():
        try:
            conteudo = estoque.exportar_excel(conn_estoque(), app.config.get("ESTOQUE_PLANILHA"))
        except estoque.ErroEstoque as e:
            abort(503, str(e))
        registro.registrar(conn(), "estoque_exportado", g.sessao["login"], ip(), "Excel do estoque atualizado")
        resp = make_response(conteudo)
        resp.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        resp.headers["Content-Disposition"] = f'attachment; filename="estoque_atualizado_{agora()[:10]}.xlsx"'
        return resp

    # --------------------------------------------- usados pelo Caddy e painéis
    @app.route("/interno/autorizar")
    def interno_autorizar():
        """forward_auth do Caddy: 200 deixa passar; senão manda entrar / nega."""
        app_ = request.args.get("app", "")
        s = contas.sessao(conn(), request.cookies.get(config.COOKIE_SESSAO), ip())
        uri = request.headers.get("X-Forwarded-Uri", f"/{app_}/")
        quer_pagina = "text/html" in request.headers.get("Accept", "")
        if s is None or s["etapa"] != "ok":
            if quer_pagina and request.headers.get("X-Forwarded-Method", "GET") == "GET":
                return redirect("/entrar?volta=" + quote(volta_segura(uri)))
            return "", 401
        if not any(p.startswith(f"{app_}/") for p in s["permissoes"]):
            if quer_pagina:
                return redirect("/?sem_acesso=" + quote(app_))
            return "", 403
        resp = make_response("", 200)
        resp.headers["X-Cr-Usuario"] = s["login"]
        return resp

    @app.route("/interno/sessao", methods=["POST"])
    def interno_sessao():
        """Os painéis perguntam a cada página: quem é, o que pode, e anotam a página."""
        dados = request.get_json(silent=True) or {}
        s = contas.sessao(conn(), str(dados.get("token", "")), str(dados.get("ip", ""))[:45])
        if s is None or s["etapa"] != "ok":
            return jsonify({"ok": False}), 401
        app_, pag = str(dados.get("app", ""))[:30], str(dados.get("pagina", ""))[:60]
        permissao = config.permissao_pagina(app_, pag)
        permitido = permissao in s["permissoes"]
        c = conn()
        if permissao != s["ultima_pagina"]:
            c.execute("UPDATE sessoes SET ultima_pagina = ? WHERE id = ?", (permissao, s["id"]))
            registro.registrar(c, "pagina" if permitido else "acesso_negado", s["login"],
                               str(dados.get("ip", "")) or s["ip"], permissao)
        pref = banco.preferencias(c, s["usuario_id"])   # 17/12: tema da pessoa (usado pelos painéis)
        return jsonify({"ok": True, "login": s["login"], "nome": s["nome"], "perfil": s["perfil"],
                        "permissoes": s["permissoes"], "permitido": permitido,
                        "tema": {"destaque": pref["destaque"], "efeitos": pref["efeitos"]},
                        # 17/12 (tema global): as cores prontas dos dois modos, da mesma conta do /tema.css. Os painéis
                        # só aplicam; não calculam cor (uma conta só, a mesma do portal).
                        "cores": {"escuro": temas.tokens(pref["destaque"], "escuro"),
                                  "claro": temas.tokens(pref["destaque"], "claro")},
                        "menu": config.menu_do_usuario(s["permissoes"]),
                        # 17/12 (menu do topo): a organização por módulo sai daqui (servidor/menu.py), a mesma do portal
                        "modulos": menu_lateral.organizar(config.menu_do_usuario(s["permissoes"]))})

    return app


def _admins_ativos(conn):
    return conn.execute(
        """SELECT COUNT(*) FROM usuarios u WHERE u.ativo AND (
               EXISTS (SELECT 1 FROM perfil_permissoes pp WHERE pp.perfil_id = u.perfil_id AND pp.permissao = 'admin')
            OR EXISTS (SELECT 1 FROM usuario_permissoes_extras e WHERE e.usuario_id = u.id AND e.permissao = 'admin'))"""
    ).fetchone()[0]


def _sincronizar_administrador(conn):
    """O perfil Administrador sempre tem todas as permissões (inclusive páginas novas)."""
    p = conn.execute("SELECT id FROM perfis WHERE nome = 'Administrador'").fetchone()
    if p:
        conn.executemany("INSERT OR IGNORE INTO perfil_permissoes VALUES (?, ?)",
                         [(p[0], x) for x in config.TODAS_PERMISSOES])


def _porta_aberta(porta):
    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=0.3):
            return True
    except OSError:
        return False


if __name__ == "__main__":
    from waitress import serve
    # clear_untrusted_proxy_headers=False: o waitress apagaria o X-Forwarded-For
    # posto pelo Caddy, e o registro de acesso anotaria 127.0.0.1 em vez do PC real.
    serve(criar_app(), host=config.HOST, port=config.PORTA, threads=8, ident="",
          clear_untrusted_proxy_headers=False)
