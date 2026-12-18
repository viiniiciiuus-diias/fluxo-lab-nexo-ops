"""Pedidos antigos a baixar do Protheus (16/12, pedido do usuário).

O usuário exportou do grupo do WhatsApp todas as mensagens de liberação, desde fevereiro/26, para completar a
base de pedidos (vendedor, condição, itens...) e ligar cada pedido à sua NF. São ~1.600 pedidos: colocá-los na
`fila_pedidos` faria o Faturar, a Separação, os avisos e a conferência de NF do robô mostrarem centenas de
pedidos antigos como "aguardando". Por isso ficam numa tabela própria, que nenhuma tela do dia lê:

- `carregar`: entra só o que ainda não tem PDF na pasta, não está na fila e não está aqui (nunca baixa duas vezes);
- `pendentes`: o que o robô ainda pode baixar (sem PDF na pasta, menos de MAX_TENTATIVAS erros), mais novos primeiro;
- o robô baixa um lote por ciclo DEPOIS da fila do dia (`scripts/robo_pedidos.py`, LIMITE_HISTORICO).

Guarda só número, tipo e origem: o texto das mensagens (nomes, horários) não é gravado.
O vínculo pedido -> NF sai sozinho pelas regras que já existem (NF lida na lista do Protheus no download,
depois CNPJ + valor + data), quando a importação ler os PDFs.
"""

from .db import now_iso
from . import fila_pedidos as fila

TABELA = """CREATE TABLE IF NOT EXISTS pedidos_historico (
    numero INTEGER PRIMARY KEY,
    tipo TEXT,
    origem TEXT NOT NULL,
    adicionado_em TEXT NOT NULL,
    tentativas INTEGER NOT NULL DEFAULT 0,
    ultimo_erro TEXT,
    ultima_tentativa TEXT,
    baixado_em TEXT
)"""
MAX_TENTATIVAS = 3


def numero_protheus(numero):
    """O Protheus guarda o número com 6 dígitos: "1717" não é achado na pesquisa, "001717" é (piloto de 16/12)."""
    return f"{int(numero):06d}"


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (nome,)).fetchone() is not None


def preparar(conn):
    conn.execute(TABELA)


def carregar(conn, pedidos, nomes_pasta, origem):
    """Põe os pedidos (saída de `fila_pedidos.extrair_pedidos`) na lista do histórico.

    nomes_pasta: nomes dos arquivos da pasta PEDIDOS (obrigatório: sem a pasta não dá para saber o que já existe).
    Devolve {'novos', 'com_pdf', 'na_fila', 'ja_no_historico', 'influencer'} (listas de números)."""
    if nomes_pasta is None:
        raise ValueError("A pasta PEDIDOS não pôde ser lida: nada foi carregado.")
    preparar(conn)
    na_pasta = fila.numeros_na_pasta(nomes_pasta)
    if _tem(conn, "pedidos_pdf"):
        na_pasta |= {int(r[0]) for r in conn.execute("SELECT DISTINCT numero FROM pedidos_pdf WHERE numero IS NOT NULL")}
    na_fila = {int(r[0]) for r in conn.execute("SELECT numero FROM fila_pedidos")} if _tem(conn, "fila_pedidos") else set()
    ja = {int(r[0]) for r in conn.execute("SELECT numero FROM pedidos_historico")}
    r = {"novos": [], "com_pdf": [], "na_fila": [], "ja_no_historico": [], "influencer": []}
    agora = now_iso()
    for p in pedidos:
        n = int(p["numero"])
        if n in na_pasta:
            r["com_pdf"].append(n)
        elif n in na_fila:
            r["na_fila"].append(n)
        elif n in ja:
            r["ja_no_historico"].append(n)
        else:
            conn.execute("INSERT INTO pedidos_historico (numero, tipo, origem, adicionado_em) VALUES (?, ?, ?, ?)",
                         (n, p.get("tipo_envio"), origem, agora))
            ja.add(n)
            r["novos"].append(n)
        # só o tipo da própria linha ("Pedido influencer liberado:"): no arquivo exportado o cabeçalho "### Influencer" cai
        # no bloco do último pedido da seção anterior e marcaria `influencer` nele
        if p.get("tipo_envio") == "INFLUENCER":
            r["influencer"].append(n)
    conn.commit()
    if r["influencer"] and _tem(conn, "pedidos_influencer"):
        fila.marcar_influencer(conn, r["influencer"], origem=origem)   # já marcado: não muda nada
    return r


def pendentes(conn, nomes_pasta, limite=None, max_tentativas=MAX_TENTATIVAS):
    """Números ainda sem PDF na pasta, com menos de `max_tentativas` erros, mais novos primeiro.
    Pasta que não respondeu (None) = nada (o robô não baixa às cegas)."""
    if nomes_pasta is None or not _tem(conn, "pedidos_historico"):
        return []
    na_pasta = fila.numeros_na_pasta(nomes_pasta)
    na_fila = {int(r[0]) for r in conn.execute("SELECT numero FROM fila_pedidos")} if _tem(conn, "fila_pedidos") else set()
    nums = [int(r[0]) for r in conn.execute(
        "SELECT numero FROM pedidos_historico WHERE tentativas < ? ORDER BY numero DESC", (max_tentativas,))]
    nums = [n for n in nums if n not in na_pasta and n not in na_fila]   # entrou na fila do dia: o robô baixa por lá
    return nums[:limite] if limite else nums


def registrar_tentativa(conn, numero, erro=None):
    agora = now_iso()
    if erro:
        conn.execute("UPDATE pedidos_historico SET tentativas = tentativas + 1, ultimo_erro = ?, ultima_tentativa = ? "
                     "WHERE numero = ?", (str(erro)[:300], agora, int(numero)))
    else:
        conn.execute("UPDATE pedidos_historico SET ultimo_erro = NULL, ultima_tentativa = ?, baixado_em = ? "
                     "WHERE numero = ?", (agora, agora, int(numero)))
    conn.commit()


def resumo(conn, nomes_pasta):
    """{'total', 'baixados', 'pendentes', 'desistidos'} (desistido = MAX_TENTATIVAS erros, fica para o usuário olhar)."""
    if not _tem(conn, "pedidos_historico"):
        return {"total": 0, "baixados": 0, "pendentes": 0, "desistidos": 0}
    na_pasta = fila.numeros_na_pasta(nomes_pasta or [])
    linhas = conn.execute("SELECT numero, tentativas FROM pedidos_historico").fetchall()
    baixados = sum(1 for n, _ in linhas if n in na_pasta)
    desistidos = sum(1 for n, t in linhas if n not in na_pasta and t >= MAX_TENTATIVAS)
    return {"total": len(linhas), "baixados": baixados, "desistidos": desistidos,
            "pendentes": len(linhas) - baixados - desistidos}
