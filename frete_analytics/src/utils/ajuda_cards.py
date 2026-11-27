"""Explicação de cada card ao passar o mouse (26/11, usuário, item 10: "se eu ficar com o mouse em qualquer card, deve
aparecer uma explicação do número").

Um dicionário só, pelo título do card (sem maiúsculas e sem acento). Cópia IGUAL em
`frete_analytics/src/utils/ajuda_cards.py`: mudar nos dois. Card novo: acrescentar a frase aqui (sem ela o card
continua igual, só sem a explicação). `ui.metric_card` (faturamento) e `st.metric` (os dois painéis, via
`visual.py`) buscam aqui sozinhos; quem passar `help=` no código continua valendo.
"""
import unicodedata


def _chave(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower().strip()
    return " ".join(t.split())


_TEXTOS = {
    # ---------------- faturamento (página principal, Vendas, relatórios)
    "faturamento": "Valor cobrado das notas de venda autorizadas do período: valor da NF menos os itens bonificados "
                   "que vêm dentro dela (é o que vai para o boleto). Canceladas e devolvidas ficam fora.",
    "faturamento (valor cobrado)": "Valor cobrado das notas de venda do período: valor da NF menos os itens "
                                   "bonificados dentro dela. A comparação é com o período anterior do mesmo tamanho.",
    "faturamento (vendas)": "Valor cobrado das notas de venda do período (valor da NF menos os itens bonificados).",
    "faturamento do dia": "Valor cobrado das notas de venda emitidas no dia.",
    "faturamento no mes": "Valor cobrado das notas de venda do mês até agora, comparado com os mesmos dias do mês "
                          "anterior.",
    "media diaria": "Faturamento dividido pelos dias que tiveram nota de venda (dias sem nota, como sábado, não "
                    "puxam a média para baixo).",
    "media mensal": "Faturamento dividido pelos meses que tiveram nota de venda.",
    "notas": "Quantidade de notas fiscais do período (cada número de NF conta uma vez).",
    "notas fiscais": "Quantidade de notas de venda do período.",
    "nfs": "Quantidade de notas fiscais.",
    "clientes": "Clientes diferentes que receberam nota no período.",
    "clientes (lojas)": "Lojas diferentes (cada CNPJ é uma loja, mesmo da mesma empresa).",
    "ticket medio": "Valor médio por nota: faturamento dividido pela quantidade de notas.",
    "valor bruto": "Soma dos produtos antes dos descontos.",
    "descontos": "Total de descontos dados nos itens das notas de venda.",
    "frete cobrado nas nfs": "Soma do campo frete das NF-e (frete cobrado do cliente na própria nota).",
    "produtos": "Produtos diferentes vendidos no período.",
    "ufs atendidas": "Estados diferentes que receberam nota.",
    "cfops": "Códigos fiscais de operação diferentes usados no período.",
    "todas as operacoes": "Soma de todas as operações (venda, transferência, bonificação...), sem as canceladas.",
    "total transferido": "Valor das notas de transferência entre filiais no período.",
    "total bonificado": "Valor das notas de remessa em bonificação no período.",
    "bonificacoes": "Valor dos itens enviados em bonificação.",
    "canceladas": "Notas canceladas (não entram no faturamento).",
    "canceladas no periodo": "Notas canceladas com data dentro do período.",
    "exportado no ano": "Valor das notas de exportação (CFOP 7xxx) do ano.",
    "paises": "Países diferentes que receberam exportação.",
    "notas faturadas": "Notas emitidas no período (venda, marketing/influencer e as ainda sem classificação).",
    "marketing/influencer": "Notas para marketing ou influencer: não contam como cliente nem como faturamento.",
    # ---------------- resumo do dia / saúde dos dados
    "notas emitidas hoje": "Notas fiscais emitidas hoje (qualquer operação).",
    "notas emitidas no dia": "Notas fiscais emitidas no dia escolhido (qualquer operação).",
    "notas de venda no dia": "Notas de venda emitidas no dia.",
    "pendencias": "Itens da Saúde dos dados que pedem ação (erros, buracos, boletos, CNAB...).",
    "erros da importacao": "Arquivos que a importação automática não conseguiu ler na última execução.",
    "buracos na numeracao": "Números de NF que faltam na sequência e ainda não foram explicados (XML não salvo, "
                            "inutilização ou número que não existe).",
    "boletos pendentes": "Notas que deveriam ter boleto e ainda não têm na pasta.",
    "vendas sem transportadora": "Notas de venda sem transportadora no XML (nosso carro, retirada ou faltando).",
    "fora da aba fretes": "NFs de venda com transportadora terceira que ainda não estão na planilha de fretes.",
    "ultima atualizacao": "Quando a importação automática dos XMLs rodou por último (roda a cada 5 minutos).",
    "cidades de sp no dia": "Cidades de SP que receberam nota de venda no dia.",
    # ---------------- fila, separação e faturar
    "pendentes": "Pedidos da fila que o robô ainda não baixou.",
    "na fila (total)": "Todos os pedidos que estão na fila de download.",
    "baixados hoje": "Pedidos com o PDF baixado hoje.",
    "aguardando separacao": "Pedidos liberados que a logística ainda não lançou como separados.",
    "separados": "Pedidos com a separação lançada, ainda sem a liberação para faturamento.",
    "separados hoje": "Pedidos com a separação lançada hoje.",
    "prontos para faturar": "Liberados para faturamento pela logística e ainda sem NF.",
    "aguardando faturamento": "Pedidos liberados pela logística que ainda não têm NF (situação de agora).",
    "faturados hoje": "Pedidos que viraram NF hoje.",
    "sem nf (em aberto)": "Pedidos da fila que ainda não têm nota fiscal.",
    "no faturamento sem nf": "Pedidos liberados para faturamento que ainda não têm NF.",
    "pedido": "Número do pedido no Protheus.",
    "situacao": "Onde o pedido está agora: aguardando separação, liberado, faturado ou encerrado.",
    "valor do pedido": "Valor total do pedido (PDF do Protheus) e a condição de pagamento.",
    "transportadora": "Transportadora da NF (ou do pedido, se ainda não há NF).",
    "pedidos liberados": "Pedidos liberados para faturamento no período.",
    "tempo de separacao": "Tempo típico (mediana) do início ao término da separação: um lançamento errado não "
                          "puxa o número.",
    "liberacao ate a nf": "Tempo típico (mediana), em horas, da liberação pela logística até a emissão da NF.",
    "nfs de venda": "Notas de venda autorizadas no período e os volumes delas.",
    "entregas do nosso carro": "NFs entregues pelo nosso carro (romaneios do período).",
    "nao entregues": "NFs que voltaram sem entregar nos romaneios do período.",
    "tempo medio na rua": "Média de horas entre a saída e o retorno do nosso carro.",
    # ---------------- fretes (página principal do Frete Analytics, relatórios)
    "pedidos cotados": "Pedidos diferentes com cotação no histórico da planilha (aba historico_cotacoes) no período.",
    "menor preco escolhido": "Fretes (pedidos) em que a transportadora escolhida foi a de menor preço cotado.",
    "acima da menor cotacao": "Quanto se pagou, somando todos os pedidos, acima da cotação mais barata de cada um.",
    "escolhido por valor": "Parte dos pedidos em que a escolhida foi a de menor preço.",
    "escolhido por prazo": "Parte dos pedidos em que se pagou mais por um prazo de entrega menor.",
    "sem beneficio": "Parte dos pedidos em que a escolhida foi mais cara e não mais rápida que a mais barata.",
    "taxa de melhor preco": "Parte dos fretes em que a escolhida foi a de menor preço cotado.",
    "pago a mais por prazo": "Quanto se pagou acima da cotação mais barata para ter um prazo de entrega menor.",
    "pago a mais sem beneficio": "Quanto se pagou acima da cotação mais barata sem ganhar prazo (a escolhida era "
                                 "mais cara e não mais rápida).",
    "valor total do frete": "Soma do VALOR DO FRETE lançado na planilha no período.",
    "valor total frete": "Soma do VALOR DO FRETE lançado na planilha no período.",
    "valor total de frete": "Soma do VALOR DO FRETE lançado na planilha no período.",
    "nfs com frete": "NFs diferentes com frete lançado na planilha.",
    "volume total": "Soma das caixas/volumes dos fretes do período.",
    "volumes": "Quantidade de caixas/volumes.",
    "frete medio/nf": "Frete total dividido pelas NFs com frete.",
    "frete medio por nf": "Frete total dividido pelas NFs com frete.",
    "custo por caixa": "Frete total dividido pelo total de caixas/volumes.",
    "% frete/venda": "Quanto o frete representa do faturamento das vendas do mesmo período.",
    "frete / faturamento": "Quanto o frete representa do faturamento das vendas do mesmo período.",
    "frete": "Valor do frete.",
    "total": "Soma do período.",
    "taxa de resposta": "Parte das transportadoras consultadas que responderam à cotação.",
    "nfs gravadas na planilha": "NFs que o sistema gravou na planilha oficial no período.",
    "frete vindo da cotacao": "Parte dos fretes gravados que veio da resposta da cotação (sem digitar).",
    "nfs no periodo": "NFs do período.",
    # ---------------- romaneios, canhotos e agendamentos
    "data do romaneio": "Dia para o qual o romaneio foi gerado.",
    "saida": "Quando a carga saiu (registrado em Saídas do dia).",
    "destino": "Pasta onde o documento do romaneio foi salvo.",
    "com canhoto": "NFs com a foto do canhoto assinado recebida.",
    "sem canhoto": "NFs marcadas como sem canhoto (não voltou assinado).",
    "aguardando canhoto": "NFs de romaneio que ainda não têm o canhoto nem a marca de sem canhoto.",
    "a agendar": "NFs de clientes com agendamento que ainda não têm data combinada.",
    "reagendar": "NFs em que a entrega precisa de nova data.",
    "agendadas para hoje": "NFs com entrega agendada para hoje.",
    "entregues": "NFs já entregues.",
}

_PREFIXOS = {
    "cotacoes em": "Cotações registradas no mês (pedidos que foram cotados com as transportadoras).",
}


def explicar(rotulo):
    """Frase do card, ou None se não houver."""
    k = _chave(rotulo)
    if k in _TEXTOS:
        return _TEXTOS[k]
    for prefixo, texto in _PREFIXOS.items():
        if k.startswith(prefixo):
            return texto
    return None
