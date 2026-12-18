"""Conferência CNAB x boletos (pedido do usuário, 06/11) e identificação dos arquivos pelo CONTEÚDO (14/12).

Todo dia seguinte ao faturamento o financeiro gera o arquivo de REMESSA de cobrança (Banco, CNAB 400) na pasta
CONTAS A RECEBER\\ARQUIVOS CNAB. Aqui o arquivo é só LIDO e conferido contra:
- as notas que deveriam ter boleto (forma de pagamento boleto + parcelas no XML, sem condição que dispense; mesma
  regra do indicador de boletos);
- os boletos impressos na pasta CONTAS A RECEBER\\BOLETOS.

14/12 (usuário: "o nome do arquivo não corresponde ao padrão"): a remessa de 14/12 foi salva como `012a014.txt` e
o sistema a IGNORAVA sem avisar, porque só aceitava nome com 4 a 8 dígitos (`000172.txt`). O nome é escolhido por
quem salva; o que identifica o arquivo é o conteúdo:
- registro 0 (header): `01REMESSA` = remessa, `02RETORNO` = retorno (CNAB 400); banco nas posições 77-79,
  agência 27-30, conta 33-37 + DAC 38, data de geração 95-100;
- CNAB 240 (outros bancos): header com o código do banco nas posições 1-3, `0000` + `0` e o tipo
  (1 = remessa, 2 = retorno) na posição 143. Só é RECONHECIDO (aparece na lista com o motivo); a leitura dos
  títulos é a do Banco 400, o único formato usado de fato até hoje (53 arquivos conferidos em 14/12);
- cada arquivo também ganha o SHA-256 do conteúdo: a mesma remessa salva com dois nomes é a mesma remessa.

Layout Banco CNAB 400 (remessa), conferido no arquivo real de 06/11:
- header (tipo 0): posições 95-100 = data de geração;
- detalhe (tipo 1): 63-70 = nosso número (único por conta, nunca se repetiu em 14/12), 84-86 = carteira,
  109-110 = ocorrência, 111-120 = nº do documento (NF com 9 dígitos + 1 dígito), 121-126 = vencimento DDMMAA,
  127-139 = valor (centavos), 151-156 = emissão.
"""

import hashlib
import os
import re
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import pandas as pd

RE_ARQUIVO = re.compile(r"^\d{4,8}\.txt$", re.IGNORECASE)   # padrão antigo do nome (só informativo desde 14/12)
BANCOS = {"341": "Banco", "237": "Bradesco", "001": "Banco do Brasil", "033": "Santander", "104": "Caixa",
          "748": "Sicredi", "756": "Sicoob", "422": "Safra"}
# conta -> como o financeiro chama (CLAUDE.md, 02/12): 072 e 062 = NEXO OPS, 998 = FILIAL - CENTRO
CONTAS = {"072": "NEXO OPS (072)", "062": "NEXO OPS (062)", "998": "FILIAL - CENTRO (998)"}
TAMANHO_MAXIMO = 20 * 1024 * 1024       # arquivo maior que isso não é CNAB de cobrança (não é lido)


def _data(ddmmaa):
    try:
        return datetime.strptime(ddmmaa, "%d%m%y").date()
    except ValueError:
        return None


def identificar(conteudo: bytes, nome=""):
    """Reconhece o arquivo pelo conteúdo. Devolve dict com: reconhecido (bool), motivo (quando não), layout
    ("CNAB 400"/"CNAB 240"), tipo ("remessa"/"retorno"), banco, banco_nome, agencia, conta, conta_curta,
    gerado_em, sha256, nome_identificado. Nunca levanta erro: arquivo estranho vira reconhecido=False."""
    info = {"reconhecido": False, "motivo": "", "layout": "", "tipo": "", "banco": "", "banco_nome": "",
            "agencia": "", "conta": "", "conta_curta": "", "gerado_em": None,
            "sha256": hashlib.sha256(conteudo).hexdigest(), "nome_identificado": ""}
    texto = conteudo.decode("latin-1", errors="replace")
    linhas = [l for l in texto.splitlines() if l.strip()]
    if not linhas:
        info["motivo"] = "arquivo vazio"
        return info
    h = linhas[0]
    if len(h) >= 100 and h[0] == "0" and h[1] in "12" and h[2:9] in ("REMESSA", "RETORNO"):
        info.update(layout="CNAB 400", tipo="remessa" if h[1] == "1" else "retorno", banco=h[76:79],
                    agencia=h[26:30].strip(), conta=(h[32:37] + "-" + h[37:38]).strip("-"),
                    gerado_em=_data(h[94:100]))
        tamanhos = {len(l) for l in linhas}
        if tamanhos - {400}:
            info["aviso_tamanho"] = f"linhas com {sorted(tamanhos)} caracteres (o padrão é 400)"
    elif len(h) >= 143 and h[:3].isdigit() and h[3:8] == "00000" and h[142] in "12":
        info.update(layout="CNAB 240", tipo="remessa" if h[142] == "1" else "retorno", banco=h[:3],
                    agencia=h[52:57].lstrip("0"), conta=h[58:70].lstrip("0") + "-" + h[70:71],
                    gerado_em=_data(h[143:145] + h[145:147] + h[149:151]))
    else:
        info["motivo"] = "o 1º registro não é um header CNAB (nem 400 com REMESSA/RETORNO, nem 240)"
        return info
    info["reconhecido"] = True
    info["banco_nome"] = BANCOS.get(info["banco"], f"banco {info['banco']}")
    info["conta_curta"] = info["conta"][:3]
    quando = f"{info['gerado_em']:%d/%m/%Y}" if info["gerado_em"] else "data não lida"
    info["nome_identificado"] = (f"{info['tipo'].capitalize()} {info['banco_nome']} {info['layout']} · ag "
                                 f"{info['agencia']} cc {info['conta']} · {quando}")
    return info


def _ler_titulos_400(linhas):
    """Títulos (registro tipo 1) de uma remessa Banco CNAB 400 e as linhas que não deu para ler."""
    titulos, invalidas = [], []
    for numero, l in enumerate(linhas[1:], start=2):
        if not l.startswith("1"):
            continue
        if len(l) < 156:
            invalidas.append((numero, f"linha {numero} com {len(l)} caracteres"))
            continue
        doc = l[110:120].strip()
        valor = int(l[126:139]) / 100 if l[126:139].strip().isdigit() else None
        venc = _data(l[120:126])
        titulos.append({
            "linha": numero,
            "nf": int(doc[:9]) if doc[:9].isdigit() else None,
            "documento": doc,
            "nosso_numero": l[62:70],
            "carteira": l[83:86].strip(),
            "vencimento": venc,
            "valor": valor,
            "emissao": _data(l[150:156]),
            "ocorrencia": l[108:110],
        })
        if venc is None or valor is None:
            invalidas.append((numero, f"linha {numero}: vencimento ou valor ilegível"))
    return titulos, invalidas


def ler_conteudo(conteudo: bytes, nome="", recebido_em=None):
    """Arquivo -> remessa (dict) já identificada pelo conteúdo. ValueError se não for remessa CNAB 400 legível."""
    info = identificar(conteudo, nome)
    if not info["reconhecido"]:
        raise ValueError(f"{nome}: {info['motivo']}.")
    if info["tipo"] != "remessa" or info["layout"] != "CNAB 400":
        raise ValueError(f"{nome}: {info['tipo']} {info['layout']} do {info['banco_nome']}: este formato ainda não é "
                         "lido (só remessa CNAB 400; nenhum arquivo assim chegou até 14/12).")
    linhas = conteudo.decode("latin-1").splitlines()
    titulos, invalidas = _ler_titulos_400(linhas)
    info.update({"arquivo": nome, "titulos": titulos, "linhas_invalidas": invalidas, "recebido_em": recebido_em,
                 "tamanho": len(conteudo), "nome_no_padrao": bool(RE_ARQUIVO.match(nome or "")),
                 "carteiras": sorted({t["carteira"] for t in titulos if t["carteira"]}),
                 "tem_trailer": any(l.startswith("9") for l in linhas[1:])})
    return info


def ler_remessa(caminho):
    """{'arquivo', 'gerado_em', 'titulos': [...], + identificação (banco, conta, sha256...)}"""
    p = Path(caminho)
    try:
        recebido = datetime.fromtimestamp(p.stat().st_mtime)
    except OSError:
        recebido = None
    return ler_conteudo(p.read_bytes(), p.name, recebido)


def varrer_pasta(pasta):
    """14/12: TODOS os arquivos da pasta, sem olhar o nome. Devolve (remessas, outros) ou None se a rede não
    responder. `remessas`: lidas (mais nova primeiro: data de geração, depois data do arquivo, depois nome).
    `outros`: [{'arquivo', 'motivo', 'recebido_em', 'tamanho', 'tipo', 'banco_nome', 'sha256'}] dos que não são
    remessa legível (retorno, outro layout, outro tipo de arquivo, erro de leitura): aparecem na tela com o motivo,
    em vez de sumir."""
    try:
        entradas = [e for e in os.scandir(pasta) if e.is_file()]
    except OSError:
        return None
    remessas, outros = [], []
    for e in entradas:
        if e.name.lower() in ("thumbs.db", "desktop.ini") or e.name.startswith("~$"):
            continue
        try:
            st = e.stat()
            recebido = datetime.fromtimestamp(st.st_mtime)
            if st.st_size > TAMANHO_MAXIMO:
                outros.append({"arquivo": e.name, "motivo": "arquivo grande demais para ser CNAB",
                               "recebido_em": recebido, "tamanho": st.st_size, "tipo": "", "banco_nome": "",
                               "sha256": ""})
                continue
            inicio = time.perf_counter()
            conteudo = Path(e.path).read_bytes()
        except OSError as erro:
            outros.append({"arquivo": e.name, "motivo": f"não deu para ler: {erro}", "recebido_em": None,
                           "tamanho": None, "tipo": "", "banco_nome": "", "sha256": ""})
            continue
        try:
            rem = ler_conteudo(conteudo, e.name, recebido)
            rem["ms_leitura"] = int((time.perf_counter() - inicio) * 1000)
            remessas.append(rem)
        except ValueError as erro:
            info = identificar(conteudo, e.name)
            outros.append({"arquivo": e.name, "motivo": str(erro).split(": ", 1)[-1], "recebido_em": recebido,
                           "tamanho": len(conteudo), "tipo": info["tipo"], "banco_nome": info["banco_nome"],
                           "sha256": info["sha256"]})
    remessas.sort(key=lambda r: (r["gerado_em"] or date.min, r["recebido_em"] or datetime.min, r["arquivo"]),
                  reverse=True)
    return remessas, outros


def ler_pasta(pasta):
    """Todas as remessas da pasta (mais nova primeiro), reconhecidas pelo CONTEÚDO (14/12). None se a rede não
    responder."""
    r = varrer_pasta(pasta)
    return None if r is None else r[0]


def chave_titulo(remessa, titulo):
    """O que identifica um boleto no banco: banco + agência + conta + nosso número (o nome do arquivo não entra)."""
    return (remessa["banco"], remessa["agencia"], remessa["conta"], titulo["nosso_numero"])


def duplicidades(remessas):
    """(mesmo_conteudo, titulos_repetidos): arquivos com o mesmo SHA-256 (a mesma remessa com dois nomes) e
    boletos (chave_titulo) que aparecem em mais de um arquivo de conteúdo diferente."""
    por_sha = defaultdict(list)
    for r in remessas or []:
        por_sha[r["sha256"]].append(r["arquivo"])
    mesmo = {sha: sorted(nomes) for sha, nomes in por_sha.items() if len(nomes) > 1}
    vistos = defaultdict(set)
    for r in remessas or []:
        for t in r["titulos"]:
            vistos[chave_titulo(r, t)].add((r["sha256"], r["arquivo"]))
    repetidos = {k: sorted(n for _, n in v) for k, v in vistos.items() if len({s for s, _ in v}) > 1}
    return mesmo, repetidos


def lacunas(remessas, desde=None):
    """Nossos números que faltam ENTRE os arquivos da mesma conta (o banco numera em sequência). Uma lacuna entre
    o último título de um arquivo e o primeiro do seguinte = boletos gerados que não estão em nenhum arquivo da
    pasta (remessa gerada e não salva lá, ou boleto feito direto no banco). Lacunas dentro do próprio arquivo não
    contam. `desde`: só arquivos gerados a partir dessa data. Devolve lista de dicts: conta, depois_de (arquivo),
    antes_de (arquivo), de, ate, quantidade."""
    por_conta = defaultdict(list)
    for r in remessas or []:
        if desde and r["gerado_em"] and r["gerado_em"] < desde:
            continue
        nums = sorted(int(t["nosso_numero"]) for t in r["titulos"] if str(t["nosso_numero"]).strip().isdigit())
        if nums:
            por_conta[(r["banco"], r["agencia"], r["conta"])].append((nums[0], nums[-1], r["arquivo"]))
    saida = []
    for (banco, ag, conta), faixas in por_conta.items():
        faixas.sort()
        for (_, fim_a, arq_a), (ini_b, _, arq_b) in zip(faixas, faixas[1:]):
            if ini_b - fim_a > 1:
                saida.append({"conta": conta, "agencia": ag, "banco": banco, "depois_de": arq_a, "antes_de": arq_b,
                              "de": fim_a + 1, "ate": ini_b - 1, "quantidade": ini_b - fim_a - 1})
    return sorted(saida, key=lambda x: (x["conta"], x["de"]))


def duplicatas_xml(conn, nfs):
    """{nf: [(vencimento, valor), ...]} lendo as duplicatas (<cobr><dup>) do XML de cada NF.

    O boleto cobra as DUPLICATAS, não o vNF: quando a nota de venda tem itens
    bonificados, o vNF é maior que a soma das parcelas (visto em 06/11: NFs
    281273, 281276 e 281277). O XML é achado pelo registro da importação
    (documentos_importados) e lido só para as NFs da remessa.
    """
    from defusedxml.ElementTree import fromstring

    from scripts.importar_incremental import fontes_padrao

    pastas = dict(fontes_padrao())
    ns = {"n": "http://www.portalfiscal.inf.br/nfe"}
    resultado = {}
    for nf in nfs:
        linhas = conn.execute(
            """SELECT d.fonte, d.nome FROM documentos_importados d JOIN notas n ON n.chave_nfe = d.chave
               WHERE d.tipo = 'nfe' AND CAST(n.numero AS INTEGER) = ? AND substr(n.chave_nfe, 7, 14) = '11444777000161'""",
            (int(nf),),
        ).fetchall()
        for fonte, nome in linhas:
            caminho = Path(pastas.get(fonte, "")) / nome
            try:
                raiz = fromstring(caminho.read_bytes())
            except (OSError, ValueError, Exception):
                continue
            dups = [(d.findtext("n:dVenc", namespaces=ns), float(d.findtext("n:vDup", "0", namespaces=ns)))
                    for d in raiz.findall(".//n:cobr/n:dup", ns)]
            resultado[int(nf)] = dups
            break
    return resultado


def conferir(remessa, todas, esperadas, boletos_pasta, duplicatas=None, conferidas=None):
    """Confere uma remessa.

    remessa: a do dia (ler_remessa); todas: todas as remessas (para achar NF repetida);
    esperadas: DataFrame de saude.boletos_pendentes(..., incluir_hoje=True) das notas
    emitidas no dia da remessa (colunas numero, valor_total, qtd_parcelas, situacao, condicao);
    boletos_pasta: {nf: quantidade} de saude.boletos_por_nf;
    duplicatas: {nf: [(vencimento, valor)]} do XML (duplicatas_xml). Sem ela,
    a soma é comparada com o vNF (menos preciso: bonificação entra no vNF).
    conferidas: {nf: motivo} marcadas à mão como certas (13/11): situação "conferido".
    Devolve DataFrame: nf, situacao, parcelas_xml, titulos_cnab, valor_nf, a_cobrar_xml, soma_cnab,
    boletos_na_pasta, detalhe.
    """
    conferidas = conferidas or {}
    duplicatas = duplicatas or {}
    por_nf = defaultdict(list)
    for t in remessa["titulos"]:
        if t["nf"] is not None:
            por_nf[t["nf"]].append(t)
    outras = defaultdict(list)
    for r in todas:
        if r["arquivo"] == remessa["arquivo"]:
            continue
        for t in r["titulos"]:
            if t["nf"] is not None:
                outras[t["nf"]].append(r["arquivo"])

    esperadas = esperadas[esperadas["situacao"] != "condição sem boleto"] if not esperadas.empty else esperadas
    info = {int(r.numero): r for r in esperadas.itertuples()} if not esperadas.empty else {}
    linhas = []
    for nf in sorted(set(por_nf) | set(info)):
        tit = por_nf.get(nf, [])
        e = info.get(nf)
        soma = round(sum(t["valor"] or 0 for t in tit), 2)
        parcelas = int(e.qtd_parcelas) if e is not None else None
        # "ATO + BOLETO" (12/11): a 1ª parcela é paga no ato e não vai para o CNAB
        esperados = parcelas
        if e is not None and pd.notna(getattr(e, "boletos_esperados", None)):
            esperados = int(e.boletos_esperados)
        no_ato = (parcelas - esperados) if parcelas is not None else 0
        valor_nf = float(e.valor_total) if e is not None else None
        na_pasta = boletos_pasta.get(nf)
        problemas = []
        dups = duplicatas.get(nf)
        if dups and no_ato:
            dups = sorted(dups)[no_ato:]     # tira a(s) parcela(s) do ato (vencimento mais cedo)
        a_cobrar = round(sum(v for _, v in dups), 2) if dups else None
        if not tit:
            problemas.append("boleto previsto, mas a NF não está no CNAB")
        else:
            if e is None:
                problemas.append("NF no CNAB sem boleto previsto no XML (confira a condição)")
            else:
                if esperados != len(tit):
                    problemas.append(f"{len(tit)} título(s) no CNAB x {esperados} boleto(s) esperado(s)"
                                     + (f" ({parcelas} parcelas, {no_ato} no ato)" if no_ato else ""))
                referencia, nome_ref = (a_cobrar, "duplicatas do XML") if a_cobrar is not None else (valor_nf, "valor da NF")
                if referencia is not None and abs(soma - referencia) > 0.05:
                    problemas.append(f"soma do CNAB R$ {soma:.2f} x {nome_ref} R$ {referencia:.2f}")
                if dups:
                    venc_xml = sorted((d, round(v, 2)) for d, v in dups)
                    venc_cnab = sorted((t["vencimento"].isoformat() if t["vencimento"] else "", round(t["valor"] or 0, 2))
                                       for t in tit)
                    if len(venc_xml) == len(venc_cnab) and venc_xml != venc_cnab:
                        problemas.append("vencimentos/valores das parcelas diferentes das duplicatas do XML")
            if na_pasta is None:
                problemas.append("sem PDF do boleto na pasta BOLETOS")
            elif na_pasta and na_pasta != len(tit):
                problemas.append(f"{na_pasta} boleto(s) na pasta x {len(tit)} no CNAB")
            if outras.get(nf):
                problemas.append(f"NF também em {', '.join(sorted(set(outras[nf])))} (boleto em dobro?)")
        linhas.append({
            "nf": nf, "situacao": "ok" if not problemas else ("conferido" if nf in conferidas else "conferir"),
            "parcelas_xml": parcelas, "titulos_cnab": len(tit), "valor_nf": valor_nf,
            "a_cobrar_xml": a_cobrar, "soma_cnab": soma if tit else None, "boletos_na_pasta": na_pasta,
            "detalhe": "; ".join(problemas) + (f" · conferido à mão: {conferidas[nf]}"
                                                 if problemas and nf in conferidas and conferidas[nf] else ""),
        })
    return pd.DataFrame(linhas, columns=["nf", "situacao", "parcelas_xml", "titulos_cnab", "valor_nf",
                                         "a_cobrar_xml", "soma_cnab", "boletos_na_pasta", "detalhe"])


def dia_de_emissao(remessa):
    """Dia de faturamento das notas da remessa (a emissão mais comum; senão o dia anterior à geração)."""
    datas = [t["emissao"] for t in remessa["titulos"] if t["emissao"]]
    if datas:
        return max(set(datas), key=datas.count)
    g = remessa["gerado_em"]
    return date.fromordinal(g.toordinal() - 1) if g else None


def dias_de_emissao(remessa):
    """27/11 (usuário): TODOS os dias de faturamento das notas da remessa, em ordem. Quando a remessa de um dia não é
    gerada, a do dia seguinte leva os boletos dos dois dias (000169: 24/11 e 25/11). Antes só o dia mais comum era
    conferido e as NFs do outro dia apareciam como "sem boleto previsto" (tinham de ser marcadas à mão)."""
    datas = sorted({t["emissao"] for t in remessa["titulos"] if t["emissao"]})
    if datas:
        return datas
    dia = dia_de_emissao(remessa)
    return [dia] if dia else []


def texto_dias(dias):
    """"24/11/2026" ou "24/11/2026 e 25/11/2026" (ou "24/11, 25/11 e 26/11/2026")."""
    if not dias:
        return "—"
    if len(dias) == 1:
        return f"{dias[0]:%d/%m/%Y}"
    return ", ".join(f"{d:%d/%m}" for d in dias[:-1]) + f" e {dias[-1]:%d/%m/%Y}"


def faltando_no_cnab(esperadas, remessas, conferidas=()):
    """Notas com boleto que não estão em NENHUMA remessa CNAB (pedido do usuário, 17/11).

    A conferência de uma remessa só vê o que está dentro do arquivo; se a remessa do dia
    não foi gerada, nada avisava. `esperadas`: saída de `saude.boletos_pendentes` (já só
    notas emitidas antes de hoje: o CNAB é gerado no dia seguinte ao faturamento). Fica
    de fora: condição sem boleto, boleto conferido à mão e NF conferida à mão (OK) em
    `conferidas` (ex.: boleto gerado direto no banco, que não vai no CNAB)."""
    colunas = ["numero", "data", "destinatario", "boletos_esperados"]
    if esperadas is None or esperadas.empty or remessas is None:
        return pd.DataFrame(columns=colunas)
    no_cnab = {t["nf"] for r in remessas for t in r["titulos"] if t["nf"]}
    base = esperadas[(esperadas["boletos_esperados"] > 0)
                     & ~esperadas["situacao"].isin(["condição sem boleto", "conferido"])]
    numeros = base["numero"].astype(int)
    falta = base[~numeros.isin(no_cnab) & ~numeros.isin(set(int(n) for n in conferidas))]
    if "valor_total" in falta.columns:          # 08/12: valor pendente no card (ver valor_pendente)
        colunas = colunas + ["valor_total"]
    return falta[colunas].sort_values("numero").reset_index(drop=True)


def valor_pendente(conn, faltando):
    """08/12 (usuário): "no CNAB x boletos deve aparecer o valor pendente num card".

    Acrescenta a coluna `a_cobrar` às notas fora do CNAB: soma das DUPLICATAS do XML (é o que vai no boleto; itens
    bonificados entram no valor da NF e não no boleto). Nota sem duplicata no XML: vale o valor da NF.
    Devolve (tabela, total)."""
    if faltando is None or faltando.empty:
        return faltando, 0.0
    numeros = [int(n) for n in faltando["numero"]]
    marcas = ",".join("?" * len(numeros))
    # notas.numero é TEXT ('281534'): a chave volta como texto e precisa virar int, senão nenhuma nota era achada e valia
    # o valor da NF (com bonificação). Erro visto pelo usuário em 08/12: NF 281534 = 7 x 1.079,27 = 7.554,89, não 7.914,49.
    dups = {int(r[0]): r[1] for r in conn.execute(f"""SELECT n.numero, SUM(d.valor) FROM duplicatas d
                                 JOIN notas n ON n.id = d.nota_id
                                 WHERE n.numero IN ({marcas}) GROUP BY n.numero""", [str(n) for n in numeros])}
    tabela = faltando.copy()
    reserva = tabela["valor_total"] if "valor_total" in tabela.columns else pd.Series(0.0, index=tabela.index)
    tabela["a_cobrar"] = [float(dups[n]) if dups.get(n) else float(v or 0)
                          for n, v in zip(numeros, reserva.fillna(0))]
    return tabela, round(float(tabela["a_cobrar"].sum()), 2)


# Antes de 05/11 a pasta PEDIDOS não tinha todos os pedidos: sem o pedido não se sabe a condição de
# pagamento, e notas de outubro (281082...281190) apareceriam sem estar realmente pendentes.
CNAB_DESDE = date(2026, 11, 5)


def inicio_das_remessas(remessas, hoje, dias=30, desde=CNAB_DESDE):
    """Primeiro dia conferido: a emissão da remessa mais antiga da pasta, no máximo `dias` atrás e
    nunca antes de `desde`."""
    dias_rem = [d for d in (dia_de_emissao(r) for r in remessas or []) if d]
    limite = date.fromordinal(hoje.toordinal() - dias)
    inicio = max(min(dias_rem), limite) if dias_rem else limite
    return max(inicio, desde) if desde else inicio


def mensagem_remessa(faltando, hoje=None):
    """Texto para copiar e mandar a quem gera a remessa (usuário, 25/11; agrupado por dia em 26/11):

        Boletos impressos em 24/11

        CLIENTE | 281404 | 3B

        Boletos impressos em 25/11

        OUTRO CLIENTE | 281410 | 1B

    Um bloco por dia de emissão da NF (o boleto é impresso no mesmo dia do faturamento), uma linha por NF (ordem da
    NF), B = quantidade de boletos esperados. Vazio se não houver nota. `hoje` não é mais usado (fica por compatibilidade)."""
    if faltando is None or faltando.empty:
        return ""
    df = faltando.assign(_dia=pd.to_datetime(faltando["data"].astype(str).str[:10], errors="coerce"))
    blocos = []
    for dia, grupo in df.sort_values(["_dia", "numero"]).groupby("_dia", sort=True, dropna=False):
        titulo = f"Boletos impressos em {dia:%d/%m}" if pd.notna(dia) else "Boletos impressos (data não lida)"
        linhas = [f"{str(r.destinatario or '').strip()} | {int(r.numero)} | {int(r.boletos_esperados)}B"
                  for r in grupo.itertuples()]
        blocos.append(titulo + "\n\n" + "\n".join(linhas))
    return "\n\n".join(blocos)


# ---------------------------------------------------------------- conciliação título a título (14/12)

CONCILIADO, PENDENTE, ERRO = "conciliado", "pendente", "erro"
CNPJ_MATRIZ = "11444777000161"


def dados_para_conciliar(conn, nfs):
    """Do faturamento.db (só leitura), para as NFs dos títulos: {nf: {'status', 'emissao', 'cliente', 'dups':
    [(venc ISO, valor)]}} só da matriz, e o conjunto das NFs recusadas ativas (`devolucoes_sem_xml`)."""
    nfs = sorted({int(n) for n in nfs if n})
    notas = {}
    if nfs:
        marcas = ",".join("?" * len(nfs))
        for nf, status, data, dest, nid in conn.execute(
                f"""SELECT CAST(numero AS INTEGER), status, substr(data, 1, 10), destinatario, id FROM notas
                    WHERE CAST(numero AS INTEGER) IN ({marcas}) AND substr(chave_nfe, 7, 14) = ?""", (*nfs, CNPJ_MATRIZ)):
            atual = notas.get(int(nf))
            if atual is None or status == "AUTORIZADA":
                notas[int(nf)] = {"status": status, "emissao": data, "cliente": dest, "id": nid, "dups": []}
        ids = {v["id"]: nf for nf, v in notas.items()}
        if ids and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'duplicatas'").fetchone():
            m2 = ",".join("?" * len(ids))
            for nota_id, venc, valor in conn.execute(
                    f"SELECT nota_id, vencimento, valor FROM duplicatas WHERE nota_id IN ({m2}) ORDER BY posicao",
                    list(ids)):
                notas[ids[nota_id]]["dups"].append((str(venc)[:10], round(float(valor or 0), 2)))
    recusadas = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'devolucoes_sem_xml'").fetchone():
        recusadas = {int(r[0]) for r in conn.execute(
            "SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL AND nf_venda IS NOT NULL")}
    return notas, recusadas


def conciliar_titulos(remessa, notas, recusadas=(), repetidos=None, tratativas=None):
    """Cada título da remessa com situação (conciliado | pendente | erro) e motivo. Regras (14/12):
    - erro: linha ilegível; boleto repetido em outro arquivo; NF não encontrada (conta da Nexo Ops); NF cancelada;
      NF recusada pelo cliente (boleto precisa de tratativa: baixa ou manter); valor/vencimento que não batem com
      nenhuma parcela do XML;
    - pendente: conta da filial (998: as notas da filial não estão no banco); XML sem parcelas; NF recusada com
      tratativa registrada ainda não concluída;
    - conciliado: vencimento E valor iguais a uma parcela do XML (cada parcela casa com um título só).
    `tratativas`: {nosso_numero: (acao, texto)} da última tratativa do boleto (financeiro.db)."""
    repetidos = repetidos or {}
    tratativas = tratativas or {}
    recusadas = set(recusadas or ())
    usadas = defaultdict(list)
    linhas = []
    filial = remessa.get("conta_curta") == "998"
    for t in remessa["titulos"]:
        nf = t["nf"]
        venc = t["vencimento"].isoformat() if t["vencimento"] else None
        valor = round(t["valor"], 2) if t["valor"] is not None else None
        situacao, motivo = CONCILIADO, "parcela do XML com o mesmo vencimento e valor"
        rep = repetidos.get(chave_titulo(remessa, t))
        nota = notas.get(nf) if nf else None
        trat = tratativas.get(t["nosso_numero"])
        if venc is None or valor is None:
            situacao, motivo = ERRO, "linha ilegível (vencimento ou valor)"
        elif rep:
            situacao, motivo = ERRO, "boleto (nosso número) também em " + ", ".join(
                a for a in rep if a != remessa["arquivo"])
        elif nf is None:
            situacao, motivo = ERRO, f"documento '{t['documento']}' sem número de NF"
        elif nota is None:
            situacao, motivo = (PENDENTE, "conta da filial: a NF não está no banco da matriz") if filial else (
                ERRO, "NF não encontrada no banco (XML não importado?)")
        elif nota["status"] == "CANCELADA":
            situacao, motivo = ERRO, "NF CANCELADA com boleto registrado no banco"
        elif nf in recusadas:
            if trat and trat[0] in ACOES_CONCLUIDAS:
                situacao, motivo = CONCILIADO, f"NF recusada · tratativa: {trat[1]}"
            elif trat:
                situacao, motivo = PENDENTE, f"NF recusada · tratativa em andamento: {trat[1]}"
            else:
                situacao, motivo = ERRO, "NF recusada pelo cliente: boleto sem tratativa (baixa ou manter)"
        elif not nota["dups"]:
            situacao, motivo = PENDENTE, "XML sem parcelas (duplicatas) para comparar"
        else:
            livres = [d for i, d in enumerate(nota["dups"]) if i not in usadas[nf]]
            exato = next((i for i, d in enumerate(nota["dups"]) if i not in usadas[nf] and d[0] == venc
                          and abs(d[1] - valor) < 0.01), None)
            if exato is not None:
                usadas[nf].append(exato)
            elif any(abs(d[1] - valor) < 0.01 for d in livres):
                situacao, motivo = ERRO, "valor igual a uma parcela do XML, mas com outro vencimento"
            elif any(d[0] == venc for d in livres):
                situacao, motivo = ERRO, "vencimento igual a uma parcela do XML, mas com outro valor"
            else:
                situacao, motivo = ERRO, "nenhuma parcela do XML com este vencimento e valor"
        linhas.append({**t, "situacao": situacao, "motivo": motivo,
                       "cliente": (nota or {}).get("cliente") or "", "status_nf": (nota or {}).get("status") or ""})
    return linhas


# Tratativas do boleto (financeiro.db, `boletos_tratativas`): só REGISTRAM o que o financeiro fez no banco.
# O sistema não cancela nem emite boleto (14/12, regra do usuário).
ACOES_TRATATIVA = {
    "baixa_solicitada": "Baixa pedida ao banco",
    "baixado": "Baixado no banco",
    "mantido": "Mantido (cliente paga por este boleto)",
    "pago": "Pago pelo cliente",
    "protesto": "Em cartório / protesto",
    "aguardando_cliente": "Aguardando combinar com o cliente",
    "outro": "Outro (ver observação)",
}
ACOES_CONCLUIDAS = {"baixado", "mantido", "pago"}


def resumo_conciliacao(linhas):
    """{'registros', 'conciliados', 'pendentes', 'erros', 'motivos': {motivo resumido: quantidade}}"""
    motivos = defaultdict(int)
    for l in linhas:
        if l["situacao"] != CONCILIADO:
            motivos[re.sub(r"também em .*", "também em outro arquivo", l["motivo"])] += 1
    return {"registros": len(linhas), "conciliados": sum(l["situacao"] == CONCILIADO for l in linhas),
            "pendentes": sum(l["situacao"] == PENDENTE for l in linhas),
            "erros": sum(l["situacao"] == ERRO for l in linhas), "motivos": dict(motivos)}
