"""Análise e sugestões nos relatórios (26/11, pedido do usuário: "sugestões de melhora, ou identificação de erros, como um
analista de dados faria").

Regras simples e explicáveis, calculadas em cima das tabelas que o próprio relatório já montou (nada novo é lido do
banco). Cada item é uma frase curta com o que foi visto e o que fazer. Os limites (20%, 3x a mediana...) são pontos de
partida de mercado, ajustáveis aqui; não são regra de negócio da empresa.
"""
import pandas as pd

# limites (ajustáveis)
CLIENTE_DEPENDENCIA_PCT = 20      # um cliente com mais que isso do faturamento = dependência
TOP5_CONCENTRACAO_PCT = 50
QUEDA_ALERTA_PCT = -10
DESCONTO_ALERTA_PCT = 5
FRETE_SOBRE_FAT_ALERTA_PCT = 5
FORA_DA_CURVA = 3                 # valor maior que 3x a mediana = provável erro de digitação ou caso especial
SEPARACAO_LONGA_MIN = 8 * 60      # separação de mais de 8 h = provável lançamento errado (início num dia, fim no outro)


def _tabela(rel, nome):
    for t in rel.tabelas:
        if t.nome == nome:
            return t.df
    return None


def _kpi(rel, rotulo):
    for r, valor, _tipo, detalhe in rel.kpis:
        if r == rotulo:
            return valor, detalhe
    return None, None


def _moeda(v):
    return ("R$ " + f"{float(v):,.2f}").replace(",", "X").replace(".", ",").replace("X", ".")


def _p(v):
    return f"{float(v):.1f}".replace(".", ",")


def _mes_corrente_incompleto(mensal, hoje=None):
    if mensal is None or mensal.empty:
        return False
    hoje = pd.Timestamp(hoje or pd.Timestamp.today().normalize())
    return str(mensal["Mês"].iloc[-1]) == f"{hoje:%m/%Y}" and hoje.day < 28


# ---------------------------------------------------------------- vendas
def vendas(rel, hoje=None):
    a = []
    cli = _tabela(rel, "Top clientes")
    if cli is not None and not cli.empty:
        top = cli.iloc[0]
        if top["% do total"] >= CLIENTE_DEPENDENCIA_PCT:
            a.append(f"Dependência de cliente: {top['Cliente']} responde por {_p(top['% do total'])}% do faturamento. "
                     "Se ele atrasar ou parar de comprar, o mês sente; vale acompanhar de perto e diversificar.")
        if len(cli) >= 5 and cli["% do total"].head(5).sum() >= TOP5_CONCENTRACAO_PCT:
            a.append(f"Os 5 maiores clientes somam {_p(cli['% do total'].head(5).sum())}% do faturamento "
                     "(concentração alta).")
        uma = int((cli["Notas"] == 1).sum())
        if len(cli) >= 10 and uma / len(cli) >= 0.5:
            a.append(f"{uma} de {len(cli)} clientes compraram uma vez só no período: oportunidade de recompra "
                     "(lista em Top clientes, coluna Notas = 1).")
        if (cli["Cliente"] == "N/I").any():
            a.append("Há notas sem o nome do cliente (N/I): conferir o cadastro no XML.")
    valor, detalhe = _kpi(rel, "Faturamento (valor cobrado)")
    if detalhe and "vs período anterior" in str(detalhe):
        try:
            var = float(str(detalhe).split("%")[0].replace("+", "").replace(",", "."))
            if var <= QUEDA_ALERTA_PCT:
                a.append(f"Faturamento {_p(abs(var))}% abaixo do período anterior equivalente: ver se é sazonal, "
                         "pedido atrasado ou cliente grande que não comprou (compare a tabela Top clientes dos dois "
                         "períodos).")
        except ValueError:
            pass
    desc, det_desc = _kpi(rel, "Descontos")
    bruto, _ = _kpi(rel, "Valor bruto")
    if desc and bruto and desc / bruto * 100 >= DESCONTO_ALERTA_PCT:
        a.append(f"Descontos de {_p(desc / bruto * 100)}% do valor bruto: conferir se seguem a política comercial.")
    prod = _tabela(rel, "Top produtos")
    if prod is not None and len(prod) >= 10:
        acum = prod["Faturamento"].cumsum() / prod["Faturamento"].sum() * 100
        n80 = int((acum < 80).sum()) + 1
        a.append(f"Curva ABC: {n80} de {len(prod)} produtos ({_p(n80 / len(prod) * 100)}%) fazem 80% do "
                 "faturamento. São os que não podem faltar no estoque.")
    if _mes_corrente_incompleto(_tabela(rel, "Evolução mensal"), hoje):
        a.append("O último mês ainda não terminou: compare com o mesmo número de dias do mês anterior, não com o mês "
                 "fechado.")
    return a


# ---------------------------------------------------------------- fretes
def fretes(rel, hoje=None):
    a = []
    pct, _ = _kpi(rel, "Frete / Faturamento")
    if pct is not None and pct >= FRETE_SOBRE_FAT_ALERTA_PCT:
        a.append(f"Frete em {_p(pct)}% do faturamento: acima de {FRETE_SOBRE_FAT_ALERTA_PCT}%. Vale renegociar com as "
                 "transportadoras mais usadas ou juntar entregas da mesma região.")
    tr = _tabela(rel, "Por transportadora")
    if tr is not None and not tr.empty:
        if tr["% do frete"].iloc[0] >= 50 and len(tr) > 1:
            a.append(f"{tr['Transportadora'].iloc[0]} leva {_p(tr['% do frete'].iloc[0])}% do frete: boa posição "
                     "para negociar desconto por volume.")
        cc = tr.dropna(subset=["Custo/caixa"])
        cc = cc[cc["NFs"] >= 3]
        if len(cc) >= 2:
            med = cc["Custo/caixa"].median()
            caras = cc[cc["Custo/caixa"] >= 1.5 * med]
            for _, r in caras.iterrows():
                a.append(f"{r['Transportadora']}: custo por caixa de {_moeda(r['Custo/caixa'])}, "
                         f"{_p(r['Custo/caixa'] / med)}x a mediana das transportadoras ({_moeda(med)}). "
                         "Conferir se as cotações dela ainda compensam.")
    det = _tabela(rel, "Detalhe")
    if det is not None and not det.empty:
        v = pd.to_numeric(det["VALOR DO FRETE"], errors="coerce")
        sem = int((v.isna() | (v <= 0)).sum())
        if sem:
            a.append(f"{sem} lançamento(s) sem valor de frete na planilha: completar para o custo não sair menor do "
                     "que é.")
        pos = v[v > 0]
        if len(pos) >= 10:
            med = pos.median()
            fora = det[v >= FORA_DA_CURVA * med]
            if not fora.empty:
                nfs = ", ".join(str(x) for x in fora["NF"].head(8)) if "NF" in fora.columns else ""
                a.append(f"{len(fora)} frete(s) acima de {FORA_DA_CURVA}x o frete típico ({_moeda(med)})"
                         + (f": NF {nfs}" if nfs else "")
                         + ". Pode ser carga grande ou erro de digitação (vírgula, zero a mais): conferir.")
        vol = pd.to_numeric(det["VOLUME DO FRETE"], errors="coerce")
        sem_vol = int((vol.isna() | (vol <= 0)).sum())
        if sem_vol:
            a.append(f"{sem_vol} lançamento(s) sem volume: o custo por caixa fica distorcido.")
    if _mes_corrente_incompleto(_tabela(rel, "Evolução mensal"), hoje):
        a.append("O último mês ainda não terminou: os fretes dele podem ainda não estar todos lançados.")
    return a


# ---------------------------------------------------------------- logística
def logistica(rel, separacao=None, entregas=None):
    """`separacao` e `entregas`: as tabelas de trabalho do relatório (antes de renomear as colunas)."""
    a = []
    s = separacao if separacao is not None else pd.DataFrame()
    e = entregas if entregas is not None else pd.DataFrame()
    if not s.empty:
        m = pd.to_numeric(s["minutos_separacao"], errors="coerce")
        longos = s[m > SEPARACAO_LONGA_MIN]
        if not longos.empty:
            a.append(f"{len(longos)} separação(ões) com mais de {SEPARACAO_LONGA_MIN // 60} h (pedido "
                     + ", ".join(str(int(x)) for x in longos["pedido"].head(8))
                     + "): provável início num dia e término no outro. Corrigir o lançamento deixa o tempo real.")
        neg = s[m < 0]
        if not neg.empty:
            a.append(f"{len(neg)} separação(ões) com término antes do início: lançamento errado.")
        med = m[(m > 0) & (m <= SEPARACAO_LONGA_MIN)].median()
        if pd.notna(med) and med > 0:
            lentos = s[(m > FORA_DA_CURVA * med) & (m <= SEPARACAO_LONGA_MIN)]
            if len(lentos) >= 2:
                a.append(f"{len(lentos)} pedido(s) levaram mais de {FORA_DA_CURVA}x o tempo típico de separação "
                         f"({_p(med)} min). Ver se eram pedidos grandes ou se faltou produto.")
        sem_nome = int((s["conferiu"] == "(sem nome)").sum())
        if sem_nome:
            a.append(f"{sem_nome} pedido(s) sem o nome de quem conferiu: sem isso não dá para medir a produtividade "
                     "de cada pessoa.")
        a_def = int((s["transporte"] == "A DEFINIR").sum())
        if a_def:
            a.append(f"{a_def} pedido(s) com transporte \"A DEFINIR\": atualizar (dá para trocar no Faturar ou na "
                     "Separação) para o relatório separar nosso carro e transportadora.")
        h = pd.to_numeric(s.get("horas_ate_nf", pd.Series(dtype=float)), errors="coerce")
        if h.notna().sum() >= 5 and h.median() > 24:
            a.append(f"Da liberação até a NF a mediana passa de 24 h ({_p(h.median())} h): o gargalo está no "
                     "faturamento, não na separação.")
        if "dia" in s.columns and s["dia"].nunique() >= 5:
            por_dia = s.groupby("dia").size()
            a.append(f"Média de {_p(por_dia.mean())} pedido(s) liberado(s) por dia (pico de {int(por_dia.max())} em "
                     f"{pd.Timestamp(por_dia.idxmax()):%d/%m}). Use para dimensionar a equipe nos dias cheios.")
    if not e.empty:
        nc = e[e["transportadora"] == "NOSSO CARRO"]
        if not nc.empty:
            roms = nc.drop_duplicates("romaneio")
            sem_saida = roms[roms["saiu_em"].isna()]
            if not sem_saida.empty:
                a.append(f"{len(sem_saida)} romaneio(s) do nosso carro sem a saída registrada (nº "
                         + ", ".join(str(int(x)) for x in sem_saida["romaneio"].head(8))
                         + "): registrar em Saídas do dia.")
            sem_ret = roms[roms["saiu_em"].notna() & roms["retornou_em"].isna()]
            if not sem_ret.empty:
                a.append(f"{len(sem_ret)} romaneio(s) do nosso carro saíram e não têm o retorno registrado: sem ele "
                         "não dá para medir o tempo na rua.")
            sem_mot = int(roms["motorista"].isna().sum())
            if sem_mot:
                a.append(f"{sem_mot} romaneio(s) do nosso carro sem motorista informado.")
        ne = int(e["nao_entregue"].sum())
        if ne and len(e):
            a.append(f"{ne} de {len(e)} NF(s) voltaram sem entregar ({_p(ne / len(e) * 100)}%). Ver os motivos na "
                     "aba Entregas: endereço e cliente fechado costumam ser evitáveis com contato antes.")
        aguard = int((e["canhoto"] == "aguardando").sum())
        if aguard:
            a.append(f"{aguard} NF(s) de romaneio ainda sem canhoto: cobrar a foto do motorista/transportadora.")
    return a
