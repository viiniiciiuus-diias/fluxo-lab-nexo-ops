"""Botão Atualizar das páginas de logística (18/11, pedido do usuário).

A importação dos XMLs é do analise_faturamento e roda sozinha a cada 5 min. Quando uma NF acabou de
sair, ela ainda não está no banco e falta no Romaneio. Este botão roda a mesma importação na hora,
pelo programa do analise_faturamento (processo separado, sem janela), sem importar o código dele:
os projetos só conversam pelo banco e pelos programas de linha de comando.
A importação tem trava própria: se a automática estiver rodando, esta só avisa e não roda duas vezes.
"""
import os
import subprocess
import sys
from pathlib import Path

from cotacao import config

TEMPO_MAXIMO_S = 240


def projeto_faturamento():
    return config.db_faturamento().parents[1]


def importar_agora(origem="frete_romaneio", rodar=subprocess.run):
    """Roda a importação incremental (sem regerar o Excel). Devolve um dicionário com
    situacao ("ok", "em andamento", "falhou", "indisponível"), números e mensagem."""
    projeto = projeto_faturamento()
    python = projeto / "venv" / "Scripts" / "python.exe"
    if not python.exists() and os.environ.get("CR_DEMO") == "1":   # portfólio: um ambiente só (.venv na raiz)
        python = Path(sys.executable)
    if not python.exists():
        return {"situacao": "indisponível", "mensagem": f"Programa de importação não encontrado ({python})."}
    env = dict(os.environ, PYTHONUTF8="1")
    try:
        r = rodar([str(python), "-m", "scripts.importar_incremental", "--origem", origem, "--sem-excel"],
                  cwd=str(projeto), capture_output=True, text=True, encoding="utf-8", errors="replace",
                  timeout=TEMPO_MAXIMO_S, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"situacao": "falhou", "mensagem": f"A importação passou de {TEMPO_MAXIMO_S} s e foi deixada de lado."}
    except OSError as exc:
        return {"situacao": "falhou", "mensagem": f"Não consegui rodar a importação: {exc}"}
    return ler_saida(r.stdout or "", r.returncode)


def ler_saida(texto, codigo=0):
    """Lê o resumo que o importar_incremental imprime ("  notas_novas: 2")."""
    resumo = {"avisos": []}
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha.startswith("aviso:"):
            resumo["avisos"].append(linha[6:].strip())
        elif ":" in linha:
            chave, valor = (p.strip() for p in linha.split(":", 1))
            if chave.isidentifier():
                resumo[chave] = int(valor) if valor.isdigit() else valor
    if "situacao" not in resumo:
        andamento = "andamento" in texto.lower() or "rodando" in texto.lower()
        resumo["situacao"] = "em andamento" if andamento and codigo == 0 else "falhou"
        resumo["mensagem"] = texto.strip()[-300:] or "A importação não respondeu."
    return resumo
