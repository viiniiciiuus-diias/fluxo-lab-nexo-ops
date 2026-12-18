"""Pedidos em aberto e separação/conferência pela logística (23/11, pedido do usuário).

1. **Pedido esquecido**: pedido liberado (colado na Fila de pedidos) que ainda não tem
   NF. A NF do pedido é achada pela regra de sempre: mesmo CNPJ (ou mesma raiz, outra
   filial do cliente) + valor do pedido = valor da NF + NF emitida no dia do pedido ou
   depois. Os dias contam a partir da liberação, em **dias úteis** (seg a sex): um
   pedido liberado na sexta não fica "2 dias parado" na segunda de manhã.
   Pedido que não vai ter NF (cancelado, faturado com valor diferente, juntado em
   outro) é **encerrado** à mão, com motivo: sai do aviso, nada é apagado.

2. **Separação**: a logística anota, para cada pedido, a hora de início e de fim da
   separação/conferência e quando entregou ao faturamento. Cada anotação é uma linha
   nova em `separacao_eventos` (vale a última de cada etapa); corrigir = desfazer
   (marca `desfeito_em`) e anotar de novo.
"""

import re
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import nf_protheus
from .db import now_iso

CNPJ_MATRIZ = "11444777000161"
DIAS_ALERTA = 5          # dias úteis sem NF para o aviso (usuário, 23/11: 3, depois 5; dá para mudar na página)

INICIO, FIM, ENTREGUE = "inicio", "fim", "entregue"
ETAPAS = {INICIO: "Início da separação", FIM: "Separado e conferido", ENTREGUE: "Liberado para faturamento"}
ORDEM = [INICIO, FIM, ENTREGUE]

AGUARDANDO = "aguardando separação"
EM_SEPARACAO = "em separação"
SEPARADO = "separado e conferido"
NO_FATURAMENTO = "aguardando faturamento"   # entregue ao faturamento, esperando a NF (usuário, 23/11)
FATURADO = "faturado"
ENCERRADO = "encerrado"


def _tem_tabela(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def dias_uteis(desde, hoje=None):
    """Dias úteis (seg a sex) entre a data `desde` e `hoje` (sem contar o próprio dia)."""
    hoje = hoje or date.today()
    if desde is None or pd.isna(desde):
        return None
    d = pd.Timestamp(desde).date()
    return int(np.busday_count(d, hoje)) if d <= hoje else 0


# ---------------------------------------------------------------- separação
def eventos(conn):
    """{pedido: {etapa: {quando, por, obs, id}}}: a última anotação válida de cada etapa."""
    if not _tem_tabela(conn, "separacao_eventos"):
        return {}
    r = {}
    for numero, etapa, quando, por, obs, id_ in conn.execute(
            "SELECT numero, etapa, quando, por, obs, id FROM separacao_eventos WHERE desfeito_em IS NULL ORDER BY id"):
        r.setdefault(int(numero), {})[etapa] = {"quando": quando, "por": por, "obs": obs, "id": id_}
    return r


def anotar(conn, numeros, etapa, quando, por="", obs=""):
    """Anota a etapa para os pedidos. Confere a ordem: fim depois do início, entrega depois do fim.

    Devolve a lista de pedidos anotados; levanta ValueError (com a explicação) se algum não puder.
    """
    if etapa not in ETAPAS:
        raise ValueError(f"Etapa inválida: {etapa}")
    quando = pd.Timestamp(quando).to_pydatetime().replace(microsecond=0)
    if quando > datetime.now().replace(microsecond=0) + pd.Timedelta(minutes=5):
        raise ValueError("A hora informada ainda não chegou.")
    ja = eventos(conn)
    erros = []
    for n in numeros:
        ev = ja.get(int(n), {})
        anterior = ORDEM[ORDEM.index(etapa) - 1] if etapa != INICIO else None
        if anterior and anterior in ev and quando < datetime.fromisoformat(ev[anterior]["quando"]):
            erros.append(f"{n}: {ETAPAS[etapa].lower()} antes de \"{ETAPAS[anterior].lower()}\" "
                         f"({ev[anterior]['quando'][11:16]})")
        if etapa == ENTREGUE and FIM not in ev:
            erros.append(f"{n}: marque \"separado e conferido\" antes de entregar ao faturamento")
        seguinte = ORDEM[ORDEM.index(etapa) + 1] if etapa != ENTREGUE else None
        if seguinte and seguinte in ev and quando > datetime.fromisoformat(ev[seguinte]["quando"]):
            erros.append(f"{n}: {ETAPAS[etapa].lower()} depois de \"{ETAPAS[seguinte].lower()}\"")
    if erros:
        raise ValueError("Não anotei nada: " + "; ".join(erros) + ".")
    for n in numeros:
        n = int(n)
        if etapa in ja.get(n, {}):          # anotar de novo a mesma etapa troca a anterior
            conn.execute("UPDATE separacao_eventos SET desfeito_em = ? WHERE numero = ? AND etapa = ? "
                         "AND desfeito_em IS NULL", (now_iso(), n, etapa))
        conn.execute("INSERT INTO separacao_eventos (numero, etapa, quando, registrado_em, por, obs) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (n, etapa, quando.isoformat(timespec="seconds"), now_iso(),
                                                    por or "", (obs or "").strip()[:200]))
    conn.commit()
    return [int(n) for n in numeros]


def registrar_separacao(conn, numeros, inicio, fim, entregue=False, por="", obs="", agora=None):
    """Separado e conferido de uma vez (23/11, usuário: "3 flags dá muito trabalho"): hora de início e de
    término na mesma tela e, se marcado, entregue ao faturamento com a hora da máquina (agora).

    Confere tudo antes de gravar (nada fica pela metade). Pedido já anotado: as etapas gravadas agora
    trocam as anteriores (que ficam no histórico como desfeitas). Devolve o horário da entrega (ou None).
    """
    agora = (agora or datetime.now()).replace(microsecond=0)
    inicio = pd.Timestamp(inicio).to_pydatetime().replace(microsecond=0)
    fim = pd.Timestamp(fim).to_pydatetime().replace(microsecond=0)
    numeros = [int(n) for n in numeros]
    if not numeros:
        raise ValueError("Escolha ao menos um pedido.")
    if fim < inicio:
        raise ValueError(f"O término ({fim:%H:%M}) está antes do início ({inicio:%H:%M}).")
    if fim > agora + pd.Timedelta(minutes=5):
        raise ValueError(f"O término ({fim:%d/%m %H:%M}) ainda não chegou.")
    feitos = [(INICIO, inicio), (FIM, min(fim, agora) if entregue else fim)]
    if entregue:
        feitos.append((ENTREGUE, agora))
    ja = eventos(conn)
    for n in numeros:
        for etapa, quando in feitos:
            if etapa in ja.get(n, {}):
                conn.execute("UPDATE separacao_eventos SET desfeito_em = ? WHERE numero = ? AND etapa = ? "
                             "AND desfeito_em IS NULL", (now_iso(), n, etapa))
            conn.execute("INSERT INTO separacao_eventos (numero, etapa, quando, registrado_em, por, obs) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (n, etapa, quando.isoformat(timespec="seconds"), now_iso(),
                                                        por or "", (obs or "").strip()[:200]))
    conn.commit()
    return agora if entregue else None


def entregar_agora(conn, numeros, por="", agora=None):
    """Liberado para faturamento (etapa "entregue") com a hora da máquina, para pedidos já separados e conferidos."""
    agora = (agora or datetime.now()).replace(microsecond=0)
    ja = eventos(conn)
    sem_fim = [int(n) for n in numeros if FIM not in ja.get(int(n), {})]
    if sem_fim:
        raise ValueError("Ainda sem \"separado e conferido\": " + ", ".join(map(str, sem_fim)) + ".")
    return anotar(conn, numeros, ENTREGUE, agora, por)


def cancelar_liberacao(conn, numero):
    """Um clique (usuário, 25/11): desfaz TODA a separação do pedido (início, término, liberação e as caixas/volumes
    anotados), que volta para "aguardando separação". Nada é apagado: as linhas ficam como desfeitas no histórico.
    Devolve quantas anotações foram desfeitas."""
    numero, quando = int(numero), now_iso()
    n = conn.execute("UPDATE separacao_eventos SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                     (quando, numero)).rowcount
    if _tem_tabela(conn, "separacao_mensagens"):
        n += conn.execute("UPDATE separacao_mensagens SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                          (quando, numero)).rowcount
    conn.commit()
    return n


def desfazer_ultima(conn, numero):
    """Desfaz a última etapa anotada do pedido (fica no histórico). Devolve a etapa desfeita ou None."""
    ev = eventos(conn).get(int(numero), {})
    for etapa in reversed(ORDEM):
        if etapa in ev:
            conn.execute("UPDATE separacao_eventos SET desfeito_em = ? WHERE id = ?", (now_iso(), ev[etapa]["id"]))
            conn.commit()
            return etapa
    return None


# ---------------------------------------------------------------- encerrar à mão
def encerrados(conn):
    """{pedido: {motivo, nf, marcado_em, marcado_por}} dos pedidos encerrados à mão (ativos)."""
    if not _tem_tabela(conn, "pedidos_encerrados"):
        return {}
    return {int(r[0]): {"motivo": r[1], "nf": r[2], "marcado_em": r[3], "marcado_por": r[4]}
            for r in conn.execute("SELECT numero, motivo, nf, marcado_em, marcado_por FROM pedidos_encerrados "
                                  "WHERE desfeito_em IS NULL")}


def encerrar(conn, numero, motivo, nf=None, por=""):
    motivo = " ".join(str(motivo or "").split())
    if not motivo:
        raise ValueError("Diga o motivo (ex.: faturado na NF 281400 com valor diferente, pedido cancelado).")
    reabrir(conn, numero, commit=False)
    conn.execute("INSERT INTO pedidos_encerrados (numero, motivo, nf, marcado_em, marcado_por) VALUES (?, ?, ?, ?, ?)",
                 (int(numero), motivo[:200], int(nf) if nf else None, now_iso(), por or ""))
    conn.commit()


def cancelar_pedido(conn, numero, motivo="", substitutos=(), por=""):
    """26/11 (usuário: o 401393 foi substituído pelos 403774 e 403779): encerra o pedido (sai do aviso e das listas;
    nada é apagado, "Reabrir" desfaz) e põe os pedidos que o substituem na Fila de pedidos (o robô baixa o PDF).
    `substitutos`: números (texto "403774, 403779" também serve). Devolve a lista dos substitutos."""
    from . import fila_pedidos as fila

    if isinstance(substitutos, str):
        substitutos = re.findall(r"\d{5,}", substitutos)
    novos = sorted({int(s) for s in substitutos if str(s).strip()} - {int(numero)})
    motivo = " ".join(str(motivo or "").split())
    if novos:
        motivo = (motivo + " · " if motivo else "") + "substituído pelo(s) pedido(s) " + ", ".join(map(str, novos))
    encerrar(conn, numero, motivo or "pedido cancelado", None, por)
    if novos:
        fila.adicionar(conn, [{"numero": n} for n in novos])
    return novos


def marcar_faturado(conn, numero, nf, por=""):
    """Liga o pedido à NF à mão (23/11, usuário: pedido 361933 faturado na NF 281319 com R$ 7,00 a menos não
    saía da lista). A NF tem que existir no banco, autorizada e da matriz. Fica em `pedidos_encerrados` com a NF
    (nada é apagado; "Reabrir" desfaz) e o pedido passa a "faturado"."""
    nf = int(nf or 0)
    if nf <= 0:
        raise ValueError("Informe o número da NF.")
    achada = conn.execute("SELECT status, substr(chave_nfe, 7, 14) FROM notas WHERE CAST(numero AS INTEGER) = ?",
                          (nf,)).fetchall()
    if not achada:
        raise ValueError(f"A NF {nf} ainda não está no banco (a importação roda a cada 5 minutos).")
    if not any(s == "AUTORIZADA" and c == CNPJ_MATRIZ for s, c in achada):
        raise ValueError(f"A NF {nf} não é uma nota autorizada da matriz.")
    encerrar(conn, numero, f"faturado na NF {nf} (marcado à mão)", nf, por)


def reabrir(conn, numero, commit=True):
    conn.execute("UPDATE pedidos_encerrados SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                 (now_iso(), int(numero)))
    if commit:
        conn.commit()


# ---------------------------------------------------------------- mensagem do grupo (24/11)
def registrar_mensagem(conn, m, por="", agora=None):
    """Grava a mensagem lida (`mensagem_separacao.ler_bloco`) e a separação do pedido.

    - pedido fora da Fila de pedidos entra nela (o robô baixa o PDF);
    - a mensagem anterior do mesmo pedido fica desfeita (vale a última);
    - com horário (12:30-12:40): início e fim; sem horário: só "separado e conferido", na hora de agora se a
      mensagem é de hoje, ou às 12:00 do dia da mensagem (o grupo não disse a hora).
    Devolve o texto do que foi feito.
    """
    from . import fila_pedidos
    from .mensagem_separacao import caixas_texto

    agora = (agora or datetime.now()).replace(microsecond=0)
    numero = int(m["pedido"])
    dia = m.get("dia") or agora.date()
    if dia > agora.date():
        raise ValueError(f"Pedido {numero}: a data da mensagem ({dia:%d/%m/%Y}) ainda não chegou.")
    tipo_fila = m.get("tipo") or m.get("envio")
    fila = fila_pedidos.adicionar(conn, [{"numero": numero, "ordem": m.get("ordem"), "tipo_envio": tipo_fila,
                                          "influencer": m.get("tipo") == "INFLUENCER"}])
    if m.get("inicio") and m.get("fim"):
        registrar_separacao(conn, [numero], datetime.combine(dia, m["inicio"]), datetime.combine(dia, m["fim"]),
                            por=por, obs=f"mensagem do grupo · {m.get('separador') or ''}".strip(" ·"), agora=agora)
        feito = f"separado das {m['inicio']:%H:%M} às {m['fim']:%H:%M}"
    else:
        quando = agora if dia == agora.date() else datetime.combine(dia, datetime.min.time()).replace(hour=12)
        anotar(conn, [numero], FIM, quando, por, f"mensagem do grupo · {m.get('separador') or ''}".strip(" ·"))
        feito = "separado e conferido (sem horário na mensagem)"
    conn.execute("UPDATE separacao_mensagens SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                 (now_iso(), numero))
    conn.execute(
        "INSERT INTO separacao_mensagens (numero, ordem, tipo, envio, caixas, volumes, separador, dia, inicio, fim, "
        "registrado_em, por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (numero, m.get("ordem"), m.get("tipo"), m.get("envio"), caixas_texto(m.get("caixas") or []), m.get("volumes"),
         m.get("separador"), dia.isoformat(), m["inicio"].strftime("%H:%M") if m.get("inicio") else None,
         m["fim"].strftime("%H:%M") if m.get("fim") else None, now_iso(), por or ""))
    conn.commit()
    return (f"Pedido {numero}: {feito}" + (" · entrou na Fila de pedidos" if fila["novos"] else "")
            + (" · estava encerrado e foi reaberto" if fila.get("reabertos") else "")
            + (f" · {m['separador']}" if m.get("separador") else ""))


def mensagens(conn):
    """{pedido: última mensagem válida (dict)}."""
    if not _tem_tabela(conn, "separacao_mensagens"):
        return {}
    cols = ["numero", "ordem", "tipo", "envio", "caixas", "volumes", "separador", "dia", "inicio", "fim",
            "registrado_em", "por"]
    return {int(r[0]): dict(zip(cols, r)) for r in conn.execute(
        f"SELECT {', '.join(cols)} FROM separacao_mensagens WHERE desfeito_em IS NULL ORDER BY id")}


# ---------------------------------------------------------------- clientes fora do aviso (23/11)
def clientes_sem_aviso(conn):
    """{raiz: {nome, motivo, marcado_em, marcado_por}}: clientes cujos pedidos não entram no aviso de pedido
    parado (os que agendam a entrega antes de faturar ficam pendentes muito tempo; usuário, 23/11)."""
    if not _tem_tabela(conn, "clientes_sem_aviso"):
        return {}
    return {r[0]: {"nome": r[1], "motivo": r[2], "marcado_em": r[3], "marcado_por": r[4]}
            for r in conn.execute("SELECT raiz, nome, motivo, marcado_em, marcado_por FROM clientes_sem_aviso "
                                  "WHERE desfeito_em IS NULL ORDER BY nome")}


def desconsiderar_cliente(conn, cnpj, nome="", motivo="", por=""):
    """Tira do aviso todos os pedidos do cliente (pela raiz do CNPJ: todas as lojas)."""
    raiz = "".join(c for c in str(cnpj or "") if c.isdigit())[:8]
    if len(raiz) != 8:
        raise ValueError("Informe o CNPJ do cliente (ao menos os 8 primeiros números).")
    if raiz in clientes_sem_aviso(conn):
        raise ValueError(f"O cliente {raiz} já está fora do aviso.")
    conn.execute("INSERT INTO clientes_sem_aviso (raiz, nome, motivo, marcado_em, marcado_por) VALUES (?, ?, ?, ?, ?)",
                 (raiz, " ".join(str(nome or "").split()).upper()[:100], " ".join(str(motivo or "").split())[:200],
                  now_iso(), por or ""))
    conn.commit()
    return raiz


def voltar_ao_aviso(conn, raiz):
    conn.execute("UPDATE clientes_sem_aviso SET desfeito_em = ? WHERE raiz = ? AND desfeito_em IS NULL",
                 (now_iso(), str(raiz)))
    conn.commit()


# ---------------------------------------------------------------- pedidos x NF
def _nfs_dos_pedidos(conn, pedidos):
    """{pedido: (nf, data_nf)} pela regra CNPJ (ou raiz) + valor + data. Mais de uma NF possível:
    fica a primeira emitida depois do pedido."""
    if pedidos.empty or not _tem_tabela(conn, "notas"):
        return {}
    nfs = pd.read_sql_query(
        """SELECT CAST(numero AS INTEGER) AS nf, substr(data, 1, 10) AS data_nf,
                  COALESCE(documento_destinatario, '') AS doc, valor_total FROM notas
           WHERE status = 'AUTORIZADA' AND substr(chave_nfe, 7, 14) = ?""", conn, params=(CNPJ_MATRIZ,))
    if nfs.empty:
        return {}
    nfs["centavos"] = (nfs["valor_total"].fillna(-1) * 100).round().astype("int64")
    nfs["raiz"] = nfs["doc"].astype(str).str[:8]
    # 24/11: NF lida do Protheus pelo robô vem primeiro (a regra só procura os outros pedidos)
    do_erp = {p: v for p, v in nf_protheus.validas(conn, CNPJ_MATRIZ).items()
              if p in set(pedidos["pedido"].astype(int))}
    nfs = nfs[~nfs["nf"].isin({nf for nf, _ in do_erp.values()})]
    ped = pedidos[~pedidos["pedido"].astype(int).isin(do_erp)].dropna(subset=["valor_pedido"]).copy()
    ped["centavos"] = (ped["valor_pedido"] * 100).round().astype("int64")
    ped["cnpj_cliente"] = ped["cnpj_cliente"].fillna("").astype(str)
    ped["raiz"] = ped["cnpj_cliente"].str[:8]
    r, usadas = {}, set()
    # 26/11: cada NF vale para UM pedido. Antes a rodada pela raiz do CNPJ reaproveitava a NF já ligada pelo CNPJ
    # completo: 401391 (loja 0416) e 401393 (loja 0254), mesmo cliente e mesmo valor, ficavam os dois "faturados" na
    # NF 281493, que é só da 0416. Ordem: CNPJ completo primeiro, depois a raiz; dentro da rodada, pedido mais antigo.
    for chave in ("cnpj", "raiz"):
        esq = ["cnpj_cliente", "centavos"] if chave == "cnpj" else ["raiz", "centavos"]
        dir_ = ["doc", "centavos"] if chave == "cnpj" else ["raiz", "centavos"]
        resto = ped[~ped["pedido"].isin(r)]
        if chave == "raiz":
            resto = resto[resto["raiz"].str.len() == 8]
        m = resto.merge(nfs, left_on=esq, right_on=dir_, suffixes=("", "_nf"))
        m = m[m["data_nf"] >= m["data_pedido"].fillna("")]
        for _, linha in m.sort_values(["data_pedido", "pedido", "data_nf", "nf"]).iterrows():
            p, nf = int(linha["pedido"]), int(linha["nf"])
            if p in r or nf in usadas:
                continue
            r[p] = (nf, linha["data_nf"])
            usadas.add(nf)
    r.update(do_erp)
    return r


def quadro(conn, hoje=None, nfs_provaveis=None):
    """Um pedido por linha: liberação, cliente, NF, etapas da separação, dias úteis em aberto e situação.

    nfs_provaveis: {pedido: [NFs]} de NFs que não bateram exatas mas têm esse pedido como candidato
    (Saúde dos dados, aba Pedido x NF): aparecem como "NF provável" para o faturamento conferir.
    """
    hoje = hoje or date.today()
    colunas = ["pedido", "cliente", "tipo_envio", "liberado_em", "data_pedido", "valor_pedido", "nf", "data_nf",
               "inicio", "fim", "entregue", "minutos_separacao", "por", "dias_uteis", "situacao", "nf_provavel",
               "motivo_encerrado", "raiz", "sem_aviso", "cnpj"]
    if not _tem_tabela(conn, "fila_pedidos"):
        return pd.DataFrame(columns=colunas)
    fila = pd.read_sql_query("SELECT numero AS pedido, tipo_envio, adicionado_em AS liberado_em FROM fila_pedidos "
                             "WHERE ignorado = 0", conn)
    if _tem_tabela(conn, "pedidos_pdf"):
        pdf = pd.read_sql_query(
            """SELECT numero AS pedido, nome_cliente AS cliente, data AS data_pedido, valor_total AS valor_pedido,
                      cnpj_cliente FROM pedidos_pdf p
               WHERE erro IS NULL AND numero IS NOT NULL
                 AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn)
        pdf = pdf.drop_duplicates("pedido", keep="last")
    else:
        pdf = pd.DataFrame(columns=["pedido", "cliente", "data_pedido", "valor_pedido", "cnpj_cliente"])
    df = fila.merge(pdf, on="pedido", how="left")
    ligadas = _nfs_dos_pedidos(conn, df)
    ev = eventos(conn)
    enc = encerrados(conn)
    datas_nf = {}
    if _tem_tabela(conn, "notas"):
        datas_nf = {int(n): d for n, d in conn.execute(
            "SELECT CAST(numero AS INTEGER), substr(data, 1, 10) FROM notas WHERE status = 'AUTORIZADA'")}
    provaveis = nfs_provaveis or {}
    fora = set(clientes_sem_aviso(conn))
    linhas = []
    for r in df.itertuples(index=False):
        p = int(r.pedido)
        e = ev.get(p, {})
        nf, data_nf = ligadas.get(p, (None, None))
        if not nf and p in enc and enc[p]["nf"] and int(enc[p]["nf"]) in datas_nf:   # ligado à mão (marcar_faturado)
            nf, data_nf = int(enc[p]["nf"]), datas_nf.get(int(enc[p]["nf"]))
        q = {k: (e[k]["quando"] if k in e else None) for k in ORDEM}
        minutos = None
        if q[INICIO] and q[FIM]:
            minutos = int((datetime.fromisoformat(q[FIM]) - datetime.fromisoformat(q[INICIO])).total_seconds() // 60)
        if nf:
            sit = FATURADO
        elif p in enc:
            sit = ENCERRADO
        elif q[ENTREGUE]:
            sit = NO_FATURAMENTO
        elif q[FIM]:
            sit = SEPARADO
        elif q[INICIO]:
            sit = EM_SEPARACAO
        else:
            sit = AGUARDANDO
        por = next((e[k]["por"] for k in reversed(ORDEM) if k in e and e[k]["por"]), "")
        linhas.append({
            "pedido": p, "cliente": r.cliente if isinstance(r.cliente, str) else None,
            "tipo_envio": r.tipo_envio if isinstance(r.tipo_envio, str) else None,
            "liberado_em": r.liberado_em, "data_pedido": r.data_pedido if isinstance(r.data_pedido, str) else None,
            "valor_pedido": r.valor_pedido, "nf": nf, "data_nf": data_nf,
            "inicio": q[INICIO], "fim": q[FIM], "entregue": q[ENTREGUE], "minutos_separacao": minutos, "por": por,
            "dias_uteis": None if sit in (FATURADO, ENCERRADO) else dias_uteis(r.liberado_em, hoje),
            "situacao": sit,
            "nf_provavel": ", ".join(map(str, provaveis.get(p, []))) if sit not in (FATURADO, ENCERRADO) else "",
            "motivo_encerrado": enc[p]["motivo"] if p in enc else "",
            "raiz": str(r.cnpj_cliente)[:8] if isinstance(r.cnpj_cliente, str) else "",
            "sem_aviso": isinstance(r.cnpj_cliente, str) and str(r.cnpj_cliente)[:8] in fora,
            "cnpj": r.cnpj_cliente if isinstance(r.cnpj_cliente, str) else "",   # 26/11: coluna CNPJ do Faturar
        })
    out = pd.DataFrame(linhas, columns=colunas)
    for c in ("nf", "dias_uteis", "minutos_separacao"):
        out[c] = out[c].astype("Int64")
    for c in ("liberado_em", "inicio", "fim", "entregue"):
        out[c] = pd.to_datetime(out[c], errors="coerce")
    return out.sort_values("liberado_em", ascending=False).reset_index(drop=True)


def em_aberto(q):
    """Pedidos ainda sem NF e não encerrados (mais antigos primeiro)."""
    return q[~q["situacao"].isin([FATURADO, ENCERRADO])].sort_values("liberado_em").reset_index(drop=True)


def parados(q, dias=DIAS_ALERTA, todos=False):
    """Pedidos em aberto há `dias` dias úteis ou mais (o aviso), sem os clientes fora do aviso
    (todos=True: com eles também, opção "Exibir todos" da página)."""
    a = em_aberto(q)
    if not todos:
        a = a[~a["sem_aviso"].fillna(False).astype(bool)]
    return a[a["dias_uteis"].fillna(0) >= dias].reset_index(drop=True)


def por_dia(q, dias=14, hoje=None):
    """Quantos pedidos por dia: liberados, início de separação, separados/conferidos, entregues ao
    faturamento, faturados (NF dos pedidos da fila) e o tempo médio de separação (min)."""
    hoje = hoje or date.today()
    dias_idx = pd.date_range(end=pd.Timestamp(hoje), periods=dias, freq="D").date
    out = pd.DataFrame(index=pd.Index(dias_idx, name="dia"))

    def conta(serie):
        s = pd.to_datetime(serie, errors="coerce").dropna().dt.date
        return s.value_counts().reindex(dias_idx, fill_value=0)

    out["liberados"] = conta(q["liberado_em"])
    out["inicio_separacao"] = conta(q["inicio"])
    out["separados_conferidos"] = conta(q["fim"])
    out["entregues_faturamento"] = conta(q["entregue"])
    out["faturados"] = conta(q["data_nf"])
    sep = q.dropna(subset=["fim"]).copy()
    sep["dia"] = sep["fim"].dt.date
    media = sep.groupby("dia")["minutos_separacao"].mean()
    out["minutos_medios_separacao"] = media.reindex(dias_idx).round(0).astype("Int64")
    return out.reset_index().sort_values("dia", ascending=False).reset_index(drop=True)

def condicoes_dos_pedidos(conn, sem_boleto_codigos=None):
    """{pedido: (condição "035 - LINK PGTO 3X", gera_boleto True/False/None)} pela última versão do PDF (24/11,
    página Faturar). Regra da Saúde dos dados: código em config/condicoes_sem_boleto.txt ou texto LINK PGTO,
    COLIBRI, A VISTA = não gera boleto. None = condição não lida."""
    from .saude import TEXTOS_SEM_BOLETO, _sem_acento

    if not _tem_tabela(conn, "pedidos_pdf"):
        return {}
    codigos = sem_boleto_codigos or set()
    r = {}
    for numero, cod, desc in conn.execute(
            """SELECT numero, condicao_codigo, condicao_descricao FROM pedidos_pdf p
               WHERE erro IS NULL AND numero IS NOT NULL
                 AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)"""):
        if not cod and not desc:
            r[int(numero)] = ("", None)
            continue
        sem = (cod or "").zfill(3) in codigos or any(t in _sem_acento(desc or "").upper() for t in TEXTOS_SEM_BOLETO)
        r[int(numero)] = (" - ".join(x for x in [cod, desc] if x), not sem)
    return r


def condicoes_das_nfs(conn, sem_boleto_codigos=None):
    """03/12 (usuário: condição de pagamento nos relatórios de vendas): {nf: condição} pela NF -> pedido
    (`consulta.vinculos`: à mão > lido do Protheus > CNPJ + valor + data) e a condição do PDF do pedido.
    NF sem pedido ligado fica de fora; pedido sem condição lida = ""."""
    from . import consulta
    nf_pedido = consulta.vinculos(conn)[0]
    cond = condicoes_dos_pedidos(conn, sem_boleto_codigos)
    return {int(nf): cond.get(int(p), ("", None))[0] for nf, p in nf_pedido.items()}


# ---------------------------------------------------------------- caixas e volumes pela separação (25/11)
# Pedido do usuário (25/11): parar de usar o WhatsApp; a logística anota as caixas na própria separação e o faturamento
# vê em Faturar > Separados / Prontos para faturar. Tipos = aba de medidas da planilha FRETES ESTADOS X TRANSP
# (lida em 25/11; os projetos não leem a planilha um do outro: se entrar caixa nova lá, acrescentar aqui).
# 26/11 (usuário): só as caixas em uso (eram 15, da aba de medidas da planilha FRETES ESTADOS X TRANSP). Escrita como
# "CX 1" (e não "Cx 01") porque é assim que a mensagem do grupo é lida e que o histórico já está gravado.
CAIXAS = ["CX 1", "CX 2", "CX 3", "CX 4", "CX 10", "CX COQ", "CX 1 ANTIGA"]

# 14/12 (usuário: "preciso do peso na ficha para facilitar no faturamento"). Regra já usada na cotação
# (frete_analytics config.KG_POR_CAIXA) e conferida nas NFs reais: de 329 notas com peso desde 01/11, 293 têm peso
# bruto = volumes x 9 kg (as outras são exceções: amostra, pallet, mercadoria fora de caixa). Peso líquido não: varia
# pelo produto (é o Protheus que calcula).
KG_POR_VOLUME = 9


def peso_bruto(volumes):
    """Peso bruto sugerido para a NF: volumes x KG_POR_VOLUME (None sem volumes)."""
    try:
        v = int(volumes)
    except (TypeError, ValueError):
        return None
    return v * KG_POR_VOLUME if v > 0 else None


def texto_peso(volumes):
    """'153 kg (17 volumes x 9 kg)' ou '—'."""
    kg = peso_bruto(volumes)
    return f"{kg} kg ({int(volumes)} volume{'s' if int(volumes) > 1 else ''} x {KG_POR_VOLUME} kg)" if kg else "—"

# 26/11 (usuário): transporte escolhido na Separação; vai para separacao_mensagens.envio (coluna "Transporte" do Faturar)
# 26/11: + Retirada (cliente busca); + Correios (usuário, item 12)
TRANSPORTES = ["NOSSO CARRO", "TRANSPORTADORA", "CORREIOS", "RETIRADA", "A DEFINIR"]


def normalizar_caixas(linhas, volumes=None):
    """[(quantidade, tipo)] somando tipos repetidos, na ordem de CAIXAS, e o total de volumes.

    `linhas`: pares (tipo, quantidade) do quadro da tela (linhas vazias ou com 0 são ignoradas). Volumes vazio = soma das
    caixas (pode ser maior: fardo, pacote). Levanta ValueError com a explicação."""
    soma = {}
    for tipo, qtd in linhas:
        vazio_tipo = tipo is None or pd.isna(tipo) or str(tipo).strip() == ""      # pd.isna: None, nan e pd.NA
        vazio_qtd = qtd is None or pd.isna(qtd)
        if vazio_tipo and vazio_qtd or (not vazio_qtd and qtd == 0):     # 0 = não usou essa caixa (quadro da tela)
            continue
        if vazio_tipo or vazio_qtd:
            raise ValueError("Cada linha de caixas precisa do tipo e da quantidade.")
        tipo = str(tipo).strip().upper()
        if tipo not in CAIXAS:
            raise ValueError(f"Caixa desconhecida: {tipo}.")
        if int(qtd) != qtd or int(qtd) < 1:
            raise ValueError(f"Quantidade inválida para {tipo}: {qtd}.")
        soma[tipo] = soma.get(tipo, 0) + int(qtd)
    caixas = [(soma[t], t) for t in CAIXAS if t in soma]
    total = sum(q for q, _ in caixas)
    if volumes is not None and not pd.isna(volumes):
        if int(volumes) < 1:
            raise ValueError("Volumes precisa ser 1 ou mais.")
        if int(volumes) < total:
            raise ValueError(f"Volumes ({int(volumes)}) menor que a soma das caixas ({total}).")
        total = int(volumes)
    return caixas, (total or None)


def nome_separador(nome):
    """Nome de quem separou, escrito sempre do mesmo jeito ("  juliana  souza" -> "Juliana Souza")."""
    return " ".join(str(nome or "").split()).title() or None


def separadores(conn, todos=False):
    """Nomes de quem já separou algum pedido (25/11: lista do campo "Quem separou"; nome novo digitado na tela entra
    aqui depois de gravado). Vem das anotações de caixas e das mensagens coladas no Faturar que estão valendo: um nome
    digitado errado sai da lista quando o lançamento é cancelado ou refeito com o nome certo."""
    if not _tem_tabela(conn, "separacao_mensagens"):
        return []
    nomes = {nome_separador(r[0]) for r in conn.execute(
        "SELECT DISTINCT separador FROM separacao_mensagens WHERE desfeito_em IS NULL AND separador IS NOT NULL "
        "AND TRIM(separador) <> ''")}
    escondidos = set() if todos else set(separadores_ocultos(conn))
    return sorted(n for n in nomes if n and n not in escondidos)


# 08/12 (usuário): tirar da lista dois nomes curtos (as mesmas pessoas já aparecem com o nome completo). O nome
# vem do histórico das separações, que não se apaga: o nome só sai da LISTA do campo "Quem conferiu". Os lançamentos antigos
# continuam com o nome que tinham. Tabela criada na 1ª vez com backup do banco antes; "Voltar para a lista" desfaz.
TABELA_OCULTOS = "separadores_ocultos"


def separadores_ocultos(conn):
    """Nomes tirados da lista (não desfeitos)."""
    if not _tem_tabela(conn, TABELA_OCULTOS):
        return []
    return sorted({r[0] for r in conn.execute(f"SELECT nome FROM {TABELA_OCULTOS} WHERE desfeito_em IS NULL")})


def _preparar_ocultos(conn):
    if _tem_tabela(conn, TABELA_OCULTOS):
        return
    import sqlite3
    from pathlib import Path
    conn.commit()                    # sem o commit, o backup da mesma conexão espera para sempre (lição de 02/12)
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        destino = (Path(caminho).parent / "backups" /
                   f"faturamento_antes_separadores_ocultos_{datetime.now():%Y%m%d_%H%M%S}.db")
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA_OCULTOS} (
        id INTEGER PRIMARY KEY, nome TEXT NOT NULL, ocultado_em TEXT NOT NULL, ocultado_por TEXT NOT NULL DEFAULT '',
        desfeito_em TEXT)""")
    conn.commit()


def ocultar_separadores(conn, nomes, por=""):
    """Tira os nomes da lista do campo "Quem conferiu". Devolve os que saíram."""
    nomes = [n for n in dict.fromkeys(nome_separador(x) for x in nomes) if n]
    if not nomes:
        return []
    _preparar_ocultos(conn)
    ja = set(separadores_ocultos(conn))
    novos = [n for n in nomes if n not in ja]
    conn.executemany(f"INSERT INTO {TABELA_OCULTOS} (nome, ocultado_em, ocultado_por) VALUES (?, ?, ?)",
                     [(n, now_iso(), por or "") for n in novos])
    conn.commit()
    return novos


def mostrar_separadores(conn, nomes):
    """Volta os nomes para a lista (desfaz `ocultar_separadores`; a linha fica com `desfeito_em`)."""
    if not _tem_tabela(conn, TABELA_OCULTOS):
        return 0
    n = 0
    for nome in {nome_separador(x) for x in nomes} - {None}:
        n += conn.execute(f"UPDATE {TABELA_OCULTOS} SET desfeito_em = ? WHERE nome = ? AND desfeito_em IS NULL",
                          (now_iso(), nome)).rowcount
    conn.commit()
    return n


def registrar_caixas(conn, numero, caixas, volumes, por="", agora=None, separador=None, envio=None):
    """Grava caixas e volumes do pedido no mesmo registro da mensagem do grupo (`separacao_mensagens`), que é o que
    a página Faturar mostra. A anterior fica desfeita (vale a última) e o resto dela (tipo, envio, separador,
    horários) é copiado, para não se perder. `separador` (25/11): quem separou (26/11: na tela, "quem conferiu");
    `envio` (26/11): NOSSO CARRO / TRANSPORTADORA / A DEFINIR; vazio = mantém o anterior."""
    from .mensagem_separacao import caixas_texto

    separador = nome_separador(separador)
    if not caixas and not volumes and not separador:
        raise ValueError("Informe as caixas ou o total de volumes.")
    agora = (agora or datetime.now()).replace(microsecond=0)
    numero = int(numero)
    ant = mensagens(conn).get(numero, {})
    if separador:
        ant = {**ant, "separador": separador}
    if envio:
        envio = str(envio).strip().upper()
        if envio not in TRANSPORTES:
            raise ValueError(f"Transporte inválido: {envio}.")
        ant = {**ant, "envio": envio}
    conn.execute("UPDATE separacao_mensagens SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                 (now_iso(), numero))
    conn.execute(
        "INSERT INTO separacao_mensagens (numero, ordem, tipo, envio, caixas, volumes, separador, dia, inicio, fim, "
        "registrado_em, por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (numero, ant.get("ordem"), ant.get("tipo"), ant.get("envio"), caixas_texto(caixas), volumes,
         ant.get("separador"), ant.get("dia") or agora.date().isoformat(), ant.get("inicio"), ant.get("fim"),
         now_iso(), por or ""))
    conn.commit()
    return caixas_texto(caixas), volumes


def trocar_transporte(conn, numero, envio, por="", agora=None):
    """26/11 (usuário, item 9): trocar o transporte de um pedido (ex.: "A DEFINIR" -> "NOSSO CARRO"), antes ou depois
    da NF. Mesmo registro de `registrar_caixas` (`separacao_mensagens`): a linha anterior fica desfeita e todo o resto
    dela (caixas, volumes, quem conferiu, horários) é copiado; só o transporte muda. Pedido sem registro ganha um só
    com o transporte. Devolve (anterior, novo)."""
    envio = str(envio or "").strip().upper()
    if envio not in TRANSPORTES:
        raise ValueError(f"Transporte inválido: {envio or '(vazio)'}.")
    agora = (agora or datetime.now()).replace(microsecond=0)
    numero = int(numero)
    ant = mensagens(conn).get(numero, {})
    anterior = ant.get("envio") or "A DEFINIR"
    if anterior == envio:
        raise ValueError(f"O pedido {numero} já está com o transporte {envio}.")
    conn.execute("UPDATE separacao_mensagens SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                 (now_iso(), numero))
    conn.execute(
        "INSERT INTO separacao_mensagens (numero, ordem, tipo, envio, caixas, volumes, separador, dia, inicio, fim, "
        "registrado_em, por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (numero, ant.get("ordem"), ant.get("tipo"), envio, ant.get("caixas") or "", ant.get("volumes"),
         ant.get("separador"), ant.get("dia") or agora.date().isoformat(), ant.get("inicio"), ant.get("fim"),
         now_iso(), por or ""))
    conn.commit()
    return anterior, envio
