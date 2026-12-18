"""Leitura de XMLs de NF-e e gravação no banco do dashboard.

Três caminhos usam este módulo:
- importação incremental (scripts/importar_incremental.py): TEMP BKP + data/;
- botão "Processar XMLs" do dashboard (upload);
- `python -m scripts.processar_xml` (pasta data/ inteira; o run_analysis.py
  antigo foi para o arquivo morto em 06/11).

Regras de status (corrigem o bug de "cancelada voltando para AUTORIZADA"):
- o status vem do cStat do protNFe (100/150 autorizada, 110/301/302... denegada);
- um cancelamento homologado (evento 110111, cStat 135/155) fica gravado em
  eventos_nfe e vale para sempre, mesmo que o XML da NF seja reimportado depois;
- uma nota CANCELADA nunca volta a AUTORIZADA.
"""

import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
# Leitura segura de XML vindo de fora (pastas de rede, upload): recusa DTD,
# entidades e referências externas (ataques "billion laughs"/XXE). A NF-e real
# não usa nada disso, então nenhum XML legítimo é recusado.
from defusedxml.ElementTree import fromstring as ler_xml_seguro

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils.db import get_connection, log_import, migrar_schema, now_iso
from dashboard.utils.paths import DATA_DIR, EXCEL_PATH, UPLOAD_DIR, ensure_project_dirs


NS = {"nfe": "http://www.portalfiscal.inf.br/nfe"}

# Códigos de situação da SEFAZ (cStat) usados na decisão do status.
CSTAT_AUTORIZADA = {"100", "150"}
CSTAT_CANCELADA = {"101", "151"}  # protNFe de nota já cancelada
CSTAT_DENEGADA = {"110", "205", "301", "302", "303"}
CSTAT_EVENTO_HOMOLOGADO = {"135", "136", "155"}
CSTAT_INUTILIZACAO_HOMOLOGADA = {"102"}

TP_EVENTO_CANCELAMENTO = "110111"
STATUS_FORA_DE_VENDA = {"CANCELADA", "DENEGADA"}


def classificar_operacao(cfop):
    cfop = str(cfop or "")
    if cfop.startswith(("120", "220", "141", "241")):
        return "DEVOLUCAO"
    if cfop.startswith(("515", "615")):
        return "TRANSFERENCIA"
    if cfop.startswith(("5910", "6910")):
        return "BONIFICACAO"
    if cfop.startswith(("510", "610", "540", "640")):
        return "VENDA"
    return "OUTROS"


def safe_text(elemento):
    return elemento.text.strip() if elemento is not None and elemento.text else ""


def safe_float(elemento):
    try:
        return float(safe_text(elemento) or 0)
    except ValueError:
        return 0


def safe_filename(filename):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", filename or "arquivo.xml")[:160]


def find(root, path):
    return root.find(path, NS)


def texto(root, path):
    return safe_text(find(root, path))


def tag_local(elemento):
    return elemento.tag.rsplit("}", 1)[-1]


def get_chave_nfe(root):
    chave = find(root, ".//nfe:protNFe/nfe:infProt/nfe:chNFe")
    if chave is not None and chave.text:
        return chave.text.strip()

    infnfe = find(root, ".//nfe:infNFe")
    if infnfe is None:
        return ""
    return infnfe.attrib.get("Id", "").replace("NFe", "").strip()


def status_pelo_cstat(cstat):
    if cstat in CSTAT_CANCELADA:
        return "CANCELADA"
    if cstat in CSTAT_DENEGADA:
        return "DENEGADA"
    if cstat in CSTAT_AUTORIZADA:
        return "AUTORIZADA"
    # Sem protNFe (XML sem protocolo) ou código inesperado: mantém o
    # comportamento antigo (AUTORIZADA) e guarda a origem para conferência.
    return "AUTORIZADA"


# =========================================================
# LEITURA DOS XMLs
# =========================================================

def parse_evento(root, filename=""):
    tp_evento = texto(root, ".//nfe:infEvento/nfe:tpEvento")
    cstat = texto(root, ".//nfe:retEvento/nfe:infEvento/nfe:cStat")
    evento = {
        "chave_nfe": texto(root, ".//nfe:infEvento/nfe:chNFe"),
        "tp_evento": tp_evento,
        "descricao": texto(root, ".//nfe:detEvento/nfe:descEvento"),
        "n_seq_evento": int(texto(root, ".//nfe:infEvento/nfe:nSeqEvento") or 1),
        "data_evento": texto(root, ".//nfe:infEvento/nfe:dhEvento"),
        "cstat": cstat,
        "protocolo": texto(root, ".//nfe:retEvento/nfe:infEvento/nfe:nProt"),
        "justificativa": texto(root, ".//nfe:detEvento/nfe:xJust"),
        "correcao": texto(root, ".//nfe:detEvento/nfe:xCorrecao"),
        "tp_amb": texto(root, ".//nfe:infEvento/nfe:tpAmb"),
        "cnpj": texto(root, ".//nfe:infEvento/nfe:CNPJ"),
        "arquivo": filename,
    }
    if not evento["chave_nfe"] or not tp_evento:
        raise ValueError("Evento sem chave da NF-e ou sem tipo de evento.")
    homologado = cstat in CSTAT_EVENTO_HOMOLOGADO
    kind = "cancelamento" if tp_evento == TP_EVENTO_CANCELAMENTO else "evento"
    return {
        "kind": kind,
        "chave_nfe": evento["chave_nfe"],
        "evento": evento,
        "homologado": homologado,
        "message": f"Evento {tp_evento} da chave {evento['chave_nfe']} (cStat {cstat or 'sem retorno'})",
    }


def parse_inutilizacao(root, filename=""):
    tag = tag_local(root)
    if tag == "inutNFe":
        # Só o pedido enviado à SEFAZ: não prova que a faixa foi inutilizada.
        return {
            "kind": "pedido_inutilizacao",
            "message": "Pedido de inutilização (sem retorno da SEFAZ): ignorado.",
        }
    inf = find(root, ".//nfe:retInutNFe/nfe:infInut") if tag == "procInutNFe" else find(root, "nfe:infInut")
    if inf is None:
        inf = find(root, ".//nfe:infInut")
    if inf is None:
        raise ValueError("XML de inutilização sem infInut.")
    dados = {
        "cnpj": texto(inf, "nfe:CNPJ"),
        "modelo": texto(inf, "nfe:mod"),
        "serie": texto(inf, "nfe:serie"),
        "ano": texto(inf, "nfe:ano"),
        "n_ini": int(texto(inf, "nfe:nNFIni") or 0),
        "n_fin": int(texto(inf, "nfe:nNFFin") or 0),
        "data": texto(inf, "nfe:dhRecbto"),
        "cstat": texto(inf, "nfe:cStat"),
        "protocolo": texto(inf, "nfe:nProt"),
        "justificativa": texto(root, ".//nfe:inutNFe/nfe:infInut/nfe:xJust") or texto(inf, "nfe:xJust"),
        "tp_amb": texto(inf, "nfe:tpAmb"),
        "arquivo": filename,
    }
    homologada = dados["cstat"] in CSTAT_INUTILIZACAO_HOMOLOGADA
    return {
        "kind": "inutilizacao",
        "inutilizacao": dados,
        "homologada": homologada,
        "message": f"Inutilização {dados['n_ini']}-{dados['n_fin']} (cStat {dados['cstat']})",
    }


def parse_pagamento(root):
    """Forma de pagamento (tPag, ex.: 15 = boleto) e parcelas (<cobr><dup>)."""
    formas = [safe_text(e) for e in root.findall(".//nfe:pag/nfe:detPag/nfe:tPag", NS)]
    if not formas:  # leiaute antigo: tPag direto em <pag>
        formas = [safe_text(e) for e in root.findall(".//nfe:pag/nfe:tPag", NS)]
    vencimentos = sorted(
        safe_text(d.find("nfe:dVenc", NS)) for d in root.findall(".//nfe:cobr/nfe:dup", NS)
    )
    return {
        "forma_pagamento": ",".join(sorted({f for f in formas if f})),
        "qtd_parcelas": len(vencimentos),
        "primeiro_vencimento": vencimentos[0] if vencimentos else "",
    }


def parse_duplicatas(root):
    """Parcelas da cobrança (<cobr><dup>): [{'n_dup', 'vencimento', 'valor'}] na ordem do XML (banco v17, 02/12:
    painel financeiro). O boleto cobra a duplicata, não o vNF (nota com bonificado: vNF > soma das parcelas)."""
    return [{"n_dup": safe_text(d.find("nfe:nDup", NS)), "vencimento": safe_text(d.find("nfe:dVenc", NS)),
             "valor": safe_float(d.find("nfe:vDup", NS))}
            for d in root.findall(".//nfe:cobr/nfe:dup", NS)]


def parse_transporte(transp):
    """Grupo <transp>: modalidade do frete (0 = CIF/remetente, 1 = FOB/destinatário,
    9 = sem frete...), CNPJ da transportadora e volumes (soma dos <vol>)."""
    vazio = {"cnpj": "", "mod_frete": "", "qtd_volumes": None, "especie": "", "peso_bruto": None, "peso_liquido": None}
    if transp is None:
        return vazio
    vols = transp.findall("nfe:vol", NS)

    def soma(tag, inteiro=False):
        valores = [safe_text(v.find(f"nfe:{tag}", NS)) for v in vols]
        valores = [x for x in valores if x]
        if not valores:
            return None
        total = sum(float(x) for x in valores)
        return int(round(total)) if inteiro else round(total, 3)

    especies = sorted({safe_text(v.find("nfe:esp", NS)) for v in vols} - {""})
    return {
        "cnpj": safe_text(transp.find("nfe:transporta/nfe:CNPJ", NS)) or safe_text(transp.find("nfe:transporta/nfe:CPF", NS)),
        "mod_frete": safe_text(transp.find("nfe:modFrete", NS)),
        "qtd_volumes": soma("qVol", inteiro=True),
        "especie": ", ".join(especies),
        "peso_bruto": soma("pesoB"),
        "peso_liquido": soma("pesoL"),
    }


def parse_xml_bytes(xml_bytes, filename="", canceladas=None):
    canceladas = canceladas or set()
    root = ler_xml_seguro(xml_bytes)
    tag = tag_local(root)

    if tag in ("procEventoNFe", "evento", "envEvento") or find(root, ".//nfe:infEvento/nfe:tpEvento") is not None:
        return parse_evento(root, filename)

    if tag in ("retInutNFe", "procInutNFe", "inutNFe"):
        return parse_inutilizacao(root, filename)

    if find(root, ".//nfe:infNFe") is None:
        raise ValueError(f"XML não é NF-e, evento nem inutilização (raiz <{tag}>).")

    numero = find(root, ".//nfe:ide/nfe:nNF")
    data = find(root, ".//nfe:ide/nfe:dhEmi")
    chave_nfe = get_chave_nfe(root)
    if not chave_nfe:
        raise ValueError("Não foi possível identificar a chave da NF-e.")

    cstat = texto(root, ".//nfe:protNFe/nfe:infProt/nfe:cStat")
    status = "CANCELADA" if chave_nfe in canceladas else status_pelo_cstat(cstat)

    emit = find(root, ".//nfe:emit")
    emit_nome = emit.find("nfe:xNome", NS) if emit is not None else None
    emit_cnpj = emit.find("nfe:CNPJ", NS) if emit is not None else None
    emit_end = emit.find("nfe:enderEmit", NS) if emit is not None else None
    emit_cidade = emit_end.find("nfe:xMun", NS) if emit_end is not None else None
    emit_uf = emit_end.find("nfe:UF", NS) if emit_end is not None else None

    dest = find(root, ".//nfe:dest")
    dest_nome = dest.find("nfe:xNome", NS) if dest is not None else None
    dest_cnpj = dest.find("nfe:CNPJ", NS) if dest is not None else None
    dest_cpf = dest.find("nfe:CPF", NS) if dest is not None else None
    dest_end = dest.find("nfe:enderDest", NS) if dest is not None else None
    dest_cidade = dest_end.find("nfe:xMun", NS) if dest_end is not None else None
    dest_uf = dest_end.find("nfe:UF", NS) if dest_end is not None else None

    doc_dest = safe_text(dest_cnpj) or safe_text(dest_cpf)
    tipo_doc = "CNPJ" if safe_text(dest_cnpj) else ("CPF" if safe_text(dest_cpf) else "")

    total = find(root, ".//nfe:ICMSTot/nfe:vNF")
    desconto = find(root, ".//nfe:ICMSTot/nfe:vDesc")
    frete = find(root, ".//nfe:ICMSTot/nfe:vFrete")
    outros = find(root, ".//nfe:ICMSTot/nfe:vOutro")

    nota = {
        "arquivo": filename,
        "numero": safe_text(numero),
        "chave_nfe": chave_nfe,
        "data": safe_text(data),
        "emitente": safe_text(emit_nome),
        "cnpj_emitente": safe_text(emit_cnpj),
        "cidade_emit": safe_text(emit_cidade),
        "uf_emit": safe_text(emit_uf),
        "destinatario": safe_text(dest_nome),
        "documento_destinatario": doc_dest,
        "tipo_documento": tipo_doc,
        "cidade_dest": safe_text(dest_cidade),
        "uf_dest": safe_text(dest_uf),
        "valor_total": safe_float(total),
        "desconto": safe_float(desconto),
        "frete": safe_float(frete),
        "outras_despesas": safe_float(outros),
        "status": status,
        "cstat": cstat,
        "protocolo": texto(root, ".//nfe:protNFe/nfe:infProt/nfe:nProt"),
        "tp_amb": texto(root, ".//nfe:ide/nfe:tpAmb"),
        "status_origem": f"cStat {cstat}" if cstat else "XML sem protocolo",
        **parse_pagamento(root),
        "cep_dest": safe_text(dest_end.find("nfe:CEP", NS)) if dest_end is not None else "",
    }

    cliente = {
        "documento": doc_dest,
        "tipo_documento": tipo_doc,
        "razao_social": safe_text(dest_nome),
        "cidade": safe_text(dest_cidade),
        "uf": safe_text(dest_uf),
    }

    transp = find(root, ".//nfe:transp")
    transportadora = transp.find(".//nfe:xNome", NS) if transp is not None else None
    transporte = {
        "numero": safe_text(numero),
        "transportadora": safe_text(transportadora),
        **parse_transporte(transp),
    }

    itens = []
    impostos = []
    for det in root.findall(".//nfe:det", NS):
        prod = det.find("nfe:prod", NS)
        if prod is None:
            continue

        def get_text(tag):
            return safe_text(prod.find(f"nfe:{tag}", NS))

        def get_float(tag):
            return safe_float(prod.find(f"nfe:{tag}", NS))

        valor = get_float("vProd")
        desconto_item = get_float("vDesc")
        cfop = get_text("CFOP")
        unidade = get_text("uCom") or get_text("uTrib")
        produto = get_text("xProd")

        itens.append(
            {
                "numero": safe_text(numero),
                "produto": produto,
                "codigo": get_text("cProd"),
                "ean": get_text("cEAN"),
                "qtd": get_float("qCom"),
                "unidade": unidade,
                "valor_bruto": valor,
                "desconto_item": desconto_item,
                "valor_liquido": valor - desconto_item,
                "ncm": get_text("NCM"),
                "cfop": cfop,
                "tipo_operacao": status if status in STATUS_FORA_DE_VENDA else classificar_operacao(cfop),
            }
        )

        imposto = det.find("nfe:imposto", NS)
        if imposto is not None:
            impostos.append(
                {
                    "numero": safe_text(numero),
                    "produto": produto,
                    "icms": safe_float(imposto.find(".//nfe:vICMS", NS)),
                    "ipi": safe_float(imposto.find(".//nfe:vIPI", NS)),
                    "pis": safe_float(imposto.find(".//nfe:vPIS", NS)),
                    "cofins": safe_float(imposto.find(".//nfe:vCOFINS", NS)),
                }
            )

    return {
        "kind": "nfe",
        "nota": nota,
        "cliente": cliente,
        "transporte": transporte,
        "itens": itens,
        "impostos": impostos,
        "duplicatas": parse_duplicatas(root),
    }


# =========================================================
# GRAVAÇÃO NO BANCO
# =========================================================

def cancelamento_registrado(conn, chave_nfe):
    placeholders = ",".join("?" * len(CSTAT_EVENTO_HOMOLOGADO))
    return conn.execute(
        f"""
        SELECT 1 FROM eventos_nfe
        WHERE chave_nfe = ? AND tp_evento = ? AND cstat IN ({placeholders})
        LIMIT 1
        """,
        (chave_nfe, TP_EVENTO_CANCELAMENTO, *sorted(CSTAT_EVENTO_HOMOLOGADO)),
    ).fetchone() is not None


def decidir_status(conn, chave_nfe, status_xml):
    """Status final: o XML nunca 'descancela' uma nota."""
    if status_xml in STATUS_FORA_DE_VENDA:
        return status_xml
    atual = conn.execute("SELECT status FROM notas WHERE chave_nfe = ?", (chave_nfe,)).fetchone()
    if atual is not None and atual["status"] == "CANCELADA":
        return "CANCELADA"
    if cancelamento_registrado(conn, chave_nfe):
        return "CANCELADA"
    return status_xml


def _gravar_nfe(conn, parsed):
    nota = dict(parsed["nota"])
    nota["status"] = decidir_status(conn, nota["chave_nfe"], nota["status"])
    if nota["status"] != parsed["nota"]["status"]:
        nota["status_origem"] = "cancelamento já registrado"

    conn.execute(
        """
        INSERT INTO notas (
            arquivo, numero, chave_nfe, data, emitente, cnpj_emitente, cidade_emit,
            uf_emit, destinatario, documento_destinatario, tipo_documento, cidade_dest,
            uf_dest, valor_total, desconto, frete, outras_despesas, status, imported_at,
            cstat, protocolo, tp_amb, status_origem,
            forma_pagamento, qtd_parcelas, primeiro_vencimento, cep_dest
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(chave_nfe) DO UPDATE SET
            arquivo=excluded.arquivo,
            numero=excluded.numero,
            data=excluded.data,
            emitente=excluded.emitente,
            cnpj_emitente=excluded.cnpj_emitente,
            cidade_emit=excluded.cidade_emit,
            uf_emit=excluded.uf_emit,
            destinatario=excluded.destinatario,
            documento_destinatario=excluded.documento_destinatario,
            tipo_documento=excluded.tipo_documento,
            cidade_dest=excluded.cidade_dest,
            uf_dest=excluded.uf_dest,
            valor_total=excluded.valor_total,
            desconto=excluded.desconto,
            frete=excluded.frete,
            outras_despesas=excluded.outras_despesas,
            status=excluded.status,
            imported_at=excluded.imported_at,
            cstat=excluded.cstat,
            protocolo=excluded.protocolo,
            tp_amb=excluded.tp_amb,
            status_origem=excluded.status_origem,
            forma_pagamento=excluded.forma_pagamento,
            qtd_parcelas=excluded.qtd_parcelas,
            primeiro_vencimento=excluded.primeiro_vencimento,
            cep_dest=excluded.cep_dest
        """,
        (
            nota["arquivo"], nota["numero"], nota["chave_nfe"], nota["data"],
            nota["emitente"], nota["cnpj_emitente"], nota["cidade_emit"], nota["uf_emit"],
            nota["destinatario"], nota["documento_destinatario"], nota["tipo_documento"],
            nota["cidade_dest"], nota["uf_dest"], nota["valor_total"], nota["desconto"],
            nota["frete"], nota["outras_despesas"], nota["status"], now_iso(),
            nota["cstat"], nota["protocolo"], nota["tp_amb"], nota["status_origem"],
            nota.get("forma_pagamento") or None, nota.get("qtd_parcelas"),
            nota.get("primeiro_vencimento") or None, nota.get("cep_dest") or None,
        ),
    )
    nota_id = conn.execute(
        "SELECT id FROM notas WHERE chave_nfe = ?",
        (nota["chave_nfe"],),
    ).fetchone()["id"]

    conn.execute("DELETE FROM itens WHERE nota_id = ?", (nota_id,))
    conn.execute("DELETE FROM impostos WHERE nota_id = ?", (nota_id,))
    conn.execute("DELETE FROM transportes WHERE nota_id = ?", (nota_id,))

    for item in parsed["itens"]:
        tipo = nota["status"] if nota["status"] in STATUS_FORA_DE_VENDA else classificar_operacao(item["cfop"])
        conn.execute(
            """
            INSERT INTO itens (
                nota_id, numero, produto, qtd, unidade, valor_bruto, desconto_item,
                valor_liquido, ncm, cfop, tipo_operacao, codigo, ean
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nota_id, item["numero"], item["produto"], item["qtd"], item["unidade"],
                item["valor_bruto"], item["desconto_item"], item["valor_liquido"],
                item["ncm"], item["cfop"], tipo, item.get("codigo") or "", item.get("ean") or "",
            ),
        )

    for imposto in parsed["impostos"]:
        conn.execute(
            """
            INSERT INTO impostos (nota_id, numero, produto, icms, ipi, pis, cofins)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nota_id, imposto["numero"], imposto["produto"], imposto["icms"],
                imposto["ipi"], imposto["pis"], imposto["cofins"],
            ),
        )

    transporte = parsed["transporte"]
    conn.execute(
        "INSERT INTO transportes (nota_id, numero, transportadora, cnpj, mod_frete, qtd_volumes, especie, "
        "peso_bruto, peso_liquido) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (nota_id, transporte["numero"], transporte["transportadora"], transporte.get("cnpj") or None,
         transporte.get("mod_frete") or None, transporte.get("qtd_volumes"), transporte.get("especie") or None,
         transporte.get("peso_bruto"), transporte.get("peso_liquido")),
    )

    gravar_duplicatas(conn, nota_id, parsed.get("duplicatas") or [])

    cliente = parsed["cliente"]
    if cliente["documento"]:
        conn.execute(
            """
            INSERT INTO clientes (documento, tipo_documento, razao_social, cidade, uf, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(documento) DO UPDATE SET
                tipo_documento=excluded.tipo_documento,
                razao_social=excluded.razao_social,
                cidade=excluded.cidade,
                uf=excluded.uf,
                updated_at=excluded.updated_at
            """,
            (
                cliente["documento"], cliente["tipo_documento"], cliente["razao_social"],
                cliente["cidade"], cliente["uf"], now_iso(),
            ),
        )
    return nota


def upsert_nfe(parsed, conn=None):
    """Grava (ou regrava) a NF-e. Mantém a assinatura antiga: (numero, chave)."""
    if conn is None:
        with get_connection() as propria:
            nota = _gravar_nfe(propria, parsed)
    else:
        nota = _gravar_nfe(conn, parsed)
    return nota["numero"], nota["chave_nfe"]


def completar_protocolo(conn, nota):
    """Nota que já está no banco: só preenche cStat/protocolo/ambiente/pagamento se vazios."""
    cur = conn.execute(
        """
        UPDATE notas SET
            cstat = COALESCE(cstat, ?),
            protocolo = COALESCE(protocolo, ?),
            tp_amb = COALESCE(tp_amb, ?),
            status_origem = COALESCE(status_origem, ?),
            forma_pagamento = COALESCE(forma_pagamento, ?),
            qtd_parcelas = COALESCE(qtd_parcelas, ?),
            primeiro_vencimento = COALESCE(primeiro_vencimento, ?)
        WHERE chave_nfe = ? AND (cstat IS NULL OR protocolo IS NULL OR tp_amb IS NULL
                                 OR qtd_parcelas IS NULL)
        """,
        (nota["cstat"] or None, nota["protocolo"] or None, nota["tp_amb"] or None,
         nota["status_origem"], nota.get("forma_pagamento") or None, nota.get("qtd_parcelas"),
         nota.get("primeiro_vencimento") or None, nota["chave_nfe"]),
    )
    return cur.rowcount


def completar_frete(conn, parsed):
    """Nota que já está no banco: preenche CEP e os campos de frete se vazios
    (banco v5). Não mexe no que já existe."""
    nota, t = parsed["nota"], parsed["transporte"]
    n1 = conn.execute("UPDATE notas SET cep_dest = ? WHERE chave_nfe = ? AND cep_dest IS NULL AND ? IS NOT NULL",
                      (nota.get("cep_dest") or None, nota["chave_nfe"], nota.get("cep_dest") or None)).rowcount
    n2 = conn.execute(
        """
        UPDATE transportes SET
            cnpj = COALESCE(cnpj, ?), mod_frete = COALESCE(mod_frete, ?),
            qtd_volumes = COALESCE(qtd_volumes, ?), especie = COALESCE(especie, ?),
            peso_bruto = COALESCE(peso_bruto, ?), peso_liquido = COALESCE(peso_liquido, ?)
        WHERE nota_id = (SELECT id FROM notas WHERE chave_nfe = ?) AND mod_frete IS NULL
        """,
        (t.get("cnpj") or None, t.get("mod_frete") or None, t.get("qtd_volumes"), t.get("especie") or None,
         t.get("peso_bruto"), t.get("peso_liquido"), nota["chave_nfe"]),
    ).rowcount
    return n1 + n2


def _tem_duplicatas(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'duplicatas'").fetchone() is not None


def gravar_duplicatas(conn, nota_id, duplicatas):
    """Regrava as parcelas da nota (como itens e impostos: a nota regravada traz o XML inteiro de novo).
    Banco anterior à v17 (sem a tabela): não faz nada."""
    if not _tem_duplicatas(conn):
        return 0
    conn.execute("DELETE FROM duplicatas WHERE nota_id = ?", (nota_id,))
    conn.executemany(
        "INSERT INTO duplicatas (nota_id, posicao, n_dup, vencimento, valor) VALUES (?, ?, ?, ?, ?)",
        [(nota_id, i, d["n_dup"] or None, d["vencimento"] or None, d["valor"]) for i, d in enumerate(duplicatas, 1)])
    return len(duplicatas)


def completar_duplicatas(conn, parsed):
    """Nota que já está no banco sem as parcelas gravadas (anterior à v17): grava. Já gravadas: não mexe."""
    if not _tem_duplicatas(conn) or not parsed.get("duplicatas"):
        return 0
    linha = conn.execute("SELECT id FROM notas WHERE chave_nfe = ?", (parsed["nota"]["chave_nfe"],)).fetchone()
    if linha is None or conn.execute("SELECT 1 FROM duplicatas WHERE nota_id = ?", (linha[0],)).fetchone():
        return 0
    return 1 if gravar_duplicatas(conn, linha[0], parsed["duplicatas"]) else 0


def _tem_coluna_codigo(conn):
    return any(r[1] == "codigo" for r in conn.execute("PRAGMA table_info(itens)"))


def completar_codigos(conn, parsed):
    """v18 (09/12): código do produto e EAN dos itens já gravados sem eles. Os itens de uma nota são gravados na ordem
    do XML, então a posição liga cada item ao seu <det>; só preenche se a quantidade de itens e as descrições baterem."""
    if not _tem_coluna_codigo(conn):
        return 0
    linha = conn.execute("SELECT id FROM notas WHERE chave_nfe = ?", (parsed["nota"]["chave_nfe"],)).fetchone()
    if linha is None:
        return 0
    gravados = conn.execute("SELECT id, produto, codigo FROM itens WHERE nota_id = ? ORDER BY id", (linha[0],)).fetchall()
    do_xml = parsed.get("itens") or []
    if not gravados or len(gravados) != len(do_xml) or all(g[2] for g in gravados):
        return 0
    if any((g[1] or "") != (x["produto"] or "") for g, x in zip(gravados, do_xml)):
        return 0
    for g, x in zip(gravados, do_xml):
        if not g[2]:
            conn.execute("UPDATE itens SET codigo = ?, ean = ? WHERE id = ?",
                         (x.get("codigo") or "", x.get("ean") or "", g[0]))   # XML sem cProd: '' (não volta à fila)
    return 1


def completar_campos(conn, parsed):
    """Tudo o que versões novas do banco acrescentaram, só onde está vazio."""
    return (completar_protocolo(conn, parsed["nota"]) + completar_frete(conn, parsed) + completar_duplicatas(conn, parsed)
            + completar_codigos(conn, parsed))


def aplicar_cancelamento(chave_nfe, conn=None):
    def _aplicar(c):
        nota = c.execute("SELECT id FROM notas WHERE chave_nfe = ?", (chave_nfe,)).fetchone()
        if nota is None:
            return 0
        c.execute(
            "UPDATE notas SET status = 'CANCELADA', status_origem = 'evento 110111' WHERE id = ?",
            (nota["id"],),
        )
        c.execute("UPDATE itens SET tipo_operacao = 'CANCELADA' WHERE nota_id = ?", (nota["id"],))
        return 1

    if conn is None:
        with get_connection() as propria:
            return _aplicar(propria)
    return _aplicar(conn)


def registrar_evento(conn, parsed):
    """Grava o evento (uma vez por chave + tipo + sequência). Retorna True se é novo."""
    ev = parsed["evento"]
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO eventos_nfe (
            chave_nfe, tp_evento, descricao, n_seq_evento, data_evento, cstat,
            protocolo, justificativa, correcao, arquivo, importado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ev["chave_nfe"], ev["tp_evento"], ev["descricao"], ev["n_seq_evento"],
            ev["data_evento"], ev["cstat"], ev["protocolo"], ev["justificativa"],
            ev["correcao"], ev["arquivo"], now_iso(),
        ),
    )
    return cur.rowcount == 1


def registrar_inutilizacao(conn, parsed):
    d = parsed["inutilizacao"]
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO inutilizacoes (
            cnpj, modelo, serie, ano, n_ini, n_fin, data, cstat, protocolo,
            justificativa, arquivo, importado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            d["cnpj"], d["modelo"], d["serie"], d["ano"], d["n_ini"], d["n_fin"],
            d["data"], d["cstat"], d["protocolo"], d["justificativa"], d["arquivo"],
            now_iso(),
        ),
    )
    return cur.rowcount == 1


def processar_documento(conn, parsed, sobrescrever_nota=True):
    """Grava um XML já lido. Retorna {resultado, tipo, chave, mensagem}.

    sobrescrever_nota=False (importação incremental): se a chave já está no
    banco, a nota NÃO é regravada; só cStat/protocolo vazios são completados.
    """
    kind = parsed["kind"]

    if kind in ("cancelamento", "evento"):
        ev = parsed["evento"]
        novo = registrar_evento(conn, parsed)
        if kind == "cancelamento" and not parsed["homologado"]:
            return {"resultado": "erro", "tipo": kind, "chave": ev["chave_nfe"],
                    "mensagem": f"Cancelamento sem homologação (cStat '{ev['cstat']}'): não aplicado."}
        aplicadas = aplicar_cancelamento(ev["chave_nfe"], conn) if kind == "cancelamento" else 0
        if kind == "cancelamento":
            msg = (f"Cancelamento {'novo' if novo else 'já registrado'}; "
                   f"{'nota marcada como CANCELADA' if aplicadas else 'nota ainda não está no banco (será cancelada ao chegar)'}")
        else:
            msg = f"Evento {ev['tp_evento']} ({ev['descricao']}) seq {ev['n_seq_evento']} {'registrado' if novo else 'já registrado'}"
        return {"resultado": "evento_novo" if novo else "evento_existente", "tipo": kind,
                "chave": ev["chave_nfe"], "mensagem": msg}

    if kind == "inutilizacao":
        d = parsed["inutilizacao"]
        faixa = f"{d['n_ini']}-{d['n_fin']}"
        if not parsed["homologada"]:
            return {"resultado": "erro", "tipo": kind, "chave": faixa,
                    "mensagem": f"Inutilização sem homologação (cStat '{d['cstat']}')."}
        novo = registrar_inutilizacao(conn, parsed)
        return {"resultado": "inutilizacao_nova" if novo else "inutilizacao_existente", "tipo": kind,
                "chave": faixa, "mensagem": f"Inutilização {faixa} {'registrada' if novo else 'já registrada'}"}

    if kind == "pedido_inutilizacao":
        return {"resultado": "ignorado", "tipo": kind, "chave": "", "mensagem": parsed["message"]}

    nota = parsed["nota"]
    existe = conn.execute("SELECT 1 FROM notas WHERE chave_nfe = ?", (nota["chave_nfe"],)).fetchone()
    if existe and not sobrescrever_nota:
        completou = completar_campos(conn, parsed)
        return {"resultado": "nota_existente", "tipo": "nfe", "chave": nota["chave_nfe"],
                "mensagem": f"NF-e {nota['numero']} já no banco" + ("; campos vazios completados" if completou else "")}
    gravada = _gravar_nfe(conn, parsed)
    return {"resultado": "nota_atualizada" if existe else "nota_nova", "tipo": "nfe",
            "chave": nota["chave_nfe"],
            "mensagem": f"NF-e {gravada['numero']} {'atualizada' if existe else 'importada'} ({gravada['status']})"}


# =========================================================
# EXCEL DE SAÍDA
# =========================================================

def exportar_excel(db_path=None, caminho=None):
    """Regera output/faturamento_completo.xlsx. Retorna texto com o resultado;
    se o arquivo estiver aberto no Excel, não falha: devolve 'pendente'."""
    from scripts.exportar_excel import ArquivoAberto, exportar_faturamento

    ensure_project_dirs()
    try:
        destino = exportar_faturamento(db_path=db_path, caminho=caminho or EXCEL_PATH)
        return f"gerado: {destino}"
    except ArquivoAberto as exc:
        return f"pendente: {exc}"


# =========================================================
# PROCESSAMENTO EM LOTE (upload e pasta data/)
# =========================================================

def processar_arquivos(arquivos, imported_by=None, salvar_upload=False, exportar=True):
    migrar_schema()
    ensure_project_dirs()

    entradas = []
    for arquivo in arquivos:
        if isinstance(arquivo, (str, Path)):
            path = Path(arquivo)
            if path.suffix.lower() != ".xml":
                continue
            entradas.append((path.name, path.read_bytes(), path))
        else:
            nome = safe_filename(getattr(arquivo, "name", "arquivo.xml"))
            conteudo = arquivo.getvalue()
            entradas.append((nome, conteudo, None))

    # Cancelamentos do mesmo lote valem já na leitura das notas.
    canceladas = set()
    for nome, conteudo, _ in entradas:
        try:
            parsed = parse_xml_bytes(conteudo, nome)
            if parsed["kind"] == "cancelamento" and parsed["homologado"]:
                canceladas.add(parsed["chave_nfe"])
        except Exception:
            continue

    resultados = []
    total_importado = 0

    conn = get_connection()
    conn.isolation_level = None  # transação controlada à mão: BEGIN ... COMMIT
    conn.execute("BEGIN")
    try:
        for nome, conteudo, origem in entradas:
            if salvar_upload:
                destino = UPLOAD_DIR / f"{now_iso().replace(':', '-')}_{safe_filename(nome)}"
                if origem:
                    shutil.copy2(origem, destino)
                else:
                    destino.write_bytes(conteudo)

            conn.execute("SAVEPOINT arquivo")
            try:
                parsed = parse_xml_bytes(conteudo, nome, canceladas=canceladas)
                r = processar_documento(conn, parsed, sobrescrever_nota=True)
                status = "erro" if r["resultado"] == "erro" else "ok"
                contou = 1 if r["resultado"] in ("nota_nova", "nota_atualizada", "evento_novo", "inutilizacao_nova") else 0
                conn.execute("RELEASE SAVEPOINT arquivo")
                log_import(nome, status, r["mensagem"], contou, imported_by, conn=conn)
                resultados.append({"arquivo": nome, "status": status, "mensagem": r["mensagem"]})
                total_importado += contou
            except Exception as exc:
                conn.execute("ROLLBACK TO SAVEPOINT arquivo")
                conn.execute("RELEASE SAVEPOINT arquivo")
                message = str(exc)
                log_import(nome, "erro", message, 0, imported_by, conn=conn)
                resultados.append({"arquivo": nome, "status": "erro", "mensagem": message})
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    if exportar:
        exportar_excel()

    return resultados, total_importado


def processar_pasta(pasta_xml=DATA_DIR, imported_by=None, exportar=True):
    pasta = Path(pasta_xml)
    arquivos = sorted(pasta.glob("*.xml"))
    return processar_arquivos(arquivos, imported_by=imported_by, salvar_upload=False, exportar=exportar)


if __name__ == "__main__":
    resultados, total = processar_pasta()
    erros = sum(1 for item in resultados if item["status"] == "erro")
    print("\n=====================================")
    print("BANCO/EXCEL GERADOS COM SUCESSO")
    print("=====================================")
    print(f"Arquivos processados: {len(resultados)}")
    print(f"Documentos importados/atualizados: {total}")
    print(f"Erros: {erros}")
    print(f"Excel: {EXCEL_PATH}")
    print("=====================================\n")
