"""Consulta de pedido ou NF (24/11, pedido do usuário): "procuro por pedido ou nota para saber se foi
faturada ou não, qual vendedor, qual transportadora, data de faturamento, informações básicas".

Tudo em SÓ LEITURA:
- pedido: `pedidos_pdf` (última versão), `fila_pedidos` (liberação), `pedidos_influencer`, a separação
  (`separacao`) e, do PDF na pasta PEDIDOS, vendedor e transportadora do pedido (o banco não guarda);
- NF: `v_frete_nf` (transportadora com a CC-e aplicada, volumes, CIF/FOB) e `notas`;
- pedido -> NF: mesma regra do resto do sistema (mesmo CNPJ + valor do pedido = vNF + NF no dia do pedido
  ou depois, ligada em rodadas: `saude.vinculo_exato`), mais o que foi ligado à mão: "Marcar como
  faturado" (`pedidos_encerrados` com NF) e o pedido digitado na prévia do Frete Analytics
  (`vinculos_manuais` do cotacoes.db, só leitura, como o Resumo do dia já faz).
"""

import re
import sqlite3
from contextlib import closing

import pandas as pd

from . import nf_protheus, saude
from .paths import PROJECT_ROOT, pasta_pedidos
from .resumo_dia import DB_FRETE

CNPJ_MATRIZ = "11444777000161"
MOD_FRETE = {"0": "CIF (emitente paga)", "1": "FOB (cliente paga)", "2": "Terceiros", "9": "Sem frete"}


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _vinculos_manuais_frete():
    """{nf: pedido} digitados na prévia do Frete Analytics (vale o último)."""
    if not DB_FRETE.exists():
        return {}
    try:
        with closing(sqlite3.connect(f"file:{DB_FRETE}?mode=ro", uri=True, timeout=10)) as c:
            if not _tem(c, "vinculos_manuais"):
                return {}
            return {int(nf): int(p) for nf, p in c.execute("SELECT nf, pedido FROM vinculos_manuais ORDER BY id")}
    except sqlite3.Error:
        return {}


def vinculos(conn):
    """(nf_para_pedido, origem) de todas as NFs autorizadas da matriz.
    origem: {nf: "regra" | "marcado como faturado" | "digitado no Frete Analytics"}."""
    nfs = pd.read_sql_query(
        """SELECT CAST(numero AS INTEGER) AS numero, data, COALESCE(documento_destinatario, '') AS doc, valor_total
           FROM notas WHERE status = 'AUTORIZADA' AND substr(chave_nfe, 7, 14) = ?""", conn, params=(CNPJ_MATRIZ,))
    ped = pd.read_sql_query(
        """SELECT numero, data, COALESCE(cnpj_cliente, '') AS doc, valor_total FROM pedidos_pdf p
           WHERE erro IS NULL AND numero IS NOT NULL
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn) \
        if _tem(conn, "pedidos_pdf") else pd.DataFrame(columns=["numero", "data", "doc", "valor_total"])
    origem, mapa = {}, {}
    if not nfs.empty and not ped.empty:
        nfs["centavos"] = (nfs["valor_total"].fillna(0) * 100).round().astype("int64")
        ped["centavos"] = (ped["valor_total"].fillna(-1) * 100).round().astype("int64")
        cand = nfs.merge(ped, on=["doc", "centavos"], suffixes=("", "_ped"))
        cand = cand[cand["data_ped"] <= cand["data"]]
        for nf, p in saude.vinculo_exato(cand).items():
            mapa[nf], origem[nf] = p, "regra (CNPJ + valor + data)"
    # 24/11: a NF que o próprio Protheus mostra na lista de Pedidos de Venda (lida pelo robô) vale mais que a regra
    for p, (nf, _) in nf_protheus.validas(conn, CNPJ_MATRIZ).items():
        for outra in [n for n, q in mapa.items() if q == p and n != nf]:   # a regra tinha ligado o pedido a outra NF
            del mapa[outra], origem[outra]
        mapa[nf], origem[nf] = p, "lido do Protheus (lista de Pedidos de Venda)"
    for nf, p in _vinculos_manuais_frete().items():
        mapa[nf], origem[nf] = p, "digitado no Frete Analytics"
    if _tem(conn, "pedidos_encerrados"):
        for p, nf in conn.execute("SELECT numero, nf FROM pedidos_encerrados WHERE desfeito_em IS NULL "
                                  "AND nf IS NOT NULL ORDER BY id"):
            mapa[int(nf)], origem[int(nf)] = int(p), "marcado como faturado (Separação de pedidos)"
    return mapa, origem


def dados_do_pdf(arquivo, ler_texto=None):
    """Vendedor, transportadora, cidade/UF e condição do PDF do pedido (mesmos padrões do leitor do
    Frete Analytics, copiados de propósito). {} se o PDF não estiver na pasta."""
    if not arquivo:
        return {}
    caminho = pasta_pedidos() / arquivo
    try:
        if ler_texto is None:
            import sys
            if str(PROJECT_ROOT) not in sys.path:     # página aberta direto (sem passar pelo app.py)
                sys.path.insert(0, str(PROJECT_ROOT))
            from scripts.ler_pedidos import _texto_pdf as ler_texto
        texto = ler_texto(caminho)
    except Exception:
        return {}
    ie, ie_situacao = ler_ie(texto)
    cep, cep_ok = ler_cep(texto)
    vend = re.search(r"Vendedor\s*:\s*\((\d+)\)\s*(.+)", texto)
    transp = re.search(r"Transportadora[ \t]*:[ \t]*\([ \t]*(\d*)[ \t]*\)[ \t]*([^\n]*)", texto)
    cid = re.search(r"Cidade\s*:\s*(.+?)/([A-Z]{2})\s+CEP", texto)
    return {"vendedor": vend.group(2).strip() if vend else None,
            "transportadora_pedido": (transp.group(2).strip() or None) if transp else None,
            "cidade": cid.group(1).strip() if cid else None, "uf": cid.group(2) if cid else None,
            "ie": ie, "ie_situacao": ie_situacao, "cep": cep, "cep_ok": cep_ok}


# 01/12 (usuário: "ser avisado quando não tiver a informação de IE" na ficha do pedido). No PDF do Protheus a I.E. do
# cliente vem na linha do telefone: "TEL : (11 ) 5555-0000 I.E. : 123.456.789.110" / "I.E. : ISENTO" / "I.E. :" (vazio).
# A da própria empresa, no cabeçalho, vem como "IE:" (sem pontos) e não casa. Levantamento em 01/12 (120 PDFs): 81 com número,
# 36 ISENTO, 2 vazios, 1 sem a linha.
RE_IE = re.compile(r"I\.E\.\s*:[ \t]*([^\n]*)")
IE_NUMERO, IE_ISENTO, IE_VAZIO, IE_NAO_LIDO = "numero", "isento", "vazio", "nao_lido"


def ler_ie(texto):
    """(valor, situação): situação = numero | isento | vazio | nao_lido (linha da I.E. não achada no PDF)."""
    m = RE_IE.search(texto or "")
    if m is None:
        return None, IE_NAO_LIDO
    valor = " ".join(m.group(1).split())
    if not valor:
        return "", IE_VAZIO
    if "ISENT" in valor.upper():
        return "ISENTO", IE_ISENTO
    return valor, IE_NUMERO


# 02/12 (usuário): CEP do cliente na ficha, ao lado da I.E.: completo = 00000-000 (verde); fora disso, vermelho. No PDF do
# Protheus vem como "CEP : 01234-567" (o da empresa, no cabeçalho, vem sem o rótulo). Levantamento em 02/12: 150 de 150 completos.
RE_CEP = re.compile(r"\bCEP\s*:[ \t]*([^\n]*)")
RE_CEP_COMPLETO = re.compile(r"\d{5}-\d{3}")


def ler_cep(texto):
    """(valor, completo): completo = True para 00000-000, False para outro formato ou vazio, None se a linha não existe."""
    m = RE_CEP.search(texto or "")
    if m is None:
        return None, None
    valor = " ".join(m.group(1).split())
    return valor, bool(RE_CEP_COMPLETO.fullmatch(valor))


def so_digitos(valor):
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def _pedido(conn, numero, ler_texto=None):
    r = {"numero": int(numero)}
    if _tem(conn, "pedidos_pdf"):
        row = conn.execute(
            """SELECT data, nome_cliente, cnpj_cliente, valor_total, condicao_codigo, condicao_descricao, arquivo,
                      versao FROM pedidos_pdf WHERE numero = ? AND erro IS NULL ORDER BY versao DESC LIMIT 1""",
            (int(numero),)).fetchone()
        if row:
            r.update(dict(zip(["data", "cliente", "cnpj", "valor", "cond_codigo", "cond_descricao", "arquivo",
                               "versao"], row)))
            r.update(dados_do_pdf(row[6], ler_texto))
    if _tem(conn, "fila_pedidos"):
        f = conn.execute("SELECT adicionado_em, tipo_envio, ignorado FROM fila_pedidos WHERE numero = ? "
                         "ORDER BY id DESC LIMIT 1", (int(numero),)).fetchone()
        if f and (f[2] == 0 or "data" in r):     # colado por engano e ignorado na fila não é pedido
            r.update({"liberado_em": f[0], "tipo_envio": f[1], "ignorado_na_fila": bool(f[2])})
    if _tem(conn, "pedidos_influencer"):
        i = conn.execute("SELECT influencer FROM pedidos_influencer WHERE numero = ? AND desfeito_em IS NULL "
                         "ORDER BY id DESC LIMIT 1", (int(numero),)).fetchone()
        if i:
            r["influencer"] = i[0] or "sim"
    if _tem(conn, "pedidos_encerrados"):
        e = conn.execute("SELECT motivo, nf FROM pedidos_encerrados WHERE numero = ? AND desfeito_em IS NULL "
                         "ORDER BY id DESC LIMIT 1", (int(numero),)).fetchone()
        if e:
            r["encerrado"] = e[0]
    return r if len(r) > 1 else None


def _nf(conn, numero):
    row = conn.execute(
        """SELECT v.numero, v.data, v.status, v.destinatario, v.documento_destinatario, v.cidade_dest, v.uf_dest,
                  v.valor_total, v.venda, v.devolvida, v.transportadora, v.transportadora_xml, v.mod_frete,
                  v.volumes, v.peso_bruto, v.cce_sequencia, n.forma_pagamento, n.qtd_parcelas
           FROM v_frete_nf v JOIN notas n ON n.id = v.nota_id
           WHERE CAST(v.numero AS INTEGER) = ? AND substr(v.chave_nfe, 7, 14) = ?""",
        (int(numero), CNPJ_MATRIZ)).fetchone()
    if not row:
        return None
    cols = ["numero", "data", "status", "cliente", "cnpj", "cidade", "uf", "valor", "venda", "devolvida",
            "transportadora", "transportadora_xml", "mod_frete", "volumes", "peso", "cce_sequencia",
            "forma_pagamento", "parcelas"]
    r = dict(zip(cols, row))
    r["numero"] = int(r["numero"])
    r["frete"] = MOD_FRETE.get(str(r["mod_frete"]), r["mod_frete"])
    return r


def buscar(conn, numero, ler_texto=None):
    """{"pedido": {...} | None, "nfs": [{...}], "como_achou": "pedido" | "nf" | None,
        "vinculo": texto da origem do vínculo}. Um número pode ser pedido e NF ao mesmo tempo."""
    numero_digitado = numero
    numero = int(re.sub(r"\D", "", str(numero)) or 0)
    if not numero:
        return {"pedido": None, "nfs": [], "como_achou": None, "vinculo": ""}
    mapa, origem = vinculos(conn)
    texto = re.sub(r"\D", "", str(numero_digitado))
    # pedido e NF podem ter o mesmo número: com zeros na frente (formato da NF, 000281458) é NF
    pedido = None if texto.startswith("0") else _pedido(conn, numero, ler_texto)
    if pedido:
        nfs = [n for n in (_nf(conn, nf) for nf, p in mapa.items() if p == numero) if n]
        return {"pedido": pedido, "nfs": sorted(nfs, key=lambda n: n["numero"]), "como_achou": "pedido",
                "vinculo": "; ".join(sorted({origem[n["numero"]] for n in nfs})),
                "tambem_nf": _nf(conn, numero) is not None}
    nf = _nf(conn, numero)
    if nf:
        p = mapa.get(numero)
        return {"pedido": _pedido(conn, p, ler_texto) if p else None, "nfs": [nf], "como_achou": "nf",
                "vinculo": origem.get(numero, ""), "tambem_nf": False}
    return {"pedido": None, "nfs": [], "como_achou": None, "vinculo": ""}

_PROPRIO = ("CARRO PROPRIO", "CARRO PRÓPRIO", "NOSSO CARRO", "NEXO OPS")


def _juntas(c):
    """01/12: {pedido juntado: principal} do Frete Analytics (cotação de um pedido que vai junto com outro)."""
    if not _tem(c, "cotacoes_juntas"):
        return {}
    return {int(r[0]): int(r[1]) for r in c.execute(
        "SELECT pedido, principal FROM cotacoes_juntas WHERE desfeita_em IS NULL")}


def cotacao_do_pedido(numero):
    """Cotação registrada no Frete Analytics (cotacoes.db, só leitura): {situacao, criada_em, pedidas,
    responderam} ou None."""
    if not DB_FRETE.exists():
        return None
    try:
        with closing(sqlite3.connect(f"file:{DB_FRETE}?mode=ro", uri=True, timeout=10)) as c:
            if not _tem(c, "cotacoes"):
                return None
            exc = (" AND p.excluida_em IS NULL" if "excluida_em" in
                   {r[1] for r in c.execute("PRAGMA table_info(propostas)")} else "")   # excluir: 24/11
            principal = _juntas(c).get(int(numero))          # 01/12: junto à cotação de outro pedido
            numero = principal or numero
            row = c.execute(
                f"""SELECT c.criada_em, c.cancelada_em, COUNT(p.id), SUM(p.situacao = 'respondeu'),
                          SUM(p.situacao = 'aguardando')
                   FROM cotacoes c LEFT JOIN propostas p ON p.pedido = c.pedido{exc} WHERE c.pedido = ?
                   GROUP BY c.pedido""", (int(numero),)).fetchone()
    except sqlite3.Error:
        return None
    if not row:
        return None
    situacao = "cancelada" if row[1] else ("aguardando resposta" if (row[4] or 0) > 0 else "finalizada")
    r = {"criada_em": row[0], "situacao": situacao, "pedidas": int(row[2] or 0), "responderam": int(row[3] or 0)}
    if principal:
        r.update(principal=principal, situacao=f"junto à cotação do pedido {principal} ({situacao})")
    return r


def cotacoes_dos_pedidos(numeros):
    """30/11: `cotacao_do_pedido` de vários pedidos numa consulta só (listas do Faturar): {pedido: dict}. Pedido sem
    cotação fica de fora."""
    numeros = sorted({int(n) for n in numeros})
    if not numeros or not DB_FRETE.exists():
        return {}
    try:
        with closing(sqlite3.connect(f"file:{DB_FRETE}?mode=ro", uri=True, timeout=10)) as c:
            if not _tem(c, "cotacoes"):
                return {}
            exc = (" AND p.excluida_em IS NULL" if "excluida_em" in
                   {r[1] for r in c.execute("PRAGMA table_info(propostas)")} else "")
            juntas = {n: p for n, p in _juntas(c).items() if n in numeros}        # 01/12
            consulta_ = sorted(set(numeros) | set(juntas.values()))
            marcas = ",".join("?" * len(consulta_))
            _tem_escolha = ("escolhida" in {r[1] for r in c.execute("PRAGMA table_info(cotacoes)")}
                            and {"transportadora", "valor"} <= {r[1] for r in c.execute("PRAGMA table_info(propostas)")})
            escolha = ("c.escolhida, MAX(CASE WHEN p.transportadora = c.escolhida AND p.situacao = 'respondeu' "
                       "THEN p.valor END)" if _tem_escolha else "NULL, NULL")
            linhas = c.execute(
                f"""SELECT c.pedido, c.criada_em, c.cancelada_em, COUNT(p.id), SUM(p.situacao = 'respondeu'),
                          SUM(p.situacao = 'aguardando'), {escolha}
                   FROM cotacoes c LEFT JOIN propostas p ON p.pedido = c.pedido{exc} WHERE c.pedido IN ({marcas})
                   GROUP BY c.pedido""", consulta_).fetchall()
    except sqlite3.Error:
        return {}
    # 15/12 (usuário): transportadora marcada como escolhida em Cotações > "Cotadas e ainda sem NF" (antes da NF)
    todas = {int(r[0]): {"criada_em": r[1],
                         "situacao": "cancelada" if r[2] else ("aguardando resposta" if (r[5] or 0) > 0 else "finalizada"),
                         "pedidas": int(r[3] or 0), "responderam": int(r[4] or 0),
                         "escolhida": None if r[2] else r[6], "valor_escolhida": r[7]} for r in linhas}
    saida = {n: todas[n] for n in numeros if n in todas and n not in juntas}
    for n, p in juntas.items():          # 01/12: o juntado aponta para a cotação principal
        if p in todas:
            saida[n] = {**todas[p], "principal": p,
                        "situacao": f"junto à cotação do pedido {p} ({todas[p]['situacao']})"}
    return saida


def link_cotacao(numero, envio, cot):
    """30/11 (usuário): endereço da cotação para a coluna "Cotação" do Faturar, com o texto do link depois do "#"
    (a coluna mostra só esse texto). Com cotação: abre a cotação. Sem cotação e transporte TRANSPORTADORA: abre a
    Cotação nova já com o pedido (a mensagem sai pronta com as caixas da separação). Outro transporte: None."""
    n = int(numero)
    if cot and cot.get("principal"):       # 01/12: pedido junto à cotação de outro
        return f"/fretes/Cotacoes?aba=aberto&pedido={cot['principal']}#🔗 Junto ao {cot['principal']}"
    if cot and cot.get("escolhida"):       # 15/12: transportadora já escolhida na cotação (antes da NF)
        valor = cot.get("valor_escolhida")
        reais = (f" · R$ {valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
                 if valor is not None else "")
        return f"/fretes/Cotacoes?aba=aberto&pedido={n}#✅ {cot['escolhida']}{reais}"
    if cot:
        return f"/fretes/Cotacoes?aba=aberto&pedido={n}#Ver ({cot['responderam']} de {cot['pedidas']} responderam)"
    if str(envio or "").upper() == "TRANSPORTADORA":
        return f"/fretes/Cotacoes?aba=nova&pedido={n}#🚚 Cotar"
    return None


def vai_por_transportadora(r):
    """Pedido de transportadora (link para a cotação): tem cotação registrada, ou a NF/o pedido traz uma
    transportadora que não é o nosso carro."""
    nomes = [n.get("transportadora") for n in r["nfs"]] + [(r["pedido"] or {}).get("transportadora_pedido")]
    return any(x and not any(p in str(x).upper() for p in _PROPRIO) for x in nomes)


# Rastreio (24/11, usuário: "um link que direciona para eu fazer o rastreio no site"). Links passados pelo
# usuário em 10/11, copiados de propósito de frete_analytics/src/cotacao/config.py (RASTREIO): mudar nos dois.
# Só o link: nada é consultado automaticamente. Chave = como a transportadora aparece no XML.
RASTREIO = {
    "KRONOS": ("Kronos", "https://rastreio.exemplo.com/orion"),
    "MISTRAL": ("Mistral", "https://rastreio.exemplo.com/ventania"),
    "GAIVOTA": ("Gaivota", "https://rastreio.exemplo.com/serrana"),
    "J.C. LIMA": ("Gaivota", "https://rastreio.exemplo.com/serrana"),   # razão social da Gaivota
    "J. C. LIMA": ("Gaivota", "https://rastreio.exemplo.com/serrana"),
    "TEX": ("TEX", "https://rastreio.exemplo.com/trx"),                 # no XML: "TTEX TRANSPORTES..."
    # 25/11 (usuário). No XML: "RODOMAX TRANSPORTES E ENCOMENDAS", "ROTAX LOGISTICA", "JATOBA TRANSPORTE"
    "RODOMAX": ("Rodomax", "https://rastreio.exemplo.com/rodomax"),
    "ROTAX": ("Rotax", "https://rastreio.exemplo.com/araguaia"),
    "JATOBA": ("Jatoba", "https://rastreio.exemplo.com/jatoba"),
}


def rastreio(transportadora):
    """(nome curto, link) do site de rastreio da transportadora, ou None se não houver link cadastrado."""
    nome = str(transportadora or "").upper()
    for chave, (curto, url) in RASTREIO.items():
        if chave in nome:
            return curto, url
    return None



# ---------------------------------------------------------------- ficha do pedido (página Faturar, 24/11)
def propostas_do_pedido(numero):
    """Respostas da cotação do pedido (cotacoes.db, só leitura): [{transportadora, situacao, valor, prazo}],
    sem as transportadoras excluídas da cotação."""
    if not DB_FRETE.exists():
        return []
    try:
        with closing(sqlite3.connect(f"file:{DB_FRETE}?mode=ro", uri=True, timeout=10)) as c:
            if not _tem(c, "propostas"):
                return []
            exc = (" AND excluida_em IS NULL" if "excluida_em" in
                   {r[1] for r in c.execute("PRAGMA table_info(propostas)")} else "")
            cols = ["transportadora", "situacao", "valor", "prazo", "escolhida"]     # escolhida: 15/12
            return [dict(zip(cols, r)) for r in c.execute(
                f"SELECT {', '.join(cols)} FROM propostas WHERE pedido = ?{exc} ORDER BY valor IS NULL, valor",
                (int(numero),))]
    except sqlite3.Error:
        return []


def imagem_do_pedido(arquivo, paginas=2, zoom=1.4):
    """PNG (bytes) das primeiras páginas do PDF do pedido, para ver o pedido na tela. [] se não achar o PDF."""
    if not arquivo:
        return []
    try:
        import fitz   # PyMuPDF, já instalado para a Fitora

        with fitz.open(pasta_pedidos() / arquivo) as doc:
            return [doc[i].get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")
                    for i in range(min(paginas, doc.page_count))]
    except Exception:
        return []
