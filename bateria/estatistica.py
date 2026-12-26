"""Contas binomiais da bateria: chance de acertar k de n bits por acaso.

Um leitor sem marca acerta cada bit com probabilidade 1/2. O valor-p diz quão
improvável é a leitura observada sob esse nulo. Ele serve para os dois lados
da pergunta: um valor-p muito baixo na saída indica sinal residual, mesmo
abaixo do limiar de 85% usado para dizer "detectou".
"""

from math import comb

# Limiares de falso positivo usados para resumir a distribuição de acertos.
TAXAS_FALSO_POSITIVO = (1e-2, 1e-3, 1e-4, 1e-5, 1e-6)


def _validar(n, k):
    if type(n) is not int or type(k) is not int or n < 1 or not 0 <= k <= n:
        raise ValueError("Use 0 <= acertos <= bits, com bits positivo")


def cauda_superior(n, k):
    """P(X >= k) para X ~ Binomial(n, 1/2)."""
    _validar(n, k)
    return sum(comb(n, i) for i in range(k, n + 1)) / 2**n


def cauda_inferior(n, k):
    """P(X <= k) para X ~ Binomial(n, 1/2): mede a leitura invertida."""
    _validar(n, k)
    return sum(comb(n, i) for i in range(k + 1)) / 2**n


def p_bicaudal(n, k):
    """Valor-p bicaudal: a prova trata a mensagem invertida como sinal."""
    return min(1.0, 2 * min(cauda_superior(n, k), cauda_inferior(n, k)))


def minimo_para_taxa(n, taxa):
    """Menor quantidade de acertos (ou de erros) com p bicaudal <= taxa."""
    for k in range(n // 2, n + 1):
        if p_bicaudal(n, k) <= taxa:
            return k
    return None
