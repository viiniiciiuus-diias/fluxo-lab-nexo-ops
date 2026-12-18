"""Observações do pedido (16/12) e Consulta de pedido: mesma tabela no Faturar e na consulta. Dados fictícios."""
from datetime import datetime

import pytest

from dashboard.utils import consulta, consulta_pedido as CP, fila_pedidos as fila, liberacoes as lib
from dashboard.utils import observacoes_pedido as OP, separacao as sep
from dashboard.utils.db import get_connection

A = "11222333000144"


def _ch(n):
    return f"352611{consulta.CNPJ_MATRIZ}55001{n:09d}1{n:08d}0"[:44]


def test_observacao_fica_no_pedido_com_historico_e_sem_duplicar(banco):
    t0 = datetime(2026, 12, 16, 9, 0)
    with get_connection(banco) as conn:
        lib.liberar(conn, [900010], "B2B", "veio na liberação", por="ana")       # observação antiga (origem liberação)
        id_, nova = OP.adicionar(conn, 900010, "  Perguntar  ao financeiro se está tudo correto ", por="gestor", agora=t0)
        assert nova and list((banco.parent / "backups").glob("faturamento_antes_observacoes_v2_*.db"))
        assert OP.adicionar(conn, 900010, "Perguntar ao financeiro se está tudo correto", por="outro") == (id_, False)
        with pytest.raises(ValueError):
            OP.adicionar(conn, 900010, "   ")
        with pytest.raises(ValueError):
            OP.adicionar(conn, 900010, "x", categoria="inventada")
        obs = OP.listar(conn, 900010)
        assert [o["texto"] for o in obs] == ["veio na liberação", "Perguntar ao financeiro se está tudo correto"]
        assert obs[0]["autor"] == "" and obs[0]["origem"] == "mensagem de liberação"       # a antiga não muda
        assert obs[1]["autor"] == "gestor" and obs[1]["atencao"] and obs[1]["categoria"] == "operacional"
        # o Faturar (lista) lê pela mesma função antiga
        assert fila.observacoes(conn, [900010])[900010] == ["veio na liberação",
                                                            "Perguntar ao financeiro se está tudo correto"]
        # editar guarda o texto anterior; resolver tira do destaque, sem apagar; reabrir volta
        assert OP.editar(conn, id_, "Perguntar ao financeiro antes de faturar", por="bia", atencao=False)
        assert OP.resolver(conn, id_, por="bia") and not OP.resolver(conn, id_, por="bia")
        assert fila.observacoes(conn, [900010])[900010] == ["veio na liberação"]
        assert 900010 not in OP.abertas(conn, [900010]) or len(OP.abertas(conn, [900010])[900010]) == 1
        o = OP.listar(conn, 900010)[1]
        assert not o["aberta"] and o["resolvida_por"] == "bia" and o["texto"] == "Perguntar ao financeiro antes de faturar"
        assert OP.reabrir(conn, id_, por="ana")
        acoes = [h["acao"] for h in OP.historico(conn, 900010)]
        assert acoes.count("criada") == 2 and "editada" in acoes and "resolvida" in acoes and "reaberta" in acoes
        h = next(h for h in OP.historico(conn, 900010) if h["acao"] == "editada" and h["texto_antes"])
        assert h["texto_antes"] == "Perguntar ao financeiro se está tudo correto" and h["por"] == "bia"
        # a observação continua quando o status muda (separado, liberado para faturar)
        sep.registrar_separacao(conn, [900010], datetime(2026, 12, 16, 8, 0), datetime(2026, 12, 16, 8, 10), entregue=True,
                                por="logistica.demo", agora=datetime(2026, 12, 16, 8, 30))
        assert [o["texto"] for o in OP.abertas(conn, [900010])[900010]] == ["veio na liberação",
                                                                            "Perguntar ao financeiro antes de faturar"]
        assert conn.execute("SELECT COUNT(*) FROM pedidos_observacoes WHERE numero = 900010").fetchone()[0] == 2


def test_leitura_com_a_tabela_antiga_sem_colunas_novas(banco):
    with get_connection(banco) as conn:
        fila._preparar_obs(conn)
        conn.execute("INSERT INTO pedidos_observacoes (numero, texto, registrada_em) VALUES (900020, 'antiga', 'x')")
        conn.commit()
        assert not OP.estrutura_completa(conn)
        assert OP.listar(conn, 900020)[0]["atencao"] and OP.abertas(conn)[900020][0]["texto"] == "antiga"
        assert fila.observacoes(conn)[900020] == ["antiga"]
        assert OP.historico(conn, 900020)[0]["acao"] == "criada"


def _dados(conn):
    conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                 "cnpj_cliente, valor_total, condicao_codigo, condicao_descricao, lido_em) "
                 "VALUES ('pedido_400001.pdf', 1, 1, 400001, 1, '2026-11-18', 'CLIENTE A', ?, 100.0, '001', '30 DIAS', "
                 "'2026-11-18T08:00')", (A,))
    conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (400001, '2026-11-18T09:00', 0)")
    conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                 "cnpj_cliente, valor_total, lido_em) VALUES ('pedido_281001.pdf', 1, 1, 281001, 1, '2026-11-01', "
                 "'CLIENTE B', '99888777000166', 77.0, 'x')")
    conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (281001, '2026-11-01T09:00', 0)")
    conn.execute("INSERT INTO notas (numero, chave_nfe, data, destinatario, documento_destinatario, valor_total, "
                 "status, imported_at) VALUES ('281001', ?, '2026-11-19T10:00:00-03:00', 'CLIENTE A', ?, 100.0, "
                 "'AUTORIZADA', 'x')", (_ch(281001), A))
    conn.commit()


def test_identificar_pedido_nf_e_ambiguo(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        assert [c["tipo"] for c in CP.identificar(conn, "400001")] == ["pedido"]
        # 281001 é pedido (de outro cliente) E NF: a tela pergunta, não escolhe
        assert [c["tipo"] for c in CP.identificar(conn, "281001")] == ["pedido", "nf"]
        assert [c["tipo"] for c in CP.identificar(conn, "NF 281001")] == ["nf"]
        assert [c["tipo"] for c in CP.identificar(conn, "000281001")] == ["nf"]
        assert [c["tipo"] for c in CP.identificar(conn, "pedido 281001")] == ["pedido"]
        assert CP.identificar(conn, "999999") == [] and CP.identificar(conn, "abc") == []


def test_ficha_do_pedido_e_da_nf_com_a_mesma_observacao(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        OP.adicionar(conn, 400001, "Conferir o endereço", por="ana")
        f = CP.ficha(conn, "pedido", 400001, ler_texto=lambda _c: "")
        assert [n["numero"] for n in f["nfs"]] == [281001] and f["situacao"][0] == "Faturado"
        assert [o["texto"] for o in f["observacoes"]] == ["Conferir o endereço"]
        oques = [o for _, o, _ in f["linha_do_tempo"]]
        assert "Entrou na fila de pedidos" in oques and "NF 281001 emitida" in oques and "Observação criada" in oques
        assert f["linha_do_tempo"] == sorted(f["linha_do_tempo"], key=lambda e: e[0])
        g = CP.ficha(conn, "nf", 281001, ler_texto=lambda _c: "")
        assert g["pedido_numero"] == 400001 and g["observacoes"] == f["observacoes"]
        # pedido sem NF
        h = CP.ficha(conn, "pedido", 281001, ler_texto=lambda _c: "")
        assert h["nfs"] == [] and h["situacao"][0] == "Aguardando separação"


def test_linha_do_tempo_sem_valor_para_quem_nao_ve_valores():
    from dashboard.utils import tela_consulta_pedido as T
    assert T._sem_valor("autorizada · R$ 1.079,01") == "autorizada"
    assert T._sem_valor("B2B · colado") == "B2B · colado"
