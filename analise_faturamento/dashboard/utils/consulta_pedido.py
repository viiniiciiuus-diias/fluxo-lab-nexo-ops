"""Consulta de pedido (16/12, pedido do usuário): tudo o que o sistema sabe de um pedido ou de uma NF numa ficha só.

Só leitura. Junta o que já existe, sem campo novo e sem inventar: PDF do pedido (`pedidos_pdf` + o próprio PDF), fila,
liberação, separação, observações (`observacoes_pedido`, a mesma tabela do Faturar), encerramento, agendamento, NF
(`v_frete_nf`, parcelas, itens, eventos da SEFAZ), recusas/substitutas, trocas e, do Frete Analytics (cotacoes.db em
só leitura), cotação, romaneio, saída e ocorrências.

Pedido x NF: o número digitado é procurado como pedido E como NF. "NF 281458"/"pedido 900549" ou zeros na frente
(000281458) dizem qual é; se o mesmo número existir como os dois, a tela pergunta. O vínculo pedido -> NF é o de sempre
(`consulta.vinculos`: à mão > Protheus > CNPJ + valor + data), nunca pela sequência dos números.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal

from . import consulta, observacoes_pedido as OP, separacao as sep

RE_PREFIXO_NF = re.compile(r"^\s*(nf-?e?|nota( fiscal)?|danfe)\b", re.I)
RE_PREFIXO_PED = re.compile(r"^\s*(ped(ido)?|pv|ordem)\b", re.I)


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _existe_pedido(conn, n):
    """O número aparece como pedido em algum registro (PDF, fila, liberação, separação ou observação)."""
    for tabela in ("pedidos_pdf", "fila_pedidos", "pedidos_liberados", "separacao_mensagens", "separacao_eventos",
                   "pedidos_observacoes", "pedidos_encerrados"):
        if _tem(conn, tabela) and conn.execute(f"SELECT 1 FROM {tabela} WHERE numero = ? LIMIT 1", (n,)).fetchone():
            if tabela == "fila_pedidos" and conn.execute(
                    "SELECT 1 FROM fila_pedidos WHERE numero = ? AND ignorado = 0 LIMIT 1", (n,)).fetchone() is None \
                    and not (_tem(conn, "pedidos_pdf") and conn.execute(
                        "SELECT 1 FROM pedidos_pdf WHERE numero = ?", (n,)).fetchone()):
                continue          # colado por engano e ignorado na fila não é pedido
            return True
    return False


def identificar(conn, texto):
    """[{"tipo": "pedido"|"nf", "numero": n, "rotulo": str}] dos registros que existem com o número digitado.
    Prefixo ("NF", "pedido") ou zeros na frente limitam a busca; sem isso procura os dois e não escolhe."""
    texto = str(texto or "").strip()
    digitos = re.sub(r"\D", "", texto)
    if not digitos:
        return []
    n = int(digitos)
    so_nf = bool(RE_PREFIXO_NF.match(texto)) or digitos.startswith("0")
    so_ped = bool(RE_PREFIXO_PED.match(texto)) and not so_nf
    saida = []
    if not so_nf and _existe_pedido(conn, n):
        ped = consulta._pedido(conn, n, ler_texto=lambda _c: "") or {}
        saida.append({"tipo": "pedido", "numero": n,
                      "rotulo": f"Pedido {n}" + (f" · {ped['cliente']}" if ped.get("cliente") else "")})
    if not so_ped:
        nf = consulta._nf(conn, n)
        if nf:
            saida.append({"tipo": "nf", "numero": n, "rotulo": f"NF {n} · {nf['cliente']} · {nf['status'].lower()}"})
    return saida


# ---------------------------------------------------------------- itens do PDF do pedido
# Cópia do leitor de itens do frete_analytics (src/cotacao/leitor_pedido.py, _itens), de propósito: os projetos não
# importam código um do outro. MUDAR NOS DOIS se o layout do pedido mudar.

def _num(txt):
    return Decimal(txt.replace(".", "").replace(",", "."))


def _itens_pagina(pagina, colunas_anteriores=None):
    palavras = pagina.extract_words()
    cab = next((w for w in palavras if w["text"] == "Item"), None)
    if cab is None:
        return [], colunas_anteriores
    linha_cab = {w["text"].rstrip("."): w for w in palavras if abs(w["top"] - cab["top"]) < 3}
    x_prod = linha_cab["Produto"]["x0"] - 2
    marcas = [w["top"] for w in palavras if w["top"] > cab["top"] and (
        w["text"] == "Valor" or (w["x0"] < x_prod and re.match(r"(Obs|P.gina)", w["text"])))]
    fim = min(marcas) if marcas else pagina.height - 10
    topo, base = cab["bottom"] + 1, fim - 2
    x_desc = linha_cab["Descrição"]["x0"] - 2
    if "UM" in linha_cab:
        x_um, x_qtd = linha_cab["UM"]["x0"] - 3, linha_cab["UM"]["x1"] + 3
    elif colunas_anteriores:
        x_um, x_qtd = colunas_anteriores
    else:
        raise ValueError("cabeçalho dos itens sem a coluna UM")
    corpo = pagina.crop((0, topo, pagina.width, base)).extract_words(y_tolerance=1, x_tolerance=1.5, use_text_flow=True)
    col_item = [w for w in corpo if w["x1"] <= x_prod and re.fullmatch(r"\d{2}", w["text"])]
    col_prod = [w for w in corpo if x_prod <= w["x0"] < x_desc]
    col_num = [w for w in corpo if w["x0"] >= x_qtd]

    def eh_um(w):
        return re.fullmatch(r"[A-Z]{2,3}", w["text"]) and abs(w["x0"] - (x_um + 3)) <= 6

    col_desc = [w for w in corpo if x_desc <= w["x0"] < x_qtd and not eh_um(w)]
    inicios = sorted(col_item, key=lambda w: w["top"])
    itens = []
    for i, w_item in enumerate(inicios):
        y0 = w_item["top"] - 2
        y1 = inicios[i + 1]["top"] - 2 if i + 1 < len(inicios) else base

        def dentro(col):
            return sorted([w for w in col if y0 <= w["top"] < y1], key=lambda w: (round(w["top"]), w["x0"]))

        numeros = [w["text"] for w in dentro(col_num) if re.fullmatch(r"[\d.]*\d(,\d+)?", w["text"])]
        if len(numeros) < 3:
            raise ValueError(f"Item {w_item['text']}: colunas numéricas incompletas")
        itens.append({"Item": int(w_item["text"]),
                      "Código": next((w["text"] for w in dentro(col_prod) if re.match(r"^PA\w+\.\d{4}$", w["text"])), ""),
                      "Produto": " ".join(w["text"] for w in dentro(col_desc)),
                      "Quantidade": float(_num(numeros[0])), "Preço": float(_num(numeros[1])),
                      "Total": float(_num(numeros[2]))})
    return itens, (x_um, x_qtd)


_CACHE_ITENS = {}


def itens_do_pdf(arquivo):
    """Itens do PDF do pedido (lista de dicts) ou None se o PDF não estiver na pasta / não der para ler."""
    if not arquivo:
        return None
    caminho = consulta.pasta_pedidos() / arquivo
    try:
        chave = (str(caminho), caminho.stat().st_mtime)
    except OSError:
        return None
    if chave not in _CACHE_ITENS:
        try:
            import pdfplumber
            itens, colunas = [], None
            with pdfplumber.open(caminho) as pdf:
                for p in pdf.pages:
                    da_pagina, colunas = _itens_pagina(p, colunas)
                    itens.extend(da_pagina)
            _CACHE_ITENS[chave] = itens
        except Exception:
            _CACHE_ITENS[chave] = None
    return _CACHE_ITENS[chave]


# ---------------------------------------------------------------- ficha

def _linhas(conn, sql, args=()):
    cur = conn.execute(sql, args)
    nomes = [c[0] for c in cur.description]
    return [dict(zip(nomes, r)) for r in cur.fetchall()]


def _pedido_da_nf(conn, nf):
    mapa, origem = consulta.vinculos(conn)
    return mapa.get(int(nf)), origem.get(int(nf), "")


def ficha(conn, tipo, numero, conn_frete=None, hoje=None, ler_texto=None):
    """Tudo do pedido (ou da NF e do pedido ligado a ela). `conn_frete`: cotacoes.db em só leitura (ou None)."""
    hoje = hoje or date.today()
    numero = int(numero)
    mapa, origem = consulta.vinculos(conn)
    if tipo == "nf":
        pedido_n = mapa.get(numero)
        nfs_n = [numero]
        vinculo = origem.get(numero, "")
    else:
        pedido_n = numero
        nfs_n = sorted(nf for nf, p in mapa.items() if p == numero)
        vinculo = "; ".join(sorted({origem[nf] for nf in nfs_n}))
    f = {"tipo": tipo, "numero": numero, "pedido_numero": pedido_n, "vinculo": vinculo, "nf_protheus": None}
    f["pedido"] = consulta._pedido(conn, pedido_n, ler_texto) if pedido_n else None
    # NF lida do Protheus que ainda não está no banco (ou cancelada): mostra, sem inventar a nota
    if pedido_n and _tem(conn, "pedidos_nf_protheus"):
        r = conn.execute("SELECT nf, serie, lido_em, conferido_em FROM pedidos_nf_protheus WHERE pedido = ? "
                         "ORDER BY id DESC LIMIT 1", (pedido_n,)).fetchone()
        if r:
            f["nf_protheus"] = {"nf": r[0], "serie": r[1], "lido_em": r[2], "conferido_em": r[3]}
    f["nfs"] = [n for n in (consulta._nf(conn, x) for x in nfs_n) if n]
    nfs_n = [n["numero"] for n in f["nfs"]]

    # situação: a mesma do Faturar (sep.quadro)
    linha = None
    if pedido_n:
        q = sep.quadro(conn, hoje)
        q = q[q["pedido"] == pedido_n]
        linha = q.iloc[0].to_dict() if not q.empty else None
    f["quadro"] = linha

    if pedido_n:
        f["fila"] = _linhas(conn, "SELECT adicionado_em, tipo_envio, origem, ignorado, ignorado_em FROM fila_pedidos "
                                  "WHERE numero = ? ORDER BY id", (pedido_n,)) if _tem(conn, "fila_pedidos") else []
        f["pdfs"] = _linhas(conn, "SELECT arquivo, versao, data, lido_em, vendedor FROM pedidos_pdf WHERE numero = ? "
                                  "ORDER BY versao", (pedido_n,)) if _tem(conn, "pedidos_pdf") else []
        f["liberacoes"] = _linhas(conn, "SELECT * FROM pedidos_liberados WHERE numero = ? ORDER BY id",
                                  (pedido_n,)) if _tem(conn, "pedidos_liberados") else []
        f["liberacao_eventos"] = _linhas(conn, "SELECT acao, quando, por, detalhe FROM liberacoes_eventos WHERE numero = ? "
                                               "ORDER BY id", (pedido_n,)) if _tem(conn, "liberacoes_eventos") else []
        f["separacao"] = _linhas(conn, "SELECT etapa, quando, registrado_em, por, obs, desfeito_em FROM separacao_eventos "
                                       "WHERE numero = ? ORDER BY id", (pedido_n,)) if _tem(conn, "separacao_eventos") else []
        f["mensagens"] = _linhas(conn, "SELECT * FROM separacao_mensagens WHERE numero = ? ORDER BY id",
                                 (pedido_n,)) if _tem(conn, "separacao_mensagens") else []
        f["encerramentos"] = _linhas(conn, "SELECT motivo, nf, marcado_em, marcado_por, desfeito_em FROM pedidos_encerrados "
                                           "WHERE numero = ? ORDER BY id", (pedido_n,)) if _tem(conn, "pedidos_encerrados") else []
        f["aguardando_agendamento"] = _linhas(conn, "SELECT * FROM aguardando_agendamento WHERE pedido = ? ORDER BY id",
                                              (pedido_n,)) if _tem(conn, "aguardando_agendamento") else []
        f["observacoes"] = OP.listar(conn, pedido_n)
        f["observacoes_historico"] = OP.historico(conn, pedido_n)
        f["itens_pedido"] = itens_do_pdf((f["pedido"] or {}).get("arquivo"))
    else:
        for k in ("fila", "pdfs", "liberacoes", "liberacao_eventos", "separacao", "mensagens", "encerramentos",
                  "aguardando_agendamento", "observacoes", "observacoes_historico"):
            f[k] = []
        f["itens_pedido"] = None

    # NF: parcelas, itens, eventos (cancelamento, CC-e), recusas e trocas
    f["parcelas"], f["itens_nf"], f["eventos_nf"], f["recusas"], f["trocas"] = [], [], [], [], []
    for nf in nfs_n:
        nota = conn.execute("SELECT id, chave_nfe FROM notas WHERE CAST(numero AS INTEGER) = ? AND substr(chave_nfe, 7, 14) = ?",
                            (nf, consulta.CNPJ_MATRIZ)).fetchone()
        if not nota:
            continue
        f["parcelas"] += [dict(nf=nf, **d) for d in _linhas(conn, "SELECT posicao, n_dup, vencimento, valor FROM duplicatas "
                                                                    "WHERE nota_id = ? ORDER BY posicao", (nota[0],))]
        f["itens_nf"] += [dict(nf=nf, **d) for d in _linhas(
            conn, "SELECT codigo, produto, qtd, unidade, valor_liquido, cfop, tipo_operacao FROM itens WHERE nota_id = ? "
                  "ORDER BY id", (nota[0],))]
        f["eventos_nf"] += [dict(nf=nf, **d) for d in _linhas(
            conn, "SELECT tp_evento, descricao, n_seq_evento, data_evento, justificativa, correcao FROM eventos_nfe "
                  "WHERE chave_nfe = ? ORDER BY data_evento", (nota[1],))]
    if nfs_n and _tem(conn, "devolucoes_sem_xml"):
        marcas = ",".join("?" * len(nfs_n))
        cols = {r[1] for r in conn.execute("PRAGMA table_info(devolucoes_sem_xml)")}
        campos = [c for c in ("nf_venda", "nf_substituta", "nf_devolucao") if c in cols]   # banco sem a migração das recusas
        f["recusas"] = _linhas(conn, "SELECT * FROM devolucoes_sem_xml WHERE desfeita_em IS NULL AND ("
                               + " OR ".join(f"{c} IN ({marcas})" for c in campos) + ")", nfs_n * len(campos))
    if nfs_n and _tem(conn, "notas_troca"):
        marcas = ",".join("?" * len(nfs_n))
        f["trocas"] = _linhas(conn, f"SELECT * FROM notas_troca WHERE desfeito_em IS NULL AND (nf IN ({marcas}) "
                                    f"OR nf_original IN ({marcas}))", nfs_n * 2)

    # Frete Analytics (só leitura)
    f["cotacao"], f["propostas"], f["romaneios"], f["ocorrencias"], f["agendamentos"] = None, [], [], [], []
    if pedido_n:
        f["cotacao"] = consulta.cotacao_do_pedido(pedido_n)
        f["propostas"] = consulta.propostas_do_pedido(pedido_n)
    if conn_frete is not None:
        cf = conn_frete
        if nfs_n and _tem(cf, "romaneio_notas"):
            marcas = ",".join("?" * len(nfs_n))
            f["romaneios"] = _linhas(cf, f"""
                SELECT r.id AS romaneio, r.transportadora, r.dia, r.criado_em, r.cancelado_em, n.nf, n.volumes,
                       n.nao_entregue_em, n.motivo_nao_entregue,
                       (SELECT MAX(saiu_em) FROM romaneio_saidas s WHERE s.romaneio_id = r.id AND s.desfeita_em IS NULL) AS saiu_em,
                       (SELECT MAX(retornou_em) FROM romaneio_retornos t WHERE t.romaneio_id = r.id AND t.desfeita_em IS NULL) AS retornou_em
                FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id WHERE n.nf IN ({marcas}) ORDER BY r.id""", nfs_n)
        if _tem(cf, "ocorrencias"):
            cond, args = [], []
            if pedido_n:
                cond.append("pedido = ?"); args.append(pedido_n)
            if nfs_n:
                cond.append(f"nf IN ({','.join('?' * len(nfs_n))})"); args += nfs_n
            if cond:
                f["ocorrencias"] = _linhas(cf, "SELECT id, transportadora, tipo, data_ocorrencia, nf, pedido, descricao, situacao, "
                                               f"criada_em, encerrada_em FROM ocorrencias WHERE {' OR '.join(cond)} ORDER BY id", args)
        if nfs_n and _tem(cf, "agendamentos"):
            marcas = ",".join("?" * len(nfs_n))
            f["agendamentos"] = _linhas(cf, f"SELECT nf, situacao, data_agendada, hora, registrado_em, registrado_por "
                                            f"FROM agendamentos WHERE nf IN ({marcas}) ORDER BY id", nfs_n)
    f["situacao"] = situacao(f)
    f["linha_do_tempo"] = linha_do_tempo(f)
    return f


ROTULOS_SITUACAO = {sep.AGUARDANDO: "Aguardando separação", sep.EM_SEPARACAO: "Em separação",
                    sep.SEPARADO: "Separado (não liberado)", sep.NO_FATURAMENTO: "Liberado para faturar",
                    sep.FATURADO: "Faturado", sep.ENCERRADO: "Cancelado/encerrado"}


def situacao(f):
    """(rótulo, cor) da situação atual: a mesma regra do Faturar, mais recusa/troca/NF cancelada."""
    nfs = f["nfs"]
    if f["recusas"]:
        return "Recusado/devolvido pelo cliente", "red"
    if f["trocas"]:
        return "NF de troca/devolução", "orange"
    if nfs and all(n["status"] != "AUTORIZADA" for n in nfs):
        return f"NF {nfs[0]['status'].lower()}", "red"
    q = f.get("quadro")
    if q:
        sit = q.get("situacao")
        cor = {sep.FATURADO: "green", sep.ENCERRADO: "gray", sep.NO_FATURAMENTO: "blue"}.get(sit, "orange")
        return ROTULOS_SITUACAO.get(sit, sit), cor
    if nfs:
        return "Faturado", "green"
    return "Sem registro de andamento", "gray"


def linha_do_tempo(f):
    """[(quando, o que, detalhe)] do mais antigo para o mais novo. Só datas que existem nos registros."""
    ev = []

    def add(quando, oque, detalhe=""):
        if quando:
            ev.append((str(quando)[:19], oque, detalhe or ""))

    ped = f.get("pedido") or {}
    if ped.get("data"):
        add(ped["data"], "Pedido emitido no Protheus", f"data do PDF · {ped.get('cliente') or ''}")
    for p in f["pdfs"]:
        add(p["lido_em"], f"PDF do pedido lido (versão {p['versao']})", p["arquivo"])
    for r in f["fila"]:
        add(r["adicionado_em"], "Entrou na fila de pedidos", f"{r['tipo_envio'] or ''} · {r['origem'] or ''}")
        if r["ignorado"]:
            add(r["ignorado_em"], "Tirado da fila", "")
    for e in f["liberacao_eventos"]:
        add(e["quando"], {"liberado": "Liberado (Liberação de pedidos)", "ciente": "Logística ciente",
                          "urgente": "Marcado urgente", "cancelado": "Liberação cancelada"}.get(e["acao"], f"Liberação: {e['acao']}"),
            f"{e['por'] or ''} {e['detalhe'] or ''}".strip())
    for s in f["separacao"]:
        txt = sep.ETAPAS.get(s["etapa"], s["etapa"])
        add(s["quando"], txt + (" (desfeito)" if s["desfeito_em"] else ""), f"lançado por {s['por'] or '—'}")
    for m in f["mensagens"]:
        add(m["registrado_em"], "Caixas/volumes da separação" + (" (substituído)" if m["desfeito_em"] else ""),
            f"{m['caixas'] or ''} · {m['volumes'] or '—'} vol · {m['envio'] or ''} · conferiu {m['separador'] or '—'}")
    for o in f["observacoes_historico"]:
        add(o["quando"], f"Observação {OP.ROTULO_ACAO.get(o['acao'], o['acao']).lower()}",
            f"{o['texto_depois'] or o['texto_antes'] or ''} · {o['por'] or ''}")
    for a in f["aguardando_agendamento"]:
        add(a["marcado_em"], "Aguardando agendamento", a["marcado_por"])
        add(a["agendado_em"], "Data de agendamento gravada", f"{a['data_agendada'] or ''} {a['hora'] or ''}")
    for a in f["agendamentos"]:
        add(a["registrado_em"], f"Agendamento: {a['situacao']}", f"NF {a['nf']} · {a['data_agendada'] or ''} {a['hora'] or ''}")
    if f["cotacao"]:
        add(f["cotacao"].get("criada_em"), "Cotação de frete aberta", f["cotacao"].get("situacao", ""))
    for n in f["nfs"]:
        add(n["data"], f"NF {n['numero']} emitida", f"{n['status'].lower()} · R$ {n['valor'] or 0:,.2f}".replace(",", "X")
            .replace(".", ",").replace("X", "."))
    for e in f["eventos_nf"]:
        add(e["data_evento"], f"NF {e['nf']}: {e['descricao'] or e['tp_evento']}", e["justificativa"] or (e["correcao"] or "")[:120])
    if f["nf_protheus"] and f["nf_protheus"]["nf"]:
        add(f["nf_protheus"]["lido_em"], f"Protheus mostra a NF {f['nf_protheus']['nf']}", "lido pelo robô")
    for r in f["romaneios"]:
        add(r["criado_em"], f"Romaneio {r['romaneio']} ({r['transportadora']})", f"NF {r['nf']}")
        add(r["saiu_em"], f"Saída do romaneio {r['romaneio']}", "")
        add(r["retornou_em"], f"Retorno do romaneio {r['romaneio']}", "")
        add(r["nao_entregue_em"], f"NF {r['nf']} não entregue", r["motivo_nao_entregue"])
        add(r["cancelado_em"], f"Romaneio {r['romaneio']} cancelado", "")
    for o in f["ocorrencias"]:
        add(o["criada_em"], f"Ocorrência: {o['tipo']} ({o['transportadora']})", o["situacao"])
    for r in f["recusas"]:
        add(r["registrada_em"], "Recusa/devolução registrada",
            f"NF {r['nf_venda']} · entrada {r['nf_devolucao'] or '—'} · substituta {r.get('nf_substituta') or '—'}")
    for t in f["trocas"]:
        add(t["marcado_em"], "Nota de troca/devolução marcada", f"NF {t['nf']} troca da {t['nf_original'] or '—'}")
    for e in f["encerramentos"]:
        add(e["marcado_em"], "Pedido encerrado" + (" (reaberto)" if e["desfeito_em"] else ""),
            f"{e['motivo']} · {e['marcado_por'] or ''}")
        add(e["desfeito_em"], "Pedido reaberto", "")
    return sorted(ev, key=lambda x: x[0])


def conectar_frete():
    """cotacoes.db em só leitura (None se não existir)."""
    if not consulta.DB_FRETE.exists():
        return None
    return closing(sqlite3.connect(f"file:{consulta.DB_FRETE}?mode=ro", uri=True, timeout=10))
