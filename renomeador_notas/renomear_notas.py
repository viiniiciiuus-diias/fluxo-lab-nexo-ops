import fitz
import os
import re
import shutil
import time
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from pathlib import Path

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[1] / "demo_dados" / "rede")

# ============================================================
# CONFIGURAÇÃO
# ============================================================

PASTA = r"C:\TEMP"
LOG = r"C:\TEMP\renomeador.log"
HISTORICO = r"C:\TEMP\historico_boletos.csv"

# {ano} é trocado pelo ano ATUAL a cada uso: as pastas da rede mudam todo ano e
# o renomeador fica aberto por dias (passa da virada do ano sem reiniciar).
# Até 10/11/2026 o ano 2026 estava fixo aqui e quebraria em janeiro.
MODELO_BASE_FATURAMENTO = REDE_DEMO + "/{ano}/FATURAMENTO"
MODELO_BASE_RECEBER = REDE_DEMO + "/{ano}/CONTAS A RECEBER"

# destino -> (base, subpasta)
SUBPASTAS = {
    "TEMP_BKP": (MODELO_BASE_FATURAMENTO, "TEMP BKP"),
    "NOTAS_FITORA": (MODELO_BASE_FATURAMENTO, "NOTAS FITORA"),
    "BOLETOS": (MODELO_BASE_RECEBER, "BOLETOS"),
    "CCE": (MODELO_BASE_FATURAMENTO, "CARTA DE CORREÇÃO"),
    "CNAB": (MODELO_BASE_RECEBER, "ARQUIVOS CNAB"),
    # XML de cancelamento, CC-e e inutilização (lidos pela importação do
    # analise_faturamento, que não registra o mesmo evento duas vezes).
    "EVENTOS": (MODELO_BASE_FATURAMENTO, "XML CANCELADAS E INUTILIZADAS"),
}


def pasta_destino(chave, ano=None):
    base, sub = SUBPASTAS[chave]
    return os.path.join(base.format(ano=ano or datetime.now().year), sub)


class _Destinos(dict):
    """DESTINOS["BOLETOS"] -> pasta do ano atual. Um valor gravado de propósito
    (ex.: nos testes) vale no lugar do calculado."""

    def __missing__(self, chave):
        return pasta_destino(chave)


DESTINOS = _Destinos()

# True  = só registra no log o que faria (não copia nem move nada).
# False = executa as cópias/movimentações de verdade.
DRY_RUN = False

# CNPJs emitentes (Nexo Ops).
CNPJ_MATRIZ = "11.444.777/0001-61"   # fica em PASTA + cópia em TEMP BKP
CNPJ_FILIAL = "11.444.777/0002-42"   # movida para NOTAS FITORA


# ============================================================
# UTILITÁRIOS
# ============================================================

def log(mensagem):

    texto = f"{datetime.now():%d/%m/%Y %H:%M:%S} - {mensagem}"

    try:
        print(texto)

        with open(LOG, "a", encoding="utf-8") as f:
            f.write(texto + "\n")

    except Exception:
        pass


def limpar_nome(nome):
    nome = re.sub(r'[\\/:*?"<>|&]', ' ', nome)
    nome = re.sub(r'\s+', ' ', nome)
    return nome.strip()


def arquivo_ja_processado(nome):

    nome_upper = nome.upper().strip()

    if nome_upper.startswith("NF "):
        return True

    if nome_upper.startswith("XML "):
        return True

    if nome_upper.startswith("CCE "):
        return True

    if nome_upper.startswith(PREFIXOS_EVENTO):
        return True

    if " NF " in nome_upper and nome_upper.endswith("B.PDF"):
        return True

    return False


def arquivo_estavel(caminho, tentativas=5, intervalo=1):
    """True se o tamanho do arquivo parou de mudar (gravação concluída)."""

    anterior = -1

    for _ in range(tentativas):

        try:
            atual = os.path.getsize(caminho)
        except OSError:
            return False

        if atual > 0 and atual == anterior:
            return True

        anterior = atual
        time.sleep(intervalo)

    return False


def transferir(origem, pasta_destino, nome_final, mover, rotulo):
    """
    Copia ou move um arquivo com validação e log detalhado.
    O original só é removido após a confirmação da cópia.
    """

    destino = os.path.join(pasta_destino, nome_final)
    temporario = destino + ".copiando"
    acao = "MOVER" if mover else "COPIAR"

    log(f"{rotulo}: INÍCIO da transferência: {origem} -> {destino}")

    if DRY_RUN:
        log(f"[TESTE] {rotulo}: {acao} {origem} -> {destino}")
        return False

    try:
        log(f"{rotulo}: verificando pasta de destino: {pasta_destino}")

        if not os.path.isdir(pasta_destino):
            log(f"ERRO {rotulo}: pasta de destino inacessível: {pasta_destino}")
            return False

        if os.path.exists(destino):
            log(f"ERRO {rotulo}: já existe no destino, não sobrescrito: {destino}")
            return False

        log(f"{rotulo}: iniciando cópia para arquivo temporário")

        shutil.copyfile(origem, temporario)

        log(f"{rotulo}: cópia temporária concluída")

        tamanho_origem = os.path.getsize(origem)
        tamanho_copia = os.path.getsize(temporario)

        log(
            f"{rotulo}: conferindo tamanhos: "
            f"origem={tamanho_origem}, cópia={tamanho_copia}"
        )

        if tamanho_copia != tamanho_origem:
            raise OSError("Tamanho diferente após a cópia")

        os.rename(temporario, destino)

        log(f"{rotulo}: arquivo confirmado no destino")

        if mover:
            log(f"{rotulo}: removendo arquivo original")

            try:
                os.remove(origem)
                log(f"{rotulo}: arquivo original removido")

            except Exception as erro:
                log(
                    f"AVISO {rotulo}: arquivo copiado para o destino, "
                    f"mas não foi possível remover o original: {erro}"
                )
                return True

        log(f"{rotulo}: {acao} concluído -> {destino}")
        return True

    except Exception as erro:
        log(f"ERRO {rotulo}: falha na transferência de {nome_final}: {erro}")

        try:
            if os.path.exists(temporario):
                os.remove(temporario)
                log(f"{rotulo}: arquivo temporário removido")
        except Exception as erro_limpeza:
            log(f"ERRO {rotulo}: falha ao limpar temporário: {erro_limpeza}")

        return False

# ============================================================
# LEITURA E IDENTIFICAÇÃO
# ============================================================

def ler_pdf(caminho):

    texto = ""

    try:

        with fitz.open(caminho) as pdf:

            texto = ""

            for pagina in pdf:
                texto += pagina.get_text()

            paginas = len(pdf)

        return texto, paginas

    except Exception as erro:

        print(f"Erro ao ler PDF: {caminho}")
        print(erro)

        log(f"Erro ao ler PDF: {caminho}")
        log(str(erro))

        return "", 0


def extrair_nf_danfe(texto):

    match = re.search(r'N\.\s*(\d+)', texto)

    if match:
        return match.group(1)

    return None


def extrair_chave(texto):

    chave = re.search(r'(\d{44})', re.sub(r'\D', '', texto))

    if chave:
        return chave.group(1)

    return None


def eh_boleto(texto):
    return "RECIBO DO PAGADOR" in texto.upper()


REGEX_CNPJ = re.compile(r'\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b')


def extrair_cnpj_emitente(texto):
    """
    CNPJ do emitente do DANFE = primeiro CNPJ formatado do texto.
    No layout do DANFE, o bloco do emitente vem antes do destinatário.
    """

    match = REGEX_CNPJ.search(texto)

    if match:
        return match.group(0)

    return None


def eh_modelo2_lista(texto):
    """Regra antiga (lista de destinatários). Mantida só para comparação no log."""

    cnpjs_modelo2 = [
        "41.555.666",
        "51.111.001",
        "51.111.002",
        "51.111.003",
        "51.111.004",
        "51.111.005",
        "51.111.006",
        "511.110.007",
        "511.110.008"
    ]

    return any(cnpj in texto for cnpj in cnpjs_modelo2)


def eh_cce(texto):

    texto = texto.upper()

    return (
        "CARTA DE CORREÇÃO ELETRÔNICA" in texto
        or
        "CARTA DE CORRECAO ELETRONICA" in texto
    )


def extrair_nf_cce(texto):

    match = re.search(
        r'Número\s*(\d{6,9})',
        texto,
        re.IGNORECASE
    )

    if match:
        return match.group(1).zfill(9)

    return None


def extrair_razao_boleto(texto):

    linhas = [linha.strip() for linha in texto.splitlines()]

    for i, linha in enumerate(linhas):

        # Layout A: "Pagador: NOME DA EMPRESA"
        match = re.match(r'^pagador\s*:\s*(\S.*)$', linha, re.IGNORECASE)

        if match:
            razao = re.split(
                r'\s*-?\s*CNPJ',
                match.group(1),
                flags=re.IGNORECASE
            )[0]

            if razao.strip():
                return limpar_nome(razao)

        # Layout B: linha "Pagador" sozinha, nome na linha seguinte
        if re.fullmatch(r'pagador', linha, re.IGNORECASE):

            for j in range(i + 1, min(i + 3, len(linhas))):

                if linhas[j]:
                    razao = re.split(
                        r'\s*-\s*CNPJ',
                        linhas[j],
                        flags=re.IGNORECASE
                    )[0]

                    if razao.strip() and not razao.upper().startswith("CNPJ"):
                        return limpar_nome(razao)

                    break

    return "CLIENTE"


def extrair_nf_boleto(texto):
    """Extrai a NF de boletos com layouts conhecidos."""

    # 1. Padrão antigo.
    match = re.search(r'000(\d{6})01\s*DM', texto, re.IGNORECASE)

    if match:
        return match.group(1)

    # 2. Layout "01 000280921 DM" (o valor pode estar em linhas separadas).
    #    Boleto de parcela única da filial vem como "1  000033167" (17/11).
    match = re.search(
        r'\b0?1\s+000(\d{6})(?:\d{2})?\s+DM\b',
        texto,
        re.IGNORECASE
    )

    if match:
        return match.group(1)

    # 3. Rótulo "Núm. do documento" / "Número do Documento".
    linhas = [linha.strip() for linha in texto.splitlines()]

    for i, linha in enumerate(linhas):

        if re.search(
            r'n[uú]m(?:ero)?\.?\s+do\s+documento',
            linha,
            re.IGNORECASE
        ):
            # Data + número + DM na mesma linha.
            match = re.search(
                r'\b\d{2}/\d{2}/\d{4}\s+(\d{6,9})\s+DM\b',
                linha,
                re.IGNORECASE
            )

            if match:
                return str(int(match.group(1)))

            # Número sozinho na primeira linha não vazia após o rótulo.
            for candidata in linhas[i + 1:i + 4]:

                if not candidata:
                    continue

                # Parcela única: "0002813250" = 000 + NF 281325 + "0" (17/11).
                match = re.fullmatch(r'000(\d{6})\d{1,2}', candidata)

                if match:
                    return match.group(1)

                # "280921", "000280921", "29929" (filial) ou "280459E".
                match = re.fullmatch(r'(\d{5,9})[A-Z]?', candidata)

                if match:
                    return str(int(match.group(1)))

                break

    # Não inventa um número quando não consegue identificá-lo.
    return None


def registrar_boleto(razao, nf, paginas):

    try:

        with open(HISTORICO, "a", encoding="utf-8") as f:

            f.write(
                f"{datetime.now():%d/%m/%Y};{razao};{nf};{paginas}B\n"
            )

    except Exception as erro:
        log(f"ERRO ao gravar histórico de boletos: {erro}")


# ============================================================
# PROCESSAMENTO
# ============================================================

def processar_pdf(caminho):

    if not os.path.exists(caminho):
        return

    nome_original = os.path.basename(caminho)

    if arquivo_ja_processado(nome_original):
        return

    if not arquivo_estavel(caminho):
        log(f"Arquivo ainda em gravação ou inacessível: {nome_original}")
        return

    texto = ""
    paginas = 0

    for _ in range(5):

        try:

            texto, paginas = ler_pdf(caminho)

            if texto:
                break

        except Exception:
            pass

        time.sleep(1)

    else:
        return

    # CCE
    if eh_cce(texto):

        nf = extrair_nf_cce(texto)

        if not nf:
            log(f"CCE sem número: {nome_original}")
            return

        novo_nome = f"CCE {nf}.pdf"

        destino = os.path.join(PASTA, novo_nome)

        if os.path.exists(destino):
            log(f"Já existe: {novo_nome}")
            return

        os.rename(caminho, destino)

        log(f"CCE -> {novo_nome}")

        transferir(
            destino, DESTINOS["CCE"], novo_nome,
            mover=True, rotulo="CCE"
        )
        return

    # BOLETO
    if eh_boleto(texto):

        razao = extrair_razao_boleto(texto)
        nf = extrair_nf_boleto(texto)

        if not nf:
            log(f"NF não identificada no boleto: {nome_original}")
            return

        novo_nome = f"{razao} NF {nf} {paginas}B.pdf"

        destino = os.path.join(PASTA, novo_nome)

        if os.path.exists(destino):
            log(f"Já existe: {novo_nome}")
            return

        os.rename(caminho, destino)

        registrar_boleto(
            razao,
            nf,
            paginas
        )

        log(f"BOLETO -> {novo_nome}")

        transferir(
            destino, DESTINOS["BOLETOS"], novo_nome,
            mover=True, rotulo="BOLETO"
        )
        return

    # DANFE
    nf = extrair_nf_danfe(texto)

    if not nf:
        log(f"NF não encontrada em {nome_original}")
        return

    emitente = extrair_cnpj_emitente(texto)

    if emitente not in (CNPJ_MATRIZ, CNPJ_FILIAL):
        log(
            f"AVISO: emitente não reconhecido ({emitente}) em {nome_original}: "
            f"será renomeado como modelo 1, sem copiar nem mover"
        )

    modelo2 = emitente == CNPJ_FILIAL

    if not modelo2 and eh_modelo2_lista(texto):
        log(
            f"AVISO: {nome_original} é de destinatário da lista antiga, mas foi "
            f"emitida pela matriz ({CNPJ_MATRIZ}): fica na pasta + cópia em TEMP BKP"
        )

    if modelo2:

        nf_sem_zero = str(int(nf))
        novo_nome = f"NF {nf_sem_zero}.pdf"

    else:

        nf_formatada = nf.zfill(9)
        novo_nome = f"NF {nf_formatada}.pdf"

    destino = os.path.join(PASTA, novo_nome)

    if os.path.exists(destino):
        log(f"Já existe: {novo_nome}")
        return

    os.rename(caminho, destino)
    log(f"PDF -> {novo_nome}")

    if modelo2:

        # Modelo 2: move para NOTAS FITORA.
        transferir(
            destino, DESTINOS["NOTAS_FITORA"], novo_nome,
            mover=True, rotulo="NF modelo 2"
        )

    elif emitente == CNPJ_MATRIZ:

        # Matriz: copia para TEMP BKP; o original permanece na pasta.
        transferir(
            destino, DESTINOS["TEMP_BKP"], novo_nome,
            mover=False, rotulo="NF modelo 1"
        )


# ============================================================
# XML DE EVENTO E DE INUTILIZAÇÃO (Etapa 3, 09/11)
# ============================================================
# Identificados pelo CONTEÚDO, não pelo nome. O nome de um cancelamento
# baixado do portal é "110111" + chave + "01-canc.xml": a regra das NF-e
# (primeiros 44 dígitos do nome) tiraria dele um número de NF errado.
# A leitura é por expressão regular sobre o texto, sem interpretar o XML
# (nenhuma entidade externa é resolvida).

PREFIXOS_EVENTO = ("CANC ", "CCE ", "EVENTO ", "INUT ")
TIPOS_EVENTO = {"110111": "CANC", "110110": "CCE"}
CSTAT_INUT_HOMOLOGADA = "102"


def _tag(texto, nome):
    m = re.search(rf"<(?:\w+:)?{nome}>\s*([^<]*?)\s*</(?:\w+:)?{nome}>", texto)
    return m.group(1) if m else None


def ler_texto_xml(caminho, limite=2_000_000):
    with open(caminho, "rb") as f:
        return f.read(limite).decode("utf-8", errors="replace")


def classificar_xml(texto):
    """Diz o que o XML é: 'evento', 'inutilizacao' ou 'outro' (NF-e e o resto).

    evento: {'chave', 'tp_evento', 'seq'}; inutilizacao: {'ini', 'fim',
    'cnpj', 'homologada'} (homologada = retorno da SEFAZ com cStat 102).
    """
    if re.search(r"<(?:\w+:)?infEvento[\s>]", texto):
        chave, tp = _tag(texto, "chNFe"), _tag(texto, "tpEvento")
        seq = _tag(texto, "nSeqEvento") or "1"
        if chave and re.fullmatch(r"\d{44}", chave) and tp and tp.isdigit():
            return {"tipo": "evento", "chave": chave, "tp_evento": tp,
                    "seq": int(seq) if seq.isdigit() else 1}
    if re.search(r"<(?:\w+:)?infInut[\s>]", texto):
        ini, fim = _tag(texto, "nNFIni"), _tag(texto, "nNFFin")
        if ini and fim and ini.isdigit() and fim.isdigit():
            return {"tipo": "inutilizacao", "ini": int(ini), "fim": int(fim),
                    "cnpj": _tag(texto, "CNPJ") or "",
                    "homologada": _tag(texto, "cStat") == CSTAT_INUT_HOMOLOGADA}
    return {"tipo": "outro"}


def nome_xml_evento(info):
    """Nome padronizado: CANC 000281234.xml, CCE 000281234 SEQ 2.xml,
    EVENTO 110140 000281234 SEQ 1.xml, INUT 000281240.xml,
    INUT 000281240-000281245.xml. None = não renomear (inutilização sem
    retorno da SEFAZ, que não prova nada)."""
    if info["tipo"] == "evento":
        nf = info["chave"][25:34]
        prefixo = TIPOS_EVENTO.get(info["tp_evento"])
        if prefixo == "CANC":
            return f"CANC {nf}.xml"
        if prefixo == "CCE":
            return f"CCE {nf} SEQ {info['seq']}.xml"
        return f"EVENTO {info['tp_evento']} {nf} SEQ {info['seq']}.xml"
    if info["tipo"] == "inutilizacao" and info["homologada"]:
        if info["ini"] == info["fim"]:
            return f"INUT {info['ini']:09d}.xml"
        return f"INUT {info['ini']:09d}-{info['fim']:09d}.xml"
    return None


def emitente_xml_evento(info):
    if info["tipo"] == "evento":
        return info["chave"][6:20]
    return re.sub(r"\D", "", info.get("cnpj", ""))


def processar_xml_evento(caminho, info):
    """Renomeia na própria pasta e, se for da matriz, copia para a pasta
    XML CANCELADAS E INUTILIZADAS. Nunca sobrescreve."""
    nome = os.path.basename(caminho)
    novo_nome = nome_xml_evento(info)

    if novo_nome is None:
        log(f"XML de inutilização sem retorno da SEFAZ (cStat 102), mantido: {nome}")
        return

    destino = os.path.join(os.path.dirname(caminho), novo_nome)

    if os.path.exists(destino):
        log(f"Já existe: {novo_nome} (mantido: {nome})")
        return

    if DRY_RUN:
        log(f"[TESTE] XML de evento: {nome} -> {novo_nome}")
        destino = caminho
    else:
        try:
            os.rename(caminho, destino)
            log(f"XML de evento -> {novo_nome}")
        except Exception as erro:
            log(f"Erro ao renomear {nome}: {erro}")
            return

    if emitente_xml_evento(info) == re.sub(r"\D", "", CNPJ_MATRIZ):
        transferir(
            destino, DESTINOS["EVENTOS"], novo_nome,
            mover=False, rotulo="XML evento matriz"
        )


def processar_xml(caminho):

    if not os.path.exists(caminho):
        return

    nome = os.path.basename(caminho)

    nome_upper = nome.upper().strip()

    if nome_upper.startswith("XML") or nome_upper.startswith(PREFIXOS_EVENTO):
        return

    if not arquivo_estavel(caminho):
        log(f"Arquivo ainda em gravação ou inacessível: {nome}")
        return

    try:
        info = classificar_xml(ler_texto_xml(caminho))
    except OSError as erro:
        log(f"Erro ao ler {nome}: {erro}")
        return

    if info["tipo"] in ("evento", "inutilizacao"):
        processar_xml_evento(caminho, info)
        return

    match = re.search(r'(\d{44})', nome)

    if not match:
        log(f"XML sem chave de 44 dígitos no nome, mantido: {nome}")
        return

    chave = match.group(1)

    # NF = posições 26 a 34 da chave
    nf = chave[25:34]

    novo_nome = f"XML {nf}.xml"

    destino = os.path.join(PASTA, novo_nome)

    if os.path.exists(destino):
        log(f"Já existe: {novo_nome}")
        return

    try:

        os.rename(caminho, destino)
        log(f"XML -> {novo_nome}")

    except Exception as erro:

        log(f"Erro ao renomear {nome}: {erro}")
        return

    # Chave de acesso: posições 7 a 20 = CNPJ do emitente.
    # XML de nota emitida pela matriz: copia para TEMP BKP (como o PDF).
    if chave[6:20] == re.sub(r"\D", "", CNPJ_MATRIZ):

        transferir(
            destino, DESTINOS["TEMP_BKP"], novo_nome,
            mover=False, rotulo="XML matriz"
        )

def processar_cnab(caminho):
    if not os.path.exists(caminho):
        return

    nome = os.path.basename(caminho)

    # Aceita somente arquivos com seis dígitos e extensão .txt.
    if not re.fullmatch(r"\d{6}\.txt", nome, re.IGNORECASE):
        return

    if not arquivo_estavel(caminho):
        log(f"CNAB ainda em gravação ou inacessível: {nome}")
        return

    transferir(
        caminho,
        DESTINOS["CNAB"],
        nome,
        mover=True,
        rotulo="CNAB"
    )

# ============================================================
# MONITORAMENTO
# ============================================================

class MonitorPasta(FileSystemEventHandler):

    def on_created(self, event):

        if event.is_directory:
            return

        caminho = event.src_path

        time.sleep(3)

        if not os.path.exists(caminho):
            return

        try:

            if caminho.lower().endswith(".pdf"):
                processar_pdf(caminho)

            elif caminho.lower().endswith(".xml"):
                processar_xml(caminho)

            elif caminho.lower().endswith(".txt"):
                processar_cnab(caminho)

        except Exception as erro:
            log(f"ERRO: {caminho} - {erro}")

    def on_moved(self, event):

        if event.is_directory:
            return

        caminho = event.dest_path

        time.sleep(1)

        if not os.path.exists(caminho):
            return

        try:

            if caminho.lower().endswith(".pdf"):
                processar_pdf(caminho)

            elif caminho.lower().endswith(".xml"):
                processar_xml(caminho)

            elif caminho.lower().endswith(".txt"):
                processar_cnab(caminho)

        except Exception as erro:
            log(f"Erro ao processar {caminho}: {erro}")


def varredura_inicial():

    # Primeiro PDFs
    for arquivo in os.listdir(PASTA):

        if arquivo.lower().endswith(".pdf"):

            try:
                processar_pdf(os.path.join(PASTA, arquivo))
            except Exception as erro:
                log(f"ERRO na varredura inicial: {arquivo} - {erro}")

    # Depois XMLs
    for arquivo in os.listdir(PASTA):

        if arquivo.lower().endswith(".xml"):

            try:
                processar_xml(os.path.join(PASTA, arquivo))
            except Exception as erro:
                log(f"ERRO na varredura inicial: {arquivo} - {erro}")

    # Depois arquivos CNAB
    for arquivo in os.listdir(PASTA):
        if re.fullmatch(r"\d{6}\.txt", arquivo, re.IGNORECASE):
            
            try:
                processar_cnab(os.path.join(PASTA, arquivo))
            except Exception as erro:
                log(f"ERRO na varredura inicial do CNAB: {arquivo} - {erro}")


def ja_esta_rodando():
    """True se outro renomeador já está aberto neste computador.

    O executável roda sem janela (17/11): sem esta trava, abrir de novo (ou o
    atalho da inicialização mais um clique) deixaria dois monitores brigando
    pelos mesmos arquivos. Usa um mutex do Windows, que some sozinho quando o
    programa fecha (não sobra arquivo de trava para limpar)."""

    if os.name != "nt":
        return False

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        global _MUTEX
        _MUTEX = kernel32.CreateMutexW(None, False, "CR_RenomeadorNotas")
        return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS

    except Exception:
        return False


def main():

    if ja_esta_rodando():
        log("Renomeador já está em execução neste computador: esta cópia foi fechada")
        return

    varredura_inicial()

    # Pedidos: varredura periódica da pasta PEDIDOS na rede (ver pedidos.py).
    # Roda em segundo plano; uma falha ali não interrompe o renomeador de notas.
    try:
        import pedidos
        pedidos.iniciar_em_segundo_plano(
            ler_texto=lambda caminho: ler_pdf(caminho)[0],
            log=log,
        )
    except Exception as erro:
        log(f"ERRO ao iniciar a renomeação de pedidos: {erro}")

    log("")
    log("=" * 60)
    log("RENOMEADOR INICIADO")
    log(f"Pasta monitorada: {PASTA}")
    log(f"Modo de teste (DRY_RUN): {'LIGADO' if DRY_RUN else 'DESLIGADO'}")
    log("=" * 60)

    observer = Observer()
    observer.schedule(
        MonitorPasta(),
        PASTA,
        recursive=False
    )

    observer.start()

    try:

        while True:
            time.sleep(1)

    except KeyboardInterrupt:

        observer.stop()

    observer.join()


if __name__ == "__main__":
    main()
