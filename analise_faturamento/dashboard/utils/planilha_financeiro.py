"""Grava UMA linha de pagamento na planilha do financeiro (pedido do usuário, 02/12): pedido à vista -> "Entradas a
vista BANCO <ano>.xlsx"; LINK PGTO -> "Pagamentos Via Link Cartão.xlsx" (sempre nela, com REDE ou CIELO na coluna
REDE/CIELO; a planilha Cielo fica só para leitura). Aba = mês da data do pagamento.

Por que openpyxl e não o Excel (xlwings, como na FRETES MENSAIS): estas duas planilhas são simples (sem tabela
dinâmica, gráfico, imagem, macro ou modelo de dados: conferido em 02/12; só células mescladas e, no Link, uma tabela
do Excel por aba), e o openpyxl preserva isso. Perde a miniatura de visualização e as configurações de impressora
guardadas no arquivo (o Excel recria). O xlwings não está instalado neste projeto.

Segurança (regras do projeto):
- não grava com a planilha aberta (arquivo de trava "~$..." na pasta), sem a aba do mês (usuário, 02/12: "avisa e
  espera"), em aba já fechada (há algo depois da última linha, como o TOTAL) ou se o pedido já está na aba (não
  lança duas vezes);
- só acrescenta UMA linha logo depois da última, conferindo que as células estão vazias; o formato vem da linha de
  cima; na aba com tabela do Excel, a tabela é estendida;
- backup da planilha inteira antes; salva num arquivo temporário e troca no fim;
- depois de salvar, relê tudo e compara com o backup célula por célula (todas as abas): se mudou qualquer coisa além
  da linha nova, devolve o backup e avisa.
"""

import os
import shutil
from copy import copy
from datetime import date, datetime
from pathlib import Path

from .financeiro import MESES, cabecalho, numero_pedido, para_data

AVISTA, LINK = "À vista", "Link"
PLANILHAS = {AVISTA: "Entradas a vista*.xlsx", LINK: "Pagamentos Via Link Cart*.xlsx"}
NOMES_MES = ["JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO",
             "NOVEMBRO", "DEZEMBRO"]


class NaoGravou(Exception):
    """A linha não foi gravada (nada mudou na planilha). `motivo`: aberta, sem_aba, aba_fechada, ja_existe, formato,
    conferencia."""

    def __init__(self, motivo, mensagem):
        super().__init__(mensagem)
        self.motivo = motivo


def arquivo_trava(caminho):
    caminho = Path(caminho)
    return caminho.with_name("~$" + caminho.name)


def nome_aba(dia):
    return NOMES_MES[dia.month - 1]


def achar_aba(wb, dia):
    """Aba do mês (comparando sem acento e sem espaços: 'MARÇO', 'JULHO ')."""
    alvo = MESES[dia.month - 1]
    for ws in wb.worksheets:
        if cabecalho(ws.title) == alvo:
            return ws
    return None


def valores_da_linha(tipo, dados):
    """{nome da coluna normalizado: valor} da linha nova. dados: data (date), pedido, nf, valor, cliente, vendedor,
    meio (REDE/CIELO), primeiro_vencimento (date ou None), observacao."""
    if tipo == AVISTA:
        return {"DATA": dados["data"], "CLIENTE": dados.get("cliente") or "", "PEDIDO": int(dados["pedido"]),
                "VALOR": round(float(dados["valor"]), 2), "NF": dados.get("nf"), "VENDEDOR": dados.get("vendedor") or ""}
    return {"PAGO DATA": dados["data"], "1 VENCIMENTO": dados.get("primeiro_vencimento"),
            "PEDIDO": int(dados["pedido"]), "NF": dados.get("nf"), "CLIENTE": dados.get("cliente") or "",
            "VALOR": round(float(dados["valor"]), 2), "REDE/CIELO": dados.get("meio") or "REDE",
            "OBS": dados.get("observacao") or None}


def _chave(nome_coluna):
    """Cabeçalho da planilha -> chave de valores_da_linha (ou None se o sistema não preenche essa coluna)."""
    c = cabecalho(nome_coluna)
    if not c:
        return None
    if c in ("NFE", "NF", "NOTA FISCAL", "N NOTA FISCAL", "NO NOTA FISCAL") or c.endswith("NOTA FISCAL"):
        return "NF"
    if "VENCIMENTO" in c and c[:1] == "1":
        return "1 VENCIMENTO"
    if c in ("DATA", "PAGO DATA", "CLIENTE", "PEDIDO", "VALOR", "VENDEDOR", "REDE/CIELO", "OBS"):
        return c
    return None


def previa(tipo, dados):
    """[(coluna, valor)] na ordem da planilha, para mostrar antes de gravar (sem abrir a planilha)."""
    v = valores_da_linha(tipo, dados)
    return [(k, v[k]) for k in v if v[k] not in (None, "")]


def _linha_cabecalho(ws, obrigatorias, ate=10):
    for r in range(1, min(ws.max_row, ate) + 1):
        nomes = {cabecalho(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)}
        if all(o in nomes for o in obrigatorias):
            return r
    return None


def _vazia(ws, r, colunas):
    return all(ws.cell(r, c).value in (None, "") for c in colunas)


def _escrever(ws, r, colunas, valores, modelo):
    """Escreve a linha r: valores pelas colunas conhecidas; formato copiado da linha `modelo`."""
    for c, chave in colunas.items():
        cel = ws.cell(r, c)
        if modelo:
            ant = ws.cell(modelo, c)
            if ant.has_style:
                cel._style = copy(ant._style)
        if chave is None:
            continue
        valor = valores.get(chave)
        if valor in (None, ""):
            continue
        cel.value = valor
        if isinstance(valor, (date, datetime)) and "d" not in (cel.number_format or "").lower():
            cel.number_format = "dd/mm/yyyy"


def _gravar_avista(ws, valores):
    hdr = _linha_cabecalho(ws, ["DATA", "PEDIDO", "VALOR"])
    if hdr is None:
        raise NaoGravou("formato", f"A aba {ws.title.strip()} não tem o cabeçalho Data / Pedido / Valor.")
    colunas = {c: _chave(ws.cell(hdr, c).value) for c in range(1, ws.max_column + 1) if ws.cell(hdr, c).value}
    col_data = next(c for c, k in colunas.items() if k == "DATA")
    col_ped = next(c for c, k in colunas.items() if k == "PEDIDO")
    ultima = hdr
    for r in range(hdr + 1, ws.max_row + 1):
        if para_data(ws.cell(r, col_data).value) is not None:
            ultima = r
    for r in range(ultima + 1, ws.max_row + 1):
        if not _vazia(ws, r, range(1, ws.max_column + 1)):
            raise NaoGravou("aba_fechada", f"A aba {ws.title.strip()} já tem algo depois da última linha (linha {r}, "
                                           "provavelmente o TOTAL do mês fechado): lance à mão.")
    _sem_repetir(ws, range(hdr + 1, ultima + 1), col_ped, valores["PEDIDO"])
    nova = ultima + 1
    if not _vazia(ws, nova, colunas):
        raise NaoGravou("formato", f"A linha {nova} da aba {ws.title.strip()} não está vazia.")
    _escrever(ws, nova, colunas, valores, ultima if ultima > hdr else None)
    return nova


def _sem_repetir(ws, linhas, col_pedido, pedido):
    for r in linhas:
        if numero_pedido(ws.cell(r, col_pedido).value) == int(pedido):
            raise NaoGravou("ja_existe", f"O pedido {pedido} já está na aba {ws.title.strip()} (linha {r}): não lancei "
                                         "de novo.")


def _gravar_link(ws, valores):
    from openpyxl.utils import range_boundaries, get_column_letter

    tabela = next(iter(ws.tables.values()), None)
    if tabela is None:      # aba sem tabela do Excel: mesmo jeito da aba de entradas
        hdr = _linha_cabecalho(ws, ["PEDIDO", "VALOR"])
        if hdr is None:
            raise NaoGravou("formato", f"A aba {ws.title.strip()} não tem o cabeçalho Pedido / Valor.")
        return _gravar_sem_tabela(ws, hdr, valores)
    c1, r1, c2, r2 = range_boundaries(tabela.ref)
    colunas = {c: _chave(ws.cell(r1, c).value) for c in range(c1, c2 + 1)}
    col_ped = next((c for c, k in colunas.items() if k == "PEDIDO"), None)
    if col_ped is None or "VALOR" not in colunas.values():
        raise NaoGravou("formato", f"A tabela da aba {ws.title.strip()} não tem as colunas PEDIDO e VALOR.")
    # última linha com algo dentro da tabela (a tabela pode ter linhas vazias no fim)
    ultima = r1
    for r in range(r1 + 1, r2 + 1):
        if not _vazia(ws, r, colunas):
            ultima = r
    for r in range(max(ultima, r2) + 1, ws.max_row + 1):
        if not _vazia(ws, r, range(c1, c2 + 1)):
            raise NaoGravou("aba_fechada", f"A aba {ws.title.strip()} tem algo abaixo da tabela (linha {r}): lance à mão.")
    _sem_repetir(ws, range(r1 + 1, ultima + 1), col_ped, valores["PEDIDO"])
    nova = ultima + 1
    if not _vazia(ws, nova, colunas):
        raise NaoGravou("formato", f"A linha {nova} da aba {ws.title.strip()} não está vazia.")
    _escrever(ws, nova, colunas, valores, ultima if ultima > r1 else None)
    if nova > r2:
        tabela.ref = f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{nova}"
        if tabela.autoFilter is not None:
            tabela.autoFilter.ref = tabela.ref
    return nova


def _gravar_sem_tabela(ws, hdr, valores):
    colunas = {c: _chave(ws.cell(hdr, c).value) for c in range(1, ws.max_column + 1) if ws.cell(hdr, c).value}
    col_ped = next(c for c, k in colunas.items() if k == "PEDIDO")
    ultima = hdr
    for r in range(hdr + 1, ws.max_row + 1):
        if not _vazia(ws, r, colunas):
            ultima = r
    _sem_repetir(ws, range(hdr + 1, ultima + 1), col_ped, valores["PEDIDO"])
    nova = ultima + 1
    _escrever(ws, nova, colunas, valores, ultima if ultima > hdr else None)
    return nova


def _todas_as_celulas(caminho):
    from openpyxl import load_workbook

    wb = load_workbook(caminho, data_only=False)
    try:
        # ws._cells = só as células que existem no arquivo (07/12: a TÍTULOS LIQUIDADOS declara A1:XFD1048224, e
        # iter_rows() criaria bilhões de células vazias); mesmo resultado nas planilhas pequenas.
        return {ws.title: {k: c.value for k, c in ws._cells.items() if c.value is not None}
                for ws in wb.worksheets}, {ws.title: sorted(ws.tables.keys()) for ws in wb.worksheets}
    finally:
        wb.close()


def conferir(antes_caminho, depois_caminho, aba, linha):
    """Lista do que mudou além da linha nova (vazia = só a linha nova mudou). `linha`: número ou conjunto de linhas."""
    linhas = set(linha) if isinstance(linha, (set, frozenset, list, tuple, range)) else {linha}
    antes, tab_a = _todas_as_celulas(antes_caminho)
    depois, tab_d = _todas_as_celulas(depois_caminho)
    problemas = []
    if list(antes) != list(depois):
        problemas.append(f"abas diferentes: {list(antes)} -> {list(depois)}")
    if tab_a != tab_d:
        problemas.append(f"tabelas diferentes: {tab_a} -> {tab_d}")
    for nome in antes:
        a, d = antes.get(nome, {}), depois.get(nome, {})
        for k in set(a) | set(d):
            if nome == aba and k[0] in linhas:
                continue
            if a.get(k) != d.get(k):
                problemas.append(f"{nome} {k}: {a.get(k)!r} -> {d.get(k)!r}")
                if len(problemas) > 10:
                    return problemas
    return problemas


def gravar_linha(caminho, tipo, dados, pasta_backup, simular=False):
    """Grava a linha e devolve {'aba', 'linha', 'backup', 'simulacao'}. Não gravou: NaoGravou (planilha intacta)."""
    from openpyxl import load_workbook

    caminho = Path(caminho)
    if arquivo_trava(caminho).exists():
        raise NaoGravou("aberta", f"A planilha {caminho.name} está aberta no Excel de alguém (existe "
                                  f"{arquivo_trava(caminho).name}). O pagamento ficou salvo no sistema; tente de novo "
                                  "quando ela for fechada.")
    dia = dados["data"]
    wb = load_workbook(caminho)
    ws = achar_aba(wb, dia)
    if ws is None:
        wb.close()
        raise NaoGravou("sem_aba", f"A planilha {caminho.name} ainda não tem a aba {nome_aba(dia)}. O pagamento ficou "
                                   "salvo no sistema: crie a aba do mês (com o cabeçalho) e clique em gravar de novo.")
    valores = valores_da_linha(tipo, dados)
    linha = _gravar_avista(ws, valores) if tipo == AVISTA else _gravar_link(ws, valores)
    aba = ws.title
    pasta_backup = Path(pasta_backup)
    pasta_backup.mkdir(parents=True, exist_ok=True)
    backup = pasta_backup / f"{caminho.stem}_antes_pagamento_{datetime.now():%Y%m%d_%H%M%S}{caminho.suffix}"
    shutil.copy2(caminho, backup)
    temporario = (pasta_backup if simular else caminho.parent) / f"~tmp_{caminho.stem}_{os.getpid()}{caminho.suffix}"
    try:
        wb.save(temporario)
        wb.close()
        problemas = conferir(backup, temporario, aba, linha)
        if problemas:
            raise NaoGravou("conferencia", "A conferência depois de gravar achou diferença fora da linha nova; nada foi "
                                           "salvo. " + "; ".join(problemas[:3]))
        if not simular:
            if arquivo_trava(caminho).exists():
                raise NaoGravou("aberta", f"A planilha {caminho.name} foi aberta por alguém enquanto o sistema gravava; "
                                          "nada foi salvo. Tente de novo quando ela for fechada.")
            try:
                os.replace(temporario, caminho)
            except PermissionError:
                raise NaoGravou("aberta", f"A planilha {caminho.name} está em uso por outro computador; nada foi "
                                          "salvo. Tente de novo quando ela for fechada.") from None
    finally:
        if temporario.exists():
            temporario.unlink()
    return {"aba": aba.strip(), "linha": linha, "backup": str(backup), "simulacao": simular}


# ---------------------------------------------------------------- do registro (financeiro.db) para a planilha
def caminho_na_rede(tipo, dia, pasta=None):
    """Arquivo REAL da planilha (não a cópia do cache) na pasta CONTAS A RECEBER do ano do pagamento, ou None."""
    from .paths import pasta_contas_receber

    pasta = Path(pasta) if pasta else pasta_contas_receber(dia.year)
    try:
        achados = [p for p in pasta.glob(PLANILHAS[tipo]) if not p.name.startswith("~$")]
    except OSError:
        return None
    if tipo == AVISTA:      # "Entradas a vista BANCO 2026.xlsx": a do ano, se houver
        do_ano = [p for p in achados if str(dia.year) in p.name]
        achados = do_ano or achados
    return max(achados, key=lambda p: p.stat().st_mtime) if achados else None


def dados_do_registro(reg):
    """Linha do financeiro.db (dict) -> dados de gravar_linha."""
    nf = str(reg.get("nfs") or "").split(",")[0].strip()
    pv = reg.get("primeiro_vencimento")
    return {"data": date.fromisoformat(str(reg["data_pagamento"])[:10]), "pedido": int(reg["pedido"]),
            "nf": int(nf) if nf.isdigit() else None, "valor": float(reg["valor"]), "cliente": reg.get("cliente") or "",
            "vendedor": reg.get("vendedor") or "", "meio": reg.get("meio") if reg.get("meio") != "BANCO" else None,
            "primeiro_vencimento": date.fromisoformat(str(pv)[:10]) if pv else None,
            "observacao": reg.get("observacao") or None}


def gravar_registro(conn_fin, id_, pasta_backup, caminho=None):
    """Tenta levar o pagamento `id_` para a planilha. Devolve (gravou, mensagem). Não gravou: fica 'pendente' (ou
    'erro', se o problema é de formato) com o motivo, e pode ser tentado de novo."""
    from . import financeiro_db as FDB

    reg = conn_fin.execute("SELECT * FROM pagamentos_registrados WHERE id = ? AND desfeito_em IS NULL",
                           (int(id_),)).fetchone()
    if reg is None:
        return False, "Registro não encontrado (desfeito?)."
    reg = dict(reg)
    if reg["situacao"] == "gravado":
        return True, f"Já está na planilha (aba {reg['aba']}, linha {reg['linha']})."
    dados = dados_do_registro(reg)
    caminho = caminho or caminho_na_rede(reg["tipo"], dados["data"])
    if caminho is None:
        msg = (f"Não achei a planilha {PLANILHAS[reg['tipo']].replace('*', '…')} na pasta CONTAS A RECEBER de "
               f"{dados['data'].year} (rede fora do ar?). O pagamento ficou salvo no sistema.")
        FDB.marcar_pendente(conn_fin, id_, msg)
        return False, msg
    try:
        r = gravar_linha(caminho, reg["tipo"], dados, pasta_backup)
    except NaoGravou as e:
        FDB.marcar_pendente(conn_fin, id_, str(e), erro=e.motivo in ("formato", "conferencia"))
        return False, str(e)
    except OSError as e:
        msg = f"Não consegui abrir/gravar a planilha ({type(e).__name__}). O pagamento ficou salvo no sistema."
        FDB.marcar_pendente(conn_fin, id_, msg)
        return False, msg
    FDB.marcar_gravado(conn_fin, id_, caminho, r["aba"], r["linha"], r["backup"])
    return True, f"Gravado na planilha {Path(caminho).name}, aba {r['aba']}, linha {r['linha']}."
