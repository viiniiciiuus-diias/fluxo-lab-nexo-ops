"""Fila de pedidos colados do grupo de expedição."""

from dashboard.utils import fila_pedidos as fila
from dashboard.utils.db import get_connection

MENSAGENS = """[13:55, 04/11/2026] Caio: PEDIDO: 353693 / ORDEM: 004956
NOSSO CARRO
49 CXS - N°03
CAIO AUGUSTO - 13:20 Á 13:55 - 04/11/26
[15:40, 04/11/2026] Juliana: Pedido:342981/Ordem:004933
Transportadora
2 cx n2
6 cx n4r
8 vol.
[15:41, 04/11/2026] Juliana: Pedido 353286/Ordem 004941
Mkt
1 vol
[15:42, 04/11/2026] Juliana: Pedido:342981/Ordem:004933 (repetido)
"""


def test_extrai_varios_pedidos_de_uma_vez():
    achados = fila.extrair_pedidos(MENSAGENS)
    assert [(p["numero"], p["ordem"], p["tipo_envio"]) for p in achados] == [
        (353693, "004956", "NOSSO CARRO"),
        (342981, "004933", "TRANSPORTADORA"),
        (353286, "004941", "MARKETING"),
    ]
    assert fila.extrair_pedidos("bom dia, sem pedido aqui") == []


def test_fila_baixado_pendente_e_ignorado(banco):
    with get_connection(banco) as conn:
        r1 = fila.adicionar(conn, fila.extrair_pedidos(MENSAGENS))
        r2 = fila.adicionar(conn, fila.extrair_pedidos("PEDIDO: 353693\nNOSSO CARRO"))
        # 342981 tem PDF na pasta; 353286 foi registrado pela importação e o PDF está na pasta
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, lido_em) "
                     "VALUES ('pedido_353286.pdf', 1, 1, 353286, 'x')")
        conn.commit()
        df = fila.situacao(conn, ["pedido_342981_v2.pdf", "pedido_353286.pdf", "outro.pdf"])
        pend = fila.pendentes(conn, ["pedido_342981_v2.pdf", "pedido_353286.pdf"])
        fila.ignorar(conn, [353693])
        depois = fila.situacao(conn, [])
        volta = fila.adicionar(conn, [{"numero": 353693}])
        sit_final = fila.situacao(conn, []).set_index("numero")["situacao"].to_dict()
        texto_guardado = conn.execute("SELECT * FROM fila_pedidos").fetchall()
    assert sorted(r1["novos"]) == [342981, 353286, 353693] and r2 == {"novos": [], "ja_na_fila": [353693], "influencer": [], "reabertos": [],
                                                                     "observacoes": []}
    assert df.set_index("numero")["situacao"].to_dict() == {
        353693: "pendente", 342981: "baixado", 353286: "baixado"}
    assert pend == [353693]
    assert depois.set_index("numero").loc[353693, "situacao"] == "ignorado"
    assert volta["novos"] == [353693] and sit_final[353693] == "pendente"
    # privacidade: nenhum nome da mensagem é guardado
    assert "CAIO" not in str(texto_guardado).upper() and "JULIANA" not in str(texto_guardado).upper()


def test_mensagens_de_liberacao():
    """Formatos de 09/11 que antes precisavam ser corrigidos à mão."""
    texto = ("Pedido B2B liberado: 367824\n"
             "Pedido B2B à vista liberado: 342926\n"
             "[10:02, 09/11/2026] Ana: Pedido MKT liberado: 359206\n"
             "Pedido funcionário liberado:  356118\n"
             "PEDIDO: 344956 / ORDEM: 004968\n TRANSPORTADORA\n  02 CXS - N°COQ\nTOTAL DE VOLS:22CXS\n")
    achados = {p["numero"]: (p["ordem"], p["tipo_envio"]) for p in fila.extrair_pedidos(texto)}
    assert achados == {
        367824: (None, "B2B"),
        342926: (None, "B2B À VISTA"),
        359206: (None, "MARKETING"),
        356118: (None, "FUNCIONARIO"),
        344956: ("004968", "TRANSPORTADORA"),
    }


def test_baixado_so_com_pdf_na_pasta_e_baixar_de_novo(banco):
    """11/11: o pedido 361121 estava registrado pela importação mas o PDF saiu da pasta:
    aparecia "baixado" e o robô não baixava. Agora a pasta decide; o registro antigo
    só vale com a pasta fora do ar."""
    with get_connection(banco) as conn:
        fila.adicionar(conn, [{"numero": 361121}, {"numero": 370000}])
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, lido_em) "
                     "VALUES ('pedido_361121.pdf', 1, 1, 361121, 'x')")
        conn.commit()
        sit = lambda nomes: fila.situacao(conn, nomes).set_index("numero")["situacao"].to_dict()
        assert sit(["pedido_370000.pdf"]) == {361121: "pendente", 370000: "baixado"}   # PDF saiu da pasta
        assert sit(None)[361121] == "baixado"                                           # rede fora: vale o registro

        # PDF errado na pasta: "baixar de novo" volta para pendente (e inclui pedido fora da fila)
        assert fila.baixar_de_novo(conn, [370000, 380001]) == 2
        depois = fila.situacao(conn, ["pedido_370000.pdf"]).set_index("numero")
        assert depois.loc[370000, "situacao"] == "pendente" and bool(depois.loc[370000, "de_novo"])
        assert depois.loc[380001, "situacao"] == "pendente"
        assert fila.pendentes(conn, ["pedido_370000.pdf"]) == [361121, 370000, 380001]

        fila.registrar_tentativa(conn, 370000, "Tela inesperada")    # erro: continua marcado
        assert fila.pendentes(conn, ["pedido_370000.pdf"]).count(370000) == 1
        fila.registrar_tentativa(conn, 370000)                       # baixou: marca some
        assert fila.situacao(conn, ["pedido_370000.pdf", "pedido_370000_v2.pdf"]) \
            .set_index("numero").loc[370000, "situacao"] == "baixado"


def test_pedido_de_influencer(banco):
    """17/11: palavra "influencer" na mensagem marca; marcar/desmarcar à mão não apaga."""
    texto = ("Pedido MKT liberado: 359206\nINFLUENCER fulana\n"
             "Pedido B2B liberado: 367824\n")
    achados = {p["numero"]: p["influencer"] for p in fila.extrair_pedidos(texto)}
    assert achados == {359206: True, 367824: False}
    with get_connection(banco) as conn:
        r = fila.adicionar(conn, fila.extrair_pedidos(texto))
        assert r["influencer"] == [359206]
        assert fila.marcar_influencer(conn, [367824], "beltrana", "manual", "gestor") == [367824]
        assert fila.marcar_influencer(conn, [367824]) == []                 # já marcado
        marcados = fila.pedidos_influencer(conn)
        assert set(marcados) == {359206, 367824} and marcados[367824]["influencer"] == "BELTRANA"
        assert marcados[359206]["origem"] == "mensagem do grupo"
        fila.desmarcar_influencer(conn, 359206)
        assert set(fila.pedidos_influencer(conn)) == {367824}
        assert conn.execute("SELECT COUNT(*) FROM pedidos_influencer").fetchone()[0] == 2   # nada apagado
        tabela = fila.influencers_com_nf(conn)
        assert list(tabela["pedido"]) == [367824] and tabela["nf"].isna().all()   # sem PDF/NF ainda


def test_varios_pedidos_numa_mensagem():
    """17/11 (usuário): lista de pedidos depois de "liberado:" (vírgula ou um por linha)."""
    def ler(t):
        return [(p["numero"], p["tipo_envio"], p["influencer"]) for p in fila.extrair_pedidos(t)]
    assert ler("Pedido influencer liberado: 126154, 126164, 127249") == [
        (126154, "INFLUENCER", True), (126164, "INFLUENCER", True), (127249, "INFLUENCER", True)]
    assert [n for n, _, _ in ler("Pedido influencer liberado: \n127249\n127304\n129386\n129426\n129458")] == [
        127249, 127304, 129386, 129426, 129458]
    texto = ("[15:29, 11/11/2026] Renata - A Analise: Pedido BE liberado: 369224\n"
             "[15:30, 11/11/2026] Renata - A Analise: Pedido BE liberado: 369233\n"
             "[15:44, 11/11/2026] Renata - A Analise: Pedido B2B liberado: 375426\n"
             "[14:51, 11/11/2026] Renata - A Analise: Pedido funcionário liberado: 375704")
    assert ler(texto) == [(369224, "BAZAR ESTRELA", False), (369233, "BAZAR ESTRELA", False), (375426, "B2B", False),
                          (375704, "FUNCIONARIO", False)]
    # o formato do grupo de expedição continua igual: ano solto e caixas não viram pedido
    assert ler("PEDIDO: 353693 / ORDEM: 004956\nNOSSO CARRO\n49 CXS\n2026") == [(353693, "NOSSO CARRO", False)]
    assert ler("Pedido B2B liberado: 375426\n2026") == [(375426, "B2B", False)]
    assert ler("Pedido de transferencia liberado: 375426") == [(375426, None, False)]   # "BE" no meio não conta


def test_ligar_robo_sem_janela_e_trava_o_botao(tmp_path):
    from datetime import datetime, timedelta

    pythonw = tmp_path / "venv" / "Scripts" / "pythonw.exe"
    pythonw.parent.mkdir(parents=True)
    pythonw.write_bytes(b"")
    sinal = tmp_path / "robo_ligando.flag"
    chamadas = []
    fila.ligar_robo(tmp_path, sinal, abrir=lambda args, cwd: chamadas.append((args, cwd)))
    args, cwd = chamadas[0]
    assert args[:4] == ["cmd.exe", "/c", "start", ""] and args[4] == str(pythonw)
    assert args[5:] == ["-m", "scripts.robo_pedidos"] and cwd == str(tmp_path)
    assert fila.robo_iniciando(sinal)
    depois = datetime.now() + timedelta(minutes=fila.INICIANDO_MIN + 1)
    assert not fila.robo_iniciando(sinal, agora=depois)
    assert not fila.robo_iniciando(tmp_path / "nao_existe.flag")


def test_ligar_robo_sem_o_python_nao_abre_nada(tmp_path):
    import pytest

    chamadas = []
    with pytest.raises(FileNotFoundError):
        fila.ligar_robo(tmp_path, tmp_path / "s.flag", abrir=lambda a, c: chamadas.append(a))
    assert chamadas == [] and not (tmp_path / "s.flag").exists()


def test_ligar_robo_recusa_na_homologacao(tmp_path, monkeypatch):
    """23/11: na homologação o botão não liga o robô (ele mexeria no Protheus e na pasta PEDIDOS real)."""
    import pytest

    pythonw = tmp_path / "venv" / "Scripts" / "pythonw.exe"
    pythonw.parent.mkdir(parents=True)
    pythonw.write_bytes(b"")
    monkeypatch.setenv("CR_HOMOLOGACAO", "1")
    chamadas = []
    with pytest.raises(PermissionError, match="homologação"):
        fila.ligar_robo(tmp_path, tmp_path / "s.flag", abrir=lambda a, c: chamadas.append(a))
    assert chamadas == [] and not (tmp_path / "s.flag").exists()


def test_desligar_robo_deixa_o_sinal(tmp_path):
    fila.desligar_robo(tmp_path / "robo_parar.flag")
    assert (tmp_path / "robo_parar.flag").exists()


def test_conferir_downloads_aponta_o_que_nao_foi_baixado_ou_lido(banco):
    conn = get_connection(banco)
    agora = "2026-11-17T10:00:00"
    for numero, tent, erro in [(100001, 0, None), (100002, 3, "não apareceu"), (100003, 1, "sem Imprimir PV"),
                               (100004, 1, None), (100005, 1, None), (100006, 1, None), (100007, 1, None)]:
        conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, tentativas, ultimo_erro) VALUES (?, ?, ?, ?)",
                     (numero, agora, tent, erro))
    for arquivo, valor, erro in [("pedido_100004.pdf", 10.0, None), ("pedido_100005.pdf", None, "PDFSyntaxError"),
                                 ("pedido_100006.pdf", None, None), ("pedido_100007.pdf", 5.0, None)]:
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, valor_total, erro, lido_em) "
                     "VALUES (?, 1, 1, ?, ?, ?, ?)", (arquivo, int(arquivo[7:13]), valor, erro, agora))
    conn.commit()
    nomes = ["pedido_100004.pdf", "pedido_100005.pdf", "pedido_100006.pdf", "pedido_100007.pdf",
             "pedido_100007_v2.pdf"]      # a v2 ainda não foi lida pela importação
    r = fila.conferir_downloads(conn, nomes).set_index("numero")
    assert r.loc[100001, "gravidade"] == fila.AGUARDANDO            # ainda sem tentativa
    assert r.loc[100002, "gravidade"] == fila.PROBLEMA and "desistiu" in r.loc[100002, "problema"]
    assert r.loc[100003, "gravidade"] == fila.PROBLEMA and "última tentativa" in r.loc[100003, "problema"]
    assert 100004 not in r.index                                      # baixado, lido, com valor: ok
    assert "não pôde ser lido" in r.loc[100005, "problema"]
    assert "sem o valor total" in r.loc[100006, "problema"]
    assert r.loc[100007, "gravidade"] == fila.AGUARDANDO and r.loc[100007, "arquivo"] == "pedido_100007_v2.pdf"
    assert fila.conferir_downloads(conn, None).empty                  # rede fora: não confere
    fila.baixar_de_novo(conn, [100002])                               # zera as tentativas
    assert conn.execute("SELECT tentativas FROM fila_pedidos WHERE numero = 100002").fetchone()[0] == 0


def test_liberar_de_novo_reabre_pedido_encerrado(banco):
    """26/11 (usuário): 330943 encerrado "aguardando nova liberação"; colar a liberação de novo reabre. Pedido marcado
    como faturado (encerrado com NF) não é reaberto."""
    from dashboard.utils import separacao as sep
    with get_connection(banco) as conn:
        fila.adicionar(conn, [{"numero": 330943}, {"numero": 361933}])
        sep.encerrar(conn, 330943, "Pedido ATIVO, aguardando nova liberação", None, "teste")
        conn.execute("INSERT INTO pedidos_encerrados (numero, motivo, nf, marcado_em, marcado_por) "
                     "VALUES (361933, 'faturado à mão', 281319, '2026-11-23', 'teste')")
        conn.commit()
        r = fila.adicionar(conn, [{"numero": 330943}, {"numero": 361933}])
        assert r["reabertos"] == [330943] and set(r["ja_na_fila"]) == {330943, 361933}
        assert 330943 not in sep.encerrados(conn) and 361933 in sep.encerrados(conn)
        assert fila.adicionar(conn, [{"numero": 330943}])["reabertos"] == []                  # já estava aberto
        assert conn.execute("SELECT COUNT(*) FROM pedidos_encerrados WHERE numero = 330943").fetchone()[0] == 1   # nada apagado


def test_ligar_robo_recusa_na_demonstracao(tmp_path, monkeypatch):
    """Portfólio: sem o ERP da empresa, o robô não liga no modo demonstração."""
    import pytest
    monkeypatch.setenv("CR_DEMO", "1")
    abertos = []
    with pytest.raises(PermissionError, match="demonstração"):
        fila.ligar_robo(tmp_path, tmp_path / "sinal.txt", abrir=lambda *a: abertos.append(a))
    assert abertos == [] and not (tmp_path / "sinal.txt").exists()


def test_observacao_da_mensagem_de_liberacao(tmp_path):
    """02/12 (usuário): o que vem entre parênteses depois do número é observação para o faturamento (não outro pedido)."""
    import sqlite3
    from dashboard.utils import fila_pedidos as f
    a = f.extrair_pedidos("Pedido B2B liberado: 412344 (Obs faturamento: Cliente Suframa)")
    assert [(p["numero"], p["observacao"]) for p in a] == [(412344, "Obs faturamento: Cliente Suframa")]
    b = f.extrair_pedidos("Pedido B2B liberado: 410262 (complemento do pedido 411380, mandar no mesmo frete)")
    assert [(p["numero"], p["observacao"]) for p in b] == [(410262, "complemento do pedido 411380, mandar no mesmo frete")]
    c = f.extrair_pedidos("Pedido B2B liberado: 410032 (@Fulano Faturamento - Faturar somente na segunda, dia 07/12)")
    assert c[0]["observacao"].endswith("Faturar somente na segunda, dia 07/12")
    assert [p["observacao"] for p in f.extrair_pedidos("Pedido influencer liberado: 126154, 126164")] == [None, None]
    assert f.extrair_pedidos("PEDIDO: 353693 / ORDEM: 004956\nNOSSO CARRO")[0]["observacao"] is None
    assert f.extrair_pedidos("Pedido MKT liberado: 400002 (brinde evento)")[0]["tipo_envio"] == "MARKETING"

    db = tmp_path / "fat.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE fila_pedidos (id INTEGER PRIMARY KEY, numero INTEGER, ordem TEXT, tipo_envio TEXT,
                    adicionado_em TEXT, origem TEXT, ignorado INTEGER DEFAULT 0, ignorado_em TEXT, tentativas INTEGER,
                    ultima_tentativa TEXT, ultimo_erro TEXT, rebaixar_em TEXT)""")
    conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em) VALUES (1, 'x')")
    conn.commit()
    r = f.adicionar(conn, a + b)
    assert r["observacoes"] == [412344, 410262] and r["novos"] == [412344, 410262]   # 411380 não entra na fila
    assert (tmp_path / "backups").exists()                                         # backup antes da tabela nova
    assert f.adicionar(conn, a)["observacoes"] == []                               # a mesma observação não duplica
    assert f.observacoes(conn, [412344, 999]) == {412344: ["Obs faturamento: Cliente Suframa"]}
    f.desfazer_observacao(conn, 412344, "Obs faturamento: Cliente Suframa")
    assert f.observacoes(conn, [412344]) == {}
