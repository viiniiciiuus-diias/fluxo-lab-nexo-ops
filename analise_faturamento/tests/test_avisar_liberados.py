"""Aviso do Windows de pedido liberado para faturamento (27/11). A notificação em si é trocada por uma falsa."""
import sqlite3

from scripts import avisar_liberados as av


def _banco(caminho):
    c = sqlite3.connect(caminho)
    c.executescript("""
        CREATE TABLE separacao_eventos (id INTEGER PRIMARY KEY, numero INTEGER, etapa TEXT, quando TEXT,
            registrado_em TEXT, por TEXT, obs TEXT, desfeito_em TEXT);
        CREATE TABLE separacao_mensagens (id INTEGER PRIMARY KEY, numero INTEGER, envio TEXT, separador TEXT,
            desfeito_em TEXT);
        CREATE TABLE pedidos_pdf (id INTEGER PRIMARY KEY, numero INTEGER, versao INTEGER, nome_cliente TEXT);
        INSERT INTO separacao_eventos (numero, etapa, quando, por) VALUES (100, 'entregue', '2026-11-27T08:00', 'x');
    """)
    c.commit()
    return c


def test_avisa_so_liberacao_nova(tmp_path, monkeypatch):
    banco = tmp_path / "f.db"
    c = _banco(banco)
    monkeypatch.setattr(av, "ESTADO", tmp_path / "estado.json")
    monkeypatch.setattr(av, "LOG", tmp_path / "avisos.log")
    mostrados = []
    falso = lambda xml: mostrados.append(xml) or True                        # noqa: E731
    assert av.uma_rodada(banco=banco, mostrar_aviso=falso) == [] and not mostrados   # 1ª vez: não avisa o passado
    c.execute("INSERT INTO separacao_eventos (numero, etapa, quando, por) VALUES (200, 'inicio', '2026-11-27T09:00', 'x')")
    c.execute("INSERT INTO separacao_eventos (numero, etapa, quando, por) VALUES (200, 'entregue', '2026-11-27T09:10', 'x')")
    c.execute("INSERT INTO separacao_mensagens (numero, envio, separador) VALUES (200, 'NOSSO CARRO', 'Maria Teste')")
    c.execute("INSERT INTO pedidos_pdf (numero, versao, nome_cliente) VALUES (200, 1, 'CLIENTE & FILHOS')")
    c.commit()
    novos = av.uma_rodada(banco=banco, mostrar_aviso=falso)
    assert [n["pedido"] for n in novos] == [200] and len(mostrados) == 1
    assert "Pedido 200 liberado" in mostrados[0] and "CLIENTE &amp; FILHOS" in mostrados[0]      # texto escapado
    assert "Nosso carro" in mostrados[0] and "Faturar?numero=200" in mostrados[0]
    assert av.uma_rodada(banco=banco, mostrar_aviso=falso) == []                          # não repete
    for n in (300, 301):
        c.execute("INSERT INTO separacao_eventos (numero, etapa, quando, por) VALUES (?, 'entregue', 'x', 'x')", (n,))
    c.commit()
    assert av.uma_rodada(banco=banco, mostrar_aviso=lambda xml: False) and av.uma_rodada(     # falhou: tenta de novo
        banco=banco, mostrar_aviso=falso)
    assert "2 pedidos liberados" in mostrados[-1]
