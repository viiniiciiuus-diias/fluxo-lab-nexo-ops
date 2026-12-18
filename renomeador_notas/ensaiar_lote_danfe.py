"""Ensaio do lote de DANFEs: mostra páginas -> NF -> nome, SEM gravar nada.

Uso (na pasta renomeador_notas):
    venv\\Scripts\\python ensaiar_lote_danfe.py "C:\\TEMP\\arquivo do lote.pdf"
Sem arquivo: ensaia todo PDF de C:\\TEMP com mais de uma página que ainda não
foi renomeado (não começa com "NF ").

Só lê: não renomeia, não copia, não escreve no log do renomeador.
"""
import glob
import os
import sys

import lote_danfe
import renomear_notas as rn


def ensaiar(caminho):
    print("=" * 70)
    print(os.path.basename(caminho))
    textos = lote_danfe.ler_paginas(caminho)
    analise = lote_danfe.analisar(textos)
    print(f"{len(textos)} página(s), {len(analise['grupos'])} nota(s), "
          f"sha256 {lote_danfe.hash_arquivo(caminho)[:12]}")

    print()
    print(" página | NF lida    | folha | emitente")
    for numero, texto in enumerate(textos, start=1):
        info = lote_danfe.info_pagina(texto)
        folha = f"{info['folha']}/{info['total']}" if info["folha"] else "-"
        print(f" {numero:>6} | {info['nf'] or '(não achada)':<10} | {folha:<5} | {info['emitente'] or '-'}")

    print()
    for linha in rn.previa_lote(analise):
        print("  " + linha)

    if analise["problemas"]:
        print("\nPROBLEMAS (o lote NÃO seria separado):")
        for p in analise["problemas"]:
            print("  - " + p)
    elif len({int(g["nf"]) for g in analise["grupos"]}) < 2:
        print("\nUma nota só: seria tratada como DANFE avulsa (como hoje).")
    else:
        anterior = rn.lotes_registrados().get(lote_danfe.hash_arquivo(caminho))
        if anterior:
            print(f"\nEste arquivo já foi separado antes ({anterior.split(';')[0]}): não seria separado de novo.")
        else:
            print(f"\nSeria separado em {len(analise['grupos'])} PDFs; o original iria para {rn.PASTA_LOTES}.")
    print(f"(DRY_RUN_LOTE hoje = {rn.DRY_RUN_LOTE}: {'só prévia no log' if rn.DRY_RUN_LOTE else 'separa de verdade'})")


def main(argumentos):
    if argumentos:
        arquivos = argumentos
    else:
        arquivos = []
        for caminho in sorted(glob.glob(os.path.join(rn.PASTA, "*.pdf"))):
            if rn.arquivo_ja_processado(os.path.basename(caminho)):
                continue
            try:
                if len(lote_danfe.ler_paginas(caminho)) > 1:
                    arquivos.append(caminho)
            except Exception:
                pass
        if not arquivos:
            print(f"Nenhum PDF de várias páginas ainda sem nome em {rn.PASTA}.")
    for caminho in arquivos:
        ensaiar(caminho)


if __name__ == "__main__":
    main(sys.argv[1:])
