"""Ensaio do lote de boletos: mostra páginas -> NF -> nome, SEM gravar nada.

Uso (na pasta renomeador_notas):
    venv\\Scripts\\python ensaiar_lote_boleto.py "C:\\TEMP\\LOTES BOLETO\\lote.pdf"
Sem arquivo: ensaia os PDFs de C:\\TEMP\\LOTES BOLETO que ainda não começam
com "LOTE " / "REPETIDO " (os que ainda não foram separados).

Só lê: não renomeia, não copia, não escreve no log do renomeador.
"""
import glob
import os
import sys

import lote_boleto
import lote_danfe
import renomear_notas as rn


def ensaiar(caminho):
    print("=" * 70)
    print(os.path.basename(caminho))
    textos = lote_danfe.ler_paginas(caminho)
    analise = rn.analisar_lote_boleto(textos)
    print(f"{len(textos)} página(s), {len(analise['grupos'])} nota(s), "
          f"sha256 {lote_danfe.hash_arquivo(caminho)[:12]}")

    print()
    print(" página | NF lida    | parcela | pagador")
    for numero, texto in enumerate(textos, start=1):
        info = lote_boleto.info_pagina(
            texto, rn.extrair_nf_boleto, rn.extrair_razao_boleto, rn.eh_boleto)
        parcela = f"{info['parcela']:02d}" if info["parcela"] is not None else "-"
        print(f" {numero:>6} | {info['nf'] or '(não achada)':<10} | {parcela:<7} | {info['razao']}")

    print()
    for linha in rn.previa_lote_boleto(analise):
        print("  " + linha)

    if analise["problemas"]:
        print("\nPROBLEMAS (o lote NÃO seria separado):")
        for p in analise["problemas"]:
            print("  - " + p)
    elif len({int(g["nf"]) for g in analise["grupos"]}) < 2:
        print("\nUma nota só: seria tratado como boleto avulso (como hoje).")
    else:
        anterior = rn.lotes_registrados(rn.REGISTRO_LOTES_BOLETO).get(
            lote_danfe.hash_arquivo(caminho))
        if anterior:
            print(f"\nEste arquivo já foi separado antes ({anterior.split(';')[0]}): não seria separado de novo.")
        else:
            print(f"\nSeria separado em {len(analise['grupos'])} PDFs na pasta BOLETOS; "
                  f"o original iria para {rn.PASTA_LOTES_BOLETO}.")
    print(f"(DRY_RUN_LOTE_BOLETO hoje = {rn.DRY_RUN_LOTE_BOLETO}: "
          f"{'só prévia no log' if rn.DRY_RUN_LOTE_BOLETO else 'separa de verdade'})")


def main(argumentos):
    if argumentos:
        arquivos = argumentos
    else:
        arquivos = [
            c for c in sorted(glob.glob(os.path.join(rn.PASTA_LOTES_BOLETO, "*.pdf")))
            if not os.path.basename(c).upper().startswith(("LOTE ", "REPETIDO "))
        ]
        if not arquivos:
            print(f"Nenhum PDF para ensaiar em {rn.PASTA_LOTES_BOLETO}.")
    for caminho in arquivos:
        ensaiar(caminho)


if __name__ == "__main__":
    main(sys.argv[1:])
