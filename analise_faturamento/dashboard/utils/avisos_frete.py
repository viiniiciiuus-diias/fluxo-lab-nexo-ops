"""Avisos de canhoto do nosso carro e de NF sem agendamento (25/11, item 10, pedido do usuário).

- Canhoto: NF de romaneio do NOSSO CARRO sem canhoto (nem marcada "sem canhoto") há DIAS_CANHOTO dias úteis,
  contados do retorno do carro (sem retorno, da saída; sem saída, do dia do romaneio). Transportadoras e Correios
  ficam fora (usuário: "nem sempre teremos" o canhoto e o aviso ficaria cheio de pendências desnecessárias).
- Agendamento: NF de cliente que agenda (Bazar Estrela, MEGAMAX) ainda "A agendar"/"Reagendar" há DIAS_SEM_AGENDAMENTO
  dia útil desde a emissão.

Regras copiadas do frete_analytics (`romaneio.canhotos_atrasados` e `agendamentos.sem_agendamento`), porque os
projetos não importam o código um do outro: MUDAR NOS DOIS. O banco do Frete Analytics é lido em SÓ LEITURA.
Diferença conhecida: aqui a NF herda o agendamento do pedido pelo vínculo exato, pelo Protheus ou pelo digitado
(`consulta.vinculos`); o frete também usa o "pedido provável pelos itens". A página Agendamentos é a referência.
"""

import sqlite3
from contextlib import closing
from datetime import date

import numpy as np
import streamlit as st

from .paths import PROJECT_ROOT

DB_FRETE = PROJECT_ROOT.parent / "frete_analytics" / "data" / "cotacoes.db"
NOSSO_CARRO = "NOSSO CARRO"
DIAS_CANHOTO = 5
INICIO_CANHOTOS = "2026-11-24"          # pasta comum de canhotos (Faturar + Saídas do dia); antes não havia controle
CLIENTES_AGENDAMENTO = {"52345678": "BAZAR ESTRELA", "07333444": "MEGAMAX ATACADO"}
DIAS_SEM_AGENDAMENTO = 1
INICIO_AVISO_AGENDAMENTO = date(2026, 11, 18)   # 1º agendamento registrado; NFs de antes nunca foram anotadas
PENDENTES = ("A agendar", "Reagendar")


def conectar_frete_ro(caminho=None):
    """Conexão SÓ LEITURA ao cotacoes.db; None se o arquivo não existe."""
    caminho = caminho or DB_FRETE
    if not caminho.exists():
        return None
    return closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=30))


def dias_uteis(de, ate):
    """Dias úteis (seg a sex, sem feriados) de `de` até `ate` (0 no mesmo dia)."""
    return int(np.busday_count(de, ate)) if de < ate else 0


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def canhotos_atrasados(conn_frete, hoje, na_pasta, dias=DIAS_CANHOTO):
    """[{nf, romaneio, desde, dias}] das NFs do nosso carro sem canhoto há `dias` dias úteis ou mais.
    `na_pasta`: {nf: arquivo} da pasta CANHOTOS ASSINADOS; None (pasta sem resposta) devolve None."""
    if na_pasta is None:
        return None
    if not (_tem(conn_frete, "romaneios") and _tem(conn_frete, "romaneio_notas")):
        return []
    saida = ("(SELECT substr(saiu_em, 1, 10) FROM romaneio_saidas s WHERE s.romaneio_id = r.id "
             "AND s.desfeita_em IS NULL ORDER BY s.id DESC LIMIT 1)" if _tem(conn_frete, "romaneio_saidas") else "NULL")
    retorno = ("(SELECT substr(retornou_em, 1, 10) FROM romaneio_retornos t WHERE t.romaneio_id = r.id "
               "AND t.desfeita_em IS NULL ORDER BY t.id DESC LIMIT 1)"
               if _tem(conn_frete, "romaneio_retornos") else "NULL")
    linhas = conn_frete.execute(f"""
        SELECT n.nf, r.id, COALESCE({retorno}, {saida}, r.dia) FROM romaneio_notas n
        JOIN romaneios r ON r.id = n.romaneio_id
        WHERE r.cancelado_em IS NULL AND n.nao_entregue_em IS NULL AND UPPER(r.transportadora) = ? AND r.dia >= ?
        ORDER BY r.id""", (NOSSO_CARRO, INICIO_CANHOTOS)).fetchall()
    com = set(na_pasta)
    if _tem(conn_frete, "canhotos"):
        com |= {int(r[0]) for r in conn_frete.execute("SELECT nf FROM canhotos")}
    sem = ({int(r[0]) for r in conn_frete.execute("SELECT nf FROM canhotos_ausentes WHERE desfeito_em IS NULL")}
           if _tem(conn_frete, "canhotos_ausentes") else set())
    ultimo = {}
    for nf, rom, desde in linhas:            # NF entregue de novo em outro romaneio: vale o mais novo
        ultimo[int(nf)] = (int(rom), date.fromisoformat(desde[:10]))
    saida_l = [{"nf": nf, "romaneio": rom, "desde": desde, "dias": dias_uteis(desde, hoje)}
               for nf, (rom, desde) in ultimo.items() if nf not in com and nf not in sem]
    return sorted([x for x in saida_l if x["dias"] >= dias], key=lambda x: (-x["dias"], x["nf"]))


def _atuais(conn_frete, tabela, chave):
    if not _tem(conn_frete, tabela):
        return {}
    return {int(r[0]): r[1] for r in conn_frete.execute(
        f"SELECT {chave}, situacao FROM {tabela} WHERE id IN (SELECT MAX(id) FROM {tabela} GROUP BY {chave})")}


# 03/12 (usuário): "apenas nos pedidos da Bazar Estrela, quando for liberado, deve aparecer uma coluna de data de agendamento".
RAIZ_BAZAR_ESTRELA = "52345678"


def _agendamentos_completos(conn_frete, tabela, chave):
    """{numero: (situacao, data_agendada, hora)} da última anotação de cada pedido/NF (só leitura)."""
    if conn_frete is None or not _tem(conn_frete, tabela):
        return {}
    return {int(r[0]): (r[1], r[2], r[3]) for r in conn_frete.execute(
        f"""SELECT {chave}, situacao, data_agendada, COALESCE(hora, '') FROM {tabela}
            WHERE id IN (SELECT MAX(id) FROM {tabela} GROUP BY {chave})""")}


def texto_agendamento(situacao, data_agendada=None, hora=""):
    """"📅 05/12 09:00" (agendado), "⚠️ A agendar", "⚠️ Reagendar", "✅ Entregue"."""
    if situacao in (None, "", PENDENTES[0]) and not data_agendada:
        return "⚠️ A agendar"
    if situacao == PENDENTES[1]:
        return "⚠️ Reagendar" + (f" (era {date.fromisoformat(data_agendada[:10]):%d/%m})" if data_agendada else "")
    if situacao == "Entregue":
        return "✅ Entregue"
    if data_agendada:
        return f"📅 {date.fromisoformat(data_agendada[:10]):%d/%m}" + (f" {hora}" if hora else "")
    return f"⚠️ {situacao}"


def agendamento_dos_pedidos(conn_frete, pedidos):
    """{pedido: texto} só para os pedidos da Bazar Estrela. `pedidos`: [(pedido, cnpj, nf ou None)].
    Vale a anotação da NF (página Agendamentos) e, sem ela, a do pedido; sem nada = "A agendar"."""
    arm = [(int(p), nf) for p, cnpj, nf in pedidos if str(cnpj or "")[:8] == RAIZ_BAZAR_ESTRELA]
    if not arm:
        return {}
    ag_nf = _agendamentos_completos(conn_frete, "agendamentos", "nf")
    ag_ped = _agendamentos_completos(conn_frete, "agendamentos_pedido", "pedido")
    out = {}
    for p, nf in arm:
        try:
            nf = int(nf) if nf is not None and not (isinstance(nf, float) and np.isnan(nf)) else None
        except (TypeError, ValueError):
            nf = None
        reg = (ag_nf.get(nf) if nf else None) or ag_ped.get(p)
        out[p] = texto_agendamento(*reg) if reg else texto_agendamento(None)
    return out


def datas_dos_pedidos(conn_frete, pedidos):
    """07/12: {pedido: "AAAA-MM-DD"} da data combinada dos pedidos da Bazar Estrela (mesma prioridade de
    `agendamento_dos_pedidos`: NF > pedido). Só quando o texto seria "📅" (agendado com data; Reagendar e Entregue não)."""
    arm = [(int(p), nf) for p, cnpj, nf in pedidos if str(cnpj or "")[:8] == RAIZ_BAZAR_ESTRELA]
    if not arm:
        return {}
    ag_nf = _agendamentos_completos(conn_frete, "agendamentos", "nf")
    ag_ped = _agendamentos_completos(conn_frete, "agendamentos_pedido", "pedido")
    out = {}
    for p, nf in arm:
        try:
            nf = int(nf) if nf is not None and not (isinstance(nf, float) and np.isnan(nf)) else None
        except (TypeError, ValueError):
            nf = None
        reg = (ag_nf.get(nf) if nf else None) or ag_ped.get(p)
        if reg and reg[1] and texto_agendamento(*reg).startswith("📅"):
            out[p] = str(reg[1])[:10]
    return out


def sem_agendamento(conn_frete, conn_fat, hoje, dias=DIAS_SEM_AGENDAMENTO, vinculo=None):
    """[{nf, cliente, loja, cidade, dias}] das NFs de cliente que agenda ainda sem data combinada.
    `vinculo`: {nf: pedido}; None = `consulta.vinculos(conn_fat)` (só calculado se algum pedido tiver agendamento)."""
    linhas = conn_fat.execute(
        """SELECT CAST(numero AS INTEGER), substr(data, 1, 10), COALESCE(destinatario, ''), COALESCE(cidade_dest, ''),
                  COALESCE(documento_destinatario, '') FROM v_frete_nf
           WHERE status = 'AUTORIZADA' AND venda = 1 AND substr(data, 1, 10) >= ? ORDER BY numero""",
        (INICIO_AVISO_AGENDAMENTO.isoformat(),)).fetchall()
    linhas = [x for x in linhas if str(x[4])[:8] in CLIENTES_AGENDAMENTO]
    if not linhas:
        return []
    ag_nf = _atuais(conn_frete, "agendamentos", "nf") if conn_frete is not None else {}
    ag_ped = _atuais(conn_frete, "agendamentos_pedido", "pedido") if conn_frete is not None else {}
    if vinculo is None and ag_ped:
        from .consulta import vinculos
        vinculo = vinculos(conn_fat)[0]
    vinculo = vinculo or {}
    out = []
    for nf, emissao, loja, cidade, doc in linhas:
        situacao = ag_nf.get(nf) or ag_ped.get(vinculo.get(nf)) or PENDENTES[0]
        d = dias_uteis(date.fromisoformat(emissao), hoje)
        if situacao in PENDENTES and d >= dias:
            out.append({"nf": nf, "cliente": CLIENTES_AGENDAMENTO[str(doc)[:8]], "loja": loja.upper(),
                        "cidade": cidade.upper(), "dias": d})
    return sorted(out, key=lambda x: (-x["dias"], x["nf"]))


# 15/12 (usuário): "preciso que fique um aviso de email não enviado para o bazar_estrela [...] só sair quando eu marcar quando
# enviado". Cópia de frete_analytics `agendamentos.emails_pendentes` (MUDAR NOS DOIS): NF autorizada da Bazar Estrela, de venda
# ou com item de bonificação, emitida desde INICIO_AVISO_EMAIL, sem marcação "enviado" em agendamento_emails (só leitura).
INICIO_AVISO_EMAIL = date(2026, 12, 1)


def sem_email(conn_frete, conn_fat):
    """[nf] das NFs da Bazar Estrela com o e-mail de agendamento ainda não marcado como enviado."""
    linhas = conn_fat.execute(
        """SELECT CAST(v.numero AS INTEGER) FROM v_frete_nf v
           WHERE v.status = 'AUTORIZADA' AND substr(v.data, 1, 10) >= ?
             AND substr(COALESCE(v.documento_destinatario, ''), 1, 8) = ?
             AND (v.venda = 1 OR EXISTS (SELECT 1 FROM notas n JOIN itens i ON i.nota_id = n.id
                                         WHERE CAST(n.numero AS INTEGER) = CAST(v.numero AS INTEGER)
                                           AND i.tipo_operacao = 'BONIFICACAO'))
           ORDER BY 1""", (INICIO_AVISO_EMAIL.isoformat(), RAIZ_BAZAR_ESTRELA)).fetchall()
    enviados = set()
    if conn_frete is not None and _tem(conn_frete, "agendamento_emails"):
        enviados = {int(r[0]) for r in conn_frete.execute(
            """SELECT nf FROM agendamento_emails WHERE enviado = 1
               AND id IN (SELECT MAX(id) FROM agendamento_emails GROUP BY nf)""")}
    return [nf for (nf,) in linhas if nf not in enviados]


@st.cache_data(ttl=300, show_spinner=False)
def contar_agora(hoje_iso):
    """{canhotos, agendamentos} de agora (None = não deu para ler). Guardado por 5 min."""
    from . import canhotos as canh
    from .pendencias import conectar
    hoje = date.fromisoformat(hoje_iso)
    con = conectar_frete_ro()
    if con is None:
        return {"canhotos": None, "agendamentos": None, "emails": None}
    with con as cf, conectar() as conn:
        c = canhotos_atrasados(cf, hoje, canh.na_pasta())
        a = sem_agendamento(cf, conn, hoje)
        e = sem_email(cf, conn)
    return {"canhotos": None if c is None else len(c), "agendamentos": len(a), "emails": len(e)}


def _link(texto, url):
    st.markdown(f'<a href="{url}" target="_self">{texto}</a>', unsafe_allow_html=True)


def lateral():
    """Avisos no menu lateral, cada um só para quem pode abrir a página onde ele se resolve. Nunca derruba a página."""
    from .portal import area, pode

    lado = area("avisos")     # 17/12: faixa abaixo do menu do topo (antes, menu lateral)
    ver_canhoto = pode("fretes/Saidas_do_dia") or pode("faturamento/Faturar")
    ver_agenda = pode("fretes/Agendamentos")
    ver_email = ver_agenda and pode("email_agendamento")   # 15/12: quem monta o e-mail
    if not (ver_canhoto or ver_agenda):
        return
    try:
        n = contar_agora(date.today().isoformat())
    except Exception as erro:
        lado.caption(f"Avisos de canhoto e agendamento indisponíveis agora ({type(erro).__name__})")
        return
    if ver_canhoto and n["canhotos"]:
        with lado.container(border=True):
            st.markdown(f"**:orange-badge[{n['canhotos']}] canhoto(s) do nosso carro atrasado(s) "
                        f"({DIAS_CANHOTO}+ dias úteis)**")
            if pode("fretes/Saidas_do_dia"):
                _link("🧾 Abrir Saídas do dia", "/fretes/Saidas_do_dia")
            else:
                st.caption("Envie pelo Faturar > Controle > Canhotos.")
    if ver_email and n.get("emails"):
        with lado.container(border=True):
            st.markdown(f"**:red-badge[{n['emails']}] NF(s) da Bazar Estrela com o e-mail NÃO ENVIADO**")
            _link("✉️ Abrir Agendamentos", "/fretes/Agendamentos")
    if ver_agenda and n["agendamentos"]:
        with lado.container(border=True):
            st.markdown(f"**:orange-badge[{n['agendamentos']}] NF(s) de cliente que agenda ainda sem agendamento**")
            _link("📅 Abrir Agendamentos", "/fretes/Agendamentos")
