"""Cópia diária em Excel dos PEDIDOS e das NOTAS FISCAIS na rede, e limpeza das cópias antigas (14/12).

Pedido do usuário (14/12): "como os pedidos serão liberados no portal, deve ter uma planilha deles também, com todas as
informações e uma outra das notas, pois qualquer coisa temos que ter essas informações disponíveis". Junto com a cópia
da separação e dos romaneios (`exportar_logistica.copia_diaria`, 25/11), a importação grava uma vez por dia, a partir das
16h, na pasta FATURAMENTO / SISTEMA (EXCEL):

- `PEDIDOS AAAA-MM-DD.xlsx`: um pedido por linha (liberação, PDF do pedido, separação, NF, encerramento) + o histórico das
  liberações;
- `NOTAS FISCAIS AAAA-MM-DD.xlsx`: uma NF por linha (cliente, valores, operação, pagamento, transporte com a CC-e, pedido)
  + os itens e as parcelas.

Cada arquivo tem TODO o histórico (não só o dia). Por isso o mais novo já é o "compilado": `limpar_copias` mantém os
arquivos dos últimos DIAS_DIARIOS dias e o último de cada mês, e apaga os outros SÓ depois de conferir, aba por aba, que
tudo o que está no antigo (a 1ª coluna de cada aba, ex. Pedido ou NF) está também no arquivo que fica. Se faltar
qualquer coisa, o antigo fica e o motivo vai para o log. Pedido do usuário (14/12): "faça um compilado de tudo e apague
os anteriores, antes de apagar verifique se tem tudo". Só mexe nos arquivos com os nomes desta cópia automática.

Só leitura nos bancos; nada aqui volta para o sistema.
"""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import liberacoes
from . import exportar_logistica as exl
from .paths import LOG_DIR

NOME_PEDIDOS = "PEDIDOS {dia:%Y-%m-%d}.xlsx"
NOME_NOTAS = "NOTAS FISCAIS {dia:%Y-%m-%d}.xlsx"
# tipos de cópia que a limpeza conhece (prefixo do nome, antes da data)
PREFIXOS = ("PEDIDOS", "NOTAS FISCAIS", "SEPARACAO E ROMANEIOS")
DIAS_DIARIOS = 7          # os arquivos destes últimos dias ficam todos; antes disso, só o último de cada mês
LOG_LIMPEZA = LOG_DIR / "limpeza_excel_diario.log"

# Tabelas da NF-e (manual da SEFAZ): forma de pagamento (tPag) e modalidade do frete (modFrete)
FORMA_PAGAMENTO = {"01": "Dinheiro", "02": "Cheque", "03": "Cartão de crédito", "04": "Cartão de débito",
                   "05": "Crédito loja", "10": "Vale alimentação", "11": "Vale refeição", "12": "Vale presente",
                   "13": "Vale combustível", "15": "Boleto", "16": "Depósito", "17": "PIX", "18": "Transferência",
                   "19": "Fidelidade/cashback", "90": "Sem pagamento", "99": "Outros"}
MOD_FRETE = {"0": "CIF (remetente)", "1": "FOB (destinatário)", "2": "Terceiros", "3": "Próprio do remetente",
             "4": "Próprio do destinatário", "9": "Sem frete"}

FORMATOS = {"Liberado em": "datahora", "Ciente em": "datahora", "Liberação cancelada em": "datahora",
            "Data do pedido": "data", "Separado em": "data", "Data da NF": "data", "Encerrado em": "datahora",
            "Data": "data", "1º vencimento": "data", "Vencimento": "data", "Cancelado em": "datahora",
            "Valor do pedido": "moeda", "Valor da NF": "moeda", "Desconto": "moeda", "Frete": "moeda",
            "Valor de venda": "moeda", "Valor bonificado": "moeda", "Valor cobrado": "moeda", "Valor": "moeda",
            "Valor bruto": "moeda", "Valor líquido": "moeda"}


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _texto_codigos(valor, tabela):
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or str(valor).strip() == "":
        return ""
    return ", ".join(tabela.get(c.strip().zfill(2) if c.strip().isdigit() and len(c.strip()) < 2 else c.strip(),
                                c.strip()) for c in str(valor).split(",") if c.strip())


def _data(serie):
    return pd.to_datetime(serie.astype("string").str[:10], errors="coerce")


# ---------------------------------------------------------------- pedidos
def tabela_pedidos(conn):
    """Um pedido por linha: liberação (portal ou mensagem), PDF, separação, NF e encerramento."""
    from . import consulta

    lib = liberacoes.lista(conn, todos=True)
    lib_valendo = lib[lib["desfeito_em"].isna()] if not lib.empty else lib
    # a liberação que vale (ou, se todas canceladas, a mais nova)
    lib_um = pd.concat([lib_valendo, lib]).drop_duplicates("numero") if not lib.empty else lib

    fila = pd.read_sql_query(
        """SELECT numero, tipo_envio, adicionado_em, origem, ignorado, ignorado_em FROM fila_pedidos
           ORDER BY id""", conn).drop_duplicates("numero", keep="last") if _tem(conn, "fila_pedidos") else pd.DataFrame(
        columns=["numero", "tipo_envio", "adicionado_em", "origem", "ignorado", "ignorado_em"])

    pdf = pd.read_sql_query(
        """SELECT numero, data, nome_cliente, cnpj_cliente, codigo_cliente, vendedor, condicao_descricao, valor_total,
                  arquivo, versao, erro
           FROM pedidos_pdf p WHERE numero IS NOT NULL
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn) \
        if _tem(conn, "pedidos_pdf") else pd.DataFrame(columns=["numero"])

    sep = pd.DataFrame(columns=["numero"])
    if _tem(conn, "separacao_mensagens"):
        sep = pd.read_sql_query(
            """SELECT numero, separador, caixas, volumes, envio, dia FROM separacao_mensagens
               WHERE desfeito_em IS NULL ORDER BY id""", conn).drop_duplicates("numero", keep="last")

    enc = pd.DataFrame(columns=["numero", "motivo", "marcado_em", "nf"])
    if _tem(conn, "pedidos_encerrados"):
        enc = pd.read_sql_query("""SELECT numero, motivo, marcado_em, nf FROM pedidos_encerrados
                                   WHERE desfeito_em IS NULL ORDER BY id""", conn).drop_duplicates("numero", keep="last")

    mapa, origem = consulta.vinculos(conn)
    nf_do_pedido = {}
    for nf, p in mapa.items():                       # pedido com mais de uma NF: todas, da menor para a maior
        nf_do_pedido.setdefault(int(p), []).append(int(nf))
    notas = pd.read_sql_query("SELECT CAST(numero AS INTEGER) AS nf, data, status, valor_total FROM notas", conn)
    notas = notas.drop_duplicates("nf", keep="last").set_index("nf")

    numeros = set()
    for df in (lib, fila, pdf, sep, enc):
        if not df.empty:
            numeros |= {int(n) for n in df["numero"].dropna()}
    numeros |= set(nf_do_pedido)
    if not numeros:
        return pd.DataFrame(columns=["Pedido"])

    def por(df):
        return {int(r["numero"]): r for _, r in df.iterrows()} if not df.empty else {}

    L, F, P, S, E = por(lib_um), por(fila), por(pdf), por(sep), por(enc)
    linhas = []
    for n in sorted(numeros, reverse=True):
        l, f, p, s, e = L.get(n), F.get(n), P.get(n), S.get(n), E.get(n)
        nfs = sorted(nf_do_pedido.get(n, []))
        nota = notas.loc[nfs[-1]] if nfs and nfs[-1] in notas.index else None
        if l is not None:
            liberado_em, liberado_por = l["liberado_em"], l["liberado_por"]
            origem_lib = {liberacoes.PORTAL: "portal", liberacoes.MENSAGEM: "mensagem colada"}.get(l["origem"], l["origem"])
            tipo = liberacoes.ROTULO_TIPO.get(l["tipo"], l["tipo"])
        elif f is not None:
            liberado_em, liberado_por, origem_lib, tipo = f["adicionado_em"], "", "Fila de pedidos", f["tipo_envio"]
        else:
            liberado_em = liberado_por = origem_lib = tipo = None
        if e is not None:
            situacao = "Encerrado / cancelado" if not pd.notna(e["nf"]) else "Faturado (marcado à mão)"
        elif nfs:
            situacao = "Faturado"
        elif s is not None:
            situacao = "Separado, aguardando NF"
        elif l is not None and pd.notna(l["desfeito_em"]):
            situacao = "Liberação cancelada"
        elif l is not None or (f is not None and not f["ignorado"]):
            situacao = "Liberado, aguardando separação"
        elif f is not None and f["ignorado"]:
            situacao = "Tirado da fila"
        else:
            situacao = "Só o PDF (sem liberação registrada)"
        linhas.append({
            "Pedido": n, "Situação": situacao,
            "Tipo": tipo, "Urgente": ("SIM" if l is not None and bool(l["urgente"]) else ""),
            "Complemento do pedido": (int(l["complemento_de"]) if l is not None and "complemento_de" in l
                                      and pd.notna(l["complemento_de"]) else None),
            "Liberado em": liberado_em, "Liberado por": liberado_por, "Origem da liberação": origem_lib,
            "Observação da liberação": (l["observacao"] if l is not None else None),
            "Ciente em": (l["ciente_em"] if l is not None else None),
            "Ciente por": (l["ciente_por"] if l is not None else None),
            "Liberação cancelada em": (l["desfeito_em"] if l is not None else None),
            "Motivo do cancelamento": (l["motivo_desfeito"] if l is not None else None),
            "Data do pedido": (p["data"] if p is not None else None),
            "Cliente": (p["nome_cliente"] if p is not None else None),
            "CNPJ/CPF": (p["cnpj_cliente"] if p is not None else None),
            "Código do cliente": (p["codigo_cliente"] if p is not None else None),
            "Vendedor": (p["vendedor"] if p is not None else None),
            "Condição de pagamento": (p["condicao_descricao"] if p is not None else None),
            "Valor do pedido": (p["valor_total"] if p is not None else None),
            "PDF do pedido": (p["arquivo"] if p is not None else None),
            "Separou": (s["separador"] if s is not None else None),
            "Caixas": (s["caixas"] if s is not None else None),
            "Volumes": (s["volumes"] if s is not None else None),
            "Envio": (s["envio"] if s is not None else None),
            "Separado em": (s["dia"] if s is not None else None),
            "NF": ", ".join(str(x) for x in nfs) or None,
            "Como a NF foi ligada": (origem.get(nfs[-1]) if nfs else None),
            "Data da NF": (nota["data"] if nota is not None else None),
            "Situação da NF": (nota["status"] if nota is not None else None),
            "Valor da NF": (nota["valor_total"] if nota is not None else None),
            "Encerrado em": (e["marcado_em"] if e is not None else None),
            "Motivo do encerramento": (e["motivo"] if e is not None else None),
        })
    out = pd.DataFrame(linhas)
    for c in ("Liberado em", "Ciente em", "Liberação cancelada em", "Encerrado em"):
        out[c] = pd.to_datetime(out[c].astype("string").str[:19], errors="coerce")
    for c in ("Data do pedido", "Separado em", "Data da NF"):
        out[c] = _data(out[c])
    out["Complemento do pedido"] = out["Complemento do pedido"].astype("Int64")
    return out


def planilha_pedidos(conn):
    return exl.planilha({"Pedidos": tabela_pedidos(conn), "Liberações (histórico)": liberacoes.para_excel(conn)},
                        "Pedidos: liberação, PDF, separação, NF e encerramento (todo o histórico)", formatos=FORMATOS)


# ---------------------------------------------------------------- notas fiscais
def tabela_notas(conn):
    """Uma NF por linha, com a operação pelos itens, valores, pagamento, transporte (CC-e aplicada) e pedido."""
    from . import consulta

    n = pd.read_sql_query(
        """SELECT id, CAST(numero AS INTEGER) AS nf, chave_nfe, data, status, emitente, cnpj_emitente, destinatario,
                  documento_destinatario, cidade_dest, uf_dest, cep_dest, valor_total, desconto, frete, forma_pagamento,
                  qtd_parcelas, primeiro_vencimento
           FROM notas ORDER BY CAST(numero AS INTEGER) DESC, id DESC""", conn)
    if n.empty:
        return pd.DataFrame(columns=["NF"])
    it = pd.read_sql_query("""SELECT nota_id, tipo_operacao, cfop, valor_liquido FROM itens""", conn)
    oper = it.groupby("nota_id")["tipo_operacao"].agg(lambda s: ", ".join(sorted(set(s.dropna()))))
    cfops = it.groupby("nota_id")["cfop"].agg(lambda s: ", ".join(sorted({str(x) for x in s.dropna()})))
    venda = it[it["tipo_operacao"] == "VENDA"].groupby("nota_id")["valor_liquido"].sum()
    bonif = it[it["tipo_operacao"] == "BONIFICACAO"].groupby("nota_id")["valor_liquido"].sum()
    fr = pd.read_sql_query(
        """SELECT nota_id, transportadora, mod_frete, volumes, peso_bruto, cce_sequencia FROM v_frete_nf""", conn) \
        if _tem(conn, "v_frete_nf") else pd.DataFrame(columns=["nota_id"])
    fr = fr.drop_duplicates("nota_id").set_index("nota_id")
    mapa, origem = consulta.vinculos(conn)
    pdf = pd.read_sql_query(
        """SELECT numero, condicao_descricao, vendedor FROM pedidos_pdf p WHERE numero IS NOT NULL
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn) \
        if _tem(conn, "pedidos_pdf") else pd.DataFrame(columns=["numero", "condicao_descricao", "vendedor"])
    pdf = pdf.drop_duplicates("numero").set_index("numero")

    def f(nid, col):
        return fr.at[nid, col] if nid in fr.index and col in fr.columns else None

    pedido = n["nf"].map(mapa)
    out = pd.DataFrame({
        "NF": n["nf"],
        "Série": n["chave_nfe"].fillna("").str[22:25].replace("", None),
        "Chave de acesso": n["chave_nfe"],
        "Data": _data(n["data"]),
        "Situação": n["status"],
        "Emitente": n["emitente"], "CNPJ do emitente": n["cnpj_emitente"],
        "Cliente": n["destinatario"], "CNPJ/CPF": n["documento_destinatario"],
        "Cidade": n["cidade_dest"], "UF": n["uf_dest"], "CEP": n["cep_dest"],
        "Operação": n["id"].map(oper).fillna(""), "CFOPs": n["id"].map(cfops).fillna(""),
        "Valor da NF": n["valor_total"], "Desconto": n["desconto"], "Frete": n["frete"],
        "Valor de venda": n["id"].map(venda).fillna(0.0), "Valor bonificado": n["id"].map(bonif).fillna(0.0),
        "Forma de pagamento": n["forma_pagamento"].map(lambda v: _texto_codigos(v, FORMA_PAGAMENTO)),
        "Parcelas": n["qtd_parcelas"], "1º vencimento": _data(n["primeiro_vencimento"]),
        "Transportadora": n["id"].map(lambda i: f(i, "transportadora")),
        "Frete por conta": n["id"].map(lambda i: _texto_codigos(f(i, "mod_frete"), MOD_FRETE)),
        "Volumes": n["id"].map(lambda i: f(i, "volumes")), "Peso bruto (kg)": n["id"].map(lambda i: f(i, "peso_bruto")),
        "Carta de correção (seq.)": n["id"].map(lambda i: f(i, "cce_sequencia")),
        "Pedido": pedido.astype("Int64"),
        "Como o pedido foi ligado": n["nf"].map(origem),
        "Condição de pagamento (pedido)": pedido.map(lambda p: pdf.at[p, "condicao_descricao"]
                                                    if pd.notna(p) and p in pdf.index else None),
        "Vendedor (pedido)": pedido.map(lambda p: pdf.at[p, "vendedor"] if pd.notna(p) and p in pdf.index else None),
    })
    # o mesmo critério da página principal: venda cobrada = vNF menos os itens bonificados que vêm dentro dela
    out.insert(out.columns.get_loc("Forma de pagamento"), "Valor cobrado",
               (out["Valor da NF"].fillna(0) - out["Valor bonificado"]).where(
                   (out["Situação"] == "AUTORIZADA") & (out["Valor de venda"] > 0), 0.0).round(2))
    return out


def tabela_itens(conn):
    return pd.read_sql_query(
        """SELECT CAST(n.numero AS INTEGER) AS "NF", substr(n.data, 1, 10) AS "Data", i.produto AS "Produto",
                  i.codigo AS "Código", i.ean AS "EAN", i.ncm AS "NCM", i.cfop AS "CFOP", i.tipo_operacao AS "Operação",
                  i.qtd AS "Quantidade", i.unidade AS "Unidade", i.valor_bruto AS "Valor bruto",
                  i.desconto_item AS "Desconto", i.valor_liquido AS "Valor líquido"
           FROM itens i JOIN notas n ON n.id = i.nota_id
           ORDER BY CAST(n.numero AS INTEGER) DESC, i.id""", conn).assign(Data=lambda d: _data(d["Data"]))


def tabela_parcelas(conn):
    if not _tem(conn, "duplicatas"):
        return pd.DataFrame(columns=["NF", "Parcela", "Vencimento", "Valor"])
    return pd.read_sql_query(
        """SELECT CAST(n.numero AS INTEGER) AS "NF", d.n_dup AS "Parcela", d.vencimento AS "Vencimento",
                  d.valor AS "Valor"
           FROM duplicatas d JOIN notas n ON n.id = d.nota_id
           ORDER BY CAST(n.numero AS INTEGER) DESC, d.posicao""", conn).assign(
        Vencimento=lambda d: _data(d["Vencimento"]))


def planilha_notas(conn):
    return exl.planilha({"Notas": tabela_notas(conn), "Itens": tabela_itens(conn), "Parcelas": tabela_parcelas(conn)},
                        "Notas fiscais: cliente, valores, pagamento, transporte e pedido (todo o histórico)",
                        formatos=FORMATOS)


# ---------------------------------------------------------------- cópia diária
def copia_diaria(conn, agora=None, pasta=None):
    """Grava PEDIDOS e NOTAS FISCAIS do dia (a partir de exl.HORA_COPIA; um por dia; nunca sobrescreve).
    Devolve a lista dos caminhos gravados."""
    agora = agora or datetime.now()
    if agora.hour < exl.HORA_COPIA:
        return []
    pasta = Path(pasta or exl.pasta_copia())
    gravados = []
    for modelo, gerar in ((NOME_PEDIDOS, planilha_pedidos), (NOME_NOTAS, planilha_notas)):
        destino = pasta / modelo.format(dia=agora.date())
        if destino.exists():
            continue
        pasta.mkdir(parents=True, exist_ok=True)
        dados = gerar(conn)
        try:
            with open(destino, "xb") as f:      # "x": nunca sobrescreve
                f.write(dados)
        except FileExistsError:
            continue
        gravados.append(destino)
    return gravados


# ---------------------------------------------------------------- limpeza das cópias antigas
_NOME = re.compile(r"^(?P<prefixo>" + "|".join(re.escape(p) for p in PREFIXOS) + r") (?P<dia>\d{4}-\d{2}-\d{2})\.xlsx$")


def copias(pasta):
    """{prefixo: [(dia, caminho), ...] em ordem de data}; só os arquivos com o nome da cópia automática."""
    grupos = {}
    for arq in Path(pasta).iterdir():
        m = _NOME.match(arq.name)
        if not m or not arq.is_file():
            continue
        try:
            dia = date.fromisoformat(m["dia"])
        except ValueError:
            continue
        grupos.setdefault(m["prefixo"], []).append((dia, arq))
    return {k: sorted(v) for k, v in grupos.items()}


def manter(dias, hoje, dias_diarios=DIAS_DIARIOS):
    """Datas que ficam: as dos últimos `dias_diarios` dias, a mais nova de todas e a última de cada mês."""
    fica = {d for d in dias if d >= hoje - timedelta(days=dias_diarios)}
    if dias:
        fica.add(max(dias))
    ultimo_do_mes = {}
    for d in dias:
        chave = (d.year, d.month)
        if chave not in ultimo_do_mes or d > ultimo_do_mes[chave]:
            ultimo_do_mes[chave] = d
    return fica | set(ultimo_do_mes.values())


def chaves(arquivo):
    """{aba: (linhas, set da 1ª coluna)} de um .xlsx da cópia (sem a aba Sobre). Lê só os valores."""
    from openpyxl import load_workbook

    wb = load_workbook(arquivo, read_only=True, data_only=True)
    try:
        out = {}
        for ws in wb.worksheets:
            if ws.title == "Sobre":
                continue
            valores = [r[0] for r in ws.iter_rows(min_row=2, max_col=1, values_only=True)]
            valores = [v for v in valores if v is not None]
            if valores == ["Sem dados."] or (len(valores) == 0):
                out[ws.title] = (0, set())
                continue
            out[ws.title] = (len(valores), {str(v).strip() for v in valores})
        return out
    finally:
        wb.close()


def falta_no_novo(antigo, novo):
    """Lista do que está no arquivo antigo e NÃO está no novo (vazia = o novo tem tudo)."""
    a, n = chaves(antigo), chaves(novo)
    faltas = []
    for aba, (linhas, valores) in a.items():
        if aba not in n:
            if linhas:
                faltas.append(f"aba {aba} ({linhas} linha(s)) não existe no novo")
            continue
        sem = valores - n[aba][1]
        if sem:
            exemplos = ", ".join(sorted(sem)[:5])
            faltas.append(f"aba {aba}: {len(sem)} valor(es) da 1ª coluna sem correspondente no novo (ex.: {exemplos})")
    return faltas


def _log(msg, arquivo=None):
    arquivo = Path(arquivo or LOG_LIMPEZA)
    try:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        with open(arquivo, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def limpar_copias(pasta=None, hoje=None, simular=False, log=None):
    """Apaga as cópias antigas que o arquivo que fica já cobre. Devolve {"apagados": [...], "mantidos": [...]}.

    Para cada tipo (PEDIDOS, NOTAS FISCAIS, SEPARACAO E ROMANEIOS): ficam os últimos DIAS_DIARIOS dias e o último de cada
    mês. Um arquivo a apagar é comparado com o PRÓXIMO arquivo que fica (o último do mês dele ou um mais novo): tudo o
    que está na 1ª coluna de cada aba do antigo tem de estar no novo. Faltou algo, erro de leitura ou `simular` = fica."""
    pasta = Path(pasta or exl.pasta_copia())
    hoje = hoje or date.today()
    res = {"apagados": [], "mantidos": []}
    if not pasta.exists():
        return res
    for prefixo, lista in copias(pasta).items():
        fica = manter([d for d, _ in lista], hoje)
        for dia, arq in lista:
            if dia in fica:
                continue
            seguinte = next((a for d, a in lista if d > dia and d in fica), None)
            if seguinte is None:
                continue
            try:
                faltas = falta_no_novo(arq, seguinte)
            except Exception as exc:          # arquivo aberto, rede fora, xlsx com problema: não apaga
                _log(f"MANTIDO {arq.name}: não consegui conferir ({type(exc).__name__}: {exc})", log)
                res["mantidos"].append((arq, f"não conferido: {exc}"))
                continue
            if faltas:
                _log(f"MANTIDO {arq.name}: {seguinte.name} não tem tudo: " + "; ".join(faltas), log)
                res["mantidos"].append((arq, "; ".join(faltas)))
                continue
            if simular:
                _log(f"SIMULAÇÃO: apagaria {arq.name} (conferido: tudo está em {seguinte.name})", log)
                res["apagados"].append(arq)
                continue
            try:
                arq.unlink()
            except OSError as exc:
                _log(f"MANTIDO {arq.name}: não consegui apagar ({exc})", log)
                res["mantidos"].append((arq, f"não apagado: {exc}"))
                continue
            _log(f"APAGADO {arq.name} (conferido: tudo está em {seguinte.name})", log)
            res["apagados"].append(arq)
    return res
