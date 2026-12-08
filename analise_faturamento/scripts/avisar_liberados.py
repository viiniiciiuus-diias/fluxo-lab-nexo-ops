"""Notificação do Windows quando a logística libera um pedido para faturamento (27/11, pedido do usuário:
"sempre que aparecer um pedido novo para faturar, aviso nas notificações do Windows, como qualquer outro").

Fica rodando escondido NESTE computador (o portal liga junto: `portal/iniciar_portal.pyw`) e, a cada 20 s, olha no
banco (SÓ LEITURA) se há liberação nova (`separacao_eventos`, etapa "entregue", não desfeita). Para cada uma mostra uma
notificação: pedido, cliente, transporte e quem conferiu; clicar abre o pedido no Faturar. Várias de uma vez: uma
notificação só, com a lista.

- Na 1ª vez começa do que já existe (não avisa as liberações antigas). O último aviso fica em
  `data/avisos_liberados.json`; o log em `logs/avisos_liberados.log`.
- A notificação é feita pelo próprio Windows (PowerShell + API de notificações do Windows 10), sem programa novo e sem
  internet. Ela aparece com o nome "Windows PowerShell" (é quem mostra), som padrão, e fica na Central de Notificações.
- `--simular`: só escreve no terminal o que avisaria (não mostra nada). `--teste`: mostra uma notificação de teste.
- Uma cópia só por vez (mutex). Na homologação (`CR_HOMOLOGACAO=1`) não roda.
"""
import argparse
import base64
import ctypes
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

RAIZ = Path(__file__).resolve().parents[1]
BANCO = RAIZ / "data" / "faturamento.db"
ESTADO = RAIZ / "data" / "avisos_liberados.json"
LOG = RAIZ / "logs" / "avisos_liberados.log"
INTERVALO_S = 20
ENDERECO_FATURAR = "http://localhost:8500/faturamento/Faturar?numero={numero}"
# quem mostra a notificação: o Windows PowerShell já é registrado no Windows (não precisa instalar nada)
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
SEM_JANELA = 0x08000000
ENVIO = {"NOSSO CARRO": "Nosso carro", "TRANSPORTADORA": "Transportadora", "CORREIOS": "Correios",
         "RETIRADA": "Retirada", "A DEFINIR": "Transporte a definir"}


def log(texto):
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}\n")


def conectar(banco=None):
    return closing(sqlite3.connect(f"file:{banco or BANCO}?mode=ro", uri=True, timeout=30))


def ultimo_id(conn):
    r = conn.execute("SELECT MAX(id) FROM separacao_eventos").fetchone()
    return int(r[0] or 0)


def liberacoes_novas(conn, depois_de):
    """Liberações (etapa 'entregue', não desfeitas) com id maior que `depois_de`, com cliente, transporte e conferente."""
    linhas = conn.execute(
        """SELECT e.id, e.numero, e.quando, e.por,
                  (SELECT nome_cliente FROM pedidos_pdf p WHERE p.numero = e.numero ORDER BY versao DESC LIMIT 1),
                  (SELECT envio FROM separacao_mensagens m WHERE m.numero = e.numero AND m.desfeito_em IS NULL
                     ORDER BY m.id DESC LIMIT 1),
                  (SELECT separador FROM separacao_mensagens m WHERE m.numero = e.numero AND m.desfeito_em IS NULL
                     ORDER BY m.id DESC LIMIT 1)
           FROM separacao_eventos e
           WHERE e.etapa = 'entregue' AND e.desfeito_em IS NULL AND e.id > ?
           ORDER BY e.id""", (int(depois_de),)).fetchall()
    return [{"id": i, "pedido": int(n), "quando": q, "por": por or "", "cliente": (c or "").strip(),
             "envio": ENVIO.get((env or "").upper(), env or ""), "conferiu": sep or ""}
            for i, n, q, por, c, env, sep in linhas]


def montar_xml(novos):
    """XML da notificação (formato do Windows 10). Uma liberação: detalhes e clique abre o pedido; várias: a lista."""
    if len(novos) == 1:
        n = novos[0]
        titulo = f"Pedido {n['pedido']} liberado para faturar"
        linha1 = n["cliente"] or "cliente ainda não lido (PDF do pedido)"
        linha2 = " · ".join(x for x in (n["envio"], f"conferido por {n['conferiu']}" if n["conferiu"] else "") if x)
        link = ENDERECO_FATURAR.format(numero=n["pedido"])
    else:
        titulo = f"{len(novos)} pedidos liberados para faturar"
        linha1 = ", ".join(str(n["pedido"]) for n in novos[:8]) + ("…" if len(novos) > 8 else "")
        linha2 = "; ".join(n["cliente"][:28] for n in novos[:3] if n["cliente"])
        link = "http://localhost:8500/faturamento/Faturar"
    textos = "".join(f"<text>{escape(t)}</text>" for t in (titulo, linha1, linha2) if t)
    return (f'<toast activationType="protocol" launch={quoteattr(link)} scenario="default">'
            f'<visual><binding template="ToastGeneric">{textos}</binding></visual>'
            f'<audio src="ms-winsoundevent:Notification.Default"/></toast>')


def mostrar(xml):
    """Mostra a notificação pelo Windows (PowerShell + Windows.UI.Notifications). Devolve True se deu certo."""
    dados = base64.b64encode(xml.encode("utf-8")).decode("ascii")
    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{dados}'))
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xml)
$aviso = [Windows.UI.Notifications.ToastNotification]::new($doc)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($aviso)
"""
    cmd = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-EncodedCommand", cmd], capture_output=True, text=True, timeout=60, creationflags=SEM_JANELA)
    if r.returncode != 0:
        log(f"erro ao mostrar a notificação: {(r.stderr or r.stdout).strip()[:300]}")
        return False
    return True


def ler_estado():
    try:
        return int(json.loads(ESTADO.read_text(encoding="utf-8"))["ultimo_id"])
    except (OSError, ValueError, KeyError):
        return None


def gravar_estado(ultimo):
    tmp = ESTADO.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ultimo_id": int(ultimo), "atualizado_em": datetime.now().isoformat(timespec="seconds")}),
                   encoding="utf-8")
    os.replace(tmp, ESTADO)


def uma_rodada(simular=False, banco=None, mostrar_aviso=mostrar):
    """Olha o banco uma vez e avisa o que for novo. Devolve a lista avisada."""
    with conectar(banco) as conn:
        ultimo = ler_estado()
        if ultimo is None:                     # 1ª vez: começa do que já existe (não avisa o passado)
            ultimo = ultimo_id(conn)
            if not simular:
                gravar_estado(ultimo)
            log(f"começando do evento {ultimo}")
            return []
        novos = liberacoes_novas(conn, ultimo)
    if not novos:
        return []
    texto = ", ".join(f"{n['pedido']} ({n['cliente'][:30]})" for n in novos)
    if simular:
        print(f"avisaria: {texto}")
        return novos
    if mostrar_aviso(montar_xml(novos)):
        log(f"avisado: {texto}")
        gravar_estado(max(n["id"] for n in novos))     # só avança se a notificação saiu (senão tenta de novo)
    return novos


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simular", action="store_true", help="só escreve o que avisaria")
    ap.add_argument("--teste", action="store_true", help="mostra uma notificação de teste e sai")
    a = ap.parse_args()
    if os.environ.get("CR_HOMOLOGACAO") == "1":
        print("homologação: os avisos do Windows não rodam aqui")
        return
    if a.teste:
        ok = mostrar(montar_xml([{"id": 0, "pedido": 123456, "cliente": "TESTE DO AVISO (pode ignorar)",
                                  "envio": "Nosso carro", "conferiu": "Sistema", "quando": "", "por": ""}]))
        print("notificação de teste mostrada" if ok else "não consegui mostrar (veja logs/avisos_liberados.log)")
        return
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\CR_AvisosLiberados")
    if ctypes.windll.kernel32.GetLastError() == 183:      # já há uma cópia rodando
        return
    log("avisos de pedido liberado: ligado")
    while True:
        try:
            uma_rodada(a.simular)
        except Exception as erro:          # banco ocupado, rede: tenta de novo na próxima volta
            log(f"falha nesta volta: {type(erro).__name__}: {erro}")
        time.sleep(INTERVALO_S)
    del mutex


if __name__ == "__main__":
    sys.exit(main())
