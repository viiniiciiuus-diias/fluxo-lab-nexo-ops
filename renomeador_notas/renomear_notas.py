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

import lote_boleto
import lote_danfe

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

# Lote de DANFEs (várias notas num PDF só, 10/12/2026).
# True  = só registra no log a prévia (páginas -> NF -> nome); o PDF fica como está.
# False = separa de verdade (ligado em 10/12 com o OK do usuário, depois do ensaio
# com o lote real 281633/281634).
DRY_RUN_LOTE = False

# Subpasta de C:\TEMP (o monitor não olha subpastas) onde o PDF do lote
# original fica guardado depois de separado, e o registro dos lotes por hash.
PASTA_LOTES = os.path.join(PASTA, "LOTES DANFE")
REGISTRO_LOTES = os.path.join(PASTA_LOTES, "lotes_danfe.csv")

# Lote de boletos (várias notas num PDF só, 10/12/2026): mesma ideia da DANFE.
# True = só a prévia no log; False = separa de verdade (ligado em 10/12 com o OK do
# usuário, depois do ensaio com o lote real 281640/281642).
DRY_RUN_LOTE_BOLETO = False
PASTA_LOTES_BOLETO = os.path.join(PASTA, "LOTES BOLETO")
REGISTRO_LOTES_BOLETO = os.path.join(PASTA_LOTES_BOLETO, "lotes_boleto.csv")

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

    # Lote já guardado (o monitor não olha subpastas, mas um evento de
    # "movido" pode apontar para lá).
    if dentro_da_pasta_de_lotes(caminho):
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

        # LOTE DE BOLETOS (várias notas no mesmo PDF, 10/12)
        if paginas > 1 and processar_lote_boleto(caminho, nome_original):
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

    # LOTE DE DANFEs (várias notas no mesmo PDF, 10/12)
    if paginas > 1 and processar_lote_danfe(caminho, nome_original):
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

    if emitente != CNPJ_FILIAL and eh_modelo2_lista(texto):
        log(
            f"AVISO: {nome_original} é de destinatário da lista antiga, mas foi "
            f"emitida pela matriz ({CNPJ_MATRIZ}): fica na pasta + cópia em TEMP BKP"
        )

    novo_nome = nome_danfe(nf, emitente)

    destino = os.path.join(PASTA, novo_nome)

    if os.path.exists(destino):
        log(f"Já existe: {novo_nome}")
        return

    os.rename(caminho, destino)
    log(f"PDF -> {novo_nome}")

    enviar_danfe(destino, novo_nome, emitente)


def nome_danfe(nf, emitente):
    """NF 000281234.pdf (matriz e outros) ou NF 29929.pdf (filial, modelo 2)."""

    if emitente == CNPJ_FILIAL:
        return f"NF {int(nf)}.pdf"

    return f"NF {nf.zfill(9)}.pdf"


def destino_danfe(emitente):
    """(chave em DESTINOS, mover?, rótulo) ou None = fica só em C:\\TEMP."""

    if emitente == CNPJ_FILIAL:
        # Modelo 2: move para NOTAS FITORA.
        return "NOTAS_FITORA", True, "NF modelo 2"

    if emitente == CNPJ_MATRIZ:
        # Matriz: copia para TEMP BKP; o original permanece na pasta.
        return "TEMP_BKP", False, "NF modelo 1"

    return None


def enviar_danfe(caminho, novo_nome, emitente):

    regra = destino_danfe(emitente)

    if regra:
        chave, mover, rotulo = regra
        transferir(caminho, DESTINOS[chave], novo_nome, mover=mover, rotulo=rotulo)


# ============================================================
# LOTE DE DANFEs (10/12/2026)
# ============================================================
# O Protheus salva um lote de DANFEs num PDF só. Aqui ele vira um PDF por
# nota, com o mesmo nome e destino de uma DANFE salva sozinha. O PDF do lote
# não é apagado: vai para C:\TEMP\LOTES DANFE. O hash do arquivo fica em
# lotes_danfe.csv, para o mesmo lote não ser separado duas vezes.

def dentro_da_pasta_de_lotes(caminho):
    arquivo = os.path.normcase(os.path.abspath(caminho))
    for pasta_lotes in (PASTA_LOTES, PASTA_LOTES_BOLETO):
        pasta = os.path.normcase(os.path.abspath(pasta_lotes))
        if arquivo.startswith(pasta + os.sep):
            return True
    return False


def lotes_registrados(arquivo_registro=None):
    """{hash: linha do registro} dos lotes já separados."""

    registro = {}

    try:
        with open(arquivo_registro or REGISTRO_LOTES, encoding="utf-8") as f:
            for linha in f:
                partes = linha.rstrip("\n").split(";")
                if len(partes) >= 2 and len(partes[1]) == 64:
                    registro[partes[1]] = linha.strip()
    except FileNotFoundError:
        pass

    return registro


def registrar_lote(hash_lote, nome_original, guardado_como, nfs, arquivo_registro=None):

    arquivo_registro = arquivo_registro or REGISTRO_LOTES
    novo = not os.path.exists(arquivo_registro)

    with open(arquivo_registro, "a", encoding="utf-8") as f:
        if novo:
            f.write("data;sha256;nome_original;guardado_como;nfs\n")
        f.write(
            f"{datetime.now():%d/%m/%Y %H:%M:%S};{hash_lote};{nome_original};"
            f"{guardado_como};{' '.join(nfs)}\n"
        )


def nome_livre(pasta, nome):
    """nome, ou 'nome (2)', 'nome (3)'... se já existir: nunca sobrescreve."""

    base, ext = os.path.splitext(nome)
    candidato, n = nome, 1

    while os.path.exists(os.path.join(pasta, candidato)):
        n += 1
        candidato = f"{base} ({n}){ext}"

    return candidato


def guardar_lote(caminho, rotulo, pasta_lotes=None):
    """Move o PDF do lote para LOTES DANFE / LOTES BOLETO (não apaga).
    Devolve o nome novo."""

    pasta_lotes = pasta_lotes or PASTA_LOTES
    os.makedirs(pasta_lotes, exist_ok=True)
    nome = nome_livre(
        pasta_lotes,
        f"{rotulo} {datetime.now():%Y-%m-%d %H%M%S} {os.path.basename(caminho)}"
    )
    shutil.move(caminho, os.path.join(pasta_lotes, nome))
    return nome


def previa_lote(analise):
    """Linhas 'páginas -> NF -> nome e destino' para o log e para o ensaio."""

    linhas = []

    for g in analise["grupos"]:
        nome = nome_danfe(g["nf"], g["emitente"])
        regra = destino_danfe(g["emitente"])
        if regra is None:
            onde = f"só C:\\TEMP (emitente não reconhecido: {g['emitente']})"
        elif regra[1]:
            onde = "movida para NOTAS FITORA"
        else:
            onde = "fica em C:\\TEMP + cópia em TEMP BKP"
        existe = " [JÁ EXISTE em C:\\TEMP: não será gravada]" if os.path.exists(
            os.path.join(PASTA, nome)) else ""
        linhas.append(
            f"páginas {lote_danfe.faixa(g['paginas'])} -> NF {g['nf']} -> {nome} ({onde}){existe}"
        )

    return linhas


def processar_lote_danfe(caminho, nome_original):
    """Separa um PDF com DANFEs de mais de uma nota.

    Devolve False quando o PDF tem uma nota só (segue o caminho normal da
    DANFE) e True quando tratou o arquivo como lote (separado, prévia, repetido
    ou recusado por problema)."""

    try:
        analise = lote_danfe.analisar(lote_danfe.ler_paginas(caminho))
    except Exception as erro:
        log(f"ERRO ao ler as páginas de {nome_original}: {erro}")
        return False

    grupos = analise["grupos"]
    nfs_distintas = {int(g["nf"]) for g in grupos}

    if len(nfs_distintas) < 2:
        # Uma DANFE de várias folhas (ou sem número legível): caminho normal,
        # como sempre foi (vale o número da 1ª página).
        return False

    hash_lote = lote_danfe.hash_arquivo(caminho)
    log(
        f"LOTE DE DANFE: {nome_original} ({sum(len(g['paginas']) for g in grupos)} "
        f"páginas com número, {len(grupos)} notas) sha256 {hash_lote[:12]}"
    )

    if analise["problemas"]:
        for problema in analise["problemas"]:
            log(f"LOTE DE DANFE: PROBLEMA: {problema}")
        log(
            f"LOTE DE DANFE: {nome_original} NÃO foi separado e ficou como está "
            f"(salve essas notas uma a uma ou mande o PDF para conferência)"
        )
        return True

    anterior = lotes_registrados().get(hash_lote)

    for linha in previa_lote(analise):
        log(f"LOTE DE DANFE:   {linha}")

    if anterior:
        log(f"LOTE DE DANFE: este mesmo arquivo já foi separado ({anterior.split(';')[0]})")
        if DRY_RUN or DRY_RUN_LOTE:
            log(f"[TESTE] LOTE DE DANFE: {nome_original} seria guardado em LOTES DANFE como repetido")
            return True
        try:
            nome = guardar_lote(caminho, "REPETIDO")
            log(f"LOTE DE DANFE: repetido guardado em {PASTA_LOTES}\\{nome} (nada separado)")
        except Exception as erro:
            log(f"ERRO ao guardar o lote repetido {nome_original}: {erro}")
        return True

    if DRY_RUN or DRY_RUN_LOTE:
        log(f"[TESTE] LOTE DE DANFE: nada gravado; {nome_original} ficou como está")
        return True

    falhas = 0
    nfs = []

    for g in grupos:
        novo_nome = nome_danfe(g["nf"], g["emitente"])
        destino = os.path.join(PASTA, novo_nome)
        nfs.append(g["nf"])

        if os.path.exists(destino):
            log(f"LOTE DE DANFE: já existe {novo_nome}: esta nota do lote não foi gravada")
            continue

        # ".parte" não é .pdf: o monitor ignora até o arquivo estar completo.
        temporario = destino + ".parte"

        try:
            lote_danfe.gravar_parte(caminho, g["paginas"], temporario)
            os.rename(temporario, destino)
        except Exception as erro:
            falhas += 1
            log(f"ERRO LOTE DE DANFE: falha ao gravar {novo_nome}: {erro}")
            try:
                if os.path.exists(temporario):
                    os.remove(temporario)
            except Exception:
                pass
            continue

        log(f"LOTE DE DANFE: páginas {lote_danfe.faixa(g['paginas'])} -> {novo_nome}")
        enviar_danfe(destino, novo_nome, g["emitente"])

    if falhas:
        # O lote fica em C:\TEMP: na próxima varredura tenta de novo, e as
        # notas já gravadas são puladas ("já existe").
        log(
            f"ERRO LOTE DE DANFE: {falhas} nota(s) de {nome_original} não foram "
            f"gravadas; o lote ficou em C:\\TEMP para nova tentativa"
        )
        return True

    try:
        guardado = guardar_lote(caminho, "LOTE")
        registrar_lote(hash_lote, nome_original, guardado, nfs)
        log(f"LOTE DE DANFE: concluído; original guardado em {PASTA_LOTES}\\{guardado}")
    except Exception as erro:
        log(f"ERRO ao guardar/registrar o lote {nome_original}: {erro}")

    return True


# ============================================================
# LOTE DE BOLETOS (10/12/2026)
# ============================================================
# Os boletos do dia impressos de uma vez saem num PDF só. Aqui ele vira um PDF
# por nota, com o mesmo nome e destino do boleto salvo sozinho
# ("<RAZÃO> NF <n> <parcelas>B.pdf" em CONTAS A RECEBER\BOLETOS). O PDF do lote
# não é apagado: vai para C:\TEMP\LOTES BOLETO (dá para reimprimir dele).

def nome_boleto(razao, nf, paginas):
    return f"{razao} NF {nf} {paginas}B.pdf"


def analisar_lote_boleto(textos):
    return lote_boleto.analisar(
        textos, extrair_nf_boleto, extrair_razao_boleto, eh_boleto
    )


def previa_lote_boleto(analise):
    """Linhas 'páginas -> NF (parcelas) -> nome' para o log e para o ensaio."""

    linhas = []

    for g in analise["grupos"]:
        nome = nome_boleto(g["razao"], g["nf"], len(g["paginas"]))
        if os.path.exists(os.path.join(DESTINOS["BOLETOS"], nome)):
            aviso = " [JÁ EXISTE na pasta BOLETOS: não será gravado]"
        elif os.path.exists(os.path.join(PASTA, nome)):
            aviso = " [já existe em C:\\TEMP: só será levado para BOLETOS]"
        else:
            aviso = ""
        linhas.append(
            f"páginas {lote_danfe.faixa(g['paginas'])} -> NF {g['nf']} (parcelas "
            f"{lote_boleto.parcelas_texto(g['parcelas'])}) -> {nome}{aviso}"
        )

    return linhas


def processar_lote_boleto(caminho, nome_original):
    """Separa um PDF com boletos de mais de uma nota.

    Devolve False quando o PDF é o boleto de uma nota só (segue o caminho
    normal) e True quando tratou o arquivo como lote (separado, prévia,
    repetido ou recusado por problema)."""

    try:
        analise = analisar_lote_boleto(lote_danfe.ler_paginas(caminho))
    except Exception as erro:
        log(f"ERRO ao ler as páginas de {nome_original}: {erro}")
        return False

    grupos = analise["grupos"]

    if len({int(g["nf"]) for g in grupos}) < 2:
        return False

    hash_lote = lote_danfe.hash_arquivo(caminho)
    log(
        f"LOTE DE BOLETOS: {nome_original} ({len(grupos)} notas) "
        f"sha256 {hash_lote[:12]}"
    )

    if analise["problemas"]:
        for problema in analise["problemas"]:
            log(f"LOTE DE BOLETOS: PROBLEMA: {problema}")
        log(
            f"LOTE DE BOLETOS: {nome_original} NÃO foi separado e ficou como está "
            f"(salve esses boletos um a um ou mande o PDF para conferência)"
        )
        return True

    for linha in previa_lote_boleto(analise):
        log(f"LOTE DE BOLETOS:   {linha}")

    anterior = lotes_registrados(REGISTRO_LOTES_BOLETO).get(hash_lote)

    if anterior:
        log(f"LOTE DE BOLETOS: este mesmo arquivo já foi separado ({anterior.split(';')[0]})")
        if DRY_RUN or DRY_RUN_LOTE_BOLETO:
            log(f"[TESTE] LOTE DE BOLETOS: {nome_original} seria guardado em LOTES BOLETO como repetido")
            return True
        try:
            nome = guardar_lote(caminho, "REPETIDO", PASTA_LOTES_BOLETO)
            log(f"LOTE DE BOLETOS: repetido guardado em {PASTA_LOTES_BOLETO}\\{nome} (nada separado)")
        except Exception as erro:
            log(f"ERRO ao guardar o lote repetido {nome_original}: {erro}")
        return True

    if DRY_RUN or DRY_RUN_LOTE_BOLETO:
        log(f"[TESTE] LOTE DE BOLETOS: nada gravado; {nome_original} ficou como está")
        return True

    falhas = 0
    nfs = []

    for g in grupos:
        novo_nome = nome_boleto(g["razao"], g["nf"], len(g["paginas"]))
        local = os.path.join(PASTA, novo_nome)
        nfs.append(g["nf"])

        if os.path.exists(os.path.join(DESTINOS["BOLETOS"], novo_nome)):
            log(f"LOTE DE BOLETOS: já existe {novo_nome} na pasta BOLETOS: esta nota do lote não foi gravada")
            continue

        if not os.path.exists(local):
            # ".parte" não é .pdf: o monitor ignora até o arquivo estar completo.
            temporario = local + ".parte"
            try:
                lote_danfe.gravar_parte(caminho, g["paginas"], temporario)
                os.rename(temporario, local)
            except Exception as erro:
                falhas += 1
                log(f"ERRO LOTE DE BOLETOS: falha ao gravar {novo_nome}: {erro}")
                try:
                    if os.path.exists(temporario):
                        os.remove(temporario)
                except Exception:
                    pass
                continue

            registrar_boleto(g["razao"], g["nf"], len(g["paginas"]))
            log(f"LOTE DE BOLETOS: páginas {lote_danfe.faixa(g['paginas'])} -> {novo_nome}")
        else:
            # Ficou em C:\TEMP numa tentativa anterior (rede fora): só leva.
            log(f"LOTE DE BOLETOS: {novo_nome} já estava em C:\\TEMP: levando para BOLETOS")

        if not transferir(local, DESTINOS["BOLETOS"], novo_nome, mover=True, rotulo="BOLETO"):
            falhas += 1

    if falhas:
        log(
            f"ERRO LOTE DE BOLETOS: {falhas} boleto(s) de {nome_original} não chegaram "
            f"à pasta BOLETOS; o lote ficou em C:\\TEMP para nova tentativa"
        )
        return True

    try:
        guardado = guardar_lote(caminho, "LOTE", PASTA_LOTES_BOLETO)
        registrar_lote(hash_lote, nome_original, guardado, nfs, REGISTRO_LOTES_BOLETO)
        log(f"LOTE DE BOLETOS: concluído; original guardado em {PASTA_LOTES_BOLETO}\\{guardado}")
    except Exception as erro:
        log(f"ERRO ao guardar/registrar o lote {nome_original}: {erro}")

    return True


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
