"""Recarrega os módulos do projeto que mudaram no disco desde que foram carregados.

Cópia do `analise_faturamento/dashboard/utils/recarga.py` (de propósito: um
projeto não importa arquivos do outro), feita em 10/11 a pedido do usuário para
o Frete Analytics também usar o código novo sem ser reaberto pelo .bat.

Por quê: o Streamlit relê a PÁGINA a cada atualização, mas pode manter na
memória a versão antiga dos módulos de cálculo (src/cotacao, utils, analysis,
charts). No analise_faturamento, em 06/11, isso deu "TypeError" e
"AttributeError" no dashboard que estava aberto desde antes da atualização. Cada página chama
`recarregar_modulos_alterados()` ANTES dos seus imports: se algum arquivo do
projeto mudou, recarrega os módulos do projeto na ordem em que foram
carregados (as dependências vêm primeiro) e a página segue com o código novo.
"""

import importlib
import os
import sys
import time
import types
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # pasta src do projeto
_PASTAS = [SRC / "cotacao", SRC / "utils", SRC / "analysis", SRC / "charts"]
_CARREGADO_EM = {}                                 # nome do módulo -> data do arquivo quando foi carregado
_ULTIMA_CHAMADA = [None]                           # hora em que a chamada anterior começou
# 13/11 (velocidade): resolver o caminho dos ~2.000 módulos carregados custava
# 0,4 s a cada clique. O arquivo de um módulo não muda: a resposta fica guardada.
_CAMINHO = {}                                      # (nome, id do módulo) -> caminho do projeto ou None


def _do_projeto(modulo, nome=None):
    chave = (nome, id(modulo))
    if chave not in _CAMINHO:
        _CAMINHO[chave] = _caminho_do_projeto(modulo)
    return _CAMINHO[chave]


def _caminho_do_projeto(modulo):
    if getattr(modulo, "__name__", None) == "__main__":   # o programa que sobe o painel (01/12: não recarrega)
        return None
    arquivo = getattr(modulo, "__file__", None)
    if not arquivo:
        return None
    caminho = Path(arquivo).resolve()
    if caminho.suffix != ".py" or not any(p in caminho.parents for p in _PASTAS):
        return None
    if caminho.name == "recarga.py":
        return None
    return caminho


def _religar_pacotes():
    """01/12 (AttributeError na página Vendedores: "module 'utils.vendedores' has no attribute 'analise_clientes'").
    O Streamlit, quando um arquivo muda, tira módulos de `sys.modules` por conta própria. O pacote (ex.: `utils`) pode
    continuar com o ATRIBUTO apontando para o módulo antigo, e `from utils import vendedores` devolve esse antigo (o
    import olha o atributo do pacote antes de `sys.modules`). Aqui cada atributo de pacote do projeto passa a apontar para
    o módulo que está em `sys.modules` agora; se o módulo saiu de lá, o atributo sai também e o próximo import lê o
    arquivo de novo."""
    for nome_pacote, pacote in list(sys.modules.items()):
        if not hasattr(pacote, "__path__") or _do_projeto(pacote, nome_pacote) is None:
            continue
        for attr, valor in list(vars(pacote).items()):
            if not isinstance(valor, types.ModuleType):
                continue
            nome = f"{nome_pacote}.{attr}"
            if getattr(valor, "__name__", None) != nome:
                continue
            atual = sys.modules.get(nome)
            if atual is None:
                try:
                    delattr(pacote, attr)
                except AttributeError:
                    pass
            elif atual is not valor:
                setattr(pacote, attr, atual)


def _anotar_falha(nome, erro):
    """Módulo que não recarregou: antes era engolido em silêncio (01/12). Vai para o log do painel (stderr)."""
    print(f"[recarga] {nome} não recarregou: {type(erro).__name__}: {erro}", file=sys.stderr, flush=True)


def recarregar_modulos_alterados():
    """Devolve os nomes dos módulos recarregados (lista vazia se nada mudou)."""
    # Primeira chamada neste processo: não dá para saber quando os módulos já
    # carregados foram lidos (ex.: dashboard aberto antes da atualização), então
    # recarrega todos uma vez. Depois disso, só o que mudar no disco.
    primeira_vez = not _CARREGADO_EM
    _religar_pacotes()
    inicio = time.time()
    projeto = []
    for nome, modulo in list(sys.modules.items()):
        caminho = _do_projeto(modulo, nome)
        if caminho is None:
            continue
        try:
            mtime = os.path.getmtime(caminho)
        except OSError:
            continue
        projeto.append((nome, modulo, mtime))
        # Primeira vez que vemos o módulo: ele foi importado DEPOIS da chamada
        # anterior (as páginas chamam isto antes dos imports). A referência é a
        # hora dessa chamada, não a data atual do arquivo: se o arquivo mudou
        # entre a importação e agora, a data atual esconderia a mudança.
        # Foi o que aconteceu em 10/11 (o aviso de pendências não aparecia;
        # provavelmente também o caso de 06/11 que só o reinício resolveu).
        _CARREGADO_EM.setdefault(nome, min(mtime, _ULTIMA_CHAMADA[0] or mtime))
    _ULTIMA_CHAMADA[0] = inicio

    mudou = primeira_vez or any(mtime > _CARREGADO_EM[nome] for nome, _, mtime in projeto)
    if not mudou:
        return []
    recarregados = []
    for nome, modulo, mtime in projeto:          # ordem de carga = dependências primeiro
        try:
            importlib.reload(modulo)
            _CARREGADO_EM[nome] = mtime
            recarregados.append(nome)
        except Exception as erro:  # um módulo que não recarrega não pode derrubar a página
            _anotar_falha(nome, erro)
    _religar_pacotes()
    return recarregados
