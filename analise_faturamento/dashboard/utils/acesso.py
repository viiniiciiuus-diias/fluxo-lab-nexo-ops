"""Quem pode alterar dados pelo dashboard.

O dashboard pode ser aberto por outros computadores da rede (quando o usuário
passa o endereço), mas **só esta máquina altera dados**: importar XML, botão
Atualizar, desconsiderar números de NF e administração de usuários. Pela rede,
tudo é somente leitura.

O IP vem da própria conexão de rede (não de um cabeçalho que o navegador possa
forjar); o Streamlit devolve `None` quando a conexão vem de 127.0.0.1/::1.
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


def aviso_somente_leitura():
    """Mostra, na barra lateral, que o acesso pela rede é só de consulta."""
    if not esta_maquina():
        st.sidebar.info("Somente consulta: alterações só no computador do faturamento "
                        "e com perfil que permite alterar dados.")
