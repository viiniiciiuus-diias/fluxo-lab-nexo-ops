"""Botão "Atualizar" e situação da última importação (barra lateral)."""

from datetime import datetime

import streamlit as st

from .acesso import esta_maquina
from .db import get_connection


def ultima_execucao():
    """Última execução da importação incremental, ou None."""
    try:
        with get_connection() as conn:
            existe = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='execucoes_importacao'"
            ).fetchone()
            if not existe:
                return None
            row = conn.execute(
                "SELECT * FROM execucoes_importacao WHERE fim IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
    except Exception:
        return None


def _quando(iso):
    try:
        momento = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or "?"
    minutos = int((datetime.now() - momento).total_seconds() // 60)
    if minutos < 1:
        quando = "agora"
    elif minutos < 60:
        quando = f"há {minutos} min"
    else:
        quando = momento.strftime("%d/%m %H:%M")
    return f"{momento:%d/%m/%Y %H:%M} ({quando})"


def bloco_atualizar():
    st.header("Atualização")

    ultima = ultima_execucao()
    if ultima:
        texto = f"Última: {_quando(ultima['fim'])} · {ultima['situacao']}"
        if ultima["situacao"] == "ok":
            st.caption(texto)
        else:
            st.warning(texto)
    else:
        st.caption("Nenhuma importação automática registrada ainda.")

    if not esta_maquina():
        st.info("Acesso pela rede: somente consulta. Atualizações e alterações só no "
                "computador do faturamento.")
        return

    if st.button("Atualizar", width="stretch", help="Lê só os XMLs novos da TEMP BKP e de data\\"):
        from scripts.importar_incremental import ImportacaoEmAndamento, executar

        with st.spinner("Lendo XMLs novos..."):
            try:
                resumo = executar(acionado_por="dashboard")
            except ImportacaoEmAndamento as exc:
                resumo = {"situacao": "em andamento", "avisos": [str(exc)]}
        st.session_state["resultado_atualizacao"] = resumo
        st.cache_data.clear()
        st.rerun()

    resumo = st.session_state.pop("resultado_atualizacao", None)
    if resumo:
        if resumo["situacao"] == "em andamento":
            st.info(resumo["avisos"][0])
        else:
            msg = (f"{resumo.get('notas_novas', 0)} nota(s) nova(s), "
                   f"{resumo.get('eventos_novos', 0)} evento(s), "
                   f"{resumo.get('inutilizacoes_novas', 0)} inutilização(ões), "
                   f"{resumo.get('pedidos_novos', 0)} pedido(s), "
                   f"{resumo.get('erros', 0)} erro(s).")
            (st.success if resumo["situacao"] == "ok" else st.warning)(msg)
            for aviso in resumo.get("avisos", [])[:5]:
                st.caption(aviso)
