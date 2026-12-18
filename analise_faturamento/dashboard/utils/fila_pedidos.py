"""Fila de pedidos a baixar do Protheus.

O usuário cola as mensagens do grupo de expedição (WhatsApp); daqui saem os
números de pedido que precisam ter o PDF na pasta PEDIDOS. Um pedido conta como
**baixado** quando existe `pedido_<n>.pdf` (ou `_vN`) na pasta, seja baixado à
mão ou pelo robô. Nada aqui mexe no Protheus.

11/11: o registro antigo da importação (`pedidos_pdf`) só vale quando a pasta
não pôde ser lida. Antes ele valia sempre, e um PDF que saiu da pasta (pedido
361121) continuava "baixado" e o robô não baixava de novo. "Baixar de novo"
(`baixar_de_novo`) volta o pedido para pendente mesmo com PDF na pasta; o robô
salva como `_v2` (nunca sobrescreve) e a marca some quando ele baixa.

Só os campos extraídos (número, ordem, tipo de envio) são guardados: o texto da
mensagem, que tem nomes de pessoas e horários, é descartado.

Os padrões de leitura são os do frete_analytics (`src\\cotacao\\mensagem_grupo.py`),
copiados de propósito: um projeto não importa arquivos internos do outro.
"""

import os
import re
import unicodedata

import pandas as pd

from .db import now_iso

# "PEDIDO: 344956 / ORDEM..." (grupo de expedição) e as mensagens de liberação
# "Pedido B2B liberado: 367824", "Pedido B2B à vista liberado: 342926",
# "Pedido MKT liberado: 359206", "Pedido funcionário liberado:  356118" (09/11).
# O trecho entre "Pedido" e o número (grupo 1) diz o tipo.
RE_PEDIDO = re.compile(r"PEDIDO\b([^\n]{0,40}?)[:\s]\s*(\d{4,9})\b", re.I)
TIPOS_LIBERACAO = [("B2B A VISTA", "B2B À VISTA"), ("B2B", "B2B"), ("MKT", "MARKETING"),
                   ("MARKETING", "MARKETING"), ("FUNCIONARIO", "FUNCIONARIO"),
                   # 17/11: "Pedido influencer liberado:" e "Pedido BE liberado:" (BE = Bazar Estrela
                   # Fernando, confirmado pelo usuário em 17/11)
                   ("INFLUENC", "INFLUENCER"), ("BE", "BAZAR ESTRELA"),
                   # 11/12 (usuário): "Pedido Panorama liberado:" e "Pedido Atacamax liberado:" (sem acento: ATACAMAX)
                   ("PANORAMA", "PANORAMA"), ("ATACAMAX", "ATACAMAX")]
# Lista de pedidos depois do primeiro (17/11, pedido do usuário): "liberado: 126154, 126164,
# 127249" ou um número por linha. Só número (4 a 9 dígitos) separado por vírgula, ponto e
# vírgula, "e" ou quebra de linha (5+ dígitos: um "2026" solto não vira pedido), e o número tem que terminar a linha ou vir antes de outro
# separador: "PEDIDO: 353693 / ORDEM..." e "49 CXS" não viram pedido.
RE_MAIS_UM = re.compile(r"[ \t]*(?:,|;|\be\b|\r?\n)[ \t]*(\d{5,9})[ \t]*(?=,|;|\be\b|\r?\n|$)", re.I)
RE_ORDEM = re.compile(r"ORDEM\s*:?\s*(\d+)", re.I)
RE_ARQUIVO_PEDIDO = re.compile(r"^pedido_(\d+)(?:_v\d+)?\.pdf$", re.I)
TIPOS = {
    "NOSSO CARRO": "NOSSO CARRO",
    "TRANSPORTADORA": "TRANSPORTADORA",
    "MKT": "MARKETING",
    "MARKETING": "MARKETING",
    "FUNCIONARIO": "FUNCIONARIO",
}


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def extrair_pedidos(texto):
    """Lê uma ou várias mensagens coladas e devolve [{numero, ordem, tipo_envio}].

    Cada ocorrência de "PEDIDO <n>" abre um bloco que vai até o próximo pedido;
    ordem e tipo de envio são procurados dentro do bloco. Pedido repetido no
    texto aparece uma vez só.
    """
    original = unicodedata.normalize("NFC", texto or "")
    texto = _sem_acento(original)
    # 02/12: a observação sai do texto ORIGINAL (com acento); sem acento só serve se o tamanho for o mesmo
    original = original if len(original) == len(texto) else texto
    # 02/12: "(complemento do pedido 411380, ...)" é observação, não outro pedido liberado: o que está entre parênteses
    # some da busca (troca por espaços, as posições continuam as mesmas do texto original)
    texto = _sem_parenteses(texto)
    achados = list(RE_PEDIDO.finditer(texto))
    resultado = {}
    for i, m in enumerate(achados):
        fim = achados[i + 1].start() if i + 1 < len(achados) else len(texto)
        bloco = texto[m.start():fim]
        numero = int(m.group(2))
        ordem = RE_ORDEM.search(bloco)
        tipo = None
        for linha in bloco.splitlines():
            chave = linha.upper().strip(" .:-*_")
            if chave in TIPOS:
                tipo = TIPOS[chave]
                break
        if tipo is None:                          # "Pedido B2B à vista liberado: ..."
            descricao = m.group(1).upper()
            tipo = next((t for chave, t in TIPOS_LIBERACAO if re.search(rf"\b{chave}", descricao)), None)
        numeros = [numero]
        pos = m.end()
        while (seguinte := RE_MAIS_UM.match(texto, pos)) and (not achados[i + 1:] or seguinte.end() <= fim):
            numeros.append(int(seguinte.group(1)))
            pos = seguinte.end()
        obs = observacao_da_linha(original, pos, fim)
        for n in numeros:
            if n not in resultado:
                resultado[n] = {"numero": n, "ordem": (ordem.group(1) if ordem else None) if n == numero else None,
                                "tipo_envio": tipo,
                                # 17/11: a palavra "influencer" no bloco do pedido marca o pedido
                                "influencer": "INFLUENC" in bloco.upper(),
                                # 02/12: "(Obs faturamento: Cliente Suframa)", "(faturar só dia 07/12)"...
                                "observacao": obs}
    return list(resultado.values())


def _sem_parenteses(texto):
    """Troca por espaço tudo o que está entre parênteses (inclusive eles), sem mudar o tamanho do texto."""
    saida, nivel = [], 0
    for c in texto:
        if c == "(":
            nivel += 1
        if nivel and c != "\n":
            saida.append(" ")
        else:
            saida.append(c)
        if c == ")" and nivel:
            nivel -= 1
    return "".join(saida)


def observacao_da_linha(texto, pos, fim):
    """02/12 (usuário): o que vem depois do(s) número(s) na mesma linha da liberação é observação para o faturamento, ex.
    "Pedido B2B liberado: 412344 (Obs faturamento: Cliente Suframa)" -> "Obs faturamento: Cliente Suframa". Se a linha
    acabar no número e a de baixo começar com "(", vale a de baixo. Parênteses de fora saem; vazio = None."""
    resto = texto[pos:fim]
    linha, _, depois = resto.partition("\n")
    linha = linha.strip(" \t-–:.,;")
    if not linha:
        seguinte = depois.lstrip("\r\n").split("\n", 1)[0].strip()
        linha = seguinte if seguinte.startswith("(") else ""
    linha = RE_ORDEM.sub(" ", linha).strip(" \t/-–:.,;")      # "PEDIDO: 353693 / ORDEM: 004956" não é observação
    if _sem_acento(linha).upper().strip(" .:-*_") in TIPOS:
        linha = ""
    linha = linha.strip()
    if linha.startswith("(") and linha.endswith(")"):
        linha = linha[1:-1].strip()
    linha = " ".join(linha.split())
    return linha or None


TABELA_OBS = """CREATE TABLE IF NOT EXISTS pedidos_observacoes (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    texto TEXT NOT NULL,
    origem TEXT NOT NULL DEFAULT 'mensagem de liberação',
    registrada_em TEXT NOT NULL,
    desfeita_em TEXT)"""


def _preparar_obs(conn):
    """Tabela das observações (02/12), criada na 1ª vez com backup do banco antes (fora das migrações do db.py de
    propósito: a sessão do Financeiro mexia nelas ao mesmo tempo)."""
    if _tem_tabela(conn, "pedidos_observacoes"):
        return
    # a Fila acabou de gravar nesta mesma conexão: sem o commit, o backup espera para sempre (02/12, pego pela outra sessão)
    conn.commit()
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        import sqlite3
        from datetime import datetime
        from pathlib import Path
        destino = Path(caminho).parent / "backups" / f"faturamento_antes_observacoes_{datetime.now():%Y%m%d_%H%M%S}.db"
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    conn.execute(TABELA_OBS)
    conn.commit()


def registrar_observacoes(conn, pedidos):
    """Guarda a observação de cada pedido colado (a mesma de novo não duplica). Devolve os números com observação nova."""
    com_obs = [p for p in pedidos if p.get("observacao")]
    if not com_obs:
        return []
    _preparar_obs(conn)
    novas = []
    for p in com_obs:
        ja = conn.execute("SELECT 1 FROM pedidos_observacoes WHERE numero = ? AND texto = ? AND desfeita_em IS NULL",
                          (int(p["numero"]), p["observacao"])).fetchone()
        if not ja:
            conn.execute("INSERT INTO pedidos_observacoes (numero, texto, registrada_em) VALUES (?, ?, ?)",
                         (int(p["numero"]), p["observacao"], now_iso()))
            novas.append(int(p["numero"]))
    conn.commit()
    return novas


def observacoes(conn, numeros=None):
    """{pedido: [texto, ...]} das observações valendo (a mais antiga primeiro)."""
    if not _tem_tabela(conn, "pedidos_observacoes"):
        return {}
    filtro, args = "", ()
    if numeros is not None:
        numeros = sorted({int(n) for n in numeros})
        if not numeros:
            return {}
        filtro, args = f" AND numero IN ({','.join('?' * len(numeros))})", tuple(numeros)
    # 16/12: observação marcada como resolvida (utils/observacoes_pedido.py) sai do destaque das listas
    if "resolvida_em" in {c[1] for c in conn.execute("PRAGMA table_info(pedidos_observacoes)")}:
        filtro = " AND resolvida_em IS NULL" + filtro
    r = {}
    for n, txt in conn.execute(f"SELECT numero, texto FROM pedidos_observacoes WHERE desfeita_em IS NULL{filtro} "
                               "ORDER BY id", args):
        r.setdefault(int(n), []).append(txt)
    return r


def desfazer_observacao(conn, numero, texto):
    conn.execute("UPDATE pedidos_observacoes SET desfeita_em = ? WHERE numero = ? AND texto = ? AND desfeita_em IS NULL",
                 (now_iso(), int(numero), texto))
    conn.commit()


def numeros_na_pasta(nomes):
    """Números de pedido com PDF na pasta (nomes `pedido_<n>.pdf` / `_vN`)."""
    return {int(m.group(1)) for n in nomes if (m := RE_ARQUIVO_PEDIDO.match(n))}


def listar_pasta(pasta):
    """Nomes dos arquivos da pasta PEDIDOS, ou None se a rede não responder."""
    try:
        return [e.name for e in os.scandir(pasta) if e.is_file()]
    except OSError:
        return None


def adicionar(conn, pedidos):
    """Põe os pedidos na fila. Devolve {'novos': [...], 'ja_na_fila': [...]}.

    Pedido que estava "ignorado" e é colado de novo volta para a fila.
    """
    novos, ja = [], []
    agora = now_iso()
    for p in pedidos:
        atual = conn.execute("SELECT ignorado FROM fila_pedidos WHERE numero = ?", (p["numero"],)).fetchone()
        if atual is None:
            conn.execute(
                "INSERT INTO fila_pedidos (numero, ordem, tipo_envio, adicionado_em) VALUES (?, ?, ?, ?)",
                (p["numero"], p.get("ordem"), p.get("tipo_envio"), agora),
            )
            novos.append(p["numero"])
        else:
            if atual[0]:
                conn.execute("UPDATE fila_pedidos SET ignorado = 0, ignorado_em = NULL WHERE numero = ?",
                             (p["numero"],))
                novos.append(p["numero"])
            else:
                ja.append(p["numero"])
    observadas = registrar_observacoes(conn, pedidos)      # 02/12
    influencers = [p["numero"] for p in pedidos if p.get("influencer")]
    if influencers:
        marcar_influencer(conn, influencers, origem="mensagem do grupo")
    # 26/11 (usuário: 330943 ficou encerrado "aguardando nova liberação"): pedido encerrado à mão (sem NF) que é liberado
    # de novo volta a contar. Quem foi "marcado como faturado" (encerrado com NF) não é reaberto.
    reabertos = []
    if _tem_tabela(conn, "pedidos_encerrados"):
        for n in sorted({int(p["numero"]) for p in pedidos}):
            if conn.execute("UPDATE pedidos_encerrados SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL "
                            "AND nf IS NULL", (agora, n)).rowcount:
                reabertos.append(n)
    conn.commit()
    return {"novos": novos, "ja_na_fila": ja, "influencer": influencers, "reabertos": reabertos,
            "observacoes": observadas}


# ---------------------------------------------------------------- influencer (17/11)
def _tem_tabela(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def pedidos_influencer(conn):
    """{numero: {influencer, origem, marcado_em, marcado_por}} dos pedidos marcados (ativos)."""
    if not _tem_tabela(conn, "pedidos_influencer"):
        return {}
    linhas = conn.execute(
        """SELECT numero, influencer, origem, marcado_em, marcado_por FROM pedidos_influencer
           WHERE id IN (SELECT MAX(id) FROM pedidos_influencer WHERE desfeito_em IS NULL GROUP BY numero)
             AND desfeito_em IS NULL""").fetchall()
    return {int(r[0]): {"influencer": r[1], "origem": r[2], "marcado_em": r[3], "marcado_por": r[4]}
            for r in linhas}


def marcar_influencer(conn, numeros, nome="", origem="manual", por=""):
    """Marca pedidos como de influencer. Já marcado: só troca o nome se vier um novo."""
    ja = pedidos_influencer(conn)
    nome = " ".join(str(nome or "").split()).upper()
    feitos = []
    for n in numeros:
        n = int(n)
        if n in ja and (not nome or ja[n]["influencer"] == nome):
            continue
        if n in ja:
            conn.execute("UPDATE pedidos_influencer SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                         (now_iso(), n))
        conn.execute("INSERT INTO pedidos_influencer (numero, influencer, origem, marcado_em, marcado_por) "
                     "VALUES (?, ?, ?, ?, ?)", (n, nome or (ja.get(n) or {}).get("influencer", ""), origem,
                                                now_iso(), por or ""))
        feitos.append(n)
    conn.commit()
    return feitos


def desmarcar_influencer(conn, numero):
    conn.execute("UPDATE pedidos_influencer SET desfeito_em = ? WHERE numero = ? AND desfeito_em IS NULL",
                 (now_iso(), int(numero)))
    conn.commit()


def influencers_com_nf(conn):
    """Pedidos de influencer com a NF (mesmo CNPJ + valor do pedido = valor da NF + data
    da NF a partir da do pedido, NF autorizada da matriz). Sem NF: ainda não faturado ou
    o PDF do pedido não está na pasta."""
    marcados = pedidos_influencer(conn)
    colunas = ["pedido", "influencer", "cliente", "data_pedido", "valor_pedido", "nf", "data_nf", "origem",
               "marcado_em", "marcado_por"]
    if not marcados:
        return pd.DataFrame(columns=colunas)
    marcas = ",".join("?" * len(marcados))
    ped = pd.read_sql_query(
        f"""SELECT numero AS pedido, nome_cliente AS cliente, data AS data_pedido, valor_total AS valor_pedido,
                   cnpj_cliente FROM pedidos_pdf p
            WHERE numero IN ({marcas}) AND erro IS NULL
              AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
        conn, params=list(marcados))
    nfs = pd.read_sql_query(
        """SELECT CAST(numero AS INTEGER) AS nf, substr(data, 1, 10) AS data_nf, documento_destinatario,
                  valor_total FROM notas WHERE status = 'AUTORIZADA' AND substr(chave_nfe, 7, 14) = '11444777000161'""",
        conn)
    linhas = []
    for numero, m in marcados.items():
        p = ped[ped["pedido"] == numero]
        linha = {"pedido": numero, "influencer": m["influencer"], "origem": m["origem"],
                 "marcado_em": m["marcado_em"], "marcado_por": m["marcado_por"],
                 "cliente": None, "data_pedido": None, "valor_pedido": None, "nf": None, "data_nf": None}
        if not p.empty:
            p = p.iloc[0]
            linha.update(cliente=p["cliente"], data_pedido=p["data_pedido"], valor_pedido=p["valor_pedido"])
            if pd.notna(p["valor_pedido"]):
                cand = nfs[(nfs["documento_destinatario"] == p["cnpj_cliente"])
                           & ((nfs["valor_total"] * 100).round() == round(p["valor_pedido"] * 100))
                           & (nfs["data_nf"] >= p["data_pedido"])]
                if len(cand) == 1:
                    linha.update(nf=int(cand.iloc[0]["nf"]), data_nf=cand.iloc[0]["data_nf"])
        linhas.append(linha)
    df = pd.DataFrame(linhas, columns=colunas)
    df["nf"] = df["nf"].astype("Int64")
    return df.sort_values("pedido", ascending=False).reset_index(drop=True)


def ignorar(conn, numeros):
    """Tira da fila sem apagar (ex.: pedido que não precisa de PDF)."""
    agora = now_iso()
    for n in numeros:
        conn.execute("UPDATE fila_pedidos SET ignorado = 1, ignorado_em = ? WHERE numero = ?", (agora, int(n)))
    conn.commit()


def _tem_coluna(conn, tabela, coluna):
    return any(r[1] == coluna for r in conn.execute(f"PRAGMA table_info({tabela})"))


def registrar_tentativa(conn, numero, erro=None):
    """O robô anota cada tentativa (e o erro, se houve) na própria fila.
    Baixou sem erro: a marca de "baixar de novo" some."""
    conn.execute(
        "UPDATE fila_pedidos SET tentativas = tentativas + 1, ultima_tentativa = ?, ultimo_erro = ? "
        "WHERE numero = ?",
        (now_iso(), (erro or None) and str(erro)[:300], int(numero)),
    )
    if erro is None and _tem_coluna(conn, "fila_pedidos", "rebaixar_em"):
        conn.execute("UPDATE fila_pedidos SET rebaixar_em = NULL WHERE numero = ?", (int(numero),))
    conn.commit()


def baixar_de_novo(conn, numeros):
    """Marca os pedidos para o robô baixar outra vez (PDF errado, faltando, etc.).
    Pedido que não estava na fila entra nela. Devolve quantos foram marcados."""
    agora = now_iso()
    for n in numeros:
        n = int(n)
        existe = conn.execute("SELECT 1 FROM fila_pedidos WHERE numero = ?", (n,)).fetchone()
        if existe:
            conn.execute("UPDATE fila_pedidos SET rebaixar_em = ?, ignorado = 0, ignorado_em = NULL, tentativas = 0, "
                         "ultimo_erro = NULL WHERE numero = ?", (agora, n))
        else:
            conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, rebaixar_em) VALUES (?, ?, ?)",
                         (n, agora, agora))
    conn.commit()
    return len(numeros)


def situacao(conn, nomes_pasta=None):
    """Fila com a coluna `situacao`: "baixado", "pendente" ou "ignorado".

    Baixado = PDF na pasta (lista lida agora) ou já registrado pela importação
    em `pedidos_pdf`. `nomes_pasta=None` quando a pasta não pôde ser lida.
    """
    colunas = ["numero", "ordem", "tipo_envio", "adicionado_em", "situacao", "tentativas", "ultimo_erro",
               "de_novo"]
    existe = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fila_pedidos'"
    ).fetchone()
    if not existe:
        return pd.DataFrame(columns=colunas)
    rebaixar = "rebaixar_em" if _tem_coluna(conn, "fila_pedidos", "rebaixar_em") else "NULL AS rebaixar_em"
    fila = pd.read_sql_query(
        f"SELECT numero, ordem, tipo_envio, adicionado_em, ignorado, tentativas, ultimo_erro, {rebaixar} "
        "FROM fila_pedidos ORDER BY adicionado_em DESC, numero DESC",
        conn,
    )
    if nomes_pasta is not None:
        baixados = numeros_na_pasta(nomes_pasta)      # a pasta é quem diz se o PDF está lá
    else:                                             # rede fora: vale o que a importação já registrou
        baixados = set()
        tem_tabela_pdf = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pedidos_pdf'"
        ).fetchone()
        if tem_tabela_pdf:
            baixados = {int(r[0]) for r in conn.execute(
                "SELECT DISTINCT numero FROM pedidos_pdf WHERE numero IS NOT NULL")}
    fila["de_novo"] = fila["rebaixar_em"].notna()

    def _sit(r):
        if r["de_novo"]:
            return "pendente"
        if r["numero"] in baixados:
            return "baixado"
        return "ignorado" if r["ignorado"] else "pendente"

    fila["situacao"] = fila.apply(_sit, axis=1) if not fila.empty else pd.Series(dtype=str)
    return fila[colunas]


def status_robo(caminho, agora=None, tolerancia_min=10):
    """Situação do robô lida do arquivo que ele grava a cada minuto.

    Arquivo ausente ou sem atualização há mais de `tolerancia_min` minutos =
    robô parado (desligado pela página, janela do .bat fechada ou computador desligado).
    """
    import json
    from datetime import datetime, timedelta

    agora = agora or datetime.now()
    parado = {"estado": "parado", "mensagem": "Robô não está rodando.", "atualizado_em": None}
    try:
        dados = json.loads(open(caminho, encoding="utf-8").read())
        dados["atualizado_em"] = datetime.fromisoformat(dados["atualizado_em"])
    except (OSError, ValueError, KeyError, TypeError):
        return parado
    if agora - dados["atualizado_em"] > timedelta(minutes=tolerancia_min):
        return parado
    return dados


INICIANDO_MIN = 2   # depois de clicar "Ligar o robô", o botão fica travado por este tempo


def robo_iniciando(caminho_sinal, agora=None):
    """True se alguém clicou "Ligar o robô" há menos de INICIANDO_MIN minutos.

    Evita abrir duas janelas do robô enquanto ele ainda não gravou o primeiro status.
    """
    from datetime import datetime, timedelta

    agora = agora or datetime.now()
    try:
        quando = datetime.fromisoformat(open(caminho_sinal, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        return False
    return agora - quando < timedelta(minutes=INICIANDO_MIN)


def robo_rodando():
    """Há um processo do robô (python ... scripts.robo_pedidos) rodando nesta máquina?

    Consulta o Windows (leva ~1 s), por isso só é chamada no clique. None = não deu para saber.
    """
    import subprocess

    comando = ("(Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
               "Where-Object { $_.CommandLine -like '*scripts.robo_pedidos*' } | Measure-Object).Count")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", comando], capture_output=True,
                           text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(r.stdout.strip()) > 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def ligar_robo(projeto, caminho_sinal, abrir=None):
    """Botão "Ligar o robô": inicia o robô SEM janela do CMD (pythonw), pedido do usuário em 17/11.

    O Chrome do robô continua aparecendo (é nele que a pessoa faz o login). Para parar:
    botão "Desligar o robô" (`desligar_robo`). O painel só inicia o programa: quem mexe no
    Chrome continua sendo o robô. `abrir` existe para os testes.
    """
    import subprocess
    from datetime import datetime
    from pathlib import Path

    import os

    if os.environ.get("CR_DEMO") == "1":
        # Portfólio: o robô entra no ERP da empresa (Protheus); na demonstração não há ERP para ele abrir.
        raise PermissionError("modo demonstração: o robô de pedidos não é ligado (ele precisa do ERP da empresa).")
    if os.environ.get("CR_HOMOLOGACAO") == "1":
        # 23/11: na homologação o robô não liga (mexeria no Protheus e na pasta PEDIDOS de verdade)
        raise PermissionError("na homologação o robô de pedidos não é ligado (teste o robô com --simular).")
    projeto = Path(projeto)
    pythonw = projeto / "venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        raise FileNotFoundError(f"Não achei {pythonw}.")
    if abrir is None:
        def abrir(args, cwd):
            # "start" faz o robô nascer de um cmd que termina na hora: ele não fica "filho" do
            # painel (se o portal reiniciar o painel, o robô continua). Nada aparece na tela:
            # o cmd roda com CREATE_NO_WINDOW e o pythonw não tem console.
            subprocess.Popen(args, cwd=cwd, close_fds=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    abrir(["cmd.exe", "/c", "start", "", str(pythonw), "-m", "scripts.robo_pedidos"], str(projeto))
    with open(caminho_sinal, "w", encoding="utf-8") as f:
        f.write(datetime.now().isoformat(timespec="seconds"))


def desligar_robo(caminho_parar):
    """Botão "Desligar o robô": deixa o sinal; o robô vê em até 5 s e termina sozinho.

    O Chrome do robô fica aberto (ligar de novo aproveita o login, se a sessão não caiu).
    """
    from datetime import datetime

    with open(caminho_parar, "w", encoding="utf-8") as f:
        f.write(datetime.now().isoformat(timespec="seconds"))


def pedir_baixar_agora(caminho_sinal):
    """Botão "Baixar pedidos agora": deixa o sinal para o robô (ele vê em até 5 s)."""
    from datetime import datetime

    with open(caminho_sinal, "w", encoding="utf-8") as f:
        f.write(datetime.now().isoformat(timespec="seconds"))


PROBLEMA, AGUARDANDO = "problema", "aguardando"


def conferir_downloads(conn, nomes_pasta, desde=None, max_tentativas=3):
    """Conferência dos downloads (17/11, pedido do usuário: "validar se todos os pedidos foram
    realmente baixados"). Para cada pedido da fila (não ignorado, colado a partir de `desde`):

    - sem PDF na pasta: "robô desistiu" (chegou ao limite de tentativas) ou "erro na última
      tentativa" = PROBLEMA; ainda sem tentativa = AGUARDANDO;
    - com PDF: a versão mais nova (_v2, _v3...) tem de ter sido lida pela importação, sem erro e
      com o valor total. Erro ou sem valor = PROBLEMA (PDF cortado ou ilegível: baixar de novo);
      ainda não lido = AGUARDANDO (a importação lê a cada 5 min).

    Devolve só os que não estão ok (vazio = tudo conferido). `nomes_pasta=None` (rede fora) = vazio:
    sem a lista da pasta não dá para conferir.
    """
    colunas = ["numero", "adicionado_em", "gravidade", "problema", "arquivo"]
    if nomes_pasta is None:
        return pd.DataFrame(columns=colunas)
    df = situacao(conn, nomes_pasta)
    df = df[df["situacao"] != "ignorado"]
    if desde is not None:
        df = df[pd.to_datetime(df["adicionado_em"], errors="coerce") >= pd.Timestamp(desde)]
    versoes = {}
    for nome in nomes_pasta:
        m = re.match(r"^pedido_(\d+)(?:_v(\d+))?\.pdf$", nome, re.I)
        if m:
            n, v = int(m.group(1)), int(m.group(2) or 1)
            if v >= versoes.get(n, (0, ""))[0]:
                versoes[n] = (v, nome)
    lidos = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pedidos_pdf'").fetchone():
        lidos = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT arquivo, valor_total, erro FROM pedidos_pdf")}
    linhas = []
    for r in df.itertuples(index=False):
        numero = int(r.numero)
        tent = int(r.tentativas or 0)
        if r.situacao == "pendente":
            arquivo = ""
            if tent >= max_tentativas:
                g, p = PROBLEMA, f"não baixado: o robô desistiu depois de {tent} tentativas ({r.ultimo_erro or 'sem erro anotado'})"
            elif tent and r.ultimo_erro:
                g, p = PROBLEMA, f"não baixado: erro na última tentativa ({r.ultimo_erro})"
            else:
                g, p = AGUARDANDO, "aguardando o robô baixar" + (" de novo" if r.de_novo else "")
        else:
            arquivo = versoes.get(numero, (0, ""))[1]
            if arquivo not in lidos:
                g, p = AGUARDANDO, "PDF na pasta, aguardando a importação ler (a cada 5 min)"
            elif lidos[arquivo][1]:
                g, p = PROBLEMA, f"PDF não pôde ser lido ({lidos[arquivo][1]}): baixar de novo"
            elif lidos[arquivo][0] is None:
                g, p = PROBLEMA, "PDF sem o valor total (cortado ou incompleto?): baixar de novo"
            else:
                continue
        linhas.append({"numero": numero, "adicionado_em": r.adicionado_em, "gravidade": g,
                       "problema": p, "arquivo": arquivo})
    return pd.DataFrame(linhas, columns=colunas)


def pendentes(conn, nomes_pasta=None):
    """Números de pedido que ainda precisam ser baixados (para o robô)."""
    df = situacao(conn, nomes_pasta)
    return sorted(int(n) for n in df.loc[df["situacao"] == "pendente", "numero"])
