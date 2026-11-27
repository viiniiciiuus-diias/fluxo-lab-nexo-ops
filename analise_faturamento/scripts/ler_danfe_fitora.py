"""Lê as DANFEs em PDF da filial FITORA (CNPJ 11444777000242) para o painel Fitora.

Por que PDF: a filial não tem XML guardado (só 14 apareceram na TEMP BKP); a
pasta `FATURAMENTO\\NOTAS FITORA` tem todas as DANFEs (soltas e em zips), que
têm texto (sem OCR). Levantamento de 10/11: 1.676 notas da filial (dez/25 a
nov/26) em dois modelos de DANFE:
- "protheus": o atual (cada célula numa linha no texto do PyMuPDF);
- "bling": o de março/abril (outro emissor, 66 PDFs).

Regras:
- Só LÊ a pasta (nada é movido, renomeado ou apagado).
- Banco próprio `data\\fitora.db` (separado do banco da matriz).
- A mesma nota em vários arquivos (solta e dentro de zip) entra uma vez (chave
  de acesso). Arquivo já lido (mesmo caminho, tamanho e data) não é relido.
- `itens_ok` = soma dos itens bate com o "valor total dos produtos" da DANFE:
  é a conferência da leitura de cada nota.
- Limite conhecido: a DANFE não diz se a nota foi cancelada depois.

Uso:
    venv\\Scripts\\python.exe -m scripts.ler_danfe_fitora            (lê o que é novo)
    venv\\Scripts\\python.exe -m scripts.ler_danfe_fitora --simular  (não grava)
"""

import argparse
import hashlib
import os
import re
import sqlite3
import sys
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[2] / "demo_dados" / "rede")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_FITORA = PROJECT_ROOT / "data" / "fitora.db"
CNPJ_FILIAL = "11444777000242"
MODELO_PASTA = REDE_DEMO + "/{ano}/FATURAMENTO/NOTAS FITORA"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS arquivos_lidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caminho TEXT NOT NULL,
    tamanho INTEGER NOT NULL,
    modificado_ns INTEGER NOT NULL,
    sha256 TEXT,
    chave TEXT,
    resultado TEXT NOT NULL,
    mensagem TEXT,
    lido_em TEXT NOT NULL,
    UNIQUE (caminho, tamanho, modificado_ns)
);
CREATE TABLE IF NOT EXISTS notas (
    chave TEXT PRIMARY KEY,
    numero INTEGER NOT NULL,
    serie TEXT,
    data TEXT,
    natureza TEXT,
    protocolo TEXT,
    destinatario TEXT,
    documento TEXT,
    municipio TEXT,
    uf TEXT,
    valor_produtos REAL,
    desconto REAL,
    frete REAL,
    valor_total REAL,
    info_complementar TEXT,
    influencer TEXT,
    modelo TEXT NOT NULL,
    itens_ok INTEGER NOT NULL,
    arquivo TEXT NOT NULL,
    lido_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chave TEXT NOT NULL REFERENCES notas(chave),
    seq INTEGER NOT NULL,
    codigo TEXT,
    descricao TEXT,
    ncm TEXT,
    cfop TEXT,
    unidade TEXT,
    quantidade REAL,
    valor_unitario REAL,
    valor_total REAL,
    desconto REAL,
    valor_liquido REAL,
    UNIQUE (chave, seq)
);
CREATE INDEX IF NOT EXISTS idx_fitora_itens_chave ON itens(chave);
"""


# ----------------------------------------------------------------------------- utilidades

def pasta_fitora(ano=None):
    if os.environ.get("FATURAMENTO_FITORA"):  # homologação (23/11): pasta local de teste
        return Path(os.environ["FATURAMENTO_FITORA"])
    return Path(MODELO_PASTA.format(ano=ano or datetime.now().year))


def conectar(caminho=None):
    caminho = Path(caminho or DB_FITORA)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(ESQUEMA)
    conn.execute("PRAGMA user_version = 1")
    return conn


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def _chave_linha(txt):
    return re.sub(r"\s+", " ", _sem_acento(txt).upper()).strip()


def numero_br(txt):
    """'1.234,56' -> 1234.56; '6,0000' -> 6.0; '' -> None."""
    txt = (txt or "").strip()
    if not re.fullmatch(r"-?[\d.]*\d(,\d+)?", txt):
        return None
    return float(txt.replace(".", "").replace(",", "."))


def _depois(linhas, rotulo, inicio=0, n=1):
    """Linha que vem `n` linhas depois do rótulo (comparação sem acento/caixa)."""
    alvo = _chave_linha(rotulo)
    for i in range(inicio, len(linhas)):
        if _chave_linha(linhas[i]) == alvo:
            j = i + n
            return (linhas[j].strip() if j < len(linhas) else None), i
    return None, -1


def _entre(linhas, de, ate):
    _, i = _depois(linhas, de)
    if i < 0:
        return ""
    fim = next((j for j in range(i + 1, len(linhas)) if _chave_linha(linhas[j]) == _chave_linha(ate)), len(linhas))
    return " ".join(l.strip() for l in linhas[i + 1:fim] if l.strip())


def nome_influencer(info):
    """'FITORA MARKETING - JACIARA BARBOZA INFLUENCER' -> 'JACIARA BARBOZA'."""
    texto = _chave_linha(info or "")
    if "INFLUENCER" not in texto:
        return None
    m = re.search(r"MARKETING\s*-\s*(?:PEDIDO\s+)?(.+?)\s*-?\s*INFLUENCER", texto)
    nome = m.group(1).strip(" -") if m else ""
    return nome or "INFLUENCER (SEM NOME)"


# ----------------------------------------------------------------------------- modelos

def modelo(texto):
    if "Itens da nota fiscal" in texto or "Bling - DANFE" in texto:
        return "bling"
    if "DADOS DO PRODUTO / SERVIÇO" in texto or "NATUREZA DA OPERAÇÃO" in texto:
        return "protheus"
    return None


def _cabecalho(texto, linhas, rotulos):
    m = re.search(r"((?:\d{4} ){10}\d{4})", texto)
    chave = m.group(1).replace(" ", "") if m else None
    natureza, _ = _depois(linhas, rotulos["natureza"])
    mp = re.search(r"\n(\d{15}) (\d{2})/(\d{2})/(\d{4})", texto)
    data_txt, _ = _depois(linhas, rotulos["data"])
    md = re.match(r"(\d{2})/(\d{2})/(\d{4})", data_txt or "")
    data = f"{md.group(3)}-{md.group(2)}-{md.group(1)}" if md else (
        f"{mp.group(4)}-{mp.group(3)}-{mp.group(2)}" if mp else None)
    nome, i_nome = _depois(linhas, rotulos["nome"])
    documento, i_doc = _depois(linhas, "CNPJ/CPF", max(i_nome, 0))
    municipio, i_mun = _depois(linhas, rotulos["municipio"], max(i_doc, 0))
    uf, _ = _depois(linhas, "UF", max(i_mun, 0))
    valores = {chave_v: numero_br(_depois(linhas, rot)[0]) for chave_v, rot in rotulos["valores"].items()}
    info = _entre(linhas, rotulos["info_de"], rotulos["info_ate"])
    return {
        "chave": chave,
        "numero": int(chave[25:34]) if chave else None,
        "serie": str(int(chave[22:25])) if chave else None,
        "data": data,
        "natureza": (natureza or "").strip().upper() or None,
        "protocolo": mp.group(1) if mp else None,
        "destinatario": (nome or "").strip().upper() or None,
        "documento": re.sub(r"\D", "", documento or "") or None,
        "municipio": (municipio or "").strip().upper() or None,
        "uf": (uf or "").strip().upper()[:2] or None,
        **valores,
        "info_complementar": info or None,
        "influencer": nome_influencer(info) or nome_influencer(texto),
    }


ROTULOS_PROTHEUS = {
    "natureza": "NATUREZA DA OPERAÇÃO", "data": "DATA DE EMISSÃO", "nome": "NOME/RAZÃO SOCIAL",
    "municipio": "MUNICIPIO",
    "valores": {"valor_produtos": "VALOR TOTAL DOS PRODUTOS", "desconto": "DESCONTO", "frete": "VALOR DO FRETE",
                "valor_total": "VALOR TOTAL DA NOTA"},
    "info_de": "INFORMAÇÕES COMPLEMENTARES", "info_ate": "RESERVADO AO FISCO",
}
ROTULOS_BLING = {
    "natureza": "Natureza da operação", "data": "Data emissão", "nome": "Nome / Razão Social",
    "municipio": "Município",
    "valores": {"valor_produtos": "Valor total dos produtos", "desconto": "Desconto", "frete": "Valor do frete",
                "valor_total": "Valor total da nota"},
    "info_de": "Dados adicionais", "info_ate": "Reservado ao fisco",
}

RE_SEPARADOR = re.compile(r"^(?:- ){5,}")


def itens_protheus(linhas):
    """Cada item: código, descrição, NCM, CST, CFOP, UN, qtd, unit., total, desc., unit. líq., total líq.,
    5 valores de imposto, 2 alíquotas; depois a continuação do código (".0011") e da descrição."""
    itens = []
    L = [l.rstrip("\n") for l in linhas]
    n = len(L)
    for i in range(2, n - 10):
        if not (re.fullmatch(r"\d{8}", L[i].strip()) and re.fullmatch(r"\d{2,3}", L[i + 1].strip())
                and re.fullmatch(r"\d{4}", L[i + 2].strip()) and numero_br(L[i + 4]) is not None):
            continue
        codigo, descricao = L[i - 2].strip(), L[i - 1]
        qtd, unit, total = numero_br(L[i + 4]), numero_br(L[i + 5]), numero_br(L[i + 6])
        desc, liquido = numero_br(L[i + 7]), numero_br(L[i + 9])
        j = i + 10
        # pula os valores de imposto e as alíquotas ("1.188,06", "18.00%"); ".0011" (resto do
        # código) não tem vírgula nem % e fica para a continuação
        while j < n and re.fullmatch(r"[\d.]+,\d+|[\d.]+%", L[j].strip()):
            j += 1
        continuacao = []
        while j < n and len(continuacao) < 6:
            linha = L[j]
            if RE_SEPARADOR.match(linha.strip()) or not linha.strip():
                break
            if j + 2 < n and re.fullmatch(r"\d{8}", L[j + 2].strip()):     # começo do próximo item
                break
            continuacao.append(linha)
            j += 1
        if continuacao and continuacao[0].strip().startswith("."):
            codigo += continuacao.pop(0).strip()
        descricao = (descricao + "".join(continuacao)).strip()
        itens.append({"codigo": codigo, "descricao": re.sub(r"\s+", " ", descricao), "ncm": L[i].strip(),
                      "cfop": L[i + 2].strip(), "unidade": L[i + 3].strip(), "quantidade": qtd,
                      "valor_unitario": unit, "valor_total": total, "desconto": desc or 0.0,
                      "valor_liquido": liquido if liquido is not None else total})
    return itens


# O Bling quebra as linhas de jeitos diferentes (NCM/CST/CFOP numa linha ou em três,
# NCM colado no fim da descrição, total e BC na mesma linha). Por isso o trecho de
# itens de cada página vira um texto só (espaços simples) e cada item é lido por
# uma expressão: código (6 ou 7 dígitos, às vezes colado na descrição: "1764897100% WHEY"), descrição, NCM, CST, CFOP (5.102), UN, qtd, unit., total.
RE_ITEM_BLING = re.compile(
    r"(?<![\d,])(?P<codigo>\d{6,7}) ?(?P<descricao>.+?) ?(?P<ncm>\d{8}) (?P<cst>\d{2,3}) (?P<cfop>\d\.\d{3}) "
    r"(?P<un>[A-Za-z]{1,6}) (?P<qtd>[\d.]+(?:,\d+)?) (?P<unit>[\d.]+,\d+) (?P<total>[\d.]+,\d{2})")
RE_FIM_ITENS_BLING = re.compile(r"Cálculo do ISSQN|Dados adicionais|Reservado ao fisco|Bling - DANFE")


def _trechos_itens_bling(texto):
    """Um trecho por página: do cabeçalho da tabela de itens até o rodapé ou o próximo cabeçalho
    (página sem rodapé não pode invadir a seguinte: os itens contariam duas vezes)."""
    cabecalhos = list(re.finditer(r"%ICMS\s+%IPI", texto))
    for n, inicio in enumerate(cabecalhos):
        limite = cabecalhos[n + 1].start() if n + 1 < len(cabecalhos) else len(texto)
        resto = texto[inicio.end():limite]
        fim = RE_FIM_ITENS_BLING.search(resto)
        yield re.sub(r"\s+", " ", resto[:fim.start() if fim else len(resto)]).strip()


def itens_bling(linhas):
    itens = []
    for trecho in _trechos_itens_bling("\n".join(linhas)):
        for m in RE_ITEM_BLING.finditer(trecho):
            total = numero_br(m.group("total"))
            itens.append({"codigo": m.group("codigo"), "descricao": m.group("descricao").strip(),
                          "ncm": m.group("ncm"), "cfop": m.group("cfop").replace(".", ""),
                          "unidade": m.group("un").upper(), "quantidade": numero_br(m.group("qtd")),
                          "valor_unitario": numero_br(m.group("unit")), "valor_total": total,
                          "desconto": 0.0, "valor_liquido": total})
    return itens


def ler_texto(texto):
    """Texto da DANFE (todas as páginas) -> {'nota': {...}, 'itens': [...]}. ValueError se não reconhecer."""
    tipo = modelo(texto)
    if tipo is None:
        raise ValueError("não parece uma DANFE conhecida")
    linhas = texto.split("\n")
    nota = _cabecalho(texto, linhas, ROTULOS_PROTHEUS if tipo == "protheus" else ROTULOS_BLING)
    if not nota["chave"]:
        raise ValueError("chave de acesso não encontrada")
    itens = itens_protheus(linhas) if tipo == "protheus" else itens_bling(linhas)
    soma = round(sum(i["valor_total"] or 0 for i in itens), 2)
    nota["modelo"] = tipo
    nota["itens_ok"] = int(bool(itens) and nota.get("valor_produtos") is not None
                           and abs(soma - nota["valor_produtos"]) <= 0.05)
    return {"nota": nota, "itens": itens}


def texto_pdf(dados):
    import fitz   # PyMuPDF: dezenas de vezes mais rápido que o pdfplumber nestes PDFs

    with fitz.open(stream=dados, filetype="pdf") as pdf:
        return "\n".join(p.get_text() for p in pdf)


# ----------------------------------------------------------------------------- varredura

def _listar(pasta):
    """(caminho, nome, stat) de cada arquivo, na mesma ordem do os.walk de antes: os arquivos
    da pasta em ordem alfabética e depois as subpastas. O stat vem da listagem (sem ir ao
    servidor de novo para cada arquivo)."""
    with os.scandir(pasta) as it:
        entradas = list(it)
    arquivos = sorted((e for e in entradas if e.is_file()), key=lambda e: e.name)
    for e in arquivos:
        yield e.path, e.name, e.stat()
    for e in entradas:
        if e.is_dir():
            yield from _listar(e.path)


def _arquivos(pasta):
    """(caminho exibido, tamanho, mtime_ns, função que lê os bytes) dos PDFs de NF, soltos e em zips.

    17/11 (desempenho): tamanho e data vêm da própria listagem da pasta (os.scandir), e não de
    um os.stat por arquivo. Na rede, cada os.stat é uma ida e volta ao servidor: 2.218 arquivos
    levavam 33 s a cada importação (a cada 5 min). Com scandir: ~2 s, valores idênticos
    (conferido nos 1.796 arquivos da pasta).
    """
    for caminho, nome, st in _listar(pasta):
        if nome.lower().endswith(".pdf") and nome.upper().startswith("NF"):
            yield caminho, st.st_size, st.st_mtime_ns, (lambda c=caminho: open(c, "rb").read())
        elif nome.lower().endswith(".zip"):
            with zipfile.ZipFile(caminho) as z:
                membros = [(m.filename, m.file_size) for m in z.infolist()
                           if m.filename.lower().endswith(".pdf")
                           and os.path.basename(m.filename).upper().startswith("NF")]
            for membro, tamanho in membros:
                yield (f"{caminho}::{membro}", tamanho, st.st_mtime_ns,
                       (lambda z=caminho, m=membro: zipfile.ZipFile(z).read(m)))


def gravar(conn, lido, arquivo):
    nota = {**lido["nota"], "arquivo": arquivo, "lido_em": datetime.now().isoformat(timespec="seconds")}
    colunas = list(nota)
    conn.execute(f"INSERT INTO notas ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})",
                 [nota[c] for c in colunas])
    for seq, item in enumerate(lido["itens"], start=1):
        conn.execute(
            """INSERT INTO itens (chave, seq, codigo, descricao, ncm, cfop, unidade, quantidade, valor_unitario,
                                  valor_total, desconto, valor_liquido) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (nota["chave"], seq, item["codigo"], item["descricao"], item["ncm"], item["cfop"], item["unidade"],
             item["quantidade"], item["valor_unitario"], item["valor_total"], item["desconto"],
             item["valor_liquido"]))


def varrer(pasta=None, db_path=None, simular=False, log=print):
    """Lê os PDFs novos da pasta. Devolve o resumo com as contagens."""
    pasta = Path(pasta or pasta_fitora())
    resumo = {"vistos": 0, "ja_lidos": 0, "novas": 0, "repetidas": 0, "outro_emitente": 0, "erros": 0,
              "itens_divergentes": 0, "simulacao": simular}
    if not pasta.is_dir():
        raise FileNotFoundError(f"Pasta inacessível: {pasta}")
    conn = conectar(db_path)
    try:
        lidos = {(r[0], r[1], r[2]) for r in conn.execute("SELECT caminho, tamanho, modificado_ns FROM arquivos_lidos")}
        chaves = {r[0] for r in conn.execute("SELECT chave FROM notas")}
        for caminho, tamanho, mtime, ler in _arquivos(pasta):
            resumo["vistos"] += 1
            if (caminho, tamanho, mtime) in lidos:
                resumo["ja_lidos"] += 1
                continue
            chave, resultado, mensagem, sha = None, "", None, None
            try:
                dados = ler()
                sha = hashlib.sha256(dados).hexdigest()
                lido = ler_texto(texto_pdf(dados))
                chave = lido["nota"]["chave"]
                if chave[6:20] != CNPJ_FILIAL:
                    resultado, mensagem = "outro_emitente", f"CNPJ {chave[6:20]}"
                elif chave in chaves:
                    resultado = "repetida"
                else:
                    resultado = "nova"
                    if not lido["nota"]["itens_ok"]:
                        resumo["itens_divergentes"] += 1
                    if not simular:
                        gravar(conn, lido, caminho)
                    chaves.add(chave)
            except Exception as erro:     # um PDF ruim não para a leitura dos outros
                resultado, mensagem = "erro", f"{type(erro).__name__}: {erro}"[:300]
                log(f"ERRO {os.path.basename(caminho)}: {mensagem}")
            resumo["novas" if resultado == "nova" else
                   "repetidas" if resultado == "repetida" else
                   "outro_emitente" if resultado == "outro_emitente" else "erros"] += 1
            if not simular:
                conn.execute(
                    """INSERT OR IGNORE INTO arquivos_lidos (caminho, tamanho, modificado_ns, sha256, chave, resultado,
                           mensagem, lido_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (caminho, tamanho, mtime, sha, chave, resultado, mensagem,
                     datetime.now().isoformat(timespec="seconds")))
                if resumo["vistos"] % 100 == 0:
                    conn.commit()
        if not simular:
            conn.commit()
    finally:
        conn.close()
    return resumo


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lê as DANFEs da Fitora para o painel.")
    ap.add_argument("--simular", action="store_true", help="lê tudo mas não grava (DRY_RUN)")
    ap.add_argument("--pasta", help="outra pasta (padrão: NOTAS FITORA do ano atual)")
    args = ap.parse_args(argv)
    resumo = varrer(args.pasta, simular=args.simular)
    print(resumo)
    return 0 if not resumo["erros"] else 1


if __name__ == "__main__":
    sys.exit(main())
