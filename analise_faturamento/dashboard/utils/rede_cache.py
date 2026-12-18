"""Leitura lenta (pasta da rede, avisos do menu) sem travar a página (15/12, pedido do usuário).

Problema (15/12): com a rede lenta, listar a TEMP BKP levava minutos e o aviso de pendências do menu lateral, que roda
em TODA página, fazia a página de quem estava usando esperar a listagem quando o cache de 5 a 10 min vencia.

Como funciona: `em_segundo_plano(validade, espera)` decora uma função. A chamada devolve NA HORA o último resultado
guardado; se ele passou da validade, uma thread lê de novo e troca o guardado quando terminar (a página seguinte já vê o
novo). Sem nenhum resultado ainda (1ª vez depois de ligar o painel), espera até `espera` segundos e, se a leitura não
terminou, devolve `padrao` (para a lista da rede, None = "a rede não respondeu", que todas as telas já tratam).
Uma leitura por vez para cada argumento, e cada leitura faz esperar uma chamada só (as outras recebem o que já havia).
Erro na leitura: fica o resultado anterior (ou `padrao`) até a validade vencer (nunca derruba a página).
`.clear()` marca tudo como vencido: a próxima chamada pede leitura nova e espera até `espera` segundos por ela (botão
"reler a pasta"); sem resposta, fica com o que já havia (nada é apagado).
Cópia igual em frete_analytics/src/cotacao/rede_cache.py e analise_faturamento/dashboard/utils/rede_cache.py: MUDAR NOS DOIS.
"""
import functools
import threading
import time

_TRAVA = threading.Lock()


def em_segundo_plano(validade, espera=2.0, padrao=None):
    def decorar(func):
        guardado = {}        # args -> (quando, valor)
        rodando = {}         # args -> threading.Event (leitura em andamento)
        esperou = set()      # args que já esperaram `espera` nesta leitura: as chamadas seguintes não esperam de novo

        def _ler(chave, args, kwargs, pronto):
            try:
                valor = func(*args, **kwargs)
                with _TRAVA:
                    guardado[chave] = (time.time(), valor)
            except Exception:    # noqa: BLE001  fica o que já havia; nunca leu = `padrao` (tenta de novo após a validade)
                with _TRAVA:
                    if chave not in guardado or guardado[chave][0] < 0:
                        guardado[chave] = (time.time(), guardado.get(chave, (0.0, padrao))[1])
            finally:
                with _TRAVA:
                    rodando.pop(chave, None)
                    esperou.discard(chave)
                pronto.set()

        @functools.wraps(func)
        def chamar(*args, **kwargs):
            chave = (args, tuple(sorted(kwargs.items())))
            with _TRAVA:
                quando, valor = guardado.get(chave, (0.0, padrao))
                tem = chave in guardado and quando >= 0     # -1 = pedido de leitura nova (.clear): espera um pouco
                pronto = rodando.get(chave)
                if time.time() - quando >= validade and pronto is None:
                    pronto = rodando[chave] = threading.Event()
                    threading.Thread(target=_ler, args=(chave, args, kwargs, pronto), daemon=True,
                                     name=f"rede_cache:{func.__name__}").start()
            if tem or chave in esperou:
                return valor
            if pronto is not None and pronto.wait(espera):
                with _TRAVA:
                    return guardado.get(chave, (0.0, padrao))[1]
            with _TRAVA:
                if chave in rodando:
                    esperou.add(chave)
            return valor          # não terminou a tempo: o que já havia (ou `padrao`, se nunca leu)

        def clear():
            with _TRAVA:
                for chave, (_, valor) in list(guardado.items()):
                    guardado[chave] = (-1.0, valor)

        chamar.clear = clear
        chamar.sem_cache = func       # leitura direta (testes, scripts)
        return chamar
    return decorar
