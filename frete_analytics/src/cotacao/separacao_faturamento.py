"""Caixas e volumes que a logística lançou na separação (30/11, pedido do usuário: "quando aparecer pedido de
transportadora para faturar, um botão para ir direto para a cotação, já com a mensagem pronta").

A separação é lançada no analise_faturamento (página Separação de pedidos, tabela `separacao_mensagens`). Aqui o banco
dele é lido SÓ LEITURA, como na view v_frete_nf, e a linha que está valendo vira o mesmo formato que
`mensagem_grupo.interpretar` devolve. Assim a mensagem de cotação sai igual à da mensagem colada do grupo, sem colar.
"""
import re
import sqlite3
from contextlib import closing

from . import config

# "3 CX 2, 1 CX COQ, 2 CX 1 ANTIGA" (formato de analise_faturamento utils/mensagem_separacao.caixas_texto)
RE_ITEM = re.compile(r"^\s*(\d+)\s+(CX\s+.+?)\s*$", re.I)
TIPOS = {"TRANSPORTADORA": "TRANSPORTADORA", "NOSSO CARRO": "NOSSO_CARRO"}


def caixas_do_texto(texto):
    """'3 CX 2, 1 CX COQ' -> [{'quantidade': 3, 'codigo': 'CX 2', 'texto': '3 CX 2'}, ...]."""
    caixas = []
    for parte in str(texto or "").split(","):
        m = RE_ITEM.match(parte)
        if m:
            caixas.append({"quantidade": int(m.group(1)), "codigo": " ".join(m.group(2).upper().split()),
                           "texto": parte.strip()})
    return caixas


def grupo_do_pedido(numero, caminho=None):
    """Separação do pedido no formato de `mensagem_grupo.interpretar`, mais `separador` e `envio`; None se o pedido
    não tem separação lançada (ou o banco do faturamento não abre)."""
    caminho = caminho or config.db_faturamento()
    try:
        with closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=10)) as c:
            row = c.execute(
                "SELECT ordem, envio, caixas, volumes, separador FROM separacao_mensagens "
                "WHERE numero = ? AND desfeito_em IS NULL ORDER BY id DESC LIMIT 1", (int(numero),)).fetchone()
    except (sqlite3.Error, ValueError, TypeError):
        return None
    if not row:
        return None
    ordem, envio, texto, volumes, separador = row
    caixas = caixas_do_texto(texto)
    soma = sum(c["quantidade"] for c in caixas)
    avisos = []
    if not caixas and not volumes:
        avisos.append("A separação ainda não tem caixas nem volumes lançados: confira com a logística.")
    elif volumes and soma and int(volumes) != soma:
        avisos.append(f"A separação tem {int(volumes)} volumes e {soma} caixas.")
    return {"pedido": int(numero), "ordem": ordem, "tipo": TIPOS.get(str(envio or "").upper()),
            "caixas": caixas, "total_volumes": max(soma, int(volumes or 0)), "avisos": avisos,
            "envio": envio or "A DEFINIR", "separador": separador}


def escolher_grupo(grupo_colado, numero, buscar=None):
    """De onde vêm caixas e volumes da Nova cotação (07/12, pedido do usuário: "até quando eu colocar só o pedido e já
    tiver os dados de volumes nos pedidos liberados, sem eu ter que colar a mensagem").

    - Mensagem colada do mesmo pedido (ou sem número de pedido): vale a mensagem.
    - Só o número, ou um número diferente do da mensagem colada: vale a separação lançada pela logística.
    - Sem separação desse número: None (a tela pede para colar a mensagem).
    Devolve (grupo, veio_da_separacao)."""
    buscar = buscar or grupo_do_pedido
    n = int(numero or 0)
    if grupo_colado and (not n or not grupo_colado.get("pedido") or int(grupo_colado["pedido"]) == n):
        return grupo_colado, False
    if n:
        g = buscar(n)
        if g:
            return g, True
    return None, False
