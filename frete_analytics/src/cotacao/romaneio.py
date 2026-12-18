"""Romaneio de entrega das transportadoras (Fase 1, 12/11/2026).

O usuário escolhe a transportadora e as notas; o sistema monta o .docx no
mesmo formato do Word usado hoje (pasta ROMANEIO DE ENTREGA) e guarda no banco
(data/cotacoes.db) quais NFs foram em cada romaneio.

Regras:
- notas: NF de venda autorizada da matriz com transportadora terceira, vinda
  da view v_frete_nf do analise_faturamento (só leitura), com a CC-e aplicada
  (transportadora e volumes). Pedido pelo mesmo vínculo do atualizador
  (CNPJ + valor + data) ou o digitado à mão (tabela vinculos_manuais);
- uma NF só pode estar em um romaneio ativo. Romaneio gerado não se edita:
  cancela (fica no histórico) e gera outro;
- o arquivo nunca é sobrescrito: nome já usado vira _v2, _v3...;
- placa, motorista e CPF do motorista da transportadora são dados pessoais:
  vão só no documento (se digitados) e NÃO são guardados no banco;
- Gaivota: o nosso carro leva a carga até ela, então o rodapé tem
  "Responsável pela coleta" (a nossa equipe assina) no lugar de "Motorista";
- cada nota cabe em UMA linha (pedido do usuário, 12/11): número no começo do
  nome sai ("63.506.771 ABEL ..." -> "ABEL ...") e nome comprido fica só com as
  primeiras palavras. A largura é medida com a fonte do modelo (Arial 11);
- NF não entregue (a carga voltou) é marcada no romaneio sem cancelá-lo e fica
  livre para o próximo romaneio; o registro de que ela foi e voltou fica.
"""
import copy
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd

from cotacao import atualizador, config, registro
from cotacao.rede_cache import em_segundo_plano

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[3] / "demo_dados" / "rede")

MODELO_PASTA_REDE = REDE_DEMO + "/{ano}/FATURAMENTO/ROMANEIO DE ENTREGA"
MODELO = config.PROJECT_ROOT / "data" / "modelos" / "romaneio_modelo.docx"
# Foto do canhoto assinado (12/11): pasta da rede, um arquivo por NF, nunca sobrescreve
MODELO_PASTA_CANHOTOS = REDE_DEMO + "/{ano}/FATURAMENTO/CANHOTOS ASSINADOS"
TIPOS_CANHOTO = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"%PDF": ".pdf"}
CANHOTO_MAX_MB = 15
PASTA_TESTE = config.PROJECT_ROOT / "data" / "teste_romaneio"
NOSSO_CARRO_ATE_A_TRANSPORTADORA = {"GAIVOTA"}
NOSSO_CARRO = "NOSSO CARRO"     # entrega com o nosso carro: mesmo modelo (usuário, 12/11), sem ordem de coleta
CORREIOS = "CORREIOS"           # 12/11: notas dos Correios, com código de rastreio por NF
SEM_ORDEM_DE_COLETA = NOSSO_CARRO_ATE_A_TRANSPORTADORA | {NOSSO_CARRO, CORREIOS}
# romaneios que a logística pode fazer de qualquer PC (permissão de portal "romaneio_nosso_carro")
DA_LOGISTICA = {NOSSO_CARRO, CORREIOS}
RE_RASTREIO = re.compile(r"^[A-Z]{2}\d{9}[A-Z]{2}$")       # padrão dos Correios: AA123456789BR
LINHA = "_" * 26          # em branco: para preencher à mão na coleta
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS romaneios (
    id INTEGER PRIMARY KEY,
    transportadora TEXT NOT NULL,
    codigo TEXT NOT NULL DEFAULT '',
    dia TEXT NOT NULL,
    arquivo TEXT NOT NULL,
    destino TEXT NOT NULL,
    total_volumes INTEGER NOT NULL,
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL DEFAULT '',
    cancelado_em TEXT,
    motivo_cancelamento TEXT
);
CREATE TABLE IF NOT EXISTS romaneio_notas (
    romaneio_id INTEGER NOT NULL REFERENCES romaneios(id),
    nf INTEGER NOT NULL,
    pedido INTEGER,
    volumes INTEGER,
    nao_entregue_em TEXT,
    motivo_nao_entregue TEXT,
    PRIMARY KEY (romaneio_id, nf)
);
"""
# Baixa de saída (Fase 1b, 12/11): a logística confirma quando a carga saiu.
# Desfazer não apaga: marca desfeita_em/desfeita_por; vale a última não desfeita.
ESQUEMA_SAIDAS = """
CREATE TABLE romaneio_saidas (
    id INTEGER PRIMARY KEY,
    romaneio_id INTEGER NOT NULL REFERENCES romaneios(id),
    saiu_em TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    desfeita_em TEXT,
    desfeita_por TEXT
);
"""

# Cadastro do nosso carro (12/11): veículos e motoristas. Nada é apagado: "ativo" = 0
# tira das listas. Retirada: NF sem transportadora que o cliente busca aqui
# (não vai em romaneio; marcar e desfazer, sem apagar).
ESQUEMA_CADASTRO = """
CREATE TABLE IF NOT EXISTS veiculos (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    placa TEXT NOT NULL DEFAULT '',
    modelo TEXT NOT NULL DEFAULT '',
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    alterado_em TEXT
);
CREATE TABLE IF NOT EXISTS motoristas (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    alterado_em TEXT
);
CREATE TABLE IF NOT EXISTS rastreios (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    codigo TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS nfs_retiradas (
    nf INTEGER PRIMARY KEY,
    marcada_em TEXT NOT NULL,
    desfeita_em TEXT
);
"""
VEICULOS_INICIAIS = ["DOBLO", "CAMINHÃO MENOR", "CAMINHÃO MAIOR", "VAN", "AGREGADO"]   # usuário, 12/11
MOTORISTAS_INICIAIS = ["ANDRE", "DIEGO", "FABIO"]
COLUNAS_ROMANEIOS = {"veiculo_id": "INTEGER", "motorista_id": "INTEGER"}

# 13/11 (usuário): hora do RETORNO do nosso carro e NF "sem canhoto" (o canhoto não
# voltou), para analisar quantas ficam assim. Desfazer só marca; nada é apagado.
ESQUEMA_RETORNO = """
CREATE TABLE IF NOT EXISTS romaneio_retornos (
    id INTEGER PRIMARY KEY,
    romaneio_id INTEGER NOT NULL REFERENCES romaneios(id),
    retornou_em TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    desfeita_em TEXT,
    desfeita_por TEXT
);
CREATE TABLE IF NOT EXISTS canhotos_ausentes (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    romaneio_id INTEGER,
    motivo TEXT NOT NULL DEFAULT '',
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
);
"""

# 01/12 (usuário): NF tirada de um romaneio antes da saída (a linha vem inteira de romaneio_notas) e NF que vai por
# outro transporte no romaneio (ex.: Kronos no XML, vai no nosso carro). A NF e a planilha de fretes não mudam.
ESQUEMA_TIRAR_TROCAR = """
CREATE TABLE IF NOT EXISTS romaneio_notas_retiradas (
    id INTEGER PRIMARY KEY,
    romaneio_id INTEGER NOT NULL,
    nf INTEGER NOT NULL,
    pedido INTEGER,
    volumes INTEGER,
    nao_entregue_em TEXT,
    motivo_nao_entregue TEXT,
    motivo TEXT,
    retirada_em TEXT NOT NULL,
    retirada_por TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS nfs_transporte_trocado (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    transportadora TEXT NOT NULL,
    marcada_em TEXT NOT NULL,
    marcada_por TEXT NOT NULL DEFAULT '',
    desfeita_em TEXT
);
"""

# acrescentadas depois (só ADD COLUMN, com backup do banco antes)
COLUNAS_NOTAS = {"nao_entregue_em": "TEXT", "motivo_nao_entregue": "TEXT"}


def pasta_rede(ano=None):
    # FRETE_PASTA_ROMANEIO: a homologação (23/11) aponta para uma pasta local de teste
    if os.environ.get("FRETE_PASTA_ROMANEIO"):
        return Path(os.environ["FRETE_PASTA_ROMANEIO"])
    return Path(MODELO_PASTA_REDE.format(ano=ano or datetime.now().year))


def conectar(db_path=None):
    conn = registro.conectar(db_path)
    conn.executescript(ESQUEMA)
    existentes = {r[1] for r in conn.execute("PRAGMA table_info(romaneio_notas)")}
    faltando = [c for c in COLUNAS_NOTAS if c not in existentes]
    if faltando:
        _backup(conn, "cotacoes_antes_romaneio_nao_entregue")
        for coluna in faltando:
            conn.execute(f"ALTER TABLE romaneio_notas ADD COLUMN {coluna} {COLUNAS_NOTAS[coluna]}")
        conn.commit()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'canhotos'").fetchone():
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'romaneios'").fetchone() and \
                conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_canhotos")
        conn.execute("""CREATE TABLE canhotos (id INTEGER PRIMARY KEY, nf INTEGER NOT NULL, romaneio_id INTEGER,
                        arquivo TEXT NOT NULL, enviado_em TEXT NOT NULL, enviado_por TEXT NOT NULL DEFAULT '')""")
        conn.commit()
    faltam = [n for n in ("romaneio_retornos", "canhotos_ausentes")
              if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (n,)).fetchone()]
    if faltam:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'romaneios'").fetchone() and \
                conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_retorno_sem_canhoto")
        conn.executescript(ESQUEMA_RETORNO)
    # 13/11: NF sem transportadora no XML que vai pelos Correios (escolha do usuário)
    conn.execute("""CREATE TABLE IF NOT EXISTS nfs_por_correios (id INTEGER PRIMARY KEY, nf INTEGER NOT NULL,
                    marcada_em TEXT NOT NULL, marcada_por TEXT NOT NULL DEFAULT '', desfeita_em TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS rastreios (id INTEGER PRIMARY KEY, nf INTEGER NOT NULL,
                    codigo TEXT NOT NULL, registrado_em TEXT NOT NULL, registrado_por TEXT NOT NULL DEFAULT '')""")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'veiculos'").fetchone():
        conn.executescript(ESQUEMA_CADASTRO)
        conn.executemany("INSERT INTO veiculos (nome, criado_em) VALUES (?, ?)",
                         [(v, registro.agora()) for v in VEICULOS_INICIAIS])
        conn.executemany("INSERT INTO motoristas (nome, criado_em) VALUES (?, ?)",
                         [(m, registro.agora()) for m in MOTORISTAS_INICIAIS])
        conn.commit()
    existentes = {r[1] for r in conn.execute("PRAGMA table_info(romaneios)")}
    faltando = [c for c in COLUNAS_ROMANEIOS if c not in existentes]
    if faltando:
        if conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_romaneio_veiculos")
        for coluna in faltando:
            conn.execute(f"ALTER TABLE romaneios ADD COLUMN {coluna} {COLUNAS_ROMANEIOS[coluna]}")
        conn.commit()
    # 17/11: incluir notas num romaneio já gerado: o documento sai de novo (_v2) e o
    # anterior fica registrado aqui (o arquivo antigo não é apagado nem sobrescrito)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'romaneio_versoes'").fetchone():
        if conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_romaneio_versoes")
        conn.execute("""CREATE TABLE romaneio_versoes (id INTEGER PRIMARY KEY, romaneio_id INTEGER NOT NULL,
                        arquivo_anterior TEXT NOT NULL, arquivo_novo TEXT NOT NULL, nfs_incluidas TEXT NOT NULL,
                        criado_em TEXT NOT NULL, criado_por TEXT NOT NULL DEFAULT '')""")
        conn.commit()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'romaneio_saidas'").fetchone():
        if conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_romaneio_saidas")
        conn.executescript(ESQUEMA_SAIDAS)
    # 01/12 (usuário): tirar NF do romaneio (antes da saída) e trocar o transporte da NF para o romaneio
    faltam = [n for n in ("romaneio_notas_retiradas", "nfs_transporte_trocado")
              if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (n,)).fetchone()]
    if faltam:
        if conn.execute("SELECT COUNT(*) FROM romaneios").fetchone()[0]:
            _backup(conn, "cotacoes_antes_tirar_e_trocar_transporte")
        conn.executescript(ESQUEMA_TIRAR_TROCAR)
    return conn


def _backup(conn, nome):
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if not caminho:
        return
    destino = config.PASTA_BACKUPS / f"{nome}_{datetime.now():%Y%m%d_%H%M%S}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    import sqlite3
    copia = sqlite3.connect(destino)
    conn.backup(copia)
    copia.close()


def nfs_em_romaneio_ativo(conn):
    return {int(r[0]): int(r[1]) for r in conn.execute(
        """SELECT n.nf, r.id FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
           WHERE r.cancelado_em IS NULL AND n.nao_entregue_em IS NULL""")}


def nfs_com_operacao(conn_fat, operacao):
    """Números das NFs da matriz com itens de `operacao` (TRANSFERENCIA, BONIFICACAO...; banco do faturamento, só
    leitura)."""
    try:
        return {int(r[0]) for r in conn_fat.execute(
            """SELECT DISTINCT CAST(n.numero AS INTEGER) FROM notas n JOIN itens i ON i.nota_id = n.id
               WHERE i.tipo_operacao = ?""", (operacao,))}
    except Exception:          # banco de teste sem as tabelas notas/itens
        return set()


def nfs_de_transferencia(conn_fat):
    return nfs_com_operacao(conn_fat, "TRANSFERENCIA")


def nfs_de_bonificacao(conn_fat):
    """NFs com itens de BONIFICACAO, menos as vendas devolvidas sem XML (recusa: a nota inteira saiu, 09/11). Uma venda
    com bonificação dentro já entra como venda."""
    nfs = nfs_com_operacao(conn_fat, "BONIFICACAO")
    try:
        devolvidas = {int(r[0]) for r in conn_fat.execute(
            "SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL")}
    except Exception:          # banco de teste sem a tabela
        devolvidas = set()
    return nfs - devolvidas


def notas_disponiveis(conn_fat, conn_cot, desde, ate, mapa=None):
    """NFs de venda, transferência e bonificação no período que ainda não estão em romaneio ativo.

    Transportadora terceira: pelo nome curto (KRONOS, TEX...). Sem transportadora
    no XML ou carro próprio: "NOSSO CARRO" (12/11; pode ser também retirada ou
    cotação pendente, por isso a tela deixa desmarcar)."""
    colunas = ["NF", "DATA", "TRANSPORTADORA", "DESTINATARIO", "VOLUMES", "PEDIDO", "FRETE", "CCE", "CONFERIR_PEDIDO"]
    frete = atualizador.ler_frete_nf(conn_fat)
    # 25/11 (usuário: "notas de transferência não aparecem no romaneio do nosso carro"): além das vendas, entram as
    # transferências (itens TRANSFERENCIA, ex. CFOP 5151 para a NEXO OPS). Sem transportadora no XML, vão para o
    # NOSSO CARRO como as vendas.
    # 01/12 (usuário: NF 281543, bonificação com a Kronos no XML, não aparecia no romaneio da Kronos): entram também as
    # bonificações, TODAS (decisão do usuário: com transportadora no romaneio dela; sem, no NOSSO CARRO). Nota de venda
    # devolvida (recusa) continua fora.
    extras = nfs_de_transferencia(conn_fat) | nfs_de_bonificacao(conn_fat)
    nfs = frete[(frete["status"] == "AUTORIZADA")
                & ((frete["venda"] == 1) | frete["numero"].astype(int).isin(extras))
                & frete["data"].str.slice(0, 10).between(desde.isoformat(), ate.isoformat())]
    nfs = nfs[~nfs["numero"].astype(int).isin(nfs_em_romaneio_ativo(conn_cot))]
    nfs = nfs[~nfs["numero"].astype(int).isin(nfs_retiradas(conn_cot))]
    # 04/12: nota de devolução/troca sem nova saída de mercadoria (só faturamento) não entra em romaneio
    nfs = nfs[~nfs["numero"].astype(int).isin(atualizador.nfs_troca_sem_saida(conn_fat))]
    if nfs.empty:
        return pd.DataFrame(columns=colunas)
    vinculo = atualizador.vincular_pedidos(conn_fat, nfs)
    # 13/11: valor diferente -> pedido provável pelos itens (marcado para conferir)
    provaveis = atualizador.vincular_pedidos_provaveis(conn_fat, nfs, vinculo)
    vinculo.update({nf: p for nf, (p, _) in provaveis.items()})
    manuais = registro.vinculos_manuais(conn_cot)
    vinculo.update(manuais)
    por_correios = nfs_por_correios(conn_cot)
    trocado = transporte_trocado(conn_cot)          # 01/12: NF que vai por outro transporte (escolha do usuário)
    saida = pd.DataFrame({
        "NF": nfs["numero"].astype(int),
        "DATA": pd.to_datetime(nfs["data"].str.slice(0, 10)),
        "TRANSPORTADORA": [CORREIOS if int(n) in por_correios else trocado.get(int(n)) or _transportadora(t, mapa)
                           for n, t in zip(nfs["numero"], nfs["transportadora"])],
        "DESTINATARIO": nfs["destinatario"].fillna("").str.upper(),
        "VOLUMES": pd.to_numeric(nfs["volumes"], errors="coerce").astype("Int64"),
        "PEDIDO": pd.array([vinculo.get(int(n)) for n in nfs["numero"]], dtype="Int64"),
        "FRETE": nfs["mod_frete"].map(MODALIDADE).fillna("?"),
        "CCE": nfs["cce_sequencia"].notna(),
        "CONFERIR_PEDIDO": [int(n) in provaveis and int(n) not in manuais for n in nfs["numero"]],
    })
    return saida.sort_values(["TRANSPORTADORA", "NF"]).reset_index(drop=True)[colunas]


MODALIDADE = {"0": "CIF", "1": "FOB", "2": "terceiros", "3": "próprio (remetente)",
              "4": "próprio (destinatário)", "9": "sem frete"}


def nfs_retiradas(conn):
    return {int(r[0]) for r in conn.execute("SELECT nf FROM nfs_retiradas WHERE desfeita_em IS NULL")}


def nfs_por_correios(conn):
    return {int(r[0]) for r in conn.execute("SELECT nf FROM nfs_por_correios WHERE desfeita_em IS NULL")}


def mandar_pelos_correios(conn, nfs, por=""):
    """NF sem transportadora no XML que vai pelos Correios: passa da lista NOSSO CARRO para CORREIOS."""
    ja = nfs_por_correios(conn)
    novas = [int(n) for n in nfs if int(n) not in ja]
    conn.executemany("INSERT INTO nfs_por_correios (nf, marcada_em, marcada_por) VALUES (?,?,?)",
                     [(n, registro.agora(), por or "") for n in novas])
    conn.commit()
    return len(novas)


def transporte_trocado(conn):
    """{nf: transportadora} das NFs que vão por outro transporte no romaneio (01/12)."""
    return {int(r[0]): r[1] for r in conn.execute(
        "SELECT nf, transportadora FROM nfs_transporte_trocado WHERE desfeita_em IS NULL")}


def trocar_transporte(conn, nfs, destino, por=""):
    """01/12 (usuário: NF 281170 da Kronos vai no nosso carro): a NF aparece para o romaneio de `destino` em vez do
    transporte do XML. CORREIOS usa a marca dos Correios (13/11, rastreio). A troca anterior da NF fica desfeita."""
    destino = (destino or "").strip().upper()
    if not destino:
        raise ValueError("Escolha o transporte.")
    nfs = [int(n) for n in nfs]
    if not nfs:
        raise ValueError("Escolha as notas.")
    agora = registro.agora()
    conn.executemany("UPDATE nfs_transporte_trocado SET desfeita_em = ? WHERE nf = ? AND desfeita_em IS NULL",
                     [(agora, n) for n in nfs])
    conn.executemany("UPDATE nfs_por_correios SET desfeita_em = ? WHERE nf = ? AND desfeita_em IS NULL",
                     [(agora, n) for n in nfs])
    if destino == CORREIOS:
        conn.commit()
        return mandar_pelos_correios(conn, nfs, por)
    conn.executemany("INSERT INTO nfs_transporte_trocado (nf, transportadora, marcada_em, marcada_por) VALUES (?,?,?,?)",
                     [(n, destino, agora, por or "") for n in nfs])
    conn.commit()
    return len(nfs)


def desfazer_troca_de_transporte(conn, nf):
    """Volta a NF para o transporte do XML (desfaz a troca e a passagem para os Correios)."""
    agora = registro.agora()
    conn.execute("UPDATE nfs_transporte_trocado SET desfeita_em = ? WHERE nf = ? AND desfeita_em IS NULL",
                 (agora, int(nf)))
    conn.execute("UPDATE nfs_por_correios SET desfeita_em = ? WHERE nf = ? AND desfeita_em IS NULL", (agora, int(nf)))
    conn.commit()


def tirar_dos_correios(conn, nf):
    conn.execute("UPDATE nfs_por_correios SET desfeita_em = ? WHERE nf = ? AND desfeita_em IS NULL",
                 (registro.agora(), int(nf)))
    conn.commit()


def marcar_retirada(conn, nfs):
    """NF retirada aqui pelo cliente: não vai em romaneio (sai da lista)."""
    for nf in nfs:
        conn.execute("""INSERT INTO nfs_retiradas (nf, marcada_em) VALUES (?, ?)
                        ON CONFLICT(nf) DO UPDATE SET marcada_em = excluded.marcada_em, desfeita_em = NULL""",
                     (int(nf), registro.agora()))
    conn.commit()


def desfazer_retirada(conn, nf):
    conn.execute("UPDATE nfs_retiradas SET desfeita_em = ? WHERE nf = ?", (registro.agora(), int(nf)))
    conn.commit()


def listar_cadastro(conn, tabela, so_ativos=False):
    """tabela: veiculos ou motoristas."""
    assert tabela in ("veiculos", "motoristas")
    filtro = " WHERE ativo = 1" if so_ativos else ""
    return pd.read_sql_query(f"SELECT * FROM {tabela}{filtro} ORDER BY ativo DESC, nome", conn)


def salvar_cadastro(conn, tabela, linhas):
    """Grava o que foi editado: linha com id = altera; sem id = novo. Nunca apaga."""
    assert tabela in ("veiculos", "motoristas")
    campos = ["nome", "placa", "modelo", "ativo"] if tabela == "veiculos" else ["nome", "ativo"]
    novos = alterados = 0
    for linha in linhas:
        nome = " ".join(str(linha.get("nome") or "").split()).upper()
        if not nome:
            continue
        valores = {"nome": nome, "placa": str(linha.get("placa") or "").strip().upper(),
                   "modelo": str(linha.get("modelo") or "").strip(),
                   "ativo": 1 if linha.get("ativo") in (True, 1, None) or pd.isna(linha.get("ativo")) else 0}
        ident = linha.get("id")
        if ident is None or pd.isna(ident):
            conn.execute(f"INSERT INTO {tabela} ({', '.join(campos)}, criado_em) VALUES "
                         f"({', '.join('?' * len(campos))}, ?)", [valores[c] for c in campos] + [registro.agora()])
            novos += 1
        else:
            atual = conn.execute(f"SELECT {', '.join(campos)} FROM {tabela} WHERE id = ?", (int(ident),)).fetchone()
            if atual is not None and list(atual) != [valores[c] for c in campos]:
                conn.execute(f"UPDATE {tabela} SET {', '.join(c + ' = ?' for c in campos)}, alterado_em = ? WHERE id = ?",
                             [valores[c] for c in campos] + [registro.agora(), int(ident)])
                alterados += 1
    conn.commit()
    return novos, alterados


def _transportadora(nome_xml, mapa):
    nome = (nome_xml or "").strip().upper() if isinstance(nome_xml, str) else ""
    if not nome or any(p in nome for p in atualizador.PROPRIO):
        return NOSSO_CARRO
    if "CORREIO" in nome:
        return CORREIOS
    return atualizador.nome_curto(nome, mapa or {})


def pasta_canhotos(ano=None):
    if os.environ.get("FRETE_PASTA_CANHOTOS"):  # homologação (23/11)
        return Path(os.environ["FRETE_PASTA_CANHOTOS"])
    return Path(MODELO_PASTA_CANHOTOS.format(ano=ano or datetime.now().year))


def tipo_canhoto(dados):
    """Extensão pelo conteúdo do arquivo (não pelo nome): JPG, PNG ou PDF; senão None."""
    for assinatura, ext in TIPOS_CANHOTO.items():
        if dados[:len(assinatura)] == assinatura:
            return ext
    return None


# 02/12 (usuário): o canhoto sai como "NF 281455 - NOSSO CARRO" ou, se o pedido for de funcionário, "NF 281455 - FUNCIONARIO";
# outros envios com o nome do transporte ("NF 281500 - KRONOS", "- CORREIOS", "- RETIRADA"). Os antigos (CANHOTO 000281455)
# ficam como estão e continuam reconhecidos. Mesma regra em analise_faturamento/dashboard/utils/canhotos.py (MUDAR NOS DOIS).
FUNCIONARIO = "FUNCIONARIO"
_PROIBIDOS = re.compile(r'[\\/:*?"<>|]+')
_CURTOS_EXTRA = {"J.C. LIMA": "GAIVOTA", "J. C. LIMA": "GAIVOTA"}     # razão social da Gaivota no XML


def nome_canhoto(nf, sufixo):
    """'NF 281455 - NOSSO CARRO' (sem o sufixo: 'NF 281455')."""
    s = _PROIBIDOS.sub(" ", str(sufixo or "")).strip().upper()
    return f"NF {int(nf)}" + (f" - {' '.join(s.split())}" if s else "")


def transporte_curto(nome):
    """Vazio/carro próprio = NOSSO CARRO; Correios; transportadora conhecida pelo nome curto; outra, a 1ª palavra."""
    n = " ".join(str(nome or "").upper().split())
    if not n or any(x in n for x in atualizador.PROPRIO):
        return NOSSO_CARRO
    if "CORREIO" in n:
        return CORREIOS
    for chave, curto in list(_CURTOS_EXTRA.items()) + [(k, k) for k in config.RASTREIO]:
        if chave in n:
            return curto
    return n.split()[0]


def sufixo_canhoto(conn, nf, romaneio_id=None, conn_fat=None):
    """FUNCIONARIO (pedido liberado como funcionário) > transporte do romaneio > transporte lançado na separação
    (RETIRADA, CORREIOS, NOSSO CARRO) > transportadora da NF. `conn_fat` = faturamento.db (só leitura; None = abre)."""
    nf = int(nf)
    fechar = None
    if conn_fat is None:
        try:
            fechar = atualizador.conectar_faturamento()        # closing(...): abre aqui, fecha no fim
            conn_fat = fechar.__enter__()
        except Exception:
            conn_fat = None
    try:
        pedido = None
        if conn_fat is not None:
            try:
                pedido = atualizador.pedido_da_nf(conn_fat, conn, nf)[0]
            except Exception:
                pedido = None
        if pedido is not None:
            try:
                r = conn_fat.execute("SELECT tipo_envio FROM fila_pedidos WHERE numero = ? ORDER BY id DESC LIMIT 1",
                                     (int(pedido),)).fetchone()
                if r and str(r[0] or "").upper() == FUNCIONARIO:
                    return FUNCIONARIO
            except Exception:
                pass
        if romaneio_id is None:
            r = conn.execute("""SELECT r.id FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
                                WHERE n.nf = ? AND r.cancelado_em IS NULL ORDER BY r.id DESC LIMIT 1""", (nf,)).fetchone()
            romaneio_id = r[0] if r else None
        if romaneio_id is not None:
            r = conn.execute("SELECT transportadora FROM romaneios WHERE id = ?", (int(romaneio_id),)).fetchone()
            if r and r[0]:
                return transporte_curto(r[0])
        if conn_fat is not None and pedido is not None:
            try:
                r = conn_fat.execute("SELECT envio FROM separacao_mensagens WHERE numero = ? AND desfeito_em IS NULL "
                                     "ORDER BY id DESC LIMIT 1", (int(pedido),)).fetchone()
                if r and str(r[0] or "").upper() in ("RETIRADA", CORREIOS, NOSSO_CARRO):
                    return str(r[0]).upper()
            except Exception:
                pass
        if conn_fat is not None:
            try:
                r = conn_fat.execute("SELECT transportadora FROM v_frete_nf WHERE numero = ?", (nf,)).fetchone()
                return transporte_curto(r[0] if r else None)
            except Exception:
                pass
        return NOSSO_CARRO
    finally:
        if fechar is not None:
            fechar.__exit__(None, None, None)


RE_VERSAO = re.compile(r"_v(\d+)\.[A-Za-z]+$")


def versao_do_arquivo(nome):
    """_v2 -> 2; sem _vN -> 1 (nome antigo CANHOTO 000... e o novo NF 281455 - NOSSO CARRO, 02/12)."""
    m = RE_VERSAO.search(str(nome))
    return int(m.group(1)) if m else 1


def salvar_canhoto(conn, nf, dados, por="", romaneio_id=None, pasta=None, sufixo=None):
    """Grava a foto do canhoto assinado: NF 281234 - NOSSO CARRO.jpg (02/12; antes CANHOTO 000281234.jpg), _v2 se já houver.
    Nunca sobrescreve. Sem `sufixo`, calcula (`sufixo_canhoto`)."""
    ext = tipo_canhoto(dados)
    if ext is None:
        raise ValueError("O arquivo não é uma foto JPG/PNG nem um PDF.")
    if len(dados) > CANHOTO_MAX_MB * 1024 * 1024:
        raise ValueError(f"Arquivo maior que {CANHOTO_MAX_MB} MB.")
    pasta = Path(pasta) if pasta else pasta_canhotos()
    if not pasta.is_dir():
        raise FileNotFoundError(f"Pasta inacessível: {pasta}")
    if sufixo is None:
        try:
            sufixo = sufixo_canhoto(conn, nf, romaneio_id)
        except Exception:          # sem o transporte: só "NF 281234"
            sufixo = ""
    base = nome_canhoto(nf, sufixo)
    # 24/11: a versão conta para qualquer tipo (PDF e depois foto da mesma NF = _v2)
    destino, versao, nome = pasta / f"{base}{ext}", 2, base
    while any((pasta / f"{nome}{e}").exists() for e in TIPOS_CANHOTO.values()):
        nome = f"{base}_v{versao}"
        destino, versao = pasta / f"{nome}{ext}", versao + 1
    with open(destino, "xb") as f:          # "x": falha se o arquivo aparecer no meio do caminho
        f.write(dados)
    _canhotos_bg.clear()
    conn.execute("INSERT INTO canhotos (nf, romaneio_id, arquivo, enviado_em, enviado_por) VALUES (?,?,?,?,?)",
                 (int(nf), romaneio_id, str(destino), registro.agora(), por or ""))
    conn.execute("UPDATE canhotos_ausentes SET desfeito_em = ? WHERE nf = ? AND desfeito_em IS NULL",
                 (registro.agora(), int(nf)))         # o canhoto chegou: deixa de ser "sem canhoto"
    conn.commit()
    return destino


def marcar_sem_canhoto(conn, nfs, motivo="", por="", romaneio_id=None):
    """O canhoto não voltou (13/11): fica marcado para a análise; some se a foto chegar depois."""
    ja = sem_canhoto(conn)
    novas = [int(n) for n in nfs if int(n) not in ja]
    conn.executemany("INSERT INTO canhotos_ausentes (nf, romaneio_id, motivo, marcado_em, marcado_por) VALUES (?,?,?,?,?)",
                     [(n, romaneio_id, (motivo or "").strip(), registro.agora(), por or "") for n in novas])
    conn.commit()
    return len(novas)


def desfazer_sem_canhoto(conn, nf):
    conn.execute("UPDATE canhotos_ausentes SET desfeito_em = ? WHERE nf = ? AND desfeito_em IS NULL",
                 (registro.agora(), int(nf)))
    conn.commit()


def sem_canhoto(conn):
    """{nf: motivo} das NFs marcadas como sem canhoto (ativas)."""
    return {int(r[0]): r[1] for r in conn.execute(
        "SELECT nf, motivo FROM canhotos_ausentes WHERE desfeito_em IS NULL")}


def resumo_canhotos(conn, desde=None, ate=None):
    """NFs dos romaneios ativos (entregues) no período: com canhoto, sem canhoto, pendentes."""
    notas = pd.read_sql_query(
        """SELECT n.nf, r.id AS romaneio, r.dia, r.transportadora FROM romaneio_notas n
           JOIN romaneios r ON r.id = n.romaneio_id
           WHERE r.cancelado_em IS NULL AND n.nao_entregue_em IS NULL AND r.dia >= ? AND r.dia <= ?""",
        conn, params=((desde.isoformat() if desde else "0000-00-00"), (ate.isoformat() if ate else "9999-12-31")))
    com, sem = canhotos(conn), sem_canhoto(conn)
    notas["situacao"] = notas["nf"].map(lambda n: "com canhoto" if n in com else ("sem canhoto" if n in sem
                                                                                  else "aguardando"))
    notas["motivo"] = notas["nf"].map(lambda n: sem.get(n, ""))
    return notas


def registrar_retorno(conn, romaneio_id, retornou_em, por):
    """Hora em que o nosso carro voltou (13/11). Precisa da saída antes, e voltar depois dela."""
    if not por:
        raise ValueError("Sem usuário do portal: entre de novo.")
    s = saida_atual(conn, romaneio_id)
    if not s:
        raise ValueError("Registre a saída antes do retorno.")
    if retornou_em.isoformat(timespec="minutes") < s["saiu_em"]:
        raise ValueError("O retorno não pode ser antes da saída.")
    if retorno_atual(conn, romaneio_id):
        raise ValueError("O retorno deste romaneio já foi registrado.")
    conn.execute("INSERT INTO romaneio_retornos (romaneio_id, retornou_em, registrado_em, registrado_por) "
                 "VALUES (?,?,?,?)", (int(romaneio_id), retornou_em.isoformat(timespec="minutes"),
                                     registro.agora(), por))
    conn.commit()


def desfazer_retorno(conn, romaneio_id, por):
    r = retorno_atual(conn, romaneio_id)
    if not r:
        raise ValueError("Esse romaneio não tem retorno registrado.")
    conn.execute("UPDATE romaneio_retornos SET desfeita_em = ?, desfeita_por = ? WHERE id = ?",
                 (registro.agora(), por, r["id"]))
    conn.commit()


def retorno_atual(conn, romaneio_id):
    r = conn.execute("SELECT id, retornou_em, registrado_por FROM romaneio_retornos "
                     "WHERE romaneio_id = ? AND desfeita_em IS NULL ORDER BY id DESC LIMIT 1",
                     (int(romaneio_id),)).fetchone()
    return dict(zip(["id", "retornou_em", "registrado_por"], r)) if r else None


RE_CANHOTO = re.compile(r"^CANHOTO (\d{9})(?:_v(\d+))?\.(jpg|png|pdf)$", re.I)

# 27/11 (usuário): canhoto colado direto na pasta com o nome livre, ex. "CTE- NOSSO CARRO-CLIENTE EXEMPLO ... - NF 281476.pdf".
# Vale qualquer foto/PDF com "NF" seguido do número (5 a 9 dígitos, com ou sem zeros, espaço, ponto, traço ou º no meio).
RE_CANHOTO_LIVRE = re.compile(r"(?<![A-Z])NF\s*(?:N[º°O.]?)?\s*[-:.º°]?\s*(\d{5,9})(?!\d)", re.I)
EXTENSOES_CANHOTO = (".jpg", ".jpeg", ".png", ".pdf")


def nf_do_arquivo(nome):
    """NF do arquivo de canhoto pelo nome, ou None. Nome do sistema (CANHOTO 000281476[_v2]) ou livre (... NF 281476)."""
    m = RE_CANHOTO.match(nome)
    if m:
        return int(m.group(1))
    if not str(nome).lower().endswith(EXTENSOES_CANHOTO):
        return None
    m = RE_CANHOTO_LIVRE.search(Path(nome).stem)
    return int(m.group(1)) if m else None
def _listar_canhotos(pasta_txt):
    achados = {}
    try:
        for e in os.scandir(pasta_txt):
            nf = nf_do_arquivo(e.name)
            if nf is not None:
                # mais de um arquivo da mesma NF: vale o mais recente; mesma hora, a maior versão (_v2...)
                quando = (e.stat().st_mtime, versao_do_arquivo(e.name))
                if nf not in achados or quando > achados[nf][0]:
                    achados[nf] = (quando, str(Path(pasta_txt) / e.name))
    except OSError:
        return {}
    return {nf: arq for nf, (_, arq) in achados.items()}


# 15/12 (rede lenta travava o portal: o aviso do menu lateral lê esta pasta em toda página): leitura em segundo plano,
# a página usa a última lista guardada (cotacao/rede_cache.py).
_canhotos_bg = em_segundo_plano(validade=60, espera=3, padrao={})(_listar_canhotos)


def canhotos_na_pasta(pasta=None, segundos=60):
    """{nf: arquivo} dos canhotos da pasta da rede (24/11: a página Faturar do faturamento também envia canhoto para
    a mesma pasta; a pasta é a fonte comum). Relida em segundo plano a cada 60 s; rede fora do ar = {}.
    `segundos=0` lê direto (testes)."""
    pasta = Path(pasta) if pasta else pasta_canhotos()
    if segundos <= 0:
        return _listar_canhotos(str(pasta))
    return _canhotos_bg(str(pasta))


def canhotos(conn, pasta=None):
    """{nf: arquivo mais recente}: os enviados por esta página + os que estão na pasta da rede (24/11)."""
    r = dict(canhotos_na_pasta(pasta))
    r.update({int(x[0]): x[1] for x in conn.execute(
        "SELECT nf, arquivo FROM canhotos WHERE id IN (SELECT MAX(id) FROM canhotos GROUP BY nf)")})
    return r


def rastreios(conn):
    """{nf: código} (o último registrado de cada NF)."""
    return {int(r[0]): r[1] for r in conn.execute(
        "SELECT nf, codigo FROM rastreios WHERE id IN (SELECT MAX(id) FROM rastreios GROUP BY nf)")}


def registrar_rastreio(conn, nf, codigo, por=""):
    """Código de rastreio dos Correios de uma NF. Corrigir = registrar de novo (vale o último)."""
    codigo = "".join(str(codigo or "").split()).upper()
    if not codigo:
        return False
    if rastreios(conn).get(int(nf)) == codigo:
        return False
    conn.execute("INSERT INTO rastreios (nf, codigo, registrado_em, registrado_por) VALUES (?,?,?,?)",
                 (int(nf), codigo, registro.agora(), por or ""))
    conn.commit()
    return True


def rastreio_valido(codigo):
    return bool(RE_RASTREIO.match("".join(str(codigo or "").split()).upper()))


def nome_arquivo(pasta, transportadora, dia):
    """ROMANEIO DE ENTREGA <TRANSP> dd-mm-aaaa.docx; se já existe, _v2, _v3... (nunca sobrescreve)."""
    base = f"ROMANEIO DE ENTREGA {transportadora} {dia:%d-%m-%Y}"
    caminho = Path(pasta) / f"{base}.docx"
    versao = 2
    while caminho.exists():
        caminho = Path(pasta) / f"{base}_v{versao}.docx"
        versao += 1
    return caminho


def linha_destinatario(n, nome=None):
    pedido = f"{int(n['PEDIDO'])}" if pd.notna(n.get("PEDIDO")) else ""
    volumes = int(n["VOLUMES"]) if pd.notna(n.get("VOLUMES")) else 0
    nome = n["DESTINATARIO"] if nome is None else nome
    linha = f"DESTINATÁRIO: {nome} ({volumes} CXS) PEDIDO: {pedido} NF: {int(n['NF']):09d}"
    rastreio = n.get("RASTREIO")
    if isinstance(rastreio, str) and rastreio.strip():
        linha += f" RASTREIO: {rastreio.strip().upper()}"
    return linha


FONTE = Path(r"C:\Windows\Fonts\arial.ttf")
LARGURA_PT = 503 * 0.97        # largura útil da linha no modelo (17,75 cm) com folga de 3%
TAMANHO_PT = 11                # Arial 11 (padrão do documento)
_LIGACOES = {"DE", "DA", "DO", "DAS", "DOS", "E", "&", "-", "EM"}


def _largura(texto):
    try:
        from PIL import ImageFont
        return ImageFont.truetype(str(FONTE), 100).getlength(texto) * TAMANHO_PT / 100
    except Exception:                       # sem a fonte: estimativa (letra maiúscula média)
        return len(texto) * TAMANHO_PT * 0.62


def limpar_nome(nome):
    """Tira o número do começo ("63.506.771 ABEL VALETIM ALVES" -> "ABEL VALETIM ALVES")."""
    nome = " ".join(str(nome or "").split())
    sem_numero = re.sub(r"^[\d.\-/]+\s+", "", nome)
    return sem_numero or nome


def nome_que_cabe(n, largura=LARGURA_PT):
    """Nome que deixa a linha da nota em UMA linha: tira palavras do fim."""
    palavras = limpar_nome(n["DESTINATARIO"]).split()
    while len(palavras) > 1 and _largura(linha_destinatario(n, " ".join(palavras))) > largura:
        palavras.pop()
        while len(palavras) > 1 and palavras[-1] in _LIGACOES:
            palavras.pop()
    nome = " ".join(palavras)
    while len(nome) > 3 and _largura(linha_destinatario(n, nome)) > largura:   # 1 palavra enorme
        nome = nome[:-1]
    return nome


def _trocar_texto(paragrafo, texto):
    """Troca o texto mantendo a formatação do primeiro trecho (fonte, tamanho)."""
    if paragrafo.runs:
        paragrafo.runs[0].text = texto
        for r in paragrafo.runs[1:]:
            r.text = ""
    else:
        paragrafo.add_run(texto)


def _vazio(p):
    return not p.text.strip() and not p._p.xpath(".//w:drawing")


def texto_veiculo(nome, placa=""):
    """O que sai em "Veículo:" no romaneio do nosso carro (25/11): o nome do cadastro, que o usuário escreve já com a
    placa ("CAMINHÃO MENOR ABC1D23"). Se a placa estiver no campo próprio e não no nome, vai junto no fim."""
    nome, placa = str(nome or "").strip(), str(placa or "").strip()
    return f"{nome} {placa}" if placa and placa.upper() not in nome.upper() else nome


def gerar_docx(modelo, destino, transportadora, codigo, dia, notas, placa="", motorista="", cpf=""):
    """Preenche o modelo e salva em `destino` (que não pode existir)."""
    from docx import Document
    from docx.text.paragraph import Paragraph

    destino = Path(destino)
    if destino.exists():
        raise FileExistsError(f"{destino.name} já existe: o romaneio nunca é sobrescrito.")
    doc = Document(modelo)
    pars = doc.paragraphs
    destinos = [p for p in pars if p.text.strip().upper().startswith("DESTINAT")]
    if not destinos:
        raise ValueError("Modelo sem linha DESTINATÁRIO.")
    total = int(sum(int(v) for v in notas["VOLUMES"].fillna(0)))
    for p in pars:
        texto = p.text.replace("\xa0", " ").strip()
        if re.fullmatch(r"\d+\s+VOLUMES", texto):
            _trocar_texto(p, f"{total} VOLUMES")
        elif texto.startswith("Mairiporã,"):
            _trocar_texto(p, f"Mairiporã, ___ de {MESES[dia.month - 1]} de {dia.year} - HORARIO: ___:___")
        elif texto.startswith("TRANSPORTADORA:"):
            # código = nº da ordem de coleta (Kronos manda por e-mail, TEX pelo WhatsApp; muda
            # a cada coleta). Sem ele, sai a linha para escrever à mão; a Gaivota não usa.
            if not codigo and transportadora.upper() not in SEM_ORDEM_DE_COLETA:
                codigo = "_" * 12
            _trocar_texto(p, f"TRANSPORTADORA: \xa0{transportadora}" + (f" - {codigo}" if codigo else ""))
        elif texto.startswith("Placa do carro"):
            # 25/11 (usuário): no nosso carro sai o veículo do cadastro (o nome já traz a placa), então o rótulo é
            # "Veículo"; nas transportadoras continua a placa do caminhão delas
            rotulo = "Veículo" if transportadora.upper() == NOSSO_CARRO else "Placa do carro"
            _trocar_texto(p, f"{rotulo}: {placa or LINHA}")
        elif texto.startswith(("Motorista", "Responsável pela coleta")):
            if transportadora.upper() in NOSSO_CARRO_ATE_A_TRANSPORTADORA:
                _trocar_texto(p, "Responsável pela coleta: ")
            else:
                _trocar_texto(p, f"Motorista: {motorista or LINHA}")
        elif texto.startswith("CPF"):
            _trocar_texto(p, f"CPF: {cpf or LINHA}")

    # linhas das notas: copia a 1ª linha DESTINATÁRIO do modelo (mesma formatação)
    molde = destinos[0]._p
    anterior = destinos[-1]._p
    for _, n in notas.iterrows():
        novo = copy.deepcopy(molde)
        anterior.addnext(novo)
        anterior = novo
        _trocar_texto(Paragraph(novo, destinos[0]._parent), linha_destinatario(n, nome_que_cabe(n)))
    for p in destinos:
        p._p.getparent().remove(p._p)
    # tira linhas em branco depois das notas para continuar cabendo em uma folha
    sobra = len(notas) - len(destinos)
    if sobra > 0:
        seguintes = []
        el = anterior.getnext()
        while el is not None and len(seguintes) < sobra:
            par = Paragraph(el, destinos[0]._parent) if el.tag.endswith("}p") else None
            if par is None or not _vazio(par):
                break
            seguintes.append(el)
            el = el.getnext()
        for el in seguintes:
            el.getparent().remove(el)
    destino.parent.mkdir(parents=True, exist_ok=True)
    doc.save(destino)
    return destino


def preparar_modelo(origem, destino=MODELO):
    """Cria o modelo a partir de um romaneio real, SEM os dados dele: fica uma linha
    DESTINATÁRIO de exemplo e placa/motorista/CPF em branco. O original não é tocado."""
    from docx import Document

    doc = Document(origem)
    destinos = [p for p in doc.paragraphs if p.text.strip().upper().startswith("DESTINAT")]
    for p in destinos[1:]:
        p._p.getparent().remove(p._p)
    _trocar_texto(destinos[0], "DESTINATÁRIO: CLIENTE (0 CXS) PEDIDO: 0 NF: 000000000")
    for p in doc.paragraphs:
        t = p.text.replace("\xa0", " ").strip()
        if t.startswith("Placa do carro"):
            _trocar_texto(p, "Placa do carro: ")
        elif t.startswith("Motorista"):
            _trocar_texto(p, "Motorista: ")
        elif t.startswith("CPF"):
            _trocar_texto(p, "CPF: ")
        elif t.startswith("TRANSPORTADORA:"):
            _trocar_texto(p, "TRANSPORTADORA: \xa0TRANSPORTADORA")
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    doc.save(destino)
    return Path(destino)


def registrar(conn, transportadora, codigo, dia, arquivo, destino, notas, por="", veiculo_id=None,
              motorista_id=None):
    """Grava o romaneio. Recusa NF que já está em outro romaneio ativo."""
    ja = nfs_em_romaneio_ativo(conn)
    repetidas = [int(n) for n in notas["NF"] if int(n) in ja]
    if repetidas:
        raise ValueError(f"NF já em romaneio ativo: {', '.join(map(str, repetidas))}")
    total = int(sum(int(v) for v in notas["VOLUMES"].fillna(0)))
    cur = conn.execute(
        """INSERT INTO romaneios (transportadora, codigo, dia, arquivo, destino, total_volumes, criado_em, criado_por,
                                   veiculo_id, motorista_id)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (transportadora, codigo or "", dia.isoformat(), str(arquivo), destino, total,
         datetime.now().isoformat(timespec="seconds"), por, veiculo_id, motorista_id))
    conn.executemany(
        "INSERT INTO romaneio_notas (romaneio_id, nf, pedido, volumes) VALUES (?,?,?,?)",
        [(cur.lastrowid, int(n.NF), None if pd.isna(n.PEDIDO) else int(n.PEDIDO),
          None if pd.isna(n.VOLUMES) else int(n.VOLUMES)) for n in notas.itertuples()])
    conn.commit()
    return cur.lastrowid


def _documento_novo(conn, conn_fat, romaneio_id, novas, placa, motorista, cpf, modelo, codigo, tirar=()):
    """Gera a próxima versão (_v2, _v3...) do documento com as notas ativas do romaneio, menos `tirar`, mais `novas`
    (DataFrame NF, DESTINATARIO, VOLUMES, PEDIDO e RASTREIO opcional). Não grava no banco: devolve (destino, todas,
    transportadora, arquivo_atual, codigo)."""
    r = conn.execute("SELECT transportadora, codigo, dia, arquivo, cancelado_em, veiculo_id, motorista_id "
                     "FROM romaneios WHERE id = ?", (int(romaneio_id),)).fetchone()
    if r is None or r[4]:
        raise ValueError("Romaneio inexistente ou cancelado.")
    transportadora, codigo_atual, dia, arquivo_atual, _, veiculo_id, motorista_id = r
    codigo = (codigo or "").strip() or (codigo_atual or "")
    if saida_atual(conn, romaneio_id):
        raise ValueError(f"O romaneio nº {romaneio_id} já saiu: o documento não muda mais (use \"não entregue\").")
    ja = notas_do_romaneio(conn, romaneio_id)
    ja = ja[ja["nao_entregue_em"].isna() & ~ja["nf"].astype(int).isin([int(n) for n in tirar])]
    nomes = {}
    if conn_fat is not None and not ja.empty:
        frete = atualizador.ler_frete_nf(conn_fat)
        nomes = dict(zip(frete["numero"].astype(int), frete["destinatario"].fillna("").str.upper()))
    codigos = rastreios(conn)
    existentes = pd.DataFrame({
        "NF": ja["nf"].astype(int),
        "DESTINATARIO": [nomes.get(int(n), "") for n in ja["nf"]],
        "VOLUMES": pd.array(ja["volumes"], dtype="Int64"),
        "PEDIDO": pd.array(ja["pedido"], dtype="Int64"),
        "RASTREIO": [codigos.get(int(n), "") for n in ja["nf"]],
    })
    partes = [existentes]
    if novas is not None and not novas.empty:
        novas = novas.copy()
        if "RASTREIO" not in novas:
            novas["RASTREIO"] = [codigos.get(int(n), "") for n in novas["NF"]]
        partes.append(novas[["NF", "DESTINATARIO", "VOLUMES", "PEDIDO", "RASTREIO"]])
    todas = pd.concat(partes, ignore_index=True)
    if transportadora != CORREIOS:
        todas = todas.drop(columns="RASTREIO")
    if transportadora == NOSSO_CARRO:                # nosso carro: veículo e motorista do cadastro
        v = conn.execute("SELECT nome, placa FROM veiculos WHERE id = ?", (veiculo_id,)).fetchone() \
            if veiculo_id else None
        m = conn.execute("SELECT nome FROM motoristas WHERE id = ?", (motorista_id,)).fetchone() \
            if motorista_id else None
        placa = placa or ("" if v is None else texto_veiculo(v[0], v[1]))
        motorista = motorista or ("" if m is None else m[0])
    dia_ = datetime.fromisoformat(dia).date()
    destino = nome_arquivo(Path(arquivo_atual).parent, transportadora, dia_)
    if not todas.empty:
        gerar_docx(modelo or MODELO, destino, transportadora, codigo, dia_, todas,
                   (placa or "").strip().upper(), (motorista or "").strip().upper(), (cpf or "").strip())
    return destino, todas, transportadora, arquivo_atual, codigo


def incluir_notas(conn, conn_fat, romaneio_id, novas, por="", placa="", motorista="", cpf="", modelo=None, codigo=None):
    """Inclui NFs num romaneio já gerado (pedido do usuário, 17/11).

    Só antes da saída: depois dela o documento já não seria o que foi na carga.
    O documento é gerado de novo com todas as notas como uma NOVA versão (_v2, _v3)
    na mesma pasta; o arquivo anterior fica como está e a troca fica em
    romaneio_versoes. novas: DataFrame com NF, DESTINATARIO, VOLUMES, PEDIDO (e
    RASTREIO nos Correios). Placa/motorista/CPF da transportadora não ficam
    guardados: vêm de novo nos argumentos (em branco = linha para preencher).
    codigo (01/12, usuário: "só falta poder colocar o número da cotação"): nº da ordem de coleta; preenchido e diferente
    do guardado, passa a valer no romaneio e no documento novo. None/vazio = mantém o que já estava.
    Devolve o caminho do documento novo."""
    r = conn.execute("SELECT cancelado_em FROM romaneios WHERE id = ?", (int(romaneio_id),)).fetchone()
    if r is None or r[0]:
        raise ValueError("Romaneio inexistente ou cancelado.")
    if saida_atual(conn, romaneio_id):
        raise ValueError(f"O romaneio nº {romaneio_id} já saiu: gere um romaneio novo para essas notas.")
    if novas is None or novas.empty:
        raise ValueError("Escolha as notas para incluir.")
    ativos = nfs_em_romaneio_ativo(conn)
    repetidas = [int(n) for n in novas["NF"] if int(n) in ativos]
    if repetidas:
        raise ValueError(f"NF já em romaneio ativo: {', '.join(map(str, repetidas))}")
    destino, todas, transportadora, arquivo_atual, codigo = _documento_novo(
        conn, conn_fat, romaneio_id, novas, placa, motorista, cpf, modelo, codigo)

    total = int(sum(int(v) for v in todas["VOLUMES"].fillna(0)))
    conn.executemany(
        "INSERT INTO romaneio_notas (romaneio_id, nf, pedido, volumes) VALUES (?,?,?,?)",
        [(int(romaneio_id), int(n.NF), None if pd.isna(n.PEDIDO) else int(n.PEDIDO),
          None if pd.isna(n.VOLUMES) else int(n.VOLUMES)) for n in novas.itertuples()])
    conn.execute("UPDATE romaneios SET arquivo = ?, total_volumes = ?, codigo = ? WHERE id = ?",
                 (str(destino), total, codigo, int(romaneio_id)))
    conn.execute("INSERT INTO romaneio_versoes (romaneio_id, arquivo_anterior, arquivo_novo, nfs_incluidas, "
                 "criado_em, criado_por) VALUES (?,?,?,?,?,?)",
                 (int(romaneio_id), arquivo_atual, str(destino), ", ".join(str(int(n)) for n in novas["NF"]),
                  registro.agora(), por or ""))
    for n in novas.itertuples():
        if transportadora == CORREIOS and isinstance(getattr(n, "RASTREIO", None), str) and n.RASTREIO.strip():
            registrar_rastreio(conn, n.NF, n.RASTREIO, por)
    conn.commit()
    return destino


def tirar_do_romaneio(conn, conn_fat, romaneio_id, nfs, por="", motivo="", placa="", motorista="", cpf="",
                      modelo=None):
    """01/12 (usuário: "remover uma nota de um romaneio sem ser na opção de não entregue"): antes da saída, a NF sai do
    romaneio e volta a ficar disponível. Nada se perde: a linha vai inteira para `romaneio_notas_retiradas` (com quem,
    quando e o motivo) e sai de `romaneio_notas`; serve também para NF já marcada "não entregue" por engano (deixa de
    contar como não entregue). O documento sai numa nova versão sem ela (o anterior fica). Sem nenhuma nota sobrando, o
    documento não muda (cancele o romaneio). Devolve o caminho do documento novo ou None."""
    nfs = sorted({int(n) for n in nfs})
    if not nfs:
        raise ValueError("Escolha as notas para tirar do romaneio.")
    r = conn.execute("SELECT cancelado_em FROM romaneios WHERE id = ?", (int(romaneio_id),)).fetchone()
    if r is None or r[0]:
        raise ValueError("Romaneio inexistente ou cancelado.")
    if saida_atual(conn, romaneio_id):
        raise ValueError(f"O romaneio nº {romaneio_id} já saiu: use \"não entregue\" para a NF que voltou.")
    linhas = notas_do_romaneio(conn, romaneio_id)
    fora = [n for n in nfs if n not in set(linhas["nf"].astype(int))]
    if fora:
        raise ValueError(f"NF fora do romaneio nº {romaneio_id}: {', '.join(map(str, fora))}")
    sobram = linhas[linhas["nao_entregue_em"].isna() & ~linhas["nf"].astype(int).isin(nfs)]
    destino = None
    if not sobram.empty:
        destino, todas, _, arquivo_atual, codigo = _documento_novo(
            conn, conn_fat, romaneio_id, None, placa, motorista, cpf, modelo, None, tirar=nfs)
    agora = registro.agora()
    conn.executemany(
        """INSERT INTO romaneio_notas_retiradas (romaneio_id, nf, pedido, volumes, nao_entregue_em, motivo_nao_entregue,
               motivo, retirada_em, retirada_por)
           SELECT romaneio_id, nf, pedido, volumes, nao_entregue_em, motivo_nao_entregue, ?, ?, ?
           FROM romaneio_notas WHERE romaneio_id = ? AND nf = ?""",
        [((motivo or "").strip() or None, agora, por or "", int(romaneio_id), n) for n in nfs])
    conn.executemany("DELETE FROM romaneio_notas WHERE romaneio_id = ? AND nf = ?", [(int(romaneio_id), n) for n in nfs])
    total = int(pd.to_numeric(sobram["volumes"], errors="coerce").fillna(0).sum())
    if destino is not None:
        conn.execute("UPDATE romaneios SET arquivo = ?, total_volumes = ? WHERE id = ?",
                     (str(destino), total, int(romaneio_id)))
        conn.execute("INSERT INTO romaneio_versoes (romaneio_id, arquivo_anterior, arquivo_novo, nfs_incluidas, "
                     "criado_em, criado_por) VALUES (?,?,?,?,?,?)",
                     (int(romaneio_id), arquivo_atual, str(destino),
                      "retiradas: " + ", ".join(map(str, nfs)), agora, por or ""))
    else:
        conn.execute("UPDATE romaneios SET total_volumes = ? WHERE id = ?", (total, int(romaneio_id)))
    conn.commit()
    return destino


def notas_retiradas(conn, romaneio_id=None):
    """Histórico das NFs tiradas de romaneios (01/12)."""
    sql = ("SELECT romaneio_id, nf, volumes, motivo, retirada_em, retirada_por FROM romaneio_notas_retiradas"
           + (" WHERE romaneio_id = ?" if romaneio_id is not None else "") + " ORDER BY id DESC")
    return pd.read_sql_query(sql, conn, params=(int(romaneio_id),) if romaneio_id is not None else ())


def cancelar(conn, romaneio_id, motivo):
    """Cancela (não apaga): as NFs voltam a ficar livres para outro romaneio."""
    if not (motivo or "").strip():
        raise ValueError("Diga o motivo do cancelamento.")
    conn.execute("UPDATE romaneios SET cancelado_em = ?, motivo_cancelamento = ? WHERE id = ? AND cancelado_em IS NULL",
                 (datetime.now().isoformat(timespec="seconds"), motivo.strip(), int(romaneio_id)))
    conn.commit()


def marcar_nao_entregue(conn, romaneio_id, nfs, motivo=""):
    """A carga voltou: a NF fica livre para outro romaneio, sem cancelar este."""
    nfs = [int(n) for n in nfs]
    if not nfs:
        raise ValueError("Escolha as notas que não foram entregues.")
    conn.executemany(
        """UPDATE romaneio_notas SET nao_entregue_em = ?, motivo_nao_entregue = ?
           WHERE romaneio_id = ? AND nf = ? AND nao_entregue_em IS NULL""",
        [(datetime.now().isoformat(timespec="seconds"), (motivo or "").strip() or None, int(romaneio_id), nf)
         for nf in nfs])
    conn.commit()


def desfazer_nao_entregue(conn, romaneio_id, nf):
    """Marcou errado: volta a contar como entregue, se a NF não foi para outro romaneio."""
    outro = nfs_em_romaneio_ativo(conn).get(int(nf))
    if outro and outro != int(romaneio_id):
        raise ValueError(f"A NF {nf} já está no romaneio nº {outro}.")
    conn.execute("UPDATE romaneio_notas SET nao_entregue_em = NULL, motivo_nao_entregue = NULL "
                 "WHERE romaneio_id = ? AND nf = ?", (int(romaneio_id), int(nf)))
    conn.commit()


def notas_do_romaneio(conn, romaneio_id):
    return pd.read_sql_query(
        "SELECT nf, pedido, volumes, nao_entregue_em, motivo_nao_entregue FROM romaneio_notas "
        "WHERE romaneio_id = ? ORDER BY nf", conn, params=(int(romaneio_id),))


def registrar_saida(conn, romaneio_id, saiu_em, por, ip=""):
    """Baixa de saída: a carga deste romaneio saiu em `saiu_em` (registrado por `por`)."""
    if not por:
        raise ValueError("Sem usuário do portal: entre de novo.")
    r = conn.execute("SELECT cancelado_em FROM romaneios WHERE id = ?", (int(romaneio_id),)).fetchone()
    if r is None or r[0]:
        raise ValueError("Romaneio inexistente ou cancelado.")
    if saida_atual(conn, romaneio_id):
        raise ValueError(f"A saída do romaneio nº {romaneio_id} já foi registrada.")
    cur = conn.execute(
        "INSERT INTO romaneio_saidas (romaneio_id, saiu_em, registrado_em, registrado_por, ip) VALUES (?,?,?,?,?)",
        (int(romaneio_id), saiu_em.isoformat(timespec="minutes"), datetime.now().isoformat(timespec="seconds"),
         por, ip or ""))
    conn.commit()
    return cur.lastrowid


def desfazer_saida(conn, romaneio_id, por):
    """Registrou errado: marca como desfeita (a linha fica)."""
    s = saida_atual(conn, romaneio_id)
    if not s:
        raise ValueError("Esse romaneio não tem saída registrada.")
    conn.execute("UPDATE romaneio_saidas SET desfeita_em = ?, desfeita_por = ? WHERE id = ?",
                 (datetime.now().isoformat(timespec="seconds"), por, s["id"]))
    conn.commit()


def saida_atual(conn, romaneio_id):
    r = conn.execute(
        """SELECT id, saiu_em, registrado_por, registrado_em FROM romaneio_saidas
           WHERE romaneio_id = ? AND desfeita_em IS NULL ORDER BY id DESC LIMIT 1""", (int(romaneio_id),)).fetchone()
    return dict(zip(["id", "saiu_em", "registrado_por", "registrado_em"], r)) if r else None


def romaneios_para_saida(conn, desde=None, ate=None, situacao="todos"):
    """Romaneios ativos com a saída (se já registrada).

    desde/ate: dia do romaneio (None = sem limite). situacao (13/11): "todos",
    "aguardando" (sem saída) ou "saiu" (com saída registrada).
    30/11 (usuário: "devem sair dessa lista e ficar apenas os que ainda estão pendentes"): "pendentes" e
    "concluidos". Transportadora e Correios terminam na saída (entregue à transportadora); o NOSSO CARRO só termina
    quando volta (retorno registrado). Canhoto não entra aqui: tem aviso próprio de atraso."""
    tem_retorno = ("EXISTS (SELECT 1 FROM romaneio_retornos t WHERE t.romaneio_id = r.id AND t.desfeita_em IS NULL)")
    concluido = f"(s.id IS NOT NULL AND (UPPER(TRIM(r.transportadora)) <> '{NOSSO_CARRO}' OR {tem_retorno}))"
    filtro = {"aguardando": " AND s.id IS NULL", "saiu": " AND s.id IS NOT NULL",
              "pendentes": f" AND NOT {concluido}", "concluidos": f" AND {concluido}"}.get(situacao, "")
    return pd.read_sql_query(
        """SELECT r.id, r.dia, r.transportadora, r.codigo, r.total_volumes, r.destino,
                  (SELECT COUNT(*) FROM romaneio_notas n WHERE n.romaneio_id = r.id
                     AND n.nao_entregue_em IS NULL) AS notas,
                  (SELECT GROUP_CONCAT(nf, ', ') FROM romaneio_notas n WHERE n.romaneio_id = r.id
                     AND n.nao_entregue_em IS NULL) AS nfs,
                  s.saiu_em, s.registrado_por,
                  (SELECT retornou_em FROM romaneio_retornos t WHERE t.romaneio_id = r.id
                     AND t.desfeita_em IS NULL ORDER BY t.id DESC LIMIT 1) AS retornou_em
           FROM romaneios r
           LEFT JOIN romaneio_saidas s ON s.id = (SELECT MAX(id) FROM romaneio_saidas x
                                                  WHERE x.romaneio_id = r.id AND x.desfeita_em IS NULL)
           WHERE r.cancelado_em IS NULL AND r.dia >= ? AND r.dia <= ?""" + filtro + """
           ORDER BY s.saiu_em IS NOT NULL, r.dia, r.id""", conn,
        params=((desde.isoformat() if desde else "0000-00-00"), (ate.isoformat() if ate else "9999-12-31")))


def preenchido(valor):
    """Texto vindo do banco está preenchido? No pandas 3 o vazio (NULL) chega como NaN, e `if NaN`
    dá verdadeiro: foi o que marcou todos os romaneios como cancelados em 18/11."""
    return isinstance(valor, str) and valor.strip() != ""


def listar(conn, limite=50):
    return pd.read_sql_query(
        """SELECT r.id, r.dia, r.transportadora, r.codigo, r.total_volumes,
                  (SELECT COUNT(*) FROM romaneio_notas n WHERE n.romaneio_id = r.id) AS notas,
                  (SELECT GROUP_CONCAT(nf, ', ') FROM romaneio_notas n WHERE n.romaneio_id = r.id) AS nfs,
                  (SELECT GROUP_CONCAT(nf, ', ') FROM romaneio_notas n
                    WHERE n.romaneio_id = r.id AND n.nao_entregue_em IS NOT NULL) AS nao_entregues,
                  r.destino, r.arquivo, r.criado_em, r.criado_por, r.cancelado_em, r.motivo_cancelamento
           FROM romaneios r ORDER BY r.id DESC LIMIT ?""", conn, params=(limite,))


# ---------------------------------------------------------------- PDF para baixar e imprimir (25/11)
# Pedido do usuário (sugestão da TI): a logística baixa o romaneio do nosso carro e salva nas pastas dela, e já abre
# para imprimir. O .docx precisa do Word em quem abre; o PDF abre e imprime em qualquer navegador. A conversão usa o
# Word DESTA máquina (o painel roda aqui), um documento por vez.
_WORD = threading.Lock()


def _word_para_pdf(docx, pdf):
    import pythoncom
    import win32com.client

    with _WORD:
        pythoncom.CoInitialize()
        word = None
        try:
            word = win32com.client.DispatchEx("Word.Application")   # instância própria: não mexe no Word aberto
            word.Visible = False
            word.DisplayAlerts = 0
            doc = word.Documents.Open(str(docx), ReadOnly=True, AddToRecentFiles=False, ConfirmConversions=False)
            try:
                doc.ExportAsFixedFormat(str(pdf), 17)               # 17 = PDF
            finally:
                doc.Close(False)
        finally:
            if word is not None:
                try:
                    word.Quit()     # às vezes o Word fecha antes de responder (RPC 0x800706BE): o PDF já está pronto
                except Exception:
                    pass
            pythoncom.CoUninitialize()


def caminho_pdf(docx):
    return Path(docx).with_suffix(".pdf")


def gerar_pdf(docx, conversor=None):
    """PDF ao lado do .docx, com o mesmo nome. Se já existe, reaproveita (nunca sobrescreve: cada versão do romaneio
    tem o próprio nome, _v2...). Converte numa pasta temporária e só então grava o arquivo inteiro no destino."""
    docx = Path(docx)
    destino = caminho_pdf(docx)
    if destino.exists():
        return destino
    if not docx.exists():
        raise FileNotFoundError(f"Documento do romaneio não encontrado: {docx}")
    tmp = Path(tempfile.mkdtemp(prefix="cr_romaneio_pdf_"))
    try:
        (conversor or _word_para_pdf)(docx, tmp / destino.name)
        dados = (tmp / destino.name).read_bytes()
        if not dados.startswith(b"%PDF"):
            raise RuntimeError("A conversão não gerou um PDF válido.")
        try:
            with open(destino, "xb") as f:       # "x": se outro PC gerou no mesmo instante, fica o dele
                f.write(dados)
        except FileExistsError:
            pass
        return destino
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- exportar para Excel (25/11)
# Pedido do usuário (sugestão da TI): relatório e cópia "caso perca o sistema". A mesma consulta existe em
# analise_faturamento/dashboard/utils/exportar_logistica.py (`romaneios`), que grava a cópia diária na rede junto com a
# separação: os projetos não importam o código um do outro. MUDAR NOS DOIS.
def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def tabelas_excel(conn, conn_fat=None, transportadoras=None):
    """(romaneios, notas): todo o histórico, inclusive cancelados. `conn_fat` completa o destinatário da NF.
    `transportadoras`: só essas (a logística vê só as dela, como na tela); None = todas."""
    col = {r[1] for r in conn.execute("PRAGMA table_info(romaneios)")}
    veic = ("(SELECT nome || CASE WHEN placa <> '' THEN ' (' || placa || ')' ELSE '' END FROM veiculos v "
            "WHERE v.id = r.veiculo_id)" if "veiculo_id" in col and _tem(conn, "veiculos") else "NULL")
    mot = ("(SELECT nome FROM motoristas m WHERE m.id = r.motorista_id)"
           if "motorista_id" in col and _tem(conn, "motoristas") else "NULL")
    saida = ("(SELECT saiu_em FROM romaneio_saidas s WHERE s.romaneio_id = r.id AND s.desfeita_em IS NULL "
             "ORDER BY s.id DESC LIMIT 1)" if _tem(conn, "romaneio_saidas") else "NULL")
    retorno = ("(SELECT retornou_em FROM romaneio_retornos t WHERE t.romaneio_id = r.id AND t.desfeita_em IS NULL "
               "ORDER BY t.id DESC LIMIT 1)" if _tem(conn, "romaneio_retornos") else "NULL")
    rom = pd.read_sql_query(f"""
        SELECT r.id AS "Romaneio", r.dia AS "Data", r.transportadora AS "Transportadora", r.codigo AS "Ordem de coleta",
               {veic} AS "Veículo", {mot} AS "Motorista",
               (SELECT COUNT(*) FROM romaneio_notas n WHERE n.romaneio_id = r.id) AS "NFs",
               r.total_volumes AS "Volumes", {saida} AS "Saída", {retorno} AS "Retorno",
               r.criado_em AS "Gerado em", r.criado_por AS "Gerado por",
               CASE WHEN r.cancelado_em IS NULL THEN 'ativo' ELSE 'cancelado' END AS "Situação",
               r.cancelado_em AS "Cancelado em", r.motivo_cancelamento AS "Motivo do cancelamento",
               r.arquivo AS "Arquivo"
        FROM romaneios r ORDER BY r.id""", conn)
    rom["Arquivo"] = rom["Arquivo"].map(lambda a: Path(a).name if isinstance(a, str) else a)
    rastreio = ("(SELECT codigo FROM rastreios x WHERE x.nf = n.nf ORDER BY x.id DESC LIMIT 1)"
                if _tem(conn, "rastreios") else "NULL")
    notas = pd.read_sql_query(f"""
        SELECT n.romaneio_id AS "Romaneio", r.dia AS "Data", r.transportadora AS "Transportadora", n.nf AS "NF",
               n.pedido AS "Pedido", n.volumes AS "Volumes", n.nao_entregue_em AS "Não entregue em",
               n.motivo_nao_entregue AS "Motivo (não entregue)", {rastreio} AS "Rastreio",
               CASE WHEN r.cancelado_em IS NULL THEN 'ativo' ELSE 'cancelado' END AS "Situação do romaneio"
        FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id ORDER BY n.romaneio_id, n.nf""", conn)
    if conn_fat is not None and not notas.empty and _tem(conn_fat, "v_frete_nf"):
        dest = dict(conn_fat.execute(
            "SELECT CAST(numero AS INTEGER), MAX(destinatario) FROM v_frete_nf WHERE status = 'AUTORIZADA' "
            "GROUP BY CAST(numero AS INTEGER)").fetchall())
        notas.insert(4, "Destinatário", notas["NF"].map(lambda n: dest.get(int(n))))
    if transportadoras is not None:
        rom = rom[rom["Transportadora"].isin(list(transportadoras))].reset_index(drop=True)
        notas = notas[notas["Transportadora"].isin(list(transportadoras))].reset_index(drop=True)
    for df, cols in ((rom, ("Data", "Saída", "Retorno", "Gerado em", "Cancelado em")),
                     (notas, ("Data", "Não entregue em"))):
        for c in cols:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return rom, notas


def planilha_excel(conn, conn_fat=None, transportadoras=None):
    """Bytes de um .xlsx com as abas Romaneios e Notas (cabeçalho fixo, filtro, datas no formato brasileiro)."""
    import io

    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    rom, notas = tabelas_excel(conn, conn_fat, transportadoras)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl", datetime_format="dd/mm/yyyy hh:mm", date_format="dd/mm/yyyy") as w:
        for nome, df in (("Romaneios", rom), ("Notas dos romaneios", notas)):
            df.to_excel(w, sheet_name=nome, index=False)
            ws = w.sheets[nome]
            for j, c in enumerate(df.columns, start=1):
                cel = ws.cell(row=1, column=j)
                cel.font = Font(bold=True, color="FFFFFF")
                cel.fill = PatternFill("solid", fgColor="1F3A5F")
                larg = max([len(str(c))] + [len(str(v)) for v in df[c].head(200)]) + 3
                ws.column_dimensions[get_column_letter(j)].width = min(max(larg, 10), 45)
                if c in ("Data",):
                    for r in range(2, len(df) + 2):
                        ws.cell(row=r, column=j).number_format = "dd/mm/yyyy"
            ws.freeze_panes = "A2"
            if len(df):
                ws.auto_filter.ref = f"A1:{get_column_letter(len(df.columns))}{len(df) + 1}"
    return buf.getvalue()


# ---------------------------------------------------------------- canhoto atrasado (25/11, item 10)
# Usuário: avisar NF do NOSSO CARRO entregue há 5 dias úteis sem canhoto. Transportadoras (e Correios) ficam fora:
# "nem sempre teremos" o canhoto e o aviso ficaria cheio de pendências desnecessárias.
# A mesma regra está em analise_faturamento/dashboard/utils/avisos_frete.py (Resumo do dia e menu lateral de lá):
# MUDAR NOS DOIS.
DIAS_CANHOTO = 5
INICIO_CANHOTOS = "2026-11-24"   # pasta comum de canhotos (Faturar + Saídas do dia); antes não havia controle


def dias_uteis(de, ate):
    """Dias úteis (seg a sex, sem feriados) de `de` até `ate` (0 no mesmo dia)."""
    import numpy as np
    return int(np.busday_count(de, ate)) if de < ate else 0


def canhotos_atrasados(conn, hoje=None, dias=DIAS_CANHOTO, pasta=None):
    """NFs do nosso carro sem canhoto (nem marcadas "sem canhoto") há `dias` dias úteis ou mais.

    Conta a partir do retorno do carro; sem retorno anotado, da saída; sem saída, do dia do romaneio.
    Romaneio cancelado, NF "não entregue" e romaneio antes de INICIO_CANHOTOS não contam. Colunas: NF, Romaneio, Desde, Dias."""
    from datetime import date
    hoje = hoje or date.today()
    colunas = ["NF", "Romaneio", "Desde", "Dias"]
    saida = ("(SELECT substr(saiu_em, 1, 10) FROM romaneio_saidas s WHERE s.romaneio_id = r.id "
             "AND s.desfeita_em IS NULL ORDER BY s.id DESC LIMIT 1)" if _tem(conn, "romaneio_saidas") else "NULL")
    retorno = ("(SELECT substr(retornou_em, 1, 10) FROM romaneio_retornos t WHERE t.romaneio_id = r.id "
               "AND t.desfeita_em IS NULL ORDER BY t.id DESC LIMIT 1)" if _tem(conn, "romaneio_retornos") else "NULL")
    linhas = conn.execute(f"""
        SELECT n.nf, r.id, COALESCE({retorno}, {saida}, r.dia) FROM romaneio_notas n
        JOIN romaneios r ON r.id = n.romaneio_id
        WHERE r.cancelado_em IS NULL AND n.nao_entregue_em IS NULL AND UPPER(r.transportadora) = ? AND r.dia >= ?
        ORDER BY r.id""", (NOSSO_CARRO, INICIO_CANHOTOS)).fetchall()
    com, sem = canhotos(conn, pasta), sem_canhoto(conn)
    ultimo = {}
    for nf, rom, desde in linhas:                 # NF entregue de novo em outro romaneio: vale o mais novo
        ultimo[int(nf)] = (int(rom), date.fromisoformat(desde[:10]))
    saida_df = [(nf, rom, desde, dias_uteis(desde, hoje)) for nf, (rom, desde) in ultimo.items()
                if nf not in com and nf not in sem]
    df = pd.DataFrame([x for x in saida_df if x[3] >= dias], columns=colunas)
    return df.sort_values(["Dias", "NF"], ascending=[False, True]).reset_index(drop=True)


# ---------------------------------------------------------------- busca e ficha do romaneio (26/11)
# Usuário (26/11): a logística precisa achar o romaneio pelo número do pedido e abrir na tela, como a ficha do pedido no
# Faturar: motorista, data, notas e pedidos. Só leitura.
def buscar_romaneios(conn, numero, conn_fat=None):
    """Ids dos romaneios (mais novo primeiro, cancelados inclusive) com o pedido OU a NF `numero`.

    O pedido gravado na linha do romaneio vem do vínculo do dia em que ele foi gerado; com `conn_fat` (banco do
    faturamento, só leitura) vale também a NF que o Protheus mostra para o pedido (lida pelo robô)."""
    try:
        n = int(str(numero).strip())
    except ValueError:
        return []
    nfs = {n}
    if conn_fat is not None:
        try:
            nfs |= {nf for nf, p in atualizador.vinculos_protheus(conn_fat).items() if p == n}
        except Exception:   # banco do faturamento fora: só o que está no romaneio
            pass
    marcas = ",".join("?" * len(nfs))
    return [int(r[0]) for r in conn.execute(
        f"""SELECT DISTINCT n.romaneio_id FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
            WHERE n.pedido = ? OR n.nf IN ({marcas}) ORDER BY r.cancelado_em IS NOT NULL, n.romaneio_id DESC""",
        (n, *nfs))]


_DOC_LIDO = {}


_DOC_POR_CAMINHO = {}
DOC_REVER_S = 600     # 15/12: documento do romaneio relido da rede no máximo a cada 10 min


def dados_do_documento(arquivo):
    """Placa/veículo e motorista escritos no .docx do romaneio (26/11, usuário: "não tem o nome do motorista").

    O da transportadora não fica no banco (dado pessoal: só no documento, decisão de 12/11), então é LIDO do documento
    na hora de mostrar, nada é gravado. CPF não é lido. Linha em branco ("____") = vazio. Lido uma vez por versão do
    arquivo (data de modificação na chave). Documento fora do alcance (rede) = vazio."""
    import time
    vazio = {"placa": "", "motorista": ""}
    # 15/12 (rede lenta: a lista do Saídas do dia conferia a data de cada documento na rede a cada abertura): o que foi
    # lido de um caminho vale por DOC_REVER_S sem ir à rede.
    recente = _DOC_POR_CAMINHO.get(str(arquivo))
    if recente and time.monotonic() - recente[0] < DOC_REVER_S:
        return recente[1]
    try:
        caminho = Path(str(arquivo))
        chave = (str(caminho), caminho.stat().st_mtime)
    except (OSError, TypeError, ValueError):
        _DOC_POR_CAMINHO[str(arquivo)] = (time.monotonic(), vazio)
        return vazio
    if chave not in _DOC_LIDO:
        achado = dict(vazio)
        try:
            from docx import Document
            for par in Document(str(caminho)).paragraphs:
                texto = par.text.replace("\xa0", " ").strip()
                for rotulo, campo in (("Placa do carro:", "placa"), ("Veículo:", "placa"), ("Motorista:", "motorista")):
                    if texto.startswith(rotulo):
                        achado[campo] = texto[len(rotulo):].replace("_", "").strip()
        except Exception:
            pass
        _DOC_LIDO[chave] = achado
    _DOC_POR_CAMINHO[str(arquivo)] = (time.monotonic(), _DOC_LIDO[chave])
    return _DOC_LIDO[chave]


def motorista_e_veiculo(conn, romaneio_id, arquivo=None, veiculo_id=None, motorista_id=None):
    """(motorista, veículo/placa): do cadastro (nosso carro) ou lidos do documento (transportadora)."""
    if arquivo is None:
        r = conn.execute("SELECT arquivo, veiculo_id, motorista_id FROM romaneios WHERE id = ?",
                         (int(romaneio_id),)).fetchone()
        if r is None:
            return "", ""
        arquivo, veiculo_id, motorista_id = r
    v = conn.execute("SELECT nome, placa FROM veiculos WHERE id = ?", (veiculo_id,)).fetchone() if veiculo_id else None
    m = conn.execute("SELECT nome FROM motoristas WHERE id = ?", (motorista_id,)).fetchone() if motorista_id else None
    doc = dados_do_documento(arquivo) if (v is None or m is None) else {}
    return (m[0] if m else doc.get("motorista", "")), (texto_veiculo(v[0], v[1]) if v else doc.get("placa", ""))


def ficha(conn, romaneio_id, conn_fat=None):
    """Tudo de um romaneio para mostrar na tela: cabeçalho (dict) e notas (DataFrame com pedido, destinatário,
    cidade, volumes, entregue e canhoto). Placa/motorista da transportadora não são guardados (dado pessoal: ficam só
    no documento); do nosso carro vêm do cadastro."""
    r = conn.execute(
        """SELECT id, transportadora, codigo, dia, arquivo, destino, total_volumes, criado_em, criado_por,
                  cancelado_em, motivo_cancelamento, veiculo_id, motorista_id FROM romaneios WHERE id = ?""",
        (int(romaneio_id),)).fetchone()
    if r is None:
        return None, pd.DataFrame()
    cab = dict(zip(["id", "transportadora", "codigo", "dia", "arquivo", "destino", "total_volumes", "criado_em",
                    "criado_por", "cancelado_em", "motivo_cancelamento", "veiculo_id", "motorista_id"], r))
    cab["motorista"], cab["veiculo"] = motorista_e_veiculo(conn, romaneio_id, cab["arquivo"], cab["veiculo_id"],
                                                           cab["motorista_id"])
    s = saida_atual(conn, romaneio_id)
    cab["saiu_em"] = s["saiu_em"] if s else None
    cab["saida_por"] = s["registrado_por"] if s else ""
    t = retorno_atual(conn, romaneio_id)
    cab["retornou_em"] = (t or {}).get("retornou_em")
    notas = notas_do_romaneio(conn, romaneio_id)
    notas["destinatario"] = ""
    notas["cidade"] = ""
    if conn_fat is not None and not notas.empty:
        try:
            nums = [int(x) for x in notas["nf"]]
            dest = pd.read_sql_query(
                f"SELECT numero, destinatario, cidade_dest, uf_dest FROM v_frete_nf WHERE numero IN "
                f"({','.join('?' * len(nums))})", conn_fat, params=nums).drop_duplicates("numero")
            d = {int(x.numero): x for x in dest.itertuples()}
            notas["destinatario"] = [d[int(x)].destinatario if int(x) in d else "" for x in notas["nf"]]
            notas["cidade"] = [f"{d[int(x)].cidade_dest}/{d[int(x)].uf_dest}" if int(x) in d else ""
                               for x in notas["nf"]]
        except Exception:   # banco do faturamento fora: a ficha sai sem o destinatário
            pass
    try:
        com = set(canhotos(conn))
    except Exception:
        com = set()
    sem = set(sem_canhoto(conn))
    notas["entrega"] = ["não entregue" + (f" ({mot})" if preenchido(mot) else "") if preenchido(ne) else
                        ("saiu" if cab["saiu_em"] else "aguardando saída")
                        for ne, mot in zip(notas["nao_entregue_em"], notas["motivo_nao_entregue"])]
    notas["canhoto"] = ["tem" if int(x) in com else ("sem canhoto" if int(x) in sem else "falta") for x in notas["nf"]]
    return cab, notas


# ---------------------------------------------------------------- 27/11: lista e NFs sem romaneio (Saídas do dia)
def eh_nosso_carro(transportadora):
    """Filtro "nosso carro" x "transportadoras" (27/11). Correios e retirada contam como nosso lado? Não: só o NOSSO
    CARRO é nosso carro; todo o resto (transportadoras e Correios) entra em "transportadoras"."""
    return str(transportadora or "").strip().upper() == NOSSO_CARRO


def resumo_canhotos_romaneios(conn, ids):
    """{romaneio_id: (com canhoto, NFs entregáveis)} para a coluna "Canhotos" da lista."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    com = set(canhotos(conn))
    r = {}
    for rid, nf, ne in conn.execute(
            f"SELECT romaneio_id, nf, nao_entregue_em FROM romaneio_notas WHERE romaneio_id IN ({','.join('?' * len(ids))})",
            ids):
        tem, tot = r.get(rid, (0, 0))
        if ne is None:
            r[rid] = (tem + (int(nf) in com), tot + 1)
        else:
            r.setdefault(rid, (tem, tot))
    return r


def nfs_sem_romaneio(conn_fat, conn_cot, desde, ate, mapa=None):
    """27/11 (usuário): NFs do período que não estão em romaneio ativo (inclusive as marcadas como retirada), com a
    situação do canhoto. Base: `notas_disponiveis` (vendas, transferências e bonificações) + as retiradas."""
    base = notas_disponiveis(conn_fat, conn_cot, desde, ate, mapa)
    ret = nfs_retiradas(conn_cot)
    if ret:
        frete = atualizador.ler_frete_nf(conn_fat)
        r = frete[(frete["status"] == "AUTORIZADA") & frete["numero"].astype(int).isin(ret)
                  & frete["data"].str.slice(0, 10).between(desde.isoformat(), ate.isoformat())]
        if not r.empty:
            extra = pd.DataFrame({"NF": r["numero"].astype(int), "DATA": pd.to_datetime(r["data"].str.slice(0, 10)),
                                  "TRANSPORTADORA": "RETIRADA", "DESTINATARIO": r["destinatario"].fillna("").str.upper(),
                                  "VOLUMES": pd.to_numeric(r["volumes"], errors="coerce").astype("Int64")})
            base = pd.concat([base, extra], ignore_index=True)
    colunas = ["NF", "DATA", "TRANSPORTADORA", "DESTINATARIO", "VOLUMES", "PEDIDO", "CANHOTO"]
    if base.empty:
        return pd.DataFrame(columns=colunas)
    com, sem = set(canhotos(conn_cot)), sem_canhoto(conn_cot)
    base["CANHOTO"] = ["tem" if int(n) in com else ("sem canhoto" if int(n) in sem else "falta") for n in base["NF"]]
    if "PEDIDO" not in base:
        base["PEDIDO"] = pd.NA
    return base.sort_values(["DATA", "NF"]).reset_index(drop=True)[colunas]
