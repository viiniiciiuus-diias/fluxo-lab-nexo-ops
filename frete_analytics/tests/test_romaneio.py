"""Romaneio de entrega das transportadoras (Fase 1, 12/11): só dados inventados."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cotacao import registro, romaneio  # noqa: E402
from test_atualizador import _banco_faturamento  # noqa: E402


def _modelo(caminho):
    """Modelo parecido com o Word real: endereço, volumes, destinatário, rodapé."""
    d = Document()
    for t in ["Rua Exemplo, 1", "Tel.: 0000-0000", "", "9 VOLUMES", "",
              "DESTINATÁRIO: FULANO (9 CXS) PEDIDO: 1 NF: 000000001",
              "DESTINATÁRIO: BELTRANO (1 CXS) PEDIDO: 2 NF: 000000002",
              "", "", "", "", "Mairiporã, ___ de março de 2020 - HORARIO: ___:___",
              "TRANSPORTADORA: \xa0XPTO - 123", "Placa do carro: AAA0A00 ", "Motorista: ALGUEM",
              "CPF: 000.000.000-00", "Separador: ______"]:
        d.add_paragraph(t)
    d.save(caminho)
    return caminho


def _notas(*linhas):
    return pd.DataFrame(linhas, columns=["NF", "DESTINATARIO", "VOLUMES", "PEDIDO"]).astype(
        {"VOLUMES": "Int64", "PEDIDO": "Int64"})


def _textos(caminho):
    return [p.text for p in Document(caminho).paragraphs]


def test_preparar_modelo_tira_os_dados_do_original(tmp_path):
    origem = _modelo(tmp_path / "real.docx")
    antes = Path(origem).read_bytes()
    modelo = romaneio.preparar_modelo(origem, tmp_path / "modelo.docx")
    textos = " | ".join(_textos(modelo))
    assert "FULANO" not in textos and "BELTRANO" not in textos and "ALGUEM" not in textos
    assert "000.000.000-00" not in textos and "AAA0A00" not in textos
    assert Path(origem).read_bytes() == antes                       # original intacto


def test_gerar_docx(tmp_path):
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    notas = _notas((281323, "CLIENTE UM LTDA", 10, 375269), (281324, "CLIENTE DOIS", 7, None),
                   (281325, "CLIENTE TRES", 79, 361121))
    saida = romaneio.gerar_docx(modelo, tmp_path / "r.docx", "TEX", "ARU 1", date(2026, 11, 12), notas)
    t = _textos(saida)
    assert "96 VOLUMES" in t
    assert "DESTINATÁRIO: CLIENTE UM LTDA (10 CXS) PEDIDO: 375269 NF: 000281323" in t
    assert "DESTINATÁRIO: CLIENTE DOIS (7 CXS) PEDIDO:  NF: 000281324" in t
    assert [x for x in t if x.startswith("DESTINAT")][2].endswith("NF: 000281325")
    assert "Mairiporã, ___ de novembro de 2026 - HORARIO: ___:___" in t
    assert "TRANSPORTADORA: \xa0TEX - ARU 1" in t
    assert any(x.startswith("Motorista:") for x in t)
    assert len(t) == len(_textos(modelo)) + 2 - 2                   # +2 notas, -2 linhas em branco
    with pytest.raises(FileExistsError):                            # nunca sobrescreve
        romaneio.gerar_docx(modelo, saida, "TEX", "", date(2026, 11, 12), notas)


def test_gaivota_tem_responsavel_pela_coleta(tmp_path):
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    saida = romaneio.gerar_docx(modelo, tmp_path / "g.docx", "GAIVOTA", "", date(2026, 11, 9),
                                _notas((1, "A", 1, 1)))
    t = _textos(saida)
    assert "Responsável pela coleta:" in [x.strip() for x in t] and not any(x.startswith("Motorista") for x in t)
    assert "TRANSPORTADORA: \xa0GAIVOTA" in t


def test_nome_arquivo_nunca_repete(tmp_path):
    primeiro = romaneio.nome_arquivo(tmp_path, "KRONOS", date(2026, 11, 12))
    assert primeiro.name == "ROMANEIO DE ENTREGA KRONOS 12-11-2026.docx"
    primeiro.write_text("x")
    assert romaneio.nome_arquivo(tmp_path, "KRONOS", date(2026, 11, 12)).name.endswith("12-11-2026_v2.docx")


def test_ordem_de_coleta(tmp_path):
    """Código depois do nome = nº da ordem de coleta (muda a cada coleta; digitado na hora)."""
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    com = _textos(romaneio.gerar_docx(modelo, tmp_path / "a.docx", "KRONOS", "2020", date(2026, 11, 12),
                                     _notas((1, "A", 1, 1))))
    sem = _textos(romaneio.gerar_docx(modelo, tmp_path / "b.docx", "TEX", "", date(2026, 11, 12),
                                     _notas((1, "A", 1, 1))))
    assert "TRANSPORTADORA:  KRONOS - 2020" in com
    assert "TRANSPORTADORA:  TEX - ____________" in sem
    nosso = _textos(romaneio.gerar_docx(modelo, tmp_path / "c.docx", "NOSSO CARRO", "", date(2026, 11, 12),
                                       _notas((1, "A", 1, 1))))
    assert "TRANSPORTADORA:  NOSSO CARRO" in nosso and any(x.startswith("Motorista:") for x in nosso)         # em branco: escreve à mão


def test_registrar_cancelar_e_notas_disponiveis(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    livres = romaneio.notas_disponiveis(fat, cot, *periodo)
    assert set(livres["NF"]) == {1000, 1001, 1002, 1003, 1005}      # cancelada fora
    por_nf = livres.set_index("NF")["TRANSPORTADORA"]
    assert (por_nf[1002], por_nf[1003]) == ("NOSSO CARRO", "NOSSO CARRO")   # carro próprio / sem transportadora
    assert livres.set_index("NF").loc[1001, "PEDIDO"] == 5001       # vínculo automático
    registro.vincular_pedido(cot, 1005, 7007)
    livres = romaneio.notas_disponiveis(fat, cot, *periodo)
    assert livres.set_index("NF").loc[1005, "PEDIDO"] == 7007       # digitado à mão
    escolha = livres[livres["NF"] == 1001]
    rid = romaneio.registrar(cot, "TEX", "", date(2026, 11, 6), "x.docx", "teste", escolha)
    assert 1001 not in set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])
    with pytest.raises(ValueError):                                 # mesma NF em dois romaneios
        romaneio.registrar(cot, "TEX", "", date(2026, 11, 6), "y.docx", "teste", escolha)
    with pytest.raises(ValueError):
        romaneio.cancelar(cot, rid, " ")                            # motivo obrigatório
    romaneio.cancelar(cot, rid, "nota errada")
    assert 1001 in set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])
    lista = romaneio.listar(cot)
    assert lista.loc[0, "motivo_cancelamento"] == "nota errada"     # nada apagado


def test_nome_cabe_em_uma_linha():
    n = {"NF": 281318, "VOLUMES": 33, "PEDIDO": 362312}
    assert romaneio.limpar_nome("63.506.771 ABEL VALETIM ALVES") == "ABEL VALETIM ALVES"
    assert romaneio.limpar_nome("12345678000199 LOJA X") == "LOJA X"
    assert romaneio.nome_que_cabe({**n, "DESTINATARIO": "63.506.771 ABEL VALETIM ALVES"}) == "ABEL VALETIM ALVES"
    longo = {**n, "DESTINATARIO": "SAUDE TOTAL COMERCIO DE PRODUTOS NATURAIS LTDA"}
    curto = romaneio.nome_que_cabe(longo)
    assert longo["DESTINATARIO"].startswith(curto) and curto.split()[-1] not in {"DE", "E"}
    assert romaneio._largura(romaneio.linha_destinatario(longo, curto)) <= romaneio.LARGURA_PT
    assert romaneio._largura(romaneio.linha_destinatario(longo)) > romaneio.LARGURA_PT


def test_nao_entregue_volta_para_o_proximo_romaneio(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    livres = romaneio.notas_disponiveis(fat, cot, *periodo)
    rid = romaneio.registrar(cot, "TEX", "", date(2026, 11, 6), "x.docx", "teste",
                             livres[livres["NF"].isin([1000, 1001])])
    assert not {1000, 1001} & set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])
    romaneio.marcar_nao_entregue(cot, rid, [1001], "cliente fechado")
    livres = romaneio.notas_disponiveis(fat, cot, *periodo)
    assert 1001 in set(livres["NF"]) and 1000 not in set(livres["NF"])     # romaneio continua ativo
    rid2 = romaneio.registrar(cot, "TEX", "", date(2026, 11, 7), "y.docx", "teste", livres[livres["NF"] == 1001])
    with pytest.raises(ValueError):                                       # já foi no romaneio seguinte
        romaneio.desfazer_nao_entregue(cot, rid, 1001)
    lista = romaneio.listar(cot).set_index("id")
    assert lista.loc[rid, "nao_entregues"] == "1001" and pd.isna(lista.loc[rid, "cancelado_em"])
    assert lista.loc[rid2, "nfs"] == "1001"


def test_baixa_de_saida(tmp_path):
    from datetime import datetime
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    rid = romaneio.registrar(cot, "TEX", "", date(2026, 11, 6), "x.docx", "teste", livres[livres["NF"] == 1001])
    lista = romaneio.romaneios_para_saida(cot, date(2026, 11, 1))
    assert lista.loc[0, "id"] == rid and pd.isna(lista.loc[0, "saiu_em"])
    with pytest.raises(ValueError):
        romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 15, 30), "")      # sem usuário
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 15, 30), "joao.logistica", "10.0.1.9")
    assert romaneio.saida_atual(cot, rid)["registrado_por"] == "joao.logistica"
    with pytest.raises(ValueError):                                              # duas vezes não
        romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 15, 40), "maria")
    romaneio.desfazer_saida(cot, rid, "maria")
    assert romaneio.saida_atual(cot, rid) is None
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 16, 0), "maria")
    linhas = cot.execute("SELECT saiu_em, registrado_por, desfeita_por FROM romaneio_saidas ORDER BY id").fetchall()
    assert [tuple(x) for x in linhas] == [("2026-11-06T15:30", "joao.logistica", "maria"),
                                          ("2026-11-06T16:00", "maria", None)]   # nada apagado
    romaneio.cancelar(cot, rid, "teste")
    assert romaneio.romaneios_para_saida(cot, date(2026, 11, 1)).empty


def test_cadastro_de_veiculos_e_motoristas(tmp_path):
    cot = romaneio.conectar(tmp_path / "cot.db")
    v = romaneio.listar_cadastro(cot, "veiculos")
    assert set(v["nome"]) == {"DOBLO", "CAMINHÃO MENOR", "CAMINHÃO MAIOR", "VAN", "AGREGADO"}
    assert set(romaneio.listar_cadastro(cot, "motoristas")["nome"]) == {"ANDRE", "DIEGO", "FABIO"}
    linhas = v.to_dict("records")
    doblo = next(x for x in linhas if x["nome"] == "DOBLO")
    doblo["placa"] = "abc1d23"
    van = next(x for x in linhas if x["nome"] == "VAN")
    van["ativo"] = False
    linhas.append({"id": None, "nome": "  fiorino ", "placa": "", "modelo": "", "ativo": True})
    linhas.append({"id": None, "nome": "", "placa": "", "modelo": "", "ativo": True})       # linha vazia: ignora
    assert romaneio.salvar_cadastro(cot, "veiculos", linhas) == (1, 2)
    ativos = romaneio.listar_cadastro(cot, "veiculos", so_ativos=True).set_index("nome")
    assert ativos.loc["DOBLO", "placa"] == "ABC1D23" and "FIORINO" in ativos.index and "VAN" not in ativos.index
    assert len(romaneio.listar_cadastro(cot, "veiculos")) == 6                             # nada apagado
    conectado_de_novo = romaneio.conectar(tmp_path / "cot.db")                              # não semeia de novo
    assert len(romaneio.listar_cadastro(conectado_de_novo, "motoristas")) == 3


def test_retirada_sai_da_lista_do_nosso_carro(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    livres = romaneio.notas_disponiveis(fat, cot, *periodo)
    assert livres.set_index("NF").loc[1003, "FRETE"] == "sem frete"
    romaneio.marcar_retirada(cot, [1003])
    assert 1003 not in set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])
    romaneio.desfazer_retirada(cot, 1003)
    assert 1003 in set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])
    rid = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 6), "x.docx", "teste",
                             livres[livres["NF"] == 1002], veiculo_id=1, motorista_id=2)
    r = cot.execute("SELECT veiculo_id, motorista_id FROM romaneios WHERE id = ?", (rid,)).fetchone()
    assert tuple(r) == (1, 2)


def test_correios_com_rastreio(tmp_path):
    cot = romaneio.conectar(tmp_path / "cot.db")
    assert romaneio._transportadora("EMPRESA BRASILEIRA DE CORREIOS E TELEGRA", {}) == "CORREIOS"
    assert romaneio.rastreio_valido("aa 123456789 br") and not romaneio.rastreio_valido("123")
    assert romaneio.registrar_rastreio(cot, 281400, "aa123456789br", "maria")
    assert not romaneio.registrar_rastreio(cot, 281400, "AA123456789BR")         # igual: não repete
    romaneio.registrar_rastreio(cot, 281400, "AB987654321BR", "maria")           # corrigiu: vale o último
    assert romaneio.rastreios(cot) == {281400: "AB987654321BR"}
    assert cot.execute("SELECT COUNT(*) FROM rastreios").fetchone()[0] == 2      # nada apagado
    linha = romaneio.linha_destinatario({"NF": 281400, "DESTINATARIO": "X", "VOLUMES": 1, "PEDIDO": 1,
                                         "RASTREIO": "AB987654321BR"})
    assert linha.endswith("NF: 000281400 RASTREIO: AB987654321BR")
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    t = _textos(romaneio.gerar_docx(modelo, tmp_path / "c.docx", "CORREIOS", "", date(2026, 11, 12),
                                   _notas((281400, "CLIENTE", 1, 1))))
    assert "TRANSPORTADORA: \xa0CORREIOS" in t                                  # sem ordem de coleta



def test_canhoto_assinado(tmp_path, monkeypatch):
    cot = romaneio.conectar(tmp_path / "cot.db")
    def _fora():
        raise OSError("banco do faturamento fora do ar")
    monkeypatch.setattr(romaneio.atualizador, "conectar_faturamento", _fora)     # 02/12: sem pedido nem NF -> NOSSO CARRO
    pasta = tmp_path / "CANHOTOS ASSINADOS"
    pasta.mkdir()
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 100
    with pytest.raises(ValueError):
        romaneio.salvar_canhoto(cot, 281400, b"MZ executavel", "maria", pasta=pasta)   # não é imagem
    with pytest.raises(FileNotFoundError):
        romaneio.salvar_canhoto(cot, 281400, jpg, "maria", pasta=tmp_path / "nao_existe")
    a = romaneio.salvar_canhoto(cot, 281400, jpg, "maria", romaneio_id=3, pasta=pasta)
    b = romaneio.salvar_canhoto(cot, 281400, b"%PDF-1.7 x", "maria", pasta=pasta)
    c = romaneio.salvar_canhoto(cot, 281400, jpg, "maria", pasta=pasta)
    assert (a.name, b.name, c.name) == ("NF 281400 - NOSSO CARRO.jpg", "NF 281400 - NOSSO CARRO_v2.pdf",
                                        "NF 281400 - NOSSO CARRO_v3.jpg")     # 02/12: nome novo
    assert a.read_bytes() == jpg                                                     # nada sobrescrito
    assert romaneio.canhotos(cot, pasta) == {281400: str(c)}


def test_saidas_por_periodo_e_situacao(tmp_path):
    from datetime import datetime
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    antigo = romaneio.registrar(cot, "TEX", "", date(2026, 9, 25), "a.docx", "teste", livres[livres["NF"] == 1001])
    novo = romaneio.registrar(cot, "TEX", "", date(2026, 11, 12), "b.docx", "teste", livres[livres["NF"] == 1005])
    romaneio.registrar_saida(cot, novo, datetime(2026, 11, 12, 15, 0), "maria")
    ids = lambda **k: list(romaneio.romaneios_para_saida(cot, **k)["id"])  # noqa: E731
    assert ids(desde=date(2026, 11, 6)) == [novo]                        # 7 dias não acha o de 25/09
    assert set(ids()) == {antigo, novo}                                  # qualquer data
    assert ids(desde=date(2026, 9, 1), ate=date(2026, 9, 30)) == [antigo]
    assert ids(situacao="aguardando") == [antigo] and ids(situacao="saiu") == [novo]


def test_retorno_do_nosso_carro_e_sem_canhoto(tmp_path):
    from datetime import datetime
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    rid = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 6), "a.docx", "teste",
                             livres[livres["NF"].isin([1002, 1003])])
    with pytest.raises(ValueError):                                              # sem saída ainda
        romaneio.registrar_retorno(cot, rid, datetime(2026, 11, 6, 17, 0), "maria")
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 8, 0), "maria")
    with pytest.raises(ValueError):                                              # antes da saída
        romaneio.registrar_retorno(cot, rid, datetime(2026, 11, 6, 7, 0), "maria")
    romaneio.registrar_retorno(cot, rid, datetime(2026, 11, 6, 17, 30), "maria")
    assert romaneio.romaneios_para_saida(cot).loc[0, "retornou_em"] == "2026-11-06T17:30"
    romaneio.desfazer_retorno(cot, rid, "maria")
    assert pd.isna(romaneio.romaneios_para_saida(cot).loc[0, "retornou_em"])
    # sem canhoto: marca, conta e some se a foto chegar
    assert romaneio.marcar_sem_canhoto(cot, [1002], "cliente não assinou", "maria", rid) == 1
    resumo = romaneio.resumo_canhotos(cot).set_index("nf")
    assert (resumo.loc[1002, "situacao"], resumo.loc[1003, "situacao"]) == ("sem canhoto", "aguardando")
    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    romaneio.salvar_canhoto(cot, 1002, b"\xff\xd8\xff\xe0abc", "maria", rid, pasta=pasta)
    assert romaneio.sem_canhoto(cot) == {}
    assert romaneio.resumo_canhotos(cot).set_index("nf").loc[1002, "situacao"] == "com canhoto"
    assert cot.execute("SELECT COUNT(*) FROM canhotos_ausentes").fetchone()[0] == 1   # nada apagado


def test_nf_sem_transportadora_pelos_correios(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1003, "TRANSPORTADORA"] == "NOSSO CARRO"
    assert romaneio.mandar_pelos_correios(cot, [1003], "maria") == 1
    assert romaneio.mandar_pelos_correios(cot, [1003]) == 0
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1003, "TRANSPORTADORA"] == "CORREIOS"
    romaneio.tirar_dos_correios(cot, 1003)
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1003, "TRANSPORTADORA"] == "NOSSO CARRO"
    assert cot.execute("SELECT COUNT(*) FROM nfs_por_correios").fetchone()[0] == 1     # nada apagado


def test_incluir_notas_em_romaneio_ja_gerado(tmp_path):
    """17/11: inclui NF num romaneio gerado (antes da saída): documento novo _v2, o antigo fica."""
    from datetime import datetime
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    pasta = tmp_path / "ROMANEIO"
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30)).set_index("NF")
    primeira = livres.loc[[1001]].reset_index()
    arquivo = romaneio.nome_arquivo(pasta, "TEX", date(2026, 11, 6))
    romaneio.gerar_docx(modelo, arquivo, "TEX", "ARU 9", date(2026, 11, 6), primeira)
    antes = arquivo.read_bytes()
    rid = romaneio.registrar(cot, "TEX", "ARU 9", date(2026, 11, 6), arquivo, "teste", primeira, "gestor")

    nova = livres.loc[[1005]].reset_index()
    novo = romaneio.incluir_notas(cot, fat, rid, nova, "logistica", placa="abc1d23", modelo=modelo)
    assert novo.name == "ROMANEIO DE ENTREGA TEX 06-11-2026_v2.docx"
    assert arquivo.read_bytes() == antes                                   # anterior intacto
    t = _textos(novo)
    linhas = [x for x in t if x.startswith("DESTINAT")]
    assert len(linhas) == 2 and linhas[0].endswith("NF: 000001001") and linhas[1].endswith("NF: 000001005")
    assert "CLIENTE A" in linhas[0]                                        # nome da NF já incluída vem do XML
    assert "17 VOLUMES" in t and "TRANSPORTADORA:  TEX - ARU 9" in t and "Placa do carro: ABC1D23" in t
    r = cot.execute("SELECT arquivo, total_volumes FROM romaneios WHERE id = ?", (rid,)).fetchone()
    assert (Path(r[0]).name, r[1]) == (novo.name, 17)
    v = cot.execute("SELECT arquivo_anterior, nfs_incluidas, criado_por FROM romaneio_versoes").fetchone()
    assert (Path(v[0]).name, v[1], v[2]) == (arquivo.name, "1005", "logistica")
    assert set(romaneio.notas_do_romaneio(cot, rid)["nf"]) == {1001, 1005}

    with pytest.raises(ValueError, match="já em romaneio"):                # NF repetida
        romaneio.incluir_notas(cot, fat, rid, nova, modelo=modelo)
    # 01/12 (usuário): nº da ordem de coleta / cotação também ao incluir (o novo passa a valer)
    v3 = romaneio.incluir_notas(cot, fat, rid, livres.loc[[1000]].reset_index(), "logistica", modelo=modelo,
                                codigo=" ARU 777 ")
    assert "TRANSPORTADORA:  TEX - ARU 777" in _textos(v3)
    assert cot.execute("SELECT codigo FROM romaneios WHERE id = ?", (rid,)).fetchone()[0] == "ARU 777"
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 15, 0), "logistica")
    with pytest.raises(ValueError, match="já saiu"):                       # depois da saída, não
        romaneio.incluir_notas(cot, fat, rid, livres.loc[[1000]].reset_index(), modelo=modelo)

def test_cancelado_com_vazio_do_pandas_3(tmp_path):
    """18/11: com um romaneio cancelado, o pandas 3 lê os outros (NULL) como NaN e eles apareciam
    como cancelados (sumiam o Incluir notas e o Cancelar)."""
    import math

    from cotacao import romaneio as rom
    assert rom.preenchido("2026-11-18T14:02:11") and not rom.preenchido(math.nan)
    assert not rom.preenchido(None) and not rom.preenchido("  ")
    with rom.conectar(tmp_path / "c.db") as c:
        for i in (1, 2):
            c.execute("INSERT INTO romaneios (id, transportadora, codigo, dia, arquivo, destino, total_volumes, "
                      "criado_em, criado_por) VALUES (?, 'GAIVOTA', '', '2026-11-18', 'x.docx', 'rede', 1, "
                      "'2026-11-18T14:00:00', 'teste')", (i,))
        c.execute("UPDATE romaneios SET cancelado_em = '2026-11-18T14:02:11' WHERE id = 1")
        lista = rom.listar(c)
    situacao = dict(zip(lista["id"], lista["cancelado_em"].map(rom.preenchido)))
    assert situacao == {1: True, 2: False}


def test_pdf_do_romaneio_sem_sobrescrever(tmp_path):
    """25/11: PDF ao lado do .docx para baixar e imprimir; existente é reaproveitado, nunca sobrescrito."""
    docx = tmp_path / "ROMANEIO DE ENTREGA NOSSO CARRO 25-11-2026.docx"
    docx.write_bytes(b"docx")
    chamadas = []

    def falso(origem, destino):
        chamadas.append(origem)
        Path(destino).write_bytes(b"%PDF-1.7 teste")

    pdf = romaneio.gerar_pdf(docx, conversor=falso)
    assert pdf == tmp_path / "ROMANEIO DE ENTREGA NOSSO CARRO 25-11-2026.pdf" and pdf.read_bytes().startswith(b"%PDF")
    romaneio.gerar_pdf(docx, conversor=falso)
    assert len(chamadas) == 1                                       # 2ª vez reaproveita
    v2 = tmp_path / "ROMANEIO DE ENTREGA NOSSO CARRO 25-11-2026_v2.docx"   # versão nova = PDF novo, o antigo fica
    v2.write_bytes(b"docx2")
    assert romaneio.gerar_pdf(v2, conversor=falso).name.endswith("_v2.pdf") and pdf.read_bytes() == b"%PDF-1.7 teste"
    with pytest.raises(RuntimeError):                               # conversão que não gera PDF: nada fica no destino
        romaneio.gerar_pdf(tmp_path / "x.docx" if (tmp_path / "x.docx").write_bytes(b"d") else None,
                           conversor=lambda o, d: Path(d).write_bytes(b"lixo"))
    assert not (tmp_path / "x.pdf").exists()
    with pytest.raises(FileNotFoundError):
        romaneio.gerar_pdf(tmp_path / "nao_existe.docx", conversor=falso)


@pytest.mark.skipif(sys.platform != "win32", reason="Word só nesta máquina")
def test_pdf_com_o_word_de_verdade(tmp_path):
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        pytest.skip("sem pywin32")
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    docx = romaneio.gerar_docx(modelo, tmp_path / "r.docx", "NOSSO CARRO", "", date(2026, 11, 25),
                               _notas((1, "CLIENTE FICTICIO", 3, 10)))
    pdf = romaneio.gerar_pdf(docx)
    assert pdf.read_bytes()[:4] == b"%PDF"


def test_exportar_romaneios_para_excel(tmp_path):
    """25/11: Excel com todos os romaneios (inclusive cancelados) e as notas; a logística só os dela."""
    import io

    from openpyxl import load_workbook

    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    romaneio.registrar(cot, "TEX", "ARU 1", date(2026, 11, 6), "C:/x/ROMANEIO TEX.docx", "teste",
                       livres[livres["NF"] == 1001])
    rid = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 6), "C:/x/ROMANEIO NOSSO CARRO.docx", "teste",
                             livres[livres["NF"] == 1002])
    romaneio.marcar_nao_entregue(cot, rid, [1002], "cliente fechado")
    rom, notas = romaneio.tabelas_excel(cot, fat)
    assert list(rom["Transportadora"]) == ["TEX", "NOSSO CARRO"] and rom.loc[0, "Arquivo"] == "ROMANEIO TEX.docx"
    assert notas.set_index("NF").loc[1002, "Motivo (não entregue)"] == "cliente fechado"
    assert "Destinatário" in notas
    rom_l, notas_l = romaneio.tabelas_excel(cot, fat, romaneio.DA_LOGISTICA)
    assert list(rom_l["Transportadora"]) == ["NOSSO CARRO"] and list(notas_l["NF"]) == [1002]
    wb = load_workbook(io.BytesIO(romaneio.planilha_excel(cot, fat)))
    assert wb.sheetnames == ["Romaneios", "Notas dos romaneios"] and wb["Romaneios"]["A1"].value == "Romaneio"


def test_canhoto_atrasado_so_do_nosso_carro(tmp_path):
    """25/11 (item 10): 5 dias úteis desde o retorno (ou a saída); transportadora fica fora."""
    from datetime import datetime
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    antigo = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 6), "a.docx", "teste",
                                livres[livres["NF"] == 1001])                      # antes do controle: fora
    rid = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 24), "b.docx", "teste",
                             livres[livres["NF"].isin([1002, 1003])])
    romaneio.registrar(cot, "TEX", "", date(2026, 11, 24), "c.docx", "teste", livres[livres["NF"] == 1005])
    romaneio.registrar_saida(cot, antigo, datetime(2026, 11, 6, 8, 0), "maria")
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 24, 8, 0), "maria")
    atr = lambda hoje: romaneio.canhotos_atrasados(cot, hoje, pasta=pasta)  # noqa: E731
    assert atr(date(2026, 11, 28)).empty                                  # sexta: 4 dias úteis
    df = atr(date(2026, 12, 1))                                           # terça seguinte: 5
    assert list(df["NF"]) == [1002, 1003] and set(df["Dias"]) == {5} and set(df["Romaneio"]) == {rid}
    romaneio.registrar_retorno(cot, rid, datetime(2026, 11, 25, 18, 0), "maria")   # conta do retorno
    assert atr(date(2026, 12, 1)).empty
    assert list(atr(date(2026, 12, 2))["NF"]) == [1002, 1003]
    romaneio.marcar_sem_canhoto(cot, [1002], "cliente não assinou", "maria", rid)
    romaneio.salvar_canhoto(cot, 1003, b"\xff\xd8\xff\xe0abc", "maria", rid, pasta=pasta)
    assert atr(date(2026, 12, 2)).empty


def test_transferencia_entra_no_nosso_carro(tmp_path):
    """25/11 (usuário): NF de transferência (CFOP 5151, não é venda) aparecia fora do romaneio do nosso carro."""
    from test_atualizador import CH
    fat = _banco_faturamento(tmp_path / "fat.db")
    fat.executescript("""
        CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT);
        CREATE TABLE itens (nota_id INTEGER, tipo_operacao TEXT);
        INSERT INTO notas VALUES (1, '000001050'), (2, '000001051');
        INSERT INTO itens VALUES (1, 'TRANSFERENCIA'), (2, 'BONIFICACAO');
    """)
    fat.executemany("INSERT INTO v_frete_nf VALUES (" + ",".join("?" * 17) + ")", [
        (1050, "2026-11-19", "AUTORIZADA", 0, "NEXO OPS DISTRIBUIDORA LTDA", "11444777000242", "SAO PAULO", "SP",
         "1", 900.0, None, "", "1", None, None, None, CH),
        (1051, "2026-11-19", "AUTORIZADA", 0, "INFLUENCER", "123", "SAO PAULO", "SP", "1", 90.0, None, "", "9", 1, 1,
         None, CH),
    ])
    fat.commit()
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30)).set_index("NF")
    assert livres.loc[1050, "TRANSPORTADORA"] == romaneio.NOSSO_CARRO        # transferência entra
    # 01/12 (usuário: NF 281543): bonificação também entra; sem transportadora no XML, no nosso carro
    assert livres.loc[1051, "TRANSPORTADORA"] == romaneio.NOSSO_CARRO
    assert romaneio.nfs_de_transferencia(fat) == {1050} and romaneio.nfs_de_bonificacao(fat) == {1051}
    fat.executescript("""CREATE TABLE devolucoes_sem_xml (nf_venda INTEGER, desfeita_em TEXT);
                         INSERT INTO devolucoes_sem_xml VALUES (1051, NULL);""")
    assert romaneio.nfs_de_bonificacao(fat) == set()                       # venda devolvida (recusa) fica fora


def test_nosso_carro_sai_veiculo_no_lugar_da_placa(tmp_path):
    """25/11 (usuário): no nosso carro o campo é "Veículo" (o nome do cadastro já traz a placa)."""
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    nc = _textos(romaneio.gerar_docx(modelo, tmp_path / "nc.docx", romaneio.NOSSO_CARRO, "", date(2026, 11, 25),
                                     _notas((281480, "NEXO OPS", 3, None)), "CAMINHÃO MENOR ABC1D23", "ANDRE"))
    assert "Veículo: CAMINHÃO MENOR ABC1D23" in nc and "Placa do carro" not in nc
    tex = _textos(romaneio.gerar_docx(modelo, tmp_path / "t.docx", "TEX", "", date(2026, 11, 25),
                                      _notas((281481, "CLIENTE", 3, 1)), "XYZ9A87"))
    assert "Placa do carro: XYZ9A87" in tex and "Veículo" not in tex      # transportadora continua com a placa
    assert romaneio.texto_veiculo("CAMINHÃO MENOR ABC1D23", "") == "CAMINHÃO MENOR ABC1D23"
    assert romaneio.texto_veiculo("CAMINHÃO MENOR ABC1D23", "abc1d23") == "CAMINHÃO MENOR ABC1D23"   # não repete
    assert romaneio.texto_veiculo("DOBLO", "DEF2G34") == "DOBLO DEF2G34"


def test_buscar_e_ficha_do_romaneio(tmp_path, monkeypatch):
    """26/11 (usuário): achar o romaneio pelo pedido ou pela NF e abrir a ficha (veículo, motorista, notas)."""
    from datetime import datetime
    monkeypatch.setattr(romaneio, "canhotos_na_pasta", lambda pasta=None, segundos=60: {})
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    nota = livres[livres["NF"] == 1001].copy()
    nota["PEDIDO"] = 555111
    vid = int(romaneio.listar_cadastro(cot, "veiculos").iloc[0]["id"])
    mid = int(romaneio.listar_cadastro(cot, "motoristas").iloc[0]["id"])
    rid = romaneio.registrar(cot, romaneio.NOSSO_CARRO, "", date(2026, 11, 6), "x.docx", "teste", nota,
                             por="logistica.demo", veiculo_id=vid, motorista_id=mid)
    assert romaneio.buscar_romaneios(cot, "555111") == [rid]          # pelo pedido
    assert romaneio.buscar_romaneios(cot, " 1001 ") == [rid]          # pela NF
    assert romaneio.buscar_romaneios(cot, "999") == [] and romaneio.buscar_romaneios(cot, "abc") == []
    romaneio.registrar_saida(cot, rid, datetime(2026, 11, 6, 9, 0), "logistica.demo")
    cab, notas = romaneio.ficha(cot, rid, fat)
    assert cab["veiculo"] and cab["motorista"] and cab["saiu_em"] == "2026-11-06T09:00"
    assert notas.loc[0, "pedido"] == 555111 and notas.loc[0, "destinatario"]
    assert notas.loc[0, "entrega"] == "saiu" and notas.loc[0, "canhoto"] == "falta"
    romaneio.cancelar(cot, rid, "teste")
    assert romaneio.buscar_romaneios(cot, "555111") == [rid]          # cancelado também é achado
    assert romaneio.ficha(cot, 999)[0] is None


def test_motorista_lido_do_documento(tmp_path):
    """26/11 (usuário): motorista e placa da transportadora aparecem na ficha, lidos do documento (não ficam no banco)."""
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    notas = _notas((281323, "CLIENTE UM LTDA", 10, 375269))
    com = romaneio.gerar_docx(modelo, tmp_path / "com.docx", "TEX", "ARU 1", date(2026, 11, 12), notas,
                              placa="ABC1D23", motorista="FULANO DE TAL", cpf="000.000.000-00")
    sem = romaneio.gerar_docx(modelo, tmp_path / "sem.docx", "TEX", "ARU 2", date(2026, 11, 12), notas)
    assert romaneio.dados_do_documento(com) == {"placa": "ABC1D23", "motorista": "FULANO DE TAL"}   # CPF não é lido
    assert romaneio.dados_do_documento(sem) == {"placa": "", "motorista": ""}       # linha "____" = vazio
    assert romaneio.dados_do_documento(tmp_path / "nao_existe.docx") == {"placa": "", "motorista": ""}
    cot = romaneio.conectar(tmp_path / "cot.db")
    rid = cot.execute("INSERT INTO romaneios (transportadora, dia, arquivo, destino, total_volumes, criado_em) "
                      "VALUES ('TEX', '2026-11-12', ?, 'teste', 10, 'x')", (str(com),)).lastrowid
    assert romaneio.motorista_e_veiculo(cot, rid) == ("FULANO DE TAL", "ABC1D23")


def test_saidas_lista_e_nfs_sem_romaneio(tmp_path, monkeypatch):
    """27/11 (usuário, item 5): filtro nosso carro x transportadoras, canhotos por romaneio na lista e NFs fora de
    romaneio com a situação do canhoto (retirada também entra)."""
    monkeypatch.setattr(romaneio, "canhotos_na_pasta", lambda pasta=None, segundos=60: {})
    assert romaneio.eh_nosso_carro("nosso carro") and not romaneio.eh_nosso_carro("TEX")
    assert not romaneio.eh_nosso_carro(romaneio.CORREIOS)
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    todas = set(livres["NF"])
    rid = romaneio.registrar(cot, "TEX", "", date(2026, 11, 6), "x.docx", "teste", livres[livres["NF"] == 1001])
    soltas = romaneio.nfs_sem_romaneio(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    assert 1001 not in set(soltas["NF"]) and set(soltas["NF"]) == todas - {1001}
    assert set(soltas["CANHOTO"]) == {"falta"}
    outra = int(soltas["NF"].iloc[0])
    romaneio.marcar_retirada(cot, [outra])                              # retirada continua na lista, como RETIRADA
    soltas = romaneio.nfs_sem_romaneio(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    assert soltas.set_index("NF").loc[outra, "TRANSPORTADORA"] == "RETIRADA"
    romaneio.marcar_sem_canhoto(cot, [outra], "não voltou")
    assert romaneio.nfs_sem_romaneio(fat, cot, date(2026, 11, 1), date(2026, 11, 30)).set_index("NF").loc[outra, "CANHOTO"]         == "sem canhoto"
    assert romaneio.resumo_canhotos_romaneios(cot, [rid]) == {rid: (0, 1)}
    assert romaneio.resumo_canhotos_romaneios(cot, []) == {}


def test_canhoto_colado_na_pasta_com_nome_livre(tmp_path):
    """27/11 (usuário): "CTE- NOSSO CARRO-CLIENTE - NF 281476.pdf" colado direto na pasta vale como canhoto."""
    import os
    import time
    assert romaneio.nf_do_arquivo("CTE- NOSSO CARRO- OUTRO CLIENTE- NF 281455.pdf") == 281455
    assert romaneio.nf_do_arquivo("PEDIDO 402870.pdf") is None and romaneio.nf_do_arquivo("Thumbs.db") is None
    (tmp_path / "CANHOTO 000281476.pdf").write_bytes(b"%PDF antigo")
    novo = tmp_path / "CTE- NOSSO CARRO-CLIENTE EXEMPLO - NF 281476.pdf"
    novo.write_bytes(b"%PDF novo")
    os.utime(novo, (time.time() + 60, time.time() + 60))
    achados = romaneio.canhotos_na_pasta(tmp_path, segundos=0)
    assert set(achados) == {281476} and achados[281476].endswith("NF 281476.pdf")


def test_pendentes_transportadora_sai_na_saida_nosso_carro_no_retorno(tmp_path):
    """30/11 (usuário): na lista ficam só os pendentes."""
    from datetime import datetime
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    livres = romaneio.notas_disponiveis(fat, cot, date(2026, 11, 1), date(2026, 11, 30))
    tex = romaneio.registrar(cot, "TEX", "", date(2026, 11, 12), "a.docx", "teste", livres[livres["NF"] == 1001])
    carro = romaneio.registrar(cot, "NOSSO CARRO", "", date(2026, 11, 12), "b.docx", "teste",
                               livres[livres["NF"] == 1002])
    ids = lambda s: set(romaneio.romaneios_para_saida(cot, situacao=s)["id"])  # noqa: E731
    assert ids("pendentes") == {tex, carro} and ids("concluidos") == set()
    romaneio.registrar_saida(cot, tex, datetime(2026, 11, 12, 15, 0), "maria")
    romaneio.registrar_saida(cot, carro, datetime(2026, 11, 12, 8, 0), "maria")
    assert ids("pendentes") == {carro} and ids("concluidos") == {tex}       # carro na rua continua pendente
    romaneio.registrar_retorno(cot, carro, datetime(2026, 11, 12, 17, 0), "maria")
    assert ids("pendentes") == set() and ids("concluidos") == {tex, carro}
    romaneio.desfazer_retorno(cot, carro, "maria")
    assert ids("pendentes") == {carro}
    assert ids("todos") == {tex, carro}


def test_tirar_nota_do_romaneio_e_trocar_transporte(tmp_path):
    """01/12 (usuário): tirar NF do romaneio sem "não entregue" (fica disponível) e mandar NF da Kronos no nosso carro."""
    from datetime import datetime
    modelo = romaneio.preparar_modelo(_modelo(tmp_path / "real.docx"), tmp_path / "modelo.docx")
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = romaneio.conectar(tmp_path / "cot.db")
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    livres = romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF")
    duas = livres.loc[[1001, 1005]].reset_index()
    arquivo = romaneio.nome_arquivo(tmp_path / "ROMANEIO", "TEX", date(2026, 11, 6))
    romaneio.gerar_docx(modelo, arquivo, "TEX", "ARU 9", date(2026, 11, 6), duas)
    rid = romaneio.registrar(cot, "TEX", "ARU 9", date(2026, 11, 6), arquivo, "teste", duas, "gestor")
    assert not {1001, 1005} & set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])

    novo = romaneio.tirar_do_romaneio(cot, fat, rid, [1005], "logistica", "não coube no caminhão", modelo=modelo)
    assert novo.name.endswith("_v2.docx") and arquivo.exists()            # versão nova, a anterior fica
    t = _textos(novo)
    assert any(x.endswith("NF: 000001001") for x in t) and not any(x.endswith("NF: 000001005") for x in t)
    assert set(romaneio.notas_do_romaneio(cot, rid)["nf"]) == {1001}
    assert 1005 in set(romaneio.notas_disponiveis(fat, cot, *periodo)["NF"])  # disponível de novo
    ret = romaneio.notas_retiradas(cot, rid)
    assert list(ret["nf"]) == [1005] and ret.loc[0, "motivo"] == "não coube no caminhão"
    v = cot.execute("SELECT nfs_incluidas FROM romaneio_versoes WHERE romaneio_id = ?", (rid,)).fetchone()[0]
    assert v == "retiradas: 1005"
    with pytest.raises(ValueError, match="fora do romaneio"):
        romaneio.tirar_do_romaneio(cot, fat, rid, [1005], modelo=modelo)

    # NF marcada "não entregue" por engano também pode sair (deixa de contar como não entregue)
    romaneio.marcar_nao_entregue(cot, rid, [1001], "ia no nosso carro")
    assert romaneio.tirar_do_romaneio(cot, fat, rid, [1001], "logistica", modelo=modelo) is None  # nada sobrou
    assert romaneio.notas_do_romaneio(cot, rid).empty
    assert romaneio.notas_retiradas(cot, rid).iloc[0]["nf"] == 1001

    # trocar o transporte: a NF da TEX passa para o nosso carro e volta
    original = romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1001, "TRANSPORTADORA"]
    romaneio.trocar_transporte(cot, [1001], "nosso carro", "logistica")
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1001, "TRANSPORTADORA"] == "NOSSO CARRO"
    romaneio.trocar_transporte(cot, [1001], "CORREIOS", "logistica")
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1001, "TRANSPORTADORA"] == "CORREIOS"
    romaneio.desfazer_troca_de_transporte(cot, 1001)
    assert romaneio.notas_disponiveis(fat, cot, *periodo).set_index("NF").loc[1001, "TRANSPORTADORA"] == original

    # depois da saída, não tira (para a carga que voltou existe o "não entregue")
    rid2 = romaneio.registrar(cot, "TEX", "", date(2026, 11, 7), arquivo, "teste", livres.loc[[1005]].reset_index())
    romaneio.registrar_saida(cot, rid2, datetime(2026, 11, 7, 9, 0), "logistica")
    with pytest.raises(ValueError, match="já saiu"):
        romaneio.tirar_do_romaneio(cot, fat, rid2, [1005], modelo=modelo)


def test_nome_do_canhoto_pelo_transporte_e_funcionario(tmp_path, monkeypatch):
    """02/12 (usuário): "NF 281455 - NOSSO CARRO", "NF 281455 - FUNCIONARIO" ou o nome do transporte."""
    import sqlite3
    from contextlib import closing
    assert romaneio.nome_canhoto(281455, "nosso carro") == "NF 281455 - NOSSO CARRO"
    assert romaneio.transporte_curto("TTEX TRANSPORTES E LOGISTICA LTDA") == "TEX"
    assert romaneio.transporte_curto("J.C. LIMA & CIA LTDA") == "GAIVOTA"
    assert romaneio.transporte_curto("") == "NOSSO CARRO"
    fat_db = tmp_path / "fat.db"
    f = sqlite3.connect(fat_db)
    f.executescript("""
        CREATE TABLE fila_pedidos (id INTEGER PRIMARY KEY, numero INTEGER, tipo_envio TEXT);
        CREATE TABLE separacao_mensagens (id INTEGER PRIMARY KEY, numero INTEGER, envio TEXT, desfeito_em TEXT);
        CREATE TABLE v_frete_nf (numero INTEGER, transportadora TEXT);
        INSERT INTO fila_pedidos (numero, tipo_envio) VALUES (900, 'FUNCIONARIO'), (902, 'B2B');
        INSERT INTO separacao_mensagens (numero, envio) VALUES (902, 'RETIRADA');
        INSERT INTO v_frete_nf VALUES (281500, NULL), (281501, 'KRONOS TRANSPORTES E LOGISTICA LTDA'), (281502, NULL);
    """)
    f.commit()
    f.close()
    monkeypatch.setattr(romaneio.atualizador, "conectar_faturamento", lambda: closing(sqlite3.connect(fat_db)))
    monkeypatch.setattr(romaneio.atualizador, "pedido_da_nf",
                        lambda cf, cc, nf: ({281500: 900, 281502: 902}.get(int(nf)), "teste"))
    cot = romaneio.conectar(tmp_path / "cot.db")
    assert romaneio.sufixo_canhoto(cot, 281500) == "FUNCIONARIO"
    assert romaneio.sufixo_canhoto(cot, 281501) == "KRONOS"
    assert romaneio.sufixo_canhoto(cot, 281502) == "RETIRADA"
    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    a = romaneio.salvar_canhoto(cot, 281500, b"%PDF x", "maria", pasta=pasta)
    assert a.name == "NF 281500 - FUNCIONARIO.pdf" and romaneio.nf_do_arquivo(a.name) == 281500
