"""Grava as linhas aprovadas na FRETES MENSAIS usando o PRÓPRIO EXCEL (xlwings).

Por que pelo Excel: a planilha tem 4 tabelas dinâmicas, segmentação e modelo de
dados, que o openpyxl destruiria ao salvar.

Segurança (regras do projeto):
- não grava se a planilha estiver aberta (arquivo de trava "~$..." na pasta);
- backup da planilha inteira antes (data/backups);
- só ACRESCENTA linhas no fim das tabelas "Base" (aba Fretes) e
  "historico_cotacoes", e confere que cada célula escrita está vazia;
- colunas de fórmula (MÊS, ANO, REGIAO, Cliente) ficam com o Excel: se a tabela
  não preencher sozinha, copia a fórmula da linha de cima;
- exceção (pedido do usuário, 10/11): CORREÇÃO da TRANSPORTADORA (e, se
  informado, do VALOR DO FRETE) de NF já lançada, trocada por carta de
  correção. Só grava se a célula ainda tiver exatamente o valor mostrado na
  prévia; senão não salva nada;
- exceção (pedido do usuário, 25/11): APAGAR a linha da aba Fretes de NF que foi
  CANCELADA depois de lançada (refaturada com outro número). Só a linha
  confirmada na prévia, achada pela NF (exatamente uma), e só se TRANSPORTADORA e
  VALOR DO FRETE ainda forem os da prévia; senão não salva nada. Cada linha
  apagada vai para data/logs/planilha_linhas_apagadas.log (sem nome de cliente);
- qualquer erro: fecha SEM salvar (a planilha fica como estava);
- antes de salvar: "Atualizar tudo" do Excel (tabelas dinâmicas da aba
  Analise e modelo de dados), para a planilha já sair com todas as abas em dia
  (pedido do usuário, 10/11);
- depois de salvar: confere que tabelas dinâmicas, segmentação e modelo de
  dados continuam no arquivo.

Uso (a página chama isto num processo separado, por causa do Excel/COM):
    python -m cotacao.gravar_planilha --planilha "X.xlsx" --linhas linhas.json [--simular]
"""
import argparse
import json
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cotacao import config  # noqa: E402
from cotacao.atualizador import FORMULAS_FRETES, FORMULAS_HISTORICO  # noqa: E402

TABELAS = {
    "fretes": ("Fretes", "Base", FORMULAS_FRETES),
    "historico": ("historico_cotacoes", "historico_cotacoes", FORMULAS_HISTORICO),
}


class PlanilhaAberta(Exception):
    pass


def arquivo_trava(caminho):
    caminho = Path(caminho)
    return caminho.with_name("~$" + caminho.name)


def estrutura(caminho):
    """Partes do arquivo que não podem sumir: tabelas dinâmicas, segmentação, modelo de dados."""
    with zipfile.ZipFile(caminho) as z:
        nomes = z.namelist()
    return {
        "tabelas_dinamicas": sum(1 for n in nomes if n.startswith("xl/pivotTables/") and n.endswith(".xml")),
        "caches": sum(1 for n in nomes if n.startswith("xl/pivotCache/pivotCacheDefinition")),
        "segmentacao": sum(1 for n in nomes if n.startswith("xl/slicers/") or n.startswith("xl/slicerCaches/")),
        "modelo_de_dados": sum(1 for n in nomes if n.startswith("xl/model/")),
        "tabelas": sum(1 for n in nomes if n.startswith("xl/tables/")),
    }


def fazer_backup(caminho, pasta=None):
    pasta = Path(pasta or config.PASTA_BACKUPS)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{Path(caminho).stem}_antes_atualizador_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    shutil.copy2(caminho, destino)
    return destino


def _valor_excel(coluna, valor):
    """Datas viram o número de série do Excel (dias desde 30/12/1899): assim não há
    conversão de fuso horário na passagem Python -> Excel (em 06/11 a data saiu
    "03:00" ao passar datetime). O formato dd/mm/aaaa vem da própria coluna."""
    if valor is None:
        return None
    if coluna == "DATA":
        dia = datetime.fromisoformat(str(valor)[:10]).date()
        return (dia - datetime(1899, 12, 30).date()).days
    return valor


def _gravar_tabela(wb, aba, nome_tabela, formulas, linhas):
    lo = wb.sheets[aba].api.ListObjects(nome_tabela)
    cabecalho = [str(c.Value).strip() if c.Value is not None else "" for c in lo.HeaderRowRange.Cells]
    ultima = lo.ListRows(lo.ListRows.Count).Range if lo.ListRows.Count else None
    formula_r1c1 = {}
    if ultima is not None:
        for i, h in enumerate(cabecalho, start=1):
            if h in formulas and ultima.Cells(1, i).HasFormula:
                formula_r1c1[h] = ultima.Cells(1, i).FormulaR1C1
    for linha in linhas:
        nova = lo.ListRows.Add().Range
        for i, h in enumerate(cabecalho, start=1):
            cel = nova.Cells(1, i)
            if h in formulas:
                if not cel.HasFormula and h in formula_r1c1:
                    cel.FormulaR1C1 = formula_r1c1[h]
                continue
            valor = _valor_excel(h, linha.get(h))
            if valor is None:
                continue
            if cel.Value not in (None, ""):
                raise RuntimeError(f"{aba}: célula {cel.Address} não está vazia; nada foi salvo.")
            cel.Value = valor
    return len(linhas)


def _mesmo_valor(atual, esperado):
    if esperado in (None, ""):
        return atual in (None, "")
    if isinstance(esperado, (int, float)):
        try:
            return abs(float(atual) - float(esperado)) < 0.005
        except (TypeError, ValueError):
            return False
    return str(atual or "").strip().upper() == str(esperado).strip().upper()


def _corrigir_fretes(wb, correcoes):
    """Troca TRANSPORTADORA (e VALOR DO FRETE, se veio) das NFs já lançadas."""
    if not correcoes:
        return 0
    lo = wb.sheets["Fretes"].api.ListObjects("Base")
    cabecalho = [str(c.Value).strip() if c.Value is not None else "" for c in lo.HeaderRowRange.Cells]
    col = {h: i for i, h in enumerate(cabecalho, start=1)}
    valores = lo.DataBodyRange.Value
    nfs = []
    for linha in valores:
        try:
            nfs.append(int(float(linha[col["NF"] - 1])))
        except (TypeError, ValueError):
            nfs.append(None)
    for c in correcoes:
        posicoes = [i for i, nf in enumerate(nfs, start=1) if nf == int(c["NF"])]
        if len(posicoes) != 1:
            raise RuntimeError(f"NF {c['NF']}: {len(posicoes)} linha(s) na aba Fretes; nada foi salvo.")
        linha = lo.DataBodyRange.Rows(posicoes[0])
        cel = linha.Cells(1, col["TRANSPORTADORA"])
        if not _mesmo_valor(cel.Value, c["de"]):
            raise RuntimeError(f"NF {c['NF']}: a TRANSPORTADORA mudou desde a prévia ({cel.Value!r}); "
                               "nada foi salvo.")
        cel.Value = c["para"]
        if c.get("novo_frete") is not None:
            cel_f = linha.Cells(1, col["VALOR DO FRETE"])
            if not _mesmo_valor(cel_f.Value, c.get("frete_atual")):
                raise RuntimeError(f"NF {c['NF']}: o VALOR DO FRETE mudou desde a prévia; nada foi salvo.")
            cel_f.Value = float(c["novo_frete"])
    return len(correcoes)


def _nfs_da_base(lo, col):
    nfs = []
    for linha in (lo.DataBodyRange.Value if lo.ListRows.Count else []):
        if not isinstance(linha, (list, tuple)):       # tabela de uma linha só: o Excel devolve a linha solta
            linha = [linha]
        try:
            nfs.append(int(float(linha[col["NF"] - 1])))
        except (TypeError, ValueError):
            nfs.append(None)
    return nfs


def _apagar_canceladas(wb, remocoes):
    """Apaga da tabela Base as linhas das NFs canceladas confirmadas na prévia (25/11)."""
    if not remocoes:
        return 0
    lo = wb.sheets["Fretes"].api.ListObjects("Base")
    cabecalho = [str(c.Value).strip() if c.Value is not None else "" for c in lo.HeaderRowRange.Cells]
    col = {h: i for i, h in enumerate(cabecalho, start=1)}
    for r in remocoes:
        if lo.ListRows.Count == 1 and not isinstance(lo.DataBodyRange.Value[0], (list, tuple)):
            raise RuntimeError("A aba Fretes ficaria vazia; nada foi salvo.")
        nfs = _nfs_da_base(lo, col)
        posicoes = [i for i, nf in enumerate(nfs, start=1) if nf == int(r["NF"])]
        if len(posicoes) != 1:
            raise RuntimeError(f"NF {r['NF']}: {len(posicoes)} linha(s) na aba Fretes; nada foi salvo.")
        linha = lo.DataBodyRange.Rows(posicoes[0])
        for campo in ("TRANSPORTADORA", "VALOR DO FRETE"):
            if campo in col and not _mesmo_valor(linha.Cells(1, col[campo]).Value, r.get(campo)):
                raise RuntimeError(f"NF {r['NF']}: {campo} mudou desde a prévia; nada foi salvo.")
        lo.ListRows(posicoes[0]).Delete()
    return len(remocoes)


def _trocar_nfs(wb, trocas):
    """14/12: troca o número da NF de uma linha da aba Fretes (NF recusada -> substituta), com comentário na célula.
    Confere antes: uma linha só com a NF antiga, nenhuma com a nova, frete e transportadora iguais aos da prévia."""
    if not trocas:
        return 0
    lo = wb.sheets["Fretes"].api.ListObjects("Base")
    cabecalho = [str(c.Value).strip() if c.Value is not None else "" for c in lo.HeaderRowRange.Cells]
    col = {h: i for i, h in enumerate(cabecalho, start=1)}
    nfs = _nfs_da_base(lo, col)
    for t in trocas:
        posicoes = [i for i, nf in enumerate(nfs, start=1) if nf == int(t["NF"])]
        if len(posicoes) != 1:
            raise RuntimeError(f"NF {t['NF']}: {len(posicoes)} linha(s) na aba Fretes; nada foi salvo.")
        if int(t["nf_nova"]) in nfs:
            raise RuntimeError(f"NF {t['nf_nova']} já está na aba Fretes; nada foi salvo.")
        linha = lo.DataBodyRange.Rows(posicoes[0])
        for campo in ("TRANSPORTADORA", "VALOR DO FRETE", "VALOR DA NF"):
            if campo in col and not _mesmo_valor(linha.Cells(1, col[campo]).Value, t.get(campo)):
                raise RuntimeError(f"NF {t['NF']}: {campo} mudou desde a prévia; nada foi salvo.")
        cel = linha.Cells(1, col["NF"])
        cel.Value = int(t["nf_nova"])
        nova_vnf = t.get("valor_nf_nova")
        if "VALOR DA NF" in col and nova_vnf is not None and not _mesmo_valor(t.get("VALOR DA NF"), nova_vnf):
            linha.Cells(1, col["VALOR DA NF"]).Value = float(nova_vnf)
        texto = (f"NF substituída em {datetime.now():%d/%m/%Y}: era a NF {int(t['NF'])}, recusada pelo cliente. "
                 f"Mesmo frete, só trocou a nota (registro na página Devoluções).")
        try:
            antigo = cel.Comment.Text() if cel.Comment is not None else ""
        except Exception:
            antigo = ""
        if antigo:
            cel.Comment.Delete()
            texto = antigo + "\n" + texto
        cel.AddComment(texto)
        nfs[posicoes[0] - 1] = int(t["nf_nova"])
    return len(trocas)


def registrar_substituidas(trocas, destino, backup, pasta=None):
    """Log das NFs trocadas na aba Fretes (sem nome de cliente). Uma linha JSON por troca."""
    pasta = Path(pasta or config.PROJECT_ROOT / "data" / "logs")
    pasta.mkdir(parents=True, exist_ok=True)
    with open(pasta / "planilha_nfs_substituidas.log", "a", encoding="utf-8") as f:
        for t in trocas:
            f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "planilha": Path(destino).name,
                                "NF antiga": t["NF"], "NF nova": t["nf_nova"], "Pedido": t.get("Pedido"),
                                "TRANSPORTADORA": t.get("TRANSPORTADORA"), "VALOR DO FRETE": t.get("VALOR DO FRETE"),
                                "backup": str(backup)}, ensure_ascii=False) + "\n")


def registrar_apagadas(remocoes, destino, backup, pasta=None):
    """Log do que foi apagado (sem nome de cliente). Uma linha JSON por NF."""
    pasta = Path(pasta or config.PROJECT_ROOT / "data" / "logs")
    pasta.mkdir(parents=True, exist_ok=True)
    with open(pasta / "planilha_linhas_apagadas.log", "a", encoding="utf-8") as f:
        for r in remocoes:
            f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "planilha": Path(destino).name,
                                "NF": r["NF"], "Pedido": r.get("Pedido"), "TRANSPORTADORA": r.get("TRANSPORTADORA"),
                                "VALOR DO FRETE": r.get("VALOR DO FRETE"), "nf_nova": r.get("nf_nova"),
                                "backup": str(backup)}, ensure_ascii=False) + "\n")


def atualizar_tudo(wb, app):
    """Equivale ao "Atualizar tudo" do Excel: tabelas dinâmicas e modelo de dados."""
    wb.api.RefreshAll()
    try:
        app.api.CalculateUntilAsyncQueriesDone()   # espera o modelo de dados terminar
    except Exception:
        pass
    return True


def gravar(caminho, linhas, simular=False, backup_dir=None, atualizar=True):
    """linhas = {"fretes": [...], "historico": [...]} (dicionários coluna -> valor)."""
    import xlwings as xw

    caminho = Path(caminho)
    if arquivo_trava(caminho).exists():
        raise PlanilhaAberta(f"A planilha está aberta (existe {arquivo_trava(caminho).name}). Feche e tente de novo.")
    antes = estrutura(caminho)
    backup = None if simular else fazer_backup(caminho, backup_dir)
    app = xw.App(visible=False, add_book=False)
    app.display_alerts = False
    app.screen_updating = False
    gravadas = {}
    try:
        wb = app.books.open(str(caminho), update_links=False)
        try:
            for chave, (aba, tabela, formulas) in TABELAS.items():
                gravadas[chave] = _gravar_tabela(wb, aba, tabela, formulas, linhas.get(chave, []))
            gravadas["correcoes"] = _corrigir_fretes(wb, linhas.get("correcoes", []))
            gravadas["substituidas"] = _trocar_nfs(wb, linhas.get("trocar", []))
            gravadas["apagadas"] = _apagar_canceladas(wb, linhas.get("apagar", []))
            gravadas["tabelas_atualizadas"] = atualizar_tudo(wb, app) if atualizar else False
            if not simular:
                wb.save()
        finally:
            wb.close()
    finally:
        app.quit()
    depois = estrutura(caminho)
    if not simular and any(depois[k] < antes[k] for k in antes):
        raise RuntimeError(f"A estrutura da planilha mudou ({antes} -> {depois}). Restaure o backup {backup}.")
    if not simular and linhas.get("apagar"):
        registrar_apagadas(linhas["apagar"], caminho, backup)
    if not simular and linhas.get("trocar"):
        registrar_substituidas(linhas["trocar"], caminho, backup)
    return {"gravadas": gravadas, "backup": str(backup) if backup else None, "estrutura": depois,
            "simulacao": simular}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--planilha", required=True)
    ap.add_argument("--linhas", required=True,
                    help="arquivo JSON com {'fretes': [...], 'historico': [...], 'correcoes': [...], 'apagar': [...]}")
    ap.add_argument("--simular", action="store_true", help="faz tudo no Excel mas fecha sem salvar")
    ap.add_argument("--sem-atualizar", action="store_true", help="não roda o Atualizar tudo das tabelas dinâmicas")
    args = ap.parse_args(argv)
    linhas = json.loads(Path(args.linhas).read_text(encoding="utf-8"))
    try:
        resultado = gravar(args.planilha, linhas, simular=args.simular, atualizar=not args.sem_atualizar)
        print(json.dumps({"ok": True, **resultado}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
