"""Cartas de correção (CC-e) em PDF da pasta CARTA DE CORREÇÃO (somente leitura).

O PDF é a representação do evento 110110 da SEFAZ: traz a chave da NF-e, a
data, a SEQUÊNCIA, o status (135 = registrado) e, no fim, o texto livre da
correção, digitado à mão. Daqui saem:

- o texto original (sempre guardado);
- campos INTERPRETADOS do texto, quando ele segue um dos padrões vistos nas 77
  cartas reais (06/11): transportadora (+ CNPJ), volumes, peso bruto,
  modalidade do frete (remetente = CIF "0", destinatário = FOB "1") e CEP.

Regra confirmada: vale a CC-e de MAIOR sequência (ela substitui as anteriores).
O dado original da NF nunca é apagado: a correção fica registrada com origem, e
o usuário confere na prévia antes de qualquer coisa ir para a planilha.
"""

import os
import re
import unicodedata
from pathlib import Path

from dashboard.utils.db import now_iso

RE_ARQUIVO = re.compile(r"^CCE\s+0*(\d+).*\.pdf$", re.IGNORECASE)

# fim do nome da transportadora: o próximo rótulo (o PDF às vezes cola os rótulos
# sem espaço, ex.: "CARRO PROPRIOQUANTIDADE", "R M TRANSPORTESCNPJ")
_FIM_NOME = (r"(?=\s*(?:CNPJ|CPF|-?\s*IE\b|QUANT|QUANDT|ENDERE|VOLUME|FRETE|PESO|ESPECIE|$"
             r"|\d{2}\.?\d{3}\.?\d{3}/?\d{4}))")       # ...ou um CNPJ sem o rótulo "CNPJ:"
RE_TRANSP = re.compile(r"TRANSPORTADOR(?:A)?(?:\s+CORRETA)?\s*:\s*(.+?)" + _FIM_NOME)
RE_CNPJ = re.compile(r"(?:CNPJ\s*:?\s*)?(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})")
RE_VOLUMES = re.compile(
    r"(?:QUANT\w*|QUANDT\w*|VOLUMES?)\b[^:]{0,40}:\s*(\d+)\s*(?:\(ZERO\)\s*)?(?:CAIXAS?|CXS?|VOLUMES?|PALETES|PALLETS|ESPECIE|$|\s)"
)
RE_PESO = re.compile(r"PESO(?:\s+(?:BRUTO|TOTAL))?(?:\s+CORRETO)?\s*:\s*([\d.,]+)\s*KG")
RE_CEP = re.compile(r"\bCEP?\s*:?\s*(\d{5}-?\d{3})\b")


def _norm(texto):
    t = unicodedata.normalize("NFD", texto or "")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").upper()
    return re.sub(r"\s+", " ", t.replace("&AMP;", "&")).strip()


def _numero_br(txt):
    """'2.052' -> 2052; '2.648,800' -> 2648.8; '108' -> 108."""
    txt = txt.strip(".,")
    if "," in txt:
        return float(txt.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", txt):
        return float(txt.replace(".", ""))
    return float(txt)


def interpretar(texto):
    """Campos da correção que dá para tirar do texto livre (None = não mencionado)."""
    t = _norm(texto)
    r = {"transportadora": None, "transportadora_cnpj": None, "volumes": None, "peso_bruto": None,
         "mod_frete": None, "cep": None}
    m = RE_TRANSP.search(t)
    if m:
        r["transportadora"] = m.group(1).strip(" -:")
        c = RE_CNPJ.search(t, m.end())
        if c:
            r["transportadora_cnpj"] = re.sub(r"\D", "", c.group(1))
    m = RE_VOLUMES.search(t)
    if m:
        r["volumes"] = int(m.group(1))
    m = RE_PESO.search(t)
    if m:
        try:
            r["peso_bruto"] = _numero_br(m.group(1))
        except ValueError:
            pass
    # modalidade do frete: o que vale é o "Leia-se", se houver
    trecho = t.split("LEIA-SE", 1)[1] if "LEIA-SE" in t else t
    if re.search(r"POR CONTA DO REM\w*ENTE|\(CIF\)", trecho):
        r["mod_frete"] = "0"
    elif re.search(r"POR CONTA DO DESTINAT\w*|\(FOB\)", trecho):
        r["mod_frete"] = "1"
    # CEP do DESTINATÁRIO: só quando a carta não fala de transportadora (nas que
    # trocam a transportadora, o CEP do texto é o endereço dela, não do cliente)
    m = RE_CEP.search(t)
    if m and r["transportadora"] is None:
        r["cep"] = re.sub(r"\D", "", m.group(1))
    return r


def ler_texto_cce(texto):
    """Cabeçalho + texto da correção a partir do texto do PDF."""
    if "110110" not in texto or not re.search(r"Carta de Corre", texto, re.I):
        raise ValueError("Não parece uma carta de correção (evento 110110).")
    chave = re.search(r"Chave de Acesso\s*\n\s*([\d ]{44,60})", texto)
    chave = re.sub(r"\D", "", chave.group(1)) if chave else None
    if not chave or len(chave) != 44:
        raise ValueError("Chave de acesso da NF-e não encontrada.")
    seq = re.search(r"110110\s+Carta de Corre\w+\s+(\d+)", texto)
    data = re.search(r"(?:Produ\w+|Homologa\w+)\s+(\d{2})/(\d{2})/(\d{4})\s+(\d{2}:\d{2}:\d{2})", texto)
    status = re.search(r"\n\s*(\d{3})\s*-\s", texto)
    partes = re.split(r"\n\s*Corre[cç][aã]o\s*\n", texto)
    correcao = partes[-1].strip() if len(partes) > 1 else ""
    return {
        "chave_nfe": chave,
        "numero_nf": int(chave[25:34]),
        "sequencia": int(seq.group(1)) if seq else None,
        "data_evento": f"{data.group(3)}-{data.group(2)}-{data.group(1)}T{data.group(4)}" if data else None,
        "cstat": status.group(1) if status else None,
        "texto": correcao,
        **interpretar(correcao),
    }


def _texto_pdf(caminho):
    import pdfplumber

    with pdfplumber.open(caminho) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def atualizar_cce(conn, pasta, ler_texto=None):
    """Lê as CC-e novas/alteradas da pasta. Retorna (novas, erros, avisos).
    Não abre transação própria: quem chama decide o commit."""
    ler_texto = ler_texto or _texto_pdf
    pasta = Path(pasta)
    try:
        entradas = [e for e in os.scandir(pasta) if e.is_file() and RE_ARQUIVO.match(e.name)]
    except OSError as exc:
        return 0, 0, [f"Pasta de cartas de correção inacessível ({pasta}): {exc.strerror or exc}"]
    conhecidos = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT arquivo, tamanho, modificado_ns FROM cartas_correcao")}
    novas = erros = 0
    avisos = []
    campos = ["chave_nfe", "numero_nf", "sequencia", "data_evento", "cstat", "texto", "transportadora",
              "transportadora_cnpj", "volumes", "peso_bruto", "mod_frete", "cep"]
    for entrada in sorted(entradas, key=lambda e: e.name):
        info = entrada.stat()
        if conhecidos.get(entrada.name) == (info.st_size, info.st_mtime_ns):
            continue
        dados, erro = {}, None
        try:
            dados = ler_texto_cce(ler_texto(entrada.path))
        except Exception as exc:  # um PDF ruim não para os outros
            erro = f"{type(exc).__name__}: {exc}"
            erros += 1
            avisos.append(f"{entrada.name}: {erro}")
        conn.execute(
            f"""
            INSERT INTO cartas_correcao (arquivo, tamanho, modificado_ns, {", ".join(campos)}, erro, lido_em)
            VALUES (?, ?, ?, {", ".join("?" * len(campos))}, ?, ?)
            ON CONFLICT(arquivo) DO UPDATE SET tamanho=excluded.tamanho, modificado_ns=excluded.modificado_ns,
                {", ".join(f"{c}=excluded.{c}" for c in campos)}, erro=excluded.erro, lido_em=excluded.lido_em
            """,
            (entrada.name, info.st_size, info.st_mtime_ns, *[dados.get(c) for c in campos], erro, now_iso()),
        )
        if not erro:
            novas += 1
    return novas, erros, avisos
