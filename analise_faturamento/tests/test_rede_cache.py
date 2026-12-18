"""15/12: leitura da rede em segundo plano (utils/rede_cache.py): a página nunca espera a rede lenta."""
import threading
import time

from dashboard.utils.rede_cache import em_segundo_plano


def test_leitura_lenta_nao_trava_e_o_resultado_chega_depois():
    liberar = threading.Event()
    chamadas = []

    @em_segundo_plano(validade=60, espera=0.2, padrao="sem resposta")
    def lenta(x):
        chamadas.append(x)
        liberar.wait(5)
        return f"lista {x}"

    t = time.time()
    assert lenta("a") == "sem resposta"          # 1ª vez: espera só 0,2 s e devolve o padrão
    assert time.time() - t < 1
    assert lenta("a") == "sem resposta"          # ainda lendo: não abre outra leitura
    assert chamadas == ["a"]
    liberar.set()
    for _ in range(50):
        if lenta("a") == "lista a":
            break
        time.sleep(0.05)
    assert lenta("a") == "lista a"               # chegou: as próximas páginas já usam


def test_vencido_devolve_o_antigo_na_hora_e_relê_por_tras():
    valor = {"n": 1}
    liberar = threading.Event()

    @em_segundo_plano(validade=0, espera=0.2)
    def pasta():
        if valor["n"] > 1:
            liberar.wait(5)
        return valor["n"]

    assert pasta() == 1
    valor["n"] = 2
    t = time.time()
    assert pasta() == 1                           # vencido (validade 0): devolve o que tinha, sem esperar
    assert time.time() - t < 0.1
    liberar.set()
    for _ in range(50):
        if pasta() == 2:
            break
        time.sleep(0.05)
    assert pasta() == 2


def test_clear_espera_um_pouco_pela_leitura_nova_e_erro_mantem_o_antigo():
    valor = {"n": 1, "erro": False}

    @em_segundo_plano(validade=600, espera=2)
    def pasta():
        if valor["erro"]:
            raise OSError("rede")
        return valor["n"]

    assert pasta() == 1
    valor["n"] = 2
    assert pasta() == 1                           # dentro da validade
    pasta.clear()
    assert pasta() == 2                           # "reler a pasta": leitura nova, rápida, já vem
    valor["erro"] = True
    pasta.clear()
    assert pasta() == 2                           # erro na leitura: fica o que já havia


def test_espera_uma_vez_so_por_leitura_e_erro_sem_valor_nao_repete_a_espera():
    liberar = threading.Event()

    @em_segundo_plano(validade=60, espera=0.3)
    def lenta():
        liberar.wait(5)
        return "ok"

    lenta()                                       # esta espera 0,3 s
    t = time.time()
    for _ in range(10):
        assert lenta() is None                    # as outras não esperam de novo
    assert time.time() - t < 0.2
    liberar.set()

    @em_segundo_plano(validade=60, espera=1)
    def quebrada():
        raise OSError("rede fora")

    assert quebrada() is None
    t = time.time()
    assert quebrada() is None                     # o erro ficou guardado como "sem resposta" até a validade
    assert time.time() - t < 0.1
