"""Leitura da resposta da transportadora colada do WhatsApp (exemplos sintéticos, 10/11)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import resposta  # noqa: E402

CONHECIDAS = ["KRONOS", "GAIVOTA", "MISTRAL", "TEX", "JATOBA"]


def test_formatos_comuns():
    r = resposta.ler("Boa tarde! Segue cotação Kronos\nFrete: R$ 1.234,56\nPrazo: 5 dias úteis", CONHECIDAS)
    assert (r["valor"], r["prazo"], r["transportadora"]) == (1234.56, 5, "KRONOS")
    r = resposta.ler("[10:15, 10/11/2026] TEX: valor 350,00 entrega D+3")
    assert (r["valor"], r["prazo"]) == (350.0, 3)
    r = resposta.ler("Gaivota: R$480 prazo de 3 a 5 dias", CONHECIDAS)
    assert (r["valor"], r["prazo"], r["transportadora"]) == (480.0, 5, "GAIVOTA")   # vale o maior prazo


def test_varios_valores_vale_o_total():
    texto = ("Frete peso: R$ 300,00\nPedágio: R$ 12,50\nGRIS: 4,20\nTotal: R$ 316,70\n"
             "Peso cubado 198,000 kg | CEP 07661-625 | CNPJ 11.444.777/0001-61\nPrazo 4 dias")
    r = resposta.ler(texto)
    assert r["valor"] == 316.70 and r["prazo"] == 4
    assert 198.0 not in r["valores"]                      # peso não é dinheiro


def test_sem_total_vale_a_linha_do_frete_ou_o_maior():
    assert resposta.ler("taxa 15,00\nfrete 420,00")["valor"] == 420.0
    assert resposta.ler("R$ 90,00 / R$ 120,00")["valor"] == 120.0


def test_exemplos_reais_milhar_sem_ponto_e_prazo():
    """Respostas reais (17/11): milhar sem ponto e prazo sem a palavra "dias"."""
    r = resposta.ler("R$ 1267,00\nprazo 7 a 9")
    assert (r["valor"], r["prazo"]) == (1267.0, 9)          # vale o último dia do prazo
    r = resposta.ler("\U0001F4E6 Valor do frete: R$ 1380,28 \n\U0001F4C5 Prazo de entrega: até 7")
    assert (r["valor"], r["prazo"]) == (1380.28, 7)
    assert resposta.ler("Frete R$ 12345,67")["valor"] == 12345.67
    assert resposta.ler("R$ 1.267,00 prazo 5 dias")["valor"] == 1267.0     # com ponto continua igual


def test_nada_encontrado():
    r = resposta.ler("Vou verificar e já te retorno", CONHECIDAS)
    assert r == {"valor": None, "prazo": None, "transportadora": None, "valores": []}
