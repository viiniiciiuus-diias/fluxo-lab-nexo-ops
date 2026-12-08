"""Inicia o Portal Nexo Ops sem nenhuma janela e cuida para que continue no ar.

Sobe 4 programas escondidos e reinicia o que cair:
  - portal      login, menu e administração (127.0.0.1:8500)
  - faturamento painel analise_faturamento   (127.0.0.1:8501, em /faturamento)
  - fretes      painel frete_analytics       (127.0.0.1:8502, em /fretes)
  - caddy       porta de entrada HTTPS da rede (443) -> os três acima
  - avisos      notificação do Windows quando um pedido é liberado para faturar (27/11; sem porta)
Os painéis só escutam 127.0.0.1: pela rede, só se chega pelo Caddy, com login.

Roda com pythonw.exe (sem janela). Abre sozinho quando o Windows entra (atalho
"Nexo Ops Portal.vbs" na pasta Inicializar). Só uma cópia roda por vez.
Para parar: parar_portal.pyw. O que acontece fica em logs\\inicializador.log.
"""
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PROJETOS = RAIZ.parent
DADOS = RAIZ / "data"
LOGS = RAIZ / "logs"
SINAL_PARAR = DADOS / "parar.flag"
CADDYFILE = DADOS / "Caddyfile"
CERTIFICADO = RAIZ / "certificado" / "Portal-raiz.crt"
SEM_JANELA = 0x08000000  # CREATE_NO_WINDOW

LOGS.mkdir(exist_ok=True)
DADOS.mkdir(exist_ok=True)


def log(texto):
    with open(LOGS / "inicializador.log", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}\n")


def aviso(texto):
    """Caixa de mensagem sem travar o inicializador (o único aviso visível)."""
    threading.Thread(target=lambda: ctypes.windll.user32.MessageBoxW(0, texto, "Portal Nexo Ops", 0x30 | 0x40000),
                     daemon=True).start()


def porta_em_uso(porta):
    for familia, endereco in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(familia) as s:
                s.settimeout(0.3)
                if s.connect_ex((endereco, porta)) == 0:
                    return True
        except OSError:
            pass
    return False


def enderecos():
    """Nomes e IPs pelos quais os outros PCs podem chamar esta máquina."""
    nome = socket.gethostname().lower()
    ips = set()
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    return [nome, "localhost", "127.0.0.1", *sorted(ips - {"127.0.0.1"})]


def escrever_caddyfile():
    barra = lambda p: str(p).replace("\\", "/")  # noqa: E731
    sites = ", ".join(f"https://{e}" for e in enderecos())
    rotas = ""
    for app, porta in (("faturamento", 8501), ("fretes", 8502)):
        rotas += f"""
	@{app} path /{app} /{app}/*
	handle @{app} {{
		forward_auth 127.0.0.1:8500 {{
			uri /interno/autorizar?app={app}
			# a pergunta ao portal é uma requisição comum, não um websocket
			header_up -Connection
			header_up -Upgrade
			header_up -Sec-Websocket-Key
			header_up -Sec-Websocket-Version
			header_up -Sec-Websocket-Extensions
			header_up -Sec-Websocket-Protocol
		}}
		reverse_proxy 127.0.0.1:{porta}
	}}
"""
    texto = f"""# Gerado por iniciar_portal.pyw a cada início (não edite: as mudanças se perdem).
{{
	admin off
	skip_install_trust
	storage file_system {barra(DADOS / "caddy")}
	log {{
		output file {barra(LOGS / "caddy.log")} {{
			roll_size 5MiB
			roll_keep 5
		}}
	}}
}}

{sites} {{
	tls internal
	encode zstd gzip
	header {{
		X-Content-Type-Options "nosniff"
		Referrer-Policy "same-origin"
		# 27/11: "?" = só quando o portal não mandar o seu (o mapa do estoque libera a câmera para ler QR)
		?Permissions-Policy "camera=(), microphone=(), geolocation=()"
		-Server
	}}
	log {{
		output file {barra(LOGS / "acessos_http.log")} {{
			roll_size 10MiB
			roll_keep 10
		}}
	}}
	handle /interno/* {{
		respond 404
	}}
{rotas}
	handle {{
		reverse_proxy 127.0.0.1:8500
	}}
}}
"""
    CADDYFILE.write_text(texto, encoding="utf-8")


def programas():
    streamlit = ["-m", "streamlit", "run", None, "--server.address", "127.0.0.1", "--server.port", None,
                 "--server.baseUrlPath", None, "--server.headless", "true",
                 "--client.showSidebarNavigation", "false", "--browser.gatherUsageStats", "false"]

    def painel(pasta, script, porta, caminho):
        args = list(streamlit)
        args[3], args[7], args[9] = script, str(porta), caminho
        return {"cmd": [str(PROJETOS / pasta / "venv" / "Scripts" / "python.exe"), *args],
                "cwd": PROJETOS / pasta, "porta": porta}

    return {
        "portal": {"cmd": [str(RAIZ / "venv" / "Scripts" / "python.exe"), "-m", "servidor.app"],
                   "cwd": RAIZ, "porta": 8500},
        "faturamento": painel("analise_faturamento", "dashboard/app.py", 8501, "faturamento"),
        "fretes": painel("frete_analytics", "src/app.py", 8502, "fretes"),
        "caddy": {"cmd": [str(RAIZ / "bin" / "caddy.exe"), "run", "--config", str(CADDYFILE),
                          "--adapter", "caddyfile"], "cwd": RAIZ, "porta": 443},
        # 27/11 (usuário): aviso do Windows de pedido liberado para faturar (analise_faturamento/scripts/avisar_liberados.py)
        "avisos": {"cmd": [str(PROJETOS / "analise_faturamento" / "venv" / "Scripts" / "python.exe"), "-m",
                           "scripts.avisar_liberados"], "cwd": PROJETOS / "analise_faturamento", "porta": None},
    }


class Processo:
    def __init__(self, nome, definicao):
        self.nome, self.d = nome, definicao
        self.proc, self.iniciado, self.espera, self.proxima = None, 0, 5, 0

    def iniciar(self):
        arquivo = LOGS / f"{self.nome}.log"
        if arquivo.exists() and arquivo.stat().st_size > 5 * 1024 * 1024:
            shutil.move(arquivo, arquivo.with_suffix(".log.1"))
        saida = open(arquivo, "a", encoding="utf-8")
        saida.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} iniciando {self.nome}\n")
        saida.flush()
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        env.pop("CR_SEM_LOGIN", None)
        self.proc = subprocess.Popen(self.d["cmd"], cwd=self.d["cwd"], stdout=saida, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, creationflags=SEM_JANELA, env=env)
        saida.close()
        self.iniciado = time.time()
        log(f"{self.nome}: iniciado (pid {self.proc.pid})")

    def vigiar(self):
        if self.proc is None or self.proc.poll() is None:
            if self.proc and time.time() - self.iniciado > 300:
                self.espera = 5  # ficou 5 min de pé: volta a reiniciar rápido se cair
            return
        if not self.proxima:
            log(f"{self.nome}: parou (código {self.proc.returncode}); reinicia em {self.espera} s")
            self.proxima = time.time() + self.espera
            self.espera = min(self.espera * 2, 120)
        elif time.time() >= self.proxima:
            self.proxima = 0
            self.iniciar()

    def parar(self):
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=SEM_JANELA)
            log(f"{self.nome}: parado")


def exportar_certificado():
    raiz = DADOS / "caddy" / "pki" / "authorities" / "local" / "root.crt"
    if raiz.exists() and (not CERTIFICADO.exists() or CERTIFICADO.read_bytes() != raiz.read_bytes()):
        CERTIFICADO.parent.mkdir(exist_ok=True)
        shutil.copyfile(raiz, CERTIFICADO)
        log(f"certificado raiz copiado para {CERTIFICADO}")


ENDERECO = "http://localhost:8500/"


def abrir_navegador():
    os.startfile(ENDERECO)


def abrir_quando_pronto():
    """Abre o portal no navegador assim que o Caddy e o login estiverem no ar."""
    for _ in range(60):
        if porta_em_uso(443) and porta_em_uso(8500):
            abrir_navegador()
            return
        time.sleep(1)
    log("aviso: o portal não ficou pronto em 60 s; navegador não aberto")


def main():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\CR_Portal_inicializador")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS: já está rodando
        abrir_navegador()  # duplo clique com o portal já no ar: só abre o endereço
        return
    SINAL_PARAR.unlink(missing_ok=True)
    log("inicializador: começando")
    escrever_caddyfile()
    todos = {n: Processo(n, d) for n, d in programas().items()}
    ocupadas = [f"{n} ({p.d['porta']})" for n, p in todos.items() if p.d["porta"] and porta_em_uso(p.d["porta"])]
    if ocupadas:
        log(f"portas já em uso: {', '.join(ocupadas)}")
        aviso("Não foi possível iniciar o Portal Nexo Ops: já tem programa usando a porta de "
              + ", ".join(ocupadas) + ".\n\nFeche as janelas antigas dos painéis (Nexo Ops - Dashboard..., "
              "Nexo Ops - Frete Analytics...) e abra o portal de novo.")
        return
    for nome in ("portal", "faturamento", "fretes", "caddy", "avisos"):
        todos[nome].iniciar()
    estado = {n: p.proc.pid for n, p in todos.items()}
    (DADOS / "estado.json").write_text(json.dumps({"inicio": datetime.now().isoformat(timespec="seconds"),
                                                   "pids": estado, "inicializador": os.getpid()}), encoding="utf-8")
    exportado = False
    threading.Thread(target=abrir_quando_pronto, daemon=True).start()
    try:
        while not SINAL_PARAR.exists():
            for p in todos.values():
                p.vigiar()
            if not exportado and time.time() - todos["caddy"].iniciado > 5:
                exportar_certificado()
                exportado = True
            time.sleep(3)
    finally:
        for p in todos.values():
            p.parar()
        SINAL_PARAR.unlink(missing_ok=True)
        log("inicializador: encerrado")
    del mutex


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:  # pythonw não tem onde mostrar erro: vai para o log
        log(f"ERRO: {erro!r}")
        aviso(f"Portal Nexo Ops: erro ao iniciar ({erro}). Veja portal\\logs\\inicializador.log.")
        sys.exit(1)
