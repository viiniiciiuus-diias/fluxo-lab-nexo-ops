"""Conferência CNAB x boletos (pedido do usuário, 06/11).

Todo dia seguinte ao faturamento o usuário gera o arquivo de REMESSA de
cobrança (Banco, CNAB 400) na pasta CONTAS A RECEBER\\ARQUIVOS CNAB
(`000159.txt`...). Aqui o arquivo é só LIDO e conferido contra:
- as notas que deveriam ter boleto (forma de pagamento boleto + parcelas no
  XML, sem condição que dispense; mesma regra do indicador de boletos);
- os boletos impressos na pasta CONTAS A RECEBER\\BOLETOS.

Layout Banco CNAB 400 (remessa), conferido no arquivo real de 06/11:
- header (tipo 0): posições 95-100 = data de geração DDMMAA;
- detalhe (tipo 1): 111-120 = nº do documento (NF com 9 dígitos + 1 dígito),
  121-126 = vencimento DDMMAA, 127-139 = valor (centavos), 151-156 = emissão.
"""

import os
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import pandas as pd

RE_ARQUIVO = re.compile(r"^\d{4,8}\.txt$", re.IGNORECASE)


def _data(ddmmaa):
    try:
        return datetime.strptime(ddmmaa, "%d%m%y").date()
    except ValueError:
        return None


def ler_remessa(caminho):
    """{'arquivo', 'gerado_em', 'titulos': [{'nf', 'vencimento', 'valor', 'emissao', 'nosso_numero'}]}"""
    linhas = Path(caminho).read_bytes().decode("latin-1").splitlines()
    if not linhas or not linhas[0].startswith("01REMESSA"):
        raise ValueError(f"{Path(caminho).name}: não é um arquivo de remessa CNAB 400.")
    titulos = []
    for l in linhas[1:]:
        if not l.startswith("1") or len(l) < 156:
            continue
        doc = l[110:120].strip()
        titulos.append({
            "nf": int(doc[:9]) if doc[:9].isdigit() else None,
            "documento": doc,
            "nosso_numero": l[62:70],
            "vencimento": _data(l[120:126]),
            "valor": int(l[126:139]) / 100 if l[126:139].strip().isdigit() else None,
            "emissao": _data(l[150:156]),
            "ocorrencia": l[108:110],
        })
    return {"arquivo": Path(caminho).name, "gerado_em": _data(linhas[0][94:100]), "titulos": titulos}


def ler_pasta(pasta):
    """Todas as remessas da pasta (mais nova primeiro). [] se a rede não responder."""
    try:
        nomes = [e for e in os.scandir(pasta) if e.is_file() and RE_ARQUIVO.match(e.name)]
    except OSError:
        return None
    remessas = []
    for e in sorted(nomes, key=lambda e: e.name, reverse=True):
        try:
            remessas.append(ler_remessa(e.path))
        except (OSError, ValueError):
            continue
    return remessas


def duplicatas_xml(conn, nfs):
    """{nf: [(vencimento, valor), ...]} lendo as duplicatas (<cobr><dup>) do XML de cada NF.

    O boleto cobra as DUPLICATAS, não o vNF: quando a nota de venda tem itens
    bonificados, o vNF é maior que a soma das parcelas (visto em 06/11: NFs
    281273, 281276 e 281277). O XML é achado pelo registro da importação
    (documentos_importados) e lido só para as NFs da remessa.
    """
    from defusedxml.ElementTree import fromstring

    from scripts.importar_incremental import fontes_padrao

    pastas = dict(fontes_padrao())
    ns = {"n": "http://www.portalfiscal.inf.br/nfe"}
    resultado = {}
    for nf in nfs:
        linhas = conn.execute(
            """SELECT d.fonte, d.nome FROM documentos_importados d JOIN notas n ON n.chave_nfe = d.chave
               WHERE d.tipo = 'nfe' AND CAST(n.numero AS INTEGER) = ? AND substr(n.chave_nfe, 7, 14) = '11444777000161'""",
            (int(nf),),
        ).fetchall()
        for fonte, nome in linhas:
            caminho = Path(pastas.get(fonte, "")) / nome
            try:
                raiz = fromstring(caminho.read_bytes())
            except (OSError, ValueError, Exception):
                continue
            dups = [(d.findtext("n:dVenc", namespaces=ns), float(d.findtext("n:vDup", "0", namespaces=ns)))
                    for d in raiz.findall(".//n:cobr/n:dup", ns)]
            resultado[int(nf)] = dups
            break
    return resultado


def conferir(remessa, todas, esperadas, boletos_pasta, duplicatas=None, conferidas=None):
    """Confere uma remessa.

    remessa: a do dia (ler_remessa); todas: todas as remessas (para achar NF repetida);
    esperadas: DataFrame de saude.boletos_pendentes(..., incluir_hoje=True) das notas
    emitidas no dia da remessa (colunas numero, valor_total, qtd_parcelas, situacao, condicao);
    boletos_pasta: {nf: quantidade} de saude.boletos_por_nf;
    duplicatas: {nf: [(vencimento, valor)]} do XML (duplicatas_xml). Sem ela,
    a soma é comparada com o vNF (menos preciso: bonificação entra no vNF).
    conferidas: {nf: motivo} marcadas à mão como certas (13/11): situação "conferido".
    Devolve DataFrame: nf, situacao, parcelas_xml, titulos_cnab, valor_nf, a_cobrar_xml, soma_cnab,
    boletos_na_pasta, detalhe.
    """
    conferidas = conferidas or {}
    duplicatas = duplicatas or {}
    por_nf = defaultdict(list)
    for t in remessa["titulos"]:
        if t["nf"] is not None:
            por_nf[t["nf"]].append(t)
    outras = defaultdict(list)
    for r in todas:
        if r["arquivo"] == remessa["arquivo"]:
            continue
        for t in r["titulos"]:
            if t["nf"] is not None:
                outras[t["nf"]].append(r["arquivo"])

    esperadas = esperadas[esperadas["situacao"] != "condição sem boleto"] if not esperadas.empty else esperadas
    info = {int(r.numero): r for r in esperadas.itertuples()} if not esperadas.empty else {}
    linhas = []
    for nf in sorted(set(por_nf) | set(info)):
        tit = por_nf.get(nf, [])
        e = info.get(nf)
        soma = round(sum(t["valor"] or 0 for t in tit), 2)
        parcelas = int(e.qtd_parcelas) if e is not None else None
        # "ATO + BOLETO" (12/11): a 1ª parcela é paga no ato e não vai para o CNAB
        esperados = parcelas
        if e is not None and pd.notna(getattr(e, "boletos_esperados", None)):
            esperados = int(e.boletos_esperados)
        no_ato = (parcelas - esperados) if parcelas is not None else 0
        valor_nf = float(e.valor_total) if e is not None else None
        na_pasta = boletos_pasta.get(nf)
        problemas = []
        dups = duplicatas.get(nf)
        if dups and no_ato:
            dups = sorted(dups)[no_ato:]     # tira a(s) parcela(s) do ato (vencimento mais cedo)
        a_cobrar = round(sum(v for _, v in dups), 2) if dups else None
        if not tit:
            problemas.append("boleto previsto, mas a NF não está no CNAB")
        else:
            if e is None:
                problemas.append("NF no CNAB sem boleto previsto no XML (confira a condição)")
            else:
                if esperados != len(tit):
                    problemas.append(f"{len(tit)} título(s) no CNAB x {esperados} boleto(s) esperado(s)"
                                     + (f" ({parcelas} parcelas, {no_ato} no ato)" if no_ato else ""))
                referencia, nome_ref = (a_cobrar, "duplicatas do XML") if a_cobrar is not None else (valor_nf, "valor da NF")
                if referencia is not None and abs(soma - referencia) > 0.05:
                    problemas.append(f"soma do CNAB R$ {soma:.2f} x {nome_ref} R$ {referencia:.2f}")
                if dups:
                    venc_xml = sorted((d, round(v, 2)) for d, v in dups)
                    venc_cnab = sorted((t["vencimento"].isoformat() if t["vencimento"] else "", round(t["valor"] or 0, 2))
                                       for t in tit)
                    if len(venc_xml) == len(venc_cnab) and venc_xml != venc_cnab:
                        problemas.append("vencimentos/valores das parcelas diferentes das duplicatas do XML")
            if na_pasta is None:
                problemas.append("sem PDF do boleto na pasta BOLETOS")
            elif na_pasta and na_pasta != len(tit):
                problemas.append(f"{na_pasta} boleto(s) na pasta x {len(tit)} no CNAB")
            if outras.get(nf):
                problemas.append(f"NF também em {', '.join(sorted(set(outras[nf])))} (boleto em dobro?)")
        linhas.append({
            "nf": nf, "situacao": "ok" if not problemas else ("conferido" if nf in conferidas else "conferir"),
            "parcelas_xml": parcelas, "titulos_cnab": len(tit), "valor_nf": valor_nf,
            "a_cobrar_xml": a_cobrar, "soma_cnab": soma if tit else None, "boletos_na_pasta": na_pasta,
            "detalhe": "; ".join(problemas) + (f" · conferido à mão: {conferidas[nf]}"
                                                 if problemas and nf in conferidas and conferidas[nf] else ""),
        })
    return pd.DataFrame(linhas, columns=["nf", "situacao", "parcelas_xml", "titulos_cnab", "valor_nf",
                                         "a_cobrar_xml", "soma_cnab", "boletos_na_pasta", "detalhe"])


def dia_de_emissao(remessa):
    """Dia de faturamento das notas da remessa (a emissão mais comum; senão o dia anterior à geração)."""
    datas = [t["emissao"] for t in remessa["titulos"] if t["emissao"]]
    if datas:
        return max(set(datas), key=datas.count)
    g = remessa["gerado_em"]
    return date.fromordinal(g.toordinal() - 1) if g else None


def dias_de_emissao(remessa):
    """27/11 (usuário): TODOS os dias de faturamento das notas da remessa, em ordem. Quando a remessa de um dia não é
    gerada, a do dia seguinte leva os boletos dos dois dias (000169: 24/11 e 25/11). Antes só o dia mais comum era
    conferido e as NFs do outro dia apareciam como "sem boleto previsto" (tinham de ser marcadas à mão)."""
    datas = sorted({t["emissao"] for t in remessa["titulos"] if t["emissao"]})
    if datas:
        return datas
    dia = dia_de_emissao(remessa)
    return [dia] if dia else []


def texto_dias(dias):
    """"24/11/2026" ou "24/11/2026 e 25/11/2026" (ou "24/11, 25/11 e 26/11/2026")."""
    if not dias:
        return "—"
    if len(dias) == 1:
        return f"{dias[0]:%d/%m/%Y}"
    return ", ".join(f"{d:%d/%m}" for d in dias[:-1]) + f" e {dias[-1]:%d/%m/%Y}"


def faltando_no_cnab(esperadas, remessas, conferidas=()):
    """Notas com boleto que não estão em NENHUMA remessa CNAB (pedido do usuário, 17/11).

    A conferência de uma remessa só vê o que está dentro do arquivo; se a remessa do dia
    não foi gerada, nada avisava. `esperadas`: saída de `saude.boletos_pendentes` (já só
    notas emitidas antes de hoje: o CNAB é gerado no dia seguinte ao faturamento). Fica
    de fora: condição sem boleto, boleto conferido à mão e NF conferida à mão (OK) em
    `conferidas` (ex.: boleto gerado direto no banco, que não vai no CNAB)."""
    colunas = ["numero", "data", "destinatario", "boletos_esperados"]
    if esperadas is None or esperadas.empty or remessas is None:
        return pd.DataFrame(columns=colunas)
    no_cnab = {t["nf"] for r in remessas for t in r["titulos"] if t["nf"]}
    base = esperadas[(esperadas["boletos_esperados"] > 0)
                     & ~esperadas["situacao"].isin(["condição sem boleto", "conferido"])]
    numeros = base["numero"].astype(int)
    falta = base[~numeros.isin(no_cnab) & ~numeros.isin(set(int(n) for n in conferidas))]
    return falta[colunas].sort_values("numero").reset_index(drop=True)


# Antes de 05/11 a pasta PEDIDOS não tinha todos os pedidos: sem o pedido não se sabe a condição de
# pagamento, e notas de outubro (281082...281190) apareceriam sem estar realmente pendentes.
CNAB_DESDE = date(2026, 11, 5)


def inicio_das_remessas(remessas, hoje, dias=30, desde=CNAB_DESDE):
    """Primeiro dia conferido: a emissão da remessa mais antiga da pasta, no máximo `dias` atrás e
    nunca antes de `desde`."""
    dias_rem = [d for d in (dia_de_emissao(r) for r in remessas or []) if d]
    limite = date.fromordinal(hoje.toordinal() - dias)
    inicio = max(min(dias_rem), limite) if dias_rem else limite
    return max(inicio, desde) if desde else inicio


def mensagem_remessa(faltando, hoje=None):
    """Texto para copiar e mandar a quem gera a remessa (usuário, 25/11; agrupado por dia em 26/11):

        Boletos impressos em 24/11

        CLIENTE | 281404 | 3B

        Boletos impressos em 25/11

        OUTRO CLIENTE | 281410 | 1B

    Um bloco por dia de emissão da NF (o boleto é impresso no mesmo dia do faturamento), uma linha por NF (ordem da
    NF), B = quantidade de boletos esperados. Vazio se não houver nota. `hoje` não é mais usado (fica por compatibilidade)."""
    if faltando is None or faltando.empty:
        return ""
    df = faltando.assign(_dia=pd.to_datetime(faltando["data"].astype(str).str[:10], errors="coerce"))
    blocos = []
    for dia, grupo in df.sort_values(["_dia", "numero"]).groupby("_dia", sort=True, dropna=False):
        titulo = f"Boletos impressos em {dia:%d/%m}" if pd.notna(dia) else "Boletos impressos (data não lida)"
        linhas = [f"{str(r.destinatario or '').strip()} | {int(r.numero)} | {int(r.boletos_esperados)}B"
                  for r in grupo.itertuples()]
        blocos.append(titulo + "\n\n" + "\n".join(linhas))
    return "\n\n".join(blocos)
