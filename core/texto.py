"""Pequenas regras de escrita: da interface e do texto que vem dos livros.

"4 livro(s)" obriga a pessoa a fazer a concordancia de cabeca; o texto da
interface deve ler como frase escrita por gente: "1 livro", "4 livros".

Acentos estragados ("HistÃ³rias" no lugar de "Histórias") vem de quem fez o
arquivo: o texto em UTF-8 foi lido como se fosse Windows-1252 e gravado de
novo. `consertar_codificacao` desfaz isso.
"""
import re


def plural(n, singular, plural=None):
    """'1 livro', '4 livros', '0 livros'. `plural` padrao: singular + 's'.

    Aceita frases inteiras para a concordancia do resto da oracao:
    plural(n, "livro volta", "livros voltam").
    """
    if plural is None:
        plural = singular + "s"
    return f"{n} {singular if n == 1 else plural}"


# ------------------------------------------------------- acentos estragados
# Cada letra acentuada em UTF-8 sao 2 bytes (3 para aspas curvas e travessao);
# lidos como Windows-1252, viram 2 ou 3 caracteres: "ó" (C3 B3) -> "Ã³",
# "’" (E2 80 99) -> "â€™". O conserto procura SO essas sequencias e as volta
# a decodificar uma por uma -- o resto do texto nao e tocado, entao um titulo
# com acentos certos e um pedaco estragado sai inteiro certo.
def _caracteres(de, ate):
    """Os caracteres que os bytes de..ate viram no Windows-1252 (os 5 bytes
    que ele nao define sao lidos como no Latin-1, como faz o Python)."""
    saida = []
    for valor in range(de, ate + 1):
        try:
            saida.append(bytes([valor]).decode("cp1252"))
        except UnicodeDecodeError:
            saida.append(chr(valor))
    return "".join(saida)


_CONTINUACAO = re.escape(_caracteres(0x80, 0xBF))
# Lideres que um texto em portugues, ingles ou espanhol produz: "Â"/"Ã"
# (Latin-1: acentos, cedilha, NBSP), "Å" (Œ œ Š š Ž ž), "Î"/"Ï" (letras
# gregas das formulas), "â" (aspas curvas, travessao, reticencias, euro) e
# "ï" (ligaduras fi/fl).
_RE_ESTRAGADO = re.compile(
    "[\u00c2\u00c3\u00c5\u00ce\u00cf][" + _CONTINUACAO + "]"
    "|\u00e2[" + _CONTINUACAO + "]{2}"
    "|\u00ef\u00ac[" + _CONTINUACAO + "]")
# Aspa ou travessao depois de "Ã" tambem e o fim legitimo de "IRMÃ”" ou
# "MAÇÃ—": ai so e estrago se a palavra continua ("Ã”NIBUS" -> "ÔNIBUS")
# ou se o "Ã" nao fecha palavra nenhuma ("Ã“ céus" -> "Ó céus").
_PONTUACAO_AMBIGUA = set("\u2018\u2019\u201a\u201c\u201d\u201e\u2013\u2014\u2026\u2022")


def _plausivel(original, decodificado):
    codigo = ord(decodificado)
    lider = original[0]
    if lider in "\u00c2\u00c3":
        return 0xA0 <= codigo <= 0xFF
    if lider == "\u00c5":
        return 0x100 <= codigo <= 0x17F
    if lider in "\u00ce\u00cf":
        return 0x370 <= codigo <= 0x3FF and decodificado.isalpha()
    if lider == "\u00e2":
        return 0x2000 <= codigo <= 0x206F or codigo in (0x20AC, 0x2122)
    return 0xFB00 <= codigo <= 0xFB06


def _bytes_originais(trecho):
    """O caminho inverso de `_caracteres`: os bytes que viraram o trecho."""
    saida = bytearray()
    for caractere in trecho:
        try:
            saida += caractere.encode("cp1252")
        except UnicodeEncodeError:
            saida.append(ord(caractere))        # so chega aqui de 0x80 a 0x9F
    return bytes(saida)


def _consertar_uma_vez(texto):
    def trocar(achado):
        trecho = achado.group(0)
        try:
            certo = _bytes_originais(trecho).decode("utf-8")
        except (UnicodeError, ValueError):
            return trecho
        if len(certo) != 1 or not _plausivel(trecho, certo):
            return trecho
        if trecho[0] == "\u00c3" and trecho[1] in _PONTUACAO_AMBIGUA:
            # Legitimo so quando o "Ã" fecha uma palavra: letra antes e nada
            # de letra depois. "Ã" sozinho nao e palavra ("Ã“ céus" = "Ó céus").
            anterior = texto[achado.start() - 1:achado.start()] if achado.start() else ""
            seguinte = texto[achado.end():achado.end() + 1]
            if anterior.isalpha() and not seguinte.isalpha():
                return trecho
        return certo
    return _RE_ESTRAGADO.sub(trocar, texto)


def consertar_codificacao(texto):
    """'HistÃ³rias' -> 'Histórias'; texto certo volta igual.

    Repete ate tres vezes: um arquivo regravado duas vezes errado vira
    "HistÃƒÂ³rias", e cada passada desfaz uma camada.
    """
    if not texto or not _RE_ESTRAGADO.search(texto):
        return texto
    for _ in range(3):
        novo = _consertar_uma_vez(texto)
        if novo == texto:
            break
        texto = novo
    return texto
