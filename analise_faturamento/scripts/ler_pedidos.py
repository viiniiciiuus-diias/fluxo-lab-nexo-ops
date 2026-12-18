"""Leitura do CABEÇALHO dos PDFs de pedido da pasta PEDIDOS (somente leitura).

Guarda em `pedidos_pdf` o número, a data, o cliente (código, nome, CNPJ/CPF),
o valor total, a condição de pagamento e (27/11) o vendedor de cada `pedido_<n>[_vN].pdf`.
Só arquivos novos ou alterados (nome + tamanho + data) são abertos.

Os padrões de texto são os mesmos do leitor de pedidos do frete_analytics
(`src\\cotacao\\leitor_pedido.py`); a cópia é proposital, porque um projeto não
importa arquivos internos do outro (até existir a camada base_dados\\acesso).
Aqui só o cabeçalho interessa: os itens não são lidos.
"""

import os
import re
from pathlib import Path

from dashboard.utils.db import now_iso

RE_ARQUIVO = re.compile(r"^pedido_(\d+)(?:_v(\d+))?\.pdf$", re.IGNORECASE)


def _num(txt):
    """'2.025,36' -> 2025.36"""
    return float(txt.replace(".", "").replace(",", "."))


def ler_cabecalho(texto):
    """Extrai o cabeçalho do texto da 1ª página do pedido do Protheus."""
    def busca(padrao, flags=0):
        return re.search(padrao, texto, flags)

    m = busca(r"Pedido N\s*\S?\s*(\d+).*?Data:\s*(\d{2})/(\d{2})/(\d{4})", re.S)
    if not m:
        raise ValueError("Não parece um pedido do Protheus (sem 'Pedido N°').")
    cli = busca(r"Cliente\s*:\s*(\d+)\s*-\s*(.+)")
    doc = busca(r"^(?:CNPJ|CPF)\s*:\s*([\d./-]+)\s*$", re.M)
    pag = busca(r"Forma de Pagamento\s*:\s*([A-Z0-9]+)\s*-\s*(.+)")
    total = busca(r"Valor Total \+ IPI\s+([\d.,]+)")
    vend = busca(r"Vendedor\s*:\s*\((\d*)\)\s*([^\n]*)")     # 27/11: "Vendedor: (000123) NOME" (mesmo padrão da consulta)
    return {
        "numero": int(m.group(1)),
        "data": f"{m.group(4)}-{m.group(3)}-{m.group(2)}",
        "codigo_cliente": cli.group(1) if cli else None,
        "nome_cliente": cli.group(2).strip() if cli else None,
        "cnpj_cliente": re.sub(r"\D", "", doc.group(1)) if doc else None,
        "valor_total": _num(total.group(1)) if total else None,
        "condicao_codigo": pag.group(1) if pag else None,
        "condicao_descricao": pag.group(2).strip() if pag else None,
        "vendedor_codigo": (vend.group(1) or "") if vend else "",
        "vendedor": " ".join(vend.group(2).split()) if vend else "",
    }


def _texto_pdf(caminho):
    import pdfplumber  # só carregado quando há pedido novo

    # 13/11: todas as páginas. Em pedido de duas páginas (ex.: 353694) o "Valor
    # Total + IPI" fica na última e o valor ficava vazio. Os campos do cabeçalho
    # pegam a 1ª ocorrência, que continua sendo a da 1ª página.
    with pdfplumber.open(caminho) as pdf:
        return "\n".join(pagina.extract_text() or "" for pagina in pdf.pages)


def atualizar_pedidos(conn, pasta, ler_texto=None):
    """Lê os pedidos novos/alterados da pasta. Retorna (novos, erros, avisos).

    Não abre transação própria: quem chama decide o commit.
    """
    ler_texto = ler_texto or _texto_pdf
    pasta = Path(pasta)
    avisos = []
    try:
        entradas = [e for e in os.scandir(pasta) if e.is_file() and RE_ARQUIVO.match(e.name)]
    except OSError as exc:
        return 0, 0, [f"Pasta de pedidos inacessível ({pasta}): {exc.strerror or exc}"]

    # Lido sem valor total (e sem erro) é relido: foi o caso do pedido de duas
    # páginas antes da correção de 13/11. É raro (1 pedido), não pesa.
    conhecidos = {
        r["arquivo"]: (r["tamanho"], r["modificado_ns"])
        # 27/11: sem vendedor lido (NULL: lido antes da coluna existir) também é relido, uma vez
        for r in conn.execute("SELECT arquivo, tamanho, modificado_ns FROM pedidos_pdf "
                              "WHERE NOT (valor_total IS NULL AND erro IS NULL) "
                              "AND NOT (vendedor IS NULL AND erro IS NULL)")
    }
    novos = erros = 0
    for entrada in sorted(entradas, key=lambda e: e.name):
        info = entrada.stat()
        if conhecidos.get(entrada.name) == (info.st_size, info.st_mtime_ns):
            continue
        m = RE_ARQUIVO.match(entrada.name)
        dados = {"numero": int(m.group(1)), "versao": int(m.group(2) or 1)}
        erro = None
        try:
            cab = ler_cabecalho(ler_texto(entrada.path))
            if cab["numero"] != dados["numero"]:
                avisos.append(f"{entrada.name}: o PDF diz pedido {cab['numero']}")
            dados.update({k: v for k, v in cab.items() if k != "numero"})
        except Exception as exc:  # um PDF ruim não para a leitura dos outros
            erro = f"{type(exc).__name__}: {exc}"
            erros += 1
            avisos.append(f"{entrada.name}: {erro}")
        conn.execute(
            """
            INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data,
                codigo_cliente, nome_cliente, cnpj_cliente, valor_total, condicao_codigo,
                condicao_descricao, vendedor_codigo, vendedor, erro, lido_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(arquivo) DO UPDATE SET
                tamanho=excluded.tamanho, modificado_ns=excluded.modificado_ns,
                numero=excluded.numero, versao=excluded.versao, data=excluded.data,
                codigo_cliente=excluded.codigo_cliente, nome_cliente=excluded.nome_cliente,
                cnpj_cliente=excluded.cnpj_cliente, valor_total=excluded.valor_total,
                condicao_codigo=excluded.condicao_codigo,
                condicao_descricao=excluded.condicao_descricao,
                vendedor_codigo=excluded.vendedor_codigo, vendedor=excluded.vendedor,
                erro=excluded.erro, lido_em=excluded.lido_em
            """,
            (entrada.name, info.st_size, info.st_mtime_ns, dados["numero"], dados["versao"],
             dados.get("data"), dados.get("codigo_cliente"), dados.get("nome_cliente"),
             dados.get("cnpj_cliente"), dados.get("valor_total"), dados.get("condicao_codigo"),
             dados.get("condicao_descricao"), dados.get("vendedor_codigo"), dados.get("vendedor"), erro, now_iso()),
        )
        if not erro:
            novos += 1
    return novos, erros, avisos
