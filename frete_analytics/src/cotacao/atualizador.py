"""Atualizador da FRETES MENSAIS (Etapa 4, Fase 3): monta a PRÉVIA das linhas novas.

Esta parte só LÊ: o banco do analise_faturamento (view v_frete_nf e pedidos_pdf,
somente leitura), as cotações registradas aqui (data/cotacoes.db) e a planilha.
Quem grava é `gravar_planilha.py`, pelo próprio Excel, depois da prévia.

Regras (confirmadas/observadas em 05-06/11; ver o CLAUDE.md geral, "Etapa 4"):
- Aba Fretes recebe a NF de venda autorizada da matriz com transportadora
  TERCEIRA (XML ou carta de correção de maior sequência); carro próprio fica fora.
- Pedido da NF: mesmo CNPJ/CPF, valor do pedido = vNF, NF emitida a partir da
  data do pedido (testado: 10 de 10 iguais ao lançamento manual).
- VALOR DO FRETE = valor da proposta escolhida (editável na prévia).
- QTDE VOLUME = volumes do XML/CC-e (aviso se diferente da mensagem do grupo).
- TIPO FRETE: modFrete 0 = CIF, 1 = FOB.
- TRANSPORTADORA com o nome curto usado na planilha (aprendido do histórico:
  "J.C. LIMA & CIA LTDA" -> GAIVOTA etc.).
- historico_cotacoes recebe só quem respondeu (decisão do usuário).
- Correção por carta de correção (pedido do usuário, 10/11): NF que já está na
  aba Fretes e cuja transportadora foi trocada por CC-e (logística mandou por
  outra) entra na prévia como CORREÇÃO da coluna TRANSPORTADORA. É a única
  escrita em célula já preenchida, e só depois da prévia e da confirmação.
  O historico_cotacoes não muda: a cotação escolhida continua a que foi
  contratada.
"""
import sqlite3
import warnings
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from . import config, rateio, registro

COLUNAS_FRETES = ["Pedido", "DATA", "MÊS", "ANO", "CLIENTE", "CIDADE", "UF", "CEP", "REGIAO", "NF",
                  "VALOR DA NF", "QTDE VOLUME", "VALOR DO FRETE", "TRANSPORTADORA", "TIPO FRETE"]
FORMULAS_FRETES = {"MÊS", "ANO", "REGIAO"}          # o Excel calcula (colunas calculadas da tabela)
COLUNAS_HISTORICO = ["Pedido", "Cliente", "Transportadora", "Valor Frete", "Prazo", "Escolhida"]
FORMULAS_HISTORICO = {"Cliente"}
CNPJ_MATRIZ = "11444777000161"
PROPRIO = ("CARRO PROPRIO", "CARRO PRÓPRIO", "NOSSO CARRO", "NEXO OPS")


def ler_planilha(caminho):
    """(fretes, historico) da planilha, com os títulos sem espaços nas pontas."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")      # avisos do openpyxl sobre segmentação/modelo de dados
        fretes = pd.read_excel(caminho, sheet_name="Fretes")
        hist = pd.read_excel(caminho, sheet_name="historico_cotacoes")
    fretes.columns = [str(c).strip() for c in fretes.columns]
    hist.columns = [str(c).strip() for c in hist.columns]
    return fretes, hist


def conectar_faturamento(caminho=None):
    """Banco do analise_faturamento, SÓ LEITURA."""
    caminho = caminho or config.db_faturamento()
    return closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=30))


def _inteiros(serie):
    return {int(x) for x in pd.to_numeric(serie, errors="coerce").dropna()}


def mapa_nomes(fretes, frete_nf):
    """Nome no XML -> nome curto da planilha, aprendido com as NFs já lançadas.

    NFs com carta de correção ficam fora do aprendizado: a planilha pode ainda
    estar com a transportadora antiga e ensinaria o nome errado.
    """
    if "cce_sequencia" in frete_nf.columns:
        frete_nf = frete_nf[frete_nf["cce_sequencia"].isna()]
    base = fretes.assign(NF=pd.to_numeric(fretes["NF"], errors="coerce")).dropna(subset=["NF"])
    pares = base.merge(frete_nf[["numero", "transportadora"]], left_on="NF", right_on="numero")
    contagem = defaultdict(Counter)
    for xml, planilha in zip(pares["transportadora"], pares["TRANSPORTADORA"]):
        if isinstance(xml, str) and isinstance(planilha, str) and xml.strip() and planilha.strip():
            contagem[xml.strip().upper()][planilha.strip().upper()] += 1
    return {xml: c.most_common(1)[0][0] for xml, c in contagem.items()}


def nome_curto(nome_xml, mapa):
    if not nome_xml:
        return ""
    n = nome_xml.strip().upper()
    if n in mapa:
        return mapa[n]
    for ativo in config.TRANSPORTADORAS_ATIVAS:          # "KRONOS TRANSPORTES..." -> KRONOS
        if ativo in n.split() or n.startswith(ativo):
            return ativo
    return n


def _curta(nome_registro):
    """Nome do registro de cotações (KRONOS, TEX...) no formato curto da planilha."""
    return registro.NOME_NA_PLANILHA.get(nome_registro, nome_registro).upper()


def vincular_pedidos(conn_fat, nfs):
    """{numero_nf: pedido} pela regra CNPJ + valor + data (só vínculos únicos)."""
    pedidos = pd.read_sql_query(
        """SELECT numero, data, cnpj_cliente, valor_total FROM pedidos_pdf p
           WHERE erro IS NULL AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
        conn_fat,
    )
    pedidos_das = set(nfs["numero"].astype(int))
    # 23/11: as outras NFs de venda dos mesmos clientes entram na conta (fora do
    # período pedido), porque o pedido já ligado a uma delas sai das outras.
    todas = pd.read_sql_query(
        "SELECT numero, data, documento_destinatario, valor_total FROM v_frete_nf "
        "WHERE status = 'AUTORIZADA' AND venda = 1", conn_fat)
    todas = todas[todas["documento_destinatario"].isin(set(nfs["documento_destinatario"].dropna()))]
    nfs = pd.concat([nfs[["numero", "data", "documento_destinatario", "valor_total"]], todas], ignore_index=True)
    nfs["numero"] = nfs["numero"].astype(int)
    nfs = nfs.drop_duplicates("numero")
    nfs["centavos"] = (nfs["valor_total"].fillna(0) * 100).round().astype("int64")
    pedidos["centavos"] = (pedidos["valor_total"].fillna(-1) * 100).round().astype("int64")
    cand = nfs.merge(pedidos, left_on=["documento_destinatario", "centavos"], right_on=["cnpj_cliente", "centavos"],
                     suffixes=("", "_ped"))
    cand = cand[cand["data_ped"] <= cand["data"]]
    vinculo = _vinculo_em_rodadas(cand)
    return {nf: p for nf, p in vinculo.items() if nf in pedidos_das}


def _vinculo_em_rodadas(cand):
    """Pedido já ligado a uma NF sai das outras (23/11, cópia de propósito da regra do
    analise_faturamento: saude.vinculo_exato). Cliente que repete o mesmo pedido (375269
    -> NF 281323 em 11/11; 900626 -> NF 281458 em 19/11, mesmo valor) deixava a NF nova
    com 2 candidatos e sem pedido. Empate verdadeiro continua sem vínculo."""
    vinculo = {}
    restantes = cand[["numero", "numero_ped"]].drop_duplicates()
    while not restantes.empty:
        por_nf = restantes.groupby("numero")["numero_ped"].nunique()
        unicas = por_nf[por_nf == 1].index
        if unicas.empty:
            break
        novos = restantes[restantes["numero"].isin(unicas)]
        vinculo.update({int(nf): int(ped) for nf, ped in zip(novos["numero"], novos["numero_ped"])})
        usados = set(novos["numero_ped"])
        restantes = restantes[~restantes["numero"].isin(unicas) & ~restantes["numero_ped"].isin(usados)]
    return vinculo


# ---------------------------------------------------------------- vínculo provável (13/11)
# Pedido do usuário (13/11): a logística não pode ficar digitando pedido. Quando o
# valor da NF não bate com o pedido (faturamento parcial, corte de item, NF que junta
# itens de pedidos diferentes, como a MEGAMAX 281362/281363), a regra confirmada já
# previa "conferido pelos códigos de produto, com revisão humana". Então:
# - ITENS: todos os itens de venda da NF (descrição e quantidade até a do pedido)
#   estão em UM só pedido do mesmo cliente, de até DIAS_PEDIDO antes da NF;
# - UNICO: o pedido não tem itens lidos e é o único possível do cliente, ainda não
#   usado por outra NF.
# Os dois aparecem marcados para conferir; o exato continua valendo primeiro.
PROVAVEL_ITENS = "itens"
PROVAVEL_UNICO = "único pedido do cliente"
DIAS_PEDIDO = 45
_ITENS_PEDIDO = {}                 # (caminho, data de modificação) -> itens lidos do PDF
_SEM_PDF = {}                      # pedido -> hora em que não foi achado (procura de novo após 2 min)


def _descricao(texto):
    return " ".join(str(texto or "").upper().split())


def itens_do_pedido(numero, pasta=None):
    """{descrição: quantidade} do PDF do pedido (None se não achar ou não ler). Guarda na memória."""
    from . import leitor_pedido
    import time
    if time.time() - _SEM_PDF.get(numero, 0) < 120:
        return None
    pasta = Path(pasta or config.pasta_pedidos())
    try:
        caminho = leitor_pedido.localizar_pdf(pasta, numero)    # 15/12: sem pasta.exists() (ia à rede a cada pedido)
        if caminho is None:
            _SEM_PDF[numero] = time.time()
            return None
        chave = (str(caminho), caminho.stat().st_mtime)
        if chave not in _ITENS_PEDIDO:
            itens = defaultdict(float)
            for i in leitor_pedido.ler_pedido(str(caminho))["itens"]:
                itens[_descricao(i.get("descricao"))] += float(i.get("quantidade") or 0)
            _ITENS_PEDIDO[chave] = dict(itens)
        return _ITENS_PEDIDO[chave] or None
    except Exception:          # PDF ilegível: só não ajuda no vínculo
        return None


def _qtd_no_pedido(descricao, do_pedido):
    """Quantidade do item no pedido. O PDF do pedido e o XML cortam a descrição em
    pontos diferentes e o PDF às vezes cola a unidade no fim ("...ORLAVUN"): vale
    também quando uma descrição é o começo da outra (com 25 letras ou mais)."""
    if descricao in do_pedido:
        return do_pedido[descricao]
    return max((q for d, q in do_pedido.items()
                if min(len(d), len(descricao)) >= 25 and (d.startswith(descricao) or descricao.startswith(d))),
               default=0)


def _itens_da_nf(conn_fat, numeros):
    if not numeros:
        return {}
    marcas = ",".join("?" * len(numeros))
    itens = defaultdict(lambda: defaultdict(float))
    for nf, produto, qtd in conn_fat.execute(
            f"""SELECT CAST(n.numero AS INTEGER), i.produto, i.qtd FROM itens i JOIN notas n ON n.id = i.nota_id
                WHERE i.tipo_operacao = 'VENDA' AND CAST(n.numero AS INTEGER) IN ({marcas})
                  AND substr(n.chave_nfe, 7, 14) = ?""", [int(x) for x in numeros] + [CNPJ_MATRIZ]):
        itens[int(nf)][_descricao(produto)] += float(qtd or 0)
    return itens


def vincular_pedidos_provaveis(conn_fat, nfs, exatos, ler_itens=None):
    """{nf: (pedido, motivo)} para as NFs sem vínculo exato. motivo: PROVAVEL_ITENS ou PROVAVEL_UNICO."""
    ler_itens = ler_itens or itens_do_pedido
    faltam = nfs[~nfs["numero"].astype(int).isin(exatos)]
    if faltam.empty:
        return {}
    pedidos = pd.read_sql_query(
        """SELECT numero, data, cnpj_cliente FROM pedidos_pdf p
           WHERE erro IS NULL AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
        conn_fat)
    usados = set(exatos.values())
    # 18/11 (usuário: Bazar Estrela com pedido errado): só pedido do MESMO CNPJ. Antes valia a
    # mesma raiz (outra loja do cliente) e, nos dados reais desde outubro, os 7 vínculos assim
    # estavam errados: cada loja da Bazar Estrela tem o próprio pedido com os mesmos itens.
    # Pedido já ligado a outra NF pela regra exata também fica fora.
    # Velocidade (18/11): os pedidos ficam separados por CNPJ num dicionário; antes a tabela
    # inteira era filtrada de novo para cada NF (0,5 s por chamada com ~130 NFs).
    por_cnpj = {}
    for numero, data_ped, cnpj in pedidos[["numero", "data", "cnpj_cliente"]].itertuples(index=False):
        if cnpj and int(numero) not in usados:
            por_cnpj.setdefault(str(cnpj), []).append((str(data_ped or ""), int(numero)))
    resultado = {}
    for r in faltam.itertuples():
        nf, doc = int(r.numero), str(r.documento_destinatario or "")
        if not doc or doc not in por_cnpj:
            continue
        fim = str(r.data)[:10]
        inicio = (date.fromisoformat(fim) - timedelta(days=DIAS_PEDIDO)).isoformat()
        numeros = sorted({n for d, n in por_cnpj[doc] if inicio <= d <= fim})
        if not numeros:
            continue
        da_nf = _itens_da_nf(conn_fat, [nf]).get(nf) or {}
        cobrem, sem_itens = [], []          # cobrem: (quantidade do pedido que fica fora da NF, pedido)
        for p in numeros:
            do_ped = ler_itens(p)
            if not do_ped:
                sem_itens.append(p)
            elif da_nf and all(q <= _qtd_no_pedido(d, do_ped) + 1e-6 for d, q in da_nf.items()):
                cobrem.append((sum(do_ped.values()) - sum(da_nf.values()), p))
        cobrem.sort()
        # mais de um pedido tem os itens (ex.: pedido grande da semana + pedido do dia):
        # fica o que sobra menos fora da NF; empate = não decide
        if cobrem and (len(cobrem) == 1 or cobrem[0][0] < cobrem[1][0]):
            resultado[nf] = (int(cobrem[0][1]), PROVAVEL_ITENS)
        elif not cobrem and len(numeros) == 1 and sem_itens and sem_itens[0] not in usados:
            resultado[nf] = (int(sem_itens[0]), PROVAVEL_UNICO)
    # O mesmo pedido apontado para duas NFs: não dá para saber qual é a certa, então nenhuma fica
    # com ele (a NF fica sem pedido, para conferir). Pedido errado é pior que pedido em branco.
    contagem = {}
    for ped, _ in resultado.values():
        contagem[ped] = contagem.get(ped, 0) + 1
    return {nf: v for nf, v in resultado.items() if contagem[v[0]] == 1}


def aviso_provavel(pedido, motivo):
    if motivo == PROVAVEL_ITENS:
        return f"pedido {pedido} achado pelos itens (valor da NF diferente do pedido): confira"
    return f"pedido {pedido} é o único do cliente no período (valor diferente): confira"


ORIGEM_COTACAO = "cotação"
ORIGEM_RATEIO = "rateio"
ORIGEM_DIGITADO = "digitado"
ORIGEM_VAZIO = "vazio"


def origem_do_frete(valor, sugerido, origem_sugerida):
    """De onde veio o VALOR DO FRETE gravado (para os indicadores de cotação)."""
    if valor is None or pd.isna(valor):
        return ORIGEM_VAZIO
    if origem_sugerida and sugerido is not None and pd.notna(sugerido) and abs(float(valor) - float(sugerido)) < 0.005:
        return origem_sugerida
    return ORIGEM_DIGITADO


def nfs_troca_sem_saida(conn_fat):
    """04/12: NFs marcadas como DEVOLUÇÃO/TROCA no faturamento (tabela notas_troca, só leitura) cuja mercadoria não sai
    de novo (só faturamento): ficam fora do romaneio e da aba Fretes. Banco sem a tabela = nenhuma."""
    try:
        return {int(r[0]) for r in conn_fat.execute(
            "SELECT nf FROM notas_troca WHERE desfeito_em IS NULL AND sai_mercadoria = 0")}
    except Exception:          # banco antigo/de teste sem a tabela
        return set()


def nfs_passadas_para_carro_proprio(conn_cot):
    """15/12 (usuário): NF que o romaneio passou para o NOSSO CARRO (tabela nfs_transporte_trocado, 01/12) não vai para
    a aba Fretes, mesmo com transportadora terceira no XML (ex.: NF 281170, Kronos no XML, saiu no nosso carro).
    Banco sem a tabela = nenhuma."""
    try:
        linhas = conn_cot.execute("SELECT nf, transportadora FROM nfs_transporte_trocado WHERE desfeita_em IS NULL")
        return {int(nf) for nf, transp in linhas if any(p in str(transp or "").upper() for p in PROPRIO)}
    except sqlite3.Error:      # banco antigo/de teste sem a tabela
        return set()


def ler_frete_nf(conn_fat):
    return pd.read_sql_query(
        """SELECT numero, data, status, venda, destinatario, documento_destinatario, cidade_dest, uf_dest,
                  cep, valor_total, transportadora, transportadora_xml, mod_frete, volumes, volumes_xml,
                  cce_sequencia, chave_nfe
           FROM v_frete_nf WHERE substr(chave_nfe, 7, 14) = ?""",
        conn_fat, params=(CNPJ_MATRIZ,),
    )


def _texto(v):
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip().upper()


def correcoes_por_cce(fretes, conn_fat, conn_cot=None):
    """NFs já na aba Fretes cuja TRANSPORTADORA difere da carta de correção.

    Devolve DataFrame: incluir, NF, DATA, CLIENTE, TRANSPORTADORA na planilha
    (de), pela CC-e (para), seq, VALOR DO FRETE atual, Novo frete, aviso.
    Correções que o usuário mandou ignorar (tabela em cotacoes.db) ficam fora.
    """
    colunas = ["incluir", "NF", "DATA", "CLIENTE", "de", "para", "cce_sequencia", "frete_atual",
               "novo_frete", "aviso"]
    frete_nf = ler_frete_nf(conn_fat)
    mapa = mapa_nomes(fretes, frete_nf)
    com_cce = frete_nf[frete_nf["cce_sequencia"].notna() & (frete_nf["status"] == "AUTORIZADA")
                       & frete_nf["transportadora"].fillna("").str.strip().ne("")]
    ignoradas = set(registro.correcoes_ignoradas(conn_cot)) if conn_cot is not None else set()
    planilha = fretes.assign(_nf=pd.to_numeric(fretes["NF"], errors="coerce")).dropna(subset=["_nf"])
    linhas = []
    for r in com_cce.itertuples():
        para = nome_curto(r.transportadora, mapa)
        if any(p in para for p in PROPRIO):
            continue
        achadas = planilha[planilha["_nf"] == int(r.numero)]
        if len(achadas) != 1:                    # não está (prévia normal) ou repetida (mexer à mão)
            continue
        linha = achadas.iloc[0]
        de = _texto(linha.get("TRANSPORTADORA"))
        if de == para or (int(r.numero), para) in ignoradas:
            continue
        frete = pd.to_numeric(linha.get("VALOR DO FRETE"), errors="coerce")
        aviso = (f"o VALOR DO FRETE da planilha é o que estava lançado para {de or 'ninguém'}: "
                 f"se {para} cobrou outro valor, preencha Novo frete") if pd.notna(frete) else ""
        linhas.append({"incluir": True, "NF": int(r.numero), "DATA": pd.Timestamp(r.data),
                       "CLIENTE": (r.destinatario or "").upper(), "de": de, "para": para,
                       "cce_sequencia": int(r.cce_sequencia),
                       "frete_atual": None if pd.isna(frete) else float(frete), "novo_frete": None,
                       "aviso": aviso})
    return pd.DataFrame(linhas, columns=colunas)


def canceladas_na_planilha(fretes, conn_fat, novas_nfs=()):
    """25/11 (usuário): linhas da aba Fretes cuja NF foi CANCELADA depois de lançada (ex.: 281240 -> 281270 ->
    281290, a mesma venda refaturada). O frete delas contava em dobro. O usuário decidiu que o sistema APAGA a
    linha, com a confirmação dele, backup antes e conferência da linha na hora de apagar.

    NF nova = a 1ª NF AUTORIZADA depois da cancelada, para o mesmo CNPJ e o mesmo valor. `novas_nfs`: NFs da prévia
    (ainda não gravadas). Colunas: incluir, linha (nº da linha no Excel), NF, DATA, CLIENTE, Pedido, TRANSPORTADORA,
    VALOR DO FRETE, nf_nova, situacao_nova, aviso. `incluir` já vem marcado quando a NF nova existe."""
    colunas = ["incluir", "linha", "NF", "DATA", "CLIENTE", "Pedido", "TRANSPORTADORA", "VALOR DO FRETE",
               "nf_nova", "situacao_nova", "aviso"]
    frete_nf = ler_frete_nf(conn_fat)
    status = dict(zip(frete_nf["numero"].astype(int), frete_nf["status"]))
    planilha = fretes.assign(_nf=pd.to_numeric(fretes["NF"], errors="coerce"))
    canceladas = planilha[planilha["_nf"].map(lambda n: pd.notna(n) and status.get(int(n)) == "CANCELADA")]
    if canceladas.empty:
        return pd.DataFrame(columns=colunas)
    na_planilha = {int(n) for n in planilha["_nf"].dropna()}
    novas_nfs = {int(n) for n in novas_nfs}
    autorizadas = frete_nf[frete_nf["status"] == "AUTORIZADA"].assign(
        _cent=lambda d: (d["valor_total"].fillna(-1) * 100).round().astype("int64"))
    dados = frete_nf.set_index(frete_nf["numero"].astype(int))
    linhas = []
    for idx, r in canceladas.iterrows():
        nf = int(r["_nf"])
        d = dados.loc[nf]
        cand = autorizadas[(autorizadas["documento_destinatario"] == d["documento_destinatario"])
                           & (autorizadas["_cent"] == round(float(d["valor_total"] or -1) * 100))
                           & (autorizadas["numero"].astype(int) > nf)
                           & (autorizadas["data"].str[:10] >= str(d["data"])[:10])]
        nova = int(cand["numero"].astype(int).min()) if not cand.empty else None
        frete = pd.to_numeric(r.get("VALOR DO FRETE"), errors="coerce")
        aviso = ""
        if nova is None:
            situacao, aviso = "sem NF nova", "cancelada sem NF nova do mesmo valor: confira antes de apagar"
        elif nova in na_planilha:
            situacao = "já na planilha"
            frete_novo = pd.to_numeric(planilha.loc[planilha["_nf"] == nova, "VALOR DO FRETE"], errors="coerce").max()
            if pd.notna(frete) and pd.isna(frete_novo):
                aviso = f"a NF {nova} está sem VALOR DO FRETE: digite R$ {frete:,.2f} nela".replace(",", "X").replace(
                    ".", ",").replace("X", ".")
            elif pd.notna(frete) and pd.notna(frete_novo) and abs(frete - frete_novo) >= 0.005:
                aviso = "frete diferente na NF nova (confira qual vale)"
        elif nova in novas_nfs:
            situacao = "na prévia acima"
        else:
            situacao, aviso = "fora da prévia", "a NF nova ainda não está na prévia (confira o período)"
        pedido = pd.to_numeric(r.get("Pedido"), errors="coerce")
        linhas.append({"incluir": nova is not None, "linha": int(idx) + 2, "NF": nf,
                       "DATA": pd.to_datetime(r.get("DATA"), errors="coerce"),
                       "CLIENTE": _texto(r.get("CLIENTE")), "Pedido": None if pd.isna(pedido) else int(pedido),
                       "TRANSPORTADORA": _texto(r.get("TRANSPORTADORA")),
                       "VALOR DO FRETE": None if pd.isna(frete) else float(frete),
                       "nf_nova": nova, "situacao_nova": situacao, "aviso": aviso})
    df = pd.DataFrame(linhas, columns=colunas)
    df["nf_nova"] = df["nf_nova"].astype("Int64")
    df["Pedido"] = df["Pedido"].astype("Int64")
    return df


def recusas_com_substituta(conn_fat):
    """{NF recusada: NF substituta} das recusas ativas do faturamento (14/12; só leitura). Vazio se o banco ainda
    não tem a coluna nf_substituta (estrutura das recusas de 04/12)."""
    try:
        cols = {r[1] for r in conn_fat.execute("PRAGMA table_info(devolucoes_sem_xml)")}
        if "nf_substituta" not in cols:
            return {}
        return {int(v): int(s) for v, s in conn_fat.execute(
            "SELECT nf_venda, nf_substituta FROM devolucoes_sem_xml WHERE desfeita_em IS NULL "
            "AND nf_substituta IS NOT NULL")}
    except Exception:
        return {}


def substituidas_na_planilha(fretes, conn_fat):
    """14/12 (usuário: "é o mesmo frete de R$ 669, só trocou de nota, mas deve deixar rastreabilidade, pois o
    financeiro irá perguntar"). Linhas da aba Fretes cuja NF foi RECUSADA e tem substituta registrada na página
    Devoluções: a proposta é trocar só o número da NF da linha (frete, transportadora, data e pedido ficam), com um
    comentário na célula dizendo qual era a NF antiga. A substituta não entra como linha nova (frete em dobro).
    Colunas: incluir, linha, NF, nf_nova, DATA, CLIENTE, Pedido, TRANSPORTADORA, VALOR DO FRETE, VALOR DA NF,
    valor_nf_nova, situacao, aviso."""
    colunas = ["incluir", "linha", "NF", "nf_nova", "DATA", "CLIENTE", "Pedido", "TRANSPORTADORA", "VALOR DO FRETE",
               "VALOR DA NF", "valor_nf_nova", "situacao", "aviso"]
    subs = recusas_com_substituta(conn_fat)
    if not subs:
        return pd.DataFrame(columns=colunas)
    planilha = fretes.assign(_nf=pd.to_numeric(fretes["NF"], errors="coerce"))
    contagem = planilha["_nf"].value_counts()
    valores = dict(conn_fat.execute(
        "SELECT CAST(numero AS INTEGER), valor_total FROM notas WHERE status = 'AUTORIZADA' "
        "AND substr(chave_nfe, 7, 14) = ?", (CNPJ_MATRIZ,)).fetchall())
    linhas = []
    for antiga, nova in sorted(subs.items()):
        achadas = planilha[planilha["_nf"] == antiga]
        if achadas.empty:
            continue
        idx, r = achadas.index[0], achadas.iloc[0]
        incluir, aviso = True, ""
        if len(achadas) > 1:
            incluir, situacao, aviso = False, "NF repetida", f"a NF {antiga} está em {len(achadas)} linhas: mexer à mão"
        elif contagem.get(nova, 0):
            incluir, situacao = False, "substituta já na planilha"
            aviso = f"as duas NFs têm linha na aba Fretes: o frete conta em dobro. Confira e apague a que sobra"
        elif nova not in valores:
            incluir, situacao, aviso = False, "substituta sem XML", "a NF substituta ainda não está no banco"
        else:
            situacao = "trocar a NF da linha"
        frete = pd.to_numeric(r.get("VALOR DO FRETE"), errors="coerce")
        vnf = pd.to_numeric(r.get("VALOR DA NF"), errors="coerce")
        vnova = valores.get(nova)
        if incluir and vnova is not None and pd.notna(vnf) and abs(float(vnova) - float(vnf)) >= 0.01:
            aviso = "valor da substituta diferente: a coluna VALOR DA NF também muda"
        pedido = pd.to_numeric(r.get("Pedido"), errors="coerce")
        linhas.append({"incluir": incluir, "linha": int(idx) + 2, "NF": antiga, "nf_nova": nova,
                       "DATA": pd.to_datetime(r.get("DATA"), errors="coerce"), "CLIENTE": _texto(r.get("CLIENTE")),
                       "Pedido": None if pd.isna(pedido) else int(pedido), "TRANSPORTADORA": _texto(r.get("TRANSPORTADORA")),
                       "VALOR DO FRETE": None if pd.isna(frete) else float(frete),
                       "VALOR DA NF": None if pd.isna(vnf) else float(vnf),
                       "valor_nf_nova": None if vnova is None else float(vnova), "situacao": situacao, "aviso": aviso})
    df = pd.DataFrame(linhas, columns=colunas)
    for c in ("Pedido", "nf_nova"):
        df[c] = df[c].astype("Int64")
    return df


def vinculos_protheus(conn_fat, nfs=None):
    """{nf: pedido} da NF que o próprio Protheus mostra na lista de Pedidos de Venda, lida pelo robô de pedidos
    do analise_faturamento (tabela pedidos_nf_protheus, banco v15, só leitura; 24/11). Última leitura de cada
    pedido. `nfs`: só essas NFs (None = todas)."""
    if not conn_fat.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_nf_protheus'").fetchone():
        return {}
    r = {}
    for pedido, nf in conn_fat.execute(
            """SELECT pedido, nf FROM pedidos_nf_protheus p WHERE nf IS NOT NULL
               AND id = (SELECT MAX(id) FROM pedidos_nf_protheus q WHERE q.pedido = p.pedido) ORDER BY id"""):
        if nfs is None or int(nf) in nfs:
            r[int(nf)] = int(pedido)
    return r


def _com_protheus(vinculo, erp):
    """Aplica o vínculo do Protheus por cima do automático: o pedido que ele liga a outra NF sai de lá."""
    pedidos = set(erp.values())
    r = {nf: p for nf, p in vinculo.items() if p not in pedidos}
    r.update(erp)
    return r


def montar_previa(fretes, hist, conn_fat, conn_cot, desde=None, ate=None):
    """Devolve (linhas_fretes, linhas_historico, divergencias)."""
    ja_fretes = _inteiros(fretes["NF"])
    ja_hist = _inteiros(hist["Pedido"])
    if desde is None:
        ultima = pd.to_datetime(fretes["DATA"], errors="coerce").max()
        desde = (ultima.date() if pd.notna(ultima) else date.today()) - timedelta(days=7)
    ate = ate or date.today()

    frete_nf = ler_frete_nf(conn_fat)
    mapa = mapa_nomes(fretes, frete_nf)
    # 04/12: nota de devolução/troca sem nova saída de mercadoria (só faturamento) não vai para a aba Fretes
    frete_nf = frete_nf[~frete_nf["numero"].astype(int).isin(nfs_troca_sem_saida(conn_fat))]
    nfs = frete_nf[(frete_nf["status"] == "AUTORIZADA") & (frete_nf["venda"] == 1)
                   & frete_nf["data"].between(desde.isoformat(), ate.isoformat())
                   & frete_nf["transportadora"].fillna("").str.strip().ne("")]
    nfs = nfs[~nfs["transportadora"].str.upper().str.contains("|".join(PROPRIO))]
    # 15/12: transportadora trocada para o nosso carro no romaneio também fica fora
    nfs = nfs[~nfs["numero"].astype(int).isin(nfs_passadas_para_carro_proprio(conn_cot))]
    # vínculo pedido -> NF de todas as NFs do período (também as já lançadas em
    # Fretes): o historico_cotacoes de um pedido sai quando a NF dele existe.
    vinculo = vincular_pedidos(conn_fat, nfs) if not nfs.empty else {}
    # 24/11: a NF lida do Protheus pelo robô vale mais que a regra (é o próprio ERP)
    vinculo = _com_protheus(vinculo, vinculos_protheus(conn_fat, set(nfs["numero"].astype(int))))
    # 13/11: valor diferente -> pedido provável (itens ou único do cliente), com aviso
    provaveis = vincular_pedidos_provaveis(conn_fat, nfs, vinculo) if not nfs.empty else {}
    vinculo.update({nf: p for nf, (p, _) in provaveis.items()})
    # pedido digitado na prévia (12/11) vale mais que o vínculo automático
    manuais = {nf: p for nf, p in registro.vinculos_manuais(conn_cot).items() if nf in set(nfs["numero"].astype(int))}
    vinculo.update(manuais)
    transp_da_nf = {int(r.numero): nome_curto(r.transportadora, mapa) for r in nfs.itertuples()}
    nfs = nfs[~nfs["numero"].isin(ja_fretes)].sort_values("numero")
    # 14/12: substituta de NF recusada que já tem linha na aba Fretes não entra como linha nova (o frete é o mesmo:
    # a linha antiga recebe o número novo na seção "NFs substituídas")
    substitutas = {s for v, s in recusas_com_substituta(conn_fat).items() if v in set(ja_fretes)}
    nfs = nfs[~nfs["numero"].astype(int).isin(substitutas)]
    rateados = rateio.valores_por_nf(conn_cot)
    # 24/11 (usuário): custos adicionais da cotação (taxas passadas depois) SOMAM no VALOR DO FRETE, uma vez
    # por pedido (na 1ª NF dele nesta prévia; as outras NFs do mesmo pedido só avisam)
    extras = registro.total_custos(conn_cot) if conn_cot.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'custos_adicionais'").fetchone() else {}
    extras_usados = set()
    # 01/12 (usuário): cotações juntas (pedidos entregues juntos): frete da cotação principal dividido pelo valor das NFs
    juntas = registro.juntas(conn_cot)
    valor_da_nf = dict(zip(frete_nf["numero"].astype(int), frete_nf["valor_total"].astype(float)))

    linhas, divergencias = [], []
    for r in nfs.itertuples():
        pedido = vinculo.get(int(r.numero))
        principal = juntas.get(int(pedido), int(pedido)) if pedido else None
        grupo = ([principal] + sorted(p for p, pr in juntas.items() if pr == principal)) if pedido else []
        junto = len(grupo) > 1
        cot = registro.cotacao(conn_cot, principal) if principal else None
        transp_planilha = nome_curto(r.transportadora, mapa)
        # a ESCOLHIDA é a transportadora da NF (XML/CC-e), não uma escolha manual (09/11)
        props = registro.propostas(conn_cot, principal) if cot else []
        respostas = [p for p in props if p["situacao"] == registro.RESPONDEU]
        da_nota = next((p for p in respostas if _curta(p["transportadora"]) == transp_planilha), None)
        valor_frete = da_nota["valor"] if da_nota else None
        origem = ORIGEM_COTACAO if da_nota else ""
        avisos = []
        if junto and da_nota is not None and int(r.numero) not in rateados:
            nfs_grupo = sorted(nf for nf, p in vinculo.items() if p in grupo)
            sem_nf = [p for p in grupo if p not in set(vinculo.values())]
            juntos_txt = ", ".join(str(p) for p in grupo)
            if sem_nf:
                valor_frete, origem = None, ""
                avisos.append(f"frete junto dos pedidos {juntos_txt} (cotação do {principal}): falta a NF do(s) "
                              f"pedido(s) {', '.join(map(str, sem_nf))} para dividir; espere ou digite")
            else:
                total = float(da_nota["valor"]) + float(extras.get(principal, 0) or 0)
                partes = rateio.calcular_rateio(total, [valor_da_nf[nf] for nf in nfs_grupo])
                valor_frete = float(partes[nfs_grupo.index(int(r.numero))])
                origem = ORIGEM_RATEIO
                txt = f"R$ {total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                avisos.append(f"frete junto dos pedidos {juntos_txt}: {txt} da cotação do {principal}"
                              + (" (com custos adicionais)" if extras.get(principal) else "")
                              + f" dividido pelo valor das NFs {', '.join(map(str, nfs_grupo))}")
                extras_usados.add(principal)
        elif junto and pedido != principal:
            avisos.append(f"pedido {pedido} junto à cotação do pedido {principal}")
        if int(r.numero) in rateados:            # cotação que valeu para mais de uma NF
            valor_frete, rid, _ = rateados[int(r.numero)]
            origem = ORIGEM_RATEIO
            avisos.append(f"frete rateado (rateio nº {rid})")
        elif pedido is None:
            avisos.append("pedido não identificado (CNPJ + valor ou itens): digite na coluna Pedido")
        elif cot is None:
            avisos.append(f"pedido {pedido} sem cotação registrada: digite o frete")
        elif da_nota is None and respostas:
            avisos.append(f"transportadora da NF ({transp_planilha}) não está entre as respostas da cotação: "
                          "digite o frete")
        elif da_nota is None:
            avisos.append(f"cotação do pedido {pedido} sem respostas anotadas: digite o frete")
        if int(r.numero) in manuais:
            avisos.append(f"pedido {pedido} digitado à mão")
        elif int(r.numero) in provaveis:
            avisos.append(aviso_provavel(*provaveis[int(r.numero)]))
        if cot and not junto and cot["volumes"] and pd.notna(r.volumes) and int(cot["volumes"]) != int(r.volumes):
            avisos.append(f"volumes na NF ({int(r.volumes)}) ≠ mensagem do grupo ({int(cot['volumes'])})")
        if pd.notna(r.cce_sequencia):
            avisos.append(f"dados corrigidos pela carta de correção (seq. {int(r.cce_sequencia)})")
        if r.mod_frete not in ("0", "1"):
            avisos.append(f"modalidade de frete {r.mod_frete!r} na NF (não é CIF/FOB)")
        if pedido and not junto and int(pedido) in extras:
            extra = extras[int(pedido)]
            txt = f"R$ {extra:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            if int(pedido) in extras_usados:
                avisos.append(f"custos adicionais do pedido ({txt}) já somados em outra NF dele")
            elif valor_frete is None:
                avisos.append(f"custos adicionais lançados na cotação: {txt} (some ao frete que digitar)")
            else:
                valor_frete = round(float(valor_frete) + extra, 2)
                extras_usados.add(int(pedido))
                avisos.append(f"frete inclui {txt} de custos adicionais da cotação")
        linhas.append({
            "incluir": True,
            "Pedido": pedido,
            "DATA": pd.Timestamp(r.data),
            "CLIENTE": (r.destinatario or "").upper(),
            "CIDADE": (r.cidade_dest or "").upper(),
            "UF": r.uf_dest,
            "CEP": int(r.cep) if r.cep and str(r.cep).isdigit() else None,
            "NF": int(r.numero),
            "VALOR DA NF": float(r.valor_total),
            "QTDE VOLUME": None if pd.isna(r.volumes) else int(r.volumes),
            "VALOR DO FRETE": valor_frete,
            "TRANSPORTADORA": transp_planilha,
            "TIPO FRETE": {"0": "CIF", "1": "FOB"}.get(r.mod_frete, ""),
            "avisos": "; ".join(avisos),
            "frete_sugerido": valor_frete,
            "origem_sugerida": origem,
        })
        if avisos:
            divergencias.append({"NF": int(r.numero), "avisos": "; ".join(avisos)})

    # historico_cotacoes: pedidos cotados cuja NF já saiu; Escolhida = Sim para a
    # transportadora da NF (definido pelo XML/CC-e, decisão do usuário em 09/11)
    hist_linhas = []
    pedido_nf = {ped: nf for nf, ped in vinculo.items()}
    for c in registro.cotacoes(conn_cot):
        pedido = int(c["pedido"])
        if pedido in ja_hist or pedido not in pedido_nf or c.get("cancelada_em") or pedido in juntas:
            continue                # 01/12: pedido juntado a outra cotação não tem histórico próprio
        transp = transp_da_nf.get(pedido_nf[pedido], "")
        for linha in registro.linhas_historico(conn_cot, pedido, escolhida_curta=transp):
            hist_linhas.append({"incluir": True, "NF": pedido_nf[pedido], **linha})

    return pd.DataFrame(linhas), pd.DataFrame(hist_linhas), divergencias


# ---------------------------------------------------------------- cotações sem NF (24/11)
# Pedido do usuário: "identificar quais cotações já finalizadas ainda estão sem faturar, para não esquecer
# nada". Finalizada = nenhuma transportadora aguardando resposta (e não cancelada). Tem NF = vínculo exato
# (CNPJ + valor + data), provável pelos itens, digitado à mão na prévia ou marcado como faturado na página
# Separação de pedidos do analise_faturamento (`pedidos_encerrados` com NF, só leitura).
def pedido_da_nf(conn_fat, conn_cot, nf):
    """26/11 (item 13): (pedido, origem) da NF, na mesma ordem de confiança da prévia: digitado à mão > lido do Protheus >
    regra exata (CNPJ + valor + data) > provável pelos itens. (None, None) se não achar."""
    nf = int(nf)
    manual = registro.vinculos_manuais(conn_cot)
    if nf in manual:
        return int(manual[nf]), "digitado à mão"
    erp = vinculos_protheus(conn_fat, {nf})
    if nf in erp:
        return erp[nf], "lido do Protheus"
    frete = ler_frete_nf(conn_fat)
    linha = frete[frete["numero"].astype(int) == nf]
    if linha.empty:
        return None, None
    exatos = vincular_pedidos(conn_fat, linha)
    if nf in exatos:
        return exatos[nf], "CNPJ + valor + data"
    prov = vincular_pedidos_provaveis(conn_fat, linha, exatos)
    if nf in prov:
        return prov[nf][0], "provável pelos itens"
    return None, None


def nf_do_pedido(conn_fat, conn_cot, pedido):
    """08/12 (usuário, Saídas do dia: "a logística às vezes procura por nota e às vezes por pedido; procurar um para
    identificar o outro"): (nf, origem) do pedido, na mesma ordem de confiança de `pedido_da_nf`: digitado à mão > lido
    do Protheus > marcado como faturado na Separação > regra exata (CNPJ + valor + data) > provável pelos itens.
    (None, None) se o pedido ainda não tem NF."""
    pedido = int(pedido)
    manual = [nf for nf, p in registro.vinculos_manuais(conn_cot).items() if p == pedido]
    if manual:
        return max(manual), "digitado à mão"
    erp = [nf for nf, p in vinculos_protheus(conn_fat).items() if p == pedido]
    if erp:
        return max(erp), "lido do Protheus"
    if conn_fat.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_encerrados'").fetchone():
        r = conn_fat.execute("SELECT nf FROM pedidos_encerrados WHERE numero = ? AND desfeito_em IS NULL AND nf IS NOT NULL "
                             "ORDER BY id DESC LIMIT 1", (pedido,)).fetchone()
        if r:
            return int(r[0]), "marcado como faturado"
    cab = conn_fat.execute("""SELECT cnpj_cliente, data FROM pedidos_pdf p WHERE numero = ? AND erro IS NULL
                              AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
                           (pedido,)).fetchone()
    if not cab or not cab[0]:
        return None, None
    frete = ler_frete_nf(conn_fat)
    nfs = frete[(frete["documento_destinatario"] == cab[0]) & (frete["status"] == "AUTORIZADA")
                & (frete["data"].str[:10] >= str(cab[1] or "")[:10])]
    if nfs.empty:
        return None, None
    exatos = vincular_pedidos(conn_fat, nfs)
    achou = [nf for nf, p in exatos.items() if p == pedido]
    if achou:
        return max(achou), "CNPJ + valor + data"
    prov = [nf for nf, (p, *_r) in vincular_pedidos_provaveis(conn_fat, nfs, exatos).items() if p == pedido]
    if prov:
        return max(prov), "provável pelos itens"
    return None, None


def identificar_numero(conn_fat, conn_cot, numero):
    """08/12: o número digitado é NF, pedido ou os dois? Lista de dicts {nf, pedido, origem, achado_como}
    ("nf" ou "pedido"); NF primeiro. Número que não é NF da matriz nem pedido conhecido: lista vazia."""
    n = int(numero)
    saida = []
    eh_nf = conn_fat.execute("SELECT 1 FROM v_frete_nf WHERE CAST(numero AS INTEGER) = ? LIMIT 1", (n,)).fetchone()
    if eh_nf:
        p, origem = pedido_da_nf(conn_fat, conn_cot, n)
        saida.append({"nf": n, "pedido": p, "origem": origem, "achado_como": "nf"})
    eh_pedido = conn_fat.execute("SELECT 1 FROM pedidos_pdf WHERE numero = ? LIMIT 1", (n,)).fetchone()
    if eh_pedido:
        nf, origem = nf_do_pedido(conn_fat, conn_cot, n)
        saida.append({"nf": nf, "pedido": n, "origem": origem, "achado_como": "pedido"})
    return saida


def texto_identificacao(achados):
    """'NF 281618 = pedido 369252 (lido do Protheus)' / 'Pedido 369252 = NF 281618 (...)' / '... ainda sem NF'."""
    linhas = []
    for a in achados:
        if a["achado_como"] == "nf":
            linhas.append(f"NF {a['nf']} = pedido **{a['pedido']}** ({a['origem']})" if a["pedido"]
                          else f"NF {a['nf']}: pedido não identificado")
        else:
            linhas.append(f"Pedido {a['pedido']} = NF **{a['nf']}** ({a['origem']})" if a["nf"]
                          else f"Pedido {a['pedido']}: ainda sem NF")
    return linhas


def pedidos_com_nf(conn_fat, conn_cot, desde):
    """Pedidos que já têm NF autorizada da matriz emitida a partir de `desde` (date ou 'AAAA-MM-DD')."""
    frete = ler_frete_nf(conn_fat)
    nfs = frete[(frete["status"] == "AUTORIZADA") & (frete["data"].str[:10] >= str(desde)[:10])]
    pedidos = set()
    if not nfs.empty:
        exatos = vincular_pedidos(conn_fat, nfs)
        pedidos |= set(exatos.values())
        pedidos |= {p for p, _ in vincular_pedidos_provaveis(conn_fat, nfs, exatos).values()}
    pedidos |= {int(p) for p in registro.vinculos_manuais(conn_cot).values()}
    if not nfs.empty:
        pedidos |= set(vinculos_protheus(conn_fat, set(nfs["numero"].astype(int))).values())
    if conn_fat.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_encerrados'").fetchone():
        pedidos |= {int(r[0]) for r in conn_fat.execute(
            "SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL AND nf IS NOT NULL")}
    return pedidos


def cotacoes_sem_nf(cotacoes, com_nf, hoje=None):
    """Cotações finalizadas (ninguém aguardando, não canceladas) cujo pedido ainda não tem NF.
    Devolve DataFrame com pedido, cidade, uf, cotada_em, dias (corridos desde a cotação), responderam."""
    hoje = hoje or date.today()
    linhas = []
    for c in cotacoes:
        if c.get("cancelada_em") or (c.get("aguardando") or 0) > 0 or int(c["pedido"]) in com_nf:
            continue
        criada = pd.Timestamp(c["criada_em"]).date()
        linhas.append({"pedido": int(c["pedido"]), "cidade": c.get("cidade"), "uf": c.get("uf"),
                       "cotada_em": criada, "dias": (hoje - criada).days,
                       "responderam": int(c.get("responderam") or 0), "pedidas": int(c.get("pedidas") or 0)})
    return pd.DataFrame(linhas, columns=["pedido", "cidade", "uf", "cotada_em", "dias", "responderam", "pedidas"])         .sort_values("cotada_em").reset_index(drop=True)
