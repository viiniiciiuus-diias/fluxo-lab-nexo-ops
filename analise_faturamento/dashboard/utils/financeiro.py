"""Painel financeiro, fase 1 (02/12/2026, plano aprovado pelo usuário): atrasos, à vista e LINK PGTO.

Tudo aqui é LEITURA das planilhas do financeiro (nunca grava nelas). Cada planilha é copiada para
`data/cache/financeiro/` quando muda na rede e lida da cópia: não trava o arquivo de quem está com ele aberto e
continua funcionando (com aviso) se a rede cair.

Fontes (base `demo_dados/rede/<ano>`):
- `COBRANÇA\\COBRANÇA DIÁRIA\\COBRANÇA DIÁRIA <MÊS> <ANO>.xlsx`: uma aba por dia com os títulos VENCIDOS que o financeiro
  cobra (vale a última aba de verdade: em 02/12 as abas 19 a 30 de novembro eram cópias de outubro).
- `COBRANÇA\\COBRANÇA DIÁRIA\\TÍTULOS VENCIDOS E PROTESTADOS ...xlsx`, aba COBRANCA DIARIA BANCO ATIVO: onde a cobrança
  diária passou a ser feita depois de 17/11. Usuário (02/12): vale a lista MAIS ATUALIZADA das duas
  (`escolher_lista`). A aba PROTESTADO fica para a fase 2.
- `CONTAS A RECEBER\\TÍTULOS LIQUIDADOS <ANO>.xlsx`: baixas (o "pago" até chegar o arquivo do banco).
- `CONTAS A RECEBER\\Entradas a vista BANCO <ANO>.xlsx`: pagamentos à vista, uma aba por mês.
- `CONTAS A RECEBER\\Pagamentos Via Link Cartão.xlsx` (Rede, uma aba por mês) e `...Link Cielo.xlsx`.

Regras do usuário (02/12): à vista e LINK PGTO só são liberados depois de pagos; NF sem pagamento lançado depois de
1 dia útil = aviso para conferência. Encargos só informativos: multa 2% + juros 1% ao mês pro rata dia (a aba
CALCULO ENCARGOS usa 0,033% ao dia). Contas 072 e 062 = NEXO OPS, 998 = FILIAL - CENTRO (filial oculta por padrão).
Liquidados: L = liquidado, B = baixado, LC = liquidado em cartório. Exemplar (cliente com acordo) fica numa linha
separada. Nas telas, sem nomes de pessoas do financeiro: o nome vira a função (lista local em
`config/nomes_financeiro.txt`, fora do Git, uma linha "NOME=FUNÇÃO").
"""

import functools
import os
import re
import shutil
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .paths import DATA_DIR, PROJECT_ROOT, pasta_cobranca, pasta_contas_receber

PASTA_CACHE_FIN = DATA_DIR / "cache" / "financeiro"

MESES = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO",
         "NOVEMBRO", "DEZEMBRO"]

CONTAS = {"72": "NEXO OPS", "62": "NEXO OPS", "998": "FILIAL - CENTRO",
          "NX": "NEXO OPS"}   # "NX": liquidados com o texto "NEXO OPS SUPLEMENTOS" (sem número)
CONTA_FILIAL = "998"

MULTA = 0.02                  # multa de 2% (aba CALCULO ENCARGOS)
JUROS_MES = 0.01              # juros de 1% ao mês, pro rata dia (mês de 30 dias)
TOLERANCIA_DIAS_UTEIS = 1     # à vista/link: NF sem pagamento lançado depois disto = aviso (usuário, 02/12)
FAIXAS = [(1, 15, "1 a 15 dias"), (16, 30, "16 a 30 dias"), (31, 60, "31 a 60 dias"), (61, 90, "61 a 90 dias"),
          (91, None, "mais de 90 dias")]
ORDEM_FAIXAS = [f[2] for f in FAIXAS]
CARTORIO = ("TIT CARTORIO", "ORD PROTESTO", "PROTESTADO")   # observação = título em cartório ou protestado
FOLGA_COMPENSACAO = 5         # conferência: vencido há mais de 5 dias (baixa do banco leva alguns dias)
FOLGA_VENCIMENTO = 10         # conferência: baixa da planilha casa com a parcela do XML até 10 dias de diferença

# Nomes de pessoas do financeiro no texto da planilha viram a função (usuário, 02/12: telas sem nomes). Os nomes ficam
# num arquivo local, fora do Git (`config/nomes_financeiro.txt`: uma linha "NOME=FUNÇÃO", # = comentário).
ARQUIVO_NOMES = PROJECT_ROOT / "config" / "nomes_financeiro.txt"


def ler_funcoes(caminho=ARQUIVO_NOMES):
    """[(padrão, função)] do arquivo local; sem o arquivo: [] (os nomes aparecem como estão na planilha)."""
    try:
        linhas = Path(caminho).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    r = []
    for linha in linhas:
        linha = linha.split("#")[0].strip()
        if "=" in linha:
            nome, funcao = (x.strip().upper() for x in linha.split("=", 1))
            if nome and funcao:
                r.append((rf"\b{re.escape(nome)}\b", funcao))
    return r


_FUNCOES = ler_funcoes()
_ERROS_DIGITACAO = [(r"\bAGURDANDO\b", "AGUARDANDO")]


# ---------------------------------------------------------------- utilidades
def sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(c))


def cabecalho(texto):
    """'\\xa0Seu\\xa0Número' -> 'SEU NUMERO' (sem acento, maiúsculas, espaços simples)."""
    return _cabecalho(str(texto or ""))


@functools.lru_cache(maxsize=200_000)
def _cabecalho(texto):
    # 03/12 (velocidade): o mesmo texto (documento, status) chega milhares de vezes por abertura da página Financeiro
    # (132 mil chamadas, ~7 s): a resposta de cada texto fica guardada na memória.
    return re.sub(r"\s+", " ", sem_acento(texto.replace("\xa0", " "))).strip().upper()


def texto_limpo(valor):
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    return re.sub(r"\s+", " ", str(valor).replace("\xa0", " ")).strip()


def status_sem_nomes(texto):
    t = texto_limpo(texto).upper()
    for padrao, troca in _ERROS_DIGITACAO + _FUNCOES:
        t = re.sub(padrao, troca, t)
    return t


def para_data(valor):
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*$", str(valor))
    if m:
        d, mth, a = (int(x) for x in m.groups())
        try:
            return date(a + 2000 if a < 100 else a, mth, d)
        except ValueError:
            return None
    return None


def para_valor(valor):
    if valor is None or isinstance(valor, (date, datetime)):
        return None
    if isinstance(valor, (int, float)):
        return None if pd.isna(valor) else float(valor)
    t = str(valor).strip().replace("R$", "").replace(" ", "")
    if re.fullmatch(r"-?[\d.]*,\d+", t):
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def conta_normalizada(valor):
    """'CONTA 072' / 72 / '62' -> '72' / '62'; 'NEXO OPS FILIAL - CENTRO' -> '998'; 'NEXO OPS SUPLEMENTOS' (e '... 2')
    -> 'NX'; texto sem número -> ''."""
    t = cabecalho(valor)
    if not t:
        return ""
    if "FILIAL" in t or "GLC" in t:
        return CONTA_FILIAL
    if t.startswith("NEXO OPS"):
        return "NX"
    m = re.search(r"\d+", t)
    return str(int(m.group())) if m else ""


def nome_conta(conta):
    return CONTAS.get(str(conta or ""), "não informada" if not conta else f"conta {conta}")


def faixa_atraso(dias):
    if dias is None or pd.isna(dias) or dias < 1:
        return "a vencer"
    for ini, fim, nome in FAIXAS:
        if dias >= ini and (fim is None or dias <= fim):
            return nome
    return FAIXAS[-1][2]


def encargos(valor, dias):
    """(multa, juros, total) informativos: multa 2% + juros 1% ao mês pro rata dia. Sem atraso: sem encargos."""
    valor = float(valor or 0)
    if not dias or dias < 1:
        return 0.0, 0.0, round(valor, 2)
    multa = round(valor * MULTA, 2)
    juros = round(valor * JUROS_MES / 30 * dias, 2)
    return multa, juros, round(valor + multa + juros, 2)


def nfs_do_documento(texto):
    """Números de NF da matriz num "Seu Número"/NFE das planilhas.

    '0002815230' (CNAB: NF com 9 dígitos + 1) -> [281523]; '2786361' (NF + parcela) -> [278636]; '281523' -> [281523];
    '271910911E' (duas NFs) -> [271910, 271911]; '207713 714' / '270450/452' / '262597-600' -> [207713, 207714] ...;
    '000280101E' -> [280101]. Texto (PEDIDOCX, NEGOC EVO) ou número curto da filial -> [].
    """
    s = cabecalho(texto)
    s = re.sub(r"[\s-]*[A-Z]+$", "", s).strip()      # letra no fim (E = ?) não é parte do número
    if re.fullmatch(r"\d{10}", s):
        return [int(s[:9])]
    if re.fullmatch(r"\d{9}", s):
        return [int(s)] if s.startswith("0") else [int(s[:6]), int(s[:3] + s[6:])]
    if re.fullmatch(r"\d{7}", s):
        return [int(s[:6])]
    if re.fullmatch(r"\d{6}", s):
        return [int(s)]
    m = re.fullmatch(r"(\d{6})\s*[ /-]\s*(\d{1,3})", s)
    if m:
        p, suf = m.groups()
        return [int(p), int(p[: 6 - len(suf)] + suf)]
    return []


def numero_pedido(valor):
    """Pedido de uma célula: 402433 -> 402433; 'PEDIDO 4024330' / texto com mais de um número -> None."""
    if isinstance(valor, (int, float)) and not pd.isna(valor):
        return int(valor)
    nums = re.findall(r"\d{5,7}", texto_limpo(valor))
    return int(nums[0]) if len(nums) == 1 else None


# ---------------------------------------------------------------- cópia local das planilhas
def copia_local(arquivo, pasta_cache=None):
    """Copia `arquivo` da rede para o cache quando é mais novo e devolve (caminho para ler, origem, modificado_em).
    Rede fora: usa a cópia (origem 'cópia local'). Nem rede nem cópia: (None, 'indisponível', None)."""
    pasta_cache = Path(pasta_cache or PASTA_CACHE_FIN)
    arquivo = Path(arquivo)
    destino = pasta_cache / arquivo.name
    try:
        st_rede = arquivo.stat()
        if not destino.exists() or destino.stat().st_mtime < st_rede.st_mtime:
            pasta_cache.mkdir(parents=True, exist_ok=True)
            temporario = destino.with_suffix(destino.suffix + ".tmp")
            shutil.copy2(arquivo, temporario)
            os.replace(temporario, destino)
        return destino, "rede", datetime.fromtimestamp(st_rede.st_mtime)
    except OSError:
        if destino.exists():
            return destino, "cópia local", datetime.fromtimestamp(destino.stat().st_mtime)
        return None, "indisponível", None


def _arquivos(pasta, padrao):
    try:
        return [p for p in Path(pasta).glob(padrao) if not p.name.startswith("~$")]
    except OSError:
        return []


def _mes_do_nome(nome):
    """'COBRANÇA DIÁRIA NOVEMBRO 2026.xlsx' -> (2026, 11)."""
    t = cabecalho(Path(nome).stem)
    ano = re.search(r"(20\d{2})", t)
    for i, mes in enumerate(MESES, 1):
        if re.search(rf"\b{mes}\b", t):
            return (int(ano.group()) if ano else 0, i)
    return None


def localizar_cobranca(hoje=None, pasta=None):
    """Arquivo COBRANÇA DIÁRIA do mês mais recente (procura na pasta do ano e, em janeiro, na do ano anterior).
    Devolve (caminho para ler, origem, modificado_em, nome) ou (None, 'indisponível', None, None)."""
    hoje = hoje or date.today()
    pastas = [Path(pasta)] if pasta else [pasta_cobranca(hoje.year)] + (
        [pasta_cobranca(hoje.year - 1)] if hoje.month == 1 else [])
    candidatos = []
    for p in pastas:
        for arq in _arquivos(p, "COBRAN*DI*RIA*.xlsx"):
            mes = _mes_do_nome(arq.name)
            if mes:
                candidatos.append((mes, arq))
    if candidatos:
        _, arq = max(candidatos, key=lambda x: x[0])
        caminho, origem, mod = copia_local(arq)
        return caminho, origem, mod, arq.name
    # rede fora: a cópia local mais recente
    locais = [(m, a) for a in _arquivos(PASTA_CACHE_FIN, "COBRAN*DI*RIA*.xlsx") if (m := _mes_do_nome(a.name))]
    if locais:
        _, arq = max(locais, key=lambda x: x[0])
        return arq, "cópia local", datetime.fromtimestamp(arq.stat().st_mtime), arq.name
    return None, "indisponível", None, None


def localizar_protestados(hoje=None):
    """TÍTULOS VENCIDOS E PROTESTADOS (pasta COBRANÇA DIÁRIA). Mesmo retorno de localizar_cobranca."""
    hoje = hoje or date.today()
    return localizar_contas_receber("T*TULOS VENCIDOS E PROTESTADOS*.xlsx", hoje, pasta_cobranca(hoje.year))


def localizar_contas_receber(padrao, hoje=None, pasta=None):
    """Arquivo de CONTAS A RECEBER pelo padrão (ex.: 'T*TULOS LIQUIDADOS*.xlsx'); o mais novo. Mesmo retorno."""
    hoje = hoje or date.today()
    arqs = _arquivos(Path(pasta) if pasta else pasta_contas_receber(hoje.year), padrao)
    if arqs:
        arq = max(arqs, key=lambda p: p.stat().st_mtime)
        caminho, origem, mod = copia_local(arq)
        return caminho, origem, mod, arq.name
    locais = _arquivos(PASTA_CACHE_FIN, padrao)
    if locais:
        arq = max(locais, key=lambda p: p.stat().st_mtime)
        return arq, "cópia local", datetime.fromtimestamp(arq.stat().st_mtime), arq.name
    return None, "indisponível", None, None


# ---------------------------------------------------------------- leitura das planilhas
def _abrir(caminho):
    from openpyxl import load_workbook
    return load_workbook(caminho, read_only=True, data_only=True)


def _linhas_com_cabecalho(ws, obrigatorias, max_vazias=200):
    """(cabeçalho normalizado, linhas) da aba: o cabeçalho é a 1ª linha que tem todas as `obrigatorias`.
    Para depois de `max_vazias` linhas vazias seguidas (a planilha de liquidados tem 1 milhão de linhas formatadas)."""
    cab, linhas, vazias = None, [], 0
    for r in ws.iter_rows(values_only=True):
        if cab is None:
            nomes = [cabecalho(v) for v in r]
            if all(any(o == n or n.startswith(o) for n in nomes) for o in obrigatorias):
                cab = nomes
            continue
        if not any(v is not None and str(v).strip() for v in r):
            vazias += 1
            if vazias > max_vazias:
                break
            continue
        vazias = 0
        linhas.append(r)
    return cab, linhas


def _col(cab, *nomes):
    """Índice da 1ª coluna cujo nome é um dos `nomes` (ou começa com ele)."""
    for nome in nomes:
        for i, n in enumerate(cab):
            if n == nome:
                return i
    for nome in nomes:
        for i, n in enumerate(cab):
            if n.startswith(nome):
                return i
    return None


def _v(r, i):
    return r[i] if i is not None and i < len(r) else None


def dia_da_aba(nome):
    """'30' -> 30; '04-05' -> 5 (a aba vale para o último dia do nome); 'CALCULO ENCARGOS' -> None."""
    nums = re.findall(r"\d{1,2}", str(nome))
    return int(nums[-1]) if nums and re.fullmatch(r"[\d\s\-_e,]+", str(nome)) else None


COLS_COBRANCA = ["cliente", "vencimento", "valor", "seu_numero", "nf", "observacao", "representante", "situacao",
                 "conta"]


ABA_BANCO_ATIVO = "BANCO ATIVO"    # aba "COBRANCA DIARIA BANCO ATIVO" da TÍTULOS VENCIDOS E PROTESTADOS
DIAS_ABA_ATRASADA = 7              # aba do dia cujo vencimento mais novo é 7+ dias mais velho que ela = cópia antiga


def _ler_aba_cobranca(ws):
    """Títulos de uma aba no formato da cobrança diária (Pagador, Vencimento, Valor, Seu Número, Observação,
    Representante, Retorno / Status, Conta). Colunas COLS_COBRANCA."""
    cab, linhas = _linhas_com_cabecalho(ws, ["VENCIMENTO", "VALOR"])
    if cab is None:
        return pd.DataFrame(columns=COLS_COBRANCA)
    i = {"cliente": _col(cab, "PAGADOR", "CLIENTE"), "venc": _col(cab, "VENCIMENTO"),
         "valor": _col(cab, "VALOR(R$)", "VALOR"), "sn": _col(cab, "SEU NUMERO", "NFE", "NF"),
         "obs": _col(cab, "OBSERVACAO"), "rep": _col(cab, "REPRESENTANTE"),
         "sit": _col(cab, "RETORNO / STATUS", "RETORNO", "STATUS"), "conta": _col(cab, "CONTA")}
    dados = []
    for r in linhas:
        venc, valor = para_data(_v(r, i["venc"])), para_valor(_v(r, i["valor"]))
        if venc is None or valor is None:
            continue          # linha de total ou anotação solta
        sn = texto_limpo(_v(r, i["sn"]))
        nfs = nfs_do_documento(sn)
        dados.append({
            "cliente": texto_limpo(_v(r, i["cliente"])).upper(), "vencimento": venc, "valor": valor,
            "seu_numero": sn, "nf": nfs[0] if nfs else None,
            "observacao": cabecalho(_v(r, i["obs"])), "representante": texto_limpo(_v(r, i["rep"])).upper(),
            "situacao": status_sem_nomes(_v(r, i["sit"])), "conta": conta_normalizada(_v(r, i["conta"]))})
    df = pd.DataFrame(dados, columns=COLS_COBRANCA)
    df["nf"] = df["nf"].astype("Int64")
    return df


def ler_cobranca(caminho, nome_arquivo=None):
    """(data da aba, DataFrame) da aba do dia mais recente DE VERDADE da COBRANÇA DIÁRIA do mês.

    Visto em 02/12: o arquivo de novembro tem abas de 19 a 30 que são cópias idênticas das de outubro (o vencimento
    mais novo delas é de outubro). Aba cujo vencimento mais novo é `DIAS_ABA_ATRASADA`+ dias mais velho que o dia
    dela é ignorada. Colunas: cliente, vencimento (date), valor, seu_numero, nf (Int64, 1ª NF do Seu Número),
    observacao (VENCIDO, TIT CARTORIO...), representante, situacao ("Retorno / Status", sem nomes de pessoas),
    conta ('72', '62', '998')."""
    wb = _abrir(caminho)
    try:
        ano, mes = _mes_do_nome(nome_arquivo or Path(caminho).name) or (date.today().year, date.today().month)
        abas = []
        for ws in wb.worksheets:
            dia = dia_da_aba(ws.title)
            if not dia:
                continue
            try:
                abas.append((date(ano, mes, dia), ws))
            except ValueError:
                continue
        for data_aba, ws in sorted(abas, key=lambda x: x[0], reverse=True):
            df = _ler_aba_cobranca(ws)
            if df.empty:
                continue
            if max(df["vencimento"]) < data_aba - timedelta(days=DIAS_ABA_ATRASADA):
                continue              # cópia de outro mês
            return data_aba, df
        return None, pd.DataFrame(columns=COLS_COBRANCA)
    finally:
        wb.close()


def ler_banco_ativo(caminho):
    """Aba "COBRANCA DIARIA BANCO ATIVO" da TÍTULOS VENCIDOS E PROTESTADOS (onde a cobrança diária passou a ser feita
    depois de 17/11). DataFrame COLS_COBRANCA (vazio se a aba não existir)."""
    wb = _abrir(caminho)
    try:
        for ws in wb.worksheets:
            if ABA_BANCO_ATIVO in cabecalho(ws.title):
                return _ler_aba_cobranca(ws)
        return pd.DataFrame(columns=COLS_COBRANCA)
    finally:
        wb.close()


def ler_protestados(caminho):
    """Aba PROTESTADO da TÍTULOS VENCIDOS E PROTESTADOS (Pagador, Vencimento, Valor, ..., Nfe, Observação, Status,
    Representante). Na fase 1 serve só para tirar da lista de conferência os títulos que já estão em cartório,
    protestados ou com o advogado (a aba Protestos e jurídico é da fase 2). Colunas COLS_COBRANCA."""
    wb = _abrir(caminho)
    try:
        for ws in wb.worksheets:
            if cabecalho(ws.title).startswith("PROTESTADO"):
                return _ler_aba_cobranca(ws)
        return pd.DataFrame(columns=COLS_COBRANCA)
    finally:
        wb.close()


def escolher_lista(opcoes):
    """Decisão do usuário (02/12): vale a lista de atrasos MAIS ATUALIZADA. `opcoes`: [(rotulo, data_ref, df)].
    Mais atualizada = vencimento mais novo da lista (é o que a cobrança acrescenta todo dia); empate: a data_ref.
    Devolve (rotulo, data_ref, df) ou (None, None, DataFrame vazio)."""
    validas = [(r, d, df) for r, d, df in opcoes if df is not None and not df.empty]
    if not validas:
        return None, None, pd.DataFrame(columns=COLS_COBRANCA)
    return max(validas, key=lambda o: (max(o[2]["vencimento"]), o[1] or date.min))


def _situacao_liquidado(valor):
    t = cabecalho(valor)
    return {"L": "Liquidado", "LIQUIDADO": "Liquidado", "B": "Baixado", "BAIXADO": "Baixado",
            "LC": "Liquidado em cartório", "RECEBIDO": "Liquidado"}.get(t, t.capitalize() if t else "")


COLS_LIQUIDADOS = ["cliente", "vencimento", "baixa", "valor", "documento", "nfs", "situacao", "tipo_cobranca",
                   "status", "conta"]


def ler_liquidados(caminho):
    """Baixas da TÍTULOS LIQUIDADOS: cliente, vencimento, baixa, valor, documento (NFE como está), nfs (lista),
    situacao (Liquidado/Baixado/Liquidado em cartório), tipo_cobranca, status, conta."""
    wb = _abrir(caminho)
    try:
        dados = []
        for ws in wb.worksheets:
            cab, linhas = _linhas_com_cabecalho(ws, ["VENC", "BAIXA", "VALOR"])
            if cab is None:
                continue
            i = {"cliente": _col(cab, "CLIENTE"), "venc": _col(cab, "VENC"), "baixa": _col(cab, "BAIXA"),
                 "valor": _col(cab, "VALOR"), "nfe": _col(cab, "NFE", "NF"), "sit": _col(cab, "SITUACAO"),
                 "tipo": _col(cab, "TIPO DE COBRANCA"), "status": _col(cab, "STATUS"), "conta": _col(cab, "CONTA")}
            for r in linhas:
                baixa = para_data(_v(r, i["baixa"]))
                if baixa is None:
                    continue
                doc = texto_limpo(_v(r, i["nfe"]))
                dados.append({
                    "cliente": texto_limpo(_v(r, i["cliente"])).upper(), "vencimento": para_data(_v(r, i["venc"])),
                    "baixa": baixa, "valor": para_valor(_v(r, i["valor"])), "documento": doc,
                    "nfs": nfs_do_documento(doc), "situacao": _situacao_liquidado(_v(r, i["sit"])),
                    "tipo_cobranca": cabecalho(_v(r, i["tipo"])), "status": status_sem_nomes(_v(r, i["status"])),
                    "conta": conta_normalizada(_v(r, i["conta"]))})
        return pd.DataFrame(dados, columns=COLS_LIQUIDADOS)
    finally:
        wb.close()


COLS_PAGAMENTOS = ["origem", "data", "pedido", "nf", "valor", "cliente", "meio", "parcelas", "aba"]


def ler_entradas_a_vista(caminho):
    """Entradas a vista BANCO: uma aba por mês (Data, Cliente, Pedido, Valor, NF/NFE, Vendedor)."""
    wb = _abrir(caminho)
    try:
        dados = []
        for ws in wb.worksheets:
            cab, linhas = _linhas_com_cabecalho(ws, ["DATA", "PEDIDO", "VALOR"])
            if cab is None:
                continue
            i = {"data": _col(cab, "DATA"), "cliente": _col(cab, "CLIENTE"), "pedido": _col(cab, "PEDIDO"),
                 "valor": _col(cab, "VALOR"), "nf": _col(cab, "NFE", "N NOTA FISCAL", "NOTA FISCAL", "NF")}
            for r in linhas:
                d, v = para_data(_v(r, i["data"])), para_valor(_v(r, i["valor"]))
                if d is None or v is None:
                    continue
                nfs = nfs_do_documento(_v(r, i["nf"]))
                dados.append({"origem": "Entradas à vista Banco", "data": d, "pedido": numero_pedido(_v(r, i["pedido"])),
                              "nf": nfs[0] if nfs else None, "valor": v,
                              "cliente": texto_limpo(_v(r, i["cliente"])).upper(), "meio": "Banco", "parcelas": None,
                              "aba": ws.title.strip()})
        return pd.DataFrame(dados, columns=COLS_PAGAMENTOS)
    finally:
        wb.close()


def ler_link_cartao(caminho):
    """Pagamentos Via Link Cartão (Rede, às vezes Cielo): uma aba por mês (PAGO DATA, PEDIDO, NOTA FISCAL/NF, VALOR,
    REDE/CIELO)."""
    wb = _abrir(caminho)
    try:
        dados = []
        for ws in wb.worksheets:
            cab, linhas = _linhas_com_cabecalho(ws, ["PEDIDO", "VALOR"])
            if cab is None:
                continue
            i = {"data": _col(cab, "PAGO DATA", "DATA"), "pedido": _col(cab, "PEDIDO"),
                 "nf": _col(cab, "NOTA FISCAL", "NF"), "valor": _col(cab, "VALOR"), "cliente": _col(cab, "CLIENTE"),
                 "meio": _col(cab, "REDE/CIELO")}
            for r in linhas:
                v = para_valor(_v(r, i["valor"]))
                pedido = numero_pedido(_v(r, i["pedido"]))
                if v is None or (pedido is None and not nfs_do_documento(_v(r, i["nf"]))):
                    continue
                nfs = nfs_do_documento(_v(r, i["nf"]))
                meio = cabecalho(_v(r, i["meio"])).capitalize() or "Rede"
                dados.append({"origem": "Link (planilha Cartão)", "data": para_data(_v(r, i["data"])), "pedido": pedido,
                              "nf": nfs[0] if nfs else None, "valor": v,
                              "cliente": texto_limpo(_v(r, i["cliente"])).upper(), "meio": meio, "parcelas": None,
                              "aba": ws.title.strip()})
        return pd.DataFrame(dados, columns=COLS_PAGAMENTOS)
    finally:
        wb.close()


def ler_link_cielo(caminho):
    """Pagamentos Via Link Cielo (Cliente, Data de pag, Pedido, Valor, Parcelas)."""
    wb = _abrir(caminho)
    try:
        dados = []
        for ws in wb.worksheets:
            cab, linhas = _linhas_com_cabecalho(ws, ["PEDIDO", "VALOR"])
            if cab is None:
                continue
            i = {"data": _col(cab, "DATA DE PAG", "DATA"), "pedido": _col(cab, "PEDIDO"), "valor": _col(cab, "VALOR"),
                 "cliente": _col(cab, "CLIENTE"), "parcelas": _col(cab, "PARCELAS")}
            for r in linhas:
                v, pedido = para_valor(_v(r, i["valor"])), numero_pedido(_v(r, i["pedido"]))
                if v is None or pedido is None:
                    continue
                parc = re.findall(r"\d+", texto_limpo(_v(r, i["parcelas"])))
                dados.append({"origem": "Link (planilha Cielo)", "data": para_data(_v(r, i["data"])), "pedido": pedido,
                              "nf": None, "valor": v, "cliente": texto_limpo(_v(r, i["cliente"])).upper(),
                              "meio": "Cielo", "parcelas": int(parc[0]) if parc else None, "aba": ws.title.strip()})
        return pd.DataFrame(dados, columns=COLS_PAGAMENTOS)
    finally:
        wb.close()


def juntar_pagamentos(*tabelas):
    tabelas = [t for t in tabelas if t is not None and not t.empty]
    if not tabelas:
        return pd.DataFrame(columns=COLS_PAGAMENTOS)
    df = pd.concat(tabelas, ignore_index=True)
    df["pedido"] = pd.array(df["pedido"], dtype="Int64")
    df["nf"] = pd.array(df["nf"], dtype="Int64")
    return df


# ---------------------------------------------------------------- atrasos (COBRANÇA DIÁRIA)
RE_EXEMPLAR = re.compile(r"\d\s*-?\s*E$")    # usuário (02/12): "E" no fim do número = nota da Exemplar (279102E)


def documento_exemplar(documento):
    """'279102E' / '000280101E' / '248513-E' -> True; '0002815230' -> False."""
    return bool(RE_EXEMPLAR.search(cabecalho(documento)))


def eh_exemplar(cliente, situacao, documento=""):
    return ("EXEMPLAR" in str(cliente or "").upper() or "EXEMPLAR" in str(situacao or "").upper()
            or documento_exemplar(documento))


RE_PAGO = re.compile(r"\bPAG[AO]S?\b")


def pago_aguardando_baixa(situacao):
    """Fase 2, item 1 (usuário, 03/12): Status da planilha que diz que o título JÁ FOI PAGO e só espera a baixa
    ("PAGA COM ATRASO", "PAGA EM CARTÓRIO E EM ATRASO", "PAGO"). "IRÁ PAGAR VIA PIX" e "CLIENTE DIZ PAGAR ATÉ" não contam
    (são promessas)."""
    return bool(RE_PAGO.search(cabecalho(situacao)))


def atrasos(cobranca, hoje=None, nfs_info=None):
    """Títulos vencidos da COBRANÇA DIÁRIA com dias de atraso, faixa, encargos e o que o sistema sabe da NF.

    `nfs_info`: DataFrame com numero, data (emissão), vendedor (opcional). Colunas novas: dias, faixa, multa, juros,
    total, em_cartorio, exemplar, filial, nome_conta, emissao, vendedor (representante da planilha; sem ele, o do sistema),
    pago_aguardando (Status diz que já foi pago: fica fora do total vencido, fase 2)."""
    hoje = hoje or date.today()
    df = cobranca.copy()
    if df.empty:
        for c in ["dias", "faixa", "multa", "juros", "total", "em_cartorio", "exemplar", "filial", "nome_conta",
                  "emissao", "vendedor", "pago_aguardando"]:
            df[c] = pd.Series(dtype="object")
        return df
    df["dias"] = [(hoje - v).days if v else None for v in df["vencimento"]]
    df["faixa"] = [faixa_atraso(d) for d in df["dias"]]
    enc = [encargos(v, d) for v, d in zip(df["valor"], df["dias"])]
    df["multa"] = [e[0] for e in enc]
    df["juros"] = [e[1] for e in enc]
    df["total"] = [e[2] for e in enc]
    df["em_cartorio"] = df["observacao"].isin(CARTORIO)
    df["exemplar"] = [eh_exemplar(c, s, d) for c, s, d in zip(df["cliente"], df["situacao"], df["seu_numero"])]
    df["filial"] = df["conta"] == CONTA_FILIAL
    df["pago_aguardando"] = [pago_aguardando_baixa(s) for s in df["situacao"]]
    df["nome_conta"] = df["conta"].map(nome_conta)
    df["emissao"] = None
    df["vendedor"] = df["representante"]
    if nfs_info is not None and not nfs_info.empty:
        info = nfs_info.drop_duplicates("numero").set_index("numero")
        nf = df["nf"]
        df["emissao"] = [info["data"].get(int(n)) if pd.notna(n) and int(n) in info.index else None for n in nf]
        if "vendedor" in info:
            sist = [info["vendedor"].get(int(n)) if pd.notna(n) and int(n) in info.index else "" for n in nf]
            df["vendedor"] = [r or (s or "") for r, s in zip(df["representante"], sist)]
    return df


def resumo_atrasos(df):
    """{'valor', 'titulos', 'clientes', 'encargos', 'cartorio_valor', 'cartorio_titulos', 'mais_90', 'maior_atraso'}."""
    if df.empty:
        return {"valor": 0.0, "titulos": 0, "clientes": 0, "encargos": 0.0, "cartorio_valor": 0.0,
                "cartorio_titulos": 0, "mais_90": 0.0, "maior_atraso": 0}
    return {"valor": float(df["valor"].sum()), "titulos": int(len(df)), "clientes": int(df["cliente"].nunique()),
            "encargos": float((df["multa"] + df["juros"]).sum()),
            "cartorio_valor": float(df.loc[df["em_cartorio"], "valor"].sum()),
            "cartorio_titulos": int(df["em_cartorio"].sum()),
            "mais_90": float(df.loc[df["faixa"] == FAIXAS[-1][2], "valor"].sum()),
            "maior_atraso": int(df["dias"].max() or 0)}


def agrupar(df, coluna, rotulo=None):
    """Valor, títulos, clientes e maior atraso por `coluna` (maior valor primeiro)."""
    rotulo = rotulo or coluna
    if df.empty:
        return pd.DataFrame(columns=[rotulo, "Valor", "Títulos", "Clientes", "Maior atraso (dias)"])
    g = df.assign(_k=df[coluna].replace("", "(sem)")).groupby("_k").agg(
        Valor=("valor", "sum"), Títulos=("valor", "size"), Clientes=("cliente", "nunique"),
        maior=("dias", "max")).reset_index().rename(columns={"_k": rotulo, "maior": "Maior atraso (dias)"})
    return g.sort_values("Valor", ascending=False, ignore_index=True)


def por_faixa(df):
    g = agrupar(df, "faixa", "Faixa de atraso")
    if g.empty:
        return g
    g["_o"] = g["Faixa de atraso"].map({f: i for i, f in enumerate(ORDEM_FAIXAS)})
    return g.sort_values("_o").drop(columns="_o").reset_index(drop=True)


# ---------------------------------------------------------------- à vista e LINK PGTO
AVISTA, LINK = "À vista", "Link"


def tipo_condicao(texto):
    """'LINK PGTO 3X' -> 'Link'; 'A VISTA' / 'À VISTA' -> 'À vista'; o resto -> None."""
    t = sem_acento(texto).upper()
    if "LINK PGTO" in t or "LINK" in t.split():
        return LINK
    if re.search(r"\bA VISTA\b", t):
        return AVISTA
    return None


SIT_PAGO = "pago"
SIT_PAGO_SEM_NF = "pago, aguardando a NF"
SIT_AGUARDANDO = "aguardando pagamento (sem NF)"
SIT_TOLERANCIA = "NF emitida, pagamento ainda no prazo de lançamento"
SIT_SEM_PAGAMENTO = "NF sem pagamento lançado: conferir"
SIT_CONFERIDO = "conferido"


def pagamentos_do_pedido(pagamentos, pedido, nfs):
    """Linhas de pagamento do pedido (pelo número do pedido ou por uma das NFs dele)."""
    if pagamentos.empty:
        return pagamentos
    por_pedido = pagamentos["pedido"].eq(int(pedido)).fillna(False)
    por_nf = pagamentos["nf"].isin([int(n) for n in nfs]).fillna(False) if nfs else False
    return pagamentos[por_pedido | por_nf]


def avista_e_link(pedidos, pagamentos, nfs_por_pedido, notas, hoje=None, conferidas=None,
                  tolerancia=TOLERANCIA_DIAS_UTEIS):
    """Uma linha por pedido à vista/link: NF(s), pagamento lançado e situação.

    pedidos: numero, data, cliente, cnpj, valor, condicao, tipo ('À vista'/'Link').
    pagamentos: juntar_pagamentos(...). nfs_por_pedido: {pedido: [nf, ...]}. notas: numero, data (emissão), valor_total.
    conferidas: {nf: motivo} (OK dado na tela). Situação pela regra do usuário: NF emitida há `tolerancia` dia(s) útil(eis)
    ou mais sem pagamento lançado = conferir.
    """
    import numpy as np

    hoje = hoje or date.today()
    conferidas = conferidas or {}
    info = notas.drop_duplicates("numero").set_index("numero") if not notas.empty else pd.DataFrame()
    linhas = []
    for p in pedidos.itertuples(index=False):
        nfs = sorted(int(n) for n in nfs_por_pedido.get(int(p.numero), []))
        pg = pagamentos_do_pedido(pagamentos, p.numero, nfs)
        pago = float(pg["valor"].sum()) if not pg.empty else 0.0
        emissao = None
        if nfs and not info.empty:
            datas = [info["data"].get(n) for n in nfs if n in info.index]
            datas = [d for d in datas if d is not None and not pd.isna(d)]
            emissao = min(datas) if datas else None
        dias = int(np.busday_count(emissao, hoje)) if emissao and emissao <= hoje else (0 if emissao else None)
        if not pg.empty:
            situacao = SIT_PAGO if nfs else SIT_PAGO_SEM_NF
        elif not nfs:
            situacao = SIT_AGUARDANDO
        elif any(n in conferidas for n in nfs):
            situacao = SIT_CONFERIDO
        elif dias is not None and dias >= tolerancia:
            situacao = SIT_SEM_PAGAMENTO
        else:
            situacao = SIT_TOLERANCIA
        datas_pg = sorted(d for d in pg["data"] if d is not None and not pd.isna(d)) if not pg.empty else []
        linhas.append({
            "pedido": int(p.numero), "tipo": p.tipo, "data_pedido": p.data, "cliente": p.cliente, "cnpj": p.cnpj,
            "condicao": p.condicao, "valor_pedido": p.valor, "nfs": ", ".join(str(n) for n in nfs),
            "emissao": emissao, "dias_uteis": dias, "pago": pago,
            "diferenca": round(pago - float(p.valor or 0), 2) if not pg.empty and p.valor else None,
            "data_pagamento": datas_pg[0] if datas_pg else None,
            "onde": ", ".join(sorted(set(pg["origem"]))) if not pg.empty else "",
            "situacao": situacao, "conferido": "; ".join(conferidas[n] or "OK" for n in nfs if n in conferidas)})
    return pd.DataFrame(linhas, columns=[
        "pedido", "tipo", "data_pedido", "cliente", "cnpj", "condicao", "valor_pedido", "nfs", "emissao",
        "dias_uteis", "pago", "diferenca", "data_pagamento", "onde", "situacao", "conferido"])


def pagamentos_sem_pedido_conhecido(pagamentos, pedidos_conhecidos, nfs_conhecidas, inicio, fim):
    """Pagamentos lançados no período que não casam com nenhum pedido à vista/link do sistema (pedido de outra
    condição, número digitado diferente ou pedido que o sistema não baixou)."""
    if pagamentos.empty:
        return pagamentos
    df = pagamentos[[d is not None and not pd.isna(d) and inicio <= d <= fim for d in pagamentos["data"]]]
    conhecido = df["pedido"].isin(list(pedidos_conhecidos)).fillna(False) | \
        df["nf"].isin(list(nfs_conhecidas)).fillna(False)
    return df[~conhecido].reset_index(drop=True)


# ---------------------------------------------------------------- conferência: parcela vencida sem baixa
def parcelas_sem_baixa(duplicatas, liquidados, nfs_em_cobranca=(), hoje=None, folga=FOLGA_COMPENSACAO,
                       tolerancia_dias=FOLGA_VENCIMENTO):
    """Parcelas do XML vencidas há mais de `folga` dias que não têm baixa na TÍTULOS LIQUIDADOS e cuja NF não está na
    COBRANÇA DIÁRIA. É uma lista PARA CONFERIR (pode ser pagamento não lançado ou baixa com outro número).

    duplicatas: numero (NF), n_dup, vencimento (date), valor. Uma baixa casa com a parcela da mesma NF de vencimento
    mais próximo, até `tolerancia_dias` de diferença (vencimento em fim de semana, prorrogação); cada baixa vale uma vez.
    NF da Exemplar (documento terminado em "E" na planilha, usuário 02/12) sai inteira: tem acordo e fechamento próprios.
    Devolve (parcelas, NFs da Exemplar que teriam entrado)."""
    hoje = hoje or date.today()
    limite = hoje - timedelta(days=folga)
    cols = ["numero", "n_dup", "vencimento", "valor", "dias"]
    if duplicatas.empty:
        return pd.DataFrame(columns=cols), set()
    baixas, exemplar = {}, set()
    for doc, nfs, venc in zip(liquidados["documento"], liquidados["nfs"], liquidados["vencimento"]):
        e_exemplar = documento_exemplar(doc)        # 03/12: uma vez por linha (antes, uma vez por NF da linha)
        for nf in nfs:
            baixas.setdefault(nf, []).append(venc)
            if e_exemplar:
                exemplar.add(nf)
    em_cobranca = {int(n) for n in nfs_em_cobranca if n is not None and not pd.isna(n)}
    sobra = []
    venc_ok = duplicatas[[v is not None and not pd.isna(v) and v <= limite for v in duplicatas["vencimento"]]]
    for nf, grupo in venc_ok.groupby("numero"):
        nf = int(nf)
        if nf in em_cobranca or nf in exemplar:
            continue
        livres = sorted(v for v in baixas.get(nf, []) if v is not None)
        for r in grupo.sort_values("vencimento").itertuples(index=False):
            perto = [b for b in livres if abs((b - r.vencimento).days) <= tolerancia_dias]
            if perto:
                livres.remove(min(perto, key=lambda b: abs((b - r.vencimento).days)))
                continue
            sobra.append({"numero": nf, "n_dup": r.n_dup, "vencimento": r.vencimento, "valor": r.valor,
                          "dias": (hoje - r.vencimento).days})
    # só as da Exemplar que teriam entrado na lista (NFs do banco com parcela vencida)
    return pd.DataFrame(sobra, columns=cols), exemplar & {int(n) for n in venc_ok["numero"]}


def duplicatas_do_banco(conn, cnpj_matriz, forma_boleto="15"):
    """Parcelas do XML (tabela duplicatas, banco v17) das NFs autorizadas da matriz com boleto (tPag 15), sem as
    devolvidas: numero, n_dup, vencimento (date), valor, emissao, destinatario, documento_destinatario."""
    existe = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'duplicatas'").fetchone()
    cols = ["numero", "n_dup", "vencimento", "valor", "emissao", "destinatario", "documento_destinatario"]
    if not existe:
        return pd.DataFrame(columns=cols)
    df = pd.read_sql_query(
        """SELECT CAST(n.numero AS INTEGER) AS numero, d.n_dup, d.vencimento, d.valor, substr(n.data, 1, 10) AS emissao,
                  n.destinatario, n.documento_destinatario
           FROM duplicatas d JOIN notas n ON n.id = d.nota_id
           WHERE n.status = 'AUTORIZADA' AND substr(n.chave_nfe, 7, 14) = ?
             AND (',' || COALESCE(n.forma_pagamento, '') || ',') LIKE ?
             AND CAST(n.numero AS INTEGER) NOT IN (SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL)
           ORDER BY 1, d.posicao""", conn, params=(cnpj_matriz, f"%,{forma_boleto},%"))
    df["vencimento"] = [para_data_iso(v) for v in df["vencimento"]]
    df["emissao"] = [para_data_iso(v) for v in df["emissao"]]
    return df


def para_data_iso(texto):
    try:
        return date.fromisoformat(str(texto)[:10])
    except (TypeError, ValueError):
        return None


def recebido_por_mes(liquidados, ano=None):
    """Valor baixado por mês da baixa e conta (só as contas conhecidas)."""
    if liquidados.empty:
        return pd.DataFrame(columns=["Mês", "Conta", "Valor", "Títulos"])
    df = liquidados[liquidados["baixa"].notna()].copy()
    if ano:
        df = df[[b.year == ano for b in df["baixa"]]]
    df["Mês"] = [b.strftime("%Y-%m") for b in df["baixa"]]
    df["Conta"] = df["conta"].map(nome_conta)
    g = df.groupby(["Mês", "Conta"]).agg(Valor=("valor", "sum"), Títulos=("valor", "size")).reset_index()
    return g.sort_values(["Mês", "Conta"], ascending=[False, True], ignore_index=True)


# ---------------------------------------------------------------- dados do banco do faturamento (só leitura)
def pedidos_avista_link(conn, codigos_sem_boleto=None):
    """Pedidos (última versão do PDF, sem erro) com condição À VISTA ou LINK PGTO: numero, data (date), cliente,
    cnpj, valor, condicao, tipo. A condição vem do PDF do pedido (o XML não traz)."""
    from .separacao import condicoes_dos_pedidos

    cols = ["numero", "data", "cliente", "cnpj", "valor", "condicao", "tipo"]
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_pdf'").fetchone():
        return pd.DataFrame(columns=cols)
    cond = condicoes_dos_pedidos(conn, codigos_sem_boleto)
    tipos = {p: tipo_condicao(txt) for p, (txt, _) in cond.items()}
    alvo = [p for p, t in tipos.items() if t]
    if not alvo:
        return pd.DataFrame(columns=cols)
    df = pd.read_sql_query(
        """SELECT numero, data, COALESCE(nome_cliente, '') AS cliente, COALESCE(cnpj_cliente, '') AS cnpj,
                  valor_total AS valor
           FROM pedidos_pdf p WHERE erro IS NULL AND numero IS NOT NULL
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero AND q.erro IS NULL)""", conn)
    df["numero"] = df["numero"].astype(int)
    df = df[df["numero"].isin(alvo)].drop_duplicates("numero").copy()
    df["data"] = [para_data_iso(d) for d in df["data"]]
    df["condicao"] = [cond[n][0] for n in df["numero"]]
    df["tipo"] = [tipos[n] for n in df["numero"]]
    df["cliente"] = df["cliente"].str.upper()
    return df[cols].reset_index(drop=True)


def notas_da_matriz(conn, cnpj_matriz):
    """NFs autorizadas da matriz: numero, data (date de emissão), valor_total, destinatario, documento_destinatario,
    primeiro_vencimento (texto AAAA-MM-DD do XML, ou None)."""
    df = pd.read_sql_query(
        """SELECT CAST(numero AS INTEGER) AS numero, substr(data, 1, 10) AS data, valor_total, destinatario,
                  COALESCE(documento_destinatario, '') AS documento_destinatario, primeiro_vencimento
           FROM notas WHERE status = 'AUTORIZADA' AND substr(chave_nfe, 7, 14) = ?""", conn, params=(cnpj_matriz,))
    df["data"] = [para_data_iso(d) for d in df["data"]]
    return df


def nfs_por_pedido(vinculos):
    """{nf: pedido} (consulta.vinculos) -> {pedido: [nf, ...]}."""
    r = {}
    for nf, p in vinculos.items():
        r.setdefault(int(p), []).append(int(nf))
    return r


# ---------------------------------------------------------------- boletos a vencer (usuário, 02/12)
def condicoes_das_nfs(conn, codigos_sem_boleto, vinculos):
    """{nf: (condição, gera_boleto True/False/None, entrada no ato)} pelo pedido ligado à NF (`vinculos` {nf: pedido},
    de consulta.vinculos). Mesma regra da Saúde dos dados: código da lista ou LINK PGTO/COLIBRI/A VISTA = sem boleto;
    "ATO" (palavra inteira) = 1ª parcela paga no ato."""
    from .saude import RE_ATO
    from .separacao import condicoes_dos_pedidos

    cond = condicoes_dos_pedidos(conn, codigos_sem_boleto)
    r = {}
    for nf, p in vinculos.items():
        txt, gera = cond.get(int(p), ("", None))
        r[int(nf)] = (txt, gera, bool(RE_ATO.search(sem_acento(txt).upper())))
    return r


COLS_A_VENCER = ["numero", "n_dup", "vencimento", "valor", "dias", "emissao", "destinatario", "documento_destinatario",
                 "condicao", "exemplar"]


def boletos_a_vencer(duplicatas, liquidados, cond_nfs, hoje=None, ate=None, tolerancia_dias=FOLGA_VENCIMENTO):
    """Parcelas de boleto que vencem de hoje em diante (até `ate`, se informado).

    duplicatas: duplicatas_do_banco (NFs autorizadas da matriz, tPag 15, sem as devolvidas). Ficam de fora: NF cuja
    condição do pedido não gera boleto (link/à vista: o XML pode trazer parcelas), a parcela do ATO (a de vencimento
    mais cedo, nas condições com ATO) e parcela que já tem baixa na TÍTULOS LIQUIDADOS (pagamento antecipado; casa pela
    NF e vencimento até `tolerancia_dias`). Exemplar (número terminado em "E" na planilha) fica marcada na coluna exemplar."""
    hoje = hoje or date.today()
    if duplicatas.empty:
        return pd.DataFrame(columns=COLS_A_VENCER)
    d = duplicatas[[v is not None and not pd.isna(v) for v in duplicatas["vencimento"]]].copy()
    sem_boleto = {nf for nf, (_, gera, _) in cond_nfs.items() if gera is False}
    d = d[~d["numero"].isin(sem_boleto)]
    ato = {nf for nf, (_, _, a) in cond_nfs.items() if a}
    if ato:
        primeira = d[d["numero"].isin(ato)].sort_values("vencimento").groupby("numero").head(1).index
        d = d.drop(index=primeira)
    d = d[[v >= hoje and (ate is None or v <= ate) for v in d["vencimento"]]]
    baixas, exemplar = {}, set()
    for doc, nfs, venc in zip(liquidados["documento"], liquidados["nfs"], liquidados["vencimento"]):
        for nf in nfs:
            if venc is not None:
                baixas.setdefault(nf, []).append(venc)
            if documento_exemplar(doc):
                exemplar.add(nf)
    fica = []
    for i, nf, venc in zip(d.index, d["numero"], d["vencimento"]):
        livres = baixas.get(int(nf), [])
        perto = [b for b in livres if abs((b - venc).days) <= tolerancia_dias]
        if perto:
            livres.remove(min(perto, key=lambda b: abs((b - venc).days)))
        else:
            fica.append(i)
    d = d.loc[fica].copy()
    d["dias"] = [(v - hoje).days for v in d["vencimento"]]
    d["condicao"] = [cond_nfs.get(int(n), ("", None, False))[0] for n in d["numero"]]
    # Exemplar: "E" no número na planilha ou o nome do cliente (como nos atrasos)
    d["exemplar"] = d["numero"].isin(exemplar) | d["destinatario"].fillna("").str.upper().str.contains("EXEMPLAR")
    for c in COLS_A_VENCER:
        if c not in d:
            d[c] = None
    return d[COLS_A_VENCER].sort_values(["vencimento", "numero"]).reset_index(drop=True)


def resumo_a_vencer(df, hoje=None):
    """{'hoje', 'semana', 'mes', 'total'}: (valor, títulos) que vencem hoje, em até 7 dias, até 30 dias e todos."""
    hoje = hoje or date.today()

    def soma(m):
        x = df[m] if not df.empty else df
        return (float(x["valor"].sum()) if not x.empty else 0.0, int(len(x)))
    if df.empty:
        return {k: (0.0, 0) for k in ("hoje", "semana", "mes", "total")}
    return {"hoje": soma(df["dias"] == 0), "semana": soma(df["dias"] <= 7), "mes": soma(df["dias"] <= 30),
            "total": soma(df["dias"] >= 0)}


def a_vencer_por(df, coluna, rotulo):
    """Valor, títulos e NFs por `coluna` (dia de vencimento, cliente, vendedor)."""
    if df.empty:
        return pd.DataFrame(columns=[rotulo, "Valor", "Títulos", "NFs"])
    g = df.assign(_k=df[coluna].fillna("").replace("", "(sem)")).groupby("_k").agg(
        Valor=("valor", "sum"), Títulos=("valor", "size"), NFs=("numero", "nunique")).reset_index()
    return g.rename(columns={"_k": rotulo})


# ---------------------------------------------------------------- vencidos ontem (usuário, 03/12)
SIT_VO_PAGO = "pago (baixa lançada)"
SIT_VO_COBRANCA = "na lista de cobrança"
SIT_VO_PAGO_AGUARDANDO = "pago, aguardando baixa"
SIT_VO_SEM_BAIXA = "sem baixa lançada"
COLS_VENCIDOS_ONTEM = ["numero", "n_dup", "vencimento", "valor", "dias", "destinatario", "documento_destinatario",
                       "condicao", "exemplar", "filial", "situacao", "origem"]


def dia_util_anterior(hoje=None):
    """Último dia útil (seg a sex, sem feriados) antes de `hoje`."""
    d = (hoje or date.today()) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def janela_ontem(hoje=None):
    """(de, até) do "vencidos ontem": do último dia útil até ontem. Na segunda-feira pega sexta, sábado e domingo
    (boleto que vence no fim de semana é cobrado junto). Decisão técnica (03/12), ajustável."""
    hoje = hoje or date.today()
    return dia_util_anterior(hoje), hoje - timedelta(days=1)


def vencidos_no_dia(duplicatas, liquidados, cond_nfs, cobranca, de, ate, hoje=None):
    """Boletos que venceram entre `de` e `ate` (acompanhamento do dia seguinte), com a situação de cada um:
    pago (baixa na TÍTULOS LIQUIDADOS, mesma regra do "a vencer"), na lista de cobrança de hoje ou sem baixa lançada.

    Fonte principal = parcelas do XML (mesma regra do "a vencer": sem link/à vista e sem a parcela do ATO). Títulos da
    lista de cobrança com vencimento na janela que não estão nas parcelas (filial, NF sem XML) entram com origem
    "lista de cobrança"."""
    hoje = hoje or date.today()
    vazio_liq = pd.DataFrame(columns=COLS_LIQUIDADOS)
    todos = boletos_a_vencer(duplicatas, vazio_liq, cond_nfs, de, ate)
    abertos = boletos_a_vencer(duplicatas, liquidados, cond_nfs, de, ate)
    chaves_abertas = set(zip(abertos["numero"].astype(int), abertos["n_dup"].astype(str))) if not abertos.empty else set()
    exemplar = {nf for doc, nfs in zip(liquidados["documento"], liquidados["nfs"]) if documento_exemplar(doc) for nf in nfs}
    na_cobranca, pagas = set(), set()
    if not cobranca.empty:
        for n, s in zip(cobranca["nf"], cobranca["situacao"]):
            if n is not None and not pd.isna(n):
                (pagas if pago_aguardando_baixa(s) else na_cobranca).add(int(n))
    linhas = []
    for r in todos.itertuples(index=False):
        nf = int(r.numero)
        if (nf, str(r.n_dup)) not in chaves_abertas:
            sit = SIT_VO_PAGO
        elif nf in pagas:
            sit = SIT_VO_PAGO_AGUARDANDO
        elif nf in na_cobranca:
            sit = SIT_VO_COBRANCA
        else:
            sit = SIT_VO_SEM_BAIXA
        linhas.append({"numero": nf, "n_dup": r.n_dup, "vencimento": r.vencimento, "valor": float(r.valor or 0),
                       "dias": (hoje - r.vencimento).days, "destinatario": r.destinatario,
                       "documento_destinatario": r.documento_destinatario, "condicao": r.condicao,
                       "exemplar": bool(r.exemplar) or nf in exemplar, "filial": False, "situacao": sit, "origem": "XML"})
    nfs_xml = {l["numero"] for l in linhas}
    if not cobranca.empty:
        for r in cobranca.itertuples(index=False):
            v = r.vencimento
            if v is None or pd.isna(v) or not (de <= v <= ate):
                continue
            nf = int(r.nf) if r.nf is not None and not pd.isna(r.nf) else None
            if nf is not None and nf in nfs_xml:
                continue
            linhas.append({"numero": nf, "n_dup": "", "vencimento": v, "valor": float(r.valor or 0),
                           "dias": (hoje - v).days, "destinatario": r.cliente, "documento_destinatario": "",
                           "condicao": "", "exemplar": eh_exemplar(r.cliente, r.situacao, r.seu_numero),
                           "filial": r.conta == CONTA_FILIAL,
                           "situacao": SIT_VO_PAGO_AGUARDANDO if pago_aguardando_baixa(r.situacao) else SIT_VO_COBRANCA,
                           "origem": "lista de cobrança"})
    if not linhas:
        return pd.DataFrame(columns=COLS_VENCIDOS_ONTEM)
    df = pd.DataFrame(linhas, columns=COLS_VENCIDOS_ONTEM)
    return df.sort_values(["vencimento", "destinatario", "numero"], ignore_index=True)


# ---------------------------------------------------------------- texto de cobrança (usuário, 03/12)
MODELO_COBRANCA = """Olá, {cliente}!

Identificamos em nosso sistema o(s) título(s) abaixo em aberto:

{titulos}

Total: {total}

Caso o pagamento já tenha sido feito, por favor desconsidere esta mensagem e, se possível, nos envie o comprovante.
Se precisar da 2ª via do boleto, é só responder esta mensagem.

Atenciosamente,
Financeiro - Nexo Ops"""

CAMPOS_COBRANCA = {
    "{cliente}": "nome do cliente",
    "{cnpj}": "CNPJ do cliente (quando o sistema sabe)",
    "{titulos}": "uma linha por título: NF, parcela, vencimento, dias de atraso e valor",
    "{qtd}": "quantidade de títulos",
    "{total}": "soma dos valores",
    "{total_com_encargos}": "soma com multa 2% + juros 1% a.m. (informativo)",
    "{vencimento_mais_antigo}": "vencimento mais antigo",
    "{hoje}": "data de hoje",
}


def _moeda_br(v):
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _cnpj_br(c):
    d = re.sub(r"\D", "", str(c or ""))
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else d


def texto_cobranca(modelo, cliente, titulos, hoje=None, cnpj=""):
    """Troca os campos do modelo pelos dados do cliente. `titulos`: DataFrame com nf, parcela, vencimento (date),
    dias, valor. Campo desconhecido fica como está (não quebra o texto)."""
    hoje = hoje or date.today()
    t = titulos.sort_values("vencimento") if not titulos.empty else titulos
    linhas, total, com_enc = [], 0.0, 0.0
    for r in t.itertuples(index=False):
        dias = int(r.dias) if r.dias is not None and not pd.isna(r.dias) else 0
        nf = f"NF {int(r.nf)}" if r.nf is not None and not pd.isna(r.nf) else "Título"
        parc = f" parcela {r.parcela}" if str(r.parcela or "").strip() else ""
        atraso = f" ({dias} dia(s) em atraso)" if dias > 0 else ""
        linhas.append(f"- {nf}{parc} - vencimento {r.vencimento:%d/%m/%Y}{atraso} - {_moeda_br(r.valor)}")
        total += float(r.valor or 0)
        com_enc += encargos(r.valor, dias)[2]
    valores = {
        "{cliente}": str(cliente or "").strip(),
        "{cnpj}": _cnpj_br(cnpj),
        "{titulos}": "\n".join(linhas),
        "{qtd}": str(len(linhas)),
        "{total}": _moeda_br(total),
        "{total_com_encargos}": _moeda_br(com_enc),
        "{vencimento_mais_antigo}": f"{t['vencimento'].min():%d/%m/%Y}" if not t.empty else "",
        "{hoje}": f"{hoje:%d/%m/%Y}",
    }
    texto = modelo
    for campo, valor in valores.items():
        texto = texto.replace(campo, valor)
    return texto


def ler_modelo_cobranca(caminho):
    """Modelo salvo pelo financeiro (data/modelo_cobranca.txt); sem arquivo, o padrão."""
    try:
        t = open(caminho, encoding="utf-8").read().strip()
        return t or MODELO_COBRANCA
    except OSError:
        return MODELO_COBRANCA


def salvar_modelo_cobranca(caminho, texto, pasta_backup):
    """Grava o modelo (o anterior vai para a pasta de backup, nunca é perdido)."""
    from pathlib import Path
    caminho, pasta_backup = Path(caminho), Path(pasta_backup)
    if caminho.exists():
        pasta_backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(caminho, pasta_backup / f"modelo_cobranca_{datetime.now():%Y%m%d_%H%M%S}.txt")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(texto.strip() + "\n", encoding="utf-8")
    os.replace(tmp, caminho)


# ---------------------------------------------------------------- protestos e jurídico (fase 2, item 2; usuário, 03/12)
# Etapas na ordem confirmada pelo usuário em 03/12 (texto da coluna Status da aba PROTESTADO). Confissão de dívida e pago
# em cartório ficam à parte; status que não se encaixa vai para "Outros" com o texto da planilha.
ETAPAS_JURIDICO = [
    ("Aguardando retorno", "processo"),
    ("Vai fazer acordo (aguardando protestar)", "processo"),
    ("Aguardando protestar para enviar ao advogado", "processo"),
    ("Protestado", "processo"),
    ("Montando o processo (advogado)", "advogado"),
    ("Documentos finalizados (advogado)", "advogado"),
    ("Confissão de dívida", "à parte"),
    ("Pago em cartório (aguardando baixa)", "à parte"),
    ("Outros", "à parte"),
]
ORDEM_ETAPAS = {nome: i for i, (nome, _) in enumerate(ETAPAS_JURIDICO)}
GRUPO_ETAPA = dict(ETAPAS_JURIDICO)


def etapa_juridico(status):
    """Etapa do jurídico pelo Status da planilha. A ordem dos testes importa: "IRÁ FAZER ACORDO AGUARDANDO PROTESTAR"
    é acordo, não "aguardando protestar"."""
    t = cabecalho(status)
    if pago_aguardando_baixa(t):
        return "Pago em cartório (aguardando baixa)"
    for chave, etapa in [("CONFISSAO", "Confissão de dívida"), ("MONTANDO", "Montando o processo (advogado)"),
                         ("FINALIZAD", "Documentos finalizados (advogado)"),
                         ("ACORDO", "Vai fazer acordo (aguardando protestar)"),
                         ("AGUARDANDO PROTESTAR", "Aguardando protestar para enviar ao advogado"),
                         ("PROTESTADO", "Protestado"), ("AGUARDANDO RETORNO", "Aguardando retorno")]:
        if chave in t:
            return etapa
    return "Outros"


def juridico(protestados, hoje=None, nfs_info=None):
    """Títulos da aba PROTESTADO com as colunas de `atrasos` + etapa, ordem_etapa, grupo (processo / advogado / à
    parte) e vendedor_verificar (a planilha diz "VERIFICAR VENDEDOR": usa o vendedor do sistema, se houver)."""
    df = atrasos(protestados, hoje, nfs_info)
    for c in ["etapa", "ordem_etapa", "grupo", "vendedor_verificar"]:
        df[c] = pd.Series(dtype="object") if df.empty else None
    if df.empty:
        return df
    df["etapa"] = [etapa_juridico(s) for s in df["situacao"]]
    df["ordem_etapa"] = df["etapa"].map(ORDEM_ETAPAS)
    df["grupo"] = df["etapa"].map(GRUPO_ETAPA)
    verificar = [cabecalho(r).startswith("VERIFICAR") for r in df["representante"].fillna("")]
    df["vendedor_verificar"] = verificar
    sist = {}
    if nfs_info is not None and not nfs_info.empty and "vendedor" in nfs_info:
        sist = nfs_info.drop_duplicates("numero").set_index("numero")["vendedor"].to_dict()
    df["vendedor"] = [((sist.get(int(n)) or "(verificar vendedor)") if pd.notna(n) else "(verificar vendedor)")
                      if v else vend for v, n, vend in zip(verificar, df["nf"], df["vendedor"])]
    return df


def por_etapa(df):
    """Etapa, Grupo, Títulos, Clientes, Valor, Total com encargos (na ordem das etapas)."""
    cols = ["Etapa", "Grupo", "Títulos", "Clientes", "Valor", "Total com encargos"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    g = df.groupby("etapa").agg(Títulos=("valor", "size"), Clientes=("cliente", "nunique"), Valor=("valor", "sum"),
                                **{"Total com encargos": ("total", "sum")}).reset_index()
    g["Grupo"] = g["etapa"].map(GRUPO_ETAPA)
    g["_o"] = g["etapa"].map(ORDEM_ETAPAS)
    return g.sort_values("_o").rename(columns={"etapa": "Etapa"})[cols].reset_index(drop=True)


def resumo_juridico(df):
    """{'total', 'advogado', 'protestado', 'acordo', 'pago_cartorio', 'confissao'}: (valor, títulos). Total sem os pagos
    em cartório e sem a confissão de dívida (acordo: linha separada, como a Exemplar; usuário, 04/12)."""
    def soma(m):
        x = df[m] if not df.empty else df
        return (float(x["valor"].sum()) if not x.empty else 0.0, int(len(x)))
    if df.empty:
        z = (0.0, 0)
        return {k: z for k in ["total", "advogado", "protestado", "acordo", "pago_cartorio", "confissao"]}
    e = df["etapa"]
    return {"total": soma(~e.isin(["Pago em cartório (aguardando baixa)", "Confissão de dívida"])), "advogado": soma(df["grupo"] == "advogado"),
            "protestado": soma(e == "Protestado"),
            "acordo": soma(e.isin(["Vai fazer acordo (aguardando protestar)",
                                   "Aguardando protestar para enviar ao advogado", "Aguardando retorno"])),
            "pago_cartorio": soma(e == "Pago em cartório (aguardando baixa)"),
            "confissao": soma(e == "Confissão de dívida")}


# ---------------------------------------------------------------- promessas de pagamento (fase 2, item 3; usuário, 03/12)
RE_DATA_PROMESSA = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")
RE_PROMESSA = re.compile(r"\bPAGAR\b|\bPAGAMENTO\b|\bPROMET")
# usuário (04/12): "avisar quando passar da data com 1 dia de folga": no 1º dia útil depois da data ela passou; no 2º,
# acabou a folga. Ex.: promessa para quinta -> sexta é a folga -> aviso na segunda.
TOLERANCIA_PROMESSA = 2
SIT_PR_NO_PRAZO = "no prazo"
SIT_PR_HOJE = "vence hoje"
SIT_PR_VENCIDA = "vencida"
SIT_PR_SEM_DATA = "sem data"
COLS_PROMESSAS = ["origem", "cliente", "nf", "vencimento", "valor", "status", "data_promessa", "dias_uteis",
                  "situacao_promessa", "vendedor"]


def data_da_promessa(status, hoje=None):
    """Data escrita no Status ("CLIENTE DIZ PAGAR ATÉ 03/12" -> 03/12 do ano mais perto de hoje). None se não houver.
    Sem o ano, vale o ano que deixa a data mais perto de hoje (dezembro lido em janeiro é do ano anterior)."""
    hoje = hoje or date.today()
    m = RE_DATA_PROMESSA.search(cabecalho(status))
    if not m:
        return None
    d, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
    try:
        if ano:
            ano = int(ano)
            return date(ano + 2000 if ano < 100 else ano, mes, d)
        candidatas = [date(a, mes, d) for a in (hoje.year - 1, hoje.year, hoje.year + 1)]
    except ValueError:
        return None
    return min(candidatas, key=lambda c: abs((c - hoje).days))


def eh_promessa(status):
    """Status que é promessa: tem data ou fala em pagar (e não diz que já foi pago)."""
    t = cabecalho(status)
    if not t or pago_aguardando_baixa(t):
        return False
    return bool(RE_PROMESSA.search(t) or RE_DATA_PROMESSA.search(t))


def promessas(listas, hoje=None, tolerancia=TOLERANCIA_PROMESSA):
    """Promessas de pagamento escritas no Status das listas de cobrança e de protestos (usuário, 03/12).

    `listas`: [(origem, df)] com as colunas de `atrasos` (cliente, nf, vencimento, valor, situacao, vendedor). Situação:
    no prazo, vence hoje (inclui o dia de folga), vencida (`tolerancia` dias úteis depois da data e o título continua
    na lista: passou da data + 1 dia de folga, usuário 04/12) ou sem data ("IRÁ PAGAR VIA PIX")."""
    hoje = hoje or date.today()
    linhas = []
    for origem, df in listas:
        if df is None or df.empty:
            continue
        for r in df.itertuples(index=False):
            if not eh_promessa(r.situacao):
                continue
            dp = data_da_promessa(r.situacao, hoje)
            if dp is None:
                sit, du = SIT_PR_SEM_DATA, None
            elif dp > hoje:
                sit, du = SIT_PR_NO_PRAZO, 0
            elif dp == hoje:
                sit, du = SIT_PR_HOJE, 0
            else:
                import numpy as np
                du = int(np.busday_count(dp, hoje))
                sit = SIT_PR_VENCIDA if du >= tolerancia else SIT_PR_HOJE
            linhas.append({"origem": origem, "cliente": r.cliente, "nf": r.nf, "vencimento": r.vencimento,
                           "valor": float(r.valor or 0), "status": r.situacao, "data_promessa": dp, "dias_uteis": du,
                           "situacao_promessa": sit, "vendedor": getattr(r, "vendedor", "")})
    if not linhas:
        return pd.DataFrame(columns=COLS_PROMESSAS)
    ordem = {SIT_PR_VENCIDA: 0, SIT_PR_HOJE: 1, SIT_PR_NO_PRAZO: 2, SIT_PR_SEM_DATA: 3}
    df = pd.DataFrame(linhas, columns=COLS_PROMESSAS)
    df["_o"] = df["situacao_promessa"].map(ordem)
    df["_d"] = [d or date.max for d in df["data_promessa"]]
    return df.sort_values(["_o", "_d", "cliente"]).drop(columns=["_o", "_d"]).reset_index(drop=True)


# ---------------------------------------------------------------- histórico do Status (fase 2, item 4; usuário, 03/12)
COLS_HISTORICO = ["chave", "origem", "cliente", "nf", "vencimento", "valor", "status", "etapa"]


def chaves_dos_titulos(df):
    """Chave estável de cada linha de uma lista (mesma regra de `titulos_para_historico`), na ordem do `df`."""
    if df is None or df.empty:
        return pd.Series(dtype="object")
    docs, vencs = [], []
    for r in df.itertuples(index=False):
        nf = int(r.nf) if r.nf is not None and not pd.isna(r.nf) else None
        docs.append(str(nf) if nf else re.sub(r"\D", "", str(r.seu_numero or "")) or cabecalho(r.cliente))
        v = r.vencimento if r.vencimento is not None and not pd.isna(r.vencimento) else None
        vencs.append(v.isoformat() if v else "")
    aux = pd.DataFrame({"doc": docs, "_v": vencs, "valor": df["valor"].fillna(0).astype(float).values}, index=df.index)
    aux = aux.sort_values(["doc", "_v", "valor"], kind="stable")
    aux["_n"] = aux.groupby(["doc", "_v"]).cumcount()
    return (aux["doc"] + "|" + aux["_v"] + "|" + aux["_n"].astype(str)).reindex(df.index)


def aplicar_vendedores(df, corrigidos):
    """Vendedor corrigido à mão no portal (financeiro.db, usuário 04/12) vale sobre o da planilha. Acrescenta `chave` e
    `vendedor_corrigido` (True/False)."""
    df = df.copy()
    if df.empty:
        df["chave"] = pd.Series(dtype="object")
        df["vendedor_corrigido"] = pd.Series(dtype="bool")
        return df
    df["chave"] = chaves_dos_titulos(df)
    df["vendedor_corrigido"] = df["chave"].isin(corrigidos.keys()) if corrigidos else False
    if corrigidos:
        df["vendedor"] = [corrigidos.get(c, v) for c, v in zip(df["chave"], df["vendedor"])]
    return df


def titulos_para_historico(listas):
    """Títulos das listas [(origem, df de atrasos/juridico)] com uma chave estável: documento (NF ou "Seu Número") +
    vencimento + ordem entre títulos iguais (a planilha às vezes repete o mesmo documento e vencimento com valores
    diferentes). A chave não leva a lista: o título que passa da cobrança para o protesto continua o mesmo."""
    linhas = []
    for origem, df in listas:
        if df is None or df.empty:
            continue
        for r in df.itertuples(index=False):
            nf = int(r.nf) if r.nf is not None and not pd.isna(r.nf) else None
            doc = str(nf) if nf else re.sub(r"\D", "", str(r.seu_numero or "")) or cabecalho(r.cliente)
            venc = r.vencimento if r.vencimento is not None and not pd.isna(r.vencimento) else None
            linhas.append({"doc": doc, "origem": origem, "cliente": r.cliente, "nf": nf, "vencimento": venc,
                           "valor": float(r.valor or 0), "status": texto_limpo(r.situacao),
                           "etapa": getattr(r, "etapa", "") or ""})
    if not linhas:
        return pd.DataFrame(columns=COLS_HISTORICO)
    df = pd.DataFrame(linhas)
    df["_v"] = [v.isoformat() if v else "" for v in df["vencimento"]]
    df = df.sort_values(["doc", "_v", "valor", "origem"]).reset_index(drop=True)
    df["_n"] = df.groupby(["doc", "_v"]).cumcount()
    df["chave"] = df["doc"] + "|" + df["_v"] + "|" + df["_n"].astype(str)
    return df[COLS_HISTORICO]


# ---------------------------------------------------------------- ficha do cliente (fase 2, item 5; usuário, 03/12)
RE_RAIZ_NOME = re.compile(r"^\s*(\d{2})\.?(\d{3})\.?(\d{3})\b")


def raiz_documento(doc):
    """Raiz do CNPJ (8 dígitos) ou o CPF inteiro (11); vazio se não for documento."""
    d = re.sub(r"\D", "", str(doc or ""))
    return d[:8] if len(d) == 14 else (d if len(d) == 11 else "")


def chave_cliente(nf, nome, doc_por_nf):
    """Identifica o mesmo cliente nas várias fontes: raiz do CNPJ pela NF (XML) > raiz escrita no começo do nome na
    planilha ("11.222.333 FULANO") > nome normalizado. Lojas da mesma empresa ficam juntas (mesma raiz)."""
    if nf is not None and not pd.isna(nf):
        r = raiz_documento(doc_por_nf.get(int(nf)))
        if r:
            return f"RAIZ:{r}"
    m = RE_RAIZ_NOME.match(texto_limpo(nome))
    if m:
        return "RAIZ:" + "".join(m.groups())
    return "NOME:" + cabecalho(nome)


def com_cliente(df, doc_por_nf, col_nf="nf", col_nome="cliente"):
    """Cópia de `df` com a coluna `cli` (chave_cliente). `col_nf` pode ser uma coluna de listas (liquidados: nfs)."""
    df = df.copy()
    if df.empty:
        df["cli"] = pd.Series(dtype="object")
        return df
    nfs = [(v[0] if isinstance(v, (list, tuple)) and v else (None if isinstance(v, (list, tuple)) else v))
           for v in df[col_nf]]
    df["cli"] = [chave_cliente(n, nome, doc_por_nf) for n, nome in zip(nfs, df[col_nome])]
    return df


def clientes_em_aberto(vencidos, juridico_df, a_vencer, nomes):
    """Um cliente por linha: cli, Cliente, Vencido, Protesto/jurídico, A vencer, Total (maior primeiro). `nomes`:
    {cli: nome para mostrar}. Os DataFrames já com `cli` (com_cliente); valores em `valor`."""
    partes = []
    for df, col in [(vencidos, "Vencido"), (juridico_df, "Protesto/jurídico"), (a_vencer, "A vencer")]:
        if df is not None and not df.empty:
            partes.append(df.groupby("cli")["valor"].sum().rename(col))
    if not partes:
        return pd.DataFrame(columns=["cli", "Cliente", "Vencido", "Protesto/jurídico", "A vencer", "Total"])
    t = pd.concat(partes, axis=1).fillna(0.0)
    for col in ["Vencido", "Protesto/jurídico", "A vencer"]:
        if col not in t:
            t[col] = 0.0
    t["Total"] = t["Vencido"] + t["Protesto/jurídico"] + t["A vencer"]
    t = t.reset_index().rename(columns={"index": "cli"})
    t["Cliente"] = [nomes.get(c) or c.split(":", 1)[1] for c in t["cli"]]
    return t[["cli", "Cliente", "Vencido", "Protesto/jurídico", "A vencer", "Total"]].sort_values(
        ["Vencido", "Protesto/jurídico", "Total"], ascending=False, ignore_index=True)


# ---------------------------------------------------------------- recebido: quem pagou (07/12)
COLS_QUEM_PAGOU = ["cliente", "nf", "vencimento", "baixa", "valor", "situacao", "status", "conta", "promessa",
                   "dias_atraso"]


def quem_pagou(liquidados, promessas=None):
    """Uma linha por baixa (usuário, 07/12: "campo com o nome do cliente que pagou, para saber rápido se tinha algum que
    pagaria e de fato pagou"). `promessa` = data prometida quando a NF está nas promessas lidas do Status das listas de
    cobrança (o título pago ainda aparece lá até o financeiro atualizar). Mais recentes primeiro."""
    if liquidados is None or liquidados.empty:
        return pd.DataFrame(columns=COLS_QUEM_PAGOU)
    df = liquidados[liquidados["baixa"].notna()].copy()
    prom = {}
    if promessas is not None and not promessas.empty:
        for nf, d in zip(promessas["nf"], promessas["data_promessa"]):
            if nf is not None and not pd.isna(nf) and d is not None and not pd.isna(d):
                prom[int(nf)] = max(prom.get(int(nf), d), d)
    linhas = []
    for r in df.itertuples(index=False):
        nfs = list(r.nfs) if isinstance(r.nfs, (list, tuple)) else []
        p = next((prom[n] for n in nfs if n in prom), None)
        atraso = (r.baixa - r.vencimento).days if r.vencimento is not None and not pd.isna(r.vencimento) else None
        linhas.append({"cliente": r.cliente, "nf": r.documento, "vencimento": r.vencimento, "baixa": r.baixa,
                       "valor": r.valor, "situacao": r.situacao, "status": r.status, "conta": nome_conta(r.conta),
                       "promessa": p, "dias_atraso": atraso if atraso and atraso > 0 else 0})
    out = pd.DataFrame(linhas, columns=COLS_QUEM_PAGOU)
    return out.sort_values(["baixa", "cliente"], ascending=[False, True], ignore_index=True)
