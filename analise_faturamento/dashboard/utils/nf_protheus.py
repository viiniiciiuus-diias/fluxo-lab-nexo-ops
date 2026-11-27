"""NF do pedido lida da lista de Pedidos de Venda do Protheus (24/11, item 3 da lista de recomendações).

O XML da NF-e não traz o número do pedido: até aqui o vínculo pedido -> NF era deduzido (CNPJ + valor + data,
com revisão humana quando não bate). A lista de Pedidos de Venda do Protheus mostra a NF de cada pedido
(coluna "Nota Fiscal", vista em 06/11). O robô já pesquisa cada pedido para imprimir o PDF; agora ele também
LÊ essa coluna (só leitura, nenhum clique a mais) e, para os pedidos da fila ainda sem NF, refaz a pesquisa
de tempos em tempos só para ler a NF.

Gravado em `pedidos_nf_protheus` (banco v15): uma linha por mudança (nf vazia = ainda sem NF no Protheus);
leitura igual à anterior só atualiza `conferido_em`. Nada é apagado.

Uso no sistema: o vínculo lido do Protheus vale MAIS que a regra CNPJ + valor + data (é o próprio ERP dizendo)
e menos que o que uma pessoa marcou à mão. Só conta se a NF já estiver no banco (XML importado).
"""
import re
import unicodedata
from datetime import datetime, timedelta

import pandas as pd

DIAS_CONFERIR = 30          # pedidos colados na fila nos últimos 30 dias
MINUTOS_ENTRE_LEITURAS = 25  # o mesmo pedido não é pesquisado de novo antes disso
LIMITE_POR_CICLO = 15        # cada pesquisa leva ~5-10 s no Protheus


def _sem_acento(txt):
    return unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode().lower().strip()


def _coluna(cabecalho, padrao):
    for i, c in enumerate(cabecalho or []):
        if re.search(padrao, _sem_acento(c)):
            return i
    return None


def coluna_nf(cabecalho):
    """Índice da coluna da NF na lista ("Nota Fiscal", "Nota", "NF", "Num. Nota"...) ou None."""
    return _coluna(cabecalho, r"^(nota fiscal|nota|nf|n\.? ?f\.?|num\.? nota|no\.? nota|doc\.? saida)$|nota fiscal")


def ler_nf(cabecalho, linha):
    """(tem_coluna, nf, serie) da linha da lista do Protheus. nf = None quando a célula está vazia."""
    i = coluna_nf(cabecalho)
    if i is None:
        return False, None, ""
    valor = linha[i] if linha and len(linha) > i else ""
    digitos = re.sub(r"\D", "", str(valor or ""))
    nf = int(digitos) if digitos and int(digitos) > 0 else None
    j = _coluna(cabecalho, r"^serie")
    serie = (linha[j].strip() if j is not None and linha and len(linha) > j else "") if nf else ""
    return True, nf, serie


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def registrar(conn, pedido, nf, serie="", quando=None):
    """Grava a leitura. Igual à última do pedido: só atualiza conferido_em. Devolve True se mudou."""
    quando = quando or datetime.now().isoformat(timespec="seconds")
    ult = conn.execute("SELECT id, nf, serie FROM pedidos_nf_protheus WHERE pedido = ? ORDER BY id DESC LIMIT 1",
                       (int(pedido),)).fetchone()
    if ult and ult[1] == nf and (ult[2] or "") == (serie or ""):
        conn.execute("UPDATE pedidos_nf_protheus SET conferido_em = ? WHERE id = ?", (quando, ult[0]))
        conn.commit()
        return False
    conn.execute("INSERT INTO pedidos_nf_protheus (pedido, nf, serie, lido_em, conferido_em) VALUES (?, ?, ?, ?, ?)",
                 (int(pedido), nf, serie or "", quando, quando))
    conn.commit()
    return True


def leituras(conn):
    """Última leitura de cada pedido: pedido, nf (ou vazio), serie, lido_em, conferido_em."""
    colunas = ["pedido", "nf", "serie", "lido_em", "conferido_em"]
    if not _tem(conn, "pedidos_nf_protheus"):
        return pd.DataFrame(columns=colunas)
    return pd.read_sql_query(
        """SELECT pedido, nf, serie, lido_em, conferido_em FROM pedidos_nf_protheus p
           WHERE id = (SELECT MAX(id) FROM pedidos_nf_protheus q WHERE q.pedido = p.pedido)""", conn)[colunas]


def nf_dos_pedidos(conn):
    """{pedido: nf} da última leitura do Protheus que trouxe NF."""
    df = leituras(conn)
    df = df[df["nf"].notna()]
    return {int(p): int(n) for p, n in zip(df["pedido"], df["nf"])}


def a_conferir(conn, ja_com_nf=(), agora=None, limite=LIMITE_POR_CICLO):
    """Pedidos da fila (últimos DIAS_CONFERIR dias, não ignorados nem encerrados) que ainda não têm NF
    nem pelo Protheus nem por `ja_com_nf` (vínculo do sistema), e que não foram lidos nos últimos
    MINUTOS_ENTRE_LEITURAS. Os mais novos primeiro."""
    if not _tem(conn, "fila_pedidos"):
        return []
    agora = agora or datetime.now()
    desde = (agora - timedelta(days=DIAS_CONFERIR)).isoformat(timespec="seconds")
    fila = [int(r[0]) for r in conn.execute(
        "SELECT numero FROM fila_pedidos WHERE ignorado = 0 AND adicionado_em >= ? "
        "ORDER BY adicionado_em DESC, numero DESC", (desde,))]
    fora = set(int(p) for p in ja_com_nf) | set(nf_dos_pedidos(conn))
    if _tem(conn, "pedidos_encerrados"):
        fora |= {int(r[0]) for r in conn.execute("SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL")}
    lidos = leituras(conn)
    recente = (agora - timedelta(minutes=MINUTOS_ENTRE_LEITURAS)).isoformat(timespec="seconds")
    fora |= {int(p) for p, c in zip(lidos["pedido"], lidos["conferido_em"]) if c >= recente}
    return [p for p in fila if p not in fora][:limite]


def validas(conn, cnpj_matriz):
    """{pedido: (nf, data_nf)} das leituras com NF que existe no banco (autorizada, da matriz)."""
    mapa = nf_dos_pedidos(conn)
    if not mapa or not _tem(conn, "notas"):
        return {}
    nfs = {int(n): d for n, d in conn.execute(
        "SELECT CAST(numero AS INTEGER), substr(data, 1, 10) FROM notas WHERE status = 'AUTORIZADA' "
        "AND substr(chave_nfe, 7, 14) = ?", (cnpj_matriz,))}
    return {p: (nf, nfs[nf]) for p, nf in mapa.items() if nf in nfs}
