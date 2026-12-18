"""Notas de devolução emitidas pelo CLIENTE (Devoluções, etapa 2; 11/12, pedido do usuário).

Quando o cliente devolve mercadoria, ele emite uma nota fiscal de devolução (NFD: natureza DEVOLUCAO, finalidade 4) contra
a Nexo Ops, e o usuário salva o XML e/ou a DANFE em FATURAMENTO\\NOTAS DEVOLUÇÃO CLIENTE (nomes como
"NFD 4.249 - REF. NFE 281200.xml"). A NFD traz a chave da nota da Nexo Ops que está sendo devolvida (refNFe), e é por ela que o
vínculo é feito (o nome do arquivo só é usado se não houver chave).

Só leitura: lê a pasta (XML de preferência; DANFE em PDF quando não há XML da mesma nota), liga cada NFD à NF da Nexo Ops e diz
o que o sistema já sabe dela:
- troca registrada (utils/trocas.py: a Nexo Ops refez a nota);
- recusa registrada (utils/recusas.py);
- sem tratamento: a NF devolvida continua somando no faturamento. O que fazer nesse caso é decisão do usuário (pergunta
  aberta desde 10/11 para as devoluções com XML); por isso aqui nada é alterado.
Total ou parcial: pelos itens (código + quantidade) quando há XML; sem itens, pelo valor.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[3] / "demo_dados" / "rede")   # portfólio
CNPJ_MATRIZ = "11444777000161"
MODELO_PASTA = REDE_DEMO + "/{ano}/FATURAMENTO/NOTAS DEVOLUÇÃO CLIENTE"
NS = "{http://www.portalfiscal.inf.br/nfe}"
TOLERANCIA = 0.05          # R$: diferença de arredondamento aceita para "valor igual"

TOTAL = "total"
PARCIAL = "parcial"
SEM_TRATAMENTO = "sem tratamento no sistema"

COLUNAS = ["NF do cliente", "NF devolvida", "Situação no sistema", "Devolução", "Valor da devolução", "Soma no faturamento",
           "Cliente", "Emissão", "Valor da NF", "Emissão da NF", "Itens devolvidos", "Fonte", "Arquivo"]

RE_CHAVE = re.compile(r"(?<!\d)\d{4}(?:\s*\d{4}){10}(?!\d)")
RE_REF_NOME = re.compile(r"REF\.?\s*NF-?E?\s*(\d{5,9})", re.I)
RE_NFD_NOME = re.compile(r"NFD\s*([\d.]+)", re.I)


def pasta(ano=None):
    if os.environ.get("FATURAMENTO_DEVOLUCOES"):
        return Path(os.environ["FATURAMENTO_DEVOLUCOES"])
    return Path(MODELO_PASTA.format(ano=ano or datetime.now().year))


def nf_da_chave(chave):
    """Número da NF (int) dentro da chave de 44 dígitos (posições 26 a 34)."""
    return int(chave[25:34])


def cnpj_da_chave(chave):
    return chave[6:20]


def _num(txt):
    try:
        return float(txt)
    except (TypeError, ValueError):
        return None


def _brl(txt):
    """'3.986,68' -> 3986.68"""
    try:
        return float(txt.replace(".", "").replace(",", "."))
    except (AttributeError, ValueError):
        return None


def ler_xml(caminho):
    """Dicionário da NFD a partir do XML; None se o arquivo não for uma NF-e."""
    from defusedxml import ElementTree as ET

    raiz = ET.parse(caminho).getroot()
    inf = raiz.find(f".//{NS}infNFe")
    if inf is None:
        return None

    def t(caminho_tag, base=inf):
        e = base.find("/".join(NS + s for s in caminho_tag.split("/")))
        return e.text.strip() if e is not None and e.text else ""

    chave = (inf.get("Id") or "")[3:]
    prot = raiz.find(f".//{NS}protNFe/{NS}infProt")
    itens = []
    for det in inf.findall(f"{NS}det"):
        prod = det.find(f"{NS}prod")
        itens.append({"codigo": t("cProd", prod), "descricao": t("xProd", prod), "cfop": t("CFOP", prod),
                      "qtd": _num(t("qCom", prod)) or 0.0, "valor": _num(t("vProd", prod)) or 0.0})
    return {
        "chave": chave, "numero": int(t("ide/nNF") or 0), "serie": t("ide/serie"), "emissao": t("ide/dhEmi")[:19],
        "emitente_cnpj": t("emit/CNPJ") or t("emit/CPF"), "emitente_nome": t("emit/xNome"),
        "natureza": t("ide/natOp"), "finalidade": t("ide/finNFe"),
        "valor": _num(t("total/ICMSTot/vNF")),
        "refs": [e.text.strip() for e in inf.findall(f"{NS}ide/{NS}NFref/{NS}refNFe") if e.text],
        "itens": itens, "autorizada": prot is not None and prot.findtext(f"{NS}cStat") in ("100", "150"),
        "fonte": "XML", "arquivo": Path(caminho).name,
    }


def ler_pdf(caminho):
    """Dicionário da NFD a partir da DANFE em PDF (texto, sem OCR). A 1ª chave que não é da Nexo Ops é a da NFD; as chaves da Nexo Ops
    são as notas referenciadas. Sem chave da Nexo Ops no texto, usa o "REF. NFE n" do nome do arquivo."""
    import fitz

    with fitz.open(caminho) as doc:
        texto = "\n".join(p.get_text() for p in doc)
    chaves = []
    for m in RE_CHAVE.finditer(texto):
        ch = re.sub(r"\s", "", m.group(0))
        if ch[20:22] == "55" and ch not in chaves:
            chaves.append(ch)
    da_nfd = next((c for c in chaves if cnpj_da_chave(c) != CNPJ_MATRIZ), "")
    refs = [c for c in chaves if cnpj_da_chave(c) == CNPJ_MATRIZ]
    nome = Path(caminho).name
    ref_nome = RE_REF_NOME.search(nome)
    numero = nf_da_chave(da_nfd) if da_nfd else None
    if numero is None:
        m = RE_NFD_NOME.search(nome)
        numero = int(m.group(1).replace(".", "")) if m else None
    valor = None
    m = re.search(r"VALOR\s+TOTAL\s+DA\s+NOTA\s*\n?\s*([\d.]+,\d{2})", texto, re.I)
    if m:
        valor = _brl(m.group(1))
    data = re.search(r"(\d{2}/\d{2}/\d{4})", texto)
    emissao = ""
    if data:
        try:
            emissao = datetime.strptime(data.group(1), "%d/%m/%Y").strftime("%Y-%m-%dT00:00:00")
        except ValueError:
            emissao = ""
    return {
        "chave": da_nfd, "numero": numero, "serie": "", "emissao": emissao,
        "emitente_cnpj": cnpj_da_chave(da_nfd) if da_nfd else "", "emitente_nome": "", "natureza": "", "finalidade": "",
        "valor": valor, "refs": refs, "ref_pelo_nome": int(ref_nome.group(1)) if ref_nome else None,
        "itens": [], "autorizada": None, "fonte": "DANFE (PDF)", "arquivo": nome,
    }


def assinatura(caminho_pasta=None):
    """Nome, tamanho e data dos arquivos (chave do cache da página); None se a pasta não abre."""
    p = Path(caminho_pasta or pasta())
    try:
        return tuple(sorted((e.name, e.stat().st_size, int(e.stat().st_mtime)) for e in os.scandir(p) if e.is_file()))
    except OSError:
        return None


def ler_pasta(caminho_pasta=None):
    """(devoluções, erros). Uma NFD por chave (o XML vale mais que o PDF da mesma nota); só a pasta, sem subpastas."""
    p = Path(caminho_pasta or pasta())
    xmls, pdfs, erros = [], [], []
    for arq in sorted(p.iterdir()):
        if not arq.is_file():
            continue
        ext = arq.suffix.lower()
        try:
            if ext == ".xml":
                d = ler_xml(arq)
                if d is None:
                    erros.append((arq.name, "não é uma NF-e"))
                else:
                    xmls.append(d)
            elif ext == ".pdf":
                pdfs.append(ler_pdf(arq))
        except Exception as e:          # arquivo corrompido não para a leitura dos outros
            erros.append((arq.name, f"não foi possível ler ({type(e).__name__})"))
    vistos = {d["chave"] for d in xmls if d["chave"]}
    vistos_num = {(d["emitente_cnpj"][:8], d["numero"]) for d in xmls}
    devs = list(xmls)
    for d in pdfs:
        if d["chave"] and d["chave"] in vistos:
            continue
        if not d["chave"] and (d["emitente_cnpj"][:8], d["numero"]) in vistos_num:
            continue
        devs.append(d)
        if d["chave"]:
            vistos.add(d["chave"])
    return devs, erros


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (nome,)).fetchone()


def _tipo_devolucao(dev, nota, itens_nota):
    """total / parcial / '?' comparando com a NF da Nexo Ops."""
    if dev["itens"] and itens_nota:
        dev_q, nf_q = {}, {}
        for i in dev["itens"]:
            dev_q[i["codigo"]] = dev_q.get(i["codigo"], 0) + float(i["qtd"] or 0)
        for cod, qtd in itens_nota:
            nf_q[cod or ""] = nf_q.get(cod or "", 0) + float(qtd or 0)
        if all(abs(dev_q.get(c, 0) - q) < 1e-6 for c, q in nf_q.items()) and set(dev_q) <= set(nf_q):
            return TOTAL
        return PARCIAL
    if dev["valor"] is not None and nota is not None and nota["valor"] is not None:
        return TOTAL if abs(dev["valor"] - nota["valor"]) <= TOLERANCIA else PARCIAL
    return "?"


def visao(conn, devolucoes):
    """DataFrame com as COLUNAS: uma linha por (NFD, NF da Nexo Ops devolvida), da devolução mais nova para a mais antiga."""
    trocas = {}
    if _tem(conn, "notas_troca"):
        for nf, orig in conn.execute("SELECT nf, nf_original FROM notas_troca WHERE desfeito_em IS NULL"):
            if orig is not None:
                trocas[int(orig)] = int(nf)
    recusas = set()
    if _tem(conn, "devolucoes_sem_xml"):
        recusas = {int(r[0]) for r in conn.execute("SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL")}
    linhas = []
    for d in devolucoes:
        nfs = [nf_da_chave(c) for c in d["refs"] if cnpj_da_chave(c) == CNPJ_MATRIZ]
        if not nfs and d.get("ref_pelo_nome"):
            nfs = [d["ref_pelo_nome"]]
        for nf in (nfs or [None]):
            nota, itens_nota = None, []
            if nf is not None:
                r = conn.execute(
                    "SELECT id, data, valor_total, status, destinatario FROM notas WHERE CAST(numero AS INTEGER) = ? "
                    "AND substr(chave_nfe, 7, 14) = ? ORDER BY status = 'AUTORIZADA' DESC LIMIT 1", (nf, CNPJ_MATRIZ)).fetchone()
                if r:
                    nota = {"id": r[0], "data": r[1], "valor": r[2], "status": r[3], "cliente": r[4]}
                    cols = {c[1] for c in conn.execute("PRAGMA table_info(itens)")}
                    cod = "codigo" if "codigo" in cols else "produto"
                    itens_nota = conn.execute(f"SELECT {cod}, qtd FROM itens WHERE nota_id = ?", (r[0],)).fetchall()
            if nf is None:
                situ, soma = "sem NF da Nexo Ops referenciada", ""
            elif nota is None:
                situ, soma = "NF devolvida fora do banco (anterior ao sistema?)", ""
            elif nota["status"] != "AUTORIZADA":
                situ, soma = f"NF devolvida está {nota['status'].lower()}", "não"
            elif nf in trocas:
                situ, soma = f"troca registrada: NF nova {trocas[nf]}", "sim (a NF nova não soma)"
            elif nf in recusas:
                situ, soma = "registrada como recusa", "não"
            else:
                situ, soma = SEM_TRATAMENTO, "sim"
            itens_txt = "; ".join(f"{i['codigo']} x{i['qtd']:g}" for i in d["itens"]) if d["itens"] else ""
            linhas.append({
                "NF do cliente": d["numero"], "Emissão": d["emissao"] or None,
                "Cliente": (nota or {}).get("cliente") or d["emitente_nome"] or "",
                "Valor da devolução": d["valor"], "NF devolvida": nf,
                "Emissão da NF": (nota or {}).get("data"), "Valor da NF": (nota or {}).get("valor"),
                "Devolução": _tipo_devolucao(d, nota, itens_nota) if nota else "?",
                "Situação no sistema": situ, "Soma no faturamento": soma, "Itens devolvidos": itens_txt,
                "Fonte": d["fonte"], "Arquivo": d["arquivo"]})
    df = pd.DataFrame(linhas, columns=COLUNAS)
    for c in ("NF do cliente", "NF devolvida"):
        df[c] = pd.array(pd.to_numeric(df[c], errors="coerce"), dtype="Int64")
    for c in ("Emissão", "Emissão da NF"):
        df[c] = pd.to_datetime(df[c].astype(str).str.slice(0, 19), errors="coerce")
    for c in ("Valor da devolução", "Valor da NF"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values(["Emissão", "NF do cliente"], ascending=False, na_position="last").reset_index(drop=True)
