"""Troca, no código copiado para o portfólio, todo termo real por um fictício.

Usado uma vez para montar o portfólio a partir dos sistemas reais (só código: nenhum dado
foi copiado). Fica no repositório para mostrar COMO a anonimização foi feita; a lista de
termos reais NÃO está aqui (ela própria seria dado sensível): o script lê um arquivo
local, fora do repositório, passado como argumento.

Uso:  python ferramentas/anonimizar.py <arquivo_de_trocas.json> [pasta]

O arquivo de trocas é uma lista de pares [regex, troca], aplicados em ordem.
Quebras de linha (CRLF/LF) são preservadas: o arquivo é lido e gravado em bytes.
"""
import json
import re
import sys
from pathlib import Path

EXTENSOES = {".py", ".pyw", ".html", ".css", ".js", ".toml", ".txt", ".md", ".bat", ".json", ".cfg", ".ini",
             ".gitignore", ".sh", ".yml", ".yaml"}
IGNORAR = {"vendor", ".git", "venv", ".venv", "__pycache__", "demo_dados", "ferramentas"}


def arquivos(pasta):
    for p in Path(pasta).rglob("*"):
        if p.is_file() and not (set(p.parts) & IGNORAR) and (p.suffix.lower() in EXTENSOES or p.name in EXTENSOES):
            if p.suffix.lower() == ".geojson":
                continue
            yield p


def main():
    trocas = [(re.compile(a), b) for a, b in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))]
    pasta = sys.argv[2] if len(sys.argv) > 2 else "."
    mudados = 0
    for arq in arquivos(pasta):
        bruto = arq.read_bytes()
        try:
            texto, cod = bruto.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            texto, cod = bruto.decode("cp1252"), "cp1252"
        novo = texto
        for regex, troca in trocas:
            novo = regex.sub(troca, novo)
        if novo != texto:
            arq.write_bytes(novo.encode(cod))
            mudados += 1
    print(f"{mudados} arquivo(s) alterado(s)")


if __name__ == "__main__":
    main()
