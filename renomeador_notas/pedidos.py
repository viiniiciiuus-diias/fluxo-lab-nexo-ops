"""
Renomeação automática dos PDFs de pedido.

Os pedidos são salvos pelo navegador com o nome genérico
"TOTVS Manufatura (TOTVS) 02.9.0005.pdf". Este módulo varre a pasta de
pedidos a cada 3 segundos (para liberar logo o nome padrão do TOTVS), lê o número do pedido dentro do PDF e renomeia para
"pedido_<numero>.pdf".

Por que VARREDURA e não monitoramento por eventos (watchdog)?
- A pasta fica na rede: eventos de pasta de rede podem se perder quando a
  conexão oscila.
- O computador é desligado à noite: a varredura encontra, ao ligar, tudo o
  que chegou enquanto ele estava desligado.

Regras de segurança:
- Nunca sobrescreve: se pedido_<n>.pdf já existe, o novo vira _v2, _v3...
- Só renomeia (não move nem apaga nada).
- Só mexe em PDF que seja pedido da Nexo Ops; outros PDFs ficam como estão.
- Só mexe em arquivo que terminou de ser gravado (tamanho e data parados).
- DRY_RUN_PEDIDOS = True apenas registra no log o que faria.
"""

import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[1] / "demo_dados" / "rede")

# ============================================================
# CONFIGURAÇÃO
# ============================================================

# {ano} é trocado pelo ano atual a cada varredura (a pasta muda todo ano).
MODELO_PASTA_PEDIDOS = REDE_DEMO + "/{ano}/FATURAMENTO/PEDIDOS"

INTERVALO_SEGUNDOS = 3

# True  = só registra no log o que faria.
# False = renomeia de verdade.
DRY_RUN_PEDIDOS = False

# Arquivo precisa estar parado há pelo menos este tempo para ser processado.
SEGUNDOS_PARADO = 2


# ============================================================
# REGRAS
# ============================================================

RE_NOME_FINAL = re.compile(r"^pedido_\d+(_v\d+)?\.pdf$", re.IGNORECASE)
RE_NUMERO = re.compile(r"Pedido\s+N\s*[°º]\s*(\d{4,9})", re.IGNORECASE)


def pasta_pedidos(agora=None):
    agora = agora or datetime.now()
    return MODELO_PASTA_PEDIDOS.format(ano=agora.year)


def ja_renomeado(nome):
    return bool(RE_NOME_FINAL.match(nome))


def numero_do_pedido(texto):
    """Número do pedido, ou None se o texto não for de um pedido da Nexo Ops."""
    if not texto or "NEXO OPS" not in texto.upper():
        return None
    achados = set(RE_NUMERO.findall(texto))
    if len(achados) != 1:
        # nenhum número, ou números diferentes no mesmo PDF: não arrisca
        return None
    return achados.pop()


def nome_livre(pasta, numero):
    """pedido_<n>.pdf; se já existir, pedido_<n>_v2.pdf, _v3..."""
    nome = f"pedido_{numero}.pdf"
    versao = 1
    while os.path.exists(os.path.join(pasta, nome)):
        versao += 1
        nome = f"pedido_{numero}_v{versao}.pdf"
    return nome


def arquivo_parado(caminho, agora=None):
    """True se o arquivo não muda há SEGUNDOS_PARADO e não está vazio."""
    try:
        info = os.stat(caminho)
    except OSError:
        return False
    agora = agora or time.time()
    return info.st_size > 0 and (agora - info.st_mtime) >= SEGUNDOS_PARADO


# ============================================================
# PROCESSAMENTO
# ============================================================

class RenomeadorPedidos:
    """
    ler_texto(caminho) -> str : extrai o texto do PDF ("" se falhar)
    log(mensagem)             : registra no log do renomeador
    """

    def __init__(self, ler_texto, log, dry_run=None):
        self.ler_texto = ler_texto
        self.log = log
        self.dry_run = DRY_RUN_PEDIDOS if dry_run is None else dry_run
        # arquivos que não são pedido: lembrados para não reler nem logar
        # a cada 3 segundos. Chave = (nome, tamanho, data de modificação).
        self._ignorados = set()
        # simulação: nomes já "reservados" nesta execução
        self._reservados = set()
        self._pasta_ok = None

    def processar(self, pasta, nome):
        """Processa um arquivo. Retorna o novo nome, ou None."""
        caminho = os.path.join(pasta, nome)

        if not nome.lower().endswith(".pdf") or ja_renomeado(nome):
            return None

        try:
            info = os.stat(caminho)
        except OSError:
            return None
        chave = (nome, info.st_size, info.st_mtime)
        if chave in self._ignorados:
            return None

        if not arquivo_parado(caminho):
            return None  # ainda sendo gravado: tenta na próxima varredura

        texto = self.ler_texto(caminho)
        if not texto:
            return None  # PDF ainda incompleto ou ilegível: tenta na próxima varredura

        numero = numero_do_pedido(texto)
        if not numero:
            self._ignorados.add(chave)
            self.log(f"PEDIDO: arquivo mantido (não identificado como pedido): {nome}")
            return None

        novo = nome_livre(pasta, numero)
        while self.dry_run and novo in self._reservados:
            # em simulação o arquivo não é renomeado de fato; evita repetir nome
            base, _, versao = novo[:-4].partition("_v")
            novo = f"pedido_{numero}_v{int(versao or 1) + 1}.pdf"

        if self.dry_run:
            self._reservados.add(novo)
            self._ignorados.add(chave)
            self.log(f"[TESTE] PEDIDO: {nome} -> {novo}")
            return novo

        try:
            os.rename(caminho, os.path.join(pasta, novo))
        except OSError as erro:
            # arquivo aberto em outro programa, rede caiu etc.
            self.log(f"PEDIDO: não foi possível renomear {nome} (tentará de novo): {erro}")
            return None

        self.log(f"PEDIDO: {nome} -> {novo}")
        return novo

    def varrer(self, pasta=None):
        pasta = pasta or pasta_pedidos()

        if not os.path.isdir(pasta):
            if self._pasta_ok is not False:
                self.log(f"PEDIDO: pasta inacessível, tentando novamente: {pasta}")
            self._pasta_ok = False
            return []

        if self._pasta_ok is False:
            self.log(f"PEDIDO: pasta acessível novamente: {pasta}")
        self._pasta_ok = True

        renomeados = []
        try:
            nomes = sorted(os.listdir(pasta))
        except OSError as erro:
            self.log(f"PEDIDO: erro ao listar {pasta}: {erro}")
            return []

        for nome in nomes:
            try:
                novo = self.processar(pasta, nome)
                if novo:
                    renomeados.append((nome, novo))
            except Exception as erro:  # um arquivo com problema não para os outros
                self.log(f"PEDIDO: ERRO em {nome}: {erro}")
        return renomeados


def iniciar_em_segundo_plano(ler_texto, log):
    """Inicia a varredura periódica numa thread que acompanha o renomeador."""
    renomeador = RenomeadorPedidos(ler_texto, log)
    log(
        f"PEDIDOS: monitorando {pasta_pedidos()} a cada {INTERVALO_SEGUNDOS}s "
        f"- modo de teste: {'LIGADO' if renomeador.dry_run else 'DESLIGADO'}"
    )

    def laco():
        while True:
            try:
                renomeador.varrer()
            except Exception as erro:
                log(f"PEDIDO: ERRO na varredura: {erro}")
            time.sleep(INTERVALO_SEGUNDOS)

    thread = threading.Thread(target=laco, name="pedidos", daemon=True)
    thread.start()
    return thread
