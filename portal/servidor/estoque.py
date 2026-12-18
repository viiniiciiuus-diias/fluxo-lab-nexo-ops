"""Mapa do estoque (26/11): lê a planilha de estoque e guarda as edições do gerenciador do estoque.

Ideia: a planilha é a BASE e nunca é alterada pelo sistema. As edições feitas no mapa (pelo PC ou pelo
celular) ficam no banco estoque.db, uma linha por mudança, com quem, quando e a quantidade antes e depois.
O estado atual = planilha + edições ainda "abertas", aplicadas em ordem.

Cada edição é guardada como um VALOR FINAL ("este item nesta posição passa a ter 120"), nunca como "+10":
assim, se a mesma edição for aplicada duas vezes, o resultado não muda. Quando a planilha é atualizada
com o Excel exportado (botão "Baixar Excel atualizado"), o administrador encerra as edições abertas
(ficam no histórico, mas deixam de ser aplicadas por cima da planilha).

Se a planilha mudar uma posição que tem edição aberta (alguém atualizou a planilha à mão), a edição continua
valendo e a posição aparece em "Conferir": a quantidade que a planilha tinha antes da edição não bate mais.
"""
from __future__ import annotations

import io
import re
import shutil
import sqlite3
import tempfile
import threading
import unicodedata
from datetime import date, datetime
from pathlib import Path

from . import config

RUAS, PREDIOS, NIVEIS = 6, 32, 5           # conferido na planilha em 26/11: 6 x 32 x 5 = 960 posições
MAX_QTDE = 1_000_000

# Colunas da aba Base (cabeçalho na linha 2) -> nome interno
COLUNAS = {"Rua": "rua", "Prédio": "predio", "Nível": "nivel", "Qtde": "qtde", "Categoria": "categoria",
           "Código Barras": "codigo_barras", "Produto": "produto", "Sabor/Cor": "sabor", "Validade": "validade",
           "LOTE": "lote", "Marca": "marca", "CD": "cd", "ID": "id_produto", "Fornecedor": "fornecedor",
           "Status": "status"}
COLUNAS_CATALOGO = {"ID NOVO": "id_produto", "CODIGO DE BARRAS": "codigo_barras", "DESCRIÇÃO": "produto",
                    "SABOR/COR": "sabor", "FABRICANTE": "marca", "CATEGORIA": "categoria"}

ESQUEMA = """
CREATE TABLE ajustes (
    id INTEGER PRIMARY KEY,
    operacao INTEGER NOT NULL,          -- agrupa as linhas de uma mesma ação (mover = saída + entrada)
    tipo TEXT NOT NULL,                 -- quantidade | tirar | sair | colocar | mover_saida | mover_entrada
    quando TEXT NOT NULL,
    usuario TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    rua INTEGER NOT NULL, predio INTEGER NOT NULL, nivel INTEGER NOT NULL,
    chave TEXT NOT NULL,                -- identifica o item: ID|produto|sabor|lote
    produto TEXT NOT NULL, sabor TEXT NOT NULL DEFAULT '', marca TEXT NOT NULL DEFAULT '',
    categoria TEXT NOT NULL DEFAULT '', id_produto TEXT NOT NULL DEFAULT '', lote TEXT NOT NULL DEFAULT '',
    validade TEXT, codigo_barras TEXT NOT NULL DEFAULT '',
    qtde_antes INTEGER,                 -- NULL = o item não estava na posição
    qtde_depois INTEGER,                -- NULL = o item saiu da posição
    obs TEXT NOT NULL DEFAULT '',
    encerrado_em TEXT, encerrado_por TEXT
);
CREATE INDEX ix_ajustes_abertos ON ajustes(encerrado_em, id);
CREATE TABLE recontagens (
    id INTEGER PRIMARY KEY,
    rua INTEGER NOT NULL, predio INTEGER NOT NULL, nivel INTEGER NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    marcado_em TEXT NOT NULL, marcado_por TEXT NOT NULL,
    resolvido_em TEXT, resolvido_por TEXT, resultado TEXT
);
"""
VERSAO = 2
# v2 (17/12, usuário): entrada por caixas ("12 caixas x 24 unidades") e proteção contra lançamento repetido.
#   caixas, unid_caixa: como a entrada foi digitada (NULL = em unidades, avulsa). O saldo continua em unidades.
#   envio: código único de cada formulário aberto; o mesmo código de novo (clique duplo, internet que caiu e a pessoa
#   tentou outra vez) não lança de novo. Backup do banco antes da mudança, em data\backups\estoque_antes_v2_<data>.db.
MIGRACAO_V2 = """
ALTER TABLE ajustes ADD COLUMN caixas INTEGER;
ALTER TABLE ajustes ADD COLUMN unid_caixa INTEGER;
ALTER TABLE ajustes ADD COLUMN envio TEXT;
CREATE INDEX ix_ajustes_envio ON ajustes(envio)
"""


class ErroEstoque(ValueError):
    """Pedido inválido (mostrado para a pessoa)."""


def agora():
    return datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ banco
def conectar(caminho=None):
    caminho = Path(caminho or config.ESTOQUE_BANCO)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    versao = conn.execute("PRAGMA user_version").fetchone()[0]
    if versao < VERSAO:
        if versao >= 1:     # banco com dados: cópia antes de mudar a estrutura
            pasta = caminho.parent / "backups"
            pasta.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(pasta / f"estoque_antes_v{VERSAO}_{datetime.now():%Y%m%d_%H%M%S}.db")
            conn.backup(copia)
            copia.close()
        conn.execute("BEGIN IMMEDIATE")
        try:
            versao = conn.execute("PRAGMA user_version").fetchone()[0]
            if versao < 1:
                for comando in ESQUEMA.split(";"):
                    if comando.strip():
                        conn.execute(comando)
            if versao < 2:
                colunas = {l[1] for l in conn.execute("PRAGMA table_info(ajustes)")}
                for comando in MIGRACAO_V2.split(";"):
                    nome = comando.split("COLUMN")[-1].split()[0] if "COLUMN" in comando else None
                    if comando.strip() and (nome is None or nome not in colunas):
                        conn.execute(comando)
            conn.execute(f"PRAGMA user_version = {VERSAO}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return conn


# --------------------------------------------------------------- planilha
def _texto(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _inteiro(v):
    t = _texto(v).replace(",", ".")
    if not t:
        return None
    try:
        return int(float(t))
    except ValueError:
        return None


def _validade(v):
    """(data ISO ou None, aviso ou None). Aceita data do Excel e texto como '06/28' ou '06./28'."""
    if isinstance(v, (datetime, date)):
        if v.year < 2000:
            return None, f"validade com ano {v.year}"
        return (v.date() if isinstance(v, datetime) else v).isoformat(), None
    t = _texto(v)
    if not t:
        return None, None
    m = re.fullmatch(r"(\d{1,2})\D+(\d{2}|\d{4})", t)
    if m:
        mes, ano = int(m.group(1)), int(m.group(2))
        ano += 2000 if ano < 100 else 0
        if 1 <= mes <= 12:
            return date(ano, mes, 1).isoformat(), f"validade em texto '{t}' lida como {mes:02d}/{ano}"
    return None, f"validade ilegível '{t}'"


def chave_item(id_produto, produto, sabor, lote) -> str:
    return "|".join(_normal(x) for x in (id_produto, produto, sabor, lote))


def _normal(s) -> str:
    s = unicodedata.normalize("NFKC", _texto(s)).upper()
    return re.sub(r"\s+", " ", s)


def _linhas(aba, linha_cabecalho, colunas):
    """Lê uma aba como dicionários, achando as colunas pelo nome do cabeçalho."""
    indice = {}
    for i, linha in enumerate(aba.iter_rows(values_only=True), start=1):
        if i < linha_cabecalho:
            continue
        if i == linha_cabecalho:
            indice = {colunas[_texto(v)]: j for j, v in enumerate(linha) if _texto(v) in colunas}
            faltam = set(colunas.values()) - set(indice)
            if faltam:
                raise ErroEstoque(f"Planilha: faltam as colunas {', '.join(sorted(faltam))} na aba {aba.title}.")
            continue
        yield i, {nome: (linha[j] if j < len(linha) else None) for nome, j in indice.items()}


def ler_planilha(caminho: Path) -> dict:
    """Lê a aba Base (posições) e a aba PRODUTOS 2.0 (catálogo). Só leitura: lê uma cópia."""
    import openpyxl  # só aqui: o resto do portal não precisa dele
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / ("estoque" + caminho.suffix.lower())
        shutil.copy2(caminho, copia)   # o Excel trava o arquivo aberto; a cópia sempre pode ser lida
        wb = openpyxl.load_workbook(copia, read_only=True, data_only=True, keep_links=False)
        try:
            itens, avisos, em_branco = [], [], 0
            for n_linha, r in _linhas(wb["Base"], 2, COLUNAS):
                rua, predio, nivel = _inteiro(r["rua"]), _inteiro(r["predio"]), _inteiro(r["nivel"])
                produto = _texto(r["produto"])
                if rua is None and predio is None and nivel is None:
                    if produto:
                        avisos.append({"linha": n_linha, "msg": f"produto '{produto}' sem endereço"})
                    else:
                        em_branco += 1
                    continue
                if not (rua and predio and nivel) or rua > RUAS or predio > PREDIOS or nivel > NIVEIS:
                    avisos.append({"linha": n_linha, "msg": f"endereço inválido rua={rua} prédio={predio} nível={nivel}"})
                    continue
                if not produto:
                    continue          # posição listada sem produto = vazia
                validade, aviso = _validade(r["validade"])
                if aviso:
                    avisos.append({"linha": n_linha, "msg": f"{produto}: {aviso}"})
                qtde = _inteiro(r["qtde"])
                if qtde is None:
                    avisos.append({"linha": n_linha, "msg": f"{produto}: quantidade vazia ou não numérica"})
                item = {"rua": rua, "predio": predio, "nivel": nivel, "produto": produto,
                        "sabor": _texto(r["sabor"]), "marca": _texto(r["marca"]), "categoria": _texto(r["categoria"]),
                        "id_produto": _texto(r["id_produto"]), "lote": _texto(r["lote"]), "validade": validade,
                        "codigo_barras": _texto(r["codigo_barras"]), "fornecedor": _texto(r["fornecedor"]),
                        "status": _texto(r["status"]), "qtde": qtde}
                item["chave"] = chave_item(item["id_produto"], produto, item["sabor"], item["lote"])
                itens.append(item)
            catalogo = []
            if "PRODUTOS 2.0" in wb.sheetnames:
                vistos = set()
                for _n, r in _linhas(wb["PRODUTOS 2.0"], 2, COLUNAS_CATALOGO):
                    p = {k: _texto(v) for k, v in r.items()}
                    if p["produto"] and (p["id_produto"], p["produto"], p["sabor"]) not in vistos:
                        vistos.add((p["id_produto"], p["produto"], p["sabor"]))
                        catalogo.append(p)
        finally:
            wb.close()
    return {"itens": itens, "catalogo": catalogo, "avisos": avisos, "linhas_em_branco": em_branco}


_cache = {"marca": None, "dados": None}
_trava = threading.Lock()


def planilha(caminho=None) -> dict:
    """Planilha lida, guardada em memória até o arquivo mudar (data e tamanho)."""
    caminho = Path(caminho or config.ESTOQUE_PLANILHA)
    if not caminho.exists():
        raise ErroEstoque(f"Planilha de estoque não encontrada: {caminho}")
    st = caminho.stat()
    marca = (str(caminho), st.st_mtime_ns, st.st_size)
    with _trava:
        if _cache["marca"] != marca:
            dados = ler_planilha(caminho)
            dados["arquivo"] = caminho.name
            dados["modificada_em"] = datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")
            _cache.update(marca=marca, dados=dados)
        return _cache["dados"]


# ----------------------------------------------------------------- estado
def _pos_valida(rua, predio, nivel):
    if not (1 <= rua <= RUAS and 1 <= predio <= PREDIOS and 1 <= nivel <= NIVEIS):
        raise ErroEstoque(f"Posição inexistente: rua {rua}, prédio {predio}, nível {nivel}.")


# 30/11 (usuário): o nível 1 é a saída do picking; gira o tempo todo e não é editado no mapa (nem como destino).
NIVEL_PICKING = 1


def _pos_editavel(rua, predio, nivel):
    _pos_valida(rua, predio, nivel)
    if nivel == NIVEL_PICKING:
        raise ErroEstoque("O nível 1 é o picking (saída): não é editado no mapa. Escolha do nível 2 ao 5.")


def estado(conn, base: dict) -> dict:
    """Planilha + edições abertas. Devolve itens atuais, quais posições foram editadas e as que pedem conferência."""
    atual = {}
    for it in base["itens"]:
        k = (it["rua"], it["predio"], it["nivel"], it["chave"])
        if k in atual:      # mesmo item repetido na mesma posição: soma (a planilha às vezes tem duas linhas)
            a = atual[k]
            if a["qtde"] is not None or it["qtde"] is not None:
                a["qtde"] = (a["qtde"] or 0) + (it["qtde"] or 0)
        else:
            atual[k] = dict(it)
    editadas, conferir = set(), {}
    for a in conn.execute("SELECT * FROM ajustes WHERE encerrado_em IS NULL ORDER BY id"):
        k = (a["rua"], a["predio"], a["nivel"], a["chave"])
        tinha = atual[k]["qtde"] if k in atual else None
        presente = k in atual
        if (a["qtde_antes"] is None and presente) or (a["qtde_antes"] is not None and (not presente or tinha != a["qtde_antes"])):
            conferir[f"{a['rua']}-{a['predio']}-{a['nivel']}"] = (
                f"{a['produto']}: a planilha tem {tinha if presente else 'nada'}, "
                f"a edição de {a['usuario']} partiu de {a['qtde_antes'] if a['qtde_antes'] is not None else 'nada'}")
        if a["qtde_depois"] is None:
            atual.pop(k, None)
        else:
            novo = dict(atual.get(k) or {})
            novo.update({c: a[c] for c in ("rua", "predio", "nivel", "chave", "produto", "sabor", "marca", "categoria",
                                           "id_produto", "lote", "validade", "codigo_barras")})
            novo["qtde"] = a["qtde_depois"]
            atual[k] = novo
        editadas.add(f"{a['rua']}-{a['predio']}-{a['nivel']}")
    itens = sorted(atual.values(), key=lambda i: (i["rua"], i["predio"], i["nivel"], i["produto"], i["sabor"]))
    return {"itens": itens, "editadas": sorted(editadas), "conferir": conferir}


def _item_na_posicao(conn, base, rua, predio, nivel, chave):
    for it in estado(conn, base)["itens"]:
        if (it["rua"], it["predio"], it["nivel"], it["chave"]) == (rua, predio, nivel, chave):
            return it
    return None


def _gravar(conn, operacao, tipo, usuario, ip, rua, predio, nivel, item, antes, depois, obs=""):
    conn.execute(
        """INSERT INTO ajustes (operacao, tipo, quando, usuario, ip, rua, predio, nivel, chave, produto, sabor, marca,
               categoria, id_produto, lote, validade, codigo_barras, qtde_antes, qtde_depois, obs)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (operacao, tipo, agora(), usuario, ip, rua, predio, nivel, item["chave"], item["produto"], item.get("sabor", ""),
         item.get("marca", ""), item.get("categoria", ""), item.get("id_produto", ""), item.get("lote", ""),
         item.get("validade"), item.get("codigo_barras", ""), antes, depois, obs[:300]))


def _qtde(valor, minimo=0):
    q = _inteiro(valor)
    if q is None or q < minimo or q > MAX_QTDE:
        raise ErroEstoque(f"Quantidade inválida: informe um número inteiro de {minimo} a {MAX_QTDE:,}.".replace(",", "."))
    return q


def editar(conn, base, usuario, ip, dados) -> str:
    """Aplica uma edição. dados: tipo, rua, predio, nivel, chave e conforme o tipo qtde / destino / produto.

    Devolve um resumo para o registro de acesso. Levanta ErroEstoque se o pedido não faz sentido.
    """
    tipo = dados.get("tipo", "")
    rua, predio, nivel = (_inteiro(dados.get(c)) or 0 for c in ("rua", "predio", "nivel"))
    _pos_editavel(rua, predio, nivel)
    obs = _texto(dados.get("obs"))
    envio = _texto(dados.get("envio"))
    envio = envio if re.fullmatch(r"[A-Za-z0-9-]{8,64}", envio) else None
    caixas = unid = None
    conn.execute("BEGIN IMMEDIATE")
    try:
        if envio:
            ja = conn.execute("SELECT tipo, produto, sabor, rua, predio, nivel, qtde_depois FROM ajustes WHERE envio = ? "
                              "ORDER BY id DESC LIMIT 1", (envio,)).fetchone()
            if ja:      # 17/12: o mesmo formulário chegou de novo (clique duplo, nova tentativa): não lança outra vez
                conn.execute("COMMIT")
                return (f"já estava registrado (nada foi lançado de novo): {ja['produto']} {ja['sabor']} em "
                        f"R{ja['rua']}·P{ja['predio']}·N{ja['nivel']}")
        operacao = conn.execute("SELECT COALESCE(MAX(operacao), 0) + 1 FROM ajustes").fetchone()[0]
        onde = f"R{rua}·P{predio}·N{nivel}"
        if tipo == "colocar":
            id_produto = _texto(dados.get("id_produto")).upper()
            # o mesmo ID aparece em maiúscula e minúscula na planilha: compara sem diferenciar (30/11)
            cat = next((p for p in base["catalogo"] if p["id_produto"] and p["id_produto"].upper() == id_produto), None)
            if cat is None:     # ID que está no estoque mas não no catálogo (etiqueta do produto, "Subir")
                achado = next((i for i in base["itens"] if i["id_produto"].upper() == id_produto), None)
                if achado:
                    cat = {c: achado.get(c, "") for c in ("id_produto", "produto", "sabor", "marca", "categoria",
                                                          "codigo_barras", "fornecedor")}
            if cat is None:
                raise ErroEstoque("Escolha o produto na lista do catálogo (aba PRODUTOS 2.0).")
            if _texto(dados.get("caixas")) or _texto(dados.get("unid_caixa")):
                # 17/12: entrada por caixas. Total = caixas x unidades por caixa (o saldo é sempre em unidades)
                # só dígitos: "2,5" ou "12.0" não viram outro número sem a pessoa perceber
                inteiro = lambda v: int(_texto(v)) if re.fullmatch(r"\d{1,7}", _texto(v)) else None
                caixas = inteiro(dados.get("caixas"))
                unid = inteiro(dados.get("unid_caixa"))
                if not caixas or caixas < 1:
                    raise ErroEstoque("Quantidade de caixas inválida: informe um número inteiro maior que zero.")
                if not unid or unid < 1:
                    raise ErroEstoque("Unidades por caixa inválidas: informe um número inteiro maior que zero.")
                q = _qtde(caixas * unid, minimo=1)
                informado = _texto(dados.get("qtde"))
                if informado and _inteiro(informado) != q:
                    raise ErroEstoque(f"O total não confere: {caixas} caixas x {unid} = {q}, não {informado}.")
            else:
                q = _qtde(dados.get("qtde"), minimo=1)
            validade = _texto(dados.get("validade")) or None
            if validade and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", validade):
                raise ErroEstoque("Validade inválida.")
            item = {**cat, "lote": _texto(dados.get("lote"))[:40], "validade": validade}
            item["chave"] = chave_item(item["id_produto"], item["produto"], item["sabor"], item["lote"])
            existente = _item_na_posicao(conn, base, rua, predio, nivel, item["chave"])
            antes = existente["qtde"] if existente else None
            _gravar(conn, operacao, "colocar", usuario, ip, rua, predio, nivel, item, antes, (antes or 0) + q, obs)
            resumo = (f"colocou {q} de {item['produto']} {item['sabor']} em {onde}"
                      + (f" ({caixas} cx x {unid})" if caixas else "") + f"; saldo {(antes or 0) + q}")
        else:
            chave = _texto(dados.get("chave"))
            item = _item_na_posicao(conn, base, rua, predio, nivel, chave)
            if item is None:
                raise ErroEstoque("Esse item não está mais nessa posição (alguém pode ter mexido). Atualize o mapa.")
            antes = item["qtde"]
            if tipo == "quantidade":
                q = _qtde(dados.get("qtde"))
                if q == antes:
                    raise ErroEstoque("A quantidade é a mesma.")
                _gravar(conn, operacao, "quantidade", usuario, ip, rua, predio, nivel, item, antes, q or None, obs)
                resumo = f"quantidade de {item['produto']} {item['sabor']} em {onde}: {antes} -> {q}"
            elif tipo == "tirar":
                _gravar(conn, operacao, "tirar", usuario, ip, rua, predio, nivel, item, antes, None, obs)
                resumo = f"tirou {item['produto']} {item['sabor']} de {onde} ({antes})"
            elif tipo == "sair":
                # 30/11 (QR do empilhador): sai uma quantidade da posição (vai para o picking/expedição).
                # Saindo tudo (ou mais), o item deixa a posição.
                q = _qtde(dados.get("qtde"), minimo=1)
                if antes is not None and q > antes:
                    raise ErroEstoque(f"Só há {antes} nessa posição.")
                fica = (antes - q) if antes is not None else None
                _gravar(conn, operacao, "sair", usuario, ip, rua, predio, nivel, item, antes, fica or None, obs)
                resumo = f"saiu {q} de {item['produto']} {item['sabor']} de {onde}"
            elif tipo == "mover":
                drua, dpred, dniv = (_inteiro(dados.get(c)) or 0 for c in ("d_rua", "d_predio", "d_nivel"))
                _pos_editavel(drua, dpred, dniv)
                if (drua, dpred, dniv) == (rua, predio, nivel):
                    raise ErroEstoque("A posição de destino é a mesma de origem.")
                total = antes or 0
                q = _qtde(dados.get("qtde") or total, minimo=1)
                if antes is not None and q > total:
                    raise ErroEstoque(f"Só há {total} nessa posição.")
                fica = (total - q) if antes is not None else None
                _gravar(conn, operacao, "mover_saida", usuario, ip, rua, predio, nivel, item, antes, fica or None, obs)
                destino = _item_na_posicao(conn, base, drua, dpred, dniv, chave)
                d_antes = destino["qtde"] if destino else None
                _gravar(conn, operacao, "mover_entrada", usuario, ip, drua, dpred, dniv, item, d_antes,
                        (d_antes or 0) + q, obs)
                resumo = f"moveu {q} de {item['produto']} {item['sabor']} de {onde} para R{drua}·P{dpred}·N{dniv}"
            else:
                raise ErroEstoque("Tipo de edição desconhecido.")
        if envio or caixas:
            conn.execute("UPDATE ajustes SET envio = ?, caixas = ?, unid_caixa = ? WHERE operacao = ?",
                         (envio, caixas, unid, operacao))
        conn.execute("COMMIT")
        return resumo
    except Exception:
        conn.execute("ROLLBACK")
        raise


def marcar_recontagem(conn, usuario, rua, predio, nivel, motivo):
    _pos_editavel(rua, predio, nivel)
    if conn.execute("SELECT 1 FROM recontagens WHERE rua=? AND predio=? AND nivel=? AND resolvido_em IS NULL",
                    (rua, predio, nivel)).fetchone():
        raise ErroEstoque("Essa posição já está marcada para recontar.")
    conn.execute("INSERT INTO recontagens (rua, predio, nivel, motivo, marcado_em, marcado_por) VALUES (?,?,?,?,?,?)",
                 (rua, predio, nivel, _texto(motivo)[:200], agora(), usuario))


def resolver_recontagem(conn, usuario, rid, resultado):
    cur = conn.execute("UPDATE recontagens SET resolvido_em=?, resolvido_por=?, resultado=? "
                       "WHERE id=? AND resolvido_em IS NULL", (agora(), usuario, _texto(resultado)[:200], rid))
    if cur.rowcount != 1:
        raise ErroEstoque("Recontagem não encontrada ou já resolvida.")


def encerrar_ajustes(conn, usuario) -> int:
    """Depois que a planilha foi atualizada com o Excel exportado: as edições deixam de ser aplicadas por cima."""
    cur = conn.execute("UPDATE ajustes SET encerrado_em=?, encerrado_por=? WHERE encerrado_em IS NULL",
                       (agora(), usuario))
    return cur.rowcount


def recontagens_abertas(conn):
    return [dict(r) for r in conn.execute(
        "SELECT id, rua, predio, nivel, motivo, marcado_em, marcado_por FROM recontagens "
        "WHERE resolvido_em IS NULL ORDER BY id")]


def ajustes_abertos(conn, limite=200):
    return [dict(r) for r in conn.execute(
        "SELECT id, operacao, tipo, quando, usuario, rua, predio, nivel, produto, sabor, lote, qtde_antes, qtde_depois, obs, "
        "caixas, unid_caixa "
        "FROM ajustes WHERE encerrado_em IS NULL ORDER BY id DESC LIMIT ?", (limite,))]


def dados_do_mapa(conn, caminho_planilha=None) -> dict:
    base = planilha(caminho_planilha)
    est = estado(conn, base)
    n_abertos = conn.execute("SELECT COUNT(*) FROM ajustes WHERE encerrado_em IS NULL").fetchone()[0]
    campos = ("rua", "predio", "nivel", "chave", "produto", "sabor", "marca", "categoria", "id_produto", "lote",
              "validade", "qtde")
    return {
        "dimensoes": {"ruas": RUAS, "predios": PREDIOS, "niveis": NIVEIS},
        "planilha": base["arquivo"], "planilha_modificada_em": base["modificada_em"],
        "gerado_em": agora(),
        "itens": [{c: it.get(c) for c in campos} for it in est["itens"]],
        "editadas": est["editadas"], "conferir": est["conferir"],
        "recontagens": recontagens_abertas(conn),
        "ajustes": ajustes_abertos(conn), "ajustes_abertos": n_abertos,
        "catalogo": [{"id": p["id_produto"], "nome": f"{p['produto']} · {p['sabor']}".strip(" ·"),
                      "marca": p["marca"]} for p in base["catalogo"] if p["id_produto"]],
        "avisos": base["avisos"], "linhas_em_branco": base["linhas_em_branco"],
        "ultima_caixa": ultima_caixa(conn),
    }


def ultima_caixa(conn) -> dict:
    """17/12: unidades por caixa da última entrada por caixas de cada produto (ID em maiúscula). Não é cadastro:
    a planilha não tem esse dado. A tela só SUGERE o número ("usar 24"); a pessoa toca para usar."""
    saida = {}
    for r in conn.execute("SELECT UPPER(TRIM(id_produto)) AS cod, unid_caixa FROM ajustes "
                          "WHERE unid_caixa IS NOT NULL AND id_produto <> '' ORDER BY ajustes.id"):
        saida[r["cod"]] = r["unid_caixa"]
    return saida


def etiquetas(conn, caminho_planilha=None, tipo="produto", rua=None, filtro="") -> list[dict]:
    """27/11 (logística): etiquetas com QR code para o empilhador abrir o item no celular sem procurar.

    tipo "produto": uma etiqueta por ID de produto que está no estoque agora (planilha + edições), com quantas
    posições e unidades tem. O QR leva ao mapa com ?codigo=<ID>: com uma posição só, abre a edição do item; com
    várias, o celular mostra a lista para escolher. Vai colada no produto/palete e não fica velha se ele mudar de lugar.
    tipo "posicao": uma etiqueta por posição (rua, prédio, nível), para colar na viga da prateleira; o QR leva a
    ?pos=<rua>-<predio>-<nivel>. Nunca fica velha (a posição não muda), mostra o que está lá na hora.
    """
    est = estado(conn, planilha(caminho_planilha))
    termo = _normal(filtro)
    if tipo == "posicao":
        por_pos = {}
        for it in est["itens"]:
            por_pos.setdefault((it["rua"], it["predio"], it["nivel"]), []).append(it)
        saida = []
        for r in range(1, RUAS + 1):
            if rua and r != rua:
                continue
            for p in range(1, PREDIOS + 1):
                for n in range(NIVEL_PICKING + 1, NIVEIS + 1):     # 30/11: o nível 1 (picking) não tem etiqueta
                    itens = por_pos.get((r, p, n), [])
                    texto = " ".join(f"{i['id_produto']} {i['produto']} {i['sabor']}" for i in itens)
                    # endereço: só exato (o CD 234 não pode trazer o 2234); produto: pedaço do texto
                    if termo and termo not in (f"{r}{p}{n}", f"{r}-{p}-{n}") and termo not in _normal(texto):
                        continue
                    saida.append({"rua": r, "predio": p, "nivel": n, "codigo": f"{r}-{p}-{n}",
                                  "titulo": f"R{r} · P{p} · N{n}", "cd": f"{r}{p}{n}",
                                  "itens": len(itens)})
        return saida
    produtos = {}
    for it in est["itens"]:
        cod = it["id_produto"].strip().upper()     # a planilha tem o mesmo ID em maiúscula e minúscula: uma etiqueta só
        if not cod or (rua and it["rua"] != rua):
            continue
        e = produtos.setdefault(cod, {"codigo": cod, "produto": it["produto"], "sabor": it["sabor"],
                                      "marca": it["marca"], "posicoes": set(), "qtde": 0})
        e["posicoes"].add((it["rua"], it["predio"], it["nivel"]))
        e["qtde"] += it["qtde"] or 0
    saida = []
    for e in sorted(produtos.values(), key=lambda e: (e["produto"], e["sabor"], e["codigo"])):
        if termo and termo not in _normal(f"{e['codigo']} {e['produto']} {e['sabor']} {e['marca']}"):
            continue
        e["posicoes"] = len(e["posicoes"])
        saida.append(e)
    return saida


def exportar_excel(conn, caminho_planilha=None) -> bytes:
    """Excel com a aba Base no estado atual (mesmas colunas da planilha) e a lista de edições abertas.

    É um arquivo NOVO para conferir e colar na planilha; a planilha original não é alterada.
    """
    import openpyxl
    from openpyxl.styles import Font
    base = planilha(caminho_planilha)
    est = estado(conn, base)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Base"
    cab = list(COLUNAS)
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True)
    por_pos = {}
    for it in est["itens"]:
        por_pos.setdefault((it["rua"], it["predio"], it["nivel"]), []).append(it)
    for rua in range(1, RUAS + 1):
        for predio in range(1, PREDIOS + 1):
            for nivel in range(1, NIVEIS + 1):
                cd = f"{rua}{predio}{nivel}"
                for it in por_pos.get((rua, predio, nivel)) or [None]:
                    if it is None:        # posição vazia continua listada, como na planilha
                        ws.append([rua, predio, nivel, None, None, None, None, None, None, None, None, int(cd)])
                        continue
                    val = datetime.fromisoformat(it["validade"]) if it.get("validade") else None
                    ws.append([rua, predio, nivel, it["qtde"], it["categoria"], it.get("codigo_barras") or None,
                               it["produto"], it["sabor"], val, it["lote"] or None, it["marca"], int(cd),
                               it["id_produto"] or None, it.get("fornecedor") or None, _inteiro(it.get("status"))])
                    if val:
                        ws.cell(ws.max_row, 9).number_format = "mm/yyyy"
    aj = wb.create_sheet("Edições abertas")
    aj.append(["Quando", "Quem", "Ação", "Rua", "Prédio", "Nível", "Produto", "Sabor", "Lote", "Antes", "Depois", "Obs."])
    for c in aj[1]:
        c.font = Font(bold=True)
    for a in reversed(ajustes_abertos(conn, limite=100_000)):
        aj.append([a["quando"].replace("T", " "), a["usuario"], a["tipo"], a["rua"], a["predio"], a["nivel"],
                   a["produto"], a["sabor"], a["lote"], a["qtde_antes"], a["qtde_depois"], a["obs"]])
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()
