"""Pequenas regras de escrita da interface.

"4 livro(s)" obriga a pessoa a fazer a concordancia de cabeca; o texto da
interface deve ler como frase escrita por gente: "1 livro", "4 livros".
"""


def plural(n, singular, plural=None):
    """'1 livro', '4 livros', '0 livros'. `plural` padrao: singular + 's'.

    Aceita frases inteiras para a concordancia do resto da oracao:
    plural(n, "livro volta", "livros voltam").
    """
    if plural is None:
        plural = singular + "s"
    return f"{n} {singular if n == 1 else plural}"
