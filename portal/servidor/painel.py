"""Tela inicial como centro de comando (14/12, pedido do usuário).

O portal NÃO calcula nada do faturamento: lê o retrato `analise_faturamento/data/painel_inicio.json`, que a importação
automática grava de 5 em 5 min com as mesmas contas das páginas (ver `dashboard/utils/painel_inicio.py` de lá). Aqui só:

- escolhe o que cada pessoa vê pelas permissões (valores em R$ só com `faturamento/inicio`; cada aviso só para quem pode
  abrir a página dele, e as pendências da Saúde só das abas liberadas);
- põe os avisos em ordem de gravidade;
- calcula a geometria dos gráficos (SVG desenhado no servidor: a CSP do portal não permite script).
"""
import json
import os
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config

ARQUIVO = Path(os.environ.get("CR_PAINEL_INICIO")
               or config.RAIZ.parent / "analise_faturamento" / "data" / "painel_inicio.json")
MINUTOS_VELHO = 15          # retrato mais velho que isso: a tela avisa (a importação roda de 5 em 5 min)
_cache = {"chave": None, "dados": None}

MESES = ("", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")
DIAS_SEMANA = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")

ORDEM_GRUPOS = ("Hoje", "Pedidos", "Expedição e fretes", "Notas e exceções", "Vendas e análises", "Financeiro",
                "Filial e estoque")   # mesma ordem do menu lateral (ORGANIZACAO nos utils/portal.py dos painéis)


# --------------------------------------------------------------------------- leitura
def ler(arquivo=None):
    """O retrato (dict) ou None. Relido só quando o arquivo muda."""
    arquivo = Path(arquivo or ARQUIVO)
    try:
        st = arquivo.stat()
    except OSError:
        return None
    chave = (str(arquivo), st.st_mtime_ns, st.st_size)
    if _cache["chave"] != chave:
        try:
            _cache["dados"] = json.loads(arquivo.read_text(encoding="utf-8"))
            _cache["chave"] = chave
        except (OSError, ValueError):
            return None
    return _cache["dados"]


# --------------------------------------------------------------------------- formatos
def brl(v, curto=False):
    if v is None:
        return "—"
    v = float(v)
    if curto:
        a = abs(v)
        if a >= 1_000_000:
            return f"R$ {v / 1_000_000:.2f} mi".replace(".", ",")
        if a >= 1_000:
            return f"R$ {v / 1_000:.0f} mil"
        return f"R$ {v:.0f}"
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _quando(iso, agora):
    try:
        t = datetime.fromisoformat(str(iso)[:19])
    except ValueError:
        return str(iso)
    if t.date() == agora.date():
        return t.strftime("%H:%M")
    if t.date() == agora.date() - timedelta(days=1):
        return "ontem " + t.strftime("%H:%M")
    return t.strftime("%d/%m %H:%M")


# --------------------------------------------------------------------------- gráficos
def grafico_mes(serie, dia, previsao=None, largura=640, altura=230):
    """Acumulado do mês atual x mês anterior (pela posição no mês) + faixa da previsão até o fim do mês.

    Tudo sai em coordenadas do SVG; nenhum número é recalculado (o acumulado é a soma da série diária do retrato)."""
    hoje = date.fromisoformat(dia)
    ini = hoje.replace(day=1)
    ant_ini = (ini - timedelta(days=1)).replace(day=1)
    n_dias = monthrange(hoje.year, hoje.month)[1]
    n_ant = monthrange(ant_ini.year, ant_ini.month)[1]

    def acumulado(primeiro, ultimo_dia):
        tot, pts = 0.0, []
        for d in range(1, ultimo_dia + 1):
            tot += float(serie.get(primeiro.replace(day=d).isoformat(), 0) or 0)
            pts.append((d, tot))
        return pts
    atual = acumulado(ini, hoje.day)
    anterior = acumulado(ant_ini, n_ant)
    if not anterior or not atual:
        return None
    topo = max([anterior[-1][1], atual[-1][1]] + ([float(previsao["p90"])] if previsao else []))
    topo = max(topo * 1.08, 1.0)
    m_esq, m_dir, m_cima, m_baixo = 64, 14, 14, 26
    w, h = largura - m_esq - m_dir, altura - m_cima - m_baixo

    def x(d, total=n_dias):
        return round(m_esq + (d - 1) / max(total - 1, 1) * w, 1)

    def y(v):
        return round(m_cima + h - v / topo * h, 1)

    def linha(pts, total):
        return " ".join(f"{x(d, total)},{y(v)}" for d, v in pts)

    # o mês anterior é desenhado na mesma escala de dias do mês atual (dia 30 de nov sob o dia 30 de dez)
    ant_pts = linha([(d, v) for d, v in anterior if d <= n_dias], n_dias)
    atu = linha(atual, n_dias)
    area = f"{x(1)},{y(0)} {atu} {x(hoje.day)},{y(0)}"
    marcas = []
    passo = _passo(topo)
    v = passo
    while v < topo:
        marcas.append({"y": y(v), "rotulo": brl(v, curto=True)})
        v += passo
    cone = p50 = None
    if previsao and hoje.day < n_dias:
        x0, y0 = x(hoje.day), y(atual[-1][1])
        cone = f"{x0},{y0} {x(n_dias)},{y(float(previsao['p90']))} {x(n_dias)},{y(float(previsao['p10']))}"
        p50 = {"x1": x0, "y1": y0, "x2": x(n_dias), "y2": y(float(previsao["p50"]))}
    eixo_x = [{"x": x(d), "rotulo": str(d)} for d in sorted({1, 10, 20, n_dias})]
    return {"largura": largura, "altura": altura, "anterior": ant_pts, "atual": atu, "area": area,
            "ponto": {"x": x(hoje.day), "y": y(atual[-1][1])}, "marcas": marcas, "eixo_x": eixo_x,
            "base": y(0), "esq": m_esq, "dir": largura - m_dir, "cone": cone, "p50": p50,
            "mes": MESES[hoje.month], "mes_anterior": MESES[ant_ini.month],
            "anterior_total": anterior[-1][1]}


def _passo(topo):
    """Passo 'redondo' para 3 a 5 linhas de grade."""
    bruto = topo / 4
    mag = 10 ** (len(str(int(bruto))) - 1)
    for m in (1, 2, 2.5, 5, 10):
        if bruto <= m * mag:
            return m * mag
    return 10 * mag


def mapa_calor(serie, dia, semanas=12):
    """Faturamento por dia nas últimas `semanas` semanas: colunas = semanas, linhas = dias da semana.

    Sábado e domingo só aparecem se houver venda neles (dia sem nota útil = 0, dia sem dado = vazio)."""
    hoje = date.fromisoformat(dia)
    seg = hoje - timedelta(days=hoje.weekday()) - timedelta(weeks=semanas - 1)
    valores = {date.fromisoformat(k): float(v) for k, v in serie.items()}
    fim_de_semana = any(d.weekday() >= 5 and v > 0 for d, v in valores.items() if d >= seg)
    linhas = 7 if fim_de_semana else 5
    maior = max([v for d, v in valores.items() if seg <= d <= hoje] or [0]) or 1
    tam, gap, esq, cima = 22, 5, 34, 18
    celulas, meses = [], []
    for s in range(semanas):
        inicio = seg + timedelta(weeks=s)
        if s == 0 or inicio.month != (inicio - timedelta(weeks=1)).month:
            meses.append({"x": esq + s * (tam + gap), "rotulo": MESES[inicio.month][:3]})
        for wd in range(linhas):
            d = inicio + timedelta(days=wd)
            if d > hoje:
                continue
            v = valores.get(d)
            nivel = 0 if not v else min(5, 1 + int(v / maior * 4.999))
            celulas.append({"x": esq + s * (tam + gap), "y": cima + wd * (tam + gap), "nivel": nivel,
                            "hoje": d == hoje,
                            "dica": f"{DIAS_SEMANA[d.weekday()]} {d.strftime('%d/%m')}: "
                                    + (brl(v) if v else ("sem venda" if v == 0 else "sem dado"))})
    return {"celulas": celulas, "meses": meses, "tam": tam,
            "dias": [{"y": cima + i * (tam + gap) + tam - 4, "rotulo": DIAS_SEMANA[i]} for i in range(linhas)],
            "largura": esq + semanas * (tam + gap), "altura": cima + linhas * (tam + gap), "maior": brl(maior, curto=True)}


# --------------------------------------------------------------------------- avisos
def avisos(d, perms):
    """Lista ordenada (crítico, atenção, informação) do que precisa de alguém, só do que a pessoa pode abrir."""
    itens = []

    def pode(p):
        return p in perms

    def add(nivel, qtd, titulo, detalhe, app, pagina, sufixo=""):
        if qtd and pode(config.permissao_pagina(app, pagina)):
            itens.append({"nivel": nivel, "qtd": qtd, "titulo": titulo, "detalhe": detalhe,
                          "url": config.url_pagina(app, pagina) + sufixo})
    at = d.get("atualizacao") or {}
    if at.get("alerta") and (at.get("minutos_desde_ok") or 0) > 20:
        add("critico", "!", "Leitura dos XMLs parada", at["alerta"], "faturamento", "Saude_dos_Dados")
    lib = d.get("liberacoes") or {}
    urg_atr = [r for r in lib.get("atrasados", []) if r.get("urgente")]
    if urg_atr:
        add("critico", len(urg_atr), "Urgente parado há mais de 2 h",
            "Pedido " + ", ".join(str(r["numero"]) for r in urg_atr[:4]), "faturamento", "Liberacao_de_Pedidos")
    novos = lib.get("novos", [])
    if novos:
        add("atencao", len(novos), "Liberado sem ciente da logística",
            "Pedido " + ", ".join(str(r["numero"]) for r in novos[:4]), "faturamento", "Liberacao_de_Pedidos")
    norm_atr = [r for r in lib.get("atrasados", []) if not r.get("urgente")]
    if norm_atr:
        add("atencao", len(norm_atr), "Liberado há 1 dia útil sem andar",
            "Pedido " + ", ".join(str(r["numero"]) for r in norm_atr[:4]), "faturamento", "Liberacao_de_Pedidos")
    # pendências só das abas da Saúde liberadas (sem nenhuma aba marcada = todas, a mesma regra dos painéis)
    saude = "faturamento/Saude_dos_Dados"
    marcadas = {c for c, _ in config.ABAS_DAS_PAGINAS.get(saude, []) if config.permissao_aba(saude, c) in perms}
    for p in d.get("pendencias") or []:
        if p["qtd"] and (not marcadas or p.get("chave") in marcadas):
            add("atencao", p["qtd"], p["nome"], "Saúde dos dados", "faturamento", "Saude_dos_Dados")
    op = d.get("operacao") or {}
    if op.get("separados_nao_liberados"):
        add("atencao", op["separados_nao_liberados"], "Separado e não liberado para faturar", "logística",
            "faturamento", "Separacao_de_Pedidos")
    if op.get("canhotos_atrasados"):
        add("atencao", op["canhotos_atrasados"], "Canhoto do nosso carro atrasado", "5+ dias úteis desde a entrega",
            "fretes", "Saidas_do_dia")
    if op.get("sem_agendamento"):
        add("atencao", op["sem_agendamento"], "NF esperando agendamento", "Bazar Estrela e MEGAMAX", "fretes", "Agendamentos")
    if op.get("sem_resposta"):
        quem = ", ".join(f"{t.title()} ({n})" for t, n in (op.get("sem_resposta_por") or {}).items())
        add("atencao", op["sem_resposta"], "Transportadora sem resposta há 2 h", quem, "fretes", "Cotacoes")
    if op.get("ocorrencias_abertas"):
        add("info", op["ocorrencias_abertas"], "Ocorrências em andamento", "atraso, avaria ou extravio",
            "fretes", "Ocorrencias")
    ordem = {"critico": 0, "atencao": 1, "info": 2}
    return sorted(itens, key=lambda i: ordem[i["nivel"]])


# --------------------------------------------------------------------------- montar
def vista(permissoes, mais_usadas=(), agora=None, dados=None):
    """Tudo que o template precisa, já filtrado pelas permissões. None = sem retrato (a tela mostra só o catálogo)."""
    agora = agora or datetime.now()
    d = dados if dados is not None else ler()
    if not d:
        return None
    perms = set(permissoes)

    def pode(p):
        return p in perms
    valores = pode("faturamento/inicio")
    gerado = datetime.fromisoformat(d["gerado_em"])
    idade = int((agora - gerado).total_seconds() // 60)
    num = d.get("numeros") or {}
    v = {"gerado": _quando(d["gerado_em"], agora), "velho": idade > MINUTOS_VELHO, "idade": idade,
         "valores": valores, "erros": list((d.get("erros") or {}).keys())}
    if valores and num:
        ant = num.get("mes_anterior_mesmo_periodo") or 0
        var = (num["faturamento_mes"] / ant - 1) * 100 if ant else None
        prev = d.get("previsao")
        v["mes"] = {"valor": brl(num["faturamento_mes"]), "notas": num["notas_venda_mes"],
                    "variacao": None if var is None else round(var), "anterior": brl(ant),
                    "dia": brl(num["faturamento_dia"]), "notas_dia": num["notas_venda_dia"],
                    "previsao": None if not prev else {"p50": brl(prev["p50"], curto=True),
                                                      "faixa": f"{brl(prev['p10'], curto=True)} a {brl(prev['p90'], curto=True)}",
                                                      "feita": date.fromisoformat(prev["feita_em"]).strftime("%d/%m")}}
        v["grafico"] = grafico_mes(d.get("serie") or {}, d["dia"], prev)
        # 17/12 (redesign): medidor realizado / previsão P50 do mês. Não há meta cadastrada no sistema: a referência é
        # a previsão que a página Previsão já calcula (o texto da tela diz isso).
        if prev and prev.get("p50"):
            pct = num["faturamento_mes"] / float(prev["p50"]) * 100
            v["medidor"] = {"pct": round(pct), "arco": round(min(pct, 100) / 100, 4),
                            "realizado": brl(num["faturamento_mes"], curto=True), "p50": brl(prev["p50"], curto=True)}
        v["calor"] = mapa_calor(d.get("serie") or {}, d["dia"])
    nh = d.get("notas_hoje") or {}
    v["hoje"] = {"emitidas": nh.get("emitidas"), "canceladas": nh.get("canceladas"),
                 "notas_venda": num.get("notas_venda_dia"), "notas_mes": num.get("notas_venda_mes")}
    ped = d.get("pedidos")
    if ped and (pode("faturamento/Faturar") or pode("faturamento/Separacao_de_Pedidos")):
        alvo = "/faturamento/Faturar" if pode("faturamento/Faturar") else "/faturamento/Separacao_de_Pedidos"
        v["fluxo"] = {"url": alvo, "etapas": [
            {"rotulo": "Aguardando separação", "qtd": ped["aguardando_separacao"]},
            {"rotulo": "Separados", "qtd": ped["separados"]},
            {"rotulo": "Prontos para faturar", "qtd": ped["prontos"], "foco": True},
            {"rotulo": "Faturados hoje", "qtd": ped["faturados_hoje"]}],
            "agenda": ped["aguardando_agendamento"], "depois": ped["agendados_depois"]}
    v["avisos"] = avisos(d, perms)
    robo = d.get("robo") or {}
    if pode("faturamento/Faturar"):
        v["robo"] = {"ok": robo.get("estado") not in (None, "parado"), "texto": robo.get("mensagem") or "—"}
    at = []
    for e in d.get("atividade") or []:
        if e["tipo"] == "nf" and not pode("faturamento/Faturar") and not valores:
            continue
        if e["tipo"] == "liberacao" and not pode("faturamento/Liberacao_de_Pedidos"):
            continue
        at.append({"quando": _quando(e["quando"], agora), "tipo": e["tipo"], "titulo": e["titulo"],
                   "detalhe": e.get("detalhe") or "", "valor": brl(e["valor"]) if valores and e.get("valor") else ""})
    v["atividade"] = at[:8]
    v["atalhos"] = list(mais_usadas)[:6]
    return v


def mais_usadas(conn, login, permissoes, dias=30, n=6):
    """As páginas que a pessoa mais abriu nos últimos `dias` (registro de acesso), entre as que ela ainda pode abrir."""
    titulos = {config.permissao_pagina(a, p): (t, config.url_pagina(a, p), desc) for a, p, t, _g, desc in config.PAGINAS}
    for _a, _p, t, _g, desc, perm, url in config.PAGINAS_PORTAL:
        titulos[f"portal/{_p}"] = (t, url, desc)
    desde = (datetime.now() - timedelta(days=dias)).isoformat(timespec="seconds")
    linhas = conn.execute("""SELECT detalhe, COUNT(*) FROM registro WHERE evento = 'pagina' AND usuario = ? AND quando >= ?
                             GROUP BY detalhe ORDER BY 2 DESC""", (login, desde)).fetchall()
    out = []
    for det, qtd in linhas:
        chave = (det or "").split(" ")[0]
        if chave in titulos and (chave in permissoes or (chave == "portal/estoque" and config.VER_ESTOQUE in permissoes)):
            t, url, desc = titulos[chave]
            out.append({"titulo": t, "url": url, "descricao": desc, "vezes": qtd})
        if len(out) >= n:
            break
    return out


def barra(permissoes, agora=None, dados=None):
    """17/12 (redesign): o que a barra do topo mostra em todas as telas do portal: quantos avisos a pessoa tem (os mesmos
    da tela inicial, só do que ela pode abrir), a hora dos dados e para onde vai a busca de pedido/NF."""
    perms = set(permissoes)
    busca = (config.url_pagina("faturamento", "Consultar_Pedido")
             if config.permissao_pagina("faturamento", "Consultar_Pedido") in perms else None)
    agora = agora or datetime.now()
    d = dados if dados is not None else ler()
    if not d:
        return {"busca": busca, "avisos": None}
    lista = avisos(d, perms)
    idade = int((agora - datetime.fromisoformat(d["gerado_em"])).total_seconds() // 60)
    return {"busca": busca, "avisos": len(lista), "critico": any(a["nivel"] == "critico" for a in lista), "lista": lista,
            "gerado": _quando(d["gerado_em"], agora), "velho": idade > MINUTOS_VELHO, "idade": idade}
