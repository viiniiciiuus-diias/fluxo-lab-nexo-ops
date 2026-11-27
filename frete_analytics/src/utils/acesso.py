"""Quem pode gravar pelo dashboard: só este computador.

Outros computadores da rede podem abrir o endereço (o usuário passa o link),
mas só consultam: registrar cotações e anotar respostas só no computador do
faturamento. O IP vem da conexão de rede (o Streamlit devolve None para
127.0.0.1/::1). Mesma regra do analise_faturamento (dashboard/utils/acesso.py),
copiada de propósito: um projeto não importa arquivos internos do outro.
"""
import os
import socket

import streamlit as st


def _ips_desta_maquina():
    """Endereços deste computador (o navegador daqui pode vir por qualquer um)."""
    global _IPS
    if _IPS is None:
        ips = {"127.0.0.1", "::1"}
        try:
            ips |= {info[4][0].split("%")[0] for info in socket.getaddrinfo(socket.gethostname(), None)}
        except OSError:
            pass
        _IPS = ips
    return _IPS


_IPS = None


def esta_maquina():
    """True se pode alterar dados daqui.

    Com o login do portal (11/11): a página tem que ter sido aberta NESTE
    computador e o perfil do usuário ter a permissão "alterar_dados". O IP vem
    do X-Forwarded-For posto pelo Caddy (o painel só escuta 127.0.0.1, então só
    o Caddy e esta máquina falam com ele). Sem o portal (testes): regra antiga,
    pelo IP da conexão.
    """
    from .portal import ip_do_cliente, login_ligado, pode

    if login_ligado():
        ip = ip_do_cliente()
        return (not ip or ip in _ips_desta_maquina()) and pode("alterar_dados")
    if os.environ.get("CR_DEMO_ALTERAR") == "1":   # portfólio publicado: deixa o visitante testar os botões
        return True
    try:
        return st.context.ip_address is None
    except Exception:  # sem contexto de sessão (testes, modo bare): trata como local
        return True


# Liberações de gravação de QUALQUER PC da rede, por pessoa (24/11, usuário: carla.mendes salva cotações,
# faz romaneio de transportadora e atualiza a planilha de fretes do computador dela). A gravação acontece
# neste computador (banco, Excel); a pessoa só usa o navegador.
REGISTRAR_COTACOES = "registrar_cotacoes"
ROMANEIO_TRANSPORTADORA = "romaneio_transportadora"
ATUALIZAR_PLANILHA = "atualizar_planilha"


def pode_gravar(permissao):
    """Esta máquina (com alterar_dados) ou a permissão própria do portal, de qualquer PC."""
    from .portal import pode

    return esta_maquina() or pode(permissao)

