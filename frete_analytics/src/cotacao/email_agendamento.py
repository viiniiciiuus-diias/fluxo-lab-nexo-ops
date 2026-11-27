"""Rascunho do e-mail de agendamento (18/11, pedido do usuário).

O usuário escreve no UOL Email Pro pelo navegador, um e-mail por NF, com a DANFE e o XML anexados.
Cada cliente tem destinatários, assunto e corpo próprios: os modelos ficam em
data/modelos/emails_agendamento.json (fora do Git, porque têm e-mails reais).

O sistema NÃO envia nada: monta Para, Assunto e Corpo para copiar e junta os anexos numa pasta
(cópia; os originais da TEMP BKP não são mexidos) para arrastar para o e-mail.
"""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from cotacao import config

MODELOS = config.PROJECT_ROOT / "data" / "modelos" / "emails_agendamento.json"
PASTA_RASCUNHOS = config.PROJECT_ROOT / "data" / "rascunhos"
CAMPOS = ("saudacao", "nf", "oc", "cidade", "bairro", "cliente", "quantidade", "data", "data_e_hora", "data_hora",
          "hora", "nf_pallet")
# No modelo: "agendamento": false = cliente sem agenda (ex.: Colibri, e-mail de envio da NF): as NFs
# dele aparecem no rascunho sem depender da situação. "pallet": true = escolher a NF dos pallets
# (remessa CFOP 5920), que vai junto com a da venda.


def carregar_modelos(caminho=None):
    """{raiz do CNPJ: modelo}. Sem o arquivo: {} (a tela avisa)."""
    try:
        dados = json.loads(Path(caminho or MODELOS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in dados.items() if not k.startswith("_")}


def especie_do_xml(texto):
    """Espécie dos volumes no XML (<esp>PALETE</esp>, <esp>CXS</esp>). Sem: ''."""
    m = re.search(r"<esp>([^<]*)</esp>", texto or "")
    return m.group(1).strip().upper() if m else ""


def quantidade(volumes, especie):
    """8 + 'CXS' -> '8 caixas'; 5 + 'PALETE' -> '5 pallets' (como o usuário escreve); 1 -> singular."""
    if volumes is None or pd.isna(volumes):
        return ""
    n = int(volumes)
    esp = (especie or "").upper()
    if esp.startswith(("PALET", "PALLET")):
        nome = ("pallet", "pallets")
    elif esp.startswith(("CX", "CAIXA")) or not esp:
        nome = ("caixa", "caixas")
    else:
        nome = (esp.lower(), esp.lower())
    return f"{n} {nome[0] if n == 1 else nome[1]}"


def saudacao(agora=None):
    """'bom dia' antes do meio-dia, 'boa tarde' até as 18h, 'boa noite' depois (decisão de 18/11:
    o modelo do usuário diz 'bom dia'; à tarde ficaria estranho)."""
    h = (agora or datetime.now()).hour
    return "bom dia" if h < 12 else "boa tarde" if h < 18 else "boa noite"


def _hora(hora):
    """'14:00' -> '14h00'; '' -> ''."""
    hora = (hora or "").strip()
    if not hora:
        return ""
    h, _, m = hora.partition(":")
    return f"{int(h):02d}h{int(m or 0):02d}"


def montar(modelo, nf, oc="", cidade="", volumes=None, especie="", data_agendada=None, hora="", agora=None,
           bairro="", nf_pallet=None):
    """Rascunho {para, cc, assunto, corpo, faltando}. O que faltar (OC, data, bairro, NF dos pallets)
    vira [entre colchetes] no texto e entra em `faltando`, para a tela avisar antes de copiar.
    Só conta como faltando o campo que o modelo usa (o e-mail da Colibri não tem data)."""
    usados = set(re.findall(r"\{(\w+)\}", (modelo.get("assunto") or "") + (modelo.get("corpo") or "")))
    faltando = []
    data = ""
    if data_agendada is not None and not pd.isna(data_agendada) and data_agendada != "":
        data = pd.Timestamp(data_agendada).strftime("%d/%m")
    else:
        data = "[data]"
        if usados & {"data", "data_e_hora", "data_hora"}:
            faltando.append("data agendada")
    h = _hora(hora)
    if not oc and "oc" in usados:
        faltando.append("OC do cliente")
    qtd = quantidade(volumes, especie)
    if not qtd and "quantidade" in usados:
        faltando.append("quantidade")
    bairro = (bairro or "").strip().upper()
    if not bairro and "bairro" in usados:
        faltando.append("bairro")
    sem_pallet = nf_pallet is None or pd.isna(nf_pallet)
    if sem_pallet and "nf_pallet" in usados:
        faltando.append("NF dos pallets")
    valores = {
        "saudacao": saudacao(agora), "nf": str(int(nf)), "oc": oc or "[OC]",
        "cidade": (cidade or "").strip().upper(), "bairro": bairro or "[bairro]", "cliente": modelo.get("nome", ""),
        "quantidade": qtd or "[quantidade]", "data": data, "hora": h,
        "data_e_hora": f"{data} as {h}" if h else data,      # "as" como no modelo do usuário
        "data_hora": f"{data} - {h}" if h else data,
        "nf_pallet": "[NF dos pallets]" if sem_pallet else str(int(nf_pallet)),
    }

    def preencher(texto):
        return re.sub(r"\{(\w+)\}", lambda m: valores.get(m.group(1), m.group(0)), texto or "")

    return {"para": modelo.get("para", ""), "cc": modelo.get("cc", ""),
            "assunto": preencher(modelo.get("assunto")), "corpo": preencher(modelo.get("corpo")),
            "faltando": faltando}


def arquivos_da_nf(nf, pasta=None):
    """{'DANFE': caminho ou None, 'XML': caminho ou None} na TEMP BKP (nomes do renomeador)."""
    pasta = Path(pasta or config.pasta_temp_bkp())
    nomes = {"DANFE": f"NF {int(nf):09d}.pdf", "XML": f"XML {int(nf):09d}.xml"}
    return {k: (pasta / n if (pasta / n).exists() else None) for k, n in nomes.items()}


def preparar_anexos(nf, origem=None, destino=None, outras_nfs=()):
    """Copia DANFE e XML para data/rascunhos/NF 000281234/ e devolve (pasta, copiados, faltando).
    `outras_nfs` (ex.: a NF dos pallets) vão para a mesma pasta.

    Cópia, nunca mover: a TEMP BKP é a fonte oficial (só leitura). Arquivo igual já copiado não é
    copiado de novo; nunca sobrescreve um diferente (ganha _v2)."""
    pasta = Path(destino or PASTA_RASCUNHOS) / f"NF {int(nf):09d}"
    pasta.mkdir(parents=True, exist_ok=True)
    copiados, faltando = [], []
    varias = bool(outras_nfs)
    arquivos = [(numero, tipo, arq) for numero in [nf, *outras_nfs]
                for tipo, arq in arquivos_da_nf(numero, origem).items()]
    for numero, tipo, origem_arq in arquivos:
        if origem_arq is None:
            faltando.append(f"{tipo} {int(numero)}" if varias else tipo)
            continue
        alvo = pasta / origem_arq.name
        if alvo.exists() and alvo.stat().st_size == origem_arq.stat().st_size:
            copiados.append(alvo)
            continue
        n = 2
        while alvo.exists():
            alvo = pasta / f"{origem_arq.stem}_v{n}{origem_arq.suffix}"
            n += 1
        shutil.copy2(origem_arq, alvo)
        copiados.append(alvo)
    return pasta, copiados, faltando


def especie_da_nf(nf, pasta=None):
    """Espécie dos volumes lida do XML da NF (TEMP BKP). Sem o XML: ''."""
    arq = arquivos_da_nf(nf, pasta)["XML"]
    if arq is None:
        return ""
    try:
        return especie_do_xml(arq.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return ""
